"""Lớp 2 — SQL AST Guard: Chỉ cho phép 1 câu SELECT đơn, whitelist schema/bảng và tự gắn LIMIT 50."""

from dataclasses import dataclass
import re
import sqlglot
from sqlglot import exp

from copilot.config import ALLOWED_TABLES, FORBIDDEN_SCHEMAS, MAX_LIMIT_ROWS

FORBIDDEN_KEYWORDS = {
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "TRUNCATE", "CREATE",
    "GRANT", "REVOKE", "EXECUTE", "EXEC", "CALL", "COPY", "VACUUM",
    "DO", "LOCK", "MERGE", "PREPARE", "DEALLOCATE", "SET", "SHOW",
    "EXPLAIN", "ANALYZE", "CLUSTER", "REINDEX", "COMMENT", "ATTACH",
}

FORBIDDEN_FUNCTIONS = {
    "pg_sleep", "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_stat_file",
    "dblink", "dblink_exec", "dblink_connect", "lo_import", "lo_export", "lo_get", "lo_put",
    "query_to_xml", "current_setting", "set_config", "version",
    "inet_server_addr", "inet_client_addr", "txid_current",
}


class SQLGuardError(ValueError):
    """Ngoại lệ khi câu SQL vi phạm quy tắc an toàn chỉ đọc."""


@dataclass(frozen=True)
class GuardedSQL:
    sql: str
    tables_used: tuple[str, ...]
    enforced_limit: int


def _strip_single_quoted_literals(sql: str) -> str:
    """Loại bỏ nội dung chuỗi '...' khi quét từ khóa cấm để tránh false positive trên giá trị lọc."""
    return re.sub(r"'(?:''|[^'])*'", "''", sql)


def validate_and_limit_sql(
    raw_sql: str,
    max_limit: int = MAX_LIMIT_ROWS,
    allowed_tables: dict[str, set[str]] | None = None,
) -> GuardedSQL:
    """
    Kiểm tra an toàn câu SQL theo 6 chốt chặn:
    1. Không chứa comment (--, /* */) và không rỗng.
    2. Chỉ gồm đúng 1 câu lệnh (chặn ; multi-statement).
    3. Không chứa từ khóa ghi/xóa/DDL/quản trị DB.
    4. Cây AST gốc bắt buộc là SELECT (bao gồm WITH ... SELECT hoặc UNION các SELECT).
    5. Toàn bộ bảng ngoài CTE phải ghi rõ schema và nằm trong whitelist (dds.*, olap.*).
    6. Tự động gắn hoặc ép LIMIT <= max_limit (mặc định 50).
    """
    if not raw_sql or not str(raw_sql).strip():
        raise SQLGuardError("Câu lệnh SQL rỗng.")

    whitelist = allowed_tables or ALLOWED_TABLES
    cleaned = str(raw_sql).strip()

    # Cho phép tối đa 1 dấu ; ở cuối cùng và loại bỏ
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].rstrip()

    if not cleaned:
        raise SQLGuardError("Câu lệnh SQL rỗng sau khi chuẩn hóa.")

    # 1. Cấm comment để chống obfuscation / bypass
    if "--" in cleaned or "/*" in cleaned or "*/" in cleaned:
        raise SQLGuardError("Từ chối SQL: Không được phép chứa SQL comment (-- hoặc /* */).")

    # 2. Quét từ khóa ghi/xóa ngoài string literals
    unquoted = _strip_single_quoted_literals(cleaned)
    if ";" in unquoted:
        raise SQLGuardError("Từ chối SQL: Phát hiện dấu ';' — chỉ cho phép đúng 1 câu lệnh đơn.")

    tokens = set(re.findall(r"\b[A-Za-z_]+\b", unquoted.upper()))
    hit_forbidden = sorted(tokens & FORBIDDEN_KEYWORDS)
    if hit_forbidden:
        raise SQLGuardError(
            f"Từ chối SQL: Chứa từ khóa bị cấm ở chế độ chỉ đọc: {', '.join(hit_forbidden)}."
        )

    # 3. Parse AST bằng sqlglot với dialect PostgreSQL
    try:
        expressions = sqlglot.parse(cleaned, read="postgres")
    except Exception as exc:
        raise SQLGuardError(f"Từ chối SQL: Cú pháp SQL không hợp lệ ({exc}).") from exc

    expressions = [e for e in expressions if e is not None]
    if len(expressions) != 1:
        raise SQLGuardError(
            f"Từ chối SQL: Chỉ cho phép 1 câu lệnh SELECT duy nhất (nhận được {len(expressions)})."
        )

    root = expressions[0]
    if not isinstance(root, (exp.Select, exp.Union)):
        raise SQLGuardError(
            f"Từ chối SQL: Loại câu lệnh '{type(root).__name__}' không được phép (chỉ nhận SELECT)."
        )

    # Chặn SELECT ... INTO, FOR UPDATE/SHARE hoặc node ghi/DDL ẩn bên trong
    forbidden_ast_types = tuple(
        t for t in (
            getattr(exp, "Insert", None),
            getattr(exp, "Update", None),
            getattr(exp, "Delete", None),
            getattr(exp, "Drop", None),
            getattr(exp, "Create", None),
            getattr(exp, "Alter", None),
            getattr(exp, "Command", None),
            getattr(exp, "Merge", None),
            getattr(exp, "Into", None),
            getattr(exp, "Lock", None),
            getattr(exp, "LockingStatement", None),
        )
        if t is not None
    )

    def _iter_nodes(tree):
        for item in tree.walk():
            yield item[0] if isinstance(item, tuple) else item

    for node in _iter_nodes(root):
        if isinstance(node, forbidden_ast_types):
            raise SQLGuardError(
                f"Từ chối SQL: Thành phần '{type(node).__name__}' bị cấm trong chế độ chỉ đọc."
            )

    # 4. Chặn hàm hệ thống nguy hiểm (tương thích mọi phiên bản sqlglot + quét gọi hàm trên chuỗi sạch)
    for called_fn in re.findall(r"\b([a-z_][a-z0-9_]*)\s*\(", unquoted.lower()):
        if called_fn in FORBIDDEN_FUNCTIONS:
            raise SQLGuardError(f"Từ chối SQL: Hàm hệ thống '{called_fn}()' bị cấm.")

    for node in _iter_nodes(root):
        func_name = None
        if isinstance(node, exp.Anonymous):
            raw_fn = getattr(node, "name", None) or getattr(node, "this", None) or ""
            func_name = str(raw_fn).lower()
        elif isinstance(node, exp.Func):
            func_name = node.sql_name().lower()
        if func_name and func_name in FORBIDDEN_FUNCTIONS:
            raise SQLGuardError(f"Từ chối SQL: Hàm hệ thống '{func_name}()' bị cấm.")

    # 5. Kiểm tra whitelist schema & table (tính trừ CTE local)
    cte_names: set[str] = set()
    for cte in root.find_all(exp.CTE):
        alias = cte.alias_or_name
        if alias:
            cte_names.add(alias.lower())

    tables_used: list[str] = []
    for tbl in root.find_all(exp.Table):
        tbl_name = (tbl.name or "").strip().lower()
        schema_name = (tbl.db or "").strip().lower()

        if not schema_name and tbl_name in cte_names:
            continue

        if not schema_name:
            raise SQLGuardError(
                f"Từ chối SQL: Bảng '{tbl_name}' phải chỉ định rõ schema (dds.<bảng> hoặc olap.<bảng>)."
            )

        if schema_name in FORBIDDEN_SCHEMAS:
            raise SQLGuardError(
                f"Từ chối SQL: Schema '{schema_name}' nằm trong vùng cấm (chỉ được phép dds và olap)."
            )

        allowed_in_schema = whitelist.get(schema_name, set())
        if tbl_name not in allowed_in_schema:
            raise SQLGuardError(
                f"Từ chối SQL: Bảng '{schema_name}.{tbl_name}' không nằm trong whitelist cho phép."
            )

        fqn = f"{schema_name}.{tbl_name}"
        if fqn not in tables_used:
            tables_used.append(fqn)

    if not tables_used:
        raise SQLGuardError("Từ chối SQL: Câu truy vấn phải đọc từ ít nhất một bảng trong whitelist dds/olap.")

    # 6. Tự động gắn hoặc hạ LIMIT xuống tối đa max_limit (50)
    limit_node = root.args.get("limit")
    enforced_limit = max_limit
    if limit_node is None:
        root.set("limit", exp.Limit(expression=exp.Literal.number(max_limit)))
    else:
        limit_expr = limit_node.expression
        if isinstance(limit_expr, exp.Literal) and limit_expr.is_int:
            requested = int(limit_expr.this)
            if 1 <= requested <= max_limit:
                enforced_limit = requested
            else:
                root.set("limit", exp.Limit(expression=exp.Literal.number(max_limit)))
        else:
            root.set("limit", exp.Limit(expression=exp.Literal.number(max_limit)))

    final_sql = root.sql(dialect="postgres")
    return GuardedSQL(
        sql=final_sql,
        tables_used=tuple(tables_used),
        enforced_limit=enforced_limit,
    )
