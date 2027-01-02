# Tài liệu ôn Vấn đáp Bonus A — Mô hình ML Dự báo Nhu cầu & Doanh thu (`ml_forecast/`)

*(Dựa theo lưu ý vấn đáp của giảng viên trong Seminar Notion: nắm chắc Input, Output, Dữ liệu Train/Test, Cơ chế thuật toán và Luồng Inference).*

---

## 1. Mục tiêu bài toán & Output là gì?
* **Bài toán:** Dự báo theo từng ngày cho mỗi cặp **(Quận `borough`, Buổi trong ngày `time_of_day`)**:
  1. `predicted_trips`: Tổng số chuyến taxi dự kiến.
  2. `predicted_revenue`: Tổng doanh thu dự kiến (USD).
* **Ứng dụng thực tế:** Hỗ trợ điều phối số lượng xe tập trung đúng quận và đúng buổi trong ngày (ví dụ tối cuối tuần ở Manhattan so với sáng ở Queens) và ước lượng dòng tiền.
* **Bảng lưu kết quả trong PostgreSQL (`olap.ml_demand_forecast`) gồm 2 phạm vi (`forecast_scope`):**
  * **`BACKTEST` (`2024-07-01 → 2024-12-31`):** Vừa có giá trị thật (`actual_*`), vừa có giá trị dự báo (`predicted_*`) để đối chứng sai số trên Power BI.
  * **`FUTURE` (`2025-01-01 → 2025-01-31`):** Dự báo **31 ngày tương lai thực sự** chưa có dữ liệu phát sinh (`actual_*` là `NULL`).

---

## 2. Input (Đặc trưng đầu vào) gồm những gì?
Dữ liệu được tổng hợp từ `dds.fact_taxitrip` kết nối với `dds.dim_date`, `dds.dim_time`, `dds.dim_location` (bỏ nhóm `Unknown` để tránh nhiễu vùng không xác định):
* **Nhóm Lịch & Thời gian:** `month_number` (1–12), `day_number_of_week` (1–7), `is_weekend` (0/1), `is_holiday` (0/1 theo ngày lễ New York).
* **Nhóm Không gian & Khung giờ:** `borough` (7 vùng), `time_of_day` (5 buổi: Đêm, Sáng, Trưa, Chiều, Tối — mã hóa One-Hot).
* **Nhóm Đặc trưng trễ (Lag Features — chỉ dùng quá khứ):**
  * `lag_1d_trips`, `lag_1d_revenue`: Số chuyến & doanh thu của đúng `(borough, time_of_day)` vào **ngày hôm trước (`D - 1`)**.
  * `lag_7d_trips`, `lag_7d_revenue`: Số chuyến & doanh thu vào **đúng thứ đó tuần trước (`D - 7`)**.
  * `rolling_7d_avg_trips`, `rolling_7d_avg_revenue`: Trung bình trượt **7 ngày trước đó** (`[D-7, D-1]`).

---

## 3. Cơ chế Training & Tách Train/Test (Chống Data Leakage)
* Không dùng chia ngẫu nhiên (`train_test_split` shuffle) vì chuỗi thời gian sẽ bị rò rỉ dữ liệu tương lai vào quá khứ.
* Dùng **Out-of-Time Split**:
  * **Train:** 18 tháng đầu (`2023-01-01 → 2024-06-30`).
  * **Test (Backtest):** 6 tháng cuối (`2024-07-01 → 2024-12-31`).
* **So sánh 2 thuật toán:**
  1. **`Ridge Regression` (Baseline):** Mô hình tuyến tính cộng trọng số từng biến (dễ hiểu, làm chuẩn so sánh).
  2. **`HistGradientBoostingRegressor` (Chính):** Xây dựng chuỗi cây quyết định nối tiếp nhau, cây sau học sửa phần sai số của cây trước → tự học được các kết hợp phi tuyến (như *Manhattan + Tối Thứ Sáu* hoặc *Ngày lễ*).
* Chọn mô hình có **MAE nhỏ nhất** trên tập Backtest và lưu toàn bộ chỉ số `MAE`, `RMSE`, `R²` vào `olap.ml_model_metrics`.

---

## 4. Luồng Inference cho Tương lai (`FUTURE` 01/2025)
* Dùng **dự báo cuốn chiếu từng ngày (Recursive Inference)**:
  * Để dự đoán ngày `2025-01-01`, mô hình lấy `lag_1d` từ ngày thật `2024-12-31` và `lag_7d` từ `2024-12-25`.
  * Sang ngày `2025-01-02`, các ngày `<= 2024-12-31` vẫn lấy số thật, còn `2025-01-01` lấy chính kết quả vừa dự báo ở bước trước làm `lag_1d`.
* Kết quả được Power BI kéo trực tiếp từ `olap.ml_demand_forecast` (vẽ trang Forecast) và Chatbot của Ý truy vấn thông qua tài khoản `bi_readonly`.

---

## 5. Kết quả Chạy Chính thức trên Đủ 24 Tháng (`2023-01 → 2024-12`)
* Tổng chuỗi thời gian sau gom nhóm: **`21,930` dòng** (`2023-01-01 → 2024-12-31`), đã vượt qua kiểm thử [`ml_forecast/evaluate_check.py`](../ml_forecast/evaluate_check.py).
* **Đánh giá trên tập Backtest Out-of-Time (`2024-07-01 → 2024-12-31`, `5,520` dòng):**
  * **Dự báo số chuyến (`target_name = 'actual_trips'`):**
    * `Ridge_Baseline` (baseline): `MAE = 511.93`, `RMSE = 1,421.23`, `R² = 0.9642`
    * **`HistGradientBoosting` (SELECTED):** `MAE = 369.43`, `RMSE = 1,068.83`, `R² = 0.9797`
  * **Dự báo doanh thu (`target_name = 'actual_revenue'`):**
    * `Ridge_Baseline` (baseline): `MAE = 15,578.45`, `RMSE = 38,736.67`, `R² = 0.9564`
    * **`HistGradientBoosting` (SELECTED):** `MAE = 11,499.89`, `RMSE = 29,441.32`, `R² = 0.9748`
* **Đầu ra đã lưu trong PostgreSQL (`olap.ml_demand_forecast`):** `5,520` dòng `BACKTEST` (`2024-07-01 → 2024-12-31`) + `930` dòng `FUTURE` (`2025-01-01 → 2025-01-31`) = **`6,450` dòng** (quyền `SELECT` đã cấp cho `bi_readonly`).
