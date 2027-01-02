# Đồ án Thực hành CSC12107 — Kho Dữ liệu & Hệ thống BI NYC Yellow Taxi (2023–2024)

Kho lưu trữ đồ án thực hành môn **Hệ thống thông tin phục vụ Trí tuệ Kinh doanh (`CSC12107`)**, xử lý trọn bộ **24 tháng dữ liệu giao dịch NYC Yellow Taxi (`2023-01` → `2024-12`)** kèm phân tích OLAP, mô hình ML dự báo nhu cầu (Bonus A) và Chatbot BI chống Hallucination (Bonus B).

---

## 1. Kiến trúc Hệ thống

```text
Source (24 Parquet + taxi_zone_lookup.csv + taxi_zones.zip)
   │
   ▼  [Mage.ai: load_watermark_and_cet -> extract_parquet_landing -> prepare_staging_batch -> export_to_staging]
Staging (stage.stg_yellow_trips)
   │
   ▼  [dbt Core: stg_yellow_trips_clean]
   ├──► Control & Quarantine (ctrl.quarantine_log, ctrl.etl_watermark, ctrl.etl_run_log, ctrl.processed_files)
   └──► DDS Star Schema (8 dds.dim_* + dds.fact_taxitrip)
          │
          ├──► OLAP Schema (dbt run_dbt_olap): 5 bảng olap.cube_* + 5 phép toán OLAP
          ├──► Bonus A (ml_forecast/): olap.ml_demand_forecast & olap.ml_model_metrics
          ├──► Bonus B (copilot/): Chatbot BI 5 lớp kết nối bi_readonly (Streamlit + Gemini)
          └──► Power BI Dashboard (powerbi/ — đang hoàn thiện ở nhánh TV4)
```

---

## 2. Cấu trúc Thư mục Dự án

```text
DATH BI/
├── copilot/                      # Bonus B: Chatbot BI chống Hallucination 5 lớp (Streamlit)
├── data/
│   ├── landing/                  # 24 tệp yellow_tripdata_2023-*.parquet & 2024-*.parquet
│   ├── archive/                  # Thư mục lưu tệp nguồn đã nạp (khi bật archive_files=true)
│   └── lookup/                   # taxi_zone_lookup.csv & taxi_zones.zip
├── dbt_project/
│   ├── models/staging/           # stg_yellow_trips_clean.sql (làm sạch & ánh xạ 11 FK)
│   ├── models/dds/               # fact_taxitrip.sql (delete+insert theo batch_id)
│   ├── models/control/           # quarantine_log.sql
│   ├── models/olap/              # 5 OLAP Cubes: time_geo, service_profile, route_top, time_detail, time_slot
│   └── tests/                    # Bộ dbt tests + assert_olap_cubes_reconcile_fact.sql
├── docs/                         # Báo cáo giai đoạn 2, tài liệu ML vấn đáp & báo cáo Final từng thành viên
├── mage_project/                 # Pipeline Mage.ai (etl_load_dimensions, etl_taxi_trips) & triggers.yaml
├── ml_forecast/                  # Bonus A: features.py, train_forecast.py, evaluate_check.py
├── sql/
│   ├── init/                     # 01_init_schemas.sql -> 04_init_dds_indexes.sql (Indexes + bi_readonly)
│   ├── olap/                     # 05_olap_operations.sql (Roll-up, Drill-down, Slice, Dice, Pivot)
│   └── verify/                   # 04_verify_queries.sql (đối soát & CB1–CB8, MR1–MR5)
├── tests/                        # Kiểm thử tự động Mage Ingestion, ML Forecast & Copilot 5 lớp
├── Dockerfile
├── docker-compose.yml
└── .env.example
```

---

## 3. Quy ước & Kết quả Nạp Thực tế 24 Tháng

* **4 Schema chuẩn (chữ thường):** `ctrl`, `stage`, `dds`, `olap`.
* **Quy ước làm sạch nhất quán:**
  * `passenger_count = 0` hoặc `NULL` → chuẩn hóa về `0`, map `passenger_group_key = 4` (*Chưa xác định*); chỉ quarantine `< 0` hoặc `> 9`.
  * Chuyến xuyên đêm `31/12/2024 → 01/01/2025`: `dds.dim_date` có **732 dòng** (`2023-01-01` → `2025-01-01`).
  * `total_amount >= 0` với `payment_type IN (3, 4)`; còn lại bắt buộc `> 0`.
  * Kiểm tra vận tốc, cự ly, thời lượng tại `stg_yellow_trips_clean.sql` dùng giá trị `ROUND(..., 2)` khớp kiểu lưu của `dds.fact_taxitrip`.
* **Cơ chế Incremental Watermark:** Lấy `CET` ngay đầu pipeline (hỗ trợ `cet_override`), lọc `(LSET, CET]` kết hợp `ctrl.processed_files`, chỉ cập nhật `LSET = CET` ở block cuối `commit_watermark_log`.
* **Kết quả kiểm chứng đủ 24 tháng (`2023-01` → `2024-12`):**
  * `dds.fact_taxitrip`: **`76,555,877` dòng** sạch | `ctrl.quarantine_log`: **`2,924,069` dòng** lỗi.
  * 5 OLAP Cubes vượt qua `assert_olap_cubes_reconcile_fact` (`PASS`) và `sql/olap/05_olap_operations.sql` (`diff = 0`).
  * Bonus A (`ml_forecast`): `HistGradientBoosting` đạt **`R² = 0.9797`** (`actual_trips`, `MAE = 369.43`) và **`R² = 0.9748`** (`actual_revenue`, `MAE = 11,499.89`), xuất **`6,450` dòng** (`5,520 BACKTEST` + `930 FUTURE 01/2025`) vào `olap.ml_demand_forecast`.

---

## 4. Hướng dẫn Khởi chạy & Kiểm thử

1. **Cấu hình môi trường:**
   ```bash
   cp .env.example .env
   # Cập nhật mật khẩu Postgres (POSTGRES_PORT=5433 trên host Windows nếu máy đã cài Postgres cục bộ ở cổng 5432)
   # và điền GEMINI_API_KEY nếu dùng Gemini NL2SQL cho Bonus B Chatbot
   ```
2. **Dựng & cập nhật container Docker:**
   ```bash
   docker compose up -d --build
   ```
   *Truy cập Mage UI:* `http://localhost:6789`

3. **Áp dụng lại Index & Role `bi_readonly` (nếu dùng lại volume `postgres_data` cũ):**
   ```powershell
   Get-Content sql/init/04_init_dds_indexes.sql -Raw | docker exec -i nyc_taxi_postgres psql -U bi_admin -d nyc_taxi_dw -f -
   ```

4. **Chạy Bonus A — Huấn luyện & kiểm tra ML Forecast:**
   ```bash
   docker exec -e PYTHONPATH=/home/src nyc_taxi_mage python -m ml_forecast.train_forecast
   docker exec -e PYTHONPATH=/home/src nyc_taxi_mage python -m ml_forecast.evaluate_check
   ```

5. **Chạy Bonus B — Chatbot BI Copilot (Streamlit):**
   ```bash
   pip install -r copilot/requirements.txt
   streamlit run copilot/app.py
   ```
   *(Kiểm tra `POSTGRES_PORT` trong `.env` trỏ đúng cổng Postgres đang mở trên host, ví dụ `5433`.)*

6. **Chạy bộ kiểm thử tự động:**
   ```bash
   docker exec -e PYTHONPATH=/home/src nyc_taxi_mage python -m pytest /home/src/tests -v
   ```

---

## 5. Phân công & Tiến độ Thành viên (Giai đoạn Final)

| Thành viên | MSSV | Nhiệm vụ chính | Trạng thái trên `main` |
| :--- | :---: | :--- | :---: |
| **Đào Trung Kiên** | 23120055 | Docker Compose, Schema Contract, 8 Dimensions, Automation Trigger (`triggers.yaml`), Index & `bi_readonly`, Nạp đủ 24 tháng, Bonus A (`ml_forecast/`) | **Đã hoàn tất** |
| **Thạch Ý** | 23120411 | Mage Ingestion tối ưu (`cet_override`, projection, `archive`), `04_init_dds_indexes.sql`, Bonus B Chatbot BI 5 lớp (`copilot/`) & `tests/` | **Đã hoàn tất** |
| **Huỳnh Võ Đại Dương** | 23120033 | `stg_yellow_trips_clean`, `fact_taxitrip`, `quarantine_log`, 5 OLAP Cubes (`dbt`), `run_dbt_olap`, `05_olap_operations.sql` | **Đã hoàn tất** |
| **Phạm Ngọc Thanh** | 23120087 | Power BI Dashboard (`.pbix`), TopoJSON (`MR5a`), giao diện UI tổng hợp (từ mini project), cập nhật số liệu 24 tháng & Báo cáo Final | **Đang hoàn thiện** |
