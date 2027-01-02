"""Lớp 3A — Bộ Template SQL chuẩn hóa cho CB1–CB8, MR1–MR5, OLAP Cube & ML Forecast."""

from dataclasses import dataclass
import re

from copilot.scope_guard import _strip_accents


@dataclass(frozen=True)
class TemplateMatch:
    template_id: str
    title: str
    sql: str
    source_note: str


def _extract_year_filter(norm: str) -> int | None:
    has_2023 = bool(re.search(r"\b2023\b", norm))
    has_2024 = bool(re.search(r"\b2024\b", norm))
    has_2025 = bool(re.search(r"\b2025\b", norm))
    if has_2025 and not (has_2023 or has_2024):
        return 2025
    if has_2023 and not has_2024:
        return 2023
    if has_2024 and not has_2023:
        return 2024
    return None


def _extract_borough_filter(norm: str) -> str | None:
    borough_map = {
        "manhattan": "Manhattan",
        "queens": "Queens",
        "brooklyn": "Brooklyn",
        "bronx": "Bronx",
        "staten island": "Staten Island",
    }
    for kw, canonical in borough_map.items():
        if kw in norm:
            return canonical
    return None


def _extract_top_n(norm: str, default: int = 10) -> int:
    m = re.search(r"\btop\s+(\d{1,2})\b", norm)
    if m:
        val = int(m.group(1))
        return max(1, min(val, 50))
    return default


def match_sql_template(
    question: str,
    topic: str,
    available_tables: set[str] | None = None,
) -> TemplateMatch | None:
    """Ưu tiên khớp template SQL chuẩn cho các KPI chính để bảo đảm 0% lỗi cú pháp & 0% sai logic."""
    tables = available_tables or set()
    norm = _strip_accents(question)
    year = _extract_year_filter(norm)
    borough = _extract_borough_filter(norm)
    top_n = _extract_top_n(norm, default=10)

    has_time_cube = "olap.cube_taxi_time_geo" in tables
    has_service_cube = "olap.cube_taxi_service_profile" in tables
    has_route_cube = "olap.cube_taxi_route_top" in tables

    # 1. Bonus A — ML Model Metrics & ML Demand Forecast
    if topic == "ML_FORECAST" or any(
        k in norm for k in ("ml_demand_forecast", "ml_model_metrics", "du bao", "forecast", "ridge", "histgradientboosting", "mae", "rmse")
    ):
        if any(k in norm for k in ("ml_model_metrics", "mae", "rmse", "r2", "do chinh xac", "sai so", "so sanh mo hinh", "ridge", "histgradientboosting")):
            return TemplateMatch(
                template_id="BONUS_A_ML_METRICS",
                title="Bảng đánh giá & chọn mô hình ML (olap.ml_model_metrics)",
                sql="""
SELECT
    target_name,
    model_name,
    train_rows,
    test_rows,
    ROUND(mae::NUMERIC, 2) AS mae,
    ROUND(rmse::NUMERIC, 2) AS rmse,
    ROUND(r2::NUMERIC, 4) AS r2,
    is_selected
FROM olap.ml_model_metrics
ORDER BY target_name ASC, is_selected DESC, mae ASC
LIMIT 50
                """.strip(),
                source_note="Truy vấn trực tiếp bảng chỉ số mô hình Bonus A (olap.ml_model_metrics).",
            )

        where_clauses = []
        if "future" in norm or "tuong lai" in norm or year == 2025:
            where_clauses.append("forecast_scope = 'FUTURE'")
        elif "backtest" in norm:
            where_clauses.append("forecast_scope = 'BACKTEST'")
        if year is not None:
            where_clauses.append(f"EXTRACT(YEAR FROM forecast_date) = {year}")
        if borough is not None:
            where_clauses.append(f"borough = '{borough}'")
        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        return TemplateMatch(
            template_id="BONUS_A_ML_FORECAST",
            title="Dự báo Nhu cầu & Doanh thu ML (olap.ml_demand_forecast)",
            sql=f"""
SELECT
    forecast_date,
    year_month,
    borough,
    time_of_day,
    forecast_scope,
    actual_trips,
    predicted_trips,
    actual_revenue,
    predicted_revenue,
    model_name
FROM olap.ml_demand_forecast
{where_sql}
ORDER BY forecast_date DESC, predicted_revenue DESC
LIMIT 50
            """.strip(),
            source_note="Truy vấn trực tiếp bảng dự báo Bonus A (olap.ml_demand_forecast).",
        )

    # 1.5 Nếu nêu rõ mã CB1..CB8 hoặc MR1..MR5 thì ưu tiên khớp đúng yêu cầu trước
    if re.search(r"\bcb1\b", norm) and "mr5" not in norm:
        if has_time_cube:
            year_filter_cube = f"AND year_label = '{year}'" if year else ""
            return TemplateMatch(
                template_id="CB1_MONTHLY_CUBE",
                title="Tổng số chuyến & Doanh thu theo Tháng/Năm (CB1 · OLAP Cube)",
                sql=f"""
SELECT
    year_label AS year_number,
    month_label AS year_month,
    trip_count AS total_trips,
    ROUND(total_amount::NUMERIC, 2) AS total_revenue,
    ROUND(total_amount::NUMERIC / NULLIF(trip_count, 0), 2) AS avg_revenue_per_trip,
    ROUND(trip_distance_miles::NUMERIC / NULLIF(trip_count, 0), 2) AS avg_distance_miles
FROM olap.cube_taxi_time_geo
WHERE time_level = 'MONTH'
  AND service_zone = 'ALL_SERVICE_ZONES'
  AND borough = 'ALL_BOROUGHS'
  AND vendor_abbreviation = 'ALL_VENDORS'
  AND payment_type_name = 'ALL_PAYMENT_TYPES'
  {year_filter_cube}
ORDER BY year_label, month_label
LIMIT 50
                """.strip(),
                source_note="Template CB1 đọc từ olap.cube_taxi_time_geo.",
            )
        year_cond = f"WHERE d.year_number = {year}" if year else ""
        return TemplateMatch(
            template_id="CB1_MONTHLY_DDS",
            title="Tổng số chuyến & Doanh thu theo Tháng/Năm (CB1 · DDS)",
            sql=f"""
SELECT
    d.year_number,
    d.month_number,
    d.month_name,
    COUNT(*) AS total_trips,
    SUM(f.total_amount) AS total_revenue,
    ROUND(AVG(f.total_amount), 2) AS avg_revenue_per_trip,
    ROUND(AVG(f.trip_distance_miles), 2) AS avg_distance_miles
FROM dds.fact_taxitrip f
JOIN dds.dim_date d ON f.pickup_date_key = d.date_key
{year_cond}
GROUP BY d.year_number, d.month_number, d.month_name
ORDER BY d.year_number, d.month_number
LIMIT 50
            """.strip(),
            source_note="Template CB1 đọc từ dds.fact_taxitrip + dds.dim_date.",
        )

    # 2. MR5 — So sánh tăng trưởng cùng kỳ YoY 2023 vs 2024 theo Quý
    if "mr5" in norm or (
        any(k in norm for k in ("cung ky", "yoy", "so sanh 2023", "tang truong nam"))
        and "theo thang" not in norm
    ):
        if has_time_cube:
            return TemplateMatch(
                template_id="MR5_YOY_CUBE",
                title="So sánh tăng trưởng cùng kỳ YoY 2023 vs 2024 theo Quý (OLAP Cube)",
                sql="""
WITH q AS (
    SELECT
        year_label,
        quarter_label,
        trip_count AS total_trips,
        total_amount AS total_revenue,
        ROUND(total_amount::NUMERIC / NULLIF(trip_distance_miles, 0), 2) AS rev_per_mile
    FROM olap.cube_taxi_time_geo
    WHERE time_level = 'QUARTER'
      AND year_label IN ('2023', '2024')
      AND service_zone = 'ALL_SERVICE_ZONES'
      AND borough = 'ALL_BOROUGHS'
      AND vendor_abbreviation = 'ALL_VENDORS'
      AND payment_type_name = 'ALL_PAYMENT_TYPES'
)
SELECT
    q23.quarter_label AS quarter_name,
    q23.total_trips AS trips_2023,
    q24.total_trips AS trips_2024,
    ROUND((q24.total_trips - q23.total_trips)::NUMERIC / NULLIF(q23.total_trips, 0) * 100, 2) AS trips_growth_yoy_pct,
    ROUND(q23.total_revenue::NUMERIC, 2) AS rev_2023,
    ROUND(q24.total_revenue::NUMERIC, 2) AS rev_2024,
    ROUND((q24.total_revenue - q23.total_revenue)::NUMERIC / NULLIF(q23.total_revenue, 0) * 100, 2) AS rev_growth_yoy_pct,
    q23.rev_per_mile AS rev_per_mile_2023,
    q24.rev_per_mile AS rev_per_mile_2024
FROM q q23
JOIN q q24 ON q23.quarter_label = q24.quarter_label AND q23.year_label = '2023' AND q24.year_label = '2024'
ORDER BY q23.quarter_label
LIMIT 50
                """.strip(),
                source_note="Template MR5 đọc từ olap.cube_taxi_time_geo.",
            )
        return TemplateMatch(
            template_id="MR5_YOY_DDS",
            title="So sánh tăng trưởng cùng kỳ YoY 2023 vs 2024 theo Quý (DDS)",
            sql="""
WITH quarterly_data AS (
    SELECT
        d.year_number,
        d.quarter_name,
        COUNT(*) AS total_trips,
        SUM(f.total_amount) AS total_revenue,
        ROUND(SUM(f.total_amount) / NULLIF(SUM(f.trip_distance_miles), 0), 2) AS rev_per_mile
    FROM dds.fact_taxitrip f
    JOIN dds.dim_date d ON f.pickup_date_key = d.date_key
    GROUP BY d.year_number, d.quarter_name
)
SELECT
    q23.quarter_name,
    q23.total_trips AS trips_2023,
    q24.total_trips AS trips_2024,
    ROUND((q24.total_trips - q23.total_trips)::NUMERIC / NULLIF(q23.total_trips, 0) * 100, 2) AS trips_growth_yoy_pct,
    q23.total_revenue AS rev_2023,
    q24.total_revenue AS rev_2024,
    ROUND((q24.total_revenue - q23.total_revenue)::NUMERIC / NULLIF(q23.total_revenue, 0) * 100, 2) AS rev_growth_yoy_pct,
    q23.rev_per_mile AS rev_per_mile_2023,
    q24.rev_per_mile AS rev_per_mile_2024
FROM quarterly_data q23
JOIN quarterly_data q24 ON q23.quarter_name = q24.quarter_name AND q23.year_number = 2023 AND q24.year_number = 2024
ORDER BY q23.quarter_name
LIMIT 50
            """.strip(),
            source_note="Template MR5 đọc từ dds.fact_taxitrip + dds.dim_date.",
        )

    # 3. MR1 — So sánh Tháng 5 và Tháng 6
    if "mr1" in norm or ("thang 5" in norm and "thang 6" in norm):
        year_cond = f"AND d.year_number = {year}" if year else ""
        return TemplateMatch(
            template_id="MR1_MAY_VS_JUNE",
            title="So sánh tăng trưởng giữa Tháng 5 và Tháng 6 (MR1)",
            sql=f"""
WITH monthly_metrics AS (
    SELECT
        d.year_number,
        d.month_number,
        COUNT(*) AS total_trips,
        SUM(f.total_amount) AS total_revenue
    FROM dds.fact_taxitrip f
    JOIN dds.dim_date d ON f.pickup_date_key = d.date_key
    WHERE d.month_number IN (5, 6) {year_cond}
    GROUP BY d.year_number, d.month_number
)
SELECT
    m5.year_number,
    m5.total_trips AS may_trips,
    m6.total_trips AS june_trips,
    (m6.total_trips - m5.total_trips) AS trip_change,
    ROUND((m6.total_trips - m5.total_trips)::NUMERIC / NULLIF(m5.total_trips, 0) * 100, 2) AS trip_growth_pct,
    m5.total_revenue AS may_revenue,
    m6.total_revenue AS june_revenue,
    (m6.total_revenue - m5.total_revenue) AS revenue_change,
    ROUND((m6.total_revenue - m5.total_revenue)::NUMERIC / NULLIF(m5.total_revenue, 0) * 100, 2) AS revenue_growth_pct
FROM monthly_metrics m5
JOIN monthly_metrics m6 ON m5.year_number = m6.year_number AND m5.month_number = 5 AND m6.month_number = 6
ORDER BY m5.year_number
LIMIT 50
            """.strip(),
            source_note="Template MR1 đối chiếu trực tiếp từ dds.fact_taxitrip.",
        )

    # 4. MR3 / MR5a — Top tuyến đường (Cặp Zone đón -> trả)
    if topic == "ROUTES_ZONES" or "mr3" in norm or "mr5a" in norm or any(k in norm for k in ("tuyen", "route", "cap zone", "diem don")):
        if has_route_cube:
            return TemplateMatch(
                template_id="MR3_TOP_ROUTES_CUBE",
                title=f"Top {top_n} tuyến đường (Điểm đón -> Điểm trả) doanh thu cao nhất (OLAP Cube)",
                sql=f"""
SELECT
    pickup_zone,
    pickup_borough,
    dropoff_zone,
    dropoff_borough,
    trip_count,
    ROUND(total_amount::NUMERIC, 2) AS total_revenue,
    ROUND(total_amount::NUMERIC / NULLIF(trip_count, 0), 2) AS avg_fare,
    ROUND(trip_distance_miles::NUMERIC / NULLIF(trip_count, 0), 2) AS avg_distance,
    rank_by_revenue
FROM olap.cube_taxi_route_top
WHERE month_label = 'ALL_MONTHS'
  AND rank_by_revenue <= {top_n}
ORDER BY rank_by_revenue ASC
LIMIT {top_n}
                """.strip(),
                source_note="Template MR3 đọc từ olap.cube_taxi_route_top (month_label='ALL_MONTHS').",
            )
        where_parts = []
        if year is not None:
            where_parts.append(f"d.year_number = {year}")
        if borough is not None:
            where_parts.append(f"pu.borough = '{borough}'")
        where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
        join_date = "JOIN dds.dim_date d ON f.pickup_date_key = d.date_key" if year is not None else ""
        return TemplateMatch(
            template_id="MR3_TOP_ROUTES_DDS",
            title=f"Top {top_n} tuyến đường (Điểm đón -> Điểm trả) doanh thu cao nhất (DDS)",
            sql=f"""
SELECT
    pu.zone_name AS pickup_zone,
    pu.borough AS pickup_borough,
    do_loc.zone_name AS dropoff_zone,
    do_loc.borough AS dropoff_borough,
    COUNT(*) AS trip_count,
    SUM(f.total_amount) AS total_revenue,
    ROUND(AVG(f.total_amount), 2) AS avg_fare,
    ROUND(AVG(f.trip_distance_miles), 2) AS avg_distance
FROM dds.fact_taxitrip f
{join_date}
JOIN dds.dim_location pu ON f.pickup_location_key = pu.location_key
JOIN dds.dim_location do_loc ON f.dropoff_location_key = do_loc.location_key
{where_sql}
GROUP BY pu.zone_name, pu.borough, do_loc.zone_name, do_loc.borough
ORDER BY total_revenue DESC
LIMIT {top_n}
            """.strip(),
            source_note="Template MR3 đọc từ dds.fact_taxitrip + dds.dim_location.",
        )

    # 5. MR4 — Tỷ lệ tiền boa theo khung giờ & quận (Thẻ tín dụng)
    if "mr4" in norm or (("tip" in norm or "boa" in norm) and any(k in norm for k in ("gio", "quan", "borough", "the tin dung", "khung"))):
        borough_cond = f"AND loc.borough = '{borough}'" if borough else ""
        return TemplateMatch(
            template_id="MR4_TIP_RATE_BY_BOROUGH_TIME",
            title="Tỷ lệ tiền boa (Tip %) thẻ tín dụng theo Quận & Khung giờ (MR4)",
            sql=f"""
SELECT
    loc.borough AS pickup_borough,
    t.time_of_day,
    COUNT(*) AS card_trips,
    SUM(f.fare_amount) AS total_base_fare,
    SUM(f.tip_amount) AS total_tips,
    ROUND(SUM(f.tip_amount) / NULLIF(SUM(f.fare_amount), 0) * 100, 2) AS avg_tip_percentage
FROM dds.fact_taxitrip f
JOIN dds.dim_paymenttype p ON f.payment_type_key = p.payment_type_key
JOIN dds.dim_location loc ON f.pickup_location_key = loc.location_key
JOIN dds.dim_time t ON f.pickup_time_key = t.time_key
WHERE p.payment_type_id = 1 {borough_cond}
GROUP BY loc.borough, t.time_of_day
ORDER BY avg_tip_percentage DESC
LIMIT 50
            """.strip(),
            source_note="Template MR4 đọc từ dds.fact_taxitrip (lọc payment_type_id = 1 - Thẻ tín dụng).",
        )

    # 6. CB6 — Cơ cấu phương thức thanh toán & tỷ lệ tiền boa
    if "cb6" in norm or any(k in norm for k in ("thanh toan", "payment", "the tin dung", "tien mat", "tip", "tien boa")):
        return TemplateMatch(
            template_id="CB6_PAYMENT_AND_TIP",
            title="Cơ cấu phương thức thanh toán & Tiền boa (CB6)",
            sql="""
SELECT
    p.payment_type_name,
    p.payment_category,
    COUNT(*) AS total_trips,
    SUM(f.total_amount) AS total_revenue,
    SUM(f.tip_amount) AS total_tips,
    ROUND(SUM(f.tip_amount) / NULLIF(SUM(f.fare_amount), 0) * 100, 2) AS avg_tip_rate_pct
FROM dds.fact_taxitrip f
JOIN dds.dim_paymenttype p ON f.payment_type_key = p.payment_type_key
GROUP BY p.payment_type_name, p.payment_category
ORDER BY total_trips DESC
LIMIT 50
            """.strip(),
            source_note="Template CB6 đọc từ dds.fact_taxitrip + dds.dim_paymenttype.",
        )

    # 7. CB7 — Biểu cước (RateCode / Sân bay JFK / Newark)
    if "cb7" in norm or any(k in norm for k in ("bieu cuoc", "rate code", "ratecode", "jfk", "newark", "san bay")):
        return TemplateMatch(
            template_id="CB7_RATE_CODE",
            title="Thống kê chuyến đi & doanh thu theo Biểu cước (CB7)",
            sql="""
SELECT
    r.rate_code_name,
    r.rate_type,
    COUNT(*) AS total_trips,
    SUM(f.total_amount) AS total_revenue,
    ROUND(AVG(f.total_amount), 2) AS avg_fare_per_trip
FROM dds.fact_taxitrip f
JOIN dds.dim_ratecode r ON f.rate_code_key = r.rate_code_key
GROUP BY r.rate_code_name, r.rate_type
ORDER BY total_trips DESC
LIMIT 50
            """.strip(),
            source_note="Template CB7 đọc từ dds.fact_taxitrip + dds.dim_ratecode.",
        )

    # 8. CB8 — Thị phần nhà cung cấp thiết bị (Vendor CMT vs VTS)
    if "cb8" in norm or any(k in norm for k in ("vendor", "nha cung cap", "thiet bi", "cmt", "vts", "thi phan")):
        return TemplateMatch(
            template_id="CB8_VENDOR_MARKET_SHARE",
            title="Thị phần nhà cung cấp thiết bị CMT vs VTS (CB8)",
            sql="""
WITH tot AS (
    SELECT COUNT(*) AS all_trips, SUM(total_amount) AS all_rev FROM dds.fact_taxitrip
)
SELECT
    v.vendor_name,
    v.vendor_abbreviation,
    COUNT(*) AS total_trips,
    ROUND(COUNT(*)::NUMERIC / NULLIF((SELECT all_trips FROM tot), 0) * 100, 2) AS trip_market_share_pct,
    SUM(f.total_amount) AS total_revenue,
    ROUND(SUM(f.total_amount)::NUMERIC / NULLIF((SELECT all_rev FROM tot), 0) * 100, 2) AS rev_market_share_pct
FROM dds.fact_taxitrip f
JOIN dds.dim_vendor v ON f.vendor_key = v.vendor_key
GROUP BY v.vendor_name, v.vendor_abbreviation
ORDER BY total_trips DESC
LIMIT 50
            """.strip(),
            source_note="Template CB8 đọc từ dds.fact_taxitrip + dds.dim_vendor.",
        )

    # 9. MR2 — Vận tốc di chuyển trung bình theo quận & khung giờ
    if "mr2" in norm or any(k in norm for k in ("van toc", "toc do", "speed", "mph", "un tac", "tac duong")):
        borough_cond = f"WHERE loc.borough = '{borough}'" if borough else ""
        return TemplateMatch(
            template_id="MR2_SPEED_BY_BOROUGH_PEAK",
            title="Vận tốc di chuyển trung bình theo Quận & Khung giờ cao điểm (MR2)",
            sql=f"""
SELECT
    loc.borough AS pickup_borough,
    t.peak_hour_category,
    COUNT(*) AS total_trips,
    ROUND(AVG(f.trip_distance_miles / NULLIF(f.trip_duration_minutes / 60.0, 0)), 2) AS avg_speed_mph,
    ROUND(AVG(f.trip_duration_minutes), 2) AS avg_duration_minutes
FROM dds.fact_taxitrip f
JOIN dds.dim_location loc ON f.pickup_location_key = loc.location_key
JOIN dds.dim_time t ON f.pickup_time_key = t.time_key
{borough_cond}
GROUP BY loc.borough, t.peak_hour_category
ORDER BY avg_speed_mph ASC
LIMIT 50
            """.strip(),
            source_note="Template MR2 đọc từ dds.fact_taxitrip + dds.dim_location + dds.dim_time.",
        )

    # 10. CB3 — Theo khung giờ trong ngày
    if "cb3" in norm or any(k in norm for k in ("khung gio", "gio cao diem", "buoi trong ngay", "phu phi tac duong", "congestion")):
        return TemplateMatch(
            template_id="CB3_TIME_OF_DAY",
            title="Chuyến đi & Doanh thu theo Khung giờ trong ngày (CB3)",
            sql="""
SELECT
    t.peak_hour_category,
    t.time_of_day,
    COUNT(*) AS total_trips,
    SUM(f.total_amount) AS total_revenue,
    ROUND(AVG(f.trip_duration_minutes), 2) AS avg_duration_minutes,
    ROUND(AVG(f.congestion_surcharge), 2) AS avg_congestion_surcharge
FROM dds.fact_taxitrip f
JOIN dds.dim_time t ON f.pickup_time_key = t.time_key
GROUP BY t.peak_hour_category, t.time_of_day
ORDER BY total_trips DESC
LIMIT 50
            """.strip(),
            source_note="Template CB3 đọc từ dds.fact_taxitrip + dds.dim_time.",
        )

    # 11. CB5 — Theo nhóm hành khách & dải cự ly
    if "cb5" in norm or any(k in norm for k in ("nhom khach", "hanh khach", "passenger", "dai cu ly", "cu ly", "distance")):
        if has_service_cube:
            return TemplateMatch(
                template_id="CB5_SERVICE_PROFILE_CUBE",
                title="Phân tích theo Nhóm khách & Dải cự ly (OLAP Cube)",
                sql="""
SELECT
    passenger_group_name,
    distance_band_name,
    trip_count AS total_trips,
    ROUND(total_amount::NUMERIC, 2) AS total_revenue,
    ROUND(trip_distance_miles::NUMERIC / NULLIF(trip_count, 0), 2) AS avg_distance_miles,
    ROUND(trip_duration_minutes::NUMERIC / NULLIF(trip_count, 0), 2) AS avg_duration_minutes
FROM olap.cube_taxi_service_profile
WHERE rate_code_name = 'ALL_RATE_CODES'
  AND rate_type = 'ALL_RATE_TYPES'
  AND time_of_day = 'ALL_TIMES_OF_DAY'
  AND peak_hour_category = 'ALL_PEAK_HOURS'
  AND passenger_group_name <> 'ALL_PASSENGER_GROUPS'
  AND distance_band_name <> 'ALL_DISTANCE_BANDS'
ORDER BY total_trips DESC
LIMIT 50
                """.strip(),
                source_note="Template CB5 đọc từ olap.cube_taxi_service_profile.",
            )
        return TemplateMatch(
            template_id="CB5_PASSENGER_DISTANCE_DDS",
            title="Phân tích theo Nhóm khách & Dải cự ly (CB5)",
            sql="""
SELECT
    pg.passenger_group_name,
    db.distance_band_name,
    COUNT(*) AS total_trips,
    SUM(f.total_amount) AS total_revenue,
    ROUND(AVG(f.trip_distance_miles), 2) AS avg_distance,
    ROUND(AVG(f.trip_duration_minutes), 2) AS avg_duration
FROM dds.fact_taxitrip f
JOIN dds.dim_passengergroup pg ON f.passenger_group_key = pg.passenger_group_key
JOIN dds.dim_distanceband db ON f.distance_band_key = db.distance_band_key
GROUP BY pg.passenger_group_name, db.distance_band_name
ORDER BY total_trips DESC
LIMIT 50
            """.strip(),
            source_note="Template CB5 đọc từ dds.fact_taxitrip.",
        )

    # 12. CB4 — Theo Quận đón (Borough)
    if "cb4" in norm or borough is not None or any(k in norm for k in ("quan", "borough")):
        year_filter_cube = f"AND year_label = '{year}' AND time_level = 'YEAR'" if year else "AND time_level = 'ALL'"
        if has_time_cube:
            return TemplateMatch(
                template_id="CB4_BOROUGH_CUBE",
                title="Thống kê chuyến đi & doanh thu theo Quận đón (OLAP Cube)",
                sql=f"""
SELECT
    borough AS pickup_borough,
    service_zone,
    trip_count AS total_trips,
    ROUND(total_amount::NUMERIC, 2) AS total_revenue,
    ROUND(fare_amount::NUMERIC / NULLIF(trip_count, 0), 2) AS avg_fare,
    ROUND(trip_distance_miles::NUMERIC / NULLIF(trip_count, 0), 2) AS avg_distance
FROM olap.cube_taxi_time_geo
WHERE borough <> 'ALL_BOROUGHS'
  AND service_zone <> 'ALL_SERVICE_ZONES'
  AND vendor_abbreviation = 'ALL_VENDORS'
  AND payment_type_name = 'ALL_PAYMENT_TYPES'
  {year_filter_cube}
ORDER BY total_revenue DESC
LIMIT 50
                """.strip(),
                source_note="Template CB4 đọc từ olap.cube_taxi_time_geo.",
            )
        where_parts = []
        if borough:
            where_parts.append(f"loc.borough = '{borough}'")
        if year:
            where_parts.append(f"d.year_number = {year}")
        join_date = "JOIN dds.dim_date d ON f.pickup_date_key = d.date_key" if year else ""
        where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
        return TemplateMatch(
            template_id="CB4_BOROUGH_DDS",
            title="Thống kê chuyến đi & doanh thu theo Quận đón (CB4)",
            sql=f"""
SELECT
    loc.borough AS pickup_borough,
    loc.service_zone,
    COUNT(*) AS total_trips,
    SUM(f.total_amount) AS total_revenue,
    ROUND(AVG(f.fare_amount), 2) AS avg_fare,
    ROUND(AVG(f.trip_distance_miles), 2) AS avg_distance
FROM dds.fact_taxitrip f
{join_date}
JOIN dds.dim_location loc ON f.pickup_location_key = loc.location_key
{where_sql}
GROUP BY loc.borough, loc.service_zone
ORDER BY total_revenue DESC
LIMIT 50
            """.strip(),
            source_note="Template CB4 đọc từ dds.fact_taxitrip + dds.dim_location.",
        )

    # 13. CB2 — Theo ngày trong tuần
    if "cb2" in norm or any(k in norm for k in ("trong tuan", "cuoi tuan", "thu hai", "thu sau", "chu nhat")):
        year_cond = f"WHERE d.year_number = {year}" if year else ""
        return TemplateMatch(
            template_id="CB2_WEEKDAY",
            title="Số chuyến & Doanh thu theo Thứ trong tuần (CB2)",
            sql=f"""
SELECT
    d.day_number_of_week,
    d.day_name_of_week,
    CASE WHEN d.is_weekend = 1 THEN 'Cuối tuần' ELSE 'Ngày thường' END AS day_type,
    COUNT(*) AS total_trips,
    SUM(f.total_amount) AS total_revenue,
    ROUND(AVG(f.total_amount), 2) AS avg_trip_amount
FROM dds.fact_taxitrip f
JOIN dds.dim_date d ON f.pickup_date_key = d.date_key
{year_cond}
GROUP BY d.day_number_of_week, d.day_name_of_week, d.is_weekend
ORDER BY d.day_number_of_week
LIMIT 50
            """.strip(),
            source_note="Template CB2 đọc từ dds.fact_taxitrip + dds.dim_date.",
        )

    # 14. CB1 / KPI Tổng quan theo tháng/năm (mặc định cho câu hỏi tổng quan doanh thu/số chuyến)
    if "cb1" in norm or any(k in norm for k in ("theo thang", "tong quan", "doanh thu", "so chuyen", "chuyen di", "kpi")):
        if has_time_cube:
            year_filter_cube = f"AND year_label = '{year}'" if year else ""
            return TemplateMatch(
                template_id="CB1_MONTHLY_CUBE",
                title="Tổng số chuyến & Doanh thu theo Tháng/Năm (CB1 · OLAP Cube)",
                sql=f"""
SELECT
    year_label AS year_number,
    month_label AS year_month,
    trip_count AS total_trips,
    ROUND(total_amount::NUMERIC, 2) AS total_revenue,
    ROUND(total_amount::NUMERIC / NULLIF(trip_count, 0), 2) AS avg_revenue_per_trip,
    ROUND(trip_distance_miles::NUMERIC / NULLIF(trip_count, 0), 2) AS avg_distance_miles
FROM olap.cube_taxi_time_geo
WHERE time_level = 'MONTH'
  AND service_zone = 'ALL_SERVICE_ZONES'
  AND borough = 'ALL_BOROUGHS'
  AND vendor_abbreviation = 'ALL_VENDORS'
  AND payment_type_name = 'ALL_PAYMENT_TYPES'
  {year_filter_cube}
ORDER BY year_label, month_label
LIMIT 50
                """.strip(),
                source_note="Template CB1 đọc từ olap.cube_taxi_time_geo.",
            )
        year_cond = f"WHERE d.year_number = {year}" if year else ""
        return TemplateMatch(
            template_id="CB1_MONTHLY_DDS",
            title="Tổng số chuyến & Doanh thu theo Tháng/Năm (CB1 · DDS)",
            sql=f"""
SELECT
    d.year_number,
    d.month_number,
    d.month_name,
    COUNT(*) AS total_trips,
    SUM(f.total_amount) AS total_revenue,
    ROUND(AVG(f.total_amount), 2) AS avg_revenue_per_trip,
    ROUND(AVG(f.trip_distance_miles), 2) AS avg_distance_miles
FROM dds.fact_taxitrip f
JOIN dds.dim_date d ON f.pickup_date_key = d.date_key
{year_cond}
GROUP BY d.year_number, d.month_number, d.month_name
ORDER BY d.year_number, d.month_number
LIMIT 50
            """.strip(),
            source_note="Template CB1 đọc từ dds.fact_taxitrip + dds.dim_date.",
        )

    return None
