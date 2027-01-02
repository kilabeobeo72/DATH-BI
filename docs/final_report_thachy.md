# Báo cáo Phần 3 (Giai đoạn Final) — Phần phụ trách của Thạch Ý (`23120411`)

**Môn học:** CSC12107 – Hệ thống thông tin phục vụ Trí tuệ Kinh doanh (BI)  
**Thành viên phụ trách:** Thạch Ý (`23120411`)  
**Nhánh Git:** `y/final-ingestion-copilot` (đã đồng bộ trên nền `origin/main`)

---

## 1. Tối ưu Luồng Ingestion & Phối hợp Automation ETL (`mage_project/`, `sql/init/`)

Trong Giai đoạn Final, ngoài bộ khung Ingestion giai đoạn 2, thành viên phụ trách đã nâng cấp luồng đọc – chuẩn hóa – nạp dữ liệu quy mô 24 tháng (`2023–2024`, định dạng Parquet) và tích hợp cơ chế vận hành tự động an toàn:

1. **Quét tệp & Hỗ trợ biến `cet_override` phục vụ demo Incremental:**
   - Hoàn thiện hàm `parse_cet_override()` trong `mage_project/data_loaders/load_watermark_and_cet.py` và cập nhật `mage_project/data_loaders/extract_parquet_landing.py`, cho phép truyền tham số `cet_override` (`YYYY-MM-DD HH:MM:SS`, `YYYY-MM-DD` hoặc `AUTO`) tại runtime hoặc biến môi trường `CET_OVERRIDE` để đóng băng mốc `CET` phục vụ kiểm chứng cửa sổ `LSET < file_mtime <= CET`.
   - Chuẩn hóa dữ liệu nguồn 24 tháng trong `data/landing/2023` và `data/landing/2024` (bổ sung tệp `yellow_tripdata_2023-10.parquet` dung lượng `56.27 MB`, `3,522,285` dòng; loại bỏ bản sao trùng lắp nằm nhầm thư mục), tự động loại bỏ các tệp `green_tripdata_*` và bỏ qua thư mục lưu trữ `data/archive/`.
   - Hỗ trợ phân đợt theo biến `batch_size` và ghi nhận số tệp còn chờ (`remaining_files`) giúp nạp ổn định lượng dữ liệu lớn.

2. **Tối ưu bộ nhớ RAM & tốc độ nạp vào PostgreSQL Staging:**
   - Tại `mage_project/transformers/prepare_staging_batch.py` và `mage_project/data_exporters/export_to_staging.py`: áp dụng kỹ thuật **column projection** chỉ đọc đúng các cột nguồn cần thiết từ file Parquet qua PyArrow, xử lý theo từng khối (`chunk_size = 150,000` dòng) kết hợp giải phóng bộ nhớ `gc.collect()` và tối ưu vectorized cho cột `store_and_fwd_flag`.
   - Sử dụng `SET LOCAL synchronous_commit = OFF` trong phạm vi transaction tầng Staging trước khi chạy `COPY stage.stg_yellow_trips ... FROM STDIN` để tăng thông lượng nạp dữ liệu tạm.

3. **Cơ chế dọn tệp nguồn an toàn (`Archive`) & Lập lịch tự động (`triggers.yaml`):**
   - Bổ sung hàm `archive_landing_files()` chuyển tệp nguồn đã xử lý thành công sang `data/archive/` (giữ nguyên cấu trúc năm `2023/`, `2024/`) tại `commit_watermark_log.py` (chạy ở chế độ mặc định `after_commit` khi bảng Fact và toàn bộ `dbt test` đã xác nhận thành công, khi bật `archive_files=true`).
   - Phối hợp hoàn thiện tệp cấu hình lập lịch `mage_project/pipelines/etl_taxi_trips/triggers.yaml` gồm 5 trigger (`daily_taxi_incremental_schedule`, `monthly_taxi_incremental_schedule`, `manual_full_load_batch`, `manual_incremental_once`, và `demo_incremental_cet_override` có sẵn tham số `cet_override` và `run_olap: true`).

4. **Index hiệu năng & Phân quyền bảo mật Database (`sql/init/04_init_dds_indexes.sql`):**
   - Hợp nhất và triển khai bộ 10 index trên `dds.fact_taxitrip` (`pickup_date_key`, `dropoff_date_key`, `pickup_time_key`, `pickup_location_key`, `dropoff_location_key`, `payment_type_key`, `vendor_key`, `rate_code_key`, `batch_id`, và composite index `(pickup_date_key, pickup_location_key)`) cùng 2 index trên `ctrl.quarantine_log` (`batch_id`, `source_file`).
   - Thiết lập role chỉ đọc **`bi_readonly`** chỉ cấp quyền `USAGE` và `SELECT` trên 2 schema `dds` và `olap`, thu hồi toàn bộ quyền trên `public`, `ctrl`, `stage`, đồng thời đặt `default_transaction_read_only = on` và `statement_timeout = '15000'` ở cấp độ PostgreSQL role.

---

## 2. Bonus B: Chatbot BI Giới hạn Phạm vi & Chống Hallucination 5 Lớp (`copilot/`)

Hệ thống trợ lý phân tích dữ liệu (**NYC Yellow Taxi BI Copilot**) được xây dựng tại thư mục `copilot/` với kiến trúc **5 lớp phòng vệ nối tiếp** nhằm loại bỏ hoàn toàn tình trạng suy đoán sai lệch (Hallucination) và đảm bảo an toàn dữ liệu:

* **Lớp 1 — Scope Guardrail (`copilot/scope_guard.py`):**  
  Chỉ tiếp nhận câu hỏi thuộc **5 nhóm chủ đề** của đồ án: (1) Thời gian & Quận (`CB1`, `CB2`, `CB4`, `MR1`, `MR5`, `OLAP`), (2) Thanh toán, Tiền boa, Biểu cước & Vendor (`CB6–CB8`, `MR4`), (3) Tuyến đường & Khu vực đón/trả (`MR3`, `MR5a`), (4) Vận tốc, Cự ly, Nhóm khách & Khung giờ (`CB3`, `CB5`, `MR2`), và (5) Dự báo ML (`olap.ml_demand_forecast`, `olap.ml_model_metrics`). Các câu hỏi ngoài miền (thời tiết, giá vàng, Green Taxi, Uber/FHV), sai phạm vi năm (`2019`, `2022`, `2026`, hoặc `2025` đối với truy vấn dữ liệu lịch sử) hay có dấu hiệu SQL/Prompt Injection đều bị từ chối ngay tại Lớp 1 trước khi gọi LLM hoặc chạm tới DB.

* **Lớp 2 — Role Chỉ đọc `bi_readonly` & SQL AST Guard (`copilot/db.py`, `copilot/sql_guard.py`):**  
  Mọi câu truy vấn (kể cả khi sinh qua Gemini NL2SQL) bắt buộc đi qua bộ phân tích cây cú pháp trừu tượng AST (`sqlglot` dialect PostgreSQL): chỉ chấp nhận **1 câu lệnh `SELECT`/`UNION` duy nhất**, cấm tuyệt đối SQL comment (`--`, `/* */`), từ khóa DML/DDL/hệ thống (`DELETE`, `UPDATE`, `DROP`, `INSERT`, `TRUNCATE`, `pg_sleep`, `SELECT ... INTO`, `FOR UPDATE`), bắt buộc ghi rõ schema thuộc whitelist `dds.*` / `olap.*` (cấm hoàn toàn `ctrl.*`, `stage.*`, `pg_catalog`, `information_schema`), và tự động gắn/hạ ngưỡng an toàn `LIMIT <= 50`. Phiên kết nối PostgreSQL cũng ép dùng user `bi_readonly` với `readonly=True`.

* **Lớp 3 — Grounded Generation & Kiểm định số thực tế (`copilot/templates.py`, `copilot/grounding.py`):**  
  Ưu tiên khớp bộ Template SQL chuẩn cho các KPI `CB1–CB8`, `MR1–MR5`, 5 bảng OLAP Cube (`cube_taxi_time_geo`, `cube_taxi_service_profile`, `cube_taxi_route_top`, `cube_taxi_time_detail`, `cube_taxi_time_slot`) và 2 bảng Bonus A (`ml_demand_forecast`, `ml_model_metrics`). Trường hợp kết quả trả về `0` dòng hoặc bảng Bonus A chưa được nạp dữ liệu, hệ thống từ chối suy đoán. Mọi đoạn diễn giải tiếng Việt do Gemini (`gemini-3.5-flash-lite`) sinh ra đều phải qua hàm `verify_numeric_grounding()` đối chiếu từng con số với tập số trong bảng kết quả từ PostgreSQL; nếu phát hiện bất kỳ con số lạ không có căn cứ, hệ thống tự động loại bỏ và thay bằng bản tóm tắt trực tiếp từ bảng dữ liệu SQL.

* **Lớp 4 — Minh bạch chứng cứ trên Giao diện Streamlit (`copilot/app.py`):**  
  Mỗi câu trả lời hợp lệ luôn hiển thị bắt buộc đầy đủ 3 khối kiểm chứng: **(1) Tóm tắt Insight đã đối soát PostgreSQL**, **(2) Câu lệnh SQL đã thực thi (`bi_readonly`)**, và **(3) Bảng dữ liệu gốc từ PostgreSQL** (kèm thanh dấu vết `audit_trace` từng lớp và biểu đồ Altair phụ trợ).

* **Lớp 5 — Bộ kiểm thử tự động & Thực nghiệm E2E (`tests/`):**  
  * **Kiểm thử đơn vị & bảo mật (`pytest`):** Đạt **38/38 PASS** (`33` test cases tại `tests/test_copilot_grounding.py` cho Chatbot 5 lớp + `5` test cases tại `tests/test_mage_ingestion.py` cho Schema Drift, Ingestion Window, LSET/CET, `cet_override` và Archive) trên cả Windows Python 3.13 và trong container `nyc_taxi_mage` (Python 3.10).
  * **Kiểm thử thực tế trên Docker (`PostgreSQL 16 + Mage + dbt`):** Nạp thực nghiệm thành công dữ liệu 4 tháng đầu năm 2023 với `12,672,737` bản ghi thô phân luồng vào `12,345,656` dòng `dds.fact_taxitrip` + `327,081` dòng `ctrl.quarantine_log` (sai lệch đối soát `0`), vượt qua `44/44` dbt data tests, dựng đủ 5 bảng `olap.cube_*` vượt qua `assert_olap_cubes_reconcile_fact`, kiểm chứng `bi_readonly` bị từ chối khi truy cập `ctrl` hoặc chạy `DELETE`, và kiểm thử trực quan giao diện Chrome (`http://localhost:8501`) truy vấn thật không lỗi console/page.
