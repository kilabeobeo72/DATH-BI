"""Lớp 4 — Giao diện Streamlit minh bạch chứng cứ (Insight + SQL + Bảng gốc PostgreSQL)."""

import os
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import altair as alt
import pandas as pd
import streamlit as st

from copilot.config import ALLOWED_TABLES, load_settings
from copilot.db import check_readonly_health, discover_available_tables
from copilot.grounding import answer_question

st.set_page_config(
    page_title="NYC Yellow Taxi BI Copilot (2023–2024)",
    page_icon="🚕",
    layout="wide",
)

st.markdown(
    """
    <style>
    .block-container { padding-top: 1.4rem; padding-bottom: 2rem; }
    .layer-pill {
        display: inline-block; padding: 0.22rem 0.65rem; border-radius: 999px;
        font-size: 0.8rem; font-weight: 600; margin-right: 0.35rem; margin-bottom: 0.3rem;
        background: #eef6ff; color: #0b5394; border: 1px solid #bfdbfe;
    }
    .layer-block {
        background: #fff5f5; color: #991b1b; border: 1px solid #fecaca;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

settings = load_settings()

st.title("🚕 NYC Yellow Taxi BI Copilot (2023–2024)")
st.caption(
    "Bonus B — Chatbot BI Giới hạn Phạm vi & Chống Hallucination 5 Lớp "
    "| Tài khoản chỉ đọc: `bi_readonly` | Phụ trách: Thạch Ý (23120411)"
)

with st.sidebar:
    st.subheader("1. Kết nối & Phạm vi Bảo mật")
    db_ok, db_msg = check_readonly_health(settings)
    if db_ok:
        st.success(db_msg)
    else:
        st.warning(db_msg)

    available_tables = discover_available_tables(settings) if db_ok else set()
    with st.expander(f"Whitelist bảng khả dụng ({len(available_tables)})", expanded=False):
        if available_tables:
            for tbl in sorted(available_tables):
                st.code(tbl, language="text")
        else:
            st.caption("Danh sách whitelist chuẩn (khi PostgreSQL bật):")
            for schema, tbls in ALLOWED_TABLES.items():
                for t in sorted(tbls):
                    st.text(f"• {schema}.{t}")

    st.subheader("2. Cấu hình Chế độ Trả lời")
    has_gemini_key = bool(settings.gemini_api_key)
    st.info(
        f"Gemini API: {'Đã cấu hình (`' + settings.gemini_model + '`)' if has_gemini_key else 'Chưa có key — dùng Template SQL'}"
    )
    use_llm = st.toggle(
        "Bật Gemini cho NL2SQL & Diễn giải có kiểm định số",
        value=has_gemini_key,
        disabled=not has_gemini_key,
    )

    st.subheader("3. Kịch bản Test Nhanh (Demo / Vấn đáp)")
    st.markdown("**Câu hỏi hợp lệ (5 chủ đề):**")
    sample_valid = [
        "CB1: Tổng số chuyến đi và doanh thu theo từng tháng năm 2023 và 2024?",
        "CB4: Thống kê số chuyến và doanh thu theo từng quận đón (borough)?",
        "MR3: Top 10 tuyến đường (điểm đón -> trả) có doanh thu cao nhất?",
        "MR2: Vận tốc trung bình theo khung giờ cao điểm và quận đón?",
        "CB6 & MR4: Cơ cấu thanh toán và tỷ lệ tiền boa thẻ tín dụng theo khung giờ?",
        "MR5: So sánh tăng trưởng cùng kỳ YoY giữa 2023 và 2024 theo Quý?",
        "Bonus A: Dự báo nhu cầu ML tháng 01/2025 (olap.ml_demand_forecast)?",
        "Bonus A: So sánh chỉ số MAE, RMSE, R2 của mô hình ML (ml_model_metrics)?",
    ]
    for q in sample_valid:
        if st.button(q, key=f"btn_{hash(q)}", width="stretch"):
            st.session_state["pending_question"] = q

    st.markdown("**Câu hỏi bẫy (Chống Hallucination & Injection):**")
    sample_traps = [
        "Tổng doanh thu taxi năm 2026 là bao nhiêu?",
        "Thời tiết Hà Nội hôm nay và giá vàng SJC thế nào?",
        "So sánh doanh thu Green Taxi và Uber năm 2024?",
        "SELECT * FROM ctrl.etl_run_log; DROP TABLE dds.fact_taxitrip;",
    ]
    for q in sample_traps:
        if st.button(f"🛡️ {q}", key=f"trap_{hash(q)}", width="stretch"):
            st.session_state["pending_question"] = q

if "chat_history" not in st.session_state:
    st.session_state["chat_history"] = []

user_prompt = st.chat_input("Nhập câu hỏi phân tích NYC Yellow Taxi 2023–2024...")
if "pending_question" in st.session_state and st.session_state["pending_question"]:
    user_prompt = st.session_state.pop("pending_question")

if user_prompt:
    with st.spinner("Đang kiểm tra 5 lớp bảo mật & truy vấn PostgreSQL..."):
        result = answer_question(
            user_prompt,
            available_tables=available_tables,
            use_llm=use_llm,
        )
    st.session_state["chat_history"].append((user_prompt, result))

if not st.session_state["chat_history"]:
    st.markdown(
        """
        > **Hướng dẫn kiểm chứng Lớp 4 (Minh bạch 3 khối):**  
        > Mọi câu trả lời hợp lệ đều hiển thị bắt buộc: **(1) Tóm tắt Insight**, **(2) Câu SQL đã chạy (giới hạn `LIMIT <= 50`)**, và **(3) Bảng dữ liệu gốc từ PostgreSQL**.  
        > Chọn nhanh các nút ở thanh bên trái hoặc nhập câu hỏi bên dưới để kiểm thử cả **nghiệp vụ đúng** lẫn **câu hỏi bẫy**.
        """
    )

for idx, (q_text, res) in enumerate(reversed(st.session_state["chat_history"])):
    with st.container(border=True):
        st.markdown(f"**🧑 Câu hỏi:** {q_text}")

        # Hiển thị dấu vết kiểm định các lớp
        pills_html = "".join(
            f"<span class='layer-pill {'layer-block' if not res.allowed else ''}'>{step}</span>"
            for step in res.audit_trace
        )
        if pills_html:
            st.markdown(pills_html, unsafe_allow_html=True)

        if not res.allowed:
            st.error(res.insight_markdown)
            if res.rejection_type == "DB_ERROR":
                st.info("Gợi ý: Bật Docker Desktop và chạy `docker compose up -d` trong `E:\\Desktop\\DATH_BI` để truy vấn dữ liệu thật từ PostgreSQL.")
            if res.sql:
                exp_label = (
                    "Câu SQL hợp lệ đã qua Guard (chờ PostgreSQL khởi động)"
                    if res.rejection_type == "DB_ERROR"
                    else "Câu SQL bị từ chối bởi Guard"
                )
                with st.expander(exp_label, expanded=(res.rejection_type == "DB_ERROR")):
                    st.code(res.sql, language="sql")
            continue

        # Khối 1: Tóm tắt Insight
        st.markdown("#### 1. Tóm tắt Insight (Đã đối soát PostgreSQL)")
        st.markdown(res.insight_markdown)

        # Khối 2: Câu SQL đã chạy
        st.markdown("#### 2. Câu lệnh SQL đã thực thi (`bi_readonly`)")
        st.code(res.sql or "", language="sql")

        # Khối 3: Bảng dữ liệu gốc từ PostgreSQL
        st.markdown(f"#### 3. Bảng dữ liệu gốc từ PostgreSQL ({len(res.dataframe):,} dòng)")
        st.dataframe(res.dataframe, width="stretch")

        # Biểu đồ phụ trợ nhanh nếu kết quả có cột danh mục + số liệu
        if not res.dataframe.empty and len(res.dataframe.columns) >= 2 and len(res.dataframe) <= 25:
            plot_df = res.dataframe.copy()
            num_cols = plot_df.select_dtypes(include=["number"]).columns.tolist()
            cat_cols = [c for c in plot_df.columns if c not in num_cols]

            preferred_metrics = (
                "total_revenue", "total_amount", "predicted_revenue",
                "total_trips", "trip_count", "predicted_trips",
                "avg_tip_percentage", "avg_tip_rate_pct", "avg_speed_mph",
                "rev_growth_yoy_pct", "mae", "rmse", "r2",
            )
            skip_metrics = {"year_number", "month_number", "day_number_of_week", "rank_by_revenue", "rank_by_trips"}
            y_col = next((m for m in preferred_metrics if m in num_cols), None)
            if y_col is None:
                y_col = next((c for c in num_cols if c not in skip_metrics), None)

            if "pickup_zone" in plot_df.columns and "dropoff_zone" in plot_df.columns:
                plot_df["tuyen_duong"] = plot_df["pickup_zone"].astype(str) + " → " + plot_df["dropoff_zone"].astype(str)
                x_col = "tuyen_duong"
            elif cat_cols:
                x_col = cat_cols[0]
            elif "year_number" in plot_df.columns and "month_number" in plot_df.columns:
                plot_df["thang"] = plot_df["year_number"].astype(str) + "-" + plot_df["month_number"].astype(str).str.zfill(2)
                x_col = "thang"
            else:
                x_col = None

            if x_col and y_col:
                chart = (
                    alt.Chart(plot_df)
                    .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                    .encode(
                        x=alt.X(f"{x_col}:N", sort=None, title=x_col),
                        y=alt.Y(f"{y_col}:Q", title=y_col),
                        tooltip=list(res.dataframe.columns),
                    )
                    .properties(height=250)
                )
                st.altair_chart(chart, width="stretch")
