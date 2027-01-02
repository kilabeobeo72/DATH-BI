# Báo cáo Giai đoạn Final — Phần phụ trách của Đào Trung Kiên (`23120055`)

**Học phần:** CSC12107 – Hệ thống thông tin phục vụ Trí tuệ Kinh doanh (2026–2027)  
**Thành viên phụ trách:** Đào Trung Kiên (`23120055` — Nhóm trưởng)  
**Phạm vi phụ trách:** Hạ tầng Docker & Schema Contract, 8 bảng Dimension, Automation Trigger & Index/Read-only DB, Nạp sản xuất đủ 24 tháng (`2023–2024`), và Bonus A — Mô hình ML Dự báo nhu cầu & doanh thu (`ml_forecast/`).

---

## 1. Hạ tầng Docker, Schema Contract & 8 Bảng Dimension (Giai đoạn 2 + Final)

* **Kiến trúc Docker Compose ([`docker-compose.yml`](../docker-compose.yml)):**
  * `nyc_taxi_postgres` (`postgres:16-alpine`): Lưu trữ Kho dữ liệu trên 4 schema tách biệt (`ctrl`, `stage`, `dds`, `olap`), tự động chạy DDL khởi tạo tại `sql/init/`.
  * `nyc_taxi_mage` (build từ `Dockerfile`): Mage.ai Orchestrator tích hợp `dbt-postgres==1.8.2`, `pyarrow`, `pandas`, `psycopg2-binary`, `scikit-learn`, `sqlglot`, `pytest`; mount đồng bộ `mage_project/`, `dbt_project/`, `ml_forecast/`, `copilot/`, `sql/`, `tests/`, `data/`.
* **Schema Contract & 8 Dimension tĩnh (`sql/init/03_init_dds_tables.sql`, `mage_project/transformers/load_static_dims.py`):**
  * `dds.dim_date` (`732` dòng: `2023-01-01` → `2025-01-01`, hỗ trợ chuyến xuyên đêm `31/12/2024 → 01/01/2025`).
  * `dds.dim_time` (`1,440` dòng: `00:00` → `23:59`, kèm `time_of_day` và `peak_hour_category`).
  * `dds.dim_location` (`265` khu vực từ `taxi_zone_lookup.csv`), `dds.dim_vendor` (gồm cả mã `99` `OTHER`), `dds.dim_paymenttype` (`0..6`), `dds.dim_ratecode` (`1..6, 99`), `dds.dim_passengergroup` (gồm nhóm `4` cho `passenger_count = 0`), và `dds.dim_distanceband` (`5` dải cự ly).

---

## 2. Automation ETL, Tối ưu DB & Nạp thực tế Đủ 24 Tháng (Giai đoạn Final)

1. **Lập lịch tự động (`mage_project/pipelines/etl_taxi_trips/triggers.yaml`):**
   * Phối hợp cùng TV2 hoàn thiện 5 trigger (`daily_taxi_incremental_schedule` cron `0 2 * * *` ACTIVE, `monthly_taxi_incremental_schedule`, `manual_full_load_batch`, `manual_incremental_once`, `demo_incremental_cet_override` chạy thử cửa sổ `(LSET, CET]`).
2. **Tối ưu Index & Role bảo mật (`sql/init/04_init_dds_indexes.sql`):**
   * Đánh B-Tree index cho các cột khóa ngoại & cột batch/source trên `dds.fact_taxitrip` (`10` index hợp nhất cùng TV2) và `ctrl.quarantine_log` (`2` index).
   * Khởi tạo role chỉ đọc `bi_readonly` chỉ được phép `SELECT` trên schema `dds` và `olap`, khóa toàn quyền trên `ctrl`, `stage`, `public`, đặt `default_transaction_read_only = on` và `statement_timeout = '15000'`.
3. **Xử lý lỗi biên làm tròn dữ liệu thực tế & Kết quả nạp đủ 24 tháng (`2023-01 → 2024-12`):**
   * Khi nạp thực tế tới tháng `2023-10.parquet`, phát hiện 1 bản ghi biên làm tròn vận tốc (`2.10` dặm / `1.483` phút → `84.94 mph` ở Stage nhưng sau `ROUND(..., 2)` lưu `1.48` phút thành `85.14 mph` ở Fact). Đã cập nhật [`stg_yellow_trips_clean.sql`](../dbt_project/models/staging/stg_yellow_trips_clean.sql) để kiểm tra `DURATION_INVALID`, `DISTANCE_INVALID`, và `implied_speed_mph` trên đúng giá trị làm tròn 2 chữ số thập phân.
   * **Tổng sản lượng nạp thật đủ 24/24 tệp Parquet (`LOAD STATUS = LOADED`):**
     * `dds.fact_taxitrip`: **`76,555,877` dòng** sạch.
     * `ctrl.quarantine_log`: **`2,924,069` dòng** dị thường (tổng đối soát = `79,479,946` bản ghi).
     * Toàn bộ **5 bảng OLAP Cube** (`cube_taxi_time_geo`: `13,590`; `cube_taxi_service_profile`: `10,395`; `cube_taxi_route_top`: `690,642`; `cube_taxi_time_detail`: `772,381`; `cube_taxi_time_slot`: `76,598`) vượt qua **`assert_olap_cubes_reconcile_fact` (`PASS`)** và **`sql/olap/05_olap_operations.sql` (`diff = 0`)**.

---

## 3. Bonus A: Mô hình Machine Learning Dự báo Nhu cầu & Doanh thu (`ml_forecast/`)

* **Hạt tổng hợp & Đặc trưng (`ml_forecast/features.py`):**
  * Gom dữ liệu từ `dds.fact_taxitrip` theo từng ngày × quận (`borough <> 'Unknown'`) × buổi trong ngày (`Đêm`, `Sáng`, `Trưa`, `Chiều`, `Tối`), điền đầy lưới ngày liên tục (`21,930` dòng cho `2023-01-01 → 2024-12-31`).
  * Sinh 12 đặc trưng đầu vào không rò rỉ tương lai (`month_number`, `day_number_of_week`, `is_weekend`, `is_holiday` theo lịch lễ New York, `lag_1d_*`, `lag_7d_*`, `rolling_7d_avg_*`).
* **Huấn luyện Out-of-Time Split & Dự báo cuốn chiếu (`ml_forecast/train_forecast.py`):**
  * Tập huấn luyện (`Train`): `2023-01-01 → 2024-06-30` (18 tháng đầu); tập đối chứng (`BACKTEST`): `2024-07-01 → 2024-12-31` (6 tháng cuối, `5,520` dòng).
  * So sánh `Ridge_Baseline` và `HistGradientBoostingRegressor`:
    * `actual_trips`: `HistGradientBoosting` đạt **`MAE = 369.43`, `RMSE = 1,068.83`, `R² = 0.9797`** (vượt `Ridge_Baseline`: `MAE = 511.93`, `R² = 0.9642`).
    * `actual_revenue`: `HistGradientBoosting` đạt **`MAE = 11,499.89`, `RMSE = 29,441.32`, `R² = 0.9748`** (vượt `Ridge_Baseline`: `MAE = 15,578.45`, `R² = 0.9564`).
  * Dự báo cuốn chiếu 31 ngày tương lai (`FUTURE`: `2025-01-01 → 2025-01-31`, `930` dòng), lưu vào `olap.ml_demand_forecast` (`6,450` dòng) và `olap.ml_model_metrics` (`4` dòng), cấp quyền `SELECT` cho `bi_readonly` và vượt qua kiểm thử [`ml_forecast/evaluate_check.py`](../ml_forecast/evaluate_check.py).
