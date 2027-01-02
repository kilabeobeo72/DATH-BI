"""Kiểm thử đơn vị cho module Bonus A (ml_forecast/) không phụ thuộc database."""

from datetime import date
import os
import sys
import unittest

import pandas as pd

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from ml_forecast.features import (
    FEATURE_COLUMNS_NUM,
    add_calendar_and_lag_features,
    get_ny_holidays,
)
from ml_forecast.train_forecast import _forecast_future_horizon, _train_and_select


class TestMLForecast(unittest.TestCase):
    def test_ny_holidays_contains_fixed_and_floating(self):
        holidays = get_ny_holidays([2024, 2025])
        self.assertIn(date(2024, 1, 1), holidays)
        self.assertIn(date(2024, 7, 4), holidays)
        self.assertIn(date(2024, 11, 28), holidays)  # Thanksgiving 2024
        self.assertIn(date(2025, 1, 20), holidays)   # MLK Day 2025

    def test_lag_features_prevent_future_leakage(self):
        dates = pd.date_range("2024-01-01", "2024-01-10", freq="D")
        df = pd.DataFrame({
            "full_date": dates,
            "borough": ["Manhattan"] * len(dates),
            "time_of_day": ["Tối"] * len(dates),
            "actual_trips": list(range(100, 110)),
            "actual_revenue": [float(x * 20) for x in range(100, 110)],
        })
        feat = add_calendar_and_lag_features(df)

        # Ngày 2024-01-08 (index 7): lag_1d = 106, lag_7d = 100, rolling_7d_avg = TB(100..106) = 103.0
        row_8 = feat.loc[feat["full_date"] == pd.Timestamp("2024-01-08")].iloc[0]
        self.assertEqual(row_8["lag_1d_trips"], 106.0)
        self.assertEqual(row_8["lag_7d_trips"], 100.0)
        self.assertAlmostEqual(row_8["rolling_7d_avg_trips"], 103.0, places=5)

    def test_train_select_and_recursive_future_forecast(self):
        dates = pd.date_range("2024-01-01", "2024-02-20", freq="D")
        rows = []
        for idx, d in enumerate(dates):
            for b, base_trips in (("Manhattan", 10000), ("Queens", 2000)):
                trips = base_trips + (idx % 7) * 150
                rows.append({
                    "full_date": d,
                    "borough": b,
                    "time_of_day": "Tối",
                    "actual_trips": trips,
                    "actual_revenue": float(trips * 25.0),
                })

        df = add_calendar_and_lag_features(pd.DataFrame(rows))
        model_df = df.dropna(subset=FEATURE_COLUMNS_NUM).copy()
        train_df = model_df[model_df["full_date"] < pd.Timestamp("2024-02-05")].copy()
        test_df = model_df[model_df["full_date"] >= pd.Timestamp("2024-02-05")].copy()

        best_trips, trips_metrics = _train_and_select(train_df, test_df, "actual_trips")
        best_rev, rev_metrics = _train_and_select(train_df, test_df, "actual_revenue")

        self.assertEqual(len(trips_metrics), 2)
        self.assertEqual(len(rev_metrics), 2)
        self.assertEqual(sum(1 for m in trips_metrics if m["is_selected"]), 1)
        self.assertTrue((best_trips["pred"] >= 0).all())

        future_df = _forecast_future_horizon(
            df,
            best_trips["pipeline"],
            best_rev["pipeline"],
            model_label=f"trips:{best_trips['model_name']}|rev:{best_rev['model_name']}",
            horizon_days=3,
        )
        self.assertEqual(len(future_df), 6)  # 3 ngày x 2 quận x 1 buổi
        self.assertTrue((future_df["forecast_scope"] == "FUTURE").all())
        self.assertTrue(future_df["actual_trips"].isna().all())
        self.assertTrue((future_df["predicted_trips"] >= 0).all())


if __name__ == "__main__":
    unittest.main()
