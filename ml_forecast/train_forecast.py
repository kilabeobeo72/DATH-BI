"""
Bước 3.2: Huấn luyện mô hình dự báo (Ridge Baseline vs HistGradientBoosting),
đánh giá Backtest theo thời gian (Out-of-Time), dự báo tương lai 31 ngày (01/2025),
và lưu kết quả vào olap.ml_demand_forecast & olap.ml_model_metrics.

Cách chạy:
  python -m ml_forecast.train_forecast
  python -m ml_forecast.train_forecast --allow-partial   # Chạy thử khi chưa nạp đủ 24 tháng
"""

import argparse
from datetime import timedelta
import os
import numpy as np
import pandas as pd
import psycopg2
from psycopg2.extras import execute_values
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from ml_forecast.features import (
    FEATURE_COLUMNS,
    FEATURE_COLUMNS_CAT,
    FEATURE_COLUMNS_NUM,
    get_ny_holidays,
    load_aggregated_daily_series,
)


def _get_conn():
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "postgres"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "nyc_taxi_dw"),
        user=os.getenv("POSTGRES_USER", "bi_admin"),
        password=os.getenv("POSTGRES_PASSWORD", "bi_admin_2026"),
    )


def _build_ridge_pipeline():
    pre = ColumnTransformer(
        transformers=[
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), FEATURE_COLUMNS_CAT),
            ("num", StandardScaler(), FEATURE_COLUMNS_NUM),
        ]
    )
    return Pipeline([("prep", pre), ("model", Ridge(alpha=1.0))])


def _build_hgb_pipeline():
    pre = ColumnTransformer(
        transformers=[
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), FEATURE_COLUMNS_CAT),
            ("num", "passthrough", FEATURE_COLUMNS_NUM),
        ]
    )
    return Pipeline(
        [
            ("prep", pre),
            (
                "model",
                HistGradientBoostingRegressor(
                    max_iter=200,
                    learning_rate=0.08,
                    max_depth=6,
                    random_state=42,
                ),
            ),
        ]
    )


def _evaluate_predictions(y_true, y_pred):
    mae = float(mean_absolute_error(y_true, y_pred))
    rmse = float(np.sqrt(mean_squared_error(y_true, y_pred)))
    r2 = float(r2_score(y_true, y_pred)) if len(y_true) > 1 and np.var(y_true) > 0 else 0.0
    return mae, rmse, r2


def _train_and_select(train_df: pd.DataFrame, test_df: pd.DataFrame, target_col: str):
    X_train = train_df[FEATURE_COLUMNS]
    y_train = train_df[target_col].values
    X_test = test_df[FEATURE_COLUMNS]
    y_test = test_df[target_col].values

    candidates = [
        ("Ridge_Baseline", _build_ridge_pipeline()),
        ("HistGradientBoosting", _build_hgb_pipeline()),
    ]

    results = []
    best = None
    for name, pipe in candidates:
        pipe.fit(X_train, y_train)
        pred = np.clip(pipe.predict(X_test), 0.0, None)
        mae, rmse, r2 = _evaluate_predictions(y_test, pred)
        rec = {
            "target_name": target_col,
            "model_name": name,
            "pipeline": pipe,
            "pred": pred,
            "mae": mae,
            "rmse": rmse,
            "r2": r2,
            "train_rows": len(train_df),
            "test_rows": len(test_df),
        }
        results.append(rec)
        if best is None or rec["mae"] < best["mae"]:
            best = rec

    for r in results:
        r["is_selected"] = r["model_name"] == best["model_name"]
    return best, results


def _forecast_future_horizon(
    history_df: pd.DataFrame,
    trips_model,
    rev_model,
    model_label: str,
    horizon_days: int = 31,
) -> pd.DataFrame:
    """
    Dự báo cuốn chiếu (recursive inference) cho N ngày tương lai sau ngày cuối cùng có dữ liệu.
    Ngày D dùng lag từ lịch sử thực tế (nếu <= max_date) hoặc giá trị đã dự báo trước đó (nếu > max_date).
    """
    max_date = history_df["full_date"].max()
    boroughs = sorted(history_df["borough"].unique().tolist())
    times_of_day = history_df["time_of_day"].unique().tolist()

    # Lưu tra cứu nhanh (date, borough, time_of_day) -> (trips, revenue)
    lookup = {}
    for row in history_df.itertuples(index=False):
        lookup[(row.full_date.date(), row.borough, row.time_of_day)] = (
            float(row.actual_trips),
            float(row.actual_revenue),
        )

    future_dates = [max_date.date() + timedelta(days=i) for i in range(1, horizon_days + 1)]
    holidays = get_ny_holidays({d.year for d in future_dates})

    future_rows = []
    for fdate in future_dates:
        batch_records = []
        for b in boroughs:
            for tod in times_of_day:
                t_1 = fdate - timedelta(days=1)
                t_7 = fdate - timedelta(days=7)
                lag1 = lookup.get((t_1, b, tod), (0.0, 0.0))
                lag7 = lookup.get((t_7, b, tod), (0.0, 0.0))
                win7 = [lookup.get((fdate - timedelta(days=k), b, tod), (0.0, 0.0)) for k in range(1, 8)]
                roll7_trips = sum(w[0] for w in win7) / 7.0
                roll7_rev = sum(w[1] for w in win7) / 7.0

                dow = fdate.weekday() + 1
                batch_records.append({
                    "full_date": pd.Timestamp(fdate),
                    "borough": b,
                    "time_of_day": tod,
                    "month_number": fdate.month,
                    "day_number_of_week": dow,
                    "is_weekend": 1 if dow >= 6 else 0,
                    "is_holiday": 1 if fdate in holidays else 0,
                    "lag_1d_trips": lag1[0],
                    "lag_7d_trips": lag7[0],
                    "rolling_7d_avg_trips": roll7_trips,
                    "lag_1d_revenue": lag1[1],
                    "lag_7d_revenue": lag7[1],
                    "rolling_7d_avg_revenue": roll7_rev,
                })

        df_day = pd.DataFrame(batch_records)
        pred_trips = np.clip(trips_model.predict(df_day[FEATURE_COLUMNS]), 0.0, None)
        pred_rev = np.clip(rev_model.predict(df_day[FEATURE_COLUMNS]), 0.0, None)

        for idx, rec in enumerate(batch_records):
            pt = int(round(pred_trips[idx]))
            pr = round(float(pred_rev[idx]), 2)
            lookup[(fdate, rec["borough"], rec["time_of_day"])] = (float(pt), float(pr))
            future_rows.append({
                "forecast_date": fdate,
                "year_month": fdate.strftime("%Y-%m"),
                "borough": rec["borough"],
                "time_of_day": rec["time_of_day"],
                "is_weekend": rec["is_weekend"],
                "is_holiday": rec["is_holiday"],
                "forecast_scope": "FUTURE",
                "actual_trips": None,
                "predicted_trips": pt,
                "actual_revenue": None,
                "predicted_revenue": pr,
                "model_name": model_label,
            })

    return pd.DataFrame(future_rows)


def _save_to_postgres(conn, forecast_df: pd.DataFrame, metrics_rows: list):
    with conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS olap.ml_demand_forecast (
                    forecast_date      DATE NOT NULL,
                    year_month         CHAR(7) NOT NULL,
                    borough            VARCHAR(30) NOT NULL,
                    time_of_day        VARCHAR(15) NOT NULL,
                    is_weekend         SMALLINT NOT NULL,
                    is_holiday         SMALLINT NOT NULL,
                    forecast_scope     VARCHAR(20) NOT NULL,
                    actual_trips       BIGINT,
                    predicted_trips    INTEGER NOT NULL,
                    actual_revenue     NUMERIC(14,2),
                    predicted_revenue  NUMERIC(14,2) NOT NULL,
                    model_name         VARCHAR(80) NOT NULL,
                    generated_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (forecast_date, borough, time_of_day, forecast_scope)
                );
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS olap.ml_model_metrics (
                    target_name   VARCHAR(30) NOT NULL,
                    model_name    VARCHAR(60) NOT NULL,
                    train_rows    INTEGER NOT NULL,
                    test_rows     INTEGER NOT NULL,
                    mae           DOUBLE PRECISION NOT NULL,
                    rmse          DOUBLE PRECISION NOT NULL,
                    r2            DOUBLE PRECISION NOT NULL,
                    is_selected   BOOLEAN NOT NULL,
                    evaluated_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (target_name, model_name)
                );
            """)
            cur.execute("TRUNCATE TABLE olap.ml_demand_forecast;")
            cur.execute("TRUNCATE TABLE olap.ml_model_metrics;")

            f_tuples = [
                (
                    r.forecast_date,
                    r.year_month,
                    r.borough,
                    r.time_of_day,
                    int(r.is_weekend),
                    int(r.is_holiday),
                    r.forecast_scope,
                    None if pd.isna(r.actual_trips) else int(r.actual_trips),
                    int(r.predicted_trips),
                    None if pd.isna(r.actual_revenue) else round(float(r.actual_revenue), 2),
                    round(float(r.predicted_revenue), 2),
                    r.model_name,
                )
                for r in forecast_df.itertuples(index=False)
            ]
            execute_values(
                cur,
                """
                INSERT INTO olap.ml_demand_forecast (
                    forecast_date, year_month, borough, time_of_day,
                    is_weekend, is_holiday, forecast_scope,
                    actual_trips, predicted_trips, actual_revenue, predicted_revenue, model_name
                ) VALUES %s;
                """,
                f_tuples,
                page_size=1000,
            )

            m_tuples = [
                (
                    m["target_name"],
                    m["model_name"],
                    int(m["train_rows"]),
                    int(m["test_rows"]),
                    round(m["mae"], 4),
                    round(m["rmse"], 4),
                    round(m["r2"], 4),
                    bool(m["is_selected"]),
                )
                for m in metrics_rows
            ]
            execute_values(
                cur,
                """
                INSERT INTO olap.ml_model_metrics (
                    target_name, model_name, train_rows, test_rows,
                    mae, rmse, r2, is_selected
                ) VALUES %s;
                """,
                m_tuples,
            )
            cur.execute(
                "GRANT SELECT ON olap.ml_demand_forecast, olap.ml_model_metrics TO bi_readonly;"
            )


def run_training(allow_partial: bool = False, horizon_days: int = 31):
    conn = _get_conn()
    try:
        df = load_aggregated_daily_series(conn)
        min_d, max_d = df["full_date"].min(), df["full_date"].max()
        print(f"[ml_forecast] Loaded aggregated series: {len(df):,} rows ({min_d.date()} -> {max_d.date()})")

        # Bỏ 7 ngày đầu tiên chưa có lag_7d đầy đủ
        model_df = df.dropna(subset=FEATURE_COLUMNS_NUM).copy()

        cutoff = pd.Timestamp("2024-07-01")
        if max_d >= pd.Timestamp("2024-12-01"):
            train_df = model_df[model_df["full_date"] < cutoff].copy()
            test_df = model_df[model_df["full_date"] >= cutoff].copy()
        elif allow_partial:
            unique_dates = sorted(model_df["full_date"].unique())
            split_idx = max(1, int(len(unique_dates) * 0.75))
            split_date = unique_dates[split_idx]
            train_df = model_df[model_df["full_date"] < split_date].copy()
            test_df = model_df[model_df["full_date"] >= split_date].copy()
            print(f"[ml_forecast] --allow-partial active: split at {pd.Timestamp(split_date).date()}")
        else:
            raise RuntimeError(
                f"Dữ liệu hiện chỉ tới {max_d.date()} (chưa đủ 24 tháng tới 2024-12). "
                "Đợi nạp xong 24 tháng hoặc chạy thử với cờ --allow-partial."
            )

        best_trips, trips_metrics = _train_and_select(train_df, test_df, "actual_trips")
        best_rev, rev_metrics = _train_and_select(train_df, test_df, "actual_revenue")

        for m in trips_metrics + rev_metrics:
            tag = "SELECTED" if m["is_selected"] else "baseline"
            print(
                f"  [{m['target_name']}] {m['model_name']} ({tag}): "
                f"MAE={m['mae']:,.2f}, RMSE={m['rmse']:,.2f}, R2={m['r2']:.4f}"
            )

        model_label = f"trips:{best_trips['model_name']}|rev:{best_rev['model_name']}"

        backtest_df = pd.DataFrame({
            "forecast_date": test_df["full_date"].dt.date,
            "year_month": test_df["full_date"].dt.strftime("%Y-%m"),
            "borough": test_df["borough"],
            "time_of_day": test_df["time_of_day"],
            "is_weekend": test_df["is_weekend"],
            "is_holiday": test_df["is_holiday"],
            "forecast_scope": "BACKTEST",
            "actual_trips": test_df["actual_trips"].astype("int64"),
            "predicted_trips": np.round(best_trips["pred"]).astype("int64"),
            "actual_revenue": np.round(test_df["actual_revenue"], 2),
            "predicted_revenue": np.round(best_rev["pred"], 2),
            "model_name": model_label,
        })

        future_df = _forecast_future_horizon(
            df,
            best_trips["pipeline"],
            best_rev["pipeline"],
            model_label=model_label,
            horizon_days=horizon_days,
        )

        combined_df = pd.concat([backtest_df, future_df], ignore_index=True)
        _save_to_postgres(conn, combined_df, trips_metrics + rev_metrics)
        print(
            f"[ml_forecast] Saved {len(backtest_df):,} BACKTEST + {len(future_df):,} FUTURE rows "
            f"to olap.ml_demand_forecast."
        )
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--allow-partial", action="store_true", help="Cho phép chạy thử khi chưa đủ 24 tháng")
    parser.add_argument("--horizon-days", type=int, default=31, help="Số ngày dự báo tương lai (mặc định 31 ngày)")
    args = parser.parse_args()
    run_training(allow_partial=args.allow_partial, horizon_days=args.horizon_days)
