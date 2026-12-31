"""Tiện ích kết nối PostgreSQL chỉ đọc (bi_readonly) cho Bonus B BI Copilot."""

from contextlib import contextmanager
from decimal import Decimal
import pandas as pd
import psycopg2

from copilot.config import ALLOWED_TABLES, CopilotSettings, load_settings


@contextmanager
def get_readonly_connection(settings: CopilotSettings | None = None):
    """Mở kết nối PostgreSQL bằng user bi_readonly và ép phiên transaction read-only."""
    cfg = settings or load_settings()
    conn = psycopg2.connect(
        host=cfg.pg_host,
        port=cfg.pg_port,
        dbname=cfg.pg_db,
        user=cfg.pg_user,
        password=cfg.pg_password,
        connect_timeout=2,
    )
    try:
        conn.set_session(readonly=True, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SET statement_timeout = 15000;")
        yield conn
    finally:
        conn.close()


def check_readonly_health(settings: CopilotSettings | None = None) -> tuple[bool, str]:
    """Kiểm tra nhanh kết nối bi_readonly và số bảng khả dụng trong dds & olap."""
    cfg = settings or load_settings()
    try:
        with get_readonly_connection(cfg) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT current_user, current_database();")
                user, dbname = cur.fetchone()
        return True, f"Kết nối thành công `{user}@{dbname}` ({cfg.pg_host}:{cfg.pg_port})"
    except Exception as exc:
        return False, f"Chưa kết nối được PostgreSQL ({cfg.pg_host}:{cfg.pg_port}): {exc}"


def discover_available_tables(settings: CopilotSettings | None = None) -> set[str]:
    """Lấy danh sách các bảng nằm trong whitelist đang thực sự tồn tại ở dds/olap."""
    available: set[str] = set()
    try:
        with get_readonly_connection(settings) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT table_schema || '.' || table_name
                    FROM information_schema.tables
                    WHERE table_schema IN ('dds', 'olap');
                    """
                )
                for (fqn,) in cur.fetchall():
                    schema, tbl = fqn.split(".", 1)
                    if tbl in ALLOWED_TABLES.get(schema, set()):
                        available.add(fqn)
    except Exception:
        pass
    return available


def execute_readonly_query(sql: str, settings: CopilotSettings | None = None) -> pd.DataFrame:
    """Thực thi câu SQL đã qua SQL AST Guard bằng tài khoản bi_readonly."""
    with get_readonly_connection(settings) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            if cur.description is None:
                return pd.DataFrame()
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()
            df = pd.DataFrame(rows, columns=columns)
            for col in df.columns:
                if df[col].dtype == "object" and df[col].dropna().apply(lambda v: isinstance(v, Decimal)).any():
                    df[col] = df[col].apply(lambda v: float(v) if isinstance(v, Decimal) else v)
            return df
