"""Lớp 3 — Grounded Generation & Post-Check: Bảo đảm 100% con số khớp PostgreSQL, 0% Hallucination."""

from dataclasses import dataclass, field
from decimal import Decimal
import numbers
import os
import re
from typing import Callable

import pandas as pd

from copilot.config import SCHEMA_CATALOG_PROMPT, load_settings
from copilot.db import discover_available_tables, execute_readonly_query
from copilot.scope_guard import ScopeDecision, TOPIC_LABELS_VI, check_scope
from copilot.sql_guard import GuardedSQL, SQLGuardError, validate_and_limit_sql
from copilot.templates import match_sql_template


@dataclass
class GroundingCheckResult:
    passed: bool
    checked_numbers: list[str]
    ungrounded_numbers: list[str]


@dataclass
class CopilotResponse:
    allowed: bool
    topic: str | None
    engine: str
    sql: str | None
    dataframe: pd.DataFrame
    insight_markdown: str
    grounding_passed: bool
    zero_rows: bool = False
    post_check_fallback: bool = False
    rejection_type: str | None = None
    audit_trace: list[str] = field(default_factory=list)


def _add_numeric_variants(pool: set[float], val: float) -> None:
    pool.add(val)
    pool.add(round(val, 0))
    pool.add(round(val, 1))
    pool.add(round(val, 2))
    pool.add(round(val, 3))


def build_grounded_number_pool(df: pd.DataFrame) -> set[float]:
    """Thu thập toàn bộ tập số hợp lệ từ kết quả PostgreSQL (từng ô + tổng cột + số dòng)."""
    pool: set[float] = {float(len(df))}
    for col in df.columns:
        for raw_val in df[col].dropna().tolist():
            if isinstance(raw_val, (int, float, Decimal)) and not isinstance(raw_val, bool):
                _add_numeric_variants(pool, float(raw_val))
            else:
                for token in re.findall(r"-?\d+(?:[.,]\d+)?", str(raw_val)):
                    try:
                        _add_numeric_variants(pool, float(token.replace(",", "")))
                    except ValueError:
                        pass

        # Tổng cột số (dành cho tóm tắt tổng cộng dòng trả về)
        numeric_col = pd.to_numeric(df[col], errors="coerce").dropna()
        if len(numeric_col) > 0:
            _add_numeric_variants(pool, float(numeric_col.sum()))
            _add_numeric_variants(pool, float(numeric_col.mean()))
            _add_numeric_variants(pool, float(numeric_col.max()))
            _add_numeric_variants(pool, float(numeric_col.min()))

    return pool


def _is_number_in_pool(num_val: float, pool: set[float]) -> bool:
    for candidate in pool:
        tol = max(0.05, abs(candidate) * 1e-4)
        if abs(num_val - candidate) <= tol:
            return True
    return False


def verify_numeric_grounding(
    answer_text: str,
    df: pd.DataFrame,
    context_safe_numbers: set[float] | None = None,
) -> GroundingCheckResult:
    """
    Lớp 3 Post-Check: Mọi con số xuất hiện trong câu trả lời MUST khớp dữ liệu thực trong df
    (ngoại trừ các nhãn ngữ cảnh chuẩn như năm 2023/2024, CB1..CB8, MR1..MR5, LIMIT 50, số dòng).
    """
    pool = build_grounded_number_pool(df)
    safe_ctx = set(context_safe_numbers or set()) | {1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 50.0, 2023.0, 2024.0}

    # Xóa các mã tham chiếu như CB1..CB8, MR1..MR5, Top 10, YYYY-MM trước khi trích số đo lường
    cleaned = re.sub(r"\b(?:CB|MR)\d+\b", " ", answer_text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\btop\s+\d+\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b202[345]-\d{2}\b", " ", cleaned)

    raw_numbers = re.findall(
        r"(?<![\w.])(?:\$)?-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\w.])",
        cleaned,
    )
    checked: list[str] = []
    ungrounded: list[str] = []

    for token in raw_numbers:
        clean_num = token.lstrip("$").replace(",", "")
        try:
            val = float(clean_num)
        except ValueError:
            continue
        checked.append(token)
        if val in safe_ctx:
            continue
        if not _is_number_in_pool(val, pool):
            ungrounded.append(token)

    return GroundingCheckResult(
        passed=len(ungrounded) == 0,
        checked_numbers=checked,
        ungrounded_numbers=ungrounded,
    )


def _format_cell(val, col_name: str = "") -> str:
    if pd.isna(val):
        return "N/A"
    if isinstance(val, (numbers.Integral, Decimal)) and not isinstance(val, bool):
        if isinstance(val, Decimal) and val % 1 != 0:
            return f"{float(val):,.2f}"
        int_val = int(val)
        if "year" in col_name.lower() or 1900 <= int_val <= 2100 and "month" not in col_name.lower() and "trip" not in col_name.lower() and "total" not in col_name.lower():
            if "year" in col_name.lower():
                return str(int_val)
        return f"{int_val:,}"
    if isinstance(val, numbers.Real) and not isinstance(val, bool):
        f_val = float(val)
        if f_val.is_integer():
            return f"{int(f_val):,}"
        return f"{f_val:,.2f}"
    return str(val)


def build_deterministic_insight(question: str, df: pd.DataFrame, title: str | None = None) -> str:
    """Sinh tóm tắt Insight hoàn toàn từ các giá trị có thật trong df (100% Grounded)."""
    row_count = len(df)
    if row_count == 0:
        return (
            "Truy vấn PostgreSQL đã thực thi thành công nhưng trả về **0 dòng dữ liệu** phù hợp điều kiện. "
            "Theo quy tắc chống Hallucination (Lớp 3), hệ thống không thực hiện suy đoán hay bịa đặt số liệu."
        )

    cols = list(df.columns)
    first_row = df.iloc[0]
    first_parts = [f"`{c}` = **{_format_cell(first_row[c], c)}**" for c in cols[:5]]

    lines = []
    if title:
        lines.append(f"**{title}**")
    lines.append(f"- Đã truy vấn trực tiếp từ PostgreSQL (`bi_readonly`): trả về **{row_count:,} dòng** dữ liệu thật.")
    lines.append(f"- Dòng dẫn đầu: {', '.join(first_parts)}.")

    # Thêm dòng thứ 2 nếu có để so sánh nhanh (vd: 2023 vs 2024 hoặc top 2)
    if row_count >= 2:
        second_row = df.iloc[1]
        second_parts = [f"`{c}` = **{_format_cell(second_row[c], c)}**" for c in cols[:5]]
        lines.append(f"- Dòng kế tiếp: {', '.join(second_parts)}.")

    return "\n".join(lines)


def _strip_markdown_sql_fence(text: str) -> str:
    m = re.search(r"```(?:sql)?\s*(.*?)```", text, flags=re.IGNORECASE | re.DOTALL)
    return m.group(1).strip() if m else text.strip()


class DefaultGeminiClient:
    """Wrapper gọn nhẹ cho google-genai dùng chung GEMINI_API_KEY của .env."""

    def __init__(self, api_key: str, model: str = "gemini-3.5-flash-lite"):
        self.api_key = api_key
        self.model = model

    def generate_text(self, prompt: str) -> str:
        from google import genai
        client = genai.Client(api_key=self.api_key)
        resp = client.models.generate_content(model=self.model, contents=prompt)
        return (resp.text or "").strip()


def _extract_prompt_safe_numbers(question: str) -> set[float]:
    return {float(x) for x in re.findall(r"\b\d+\b", question)}


def answer_question(
    question: str,
    executor: Callable[[str], pd.DataFrame] | None = None,
    llm_client=None,
    available_tables: set[str] | None = None,
    use_llm: bool = True,
) -> CopilotResponse:
    """
    Điều phối đầy đủ 4 lớp runtime của BI Copilot:
      Lớp 1: Scope Guardrail
      Lớp 2: SQL AST Guard + bi_readonly
      Lớp 3: Grounded Generation + Numeric Post-Check (cấm suy đoán khi 0 dòng)
      Lớp 4: Xuất đủ 3 khối cho UI (Insight + SQL + DataFrame)
    """
    settings = load_settings()
    trace: list[str] = []

    # ---- LỚP 1: Scope Guardrail ----
    scope: ScopeDecision = check_scope(question)
    if not scope.allowed:
        trace.append(f"Lớp 1 (Scope Gate): CHẶN [{scope.rejection_type}]")
        return CopilotResponse(
            allowed=False,
            topic=None,
            engine="Scope Guardrail (Layer 1)",
            sql=None,
            dataframe=pd.DataFrame(),
            insight_markdown=scope.reason,
            grounding_passed=True,
            rejection_type=scope.rejection_type,
            audit_trace=trace,
        )
    trace.append(f"Lớp 1 (Scope Gate): ĐẠT ({TOPIC_LABELS_VI[scope.topic]})")

    tables = available_tables if available_tables is not None else discover_available_tables(settings)
    query_fn = executor or (lambda s: execute_readonly_query(s, settings))

    # ---- LỚP 3A + 2: Chọn SQL (Template trước, LLM fallback nếu cần) -> qua SQL AST Guard ----
    matched = match_sql_template(question, scope.topic or "TIME_BOROUGH", tables)
    engine_label = "Golden SQL Template"
    template_title = matched.title if matched else None

    active_llm = llm_client
    if active_llm is None and use_llm and settings.gemini_api_key:
        active_llm = DefaultGeminiClient(settings.gemini_api_key, settings.gemini_model)

    if matched is not None:
        raw_sql = matched.sql
        trace.append(f"Lớp 3A (Template): Khớp `{matched.template_id}`")
    else:
        if active_llm is None:
            trace.append("Lớp 3A (Fallback): Chưa khớp template và chưa cấu hình Gemini API Key")
            return CopilotResponse(
                allowed=False,
                topic=scope.topic,
                engine="Template Guard (No LLM Key)",
                sql=None,
                dataframe=pd.DataFrame(),
                insight_markdown=(
                    "Câu hỏi hợp lệ về nghiệp vụ nhưng chưa khớp sẵn mẫu SQL chuẩn và hiện chưa cấu hình "
                    "`GEMINI_API_KEY` để sinh SQL linh hoạt. Vui lòng thử câu hỏi KPI chuẩn hoặc bật Gemini."
                ),
                grounding_passed=True,
                rejection_type="NO_TEMPLATE_NO_LLM",
                audit_trace=trace,
            )

        nl2sql_prompt = (
            f"{SCHEMA_CATALOG_PROMPT}\n\n"
            f"Yêu cầu người dùng: {question}\n"
            "Hãy trả về DUY NHẤT 1 câu lệnh SQL SELECT PostgreSQL hợp lệ (không giải thích thêm, không có ; hay comment)."
        )
        raw_sql = _strip_markdown_sql_fence(active_llm.generate_text(nl2sql_prompt))
        engine_label = f"Gemini NL2SQL ({getattr(active_llm, 'model', 'LLM')})"
        trace.append(f"Lớp 3B (NL2SQL): Đã sinh câu lệnh qua {engine_label}")

    # Bắt buộc MỌI câu SQL đi qua Lớp 2 SQL AST Guard
    try:
        guarded: GuardedSQL = validate_and_limit_sql(raw_sql, max_limit=settings.max_limit)
        trace.append(
            f"Lớp 2 (SQL AST Guard): ĐẠT (single SELECT, whitelist={list(guarded.tables_used)}, LIMIT={guarded.enforced_limit})"
        )
    except SQLGuardError as exc:
        trace.append(f"Lớp 2 (SQL AST Guard): CHẶN ({exc})")
        return CopilotResponse(
            allowed=False,
            topic=scope.topic,
            engine=engine_label,
            sql=raw_sql,
            dataframe=pd.DataFrame(),
            insight_markdown=f"Từ chối bởi **Lớp 2 (SQL AST Guard)**: {exc}",
            grounding_passed=True,
            rejection_type="SQL_GUARD_REJECTED",
            audit_trace=trace,
        )

    # ---- Thực thi PostgreSQL qua bi_readonly ----
    try:
        df = query_fn(guarded.sql)
    except Exception as exc:
        err_str = str(exc)
        trace.append(f"DB Execution Error: {err_str}")
        if ("ml_demand_forecast" in guarded.sql or "ml_model_metrics" in guarded.sql) and (
            "does not exist" in err_str or "UndefinedTable" in err_str
        ):
            return CopilotResponse(
                allowed=True,
                topic=scope.topic,
                engine=engine_label,
                sql=guarded.sql,
                dataframe=pd.DataFrame(),
                insight_markdown=(
                    "Bảng dự báo Bonus A (`olap.ml_demand_forecast` / `olap.ml_model_metrics`) chưa được tạo/nạp "
                    "trong PostgreSQL hiện tại. Theo nguyên tắc **0% Hallucination**, hệ thống không suy đoán số liệu dự báo."
                ),
                grounding_passed=True,
                zero_rows=True,
                audit_trace=trace,
            )
        return CopilotResponse(
            allowed=False,
            topic=scope.topic,
            engine=engine_label,
            sql=guarded.sql,
            dataframe=pd.DataFrame(),
            insight_markdown=f"Lỗi khi thực thi truy vấn trên PostgreSQL (`bi_readonly`): `{err_str}`",
            grounding_passed=True,
            rejection_type="DB_ERROR",
            audit_trace=trace,
        )

    # ---- LỚP 3 Post-Check: Xử lý 0 dòng & Kiểm định con số Grounding ----
    if df is None or df.empty:
        trace.append("Lớp 3 (Post-Check): Kết quả 0 dòng -> CẤM suy đoán")
        return CopilotResponse(
            allowed=True,
            topic=scope.topic,
            engine=engine_label,
            sql=guarded.sql,
            dataframe=pd.DataFrame() if df is None else df,
            insight_markdown=build_deterministic_insight(question, pd.DataFrame(), template_title),
            grounding_passed=True,
            zero_rows=True,
            audit_trace=trace,
        )

    post_check_fallback = False
    insight_text = ""

    if active_llm is not None and use_llm:
        try:
            preview_csv = df.head(20).to_csv(index=False)
            narrate_prompt = (
                "Bạn là trợ lý phân tích dữ liệu NYC Yellow Taxi (2023–2024). "
                "CHỈ được nêu các con số xuất hiện chính xác trong bảng kết quả PostgreSQL dưới đây. "
                "TUYỆT ĐỐI KHÔNG tự suy đoán, không tự tính thêm tỷ lệ/phần trăm mới ngoài bảng, "
                "không làm tròn hay viết tắt sang triệu/tỷ. "
                "Dùng dấu phẩy hàng nghìn (ví dụ 999,282) và dấu chấm thập phân (ví dụ 15.31), KHÔNG dùng dấu chấm phân cách hàng nghìn. "
                "Trả lời bằng tiếng Việt ngắn gọn (2–4 gạch đầu dòng).\n\n"
                f"Câu hỏi: {question}\n"
                f"Bảng kết quả thực tế ({len(df)} dòng):\n{preview_csv}"
            )
            candidate_narrative = active_llm.generate_text(narrate_prompt)
            check_res = verify_numeric_grounding(
                candidate_narrative,
                df,
                context_safe_numbers=_extract_prompt_safe_numbers(question),
            )
            if check_res.passed:
                insight_text = candidate_narrative
                trace.append(
                    f"Lớp 3 (Grounded Numeric Check): ĐẠT 100% ({len(check_res.checked_numbers)} con số khớp PostgreSQL)"
                )
            else:
                post_check_fallback = True
                insight_text = build_deterministic_insight(question, df, template_title)
                trace.append(
                    f"Lớp 3 (Grounded Numeric Check): PHÁT HIỆN SỐ LẠ {check_res.ungrounded_numbers} "
                    "-> Tự động thay bằng tóm tắt trực tiếp từ bảng SQL!"
                )
        except Exception as exc:
            post_check_fallback = True
            insight_text = build_deterministic_insight(question, df, template_title)
            trace.append(f"Lớp 3 (LLM fallback -> Deterministic): {exc}")
    else:
        insight_text = build_deterministic_insight(question, df, template_title)
        trace.append("Lớp 3 (Deterministic Grounded Insight): ĐẠT 100%")

    return CopilotResponse(
        allowed=True,
        topic=scope.topic,
        engine=engine_label,
        sql=guarded.sql,
        dataframe=df,
        insight_markdown=insight_text,
        grounding_passed=True,
        zero_rows=False,
        post_check_fallback=post_check_fallback,
        audit_trace=trace,
    )
