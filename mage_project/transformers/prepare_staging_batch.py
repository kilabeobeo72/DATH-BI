from datetime import datetime
import pandas as pd

if 'transformer' not in globals():
    try:
        from mage_ai.data_preparation.decorators import transformer
    except ImportError:
        def transformer(fn):
            return fn


# Bản đồ ánh xạ cột giải quyết triệt để Schema Drift giữa 2023 và 2024
COLUMN_MAPPING = {
    "VendorID": "vendor_id",
    "vendor_id": "vendor_id",
    "RatecodeID": "ratecode_id",
    "ratecode_id": "ratecode_id",
    "PULocationID": "pu_location_id",
    "pu_location_id": "pu_location_id",
    "DOLocationID": "do_location_id",
    "do_location_id": "do_location_id",
    "Airport_fee": "airport_fee",
    "airport_fee": "airport_fee",
    "store_and_fwd_flag": "store_and_fwd_flag",
    "tpep_pickup_datetime": "tpep_pickup_datetime",
    "tpep_dropoff_datetime": "tpep_dropoff_datetime",
    "passenger_count": "passenger_count",
    "trip_distance": "trip_distance",
    "payment_type": "payment_type",
    "fare_amount": "fare_amount",
    "extra": "extra",
    "mta_tax": "mta_tax",
    "tip_amount": "tip_amount",
    "tolls_amount": "tolls_amount",
    "improvement_surcharge": "improvement_surcharge",
    "total_amount": "total_amount",
    "congestion_surcharge": "congestion_surcharge",
}

EXPECTED_SOURCE_COLUMNS = set(COLUMN_MAPPING.keys()) | set(COLUMN_MAPPING.values())

STAGING_COLUMNS_ORDER = [
    "batch_id",
    "source_file",
    "ingested_at",
    "vendor_id",
    "tpep_pickup_datetime",
    "tpep_dropoff_datetime",
    "passenger_count",
    "trip_distance",
    "ratecode_id",
    "store_and_fwd_flag",
    "pu_location_id",
    "do_location_id",
    "payment_type",
    "fare_amount",
    "extra",
    "mta_tax",
    "tip_amount",
    "tolls_amount",
    "improvement_surcharge",
    "total_amount",
    "congestion_surcharge",
    "airport_fee",
]


def normalize_dataframe_batch(df: pd.DataFrame, batch_id: str, source_file: str, ingested_at: str) -> pd.DataFrame:
    """
    Chuẩn hóa một batch dữ liệu từ file Parquet (2023 hoặc 2024):
    1. Đổi tên cột đồng bộ snake_case (VendorID -> vendor_id, Airport_fee -> airport_fee...).
    2. Xử lý kiểu dữ liệu Schema Drift (Int64 nullable cho ID/số khách, float64 cho tiền & cự ly).
    3. Tối ưu chuẩn hóa store_and_fwd_flag bằng xử lý vectorized để giảm chi phí cấp phát RAM.
    4. Gắn bộ 3 cột Lineage: batch_id, source_file, ingested_at và sắp xếp đúng 22 cột stage.
    """
    df = df.rename(columns=lambda col: COLUMN_MAPPING.get(col, col.lower()))

    int_cols = ["vendor_id", "ratecode_id", "pu_location_id", "do_location_id", "payment_type", "passenger_count"]
    for col in int_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")
        else:
            df[col] = pd.Series([pd.NA] * len(df), dtype="Int64")

    float_cols = [
        "trip_distance", "fare_amount", "extra", "mta_tax", "tip_amount",
        "tolls_amount", "improvement_surcharge", "total_amount",
        "congestion_surcharge", "airport_fee",
    ]
    for col in float_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
        else:
            df[col] = 0.0

    df["tpep_pickup_datetime"] = pd.to_datetime(df["tpep_pickup_datetime"], errors="coerce")
    df["tpep_dropoff_datetime"] = pd.to_datetime(df["tpep_dropoff_datetime"], errors="coerce")

    if "store_and_fwd_flag" in df.columns:
        s_flag = df["store_and_fwd_flag"].astype("string").str.strip()
        df["store_and_fwd_flag"] = s_flag.mask(
            s_flag.isna() | s_flag.isin(["", "nan", "None", "<NA>"]),
            other=pd.NA,
        )
    else:
        df["store_and_fwd_flag"] = pd.NA

    df["batch_id"] = batch_id
    df["source_file"] = source_file
    df["ingested_at"] = ingested_at

    return df[STAGING_COLUMNS_ORDER]


@transformer
def prepare_staging_batch(extract_payload, *args, **kwargs):
    """
    Bước 3 (Thành viên 2 - Thạch Ý):
    - Tiếp nhận danh sách tệp từ extract_parquet_landing.
    - Gắn timestamp ingested_at cho toàn bộ đợt nạp và giữ nguyên metadata archive/batch_size.
    """
    payload = extract_payload or {}
    watermark_ctx = payload.get("watermark_ctx", {})
    files_to_process = payload.get("files_to_process", [])
    batch_id = watermark_ctx.get("batch_id")
    ingested_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    print(
        f"[prepare_staging_batch] Ready to stage {len(files_to_process)}/{payload.get('total_eligible_files', len(files_to_process))} "
        f"files for batch={batch_id} at {ingested_at}"
    )

    return {
        "watermark_ctx": watermark_ctx,
        "files_to_process": files_to_process,
        "ingested_at": ingested_at,
        "batch_id": batch_id,
        "archive_files": payload.get("archive_files", False),
        "archive_dir": payload.get("archive_dir"),
        "landing_dir": payload.get("landing_dir"),
        "batch_size": payload.get("batch_size"),
        "remaining_files": payload.get("remaining_files", 0),
    }
