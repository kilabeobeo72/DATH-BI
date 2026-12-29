"""Bước 3.1: Trích xuất dữ liệu tổng hợp từ DDS và sinh đặc trưng trễ (không rò rỉ tương lai)."""

from datetime import date, timedelta
import pandas as pd

TIMES_OF_DAY = ["Đêm", "Sáng", "Trưa", "Chiều", "Tối"]


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    next_month = date(year + (month // 12), (month % 12) + 1, 1)
    last_day = next_month - timedelta(days=1)
    offset = (last_day.weekday() - weekday) % 7
    return last_day - timedelta(days=offset)


def _observed_fixed_holiday(d: date) -> date:
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def get_ny_holidays(years) -> set:
    holidays = set()
    for y in years:
        for fd in (
            date(y, 1, 1),
            date(y, 6, 19),
            date(y, 7, 4),
            date(y, 11, 11),
            date(y, 12, 25),
        ):
            holidays.add(fd)
            holidays.add(_observed_fixed_holiday(fd))
        holidays.add(_nth_weekday_of_month(y, 1, 0, 3))
        holidays.add(_nth_weekday_of_month(y, 2, 0, 3))
        holidays.add(_last_weekday_of_month(y, 5, 0))
        holidays.add(_nth_weekday_of_month(y, 9, 0, 1))
        holidays.add(_nth_weekday_of_month(y, 10, 0, 2))
        holidays.add(_nth_weekday_of_month(y, 11, 3, 4))
    return holidays


def load_aggregated_daily_series(conn) -> pd.DataFrame:
    """
    Rút trích chuỗi thời gian tổng hợp theo (full_date, borough, time_of_day) từ dds.fact_taxitrip.
    Loại borough = 'Unknown' để tránh nhiễu các chuyến không rõ địa điểm, vẫn giữ 5 quận NYC + EWR.
    """
    sql = """
        SELECT
            d.full_date::DATE AS full_date,
            l.borough,
            t.time_of_day,
            SUM(f.trip_count)::BIGINT AS actual_trips,
            SUM(f.total_amount)::DOUBLE PRECISION AS actual_revenue
        FROM dds.fact_taxitrip f
        JOIN dds.dim_date d ON f.pickup_date_key = d.date_key
        JOIN dds.dim_time t ON f.pickup_time_key = t.time_key
        JOIN dds.dim_location l ON f.pickup_location_key = l.location_key
        WHERE d.full_date BETWEEN DATE '2023-01-01' AND DATE '2024-12-31'
          AND l.borough <> 'Unknown'
        GROUP BY d.full_date, l.borough, t.time_of_day
        ORDER BY d.full_date, l.borough, t.time_of_day;
    """
    df = pd.read_sql(sql, conn)
    if df.empty:
        raise RuntimeError("Bảng dds.fact_taxitrip chưa có dữ liệu để huấn luyện ML.")

    df["full_date"] = pd.to_datetime(df["full_date"])
    min_d = df["full_date"].min()
    max_d = df["full_date"].max()

    all_dates = pd.date_range(min_d, max_d, freq="D")
    boroughs = sorted(df["borough"].unique().tolist())

    grid = pd.MultiIndex.from_product(
        [all_dates, boroughs, TIMES_OF_DAY],
        names=["full_date", "borough", "time_of_day"],
    ).to_frame(index=False)

    merged = grid.merge(df, on=["full_date", "borough", "time_of_day"], how="left")
    merged["actual_trips"] = merged["actual_trips"].fillna(0).astype("int64")
    merged["actual_revenue"] = merged["actual_revenue"].fillna(0.0).astype("float64")
    return add_calendar_and_lag_features(merged)


def add_calendar_and_lag_features(df: pd.DataFrame) -> pd.DataFrame:
    """Sinh thuộc tính lịch và đặc trưng trễ (chỉ dùng quá khứ: t-1, t-7, trung bình 7 ngày trước)."""
    df = df.copy()
    df["full_date"] = pd.to_datetime(df["full_date"])
    df = df.sort_values(["borough", "time_of_day", "full_date"]).reset_index(drop=True)

    years = sorted(df["full_date"].dt.year.unique().tolist())
    holidays = get_ny_holidays(years)

    df["month_number"] = df["full_date"].dt.month.astype("int32")
    df["day_number_of_week"] = (df["full_date"].dt.weekday + 1).astype("int32")  # 1=Thứ 2 .. 7=CN
    df["is_weekend"] = (df["day_number_of_week"] >= 6).astype("int32")
    df["is_holiday"] = df["full_date"].dt.date.isin(holidays).astype("int32")

    grp = df.groupby(["borough", "time_of_day"], sort=False)
    df["lag_1d_trips"] = grp["actual_trips"].shift(1)
    df["lag_7d_trips"] = grp["actual_trips"].shift(7)
    df["rolling_7d_avg_trips"] = grp["actual_trips"].transform(lambda s: s.shift(1).rolling(7).mean())

    df["lag_1d_revenue"] = grp["actual_revenue"].shift(1)
    df["lag_7d_revenue"] = grp["actual_revenue"].shift(7)
    df["rolling_7d_avg_revenue"] = grp["actual_revenue"].transform(lambda s: s.shift(1).rolling(7).mean())

    return df


FEATURE_COLUMNS_CAT = ["borough", "time_of_day"]
FEATURE_COLUMNS_NUM = [
    "month_number",
    "day_number_of_week",
    "is_weekend",
    "is_holiday",
    "lag_1d_trips",
    "lag_7d_trips",
    "rolling_7d_avg_trips",
    "lag_1d_revenue",
    "lag_7d_revenue",
    "rolling_7d_avg_revenue",
]
FEATURE_COLUMNS = FEATURE_COLUMNS_CAT + FEATURE_COLUMNS_NUM
