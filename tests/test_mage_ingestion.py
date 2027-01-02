"""
Bộ kiểm thử tự động cho phần việc Ingestion của Thạch Ý (23120411)
- Kiểm tra Quét tệp & Lọc theo Ingestion Window (24 tháng 2023-2024)
- Kiểm tra Chuẩn hóa Schema Drift 2023 vs 2024
- Kiểm tra Gắn cột Lineage (batch_id, source_file, ingested_at)
- Kiểm tra Cơ chế Watermark (LSET/CET), biến cet_override & Commit trạng thái
- Kiểm tra Cơ chế Archive an toàn sau Commit

Cách chạy:
    python tests/test_mage_ingestion.py
    python -m pytest tests/test_mage_ingestion.py -v
"""

import os
import sys
import tempfile
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

# Thêm root vào sys.path để import mage_project
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import pyarrow.parquet as pq
from mage_project.transformers.prepare_staging_batch import (
    STAGING_COLUMNS_ORDER,
    normalize_dataframe_batch,
    prepare_staging_batch,
)
from mage_project.data_loaders.load_watermark_and_cet import (
    load_watermark_and_cet,
    parse_cet_override,
)
from mage_project.data_loaders.extract_parquet_landing import extract_parquet_landing
from mage_project.data_exporters.export_to_staging import archive_landing_files
from mage_project.data_exporters.commit_watermark_log import commit_watermark_log


def print_header(title):
    print("\n" + "=" * 70)
    print(f"  {title}")
    print("=" * 70)


def test_schema_drift():
    print_header("TEST 1: Chuẩn hóa Schema Drift (2023 vs 2024)")
    f2023 = os.path.join(ROOT_DIR, "data", "landing", "2023", "yellow_tripdata_2023-01.parquet")
    f2024 = os.path.join(ROOT_DIR, "data", "landing", "2024", "yellow_tripdata_2024-01.parquet")

    for year, fpath in [("2023 (airport_fee thường, float count)", f2023), ("2024 (Airport_fee hoa, int64)", f2024)]:
        if not os.path.exists(fpath):
            print(f"  [SKIP] Không tìm thấy file: {fpath}")
            continue

        table = pq.read_table(fpath).slice(0, 500)
        df_raw = table.to_pandas()
        df_norm = normalize_dataframe_batch(
            df_raw,
            batch_id="batch_test_drift",
            source_file=os.path.basename(fpath),
            ingested_at="2026-11-19 20:00:00",
        )

        assert list(df_norm.columns) == STAGING_COLUMNS_ORDER, "Sai thứ tự hoặc thiếu cột staging!"
        assert str(df_norm["passenger_count"].dtype) == "Int64", "passenger_count chưa về Int64!"
        assert str(df_norm["vendor_id"].dtype) == "Int64", "vendor_id chưa về Int64!"
        assert "float" in str(df_norm["airport_fee"].dtype), "airport_fee chưa về float!"
        assert df_norm["batch_id"].iloc[0] == "batch_test_drift"
        assert df_norm["source_file"].iloc[0] == os.path.basename(fpath)
        assert df_norm["ingested_at"].iloc[0] == "2026-11-19 20:00:00"

        print(f"  [PASS] {year}: Chuẩn hóa 500 dòng thành công! Cột chuẩn xác 22/22.")


def test_file_discovery_and_filtering():
    print_header("TEST 2: Quét tệp Parquet & Lọc Ingestion Window")

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchall.return_value = [("yellow_tripdata_2023-01.parquet",)]

    ctx = {
        "pipeline_name": "etl_taxi_trips",
        "load_mode": "incremental",
        "batch_id": "batch_test_extract",
        "lset": "2023-01-01 00:00:00",
        "cet": "2030-01-01 00:00:00",
    }

    with patch("mage_project.data_loaders.extract_parquet_landing.get_db_cursor") as mock_get_db:
        mock_get_db.return_value.__enter__.return_value = (mock_conn, mock_cursor)
        payload = extract_parquet_landing(ctx, batch_size=5)

        files = payload["files_to_process"]
        file_names = [f["file_name"] for f in files]
        assert not any(f.startswith("green_") for f in file_names), "Chứa file green_ taxi không hợp lệ!"
        assert "yellow_tripdata_2023-01.parquet" not in file_names, "File đã LOADED bị nạp lặp lại!"
        assert len(files) <= 5
        assert payload["total_eligible_files"] >= len(files)
        print("  [PASS] Tự động lọc Ingestion Window, loại bỏ Green Taxi và chống nạp trùng tệp cũ!")


def test_watermark_lifecycle():
    print_header("TEST 3: Vòng đời Watermark (CET đầu pipeline -> LSET cuối pipeline)")
    mock_conn = MagicMock()
    mock_cursor = MagicMock()

    mock_cursor.fetchone.side_effect = [
        (datetime(2026, 11, 10, 8, 0, 0),),
        (101,),
    ]

    with patch("mage_project.data_loaders.load_watermark_and_cet.get_db_cursor") as mock_get_db:
        mock_get_db.return_value.__enter__.return_value = (mock_conn, mock_cursor)
        ctx = load_watermark_and_cet(load_mode="incremental")

        assert ctx["lset"] == "2026-11-10 08:00:00"
        assert ctx["run_id"] == 101
        assert ctx["cet_override_used"] is False
        assert "cet" in ctx

    stg_payload = prepare_staging_batch({"watermark_ctx": ctx, "files_to_process": []})
    assert stg_payload["batch_id"] == ctx["batch_id"]

    mock_conn2 = MagicMock()
    mock_cur2 = MagicMock()
    mock_cur2.fetchone.side_effect = [
        (2986361,),
        (80405,),
    ]

    with patch("mage_project.data_exporters.commit_watermark_log.get_pg_connection") as mock_pg:
        mock_pg.return_value = mock_conn2
        mock_conn2.cursor.return_value = mock_cur2
        commit_res = commit_watermark_log(stg_payload)

        assert commit_res["committed"] is True
        assert commit_res["new_lset"] == ctx["cet"]
        assert commit_res["fact_rows"] == 2986361
        assert commit_res["quarantine_rows"] == 80405
        print("  [PASS] Vòng đời LSET/CET & đối soát Fact/Quarantine chính xác!")


def test_cet_override_and_strict_window():
    print_header("TEST 4: Biến cet_override và Cửa sổ (LSET, CET] nghiêm ngặt")
    assert parse_cet_override("2026-11-19 20:32:00") == "2026-11-19 20:32:00"
    assert parse_cet_override("2026-11-19") == "2026-11-19 23:59:59"

    with pytest.raises(ValueError):
        parse_cet_override("not-a-timestamp")

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchone.side_effect = [
        (datetime(2026, 11, 10, 8, 0, 0),),
        (202,),
    ]
    with patch("mage_project.data_loaders.load_watermark_and_cet.get_db_cursor") as mock_get_db:
        mock_get_db.return_value.__enter__.return_value = (mock_conn, mock_cursor)
        ctx = load_watermark_and_cet(load_mode="incremental", cet_override="2026-11-19 20:32:00")
        assert ctx["cet"] == "2026-11-19 20:32:00"
        assert ctx["cet_override_used"] is True

    # Tạo 3 file giả lập với mtime khác nhau để kiểm chứng LSET < mtime <= cet_override
    with tempfile.TemporaryDirectory() as tmpdir:
        f_old = os.path.join(tmpdir, "yellow_tripdata_2023-01.parquet")
        f_in = os.path.join(tmpdir, "yellow_tripdata_2023-02.parquet")
        f_future = os.path.join(tmpdir, "yellow_tripdata_2023-03.parquet")
        for fp, ts_str in [
            (f_old, "2026-11-10 07:00:00"),      # <= LSET -> loại
            (f_in, "2026-11-15 12:00:00"),       # nằm trong (LSET, CET] -> chọn
            (f_future, "2026-11-25 12:00:00"),   # > cet_override -> loại
        ]:
            with open(fp, "wb") as f:
                f.write(b"PAR1")
            ts = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S").timestamp()
            os.utime(fp, (ts, ts))

        mock_cur2 = MagicMock()
        mock_cur2.fetchall.return_value = []
        with patch("mage_project.data_loaders.extract_parquet_landing.get_db_cursor") as mock_db2, \
             patch.dict(os.environ, {"DATA_LANDING_DIR": tmpdir}):
            mock_db2.return_value.__enter__.return_value = (MagicMock(), mock_cur2)
            payload = extract_parquet_landing(
                {
                    "pipeline_name": "etl_taxi_trips",
                    "load_mode": "incremental",
                    "batch_id": "b_cet",
                    "lset": "2026-11-10 08:00:00",
                    "cet": "2026-11-19 20:32:00",
                }
            )
            picked = [f["file_name"] for f in payload["files_to_process"]]
            assert picked == ["yellow_tripdata_2023-02.parquet"]
            print("  [PASS] cet_override lọc đúng duy nhất tệp trong (LSET, CET]!")


def test_archive_after_commit():
    print_header("TEST 5: Di chuyển tệp sang archive/ an toàn sau Commit")
    with tempfile.TemporaryDirectory() as tmpdir:
        landing = os.path.join(tmpdir, "landing")
        archive = os.path.join(tmpdir, "archive")
        sub2023 = os.path.join(landing, "2023")
        os.makedirs(sub2023, exist_ok=True)
        src_file = os.path.join(sub2023, "yellow_tripdata_2023-05.parquet")
        with open(src_file, "wb") as f:
            f.write(b"PAR1dummy")

        moved = archive_landing_files(
            [{"file_path": src_file, "file_name": "yellow_tripdata_2023-05.parquet"}],
            archive_dir=archive,
            landing_dir=landing,
            batch_id="batch_arch_1",
        )
        expected_dest = os.path.join(archive, "2023", "yellow_tripdata_2023-05.parquet")
        assert len(moved) == 1
        assert os.path.exists(expected_dest)
        assert not os.path.exists(src_file)
        print("  [PASS] Đã chuyển file vào archive/2023/ và bảo toàn cấu trúc năm!")


if __name__ == "__main__":
    print("\n>>> BẮT ĐẦU KIỂM THỬ TỰ ĐỘNG CÁC TÍNH NĂNG CỦA THẠCH Ý (23120411) <<<")
    test_schema_drift()
    test_file_discovery_and_filtering()
    test_watermark_lifecycle()
    test_cet_override_and_strict_window()
    test_archive_after_commit()
    print("\n" + "=" * 70)
    print("  KẾT QUẢ TỔNG THỂ: TẤT CẢ 5/5 BÀI TEST ĐỀU ĐẠT CHUẨN 100% (PASS)")
    print("=" * 70 + "\n")
