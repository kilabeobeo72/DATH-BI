import gc
import io
import os
import shutil
import pyarrow.parquet as pq

if 'data_exporter' not in globals():
    try:
        from mage_ai.data_preparation.decorators import data_exporter
    except ImportError:
        def data_exporter(fn):
            return fn

from mage_project.custom.db_utils import get_pg_connection
from mage_project.transformers.prepare_staging_batch import (
    EXPECTED_SOURCE_COLUMNS,
    STAGING_COLUMNS_ORDER,
    normalize_dataframe_batch,
)

DEFAULT_CHUNK_SIZE = 150_000


def archive_landing_files(
    files_summary: list,
    archive_dir: str = None,
    landing_dir: str = None,
    batch_id: str = None,
) -> list:
    """
    Di chuyển an toàn các file Parquet đã xử lý sang thư mục data/archive/
    (bảo toàn cấu trúc thư mục con năm 2023/2024 nếu nằm trong landing_dir).
    """
    if not files_summary:
        return []

    target_root = archive_dir or os.getenv("DATA_ARCHIVE_DIR", "/home/src/data/archive")
    source_root = landing_dir or os.getenv("DATA_LANDING_DIR", "/home/src/data/landing")
    os.makedirs(target_root, exist_ok=True)

    archived_paths = []
    for item in files_summary:
        src_path = item.get("file_path")
        file_name = item.get("file_name")
        if not src_path or not os.path.exists(src_path):
            continue

        try:
            rel_path = os.path.relpath(src_path, source_root)
            if rel_path.startswith(".."):
                rel_path = file_name
        except ValueError:
            rel_path = file_name

        dest_path = os.path.join(target_root, rel_path)
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        if os.path.exists(dest_path):
            stem, ext = os.path.splitext(dest_path)
            suffix = batch_id or "archived"
            dest_path = f"{stem}_{suffix}{ext}"

        shutil.move(src_path, dest_path)
        archived_paths.append({"file_name": file_name, "archived_to": dest_path})
        print(f"[archive] Moved {file_name} -> {dest_path}")

    return archived_paths


@data_exporter
def export_to_staging(staged_payload, *args, **kwargs):
    """
    Bước 4 (Thành viên 2 - Thạch Ý):
    - Áp dụng chiến lược Truncate & Reload cho tầng Staging: TRUNCATE TABLE stage.stg_yellow_trips.
    - Đọc từng file Parquet với column projection + iter_batches(chunk_size) để tối ưu RAM.
    - Dùng SET LOCAL synchronous_commit = OFF trong staging transaction để tăng tốc COPY FROM STDIN.
    - Ghi nhận trạng thái 'STAGED' vào ctrl.processed_files & ctrl.etl_run_log.
    - Hỗ trợ cơ chế archive an toàn (mặc định lưu sang archive sau bước commit_watermark_log,
      hoặc lưu ngay nếu đặt archive_mode='on_stage').
    """
    watermark_ctx = staged_payload.get("watermark_ctx", {})
    files_to_process = staged_payload.get("files_to_process", [])
    batch_id = staged_payload.get("batch_id")
    ingested_at = staged_payload.get("ingested_at")
    run_id = watermark_ctx.get("run_id")

    chunk_size = int(kwargs.get("chunk_size", os.getenv("STAGING_CHUNK_SIZE", DEFAULT_CHUNK_SIZE)))
    archive_files = bool(kwargs.get("archive_files", staged_payload.get("archive_files", False)))
    archive_mode = str(kwargs.get("archive_mode", os.getenv("ARCHIVE_MODE", "after_commit"))).lower().strip()
    archive_dir = kwargs.get("archive_dir") or staged_payload.get("archive_dir")
    landing_dir = kwargs.get("landing_dir") or staged_payload.get("landing_dir")

    conn = get_pg_connection()
    conn.autocommit = False
    cursor = conn.cursor()

    total_extracted_rows = 0
    files_summary = []

    try:
        print(f"[export_to_staging] Truncating stage.stg_yellow_trips for batch {batch_id}...")
        cursor.execute("SET LOCAL synchronous_commit = OFF;")
        cursor.execute("TRUNCATE TABLE stage.stg_yellow_trips;")

        copy_sql = (
            f"COPY stage.stg_yellow_trips ({','.join(STAGING_COLUMNS_ORDER)}) "
            f"FROM STDIN WITH (FORMAT CSV, HEADER FALSE, NULL '')"
        )

        for file_info in files_to_process:
            file_path = file_info["file_path"]
            file_name = file_info["file_name"]
            file_mtime = file_info["file_mtime"]
            print(f"[export_to_staging] Loading file: {file_name} (chunk_size={chunk_size:,})...")

            parquet_file = pq.ParquetFile(file_path)
            projected_cols = [
                c for c in parquet_file.schema_arrow.names
                if c in EXPECTED_SOURCE_COLUMNS
            ]
            file_rows = 0

            for batch in parquet_file.iter_batches(batch_size=chunk_size, columns=projected_cols or None):
                df_chunk = batch.to_pandas()
                df_normalized = normalize_dataframe_batch(
                    df_chunk,
                    batch_id=batch_id,
                    source_file=file_name,
                    ingested_at=ingested_at,
                )

                csv_buffer = io.StringIO()
                df_normalized.to_csv(csv_buffer, index=False, header=False, sep=",", na_rep="")
                csv_buffer.seek(0)

                cursor.copy_expert(copy_sql, csv_buffer)
                file_rows += len(df_normalized)

                del df_chunk, df_normalized, csv_buffer

            total_extracted_rows += file_rows
            files_summary.append({
                "file_path": file_path,
                "file_name": file_name,
                "file_mtime": file_mtime,
                "row_count": file_rows,
            })

            cursor.execute(
                """
                INSERT INTO ctrl.processed_files (
                    file_name, file_mtime, batch_id, row_count, status, processed_at
                ) VALUES (
                    %s, %s, %s, %s, 'STAGED', CURRENT_TIMESTAMP
                )
                ON CONFLICT (file_name) DO UPDATE
                SET file_mtime = EXCLUDED.file_mtime,
                    batch_id = EXCLUDED.batch_id,
                    row_count = EXCLUDED.row_count,
                    status = 'STAGED',
                    processed_at = CURRENT_TIMESTAMP;
                """,
                (file_name, file_mtime, batch_id, file_rows),
            )
            gc.collect()
            print(f"[export_to_staging] Finished {file_name}: {file_rows:,} rows staged.")

        if run_id:
            cursor.execute(
                """
                UPDATE ctrl.etl_run_log
                SET files_processed = %s,
                    rows_extracted = %s,
                    records_extracted = %s
                WHERE run_id = %s;
                """,
                (len(files_to_process), total_extracted_rows, total_extracted_rows, run_id),
            )

        conn.commit()
        print(
            f"[export_to_staging] Batch {batch_id} complete: {len(files_to_process)} files, "
            f"{total_extracted_rows:,} total rows staged."
        )

    except Exception as exc:
        conn.rollback()
        err_msg = str(exc)
        print(f"[export_to_staging] Error during staging export: {err_msg}")
        try:
            with conn.cursor() as err_cur:
                if run_id:
                    err_cur.execute(
                        """
                        UPDATE ctrl.etl_run_log
                        SET status = 'FAILED', error_message = %s, finished_at = CURRENT_TIMESTAMP
                        WHERE run_id = %s;
                        """,
                        (err_msg, run_id),
                    )
                err_cur.execute(
                    """
                    UPDATE ctrl.etl_watermark
                    SET last_status = 'FAILED', updated_at = CURRENT_TIMESTAMP
                    WHERE pipeline_name = 'etl_taxi_trips';
                    """
                )
                conn.commit()
        except Exception:
            pass
        raise
    finally:
        cursor.close()
        conn.close()

    archived_files = []
    if archive_files and archive_mode == "on_stage":
        archived_files = archive_landing_files(
            files_summary,
            archive_dir=archive_dir,
            landing_dir=landing_dir,
            batch_id=batch_id,
        )

    staged_payload["total_extracted_rows"] = total_extracted_rows
    staged_payload["files_summary"] = files_summary
    staged_payload["archive_files"] = archive_files
    staged_payload["archive_mode"] = archive_mode
    staged_payload["archive_dir"] = archive_dir
    staged_payload["landing_dir"] = landing_dir
    staged_payload["archived_files"] = archived_files
    return staged_payload
