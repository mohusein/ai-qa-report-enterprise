"""
dashboard.py — Streamlit QA Command Center dashboard.

Run with:
    python -m streamlit run dashboard.py
"""
import json
import io
import os
import html
import uuid
import pandas as pd
import streamlit as st
from docx import Document
from docx.shared import Pt, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH

from config import INGEST_DIR
from db import (
    enqueue_local_recording, fetch_rows, get_connection, init_db,
    override_non_idr_classification, override_non_idr_hangup,
    override_non_idr_outcome, submit_review,
)
from file_parser import parse_filename
from security import dashboard_credentials, mask_phone, verify_password

def format_duration(value) -> str:
    """Format a stored duration without treating a valid zero as missing."""
    if value is None or pd.isna(value):
        return "N/A"
    try:
        total = max(0, int(value))
    except (TypeError, ValueError):
        return "N/A"
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def parse_analysis(value) -> dict:
    try:
        parsed = json.loads(value) if isinstance(value, str) else (value or {})
        return parsed if isinstance(parsed, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def criterion_result(analysis: dict, key: str) -> dict:
    return next(
        (
            item for item in (analysis.get("criteria") or [])
            if isinstance(item, dict) and item.get("key") == key
        ),
        {},
    )

# ---------------------------------------------------------------------------
# Word transcript export helper
# ---------------------------------------------------------------------------
def build_transcript_docx(rows: pd.DataFrame) -> bytes:
    doc = Document()

    # Document title
    title = doc.add_heading("QA Transcript Report", level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER

    from datetime import datetime
    sub = doc.add_paragraph(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub.runs[0].font.color.rgb = RGBColor(0x9C, 0xA3, 0xAF)
    doc.add_paragraph()

    for _, row in rows.iterrows():
        raw_score = row.get("qa_score")
        score = int(raw_score) if raw_score is not None and not pd.isna(raw_score) else None
        agent   = str(row.get("agent_name") or "Unknown")
        call_id = str(row.get("call_uuid") or "N/A")

        # --- Call header ---
        heading = doc.add_heading(f"📞  {call_id}", level=1)
        heading.runs[0].font.size = Pt(13)

        # Score color indicator
        if score is None:
            label, color = "NOT GRADED", RGBColor(0x64, 0x74, 0x8B)
        elif score >= 80:
            label, color = "PASS", RGBColor(0x10, 0xB9, 0x81)
        elif score < 60:
            label, color = "FAIL", RGBColor(0xEF, 0x44, 0x44)
        else:
            label, color = "AVERAGE", RGBColor(0xF5, 0x9E, 0x0B)

        score_para = doc.add_paragraph()
        score_text = f"{score}/100" if score is not None else "Not graded"
        score_run = score_para.add_run(f"Score: {score_text}  [{label}]")
        score_run.bold = True
        score_run.font.color.rgb = color
        score_run.font.size = Pt(11)

        # Meta table
        table = doc.add_table(rows=1, cols=4)
        table.style = "Table Grid"
        hdr = table.rows[0].cells
        hdr[0].text = f"Agent\n{agent}"
        hdr[1].text = f"Date\n{str(row.get('call_date') or 'N/A')}"
        hdr[2].text = f"Loan Type\n{str(row.get('detected_loan_type') or 'N/A')}"
        hdr[3].text = f"Category\n{str(row.get('category') or 'N/A')}"
        for cell in hdr:
            for para in cell.paragraphs:
                for run in para.runs:
                    run.font.size = Pt(9)

        doc.add_paragraph()

        # AI summary & feedback
        raw_json = row.get("grading_json")
        try:
            analysis = json.loads(raw_json) if isinstance(raw_json, str) else (raw_json or {})
        except Exception:
            analysis = {}

        summary  = str(analysis.get("summary")  or row.get("qa_summary")  or "")
        feedback = str(analysis.get("areas_of_improvement") or row.get("qa_feedback") or "")
        issue    = str(analysis.get("detected_issue") or "None")
        reasoning = str(analysis.get("reasoning") or "")

        if summary:
            p = doc.add_paragraph()
            p.add_run("Summary: ").bold = True
            p.add_run(summary)

        if feedback:
            p = doc.add_paragraph()
            p.add_run("Areas of Improvement: ").bold = True
            p.add_run(feedback)

        if issue and issue.lower() != "none":
            p = doc.add_paragraph()
            p.add_run("Detected Issue: ").bold = True
            p.add_run(issue)

        if reasoning:
            p = doc.add_paragraph()
            p.add_run("Reasoning: ").bold = True
            p.add_run(reasoning)

        doc.add_paragraph()

        # Transcript
        transcript = (row.get("transcription_text") or "").strip()
        if transcript:
            t_heading = doc.add_heading("Transcript", level=2)
            t_heading.runs[0].font.size = Pt(11)
            for line in transcript.split("\n"):
                line = line.strip()
                if not line:
                    continue
                p = doc.add_paragraph(style="Normal")
                if line.startswith("Speaker "):
                    colon = line.find(":")
                    if colon != -1:
                        speaker_run = p.add_run(line[:colon + 1] + " ")
                        speaker_run.bold = True
                        speaker_run.font.color.rgb = RGBColor(0x3B, 0x82, 0xF6)
                        p.add_run(line[colon + 1:].strip())
                    else:
                        p.add_run(line)
                else:
                    p.add_run(line)
                p.paragraph_format.space_after = Pt(2)

        # Page break between calls (except last)
        if _ != rows.index[-1]:
            doc.add_page_break()

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Page setup
# ---------------------------------------------------------------------------
st.set_page_config(page_title="QA Command Center", layout="wide")


def require_login():
    expected_user, password_hash = dashboard_credentials()
    if not password_hash:
        st.error(
            "Dashboard access is disabled until QA_DASHBOARD_PASSWORD_HASH is configured. "
            "Run `python security.py` to generate one."
        )
        st.stop()
    if st.session_state.get("authenticated"):
        with st.sidebar:
            st.caption(f"Signed in as {st.session_state.get('username')}")
            if st.button("Sign out"):
                st.session_state.clear()
                st.rerun()
        return
    st.title("QA Command Center")
    with st.form("login"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in")
    if submitted:
        if hmac_compare(username, expected_user) and verify_password(password, password_hash):
            st.session_state["authenticated"] = True
            st.session_state["username"] = username
            st.rerun()
        st.error("Invalid username or password.")
    st.stop()


def hmac_compare(value: str, expected: str) -> bool:
    import hmac
    return hmac.compare_digest(value, expected)


require_login()

st.markdown("""
    <style>
    .main { background-color: #0e1117; }
    .stMetric {
        background-color: #1f2937;
        padding: 15px;
        border-radius: 10px;
        border: 1px solid #374151;
    }
    div[data-testid="stMetric"] *,
    div[data-testid="stMetricLabel"] *,
    div[data-testid="stMetricValue"] * {
        color:#f8fafc !important;
    }
    .call-card {
        background-color: #1f2937;
        padding: 18px 20px;
        border-radius: 10px;
        border-left: 5px solid #3b82f6;
        margin: 12px 0 6px 0;
    }
    .fail-card { border-left: 5px solid #ef4444 !important; }
    .pass-card { border-left: 5px solid #10b981 !important; }
    .audit-meta {
        display:grid;
        grid-template-columns:repeat(auto-fit, minmax(150px, 1fr));
        gap:10px 18px;
        margin-top:14px;
    }
    .audit-label { color:#bfdbfe; font-size:.78rem; text-transform:uppercase; }
    .audit-value { color:#f8fafc; font-weight:600; margin-top:2px; }
    .audit-timestamp { color:#e2e8f0; }
    .outcome-help { color:#e2e8f0; }
    .outcome-panel {
        background:#1f2937;
        border:1px solid #374151;
        border-radius:10px;
        padding:16px 18px;
        min-height:132px;
        color:#f8fafc;
    }
    @media (prefers-color-scheme: light) {
        .main, .stApp {
            background:#f8fafc;
            color:#0f172a;
        }
        .call-card, .outcome-panel {
            box-shadow:0 1px 3px rgba(15, 23, 42, .14);
        }
    }
    </style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------
@st.cache_data(ttl=15)
def load_data(page: int, page_size: int) -> pd.DataFrame:
    init_db()
    return pd.DataFrame(fetch_rows(
        """SELECT * FROM CallEvaluations ORDER BY call_timestamp DESC
           LIMIT ? OFFSET ?""",
        (page_size, (page - 1) * page_size),
    ))


@st.cache_data(ttl=15)
def load_dashboard_metrics() -> dict:
    rows = fetch_rows(
        """SELECT COUNT(*) AS total, COUNT(qa_score) AS scored,
           AVG(qa_score) AS average_score,
           SUM(CASE WHEN qa_score < 60 THEN 1 ELSE 0 END) AS critical_flags,
           SUM(CASE WHEN qa_score >= 80 THEN 1 ELSE 0 END) AS passes,
           SUM(CASE WHEN conversion_status='converted' THEN 1 ELSE 0 END) AS converted,
           SUM(CASE WHEN conversion_status='not_converted' THEN 1 ELSE 0 END) AS not_converted,
           SUM(CASE WHEN conversion_status='unknown' THEN 1 ELSE 0 END) AS unknown_conversion,
           AVG(empathy_score) AS average_empathy
           FROM CallEvaluations"""
    )
    queue = fetch_rows(
        """SELECT status, COUNT(*) AS total FROM IngestedRecordings
           GROUP BY status"""
    )
    result = rows[0] if rows else {}
    result["queue"] = {row["status"]: row["total"] for row in queue}
    return result


# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------
st.title("📋QA Command Center")
st.markdown("### Real-time AI Call Auditing & Loan Verification")

# ---------------------------------------------------------------------------
# Upload Section
# ---------------------------------------------------------------------------
with st.expander("📁 Upload & Process Audio Files", expanded=True):
    uploaded_files = st.file_uploader(
        "Drop MP3 or WAV files here",
        type=["mp3", "wav"],
        accept_multiple_files=True,
    )

    if uploaded_files:
        combine_uploaded_segments = st.checkbox(
            "These uploaded files are segments of the same conversation",
            value=len(uploaded_files) > 1,
            help=(
                "When selected, every file in this upload batch is preserved and "
                "transcribed separately, then combined and graded as one call."
            ),
        )
        st.markdown("**Optional metadata** (applies to all uploaded files if filled in)")
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            agent_name = st.text_input("Agent Name")
        with col2:
            call_date = st.date_input("Call Date")
        with col3:
            duration = st.number_input(
                "Duration override (seconds)",
                min_value=0,
                value=0,
                help="Leave at 0 to use the recording duration reported by Deepgram.",
            )
        with col4:
            hangup = st.selectbox("Hangup Source", ["", "Agent", "Customer", "System"])

        transfer = st.text_input("Transfer Destination (optional)")

        if st.button("🚀 Process Files", type="primary"):
            print("PROCESS FILES BUTTON FIRED", flush=True)

            INGEST_DIR.mkdir(parents=True, exist_ok=True)
            conn = get_connection()
            queued = 0
            upload_conversation_id = (
                f"dashboard-{uuid.uuid4().hex}" if combine_uploaded_segments else None
            )
            try:
                for segment_number, uploaded_file in enumerate(uploaded_files, 1):
                    filename = uploaded_file.name
                    if uploaded_file.size > 500 * 1024 * 1024:      # changed to 500 mb, but the audio will have to be chunked for whisper to accept
                        st.error(f"✗ {filename} exceeds the 500 MB upload limit.")
                        continue
                    queue_id = uuid.uuid4().hex
                    suffix = os.path.splitext(filename)[1].lower()
                    destination = INGEST_DIR / f"{queue_id}{suffix}"
                    destination.write_bytes(uploaded_file.getvalue())
                    parsed = parse_filename(filename)
                    metadata = {
                        **parsed,
                        "agent_name": agent_name or parsed.get("agent_name"),
                        "call_date": str(call_date) if call_date else parsed.get("call_date"),
                        "duration": duration or None,
                        "hangup": hangup or None,
                        "transfer_ext": transfer or None,
                        "original_filename": filename,
                        "interaction_id": upload_conversation_id,
                        "segment_number": segment_number,
                        "total_segments": (
                            len(uploaded_files) if combine_uploaded_segments
                            else parsed.get("total_segments")
                        ),
                    }

                    enqueue_local_recording(
                        conn, queue_id=queue_id, filename=filename,
                        local_path=destination, size=uploaded_file.size,
                        metadata=metadata,
                    )


                    queued += 1

            finally:
                conn.close()
            st.success(
                f"Queued {queued} recording(s). Processing continues in the background."
            )
            st.cache_data.clear()
            st.rerun()

# ---------------------------------------------------------------------------
# Load data
# ---------------------------------------------------------------------------
page_size = st.sidebar.selectbox("Rows per page", [25, 50, 100], index=1)
page = int(st.sidebar.number_input("Page", min_value=1, value=1, step=1))
metrics = load_dashboard_metrics()
df = load_data(page, page_size)
queue_counts = metrics.get("queue", {})
with st.expander("Processing queue", expanded=bool(
    queue_counts.get("downloaded") or queue_counts.get("processing")
)):
    q1, q2, q3, q4 = st.columns(4)
    q1.metric("Waiting", int(queue_counts.get("downloaded", 0)))
    q2.metric("Processing", int(queue_counts.get("processing", 0)))
    q3.metric(
        "Failed",
        int(queue_counts.get("process_failed", 0))
        + int(queue_counts.get("download_failed", 0)),
    )
    q4.metric("Completed", int(queue_counts.get("completed", 0)))

if not metrics.get("total"):
    st.warning(
        "No evaluations yet. Upload audio files above, or drop .txt transcripts "
        "into the `output/` folder and run `python criteria.py`."
    )
    st.stop()
if df.empty:
    st.warning("This page has no evaluations. Choose a lower page number.")
    st.stop()

# ---------------------------------------------------------------------------
# Top-level metrics
# ---------------------------------------------------------------------------
known_conversion_total = (
    (metrics.get("converted") or 0) + (metrics.get("not_converted") or 0)
)
conversion_rate = (
    round(100 * (metrics.get("converted") or 0) / known_conversion_total)
    if known_conversion_total else 0
)

m1, m2, m3, m4 = st.columns(4)
avg_score = round(metrics.get("average_score") or 0, 1)
m1.metric("Average QA Score", f"{avg_score}%")
m2.metric("Total Audits", int(metrics.get("total") or 0))
m3.metric("Critical Flags", int(metrics.get("critical_flags") or 0))
m4.metric(
    "Pass Rate (≥80)",
    f"{round(100 * (metrics.get('passes') or 0) / metrics['scored'])}%"
    if metrics.get("scored") else "N/A",
)

converted_count = int(metrics.get("converted") or 0)
not_converted_count = int(metrics.get("not_converted") or 0)
unknown_conversion_count = int(metrics.get("unknown_conversion") or 0)
average_empathy = (
    round(metrics["average_empathy"]) if metrics.get("average_empathy") is not None else None
)

st.markdown("### Call outcomes")
outcome_left, outcome_right = st.columns([2, 1])
with outcome_left:
    st.markdown(
        f"""
        <div class="outcome-panel">
          <div class="audit-label">Confirmed conversion rate</div>
          <div style="font-size:2rem;font-weight:700;margin:4px 0 12px;">{conversion_rate}%</div>
          <div class="audit-meta">
            <div><div class="audit-label">Converted</div><div class="audit-value">{converted_count}</div></div>
            <div><div class="audit-label">Not converted</div><div class="audit-value">{not_converted_count}</div></div>
            <div><div class="audit-label">Outcome unknown</div><div class="audit-value">{unknown_conversion_count}</div></div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with outcome_right:
    empathy_display = f"{average_empathy}%" if average_empathy is not None else "N/A"
    st.markdown(
        f"""
        <div class="outcome-panel">
          <div class="audit-label">Average agent empathy</div>
          <div style="font-size:2rem;font-weight:700;margin:4px 0 8px;">{empathy_display}</div>
          <div class="outcome-help">Pass = 100% &nbsp; Partial = 50% &nbsp; Fail = 0%</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

# ---------------------------------------------------------------------------
# Sidebar filters
# ---------------------------------------------------------------------------
st.sidebar.title("🔍 Search & Filter")
search_uuid   = st.sidebar.text_input("Search by Call ID / Filename")
agent_options = sorted(df["agent_name"].dropna().unique().tolist())
agent_filter  = st.sidebar.multiselect("Filter by Agent", options=agent_options)
loan_options  = sorted(df["detected_loan_type"].dropna().unique().tolist())
loan_filter   = st.sidebar.multiselect("Filter by Loan Type", options=loan_options)
cat_options   = sorted(df["category"].dropna().unique().tolist())
cat_filter    = st.sidebar.multiselect("Filter by Category", options=cat_options)

if st.sidebar.button("🔄 Refresh Data"):
    st.cache_data.clear()
    st.rerun()

# ---------------------------------------------------------------------------
# Filter logic
# ---------------------------------------------------------------------------
filtered = df.copy()
if agent_filter:
    filtered = filtered[filtered["agent_name"].isin(agent_filter)]
if loan_filter:
    filtered = filtered[filtered["detected_loan_type"].isin(loan_filter)]
if cat_filter:
    filtered = filtered[filtered["category"].isin(cat_filter)]
if search_uuid:
    filtered = filtered[
        filtered["call_uuid"].str.contains(search_uuid, case=False, na=False)
    ]

# ---------------------------------------------------------------------------
# Tabs
# ---------------------------------------------------------------------------
tab1, tab2, tab3 = st.tabs([
    "📊 Performance Overview", "🎧 Audit Queue", "🧪 Non-IDR Shadow",
])

# --- Tab 1: Charts ---
with tab1:
    with st.expander("📊 Show performance charts", expanded=False):
        col_a, col_b = st.columns(2)

        with col_a:
            st.subheader("Agent Average Score")
            chart_data = (
                filtered.groupby("agent_name")["qa_score"]
                .mean()
                .sort_values(ascending=False)
            )
            st.bar_chart(chart_data)

        with col_b:
            st.subheader("Score Distribution")
            score_bins = pd.cut(
                filtered["qa_score"].dropna(),
                bins=[0, 59, 79, 100],
                labels=["Fail (<60)", "Average (60-79)", "Pass (≥80)"]
            ).value_counts()
            st.bar_chart(score_bins)

    st.subheader("All Evaluations")
    display_cols = [
        "call_uuid", "agent_name", "call_date", "category",
        "detected_loan_type", "qa_score", "call_timestamp"
    ]
    available = [c for c in display_cols if c in filtered.columns]
    st.dataframe(filtered[available], use_container_width=True)

# --- Tab 2: Audit cards ---
with tab2:
    # Export buttons
    col_title, col_csv, col_docx = st.columns([3, 1, 1])
    with col_title:
        st.subheader(f"Showing {len(filtered)} evaluations")
    with col_csv:
        # Build export dataframe with all useful fields
        export_cols = [
            "call_uuid", "agent_name", "lead_phone", "call_date",
            "call_timestamp", "duration_seconds", "hangup_source",
            "transfer_destination", "detected_loan_type", "category",
            "qa_score", "qa_summary", "qa_feedback",
        ]
        export_df = filtered[[c for c in export_cols if c in filtered.columns]].copy()
        export_df.rename(columns={
            "call_uuid":            "File / Call ID",
            "agent_name":           "Agent Name",
            "lead_phone":           "Customer Phone",
            "call_date":            "Call Date",
            "call_timestamp":       "Processed At",
            "duration_seconds":     "Duration (s)",
            "hangup_source":        "Hangup Source",
            "transfer_destination": "Transfer Destination",
            "detected_loan_type":   "Loan Type",
            "category":             "Category",
            "qa_score":             "QA Score",
            "qa_summary":           "Summary",
            "qa_feedback":          "Areas of Improvement",
        }, inplace=True)
        if "Customer Phone" in export_df.columns:
            export_df["Customer Phone"] = export_df["Customer Phone"].map(mask_phone)

        st.download_button(
            label="⬇️ Export CSV",
            data=export_df.to_csv(index=False).encode("utf-8"),
            file_name=f"audit_queue_export.csv",
            mime="text/csv",
            use_container_width=True,
        )

    with col_docx:
        # DOCX generation can be expensive for long calls. Only build it after
        # the user asks, instead of during every Streamlit rerun.
        if st.button("📄 Prepare Transcripts", use_container_width=True):
            st.session_state["transcript_export"] = build_transcript_docx(filtered)
        if st.session_state.get("transcript_export"):
            st.download_button(
                label="⬇️ Download DOCX",
                data=st.session_state["transcript_export"],
                file_name="transcripts_export.docx",
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                use_container_width=True,
            )

    for _, row in filtered.iterrows():
        analysis = parse_analysis(row.get("grading_json"))
        grading_track = analysis.get("grading_track", "iconic_calibration")
        raw_score = row.get("qa_score")
        is_graded = raw_score is not None and not pd.isna(raw_score)
        score = int(raw_score) if is_graded else 0
        conversion_status = analysis.get("conversion_status", "unknown")
        empathy_result = criterion_result(analysis, "empathy")
        empathy_status = str(empathy_result.get("status", "not graded"))
        if not is_graded:
            card_style = ""
        elif score >= 80:
            card_style = "pass-card"
        elif score < 60:
            card_style = "fail-card"
        else:
            card_style = ""

        score_color = (
            "#94a3b8" if not is_graded else
            "#10b981" if score >= 80 else "#ef4444" if score < 60 else "#f59e0b"
        )
        score_display = f"{score}%" if is_graded else "Not graded"

        safe_call_id = html.escape(str(row.get('call_uuid', 'N/A')))
        safe_timestamp = html.escape(str(row.get('call_timestamp', '')))
        safe_agent = html.escape(str(row.get('agent_name', 'N/A')))
        safe_loan = html.escape(str(row.get('detected_loan_type', 'N/A')))
        safe_category = html.escape(str(row.get('category', 'N/A')))
        safe_conversion = html.escape(
            str(conversion_status).replace("_", " ").title()
        )
        safe_empathy = html.escape(empathy_status.replace("_", " ").title())
        safe_track = html.escape(
            "Full Iconic Calibration"
            if grading_track == "iconic_calibration"
            else "Transfer / Program / Empathy"
        )
        st.markdown(f"""
            <div class="call-card {card_style}">
                <div style="display:flex; justify-content:space-between;">
                    <span style="font-size:1.1rem; font-weight:bold;">
                        {safe_call_id}
                    </span>
                    <span class="audit-timestamp">{safe_timestamp}</span>
                </div>
                <div class="audit-meta">
                    <div><div class="audit-label">Agent</div><div class="audit-value">{safe_agent}</div></div>
                    <div><div class="audit-label">Company</div><div class="audit-value">{safe_category}</div></div>
                    <div><div class="audit-label">Call type</div><div class="audit-value">{safe_loan}</div></div>
                    <div><div class="audit-label">Duration</div><div class="audit-value">{format_duration(row.get('duration_seconds'))}</div></div>
                    <div><div class="audit-label">Conversion</div><div class="audit-value">{safe_conversion}</div></div>
                    <div><div class="audit-label">Empathy</div><div class="audit-value">{safe_empathy}</div></div>
                    <div><div class="audit-label">Grading track</div><div class="audit-value">{safe_track}</div></div>
                    <div><div class="audit-label">QA score</div><div class="audit-value" style="color:{score_color};">{score_display}</div></div>
                </div>
            </div>
        """, unsafe_allow_html=True)

        with st.expander("Open audit details"):
            call_group_id = row.get("call_group_id")
            if call_group_id and not pd.isna(call_group_id):
                members = fetch_rows(
                    """SELECT r.record_id, r.filename, r.call_started_at
                       FROM CallGroupRecordings m JOIN IngestedRecordings r
                         ON r.ingestion_id=m.ingestion_id
                       WHERE m.call_group_id=?
                       ORDER BY m.segment_order, r.ingestion_id""",
                    (str(call_group_id),),
                )
                st.caption(
                    f"Conversation group {call_group_id} · "
                    f"{len(members)} recording segment(s)"
                )
                if members:
                    st.dataframe(
                        pd.DataFrame(members).rename(columns={
                            "record_id": "Recording ID", "filename": "Recording",
                            "call_started_at": "Started",
                        }),
                        hide_index=True, use_container_width=True,
                    )
            col_left, col_right = st.columns([2, 1])

            with col_left:
                if grading_track == "iconic_calibration":
                    st.write("### Full Iconic Calibration Grade")
                    st.caption(
                        "The overall QA score uses the 31-item, equal-weight "
                        "Iconic Debt Relief call calibration."
                    )
                else:
                    st.write("### Standard Call Grade")
                    st.caption(
                        "This score uses three equal checks: successful transfer, "
                        "program explanation, and empathy."
                    )
                eligibility_reason = analysis.get("calibration_eligibility_reason")
                if analysis.get("calibration_eligible") is False:
                    st.info(
                        f"Full Iconic calibration not applied: {eligibility_reason} "
                        "The standard three-item grade was used instead."
                    )
                st.write(f"**Review status:** {row.get('review_status', 'pending')}")
                st.write(f"**Issue:** {analysis.get('detected_issue', 'None')}")
                st.write(
                    f"**Conversion:** {str(conversion_status).replace('_', ' ').title()}"
                )
                if analysis.get("conversion_evidence"):
                    st.caption(f"Evidence: {analysis['conversion_evidence']}")
                empathy_status = empathy_result.get("status", "not graded")
                empathy_points = empathy_result.get("points_earned", 0)
                empathy_available = empathy_result.get("points_available", 1)
                st.write(
                    f"**Agent empathy:** {str(empathy_status).replace('_', ' ').title()} "
                    f"({empathy_points}/{empathy_available})"
                )
                if empathy_result.get("evidence"):
                    st.caption(f"Evidence: {empathy_result['evidence']}")
                st.write(f"**Transfer Goal:** {row.get('transfer_destination', 'N/A')}")
                if is_graded:
                    st.progress(int(score) / 100)
                st.caption(analysis.get("summary") or row.get("qa_summary") or "")
                if analysis.get("areas_of_improvement") or row.get("qa_feedback"):
                    st.write("**Feedback:**")
                    st.info(analysis.get("areas_of_improvement") or row.get("qa_feedback"))

                client_profile = analysis.get("client_profile") or {}
                client_name = client_profile.get("name") or {}
                financial_amounts = client_profile.get("financial_amounts") or []
                life_context = client_profile.get("life_context") or {}
                circumstances = life_context.get("circumstances") or []
                goals = life_context.get("goals") or []

                st.write("### Supplemental: Omitted Debt & Cash Flow")
                st.info(
                    "This section highlights omitted-debt and cash-flow risk separately. "
                    "The original calibration grade remains unchanged."
                )
                debt_review = criterion_result(analysis, "review_debts")
                additional_debt = criterion_result(analysis, "co_applicant")
                cash_flow = criterion_result(analysis, "cfa")
                assessment_items = [
                    ("Debt completeness", debt_review),
                    ("Additional household debt", additional_debt),
                    ("Cash-flow assessment", cash_flow),
                ]
                assessment_columns = st.columns(3)
                for assessment_column, (label, item) in zip(
                    assessment_columns, assessment_items
                ):
                    status = str(item.get("status", "not graded")).replace("_", " ").title()
                    earned = item.get("points_earned", 0)
                    available_points = item.get("points_available", 1)
                    assessment_column.metric(label, status)
                    assessment_column.caption(
                        f"Original rubric criterion: {earned}/{available_points}"
                    )

                debt_status = debt_review.get("status")
                if debt_status == "pass":
                    st.success("The agent reviewed the accounts and verified that applicable debt was included.")
                elif debt_status == "partial":
                    st.warning("Debt completeness was only partially verified; review for potentially omitted accounts.")
                else:
                    st.error("Omitted-debt risk: the call does not verify that all applicable accounts were included.")

                for label, item in assessment_items:
                    if item.get("evidence"):
                        st.markdown(f"**{label} evidence:** {item['evidence']}")
                    if item.get("rationale"):
                        st.caption(item["rationale"])

                relevant_categories = {
                    "total debt", "individual balance", "monthly payment",
                    "income", "expense", "available cash", "program deposit",
                    "savings",
                }
                assessment_amounts = [
                    item for item in financial_amounts
                    if str(item.get("category", "")).strip().lower() in relevant_categories
                ]
                if assessment_amounts:
                    st.write("**Debt and cash-flow amounts captured:**")
                    st.dataframe(
                        pd.DataFrame([
                            {
                                "Type": item.get("category", "Amount"),
                                "Amount": item.get("amount_text") or item.get("normalized_amount"),
                                "Creditor": item.get("creditor", ""),
                                "Timeframe": item.get("debt_timeframe", ""),
                                "Evidence": item.get("evidence", ""),
                            }
                            for item in assessment_amounts
                        ]),
                        hide_index=True,
                        use_container_width=True,
                    )
                else:
                    st.caption("No evidence-backed debt or cash-flow amounts were captured.")

                if client_name.get("value") or financial_amounts or circumstances or goals:
                    st.write("### Client profile")
                    if client_name.get("value"):
                        st.write(f"**Client:** {client_name['value']}")
                        st.caption(f"Evidence: {client_name.get('evidence', '')}")

                    if life_context.get("summary"):
                        st.write("**Life situation:**")
                        st.write(life_context["summary"])
                    for item in circumstances:
                        st.write(
                            f"- **{item.get('type', 'Situation')} "
                            f"({item.get('timeframe', 'unclear')}):** "
                            f"{item.get('detail', '')}"
                        )
                        st.caption(f"Evidence: {item.get('evidence', '')}")
                    if goals:
                        st.write("**Client goals:**")
                        for item in goals:
                            st.write(f"- {item.get('goal', '')}")
                            st.caption(f"Evidence: {item.get('evidence', '')}")

                    if financial_amounts:
                        st.write("**Financial amounts stated by client:**")
                        for item in financial_amounts:
                            amount = item.get("amount_text") or item.get("normalized_amount")
                            label = item.get("category") or "Amount"
                            timeframe = item.get("debt_timeframe") or "unclear"
                            creditor = f" — {item['creditor']}" if item.get("creditor") else ""
                            qualifier = f"{item['qualifier']} " if item.get("qualifier") else ""
                            st.write(
                                f"- **{label}:** {qualifier}{amount}{creditor} "
                                f"(`{timeframe}`)"
                            )
                            st.caption(f"Evidence: {item.get('evidence', '')}")

                criteria = analysis.get("criteria") or []
                if criteria:
                    st.write("### Rubric evidence")
                    for item in criteria:
                        st.write(
                            f"**{item.get('name')}** — {item.get('status')} "
                            f"({item.get('points_earned')}/{item.get('points_available')})"
                        )
                        if item.get("evidence"):
                            st.caption(f"Evidence: {item['evidence']}")

                evaluation_id = int(row.get("evaluation_id"))
                with st.form(f"review_{evaluation_id}"):
                    st.write("### Supervisor review")
                    reviewer = st.text_input("Reviewer name", key=f"reviewer_{evaluation_id}")
                    action = st.selectbox(
                        "Decision", ["approved", "overridden"], key=f"action_{evaluation_id}"
                    )
                    override_score = st.number_input(
                        "Override score", min_value=0, max_value=100,
                        value=int(score), key=f"score_{evaluation_id}",
                        disabled=action != "overridden",
                    )
                    notes = st.text_area("Required review notes", key=f"notes_{evaluation_id}")
                    if st.form_submit_button("Submit review"):
                        try:
                            conn = get_connection()
                            submit_review(
                                conn, evaluation_id, reviewer, action, notes,
                                override_score if action == "overridden" else None,
                            )
                            conn.close()
                            st.cache_data.clear()
                            st.success("Review recorded.")
                            st.rerun()
                        except ValueError as exc:
                            st.error(str(exc))

            with col_right:
                st.write("### Call file")
                transcript = row.get("transcription_text") or ""
                st.caption(
                    "Transcripts are hidden from the dashboard. Download the text "
                    "file when detailed dialogue review is required."
                )
                st.download_button(
                    "⬇️ Download Transcript",
                    data=transcript.encode("utf-8"),
                    file_name=f"{row.get('call_uuid', 'call')}-transcript.txt",
                    mime="text/plain",
                    key=f"tx_download_{row.get('evaluation_id', _)}",
                    disabled=not bool(transcript),
                )

with tab3:
    st.subheader("Non-IDR script comparison")
    st.caption(
        "Shadow results never change official QA grades. IDR calls are excluded "
        "from this report and never enter the non-IDR classifier."
    )
    shadow_rows = fetch_rows(
        """SELECT n.call_group_id, e.agent_name, n.detected_program,
                  n.primary_program, n.program_confidence,
                  n.classification_status, n.classification_method,
                  n.transition_detected, n.script_version, n.shadow_score,
                  n.official_score, n.manual_override, n.override_reason,
                  n.reviewed_by, n.reviewed_at, n.call_end_reason,
                  n.hangup_detected, n.hangup_party, n.hangup_confidence,
                  n.last_completed_script_step, n.call_duration_seconds,
                  n.agent_termination_flag, n.hangup_manual_override,
                  n.qa_outcome, n.non_gradable_reason, n.gradable,
                  n.termination_stage, n.termination_confidence,
                  n.duration_seconds, n.excluded_from_agent_score,
                  n.manual_review_required, n.outcome_manual_override,
                  n.outcome_override_reason, n.outcome_reviewed_by,
                  n.outcome_reviewed_at,
                  n.updated_at
           FROM NonIDRScriptEvaluations n
           JOIN CallEvaluations e ON e.evaluation_id=n.evaluation_id
           ORDER BY n.updated_at DESC LIMIT 500"""
    )
    if not shadow_rows:
        st.info(
            "No non-IDR shadow results yet. The feature flag is disabled by "
            "default until shadow processing is explicitly enabled."
        )
    else:
        shadow_df = pd.DataFrame(shadow_rows)
        shadow_df["program_confidence"] = shadow_df["program_confidence"].map(
            lambda value: f"{float(value):.0%}"
        )
        gradable_df = shadow_df[shadow_df["gradable"].fillna(0).astype(bool)]
        pass_count = int((gradable_df["qa_outcome"] == "PASS").sum())
        metric_cols = st.columns(3)
        metric_cols[0].metric("Gradable calls", len(gradable_df))
        metric_cols[1].metric("Excluded calls", len(shadow_df) - len(gradable_df))
        metric_cols[2].metric(
            "Non-IDR pass rate",
            f"{pass_count / len(gradable_df):.0%}" if len(gradable_df) else "N/A",
            help="NOT_GRADABLE and NEEDS_REVIEW calls are excluded.",
        )
        st.dataframe(shadow_df, hide_index=True, use_container_width=True)
        st.download_button(
            "Download non-IDR comparison CSV",
            data=shadow_df.to_csv(index=False).encode("utf-8"),
            file_name="non_idr_shadow_comparison.csv",
            mime="text/csv",
            use_container_width=True,
        )

        selected_group = st.selectbox(
            "Conversation to override",
            [row["call_group_id"] for row in shadow_rows],
        )
        with st.form("non_idr_classification_override"):
            program = st.selectbox(
                "Correct program", ["DEBT", "VA", "MAGVA", "UNKNOWN_SCRIPT"]
            )
            reviewer = st.text_input("Reviewer name")
            reason = st.text_area("Required override reason")
            if st.form_submit_button("Save classification override"):
                try:
                    conn = get_connection()
                    override_non_idr_classification(
                        conn, selected_group, program, reason, reviewer
                    )
                    conn.close()
                    st.success("Non-IDR classification override recorded.")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

        with st.form("non_idr_outcome_override"):
            st.write("#### Gradability review")
            qa_outcome = st.selectbox(
                "QA outcome", ["PASS", "FAIL", "NOT_GRADABLE", "NEEDS_REVIEW"]
            )
            non_gradable_reason = st.selectbox(
                "Non-gradable reason",
                ["", "CUSTOMER_HANGUP", "EARLY_TERMINATION",
                 "TECHNICAL_DISCONNECTION", "NO_CUSTOMER_CONNECTION",
                 "VOICEMAIL_OR_ANSWERING_MACHINE", "WRONG_NUMBER",
                 "LANGUAGE_BARRIER", "UNUSABLE_AUDIO",
                 "INSUFFICIENT_CONVERSATION", "DUPLICATE_RECORDING",
                 "UNKNOWN_TERMINATION"],
            )
            outcome_reviewer = st.text_input("Outcome reviewer name")
            outcome_reason = st.text_area("Required outcome override reason")
            if st.form_submit_button("Save gradability override"):
                try:
                    conn = get_connection()
                    override_non_idr_outcome(
                        conn, selected_group, qa_outcome, non_gradable_reason,
                        outcome_reason, outcome_reviewer,
                    )
                    conn.close()
                    st.success("Non-IDR gradability override recorded.")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

        with st.form("non_idr_hangup_override"):
            st.write("#### Call-end review")
            end_reason = st.selectbox(
                "Call-end reason",
                ["COMPLETED", "CUSTOMER_HANGUP", "AGENT_HANGUP", "DISCONNECTED",
                 "POSSIBLE_HANGUP", "UNKNOWN_END_REASON"],
            )
            hangup_party = st.selectbox(
                "Disconnecting party", ["UNKNOWN", "CUSTOMER", "AGENT"]
            )
            hangup_reviewer = st.text_input("Hangup reviewer name")
            hangup_reason = st.text_area("Required hangup override reason")
            if st.form_submit_button("Save call-end override"):
                try:
                    conn = get_connection()
                    override_non_idr_hangup(
                        conn, selected_group, end_reason, hangup_party,
                        hangup_reason, hangup_reviewer,
                    )
                    conn.close()
                    st.success("Non-IDR call-end override recorded.")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
