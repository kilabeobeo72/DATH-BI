from datetime import datetime
import glob
import os

if 'data_loader' not in globals():
    try:
        from mage_ai.data_preparation.decorators import data_loader
    except ImportError:
        def data_loader(fn):
            return fn

from mage_project.custom.db_utils import get_db_cursor
from mage_project.data_loaders.load_watermark_and_cet import parse_cet_override


def _parse_bool(val, default=False) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() in ("1", "true", "yes", "on")


def _resolve_landing_dir() -> str:
    landing_dir = os.getenv("DATA_LANDING_DIR", "/home/src/data/landing")
    if os.path.exists(landing_dir):
        return landing_dir
    local_candidate = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data", "landing"))
    if os.path.exists(local_candidate):
        return local_candidate
    return landing_dir


def _resolve_archive_dir() -> str:
    archive_dir = os.getenv("DATA_ARCHIVE_DIR", "/home/src/data/archive")
    if os.path.exists(archive_dir):
        return archive_dir
    local_candidate = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data", "archive"))
    return local_candidate


@data_loader
def extract_parquet_landing(watermark_ctx, *args, **kwargs):
    """
    Bước 2 (Thành viên 2 - Thạch Ý):
    - Quét thư mục DATA_LANDING_DIR bằng glob (hỗ trợ subfolder 2023, 2024 và loại bỏ archive/).
    - Lọc đúng tệp Yellow Taxi: yellow_tripdata_*.parquet (loại bỏ green taxi hoặc file tạm).
    - Tra cứu danh sách file đã xử lý thành công trong ctrl.processed_files.
    - Áp dụng cơ chế Ingestion Window chuẩn xác:
        + Full Load: lấy toàn bộ tệp chưa LOADED (hoặc <= cet_override nếu có).
        + Incremental Load: chỉ tiếp nhận các tệp mới có LSET < file_mtime <= CET (hỗ trợ cet_override).
    - Sắp xếp theo trình tự thời gian (2023-01 -> 2024-12) và cắt lát theo batch_size.
    - Đóng gói metadata cấu hình archive_files để tự động dọn vào data/archive/ sau khi commit.
    """
    landing_dir = _resolve_landing_dir()
    archive_dir = _resolve_archive_dir()

    ctx = dict(watermark_ctx or {})
    load_mode = str(ctx.get("load_mode", "incremental")).lower().strip()
    lset_str = ctx.get("lset", "1900-01-01 00:00:00")

    # Cho phép ghi đè cet_override trực tiếp ở block này nếu test độc lập hoặc truyền runtime var
    direct_override = kwargs.get("cet_override")
    if direct_override and str(direct_override).strip().upper() not in ("", "AUTO"):
        cet_str = parse_cet_override(direct_override)
        ctx["cet"] = cet_str
        ctx["cet_override_used"] = True
    else:
        cet_str = ctx.get("cet") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ctx["cet"] = cet_str

    lset_dt = datetime.strptime(lset_str, "%Y-%m-%d %H:%M:%S")
    cet_dt = datetime.strptime(cet_str, "%Y-%m-%d %H:%M:%S")

    # 1. Quét toàn bộ file parquet trong landing (bỏ qua nếu vô tình nằm trong archive)
    search_pattern = os.path.join(landing_dir, "**", "*.parquet")
    all_files = sorted(glob.glob(search_pattern, recursive=True))
    norm_archive = os.path.normcase(os.path.abspath(archive_dir))

    # 2. Lấy danh sách file đã nạp thành công từ database
    loaded_files = set()
    with get_db_cursor() as (conn, cursor):
        cursor.execute("SELECT file_name FROM ctrl.processed_files WHERE status = 'LOADED';")
        for row in cursor.fetchall():
            loaded_files.add(row[0])

    # 3. Lọc và chuẩn hóa danh sách file
    seen_file_names = set()
    eligible_files = []

    for file_path in all_files:
        abs_path = os.path.normcase(os.path.abspath(file_path))
        if abs_path.startswith(norm_archive):
            continue

        file_name = os.path.basename(file_path)
        if not (file_name.startswith("yellow_tripdata_") and file_name.endswith(".parquet")):
            continue

        if file_name in seen_file_names:
            print(f"[extract_parquet_landing] Bỏ qua bản trùng tên tệp: {file_path}")
            continue
        seen_file_names.add(file_name)

        if file_name in loaded_files:
            continue

        mtime_epoch = os.path.getmtime(file_path)
        file_mtime = datetime.fromtimestamp(mtime_epoch)
        file_size = os.path.getsize(file_path)

        if file_mtime > cet_dt:
            continue

        if load_mode == "full" or lset_str == "1900-01-01 00:00:00" or file_mtime > lset_dt:
            eligible_files.append({
                "file_path": file_path,
                "file_name": file_name,
                "file_mtime": file_mtime.strftime("%Y-%m-%d %H:%M:%S"),
                "file_size": file_size,
            })

    # 4. Sắp xếp theo tên tệp để đảm bảo thứ tự tháng 2023-01 .. 2024-12
    eligible_files.sort(key=lambda x: x["file_name"])
    total_eligible = len(eligible_files)

    # 5. Chia batch để tối ưu RAM khi nạp 24 tháng (~72 triệu dòng)
    batch_size_raw = kwargs.get("batch_size", os.getenv("INGEST_BATCH_SIZE"))
    applied_batch_size = None
    selected_files = eligible_files
    if batch_size_raw is not None and str(batch_size_raw).strip() != "":
        try:
            batch_size = int(batch_size_raw)
            if batch_size > 0:
                applied_batch_size = batch_size
                selected_files = eligible_files[:batch_size]
        except (ValueError, TypeError):
            pass

    archive_files = _parse_bool(
        kwargs.get("archive_files", os.getenv("ARCHIVE_PROCESSED_FILES")),
        default=False,
    )
    remaining_files = max(0, total_eligible - len(selected_files))

    print(
        f"[extract_parquet_landing] Mode={load_mode}, Ingestion Window=({lset_str}, {cet_str}], "
        f"Selected {len(selected_files)}/{total_eligible} files (remaining={remaining_files}, "
        f"batch_size={applied_batch_size}, archive_files={archive_files}): "
        f"{[f['file_name'] for f in selected_files]}"
    )

    return {
        "watermark_ctx": ctx,
        "files_to_process": selected_files,
        "total_files_found": len(selected_files),
        "total_eligible_files": total_eligible,
        "remaining_files": remaining_files,
        "batch_size": applied_batch_size,
        "archive_files": archive_files,
        "archive_dir": archive_dir,
        "landing_dir": landing_dir,
    }
