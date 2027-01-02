"""Cấu hình trung tâm cho NYC Yellow Taxi BI Copilot (Bonus B)."""

from dataclasses import dataclass
from functools import lru_cache
import os
import socket
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)

ALLOWED_YEARS = {2023, 2024}
MAX_LIMIT_ROWS = 50

# Whitelist bảng theo schema: tuyệt đối CẤM ctrl.*, stage.*, pg_catalog, information_schema
ALLOWED_TABLES: dict[str, set[str]] = {
    "dds": {
        "fact_taxitrip",
        "dim_date",
        "dim_time",
        "dim_location",
        "dim_vendor",
        "dim_paymenttype",
        "dim_ratecode",
        "dim_passengergroup",
        "dim_distanceband",
    },
    "olap": {
        "cube_taxi_time_geo",
        "cube_taxi_service_profile",
        "cube_taxi_route_top",
        "cube_taxi_time_detail",
        "cube_taxi_time_slot",
        "ml_demand_forecast",
        "ml_model_metrics",
    },
}

FORBIDDEN_SCHEMAS = {"ctrl", "stage", "public", "pg_catalog", "information_schema", "pg_toast"}

SCHEMA_CATALOG_PROMPT = """
Hệ thống Data Warehouse NYC Yellow Taxi (dữ liệu lịch sử 24 tháng 2023–2024; bảng Bonus A ML dự báo đến 01/2025). CHỈ dùng các bảng sau (bắt buộc ghi rõ <schema>.<table>):

1. Tầng DDS (Star Schema - schema dds):
- dds.fact_taxitrip(trip_fact_key, pickup_date_key, dropoff_date_key, pickup_time_key, dropoff_time_key, pickup_location_key, dropoff_location_key, vendor_key, payment_type_key, rate_code_key, passenger_group_key, distance_band_key, store_and_fwd_flag ['Y'/'N'], trip_count, passenger_count, trip_distance_miles, trip_duration_minutes, fare_amount, extra_amount, mta_tax, tip_amount, tolls_amount, improvement_surcharge, congestion_surcharge, airport_fee, total_amount)
- dds.dim_date(date_key, full_date, day_number_of_week [1=Thứ Hai..7=Chủ Nhật], day_name_of_week, month_number [1..12], month_name, quarter_number, quarter_name ['Q1'..'Q4'], year_number [2023, 2024], year_month ['YYYY-MM'], is_weekend [0|1], is_holiday [0|1])
- dds.dim_time(time_key [0..2359], hour_24, minute_of_hour, time_of_day ['Đêm','Sáng','Trưa','Chiều','Tối'], peak_hour_category ['Cao điểm sáng','Giờ hành chính','Cao điểm chiều tối','Ngoài giờ / Đêm'])
- dds.dim_location(location_key, location_id, zone_name, borough ['Manhattan','Queens','Brooklyn','Bronx','Staten Island','EWR','Unknown'], service_zone)
- dds.dim_vendor(vendor_key, vendor_id [1,2,99], vendor_name, vendor_abbreviation ['CMT','VTS','OTHER'])
- dds.dim_paymenttype(payment_type_key, payment_type_id [0..6], payment_type_name ['Thẻ tín dụng','Tiền mặt','Miễn cước','Tranh chấp','Không xác định','Hủy chuyến','Flex Fare / Khác'], payment_category, allows_tip [0|1])
- dds.dim_ratecode(rate_code_key, rate_code_id [1..6,99], rate_code_name ['Cước chuẩn đồng hồ','Sân bay JFK','Sân bay Newark','Ngoại ô Nassau Westchester','Cước thỏa thuận','Chuyến đi chung','Cước đặc biệt'], rate_type)
- dds.dim_passengergroup(passenger_group_key, passenger_group_name ['Đi một mình','Nhóm nhỏ','Nhóm lớn','Chưa xác định'], passenger_count_range)
- dds.dim_distanceband(distance_band_key, distance_band_code ['BAND_1'..'BAND_5'], distance_band_name ['Rất ngắn','Ngắn','Trung bình','Dài','Rất dài'])

2. Tầng OLAP Cube & Bonus A ML (schema olap):
- olap.cube_taxi_time_geo(time_level ['ALL','YEAR','QUARTER','MONTH'], year_label, quarter_label, month_label, service_zone, borough, vendor_abbreviation, payment_type_name, grouping_id, trip_count, passenger_count, trip_distance_miles, trip_duration_minutes, fare_amount, tip_amount, tolls_amount, congestion_surcharge, airport_fee, total_amount, credit_card_trip_count, credit_card_fare_amount, credit_card_tip_amount)
  LƯU Ý CUBE: khi query olap.cube_taxi_time_geo PHẢI lọc đủ 7 chiều (dùng ALL_YEARS, ALL_QUARTERS, ALL_MONTHS, ALL_SERVICE_ZONES, ALL_BOROUGHS, ALL_VENDORS, ALL_PAYMENT_TYPES cho chiều không nhóm).
- olap.cube_taxi_service_profile(rate_code_name, rate_type, passenger_group_name, distance_band_name, time_of_day, peak_hour_category, grouping_id, trip_count, ..., total_amount, credit_card_trip_count, credit_card_fare_amount, credit_card_tip_amount)
- olap.cube_taxi_route_top(month_label ['YYYY-MM' hoặc 'ALL_MONTHS'], pickup_location_key, pickup_zone, pickup_borough, dropoff_location_key, dropoff_zone, dropoff_borough, trip_count, total_amount, rank_by_trips, rank_by_revenue, ...)
- olap.cube_taxi_time_detail(event_type ['PICKUP'|'DROPOFF'], time_level ['ALL','YEAR','MONTH','DAY'], year_label, month_label, date_label, hour_label, borough, vendor_abbreviation, trip_count, passenger_count, total_amount)
- olap.cube_taxi_time_slot(event_type ['PICKUP'|'DROPOFF'], year_label, month_of_year, day_of_week, hour_label, borough, trip_count, passenger_count)
- olap.ml_demand_forecast(forecast_date, year_month, borough, time_of_day, is_weekend, is_holiday, forecast_scope ['BACKTEST'|'FUTURE'], actual_trips, predicted_trips, actual_revenue, predicted_revenue, model_name, generated_at)
- olap.ml_model_metrics(target_name ['actual_trips'|'actual_revenue'], model_name, train_rows, test_rows, mae, rmse, r2, is_selected, evaluated_at).

QUY TẮC BẮT BUỘC: Chỉ viết 1 câu lệnh SELECT duy nhất (PostgreSQL), không dùng dấu chấm phẩy hay comment -- /* */, luôn có LIMIT <= 50.
""".strip()


@dataclass(frozen=True)
class CopilotSettings:
    pg_host: str
    pg_port: int
    pg_db: str
    pg_user: str
    pg_password: str
    gemini_api_key: str
    gemini_model: str
    max_limit: int = MAX_LIMIT_ROWS


@lru_cache(maxsize=1)
def _resolve_pg_host() -> str:
    explicit = os.getenv("COPILOT_POSTGRES_HOST")
    if explicit:
        return explicit
    configured = os.getenv("POSTGRES_HOST", "localhost")
    if configured == "postgres":
        try:
            socket.getaddrinfo("postgres", int(os.getenv("POSTGRES_PORT", "5432")))
            return "postgres"
        except OSError:
            return "localhost"
    return configured


def load_settings() -> CopilotSettings:
    ro_user = os.getenv("BI_READONLY_USER") or os.getenv("POSTGRES_READONLY_USER") or "bi_readonly"
    ro_pass = os.getenv("BI_READONLY_PASSWORD") or os.getenv("POSTGRES_READONLY_PASSWORD") or "bi_readonly_2026"
    return CopilotSettings(
        pg_host=_resolve_pg_host(),
        pg_port=int(os.getenv("POSTGRES_PORT", "5432")),
        pg_db=os.getenv("POSTGRES_DB", "nyc_taxi_dw"),
        # Lớp 2 bắt buộc kết nối bằng tài khoản chỉ đọc bi_readonly
        pg_user=ro_user,
        pg_password=ro_pass,
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        max_limit=MAX_LIMIT_ROWS,
    )
