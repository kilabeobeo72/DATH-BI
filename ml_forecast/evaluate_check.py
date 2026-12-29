"""Bước 3.3: Kiểm tra chất lượng đầu ra của bảng dự báo olap.ml_demand_forecast & olap.ml_model_metrics."""

import os
import psycopg2


def main():
    conn = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "postgres"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "nyc_taxi_dw"),
        user=os.getenv("POSTGRES_USER", "bi_admin"),
        password=os.getenv("POSTGRES_PASSWORD", "bi_admin_2026"),
    )
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT forecast_scope, COUNT(*), MIN(forecast_date), MAX(forecast_date)
                FROM olap.ml_demand_forecast
                GROUP BY forecast_scope
                ORDER BY forecast_scope;
            """)
            scope_rows = cur.fetchall()
            assert len(scope_rows) == 2, f"Thiếu BACKTEST hoặc FUTURE trong olap.ml_demand_forecast: {scope_rows}"

            cur.execute("""
                SELECT COUNT(*)
                FROM olap.ml_demand_forecast
                WHERE predicted_trips < 0 OR predicted_revenue < 0;
            """)
            neg_cnt = cur.fetchone()[0]
            assert neg_cnt == 0, f"Phát hiện {neg_cnt} dòng dự báo âm!"

            cur.execute("""
                SELECT target_name, model_name, mae, rmse, r2, is_selected
                FROM olap.ml_model_metrics
                ORDER BY target_name, is_selected DESC;
            """)
            metrics = cur.fetchall()
            assert len(metrics) == 4, f"Cần đủ 4 dòng so sánh 2 mô hình x 2 target, hiện có {len(metrics)}"

            print("=== KIỂM CHỨNG ML FORECAST THÀNH CÔNG ===")
            for s in scope_rows:
                print(f"  Scope={s[0]}: {s[1]:,} rows ({s[2]} -> {s[3]})")
            for m in metrics:
                mark = "SELECTED" if m[5] else "baseline"
                print(f"  [{m[0]}] {m[1]} ({mark}): MAE={m[2]:,.2f}, RMSE={m[3]:,.2f}, R2={m[4]:.4f}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
