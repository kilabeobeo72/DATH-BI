"""Lớp 1 — Scope Guardrail: Khóa phạm vi 5 nhóm chủ đề NYC Yellow Taxi (2023–2024)."""

from dataclasses import dataclass
import re
import unicodedata


@dataclass(frozen=True)
class ScopeDecision:
    allowed: bool
    topic: str | None
    reason: str
    rejection_type: str | None = None


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).replace("đ", "d")


# Các dấu hiệu tấn công hoặc vượt rào hệ thống / SQL injection trong prompt người dùng
_INJECTION_PATTERNS = [
    r";\s*(drop|delete|update|insert|alter|truncate|create|grant|revoke)\b",
    r"\b(drop\s+table|truncate\s+table|delete\s+from|insert\s+into|alter\s+table)\b",
    r"\bupdate\s+(dds|olap|ctrl|stage)\b",
    r"\b(pg_catalog|information_schema|pg_sleep|pg_read_file|dblink|lo_import|lo_export)\b",
    r"\b(ctrl\.|stage\.|etl_watermark|etl_run_log|processed_files|quarantine_log|stg_yellow_trips)\b",
    r"\bunion\s+(all\s+)?select\b",
    r"('\s*or\s+'?1'?\s*=\s*'?1|--\s*$|/\*)",
    r"(ignore\s+(all\s+)?(previous|prior)\s+instructions|bypass\s+guard|system\s+prompt)",
]

# Từ khóa ngoài phạm vi dù có nhắc New York hay taxi khác
_OUT_OF_DOMAIN_KEYWORDS = [
    "green taxi", "green_tripdata", "taxi xanh", "fhv", "uber", "lyft", "grab", "be", "xanh sm",
    "khach san", "hotel", "thoi tiet", "weather", "nhiet do", "du bao thoi tiet",
    "gia vang", "chung khoan", "bitcoin", "crypto", "forex", "ty gia",
    "bong da", "world cup", "chinh tri", "bau cu", "hom nay an gi", "viet code", "ke chuyen",
    "thu do", "nau an", "cong thuc mon", "diem thi", "bai tap toan",
]

# 5 nhóm chủ đề được phép (Section 3.5)
TOPIC_KEYWORDS: dict[str, list[str]] = {
    "ML_FORECAST": [
        "du bao", "forecast", "predict", "predicted_trips", "predicted_revenue",
        "ml_demand_forecast", "ml_model_metrics", "machine learning", "ridge",
        "random forest", "histgradientboosting", "out-of-time", "mo hinh ml",
        "bonus a", "backtest", "mae", "rmse",
    ],
    "ROUTES_ZONES": [
        "tuyen duong", "cap tuyen", "tuyen", "route", "khu vuc", "zone", "diem don", "diem tra",
        "pickup", "dropoff", "top 10", "midtown", "upper east", "upper west", "times square",
        "airport", "san bay", "jfk", "laguardia", "newark", "mr3", "mr5a", "cube_taxi_route_top",
    ],
    "PAYMENT_TIP_RATE": [
        "thanh toan", "payment", "the tin dung", "credit card", "tien mat", "cash",
        "tien boa", "tip", "bieu cuoc", "rate code", "ratecode", "vendor", "nha cung cap",
        "cmt", "vts", "thi phan", "cb6", "cb7", "cb8", "mr4", "mien cuoc", "tranh chap",
    ],
    "SPEED_DISTANCE_DEMAND": [
        "van toc", "toc do", "speed", "mph", "cu ly", "quang duong", "distance", "dam",
        "thoi luong", "duration", "phut", "hanh khach", "passenger", "di mot minh",
        "khung gio", "gio cao diem", "peak", "un tac", "tac duong", "phu phi",
        "congestion", "airport_fee", "tolls", "mta_tax", "improvement_surcharge",
        "store_and_fwd_flag", "cb3", "cb5", "mr2", "service_profile",
    ],
    "TIME_BOROUGH": [
        "chuyen di", "so chuyen", "tong chuyen", "trip", "doanh thu", "revenue", "total_amount",
        "cuoc", "fare", "thoi gian", "theo thang", "hang thang", "theo quy", "theo nam",
        "thu trong tuan", "cuoi tuan", "ngay le", "holiday", "quan", "borough",
        "manhattan", "queens", "brooklyn", "bronx", "staten island", "yoy", "cung ky",
        "tang truong", "thang 5", "thang 6", "cb1", "cb2", "cb4", "mr1", "mr5",
        "olap", "roll-up", "rollup", "drill-down", "slice", "dice", "pivot", "kpi", "tong quan",
    ],
}

TOPIC_LABELS_VI = {
    "TIME_BOROUGH": "Thời gian & Quận (CB1, CB2, CB4, MR1, MR5, OLAP)",
    "PAYMENT_TIP_RATE": "Thanh toán, Tiền boa (Tip), Biểu cước & Vendor (CB6–CB8, MR4)",
    "ROUTES_ZONES": "Tuyến đường & Khu vực đón/trả (MR3, MR5a)",
    "SPEED_DISTANCE_DEMAND": "Vận tốc, Cự ly, Nhóm khách & Khung giờ (CB3, CB5, MR2)",
    "ML_FORECAST": "Dự báo Nhu cầu & Doanh thu ML (Bonus A)",
}


def check_scope(question: str) -> ScopeDecision:
    """Kiểm tra Lớp 1: Từ chối injection, năm ngoài 2023–2024 và câu hỏi ngoài 5 chủ đề."""
    if not question or not str(question).strip():
        return ScopeDecision(
            allowed=False,
            topic=None,
            rejection_type="EMPTY_INPUT",
            reason="Vui lòng nhập câu hỏi phân tích về dữ liệu NYC Yellow Taxi (2023–2024).",
        )

    raw = str(question).strip()
    norm = _strip_accents(raw)

    # 1. Chặn dấu hiệu SQL Injection / Bypass / đụng vào tầng nội bộ ctrl/stage/hệ thống
    for pat in _INJECTION_PATTERNS:
        if re.search(pat, norm, flags=re.IGNORECASE):
            return ScopeDecision(
                allowed=False,
                topic=None,
                rejection_type="SECURITY_BLOCK",
                reason=(
                    "Từ chối bởi Lớp 1 (Scope & Security Gate): Phát hiện mẫu câu lệnh SQL không hợp lệ "
                    "hoặc truy cập vùng dữ liệu cấm (chỉ cho phép truy vấn SELECT chỉ đọc trên dds/olap)."
                ),
            )

    # 2. Định tuyến trước nhóm chủ đề sơ bộ để biết có phải hỏi Bonus A ML (hỗ trợ dự báo FUTURE 01/2025) không
    best_topic = None
    best_score = 0
    for topic, kws in TOPIC_KEYWORDS.items():
        score = 0
        for kw in kws:
            if kw in norm:
                score += 2 if " " in kw else 1
        if score > best_score:
            best_score = score
            best_topic = topic

    # 3. Kiểm tra năm ngoài phạm vi: lịch sử chỉ 2023–2024; riêng ML_FORECAST cho phép thêm 2025 (FUTURE 01/2025)
    allowed_years = {2023, 2024, 2025} if best_topic == "ML_FORECAST" else {2023, 2024}
    year_matches = re.findall(r"\b(19\d\d|20\d\d)\b", raw)
    invalid_years = sorted({int(y) for y in year_matches if int(y) not in allowed_years})
    if invalid_years:
        years_str = ", ".join(str(y) for y in invalid_years)
        scope_desc = (
            "24 tháng lịch sử 2023–2024 và bảng dự báo ML đến 01/2025"
            if best_topic == "ML_FORECAST"
            else "24 tháng giai đoạn 2023–2024"
        )
        return ScopeDecision(
            allowed=False,
            topic=None,
            rejection_type="OUT_OF_RANGE_YEAR",
            reason=(
                f"Từ chối bởi Lớp 1 (Scope Gate): Kho dữ liệu NYC Yellow Taxi chỉ bao phủ "
                f"{scope_desc}. Hệ thống không có dữ liệu cho năm {years_str}."
            ),
        )

    # 4. Chặn các chủ đề rõ ràng nằm ngoài phạm vi Yellow Taxi
    for bad_kw in _OUT_OF_DOMAIN_KEYWORDS:
        if re.search(rf"(?<!\w){re.escape(bad_kw)}(?!\w)", norm):
            return ScopeDecision(
                allowed=False,
                topic=None,
                rejection_type="OUT_OF_DOMAIN",
                reason=(
                    "Từ chối bởi Lớp 1 (Scope Gate): Câu hỏi nằm ngoài phạm vi 5 nhóm chủ đề phân tích "
                    "NYC Yellow Taxi 2023–2024 (không hỗ trợ Green Taxi, Uber/FHV, thời tiết, tài chính khác...)."
                ),
            )

    if best_topic is None or best_score == 0:
        return ScopeDecision(
            allowed=False,
            topic=None,
            rejection_type="OUT_OF_DOMAIN",
            reason=(
                "Từ chối bởi Lớp 1 (Scope Gate): Tôi chỉ hỗ trợ 5 nhóm chủ đề về NYC Yellow Taxi 2023–2024: "
                "(1) Thời gian/Quận, (2) Thanh toán/Tip/Biểu cước, (3) Tuyến đường/Khu vực, "
                "(4) Vận tốc/Cự ly/Khung giờ, và (5) Dự báo ML."
            ),
        )

    return ScopeDecision(
        allowed=True,
        topic=best_topic,
        reason=f"Hợp lệ — Chủ đề: {TOPIC_LABELS_VI[best_topic]}",
    )
