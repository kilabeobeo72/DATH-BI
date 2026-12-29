import os
import subprocess

if 'transformer' not in globals():
    from mage_ai.data_preparation.decorators import transformer


@transformer
def run_dbt_olap(payload, *args, **kwargs):
    # Dựng lại 3 cube rồi đối soát với Fact. Chạy SAU commit_watermark_log: fact của batch đã chốt,
    # nên cube lỗi không khiến lần chạy sau nạp lại file (trùng dữ liệu trong fact).
    # Khi nạp nhiều batch liên tiếp, đặt run_olap=false cho các batch đầu để khỏi dựng lại nhiều lần.
    if str(kwargs.get('run_olap', True)).lower() in ('0', 'false', 'no'):
        print('run_olap=false: bỏ qua bước dựng cube')
        return payload

    dbt_dir = os.getenv('DBT_PROJECT_DIR', '/home/src/dbt_project')
    for command in ('run', 'test'):
        # test --select path:models/olap gồm cả singular test đối soát cube
        cmd = ['dbt', command, '--select', 'path:models/olap',
               '--project-dir', dbt_dir, '--profiles-dir', dbt_dir]
        print('>>', ' '.join(cmd))
        result = subprocess.run(cmd, capture_output=True, text=True)
        print(result.stdout)
        if result.returncode != 0:
            print(result.stderr)
            raise RuntimeError(f'dbt {command} (olap) thất bại (exit code {result.returncode})')

    return payload
