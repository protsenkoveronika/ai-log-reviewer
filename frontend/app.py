"""
app.py — Streamlit controller UI for the SAP Firefighter Log Compliance Reviewer.
Features a high-fidelity GitHub Dark compliance dashboard synced with FastAPI core.

Run via:
    streamlit run frontend/app.py
"""

from __future__ import annotations

import json
import re
import sys
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import streamlit as st
import httpx

# ---------------------------------------------------------------------------
# Path setup — allow running from project root
# ---------------------------------------------------------------------------
_HERE = Path(__file__).parent
_ROOT = _HERE.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# ── CONFIGURATION & CONSTANTS ──────────────────────────────────────────────
BACKEND_URL = "http://127.0.0.1:8000/api/review"
AUDIT_LOG_PATH = "audit_history.json"

try:
    from backend.models import FirefighterSession, ReviewResult, Finding, Verdict, Severity

    _MODELS_AVAILABLE = True
except ImportError:
    _MODELS_AVAILABLE = False

# ============================================================================
# Page configuration — must be the FIRST Streamlit call
# ============================================================================
st.set_page_config(
    page_title="FF Log Reviewer · SAP GRC",
    page_icon="🔥",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ============================================================================
# Global CSS — design system (Perfectly retained design tokens)
# ============================================================================
st.markdown("""
<style>
/* ── Google Fonts ── */
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500;600&display=swap');

/* ── Root tokens ── */
:root {
    --bg:           #0D1117;
    --surface:      #161B22;
    --raised:       #21262D;
    --border:       #30363D;
    --text:         #E6EDF3;
    --muted:        #8B949E;
    --accent:       #58A6FF;
    --pass:         #3FB950;
    --nc:           #D29922;
    --reject:       #F85149;
    --rail-crit:    #F85149;
    --rail-high:    #D29922;
    --rail-med:     #58A6FF;
    --rail-low:     #8B949E;
    --mono:         'JetBrains Mono', 'Fira Code', monospace;
    --sans:         'Inter', system-ui, sans-serif;
    --radius:       6px;
    --radius-lg:    10px;
}

/* ── Global reset ── */
html, body, [class*="css"] {
    font-family: var(--sans);
    color: var(--text);
    background-color: var(--bg);
}

.main .block-container {
    background: var(--bg);
    padding-top: 1.5rem;
    padding-bottom: 3rem;
    max-width: 1280px;
}

[data-testid="stSidebar"] {
    background: var(--surface) !important;
    border-right: 1px solid var(--border);
}
[data-testid="stSidebar"] .block-container {
    padding: 1.25rem 1rem;
}

h1, h2, h3, h4 {
    font-family: var(--sans);
    color: var(--text);
    font-weight: 600;
    letter-spacing: -0.01em;
}

label, .stSelectbox label, .stFileUploader label {
    color: var(--muted) !important;
    font-size: 0.75rem !important;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    font-weight: 500;
}

[data-testid="stFileUploader"] {
    background: var(--surface);
    border: 1.5px dashed var(--border);
    border-radius: var(--radius-lg);
    padding: 1.5rem;
    transition: border-color 0.15s;
}
[data-testid="stFileUploader"]:hover {
    border-color: var(--accent);
}

.stButton > button {
    font-family: var(--mono);
    font-size: 0.8rem;
    font-weight: 600;
    border-radius: var(--radius);
    padding: 0.45rem 1.1rem;
    border: 1.5px solid var(--border);
    background: var(--raised);
    color: var(--text);
    cursor: pointer;
    transition: all 0.15s;
    letter-spacing: 0.03em;
}
.stButton > button:hover {
    border-color: var(--accent);
    color: var(--accent);
    background: var(--surface);
}

.stButton > button:disabled {
    border-color: var(--border) !important;
    color: var(--muted) !important;
    background: var(--surface) !important;
    cursor: not-allowed !important;
}

.streamlit-expanderHeader {
    background: var(--raised) !important;
    border: 1px solid var(--border) !important;
    border-radius: var(--radius) !important;
    color: var(--text) !important;
    font-family: var(--mono);
    font-size: 0.8rem;
}
.streamlit-expanderContent {
    background: var(--surface) !important;
    border: 1px solid var(--border) !important;
    border-top: none !important;
}

hr {
    border: none;
    border-top: 1px solid var(--border);
    margin: 1.25rem 0;
}

code, pre {
    font-family: var(--mono) !important;
    font-size: 0.78rem;
    background: var(--raised);
    border-radius: var(--radius);
    color: var(--text);
}

.log-tape {
    background: var(--raised);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    padding: 0;
    overflow-x: auto;
    overflow-y: auto;
    max-height: 420px;
}
.log-row {
    display: flex;
    align-items: stretch;
    border-bottom: 1px solid #1e242c;
    font-family: var(--mono);
    font-size: 0.75rem;
    transition: background 0.1s;
}
.log-row:last-child { border-bottom: none; }
.log-row:hover { background: #1c2330; }
.log-rail {
    width: 4px;
    min-width: 4px;
    flex-shrink: 0;
    background: transparent;
    border-radius: 4px 0 0 4px;
}
.log-rail-critical { background: var(--rail-crit); }
.log-rail-high     { background: var(--rail-high); }
.log-rail-medium   { background: var(--rail-med);  }
.log-rail-low      { background: var(--rail-low);  }
.log-ts {
    color: var(--muted);
    padding: 0.45rem 0.75rem 0.45rem 0.65rem;
    min-width: 170px;
    white-space: nowrap;
    flex-shrink: 0;
}
.log-tcode {
    color: var(--accent);
    padding: 0.45rem 0.75rem 0.45rem 0;
    min-width: 110px;
    white-space: nowrap;
    flex-shrink: 0;
    font-weight: 600;
}
.log-desc {
    color: var(--text);
    padding: 0.45rem 1rem 0.45rem 0;
    flex: 1;
}
.log-flag {
    padding: 0.45rem 0.75rem;
    font-size: 0.68rem;
    color: var(--muted);
    white-space: nowrap;
    align-self: center;
}
.log-flag-critical { color: var(--rail-crit); font-weight: 600; }
.log-flag-high     { color: var(--rail-high); font-weight: 600; }
.log-flag-medium   { color: var(--rail-med);  font-weight: 600; }

.log-table  { color: #79c0ff; min-width: 80px; padding: 0.45rem 0.5rem; flex-shrink:0; }
.log-field  { color: #d2a8ff; min-width: 80px; padding: 0.45rem 0.5rem; flex-shrink:0; }
.log-old    { color: var(--reject); padding: 0.45rem 0.5rem; flex-shrink:0; max-width:140px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.log-arrow  { color: var(--muted); padding: 0.45rem 0.25rem; flex-shrink:0; }
.log-new    { color: var(--pass); padding: 0.45rem 0.5rem; flex-shrink:0; max-width:140px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }

.verdict-banner {
    border-radius: var(--radius-lg);
    padding: 1.25rem 1.5rem;
    display: flex;
    align-items: center;
    gap: 1.25rem;
    border: 1.5px solid;
    margin-bottom: 1.25rem;
}
.verdict-pass    { background: #0d2818; border-color: var(--pass); }
.verdict-nc      { background: #2d1d07; border-color: var(--nc); }
.verdict-reject  { background: #2d0f0d; border-color: var(--reject); }

.verdict-icon { font-size: 2rem; flex-shrink: 0; line-height: 1; }
.verdict-label {
    font-family: var(--mono);
    font-size: 1.1rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
}
.verdict-pass   .verdict-label { color: var(--pass); }
.verdict-nc     .verdict-label { color: var(--nc); }
.verdict-reject .verdict-label { color: var(--reject); }
.verdict-summary {
    color: var(--muted);
    font-size: 0.85rem;
    margin-top: 0.2rem;
    line-height: 1.5;
}
.conf-bar-wrap {
    margin-left: auto;
    text-align: right;
    flex-shrink: 0;
}
.conf-label {
    font-family: var(--mono);
    font-size: 0.68rem;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.06em;
}
.conf-value {
    font-family: var(--mono);
    font-size: 1.3rem;
    font-weight: 700;
}
.conf-value-pass   { color: var(--pass); }
.conf-value-nc     { color: var(--nc); }
.conf-value-reject { color: var(--reject); }

.finding-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    margin-bottom: 0.6rem;
    overflow: hidden;
}
.finding-header {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    padding: 0.75rem 1rem;
    border-bottom: 1px solid var(--border);
    background: var(--raised);
    flex-wrap: wrap;
}
.rule-badge {
    font-family: var(--mono);
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.05em;
    padding: 0.2rem 0.55rem;
    border-radius: 4px;
    flex-shrink: 0;
}
.rule-critical { background: #3d1515; color: var(--reject);  border: 1px solid #6b2020; }
.rule-high     { background: #2d1f07; color: var(--nc);      border: 1px solid #5c4010; }
.rule-medium   { background: #0d1f3d; color: var(--accent);  border: 1px solid #1c3a6b; }
.rule-low      { background: #1c2330; color: var(--muted);   border: 1px solid var(--border); }

.sev-badge {
    font-family: var(--mono);
    font-size: 0.65rem;
    font-weight: 600;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    padding: 0.15rem 0.45rem;
    border-radius: 3px;
}
.sev-critical { background: var(--reject);  color: #0D1117; }
.sev-high     { background: var(--nc);      color: #0D1117; }
.sev-medium   { background: var(--accent);  color: #0D1117; }
.sev-low      { background: var(--muted);   color: #0D1117; }

.finding-location {
    font-family: var(--mono);
    font-size: 0.72rem;
    color: var(--muted);
    margin-left: auto;
}
.finding-body {
    padding: 0.75rem 1rem;
}
.finding-desc {
    color: var(--text);
    font-size: 0.85rem;
    line-height: 1.55;
    margin-bottom: 0.6rem;
}
.finding-evidence {
    font-family: var(--mono);
    font-size: 0.73rem;
    background: var(--raised);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 0.45rem 0.75rem;
    color: #79c0ff;
    word-break: break-all;
    line-height: 1.5;
}

.meta-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    padding: 0.9rem 1rem;
    margin-bottom: 1rem;
}
.meta-row {
    display: flex;
    align-items: baseline;
    gap: 0.5rem;
    padding: 0.25rem 0;
    border-bottom: 1px solid #1e242c;
}
.meta-row:last-child { border-bottom: none; }
.meta-key {
    font-family: var(--mono);
    font-size: 0.68rem;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.06em;
    min-width: 80px;
    flex-shrink: 0;
}
.meta-val {
    font-family: var(--mono);
    font-size: 0.8rem;
    color: var(--text);
    word-break: break-all;
}
.meta-val-accent { color: var(--accent); }

.sev-row {
    display: flex;
    gap: 0.4rem;
    flex-wrap: wrap;
    margin-top: 0.5rem;
}
.sev-chip {
    font-family: var(--mono);
    font-size: 0.68rem;
    font-weight: 600;
    letter-spacing: 0.05em;
    padding: 0.2rem 0.6rem;
    border-radius: 20px;
    border: 1px solid;
}
.chip-critical { color: var(--reject); border-color: var(--reject); background: #2d0f0d; }
.chip-high     { color: var(--nc);     border-color: var(--nc);     background: #2d1d07; }
.chip-medium   { color: var(--accent); border-color: var(--accent); background: #0d1f3d; }
.chip-low      { color: var(--muted);  border-color: var(--muted);  background: var(--raised); }

.correction-block {
    background: #1c1a09;
    border: 1.5px solid #4a3a0a;
    border-radius: var(--radius-lg);
    padding: 1.1rem 1.25rem;
    margin-top: 0.25rem;
}
.correction-label {
    font-family: var(--mono);
    font-size: 0.68rem;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--nc);
    margin-bottom: 0.6rem;
    font-weight: 600;
}
.correction-msg {
    color: var(--text);
    font-size: 0.85rem;
    line-height: 1.6;
    white-space: pre-wrap;
}
.rewrite-block {
    background: var(--raised);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 0.65rem 0.85rem;
    margin-top: 0.75rem;
    font-family: var(--mono);
    font-size: 0.78rem;
    color: var(--pass);
    line-height: 1.55;
    white-space: pre-wrap;
}
.rewrite-label {
    font-size: 0.65rem;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--muted);
    margin-bottom: 0.3rem;
    font-family: var(--mono);
}

.section-header {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    margin-bottom: 0.75rem;
}
.section-title {
    font-family: var(--mono);
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.1em;
    color: var(--muted);
    font-weight: 600;
}
.section-count {
    font-family: var(--mono);
    font-size: 0.68rem;
    background: var(--raised);
    border: 1px solid var(--border);
    padding: 0.1rem 0.45rem;
    border-radius: 10px;
    color: var(--muted);
}
.section-line {
    flex: 1;
    height: 1px;
    background: var(--border);
}

.decision-entry {
    font-family: var(--mono);
    font-size: 0.72rem;
    background: var(--raised);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 0.4rem 0.65rem;
    margin-bottom: 0.3rem;
    color: var(--muted);
}
.dec-pass   { border-left: 3px solid var(--pass); }
.dec-reject { border-left: 3px solid var(--reject); }
.dec-nc     { border-left: 3px solid var(--nc); }

.app-logo {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    margin-bottom: 0.5rem;
}
.logo-flame { font-size: 1.5rem; line-height: 1; }
.logo-text {
    font-family: var(--mono);
    font-size: 0.78rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--text);
    line-height: 1.2;
}
.logo-sub {
    font-family: var(--mono);
    font-size: 0.62rem;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.1em;
}

.upload-hero {
    text-align: center;
    padding: 3rem 2rem;
    border: 2px dashed var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface);
    margin-bottom: 1.5rem;
}
.upload-icon { font-size: 2.5rem; margin-bottom: 0.75rem; }
.upload-title {
    font-family: var(--mono);
    font-size: 1rem;
    font-weight: 600;
    color: var(--text);
    margin-bottom: 0.35rem;
}
.upload-hint {
    font-size: 0.8rem;
    color: var(--muted);
    line-height: 1.5;
}

.error-block {
    background: #2d0f0d;
    border: 1.5px solid var(--reject);
    border-radius: var(--radius-lg);
    padding: 1rem 1.25rem;
    font-family: var(--mono);
    font-size: 0.78rem;
    color: var(--reject);
    line-height: 1.6;
}

/* ── Hide Streamlit chrome ── */
#MainMenu { visibility: hidden; }
footer    { visibility: hidden; }
[data-testid="stHeader"] { background: transparent !important; }
[data-testid="stDecoration"] { display: none !important; }

.stTabs [data-baseweb="tab-list"] {
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    gap: 0;
}
.stTabs [data-baseweb="tab"] {
    font-family: var(--mono);
    font-size: 0.72rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.07em;
    color: var(--muted);
    padding: 0.5rem 1rem;
    border-radius: 0;
    border-bottom: 2px solid transparent;
}
.stTabs [aria-selected="true"] {
    color: var(--accent) !important;
    border-bottom-color: var(--accent) !important;
    background: transparent;
}
.stTabs [data-baseweb="tab-panel"] {
    background: var(--surface);
    border: 1px solid var(--border);
    border-top: none;
    border-radius: 0 0 var(--radius-lg) var(--radius-lg);
    padding: 0;
}
</style>
""", unsafe_allow_html=True)


# ============================================================================
# Session state initialization
# ============================================================================
def _init_state() -> None:
    defaults = {
        "session": None,
        "result": None,
        "raw_json": None,
        "decisions": [],
        "parse_error": None,
        "session_decisions": {}
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


_init_state()


# ============================================================================
# Reviewer engine — Connected securely to your live FastAPI backend
# ============================================================================
def _run_review(session_dict: dict) -> dict:
    try:
        with httpx.Client(timeout=65.0) as client:
            response = client.post(BACKEND_URL, json=session_dict)

        if response.status_code != 200:
            raise ValueError(f"FastAPI Server error ({response.status_code}): {response.text}")

        return response.json()
    except Exception as exc:
        raise ValueError(f"Failed to communicate with compliance backend: {str(exc)}")


# ============================================================================
# Central Upload Callback — Reactive synchronization across viewports
# ============================================================================
def _on_file_uploaded(uploader_key: str) -> None:
    uploaded_file = st.session_state.get(uploader_key)
    if not uploaded_file:
        return

    st.session_state.parse_error = None
    try:
        raw = json.loads(uploaded_file.read().decode("utf-8"))
        st.session_state.raw_json = raw
        st.session_state.result = _run_review(raw)
    except json.JSONDecodeError as e:
        st.session_state.parse_error = f"Invalid JSON format structure: {e}"
        st.session_state.result = None
        st.session_state.raw_json = None
    except Exception as exc:
        st.session_state.parse_error = str(exc)
        st.session_state.result = None


# ============================================================================
# HTML rendering helpers
# ============================================================================
SEVERITY_RAIL = {
    "critical": "log-rail-critical",
    "high": "log-rail-high",
    "medium": "log-rail-medium",
    "low": "log-rail-low",
}
SEVERITY_RULE_CLASS = {
    "critical": "rule-critical",
    "high": "rule-high",
    "medium": "rule-medium",
    "low": "rule-low",
}
SEVERITY_SEV_CLASS = {
    "critical": "sev-critical",
    "high": "sev-high",
    "medium": "sev-medium",
    "low": "sev-low",
}
SEVERITY_CHIP_CLASS = {
    "critical": "chip-critical",
    "high": "chip-high",
    "medium": "chip-medium",
    "low": "chip-low",
}


def _fmt_ts(ts_str: str) -> str:
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        return dt.strftime("%m-%d %H:%M:%S")
    except Exception:
        return ts_str[:19]


def _escape(s: Any) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _build_flagged_tcode_map(findings: list[dict], session_raw: dict) -> dict[str, list[dict]]:
    tcode_flags: dict[str, list[dict]] = {}
    for f in findings:
        ev = f.get("evidence", "")
        for tcode in re.findall(r'\b([A-Z][A-Z0-9/_-]{1,9})\b', ev):
            tcode_flags.setdefault(tcode, []).append(f)
        for table in re.findall(r'\b([A-Z][A-Z0-9_]{2,9})\b', ev):
            tcode_flags.setdefault(table, []).append(f)
    return tcode_flags


def _render_transaction_log(entries: list[dict], flagged: dict[str, list[dict]]) -> str:
    rows = []
    for i, e in enumerate(entries):
        tcode = e.get("tcode", "")
        flags = flagged.get(tcode, [])
        for f in (flagged.get(f"transaction_log[{i}]", []) + flagged.get("transaction_log", [])):
            if f not in flags:
                flags.append(f)
        max_sev = None
        if flags:
            sev_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
            max_sev = min(flags, key=lambda f: sev_rank.get(str(f.get("severity", "low")), 9))
            max_sev = str(max_sev.get("severity", "low"))

        rail_cls = SEVERITY_RAIL.get(max_sev, "") if max_sev else ""
        flag_html = ""
        if flags and max_sev:
            flag_cls = f"log-flag-{max_sev}" if max_sev in ("critical", "high", "medium") else "log-flag"
            rule_ids = ", ".join(set(f.get("rule_id", "") for f in flags))
            flag_html = f'<span class="log-flag {flag_cls}">⚑ {_escape(rule_ids)}</span>'

        rows.append(
            f'<div class="log-row">'
            f'  <div class="log-rail {rail_cls}"></div>'
            f'  <span class="log-ts">{_escape(_fmt_ts(str(e.get("timestamp", ""))))}</span>'
            f'  <span class="log-tcode">{_escape(tcode)}</span>'
            f'  <span class="log-desc">{_escape(e.get("description", ""))}</span>'
            f'  {flag_html}'
            f'</div>'
        )
    return '<div class="log-tape">' + "".join(rows) + "</div>"


def _render_change_log(entries: list[dict], flagged: dict[str, list[dict]]) -> str:
    if not entries:
        return '<div class="log-tape"><div class="log-row"><div class="log-rail"></div><span class="log-ts" style="color:var(--muted);font-style:italic;padding:.75rem">No change log entries</span></div></div>'
    rows = []
    for i, e in enumerate(entries):
        table = e.get("table", "")
        flags = flagged.get(table, []) + flagged.get(f"change_log[{i}]", []) + flagged.get("change_log", [])
        flags = list({id(f): f for f in flags}.values())
        max_sev = None
        if flags:
            sev_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
            max_sev = str(
                min(flags, key=lambda f: sev_rank.get(str(f.get("severity", "low")), 9)).get("severity", "low"))

        rail_cls = SEVERITY_RAIL.get(max_sev, "") if max_sev else ""
        old_v = _escape(str(e.get("old_value") or "—"))
        new_v = _escape(str(e.get("new_value") or "—"))
        flag_html = ""
        if flags and max_sev:
            rule_ids = ", ".join(set(f.get("rule_id", "") for f in flags))
            flag_cls = f"log-flag-{max_sev}" if max_sev in ("critical", "high", "medium") else "log-flag"
            flag_html = f'<span class="log-flag {flag_cls}">⚑ {_escape(rule_ids)}</span>'

        rows.append(
            f'<div class="log-row">'
            f'  <div class="log-rail {rail_cls}"></div>'
            f'  <span class="log-ts">{_escape(_fmt_ts(str(e.get("timestamp", ""))))}</span>'
            f'  <span class="log-table">{_escape(table)}</span>'
            f'  <span class="log-field">{_escape(e.get("field", ""))}</span>'
            f'  <span class="log-old">{old_v}</span>'
            f'  <span class="log-arrow">→</span>'
            f'  <span class="log-new">{new_v}</span>'
            f'  {flag_html}'
            f'</div>'
        )
    return '<div class="log-tape">' + "".join(rows) + "</div>"


def _render_system_log(entries: list[dict], flagged: dict[str, list[dict]]) -> str:
    if not entries:
        return '<div class="log-tape"><div class="log-row"><div class="log-rail"></div><span class="log-ts" style="color:var(--muted);font-style:italic;padding:.75rem">No system log entries</span></div></div>'
    rows = []
    for i, e in enumerate(entries):
        msg = e.get("message", "")
        flags = flagged.get(f"system_log[{i}]", []) + flagged.get("system_log", [])
        for f in flagged.get("R-003", []):
            if f not in flags:
                flags.append(f)
        flags = list({id(f): f for f in flags}.values())
        max_sev = None
        if flags:
            sev_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
            max_sev = str(
                min(flags, key=lambda f: sev_rank.get(str(f.get("severity", "low")), 9)).get("severity", "low"))
        rail_cls = SEVERITY_RAIL.get(max_sev, "") if max_sev else ""
        flag_html = ""
        if flags and max_sev:
            rule_ids = ", ".join(set(f.get("rule_id", "") for f in flags))
            flag_cls = f"log-flag-{max_sev}" if max_sev in ("critical", "high", "medium") else "log-flag"
            flag_html = f'<span class="log-flag {flag_cls}">⚑ {_escape(rule_ids)}</span>'

        rows.append(
            f'<div class="log-row">'
            f'  <div class="log-rail {rail_cls}"></div>'
            f'  <span class="log-ts">{_escape(_fmt_ts(str(e.get("timestamp", ""))))}</span>'
            f'  <span class="log-tcode">{_escape(e.get("type", "SM21"))}</span>'
            f'  <span class="log-desc">{_escape(msg)}</span>'
            f'  {flag_html}'
            f'</div>'
        )
    return '<div class="log-tape">' + "".join(rows) + "</div>"


def _render_os_log(entries: list[dict]) -> str:
    if not entries:
        return '<div class="log-tape"><div class="log-row"><div class="log-rail"></div><span class="log-ts" style="color:var(--muted);font-style:italic;padding:.75rem">No OS command log entries</span></div></div>'
    rows = []
    for e in entries:
        cmd = e.get("command", "")
        params = e.get("parameters") or ""
        full_cmd = f"{cmd} {params}".strip()
        rows.append(
            f'<div class="log-row">'
            f'  <div class="log-rail log-rail-critical"></div>'
            f'  <span class="log-ts">{_escape(_fmt_ts(str(e.get("timestamp", ""))))}</span>'
            f'  <span class="log-tcode" style="color:var(--reject)">SM49</span>'
            f'  <span class="log-desc" style="color:var(--reject)">{_escape(full_cmd)}</span>'
            f'  <span class="log-flag log-flag-critical">⚑ R-005</span>'
            f'</div>'
        )
    return '<div class="log-tape">' + "".join(rows) + "</div>"


def _render_verdict_banner(result: dict) -> str:
    verdict = result.get("verdict", "UNKNOWN")
    confidence = result.get("confidence", 0.0)
    findings = result.get("findings", [])
    n = len(findings)

    if verdict == "PASS":
        cls = "verdict-pass"
        icon = "✅"
        label_color = "pass"
        summary = "No compliance issues detected. Session appears aligned with the stated reason."
    elif verdict == "REJECT":
        cls = "verdict-reject"
        icon = "🚫"
        label_color = "reject"
        crit = sum(1 for f in findings if str(f.get("severity", "")) == "critical")
        summary = f"{n} finding{'s' if n != 1 else ''} detected" + (
            f" — {crit} critical" if crit else "") + ". This session must be escalated."
    else:
        cls = "verdict-nc"
        icon = "⚠️"
        label_color = "nc"
        summary = f"{n} issue{'s' if n != 1 else ''} require clarification before this session can be approved."

    conf_pct = int(confidence * 100)
    return f"""
<div class="verdict-banner {cls}">
    <div class="verdict-icon">{icon}</div>
    <div>
        <div class="verdict-label">{_escape(verdict.replace("_", " "))}</div>
        <div class="verdict-summary">{_escape(summary)}</div>
    </div>
    <div class="conf-bar-wrap">
        <div class="conf-label">AI Confidence</div>
        <div class="conf-value conf-value-{label_color}">{conf_pct}%</div>
    </div>
</div>
"""


def _render_finding_card(f: dict) -> str:
    rule_id = f.get("rule_id", "")
    severity = str(f.get("severity", "low"))
    location = f.get("location", "")
    description = f.get("description", "")
    evidence = f.get("evidence", "")

    rule_cls = SEVERITY_RULE_CLASS.get(severity, "rule-low")
    sev_cls = SEVERITY_SEV_CLASS.get(severity, "sev-low")

    return f"""
<div class="finding-card">
    <div class="finding-header">
        <span class="rule-badge {rule_cls}">{_escape(rule_id)}</span>
        <span class="sev-badge {sev_cls}">{_escape(severity.upper())}</span>
        <span class="finding-location">📍 {_escape(location)}</span>
    </div>
    <div class="finding-body">
        <div class="finding-desc">{_escape(description)}</div>
        <div class="finding-evidence">{_escape(evidence)}</div>
    </div>
</div>
"""


def _render_severity_chips(findings: list[dict]) -> str:
    from collections import Counter
    counts = Counter(str(f.get("severity", "low")) for f in findings)
    chips = ""
    for sev in ["critical", "high", "medium", "low"]:
        if counts.get(sev, 0):
            cls = SEVERITY_CHIP_CLASS.get(sev, "chip-low")
            chips += f'<span class="sev-chip {cls}">{counts[sev]} {sev}</span>'
    return f'<div class="sev-row">{chips}</div>' if chips else ""


def _render_meta_card(session_raw: dict, duration_min: float) -> str:
    start = _fmt_ts(str(session_raw.get("start_time", "")))
    end = _fmt_ts(str(session_raw.get("end_time", "")))
    dur = f"{duration_min:.0f} min" if duration_min else "—"

    rows = [
        ("ID", session_raw.get("session_id", "—")),
        ("USER", session_raw.get("firefighter_user", "—")),
        ("FFID", session_raw.get("firefighter_id", "—")),
        ("CTRL", session_raw.get("controller", "—")),
        ("SYSTEM", session_raw.get("system", "—")),
        ("CLIENT", session_raw.get("client", "—")),
        ("START", start),
        ("END", end),
        ("DURATION", dur),
        ("TICKET", session_raw.get("ticket_reference") or "—"),
    ]
    html = '<div class="meta-card">'
    for key, val in rows:
        accent = ' meta-val-accent' if key in ("ID", "TICKET", "USER") else ''
        html += f'<div class="meta-row"><span class="meta-key">{key}</span><span class="meta-val{accent}">{_escape(str(val))}</span></div>'
    html += "</div>"
    return html


def _section_header(title: str, count: int | None = None) -> str:
    count_html = f'<span class="section-count">{count}</span>' if count is not None else ""
    return f'<div class="section-header"><span class="section-title">{title}</span>{count_html}<div class="section-line"></div></div>'


# ============================================================================
# Sidebar
# ============================================================================
def _render_sidebar(result: dict | None, session_raw: dict | None) -> None:
    with st.sidebar:
        st.markdown("""
<div class="app-logo">
    <span class="logo-flame">🔥</span>
    <div>
        <div class="logo-text">FF Log Reviewer</div>
        <div class="logo-sub">SAP GRC · Emergency Access</div>
    </div>
</div>
<hr>
""", unsafe_allow_html=True)

        if session_raw:
            session_id = session_raw.get("session_id", "UNKNOWN")

            saved_decision = st.session_state.session_decisions.get(session_id)
            is_disabled = saved_decision is not None

            try:
                start = datetime.fromisoformat(str(session_raw.get("start_time", "")).replace("Z", "+00:00"))
                end = datetime.fromisoformat(str(session_raw.get("end_time", "")).replace("Z", "+00:00"))
                dur = (end - start).total_seconds() / 60
            except Exception:
                dur = 0.0

            st.markdown(_section_header("Session"), unsafe_allow_html=True)
            st.markdown(_render_meta_card(session_raw, dur), unsafe_allow_html=True)

            st.markdown(_section_header("Reason Code"), unsafe_allow_html=True)
            rc = session_raw.get("reason_code") or "(empty)"
            st.markdown(f'<div class="finding-evidence" style="margin-bottom:1rem">{_escape(rc)}</div>',
                        unsafe_allow_html=True)

            if result and result.get("findings"):
                st.markdown(_section_header("Findings", len(result["findings"])), unsafe_allow_html=True)
                st.markdown(_render_severity_chips(result["findings"]), unsafe_allow_html=True)

            st.markdown("<hr>", unsafe_allow_html=True)
            st.markdown(_section_header("Controller Decision"), unsafe_allow_html=True)
            st.caption("Override AI verdict and record your final decision.")

            notes_key = f"notes_input_{session_id}"
            controller_notes = st.text_input(
                "Review justification text:",
                key=notes_key,
                disabled=is_disabled,
                value=saved_decision["notes"] if is_disabled else ""
            )

            st.markdown('<div style="margin-top: 0.5rem;"></div>', unsafe_allow_html=True)

            if st.button("✓ PASS", key="btn_pass", use_container_width=True, disabled=is_disabled):
                _record_decision(session_id, result.get("verdict"), "PASS", controller_notes)

            if st.button("↩ SEND BACK", key="btn_nc", use_container_width=True, disabled=is_disabled):
                _record_decision(session_id, result.get("verdict"), "SEND_BACK", controller_notes)

            if st.button("✗ REJECT", key="btn_reject", use_container_width=True, disabled=is_disabled):
                _record_decision(session_id, result.get("verdict"), "REJECT", controller_notes)

            if is_disabled:
                action = saved_decision["action"]
                if action == "PASS":
                    st.success(f"💾 Saved: Mark Approved.")
                elif action == "SEND_BACK":
                    st.warning(f"💾 Saved: Clarify Scope.")
                elif action == "REJECT":
                    st.error(f"💾 Saved: Escalated Block.")

        decisions = []
        if os.path.exists(AUDIT_LOG_PATH):
            try:
                with open(AUDIT_LOG_PATH, "r", encoding="utf-8") as f:
                    decisions = json.load(f)
            except Exception:
                decisions = []

        if decisions:
            st.markdown("<hr>", unsafe_allow_html=True)
            st.markdown(_section_header("Decision Log", len(decisions)), unsafe_allow_html=True)
            for d in reversed(decisions[-6:]):
                dec_cls = {"PASS": "dec-pass", "REJECT": "dec-reject"}.get(d["decision"], "dec-nc")
                st.markdown(
                    f'<div class="decision-entry {dec_cls}"><b>{_escape(d["session_id"])}</b> → {_escape(d["decision"])}<br><span style="color:var(--muted)">{_escape(d["ts"])}</span></div>',
                    unsafe_allow_html=True,
                )


def _record_decision(session_id: str, ai_verdict: str, decision: str, notes: str) -> None:
    entry = {
        "session_id": session_id,
        "ai_verdict": ai_verdict or "",
        "decision": decision,
        "ts": datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "controller_notes": notes
    }
    st.session_state.session_decisions[session_id] = {"action": decision, "notes": notes}
    _save_decision(entry)
    st.rerun()


def _save_decision(entry: dict) -> None:
    """Persists decisions safely into a mathematically valid single-root top-level JSON array."""
    records = []
    if os.path.exists(AUDIT_LOG_PATH):
        try:
            with open(AUDIT_LOG_PATH, "r", encoding="utf-8") as f:
                records = json.load(f)
        except Exception:
            records = []

    records.append(entry)

    try:
        with open(AUDIT_LOG_PATH, "w", encoding="utf-8") as f:
            json.dump(records, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


# ============================================================================
# Main content block orchestration
# ============================================================================
def _render_main(result: dict | None, session_raw: dict | None) -> None:
    if st.session_state.get("_export_json"):
        payload = st.session_state.pop("_export_json")
        sid = (session_raw or {}).get("session_id", "session")
        st.download_button(label="⬇ Download result JSON", data=payload, file_name=f"{sid}_review.json",
                           mime="application/json", key="dl_btn")

    if st.session_state.parse_error:
        st.markdown(f'<div class="error-block">⛔ Parse error<br><br>{_escape(st.session_state.parse_error)}</div>',
                    unsafe_allow_html=True)
        st.markdown("<br>", unsafe_allow_html=True)

    if not session_raw:
        st.markdown("""
<div class="upload-hero">
    <div class="upload-icon">📂</div>
    <div class="upload-title">Upload a Firefighter Session</div>
    <div class="upload-hint">
        Drop a <code>FF-*.json</code> file exported from SAP GRC Emergency Access Management.<br>
        The AI reviewer will scan it against 10 compliance rules and return a verdict in seconds.
    </div>
</div>
""", unsafe_allow_html=True)

        uploaded = st.file_uploader(
            "Session JSON",
            type=["json"],
            label_visibility="collapsed",
            key="file_uploader",
            on_change=_on_file_uploaded,
            args=("file_uploader",)
        )
        return

    if result:
        st.markdown(_render_verdict_banner(result), unsafe_allow_html=True)

    with st.expander("↑ Upload different session", expanded=False):
        st.file_uploader(
            "Replace session",
            type=["json"],
            label_visibility="collapsed",
            key="file_uploader_replace",
            on_change=_on_file_uploaded,
            args=("file_uploader_replace",)
        )

    findings = result.get("findings", []) if result else []
    st.markdown(_section_header("Findings", len(findings)), unsafe_allow_html=True)

    if not findings:
        st.markdown(
            '<div style="color:var(--muted);font-family:var(--mono);font-size:0.8rem;padding:.5rem 0 1rem">No compliance issues detected.</div>',
            unsafe_allow_html=True)
    else:
        for f in findings:
            st.markdown(_render_finding_card(f), unsafe_allow_html=True)

    st.markdown(_section_header("Session Log Tape"), unsafe_allow_html=True)
    flagged = _build_flagged_tcode_map(findings, session_raw)

    tx_log = session_raw.get("transaction_log", [])
    ch_log = session_raw.get("change_log", [])
    sy_log = session_raw.get("system_log", []),
    os_log = session_raw.get("os_command_log", [])

    # Safe extraction driving array footprint safety rules
    tx_entries = tx_log if isinstance(tx_log, list) else []
    ch_entries = ch_log if isinstance(ch_log, list) else []
    sy_entries = sy_log[0] if isinstance(sy_log, tuple) and sy_log else (sy_log if isinstance(sy_log, list) else [])
    os_entries = os_log if isinstance(os_log, list) else []

    tab_labels = [f"Transactions ({len(tx_entries)})", f"Changes ({len(ch_entries)})", f"System ({len(sy_entries)})",
                  f"OS Commands ({len(os_entries)})"]
    tabs = st.tabs(tab_labels)

    with tabs[0]:
        if tx_entries:
            st.markdown(_render_transaction_log(tx_entries, flagged), unsafe_allow_html=True)
        else:
            st.caption("No transaction log entries.")

    with tabs[1]:
        st.markdown(_render_change_log(ch_entries, flagged), unsafe_allow_html=True)

    with tabs[2]:
        st.markdown(_render_system_log(sy_entries, flagged), unsafe_allow_html=True)

    with tabs[3]:
        st.markdown(_render_os_log(os_entries), unsafe_allow_html=True)

    if result and result.get("suggested_correction"):
        sc = result["suggested_correction"]
        st.markdown("<br>", unsafe_allow_html=True)
        st.markdown(_section_header("Suggested Correction"), unsafe_allow_html=True)
        msg = sc.get("message_to_firefighter", "")
        rewrite = sc.get("suggested_reason_rewrite")

        rewrite_html = ""
        if rewrite:
            rewrite_html = f'<div class="rewrite-label">Suggested Reason Rewrite</div><div class="rewrite-block">{_escape(rewrite)}</div>'

        st.markdown(
            f'<div class="correction-block"><div class="correction-label">Message to Firefighter</div><div class="correction-msg">{_escape(msg)}</div>{rewrite_html}</div>',
            unsafe_allow_html=True)

    st.markdown("<br>", unsafe_allow_html=True)
    with st.expander("{ } Raw session JSON", expanded=False):
        st.json(session_raw)

    if result:
        with st.expander("{ } Raw review result JSON", expanded=False):
            clean_result = {k: v for k, v in result.items() if not k.startswith("_")}
            st.json(clean_result)


# ============================================================================
# Upload handler routing
# ============================================================================
def _handle_upload(uploaded_file) -> None:
    st.session_state.parse_error = None
    try:
        raw = json.loads(uploaded_file.read().decode("utf-8"))
    except json.JSONDecodeError as e:
        st.session_state.parse_error = f"Invalid JSON format structure: {e}"
        st.session_state.session = None
        st.session_state.result = None
        st.session_state.raw_json = None
        return

    st.session_state.raw_json = raw

    try:
        result = _run_review(raw)
        st.session_state.result = result
    except ValueError as e:
        st.session_state.parse_error = str(e)
        st.session_state.result = None


def main() -> None:
    result = st.session_state.result
    session_raw = st.session_state.raw_json

    _render_sidebar(result, session_raw)
    _render_main(result, session_raw)


if __name__ == "__main__":
    main()