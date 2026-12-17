"""
Ṛta — Constraint Intelligence Platform
Deterministic checking, generation, and multi-corner management for
synthesis design constraint (SDC) files.
"""

# Preserved legacy Streamlit app (legacy/streamlit/). The engine imports below
# resolve through the root-level compat shims, so the repository root must be
# on sys.path when this app is launched from its legacy home. The app's own
# directory must also be on the path so its local `ui` package resolves
# regardless of the launch cwd (streamlit adds it when using `streamlit run`;
# AppTest / python -m do not).
import os as _os
import sys as _sys
_APP_DIR = _os.path.dirname(_os.path.abspath(__file__))
_ROOT = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
for _p in (_APP_DIR, _ROOT):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)

from typing import Dict
import difflib
import json
from dataclasses import asdict, is_dataclass
import streamlit as st
from checker import check_sdc
from generator import (
    SDCParams, ClockDef, FalsePath, MultiCyclePath,
    HalfCyclePath, CaseAnalysisEntry, DisableArc,
    PathGroup, generate_sdc
)
from corner_manager import (
    Corner, CORNER_PRESETS, validate_corner,
    corner_to_dict, corner_from_dict, corners_to_json, corners_from_json,
    corner_matrix,
)
from mmc import generate_corner_sdcs, diff_corners, check_sdc_multi, create_corner_zip
from constraint_diff import analyze_constraint_changes
import clock_relations
from rules_registry import (
    APP_VERSION, get_all_rules, get_rules_by_module,
    get_rules_by_severity, get_rule,
)
from coverage import parse_sdc_coverage
from design_context import parse_verilog, validate_design_references
from design_coverage import analyze_coverage
from constraint_interactions import analyze_interactions
from constraint_readiness import analyze_readiness

st.set_page_config(
    page_title="Ṛta | Constraint Intelligence",
    page_icon="◆",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ── Ṛta Theme ─────────────────────────────────────────────────────────────────────
from ui.components import inject_css, render_header, render_sidebar
st.session_state.setdefault("force_dark", True)
inject_css()

# ── Pro console overrides ───────────────────────────────────────────────────────
# Additive CSS layered on top of the shared theme; the engine and ui/components
# are untouched. Keeps the dark palette, tightens density and restyles the shell.
RTA_PRO_CSS = """
<style>
:root, [data-theme="dark"] {
  --rta-bg:#0b0e14; --rta-panel:#11151d; --rta-border:#222b3a;
  --rta-border-strong:#2c384c; --rta-ink:#d7dee9; --rta-ink-dim:#9aa7bd;
  --rta-muted:#8a96ac; --rta-accent:#38bdf8;
  --rta-accent-soft:rgba(56,189,248,.10);
  --rta-focus-ring:0 0 0 3px rgba(56,189,248,.25);
  --rta-radius:6px; --rta-radius-sm:4px;
}
html, body, .stApp { background:#0b0e14 !important; color:#d7dee9 !important; }
[data-testid="stHeader"] { background:transparent !important; }
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"],
[data-testid="stStatusWidget"] { display:none !important; }
.block-container { padding:.6rem 1rem 2rem !important; max-width:1500px !important; }
[data-testid="stVerticalBlock"] { gap:.5rem !important; }

/* header */
.sdc-header { padding:6px 0 8px !important; border-bottom:1px solid #222b3a !important; background:transparent !important; }
.sdc-header h1 { font-size:21px !important; letter-spacing:.2px; }
.sdc-brand .rta-eyebrow { font-size:10.5px !important; letter-spacing:.14em !important; color:#8a96ac !important; }
.sdc-version-badge { font-size:10px !important; padding:1px 6px !important; }
.sdc-tagline { font-size:12px !important; color:#8a96ac !important; margin-top:2px !important; }
.sdc-nav a { font-size:11.5px !important; padding:3px 8px !important; }

/* tabs: compact, wrap, grouped feel */
.stTabs [role="tablist"] {
  gap:2px !important; padding:4px 4px !important; flex-wrap:wrap !important;
  overflow:visible !important; background:#0e1219 !important;
  border:1px solid #222b3a !important; border-radius:6px !important;
}
.stTabs [data-testid="stTab"] {
  height:auto !important; min-height:0 !important; padding:3px 8px !important; font-size:11.5px !important;
  line-height:1.2 !important; border-radius:4px !important; border:1px solid transparent !important; color:#9aa7bd !important;
  cursor:pointer !important;
}
.stTabs [data-testid="stTab"] p { margin:0 !important; }
.stTabs [data-testid="stTab"]:hover { background:#141a25 !important; color:#d7dee9 !important; }
.stTabs [data-testid="stTab"][aria-selected="true"] {
  background:#0a1c26 !important; border-color:#173a4d !important;
  box-shadow:inset 0 -2px 0 #38bdf8 !important; color:#e6f4fb !important;
}
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] { display:none !important; }
/* Streamlit's selection indicator defaults to the theme's red and covers the
   bottom half of the active tab, making it look red-and-black. The active tab
   already has a border and high-contrast text, so hide the indicator. */
.stTabs .react-aria-SelectionIndicator { display:none !important; }
/* The hero button row starts 8px above the bottom of the lede text box on the
   Home page, so the caption column collides with the last lede line. */
[data-testid="stHorizontalBlock"]:has([data-testid="stCaptionContainer"]) { margin-top:10px !important; }
/* ...and the two hero CTAs render at different heights (32px vs 44px).
   Normalize the pair so they line up. */
[data-testid="stHorizontalBlock"]:has([data-testid="stCaptionContainer"]) [data-testid="stColumn"] button {
  min-height:44px !important; padding:10px 22px !important; width:100% !important;
}

/* inputs */
[data-testid="stTextArea"] textarea, [data-testid="stTextInput"] input,
.stTextArea textarea, .stTextInput input {
  background:#080b10 !important; border:1px solid #2c384c !important;
  color:#d7dee9 !important; border-radius:4px !important;
  font-family:"Cascadia Mono",Consolas,monospace !important; font-size:12px !important;
}
[data-testid="stTextArea"] textarea:focus, [data-testid="stTextInput"] input:focus { border-color:#38bdf8 !important; box-shadow:none !important; }
.stSelectbox [data-baseweb="select"] > div, .stMultiSelect [data-baseweb="select"] > div,
.stNumberInput [data-baseweb="input"] { background:#080b10 !important; border-color:#2c384c !important; color:#d7dee9 !important; }

/* buttons */
.stButton > button, .stDownloadButton > button, .stFormSubmitButton > button,
button[data-testid^="stBaseButton"] {
  border:1px solid #2c384c !important;
  border-radius:4px !important; font-size:12px !important; padding:4px 10px !important;
  min-height:30px !important; transition:border-color .12s ease, background .12s ease;
}
.stButton > button, .stDownloadButton > button, .stFormSubmitButton > button { background:#141a25 !important; color:#d7dee9 !important; }
/* Streamlit pins the base buttons' paint in a cascade layer, so their own
   light surface wins. Keep their default dark text readable instead of
   forcing light text onto it. */
button[data-testid^="stBaseButton"] { color:#0b1220 !important; }
.stButton > button:hover, .stDownloadButton > button:hover { border-color:#38bdf8 !important; color:#fff !important; }
.stButton > button[kind="primary"], .stFormSubmitButton > button {
  background:#0a2a3a !important; border-color:#1d5a78 !important; color:#bfeaff !important;
}
.stButton > button[kind="primary"]:hover { background:#0d3549 !important; }

/* containers */
[data-testid="stExpander"] { border:1px solid #222b3a !important; border-radius:5px !important; background:#0e1219 !important; box-shadow:none !important; }
[data-testid="stExpander"] summary { font-size:12px !important; background:#0e1219 !important; }
[data-testid="stExpander"] summary, [data-testid="stExpander"] summary *,
[data-testid="stExpander"] summary [data-testid="stMarkdownContainer"] p { color:#d7dee9 !important; }
[data-testid="stMetric"] { background:#11151d !important; border:1px solid #222b3a !important; border-radius:6px !important; padding:6px 10px !important; box-shadow:none !important; }
[data-testid="stMetricValue"], [data-testid="stMetricValue"] * { font-family:"Cascadia Mono",Consolas,monospace !important; font-size:18px !important; color:#e6edf6 !important; }
[data-testid="stMetricLabel"] { font-size:10px !important; text-transform:uppercase; letter-spacing:.08em; color:#8a96ac !important; }
[data-testid="stAlert"], [data-testid="stAlertContainer"], [data-testid^="stAlertContent"] { background:#101822 !important; border:1px solid #222b3a !important; }
[data-testid="stAlert"] *, [data-testid="stAlertContainer"] * { color:#d7dee9 !important; }[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] *, .stCaption, small { color:#aeb9cb !important; }
[data-testid="stFileUploader"] section { background:#0c1017 !important; border:1px dashed #2c384c !important; border-radius:5px !important; }
[data-testid="stSidebar"] { background:#0e1219 !important; border-right:1px solid #222b3a !important; }
/* The shared theme pins the sidebar to 236px. When Streamlit collapses it, the
   element is only translated off-screen but still reserves layout width, which
   pushes the whole main column right. Cancel that width only while collapsed. */
[data-testid="stSidebar"][data-collapsed="true"] { margin-left: -236px !important; }
[data-testid="stSidebar"] .stButton > button { text-align:left !important; justify-content:flex-start !important; }
/* File uploader keeps Streamlit's light defaults unless overridden explicitly. */
[data-testid="stFileUploaderDropzone"] { background:#0c1017 !important; border:1px dashed #2c384c !important; border-radius:5px !important; }
[data-testid="stFileUploaderDropzone"] button { background:#141a25 !important; border:1px solid #2c384c !important; }
[data-testid="stFileUploaderDropzone"] button * { color:#d7dee9 !important; }
[data-testid="stFileUploaderDropzoneInstructions"] span { color:#8a96ac !important; }

/* tables + code */
[data-testid="stTable"] { border:1px solid #222b3a !important; border-radius:5px; overflow:hidden; }
[data-testid="stTable"] th { background:#0e1219 !important; color:#8a96ac !important; font-size:10px !important; text-transform:uppercase; letter-spacing:.08em; }
[data-testid="stTable"] td { color:#d7dee9 !important; font-family:"Cascadia Mono",Consolas,monospace; font-size:12px !important; }
[data-testid="stTable"] tr:hover td { background:#141b26 !important; }
code { font-family:"Cascadia Mono",Consolas,monospace !important; font-size:11.5px !important; }
pre { background:#080b10 !important; border:1px solid #222b3a !important; border-radius:5px !important; }

/* Narrow screens: Streamlit stacks columns itself; tighten the shell so the
   tab bar and metrics stay usable on a laptop half-screen or tablet. */
@media (max-width: 900px) {
  [data-testid="stMainBlockContainer"] { padding-left:10px !important; padding-right:10px !important; }
  .stTabs [data-testid="stTab"] { font-size:10.5px !important; padding:2px 6px !important; }
  .sdc-header h1 { font-size:18px !important; }
  [data-testid="stMetricValue"], [data-testid="stMetricValue"] * { font-size:15px !important; }
  .stButton > button, [data-testid^="stBaseButton"] { width:100% !important; }
}

/* custom Ṛta cards inherit the dark palette */
.metric-card, .issue-card, .home-card { border-radius:5px !important; }
.status-banner { border-radius:5px !important; }
.stAlert { border-radius:5px !important; }
hr { background:#222b3a !important; }
::-webkit-scrollbar-track { background:#0b0e14; }
::-webkit-scrollbar-thumb { background:#2c384c; }
::-webkit-scrollbar-thumb:hover { background:#3b4a63; }
</style>
"""
st.markdown(RTA_PRO_CSS, unsafe_allow_html=True)

# ── Sidebar ───────────────────────────────────────────────────────────────────────
render_sidebar()

# ── Netlist (optional) — shared helper for Checker / Coverage / Clock tabs ──────
# Block-level scope: a single flat RTL or gate-level Verilog module. Full-chip
# (hierarchical, multi-module) resolution is a planned follow-up on top of this
# same DesignContext model — see design_context.py docstring.
def _netlist_upload_widget(key_prefix: str):
    """Optional RTL or gate-level Verilog upload for design-aware cross-checks.

    Returns a parsed DesignContext, or None if nothing was uploaded/pasted.
    Purely additive — every tab's existing SDC-only flow is unchanged when
    this returns None.
    """
    with st.expander("🧬 Netlist (optional) — cross-check against your real design", expanded=False):
        st.caption(
            "Upload an RTL or gate-level (post-synthesis) Verilog file — block-level "
            "(single flat module). Ṛta will resolve every get_ports/get_pins/get_cells "
            "target against the real design and flag ports with no delay constraint. "
            "Best-effort structural read — not a full Verilog elaborator."
        )
        nl_uploaded = st.file_uploader(
            "Upload .v (RTL or gate-level)", type=["v", "vh"], key=f"{key_prefix}_netlist_upload"
        )
        nl_pasted = st.text_area(
            "Or paste Verilog here", height=100, key=f"{key_prefix}_netlist_paste",
            placeholder="module my_block (input clk, input rst_n, ... );\n...\nendmodule",
        )
        nl_text = None
        if nl_uploaded:
            nl_text = nl_uploaded.read().decode("utf-8", errors="replace")
        elif nl_pasted.strip():
            nl_text = nl_pasted

        if not nl_text:
            return None

        outcome = parse_verilog(nl_text)
        ctx = outcome.context
        if outcome.warnings:
            for w in outcome.warnings:
                st.warning(f"⚠️ {w}")
        if outcome.errors:
            for e in outcome.errors:
                st.error(f"❌ {e}")
        if not ctx or not ctx.top_module:
            st.error("Could not parse a module from this file — netlist cross-checks skipped.")
            return None

        st.success(
            f"Parsed module `{ctx.top_module}` — "
            f"{len(ctx.ports)} ports, {len(ctx.instances)} instances."
        )
        return ctx


def _jsonable(obj):
    """Convert engine result objects to JSON-safe structures (dataclasses → dicts)."""
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, (list, tuple)):
        return [_jsonable(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if is_dataclass(obj):
        return _jsonable(asdict(obj))
    return str(obj)


def _render_netlist_cross_checks(findings, ctx):
    """Render the design-aware reference-resolution section (SDC-055/056/057/059).

    Called only when a netlist/DesignContext was supplied.
    """
    st.divider()
    st.subheader(f"🧬 Netlist Cross-Checks ({len(findings)})")
    errors = [f for f in findings if f.sev == "error"]
    warnings = [f for f in findings if f.sev == "warning"]

    ncols = st.columns(3)
    ncols[0].metric("Ports in netlist", len(ctx.ports))
    ncols[1].metric("❌ Errors", len(errors))
    ncols[2].metric("⚠️ Warnings", len(warnings))

    if not findings:
        st.success("✅ Every SDC target resolved against a real object in the netlist.")
    else:
        for f in findings:
            icon = {"error": "🔴", "warning": "🟡", "info": "🔵"}.get(f.sev, "⚪")
            with st.expander(f"{icon} `{f.code}` — {f.msg[:90]}{'…' if len(f.msg) > 90 else ''}"):
                badge_cls = {"error": "err-badge", "warning": "warn-badge", "info": "info-badge"}.get(f.sev, "info-badge")
                st.markdown(f'<span class="{badge_cls}">{f.sev.title()}</span>', unsafe_allow_html=True)
                st.write(f.msg)
                if f.line:
                    st.caption(f"Line {f.line}")


# ── Session State ───────────────────────────────────────────────────────────────
if "corners" not in st.session_state:
    st.session_state.corners = []
if "generated_sdcs" not in st.session_state:
    st.session_state.generated_sdcs = {}
if "editing_corner_idx" not in st.session_state:
    st.session_state.editing_corner_idx = None
if "analyzer_result" not in st.session_state:
    st.session_state.analyzer_result = None
if "app_view" not in st.session_state:
    st.session_state.app_view = "home"

# ── Header ────────────────────────────────────────────────────────────────────────
render_header()

# ── Back navigation (visible even with the sidebar collapsed) ────────────────
if st.session_state.app_view != "home":
    if st.button("← Back to Home", key="back_home", use_container_width=False):
        st.session_state.app_view = "home"
        st.rerun()

# ── View switcher ───────────────────────────────────────────────────────────────
if st.session_state.app_view == "home":
    from ui.view_home import render as render_home
    render_home()
    st.stop()
if st.session_state.app_view == "test_drive":
    from ui.tab_test_drive import render as render_test_drive
    render_test_drive()
    st.stop()
elif st.session_state.app_view == "feedback":
    from ui.feedback import render_dashboard
    render_dashboard()
    st.stop()

# ── Feature Tabs ────────────────────────────────────────────────────────────────
# Allow catalog cards to jump to a specific tab: apply the pending tab
# selection, then render the tabs with a key so Streamlit honors it.
# st.tabs' widget state is the selected tab LABEL, so map the catalog's numeric
# index to its label before assigning it.
_TAB_LABELS = [
    "🛡 Checker",
    "⚙️ Generator",
    "📝 Linter",
    "🔄 Converter",
    "🔲 Corner Mgr",
    "📦 MMC SDC",
    "🔍 Diff",
    "🕐 Clock",
    "📊 Coverage",
    "🔗 Interactions",
    "✅ Readiness",
    "📋 Rules",
    "💰 Budget",
    "📈 Benchmarks",
]
if "_jump_tab" in st.session_state:
    _jump = st.session_state.pop("_jump_tab")
    st.session_state["feature_tabs"] = (
        _TAB_LABELS[_jump] if isinstance(_jump, int) and 0 <= _jump < len(_TAB_LABELS) else _jump
    )

tab_checker, tab_generator, tab_linter, tab_converter, tab_mmc_mgr, tab_mmc_gen, tab_analyzer, tab_clock_rel, tab_coverage, tab_interactions, tab_readiness, tab_rules_ref, tab_budget, tab_benchmarks = st.tabs(
    _TAB_LABELS,
    key="feature_tabs",
    on_change="rerun",
)


# ════════════════════════════════════════════════════════════════════════════
# CHECKER TAB
# ════════════════════════════════════════════════════════════════════════════
with tab_checker:
    st.subheader("Checker")
    st.caption("Deterministic constraint validation — upload your .sdc file or paste the content below.")

    col_up, col_paste = st.columns([1, 2])

    with col_up:
        uploaded = st.file_uploader("Upload .sdc / .tcl / .txt", type=["sdc", "tcl", "txt"])

    with col_paste:
        pasted = st.text_area(
            "Or paste SDC text here",
            height=160,
            placeholder=(
                "set sdc_version 2.2\n"
                "set_units -time ns -capacitance pF\n"
                "create_clock -name clk_core -period 5.0 [get_ports clk]\n"
                "set_clock_uncertainty -setup 0.15 [get_clocks clk_core]\n"
                "..."
            ),
        )

    sdc_text = None
    filename = "pasted.sdc"

    if uploaded:
        sdc_text = uploaded.read().decode("utf-8", errors="replace")
        filename = uploaded.name
    elif pasted.strip():
        sdc_text = pasted

    checker_netlist = _netlist_upload_widget("checker")

    if sdc_text:
        if st.button("▶ Run Check", type="primary", use_container_width=True, key="run_check"):
            # ── Custom Rules upload ───────────────────────────────────────────────
            custom_rule_results = []
            cr_uploaded = st.file_uploader("📋 Custom Rules YAML (optional)", type=["yaml", "yml"],
                                           key="cr_checker_upload",
                                           help="Upload a custom rules YAML file to run alongside the built-in checker")
            if cr_uploaded:
                try:
                    import yaml
                    cr_data = cr_uploaded.read().decode("utf-8")
                    from custom_rules import load_ruleset, apply_rules
                    import tempfile, os
                    tmp = os.path.join(tempfile.gettempdir(), cr_uploaded.name)
                    with open(tmp, "w", encoding="utf-8") as f:
                        f.write(cr_data)
                    rs = load_ruleset(tmp)
                    custom_rule_results = apply_rules(sdc_text, rs)
                except Exception as cr_err:
                    st.warning(f"Custom rules not loaded: {cr_err}")

            result = check_sdc(sdc_text)
            errors   = result.errors
            warnings = result.warnings

            # ── Summary cards ────────────────────────────────────────────────────
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("❌ Errors",   len(errors))
            c2.metric("⚠️ Warnings", len(warnings))
            c3.metric("ℹ️ Info tips", len(result.info))
            c4.metric("🕐 Clocks",   result.stats.get("Clocks", 0))

            # ── Download the full analysis result ────────────────────────────────
            st.download_button(
                "⬇️ Download analysis JSON",
                data=json.dumps({
                    "filename": filename,
                    "check": _jsonable(result),
                    "custom_rules": [
                        {"id": r.rule.id, "name": r.rule.name,
                         "severity": r.rule.severity, "passed": r.passed,
                         "msg": r.msg}
                        for r in custom_rule_results
                    ] if custom_rule_results else [],
                }, indent=2, ensure_ascii=False),
                file_name="analysis_result.json",
                mime="application/json",
                use_container_width=True,
                key="checker_dl",
            )

            # ── Verdict ──────────────────────────────────────────────────────────
            if errors:
                st.error(f"**{len(errors)} error{'s' if len(errors)!=1 else ''} must be fixed** before synthesis will work correctly.")
            elif warnings:
                st.warning(f"No errors, but **{len(warnings)} warning{'s' if len(warnings)!=1 else ''}** need review.")
            else:
                st.success("✅ SDC looks clean — no errors or warnings found.")

            # ── Issues ───────────────────────────────────────────────────────────
            if result.issues:
                st.subheader(f"Issues ({len(result.issues)}) — {filename}")
                for issue in result.issues:
                    icon = "🔴" if issue.sev == "error" else "🟡"
                    label = "Error" if issue.sev == "error" else "Warning"
                    with st.expander(f"{icon} `{issue.code}` — {issue.msg[:80]}{'…' if len(issue.msg)>80 else ''}"):
                        badge_cls = "err-badge" if issue.sev == "error" else "warn-badge"
                        st.markdown(f'<span class="{badge_cls}">{label}</span>', unsafe_allow_html=True)
                    st.write(issue.msg)

        # ── Info ─────────────────────────────────────────────────────────────
            if result.info:
                st.subheader(f"Best practice suggestions ({len(result.info)})")
                for item in result.info:
                    with st.expander(f"ℹ️ `{item.code}` — {item.msg[:80]}{'…' if len(item.msg)>80 else ''}"):
                        st.markdown(f'<span class="info-badge">Info</span>', unsafe_allow_html=True)
                        st.write(item.msg)

            # ── Stats ─────────────────────────────────────────────────────────────
            with st.expander("📊 SDC contents summary"):
                cols = st.columns(4)
                for i, (k, v) in enumerate(result.stats.items()):
                    cols[i % 4].metric(k, v)

            # ── Netlist Cross-Checks (only if a netlist was supplied) ──────────────
            if checker_netlist is not None:
                net_findings = validate_design_references(sdc_text, checker_netlist)
                _render_netlist_cross_checks(net_findings, checker_netlist)

            # ── Custom Rules Results ───────────────────────────────────────────
            if custom_rule_results:
                st.divider()
            with st.expander("📋 **Custom Rules Results**", expanded=True):
                passed = sum(1 for r in custom_rule_results if r.passed)
                failed = sum(1 for r in custom_rule_results if not r.passed)
                st.caption(f"{passed} passed, {failed} failed out of {len(custom_rule_results)} custom rules")
                for r in custom_rule_results:
                    icon = "✅" if r.passed else "❌"
                    sev = {"error": "🔴", "warning": "🟡", "info": "ℹ️"}.get(r.rule.severity, "")
                    with st.expander(f"{icon} `{r.rule.id}` — {r.msg[:100]}"):
                        st.markdown(f"**Rule:** {r.rule.name}")
                        st.markdown(f"**Severity:** {sev} {r.rule.severity}")
                        st.markdown(f"**Description:** {r.rule.description}")
                        st.markdown(f"**Status:** {'✅ Passed' if r.passed else '❌ Failed'}")
                        if not r.passed:
                            st.warning(r.msg)

        # ── Rule Reference ────────────────────────────────────────────────────
        st.divider()
        with st.expander("📋 **Rule Reference** — All Checker Codes", expanded=False):
            st.caption(f"{len(get_all_rules())} rules across 4 modules · Search by code, name, or keyword")
            _ref_search = st.text_input(
                "Search rules",
                placeholder="SDC-060, clock, derate, multicycle...",
                key="rule_ref_search",
            )
            _all_rules = get_all_rules()
            if _ref_search:
                _q = _ref_search.lower()
                _all_rules = [r for r in _all_rules if _q in r.code.lower() or _q in r.short_name.lower() or _q in r.description.lower() or _q in r.why_matters.lower()]

            _mod_filter = st.radio(
                "Filter by module",
                ["All", "checker", "design_context", "design_coverage", "constraint_interactions", "mmc", "clock_relations", "constraint_diff"],
                horizontal=True, key="rule_ref_mod",
            )
            if _mod_filter != "All":
                _all_rules = [r for r in _all_rules if r.module == _mod_filter]

            st.caption(f"Showing **{len(_all_rules)}** rules")
            for _rule in _all_rules:
                _sev_icon = {"error": "🔴", "warning": "🟡", "info": "🔵", "fatal": "💀"}.get(_rule.severity, "⚪")
                _label = f"{_sev_icon} **{_rule.code}** — {_rule.short_name}"
                with st.expander(_label):
                    c1, c2 = st.columns([1, 1])
                    with c1:
                        st.markdown(f"**Severity:** {_rule.severity}")
                        st.markdown(f"**Module:** {_rule.module}")
                        st.markdown(f"**Added in:** v{_rule.added_version}")
                    with c2:
                        st.markdown(f"**What it detects:** {_rule.description}")
                    st.markdown(f"**Why it matters:** {_rule.why_matters}")
                    st.markdown(f"**How to fix:** {_rule.fix}")
                    if _rule.reference_url:
                        st.markdown(f"📚 **Reference:** [{_rule.reference_url}]({_rule.reference_url})")
    else:
        st.info("Upload a file or paste SDC text above to start checking.")


# ════════════════════════════════════════════════════════════════════════════
# GENERATOR TAB
# ════════════════════════════════════════════════════════════════════════════
with tab_generator:
    st.subheader("Generator")
    st.caption("Compose a signoff-ready SDC file from a structured, deterministic spec.")

    left, right = st.columns([1, 1], gap="large")

    with left:

        # ── Header ───────────────────────────────────────────────────────────
        with st.expander("📄 File header", expanded=True):
            g_design  = st.text_input("Design name", value="MY_DESIGN")
            g_sdc_ver = st.selectbox("SDC version", ["2.2", "2.1", "2.0", "1.9"], index=0)
            g_units   = st.checkbox("Add set_units", value=True)
            if g_units:
                uc1, uc2, uc3 = st.columns(3)
                g_time_u = uc1.selectbox("Time", ["ns", "ps"], index=0, key="tu")
                g_cap_u  = uc2.selectbox("Cap",  ["pF", "fF"], index=0, key="cu")
                g_res_u  = uc3.selectbox("Res",  ["kOhm", "Ohm"], index=0, key="ru")
            else:
                g_time_u, g_cap_u, g_res_u = "ns", "pF", "kOhm"

        # ── Clocks ───────────────────────────────────────────────────────────
        with st.expander("🕐 Clock definitions", expanded=True):
            n_clocks = st.number_input("Number of clocks", min_value=1, max_value=8, value=1, step=1)
            g_clocks = []
            for i in range(int(n_clocks)):
                st.markdown(f"**Clock {i+1}**")
                cc1, cc2, cc3 = st.columns([1, 1, 1])
                clk_name = cc1.text_input("Name", value=f"clk_{'core' if i==0 else f'div{i}'}", key=f"cn{i}")
                clk_type = cc2.selectbox("Type", ["primary", "generated", "virtual"], key=f"ct{i}")
                clk_unc  = cc3.number_input("Uncertainty (ns)", value=0.15, step=0.01, format="%.3f", key=f"cu2{i}")

                if clk_type == "primary":
                    p1, p2, p3 = st.columns(3)
                    clk_port = p1.text_input("Port", value="clk" if i==0 else f"clk{i}", key=f"cp{i}")
                    clk_per  = p2.number_input("Period (ns)", value=5.0 if i==0 else 10.0, step=0.1, format="%.3f", key=f"cper{i}")
                    clk_dc   = p3.number_input("Duty cycle %", value=50.0, step=1.0, format="%.1f", key=f"cdc{i}")
                    g_clocks.append(ClockDef(
                        name=clk_name, clk_type="primary", port=clk_port,
                        period=clk_per, uncertainty=clk_unc,
                        duty_cycle=clk_dc if clk_dc != 50.0 else None,
                    ))

                elif clk_type == "virtual":
                    vp = st.number_input("Period (ns)", value=10.0, step=0.1, format="%.3f", key=f"vper{i}")
                    g_clocks.append(ClockDef(
                        name=clk_name, clk_type="virtual", period=vp, uncertainty=clk_unc,
                    ))

                else:  # generated
                    g1, g2, g3 = st.columns(3)
                    gen_port   = g1.text_input("Output port", value=f"clk_gen{i}", key=f"gp{i}")
                    gen_master = g2.text_input("-source (master port)", value="clk", key=f"gm{i}")
                    gen_div    = g3.number_input("-divide_by", value=2, min_value=1, step=1, key=f"gd{i}")
                    g4, g5, g6 = st.columns(3)
                    gen_mul    = g4.number_input("-multiply_by (0=off)", value=0, min_value=0, step=1, key=f"gmu{i}")
                    gen_dc2    = g5.number_input("Duty cycle % (0=off)", value=0.0, step=1.0, key=f"gdc{i}")
                    gen_shift  = g6.text_input("-edge_shift list", value="", placeholder="0 0 0", key=f"ges{i}")
                    gf1, gf2, gf3, gf4 = st.columns(4)
                    gen_inv    = gf1.checkbox("-invert",      key=f"gi{i}")
                    gen_preinv = gf2.checkbox("-preinvert",   key=f"gpi{i}")
                    gen_comb   = gf3.checkbox("-combinational", key=f"gc{i}")
                    gen_add    = gf4.checkbox("-add",         key=f"ga{i}")
                    g_clocks.append(ClockDef(
                        name=clk_name, clk_type="generated",
                        port=gen_port, master_port=gen_master,
                        divide_by=gen_div,
                        multiply_by=gen_mul if gen_mul > 0 else None,
                        uncertainty=clk_unc,
                        duty_cycle=gen_dc2 if gen_dc2 > 0 else None,
                        edge_shift=gen_shift,
                        invert=gen_inv, preinvert=gen_preinv,
                        combinational=gen_comb, add_flag=gen_add,
                    ))
                st.divider()

            # Clock attributes
            st.markdown("**Clock attributes**")
            a1, a2 = st.columns(2)
            g_add_lat  = a1.checkbox("Clock latency")
            g_lat_val  = a1.number_input("Latency (ns)", value=0.5, step=0.1, format="%.2f") if g_add_lat else 0.5
            g_add_prop = a2.checkbox("set_propagated_clock")
            b1, b2 = st.columns(2)
            g_add_trans = b1.checkbox("Clock transition")
            g_trans_val = b1.number_input("Transition (ns)", value=0.1, step=0.01, format="%.3f") if g_add_trans else 0.1
            g_add_jitter = b2.checkbox("Clock jitter -cycle")
            g_jitter_val = b2.number_input("Jitter (ns)", value=0.05, step=0.01, format="%.3f") if g_add_jitter else 0.05
            g_add_gate = st.checkbox("Clock gating check")
            if g_add_gate:
                gc1, gc2 = st.columns(2)
                g_gate_setup = gc1.number_input("Setup (ns)", value=0.5, step=0.1, format="%.2f")
                g_gate_hold  = gc2.number_input("Hold (ns)",  value=0.2, step=0.1, format="%.2f")
            else:
                g_gate_setup, g_gate_hold = 0.5, 0.2

        # ── I/O constraints ──────────────────────────────────────────────────
        with st.expander("🔌 I/O constraints", expanded=True):
            io1, io2 = st.columns(2)
            g_in_max  = io1.number_input("Input delay -max (ns)",  value=1.2, step=0.1, format="%.2f")
            g_in_min  = io2.number_input("Input delay -min (ns)",  value=0.4, step=0.1, format="%.2f")
            g_out_max = io1.number_input("Output delay -max (ns)", value=1.5, step=0.1, format="%.2f")
            g_out_min = io2.number_input("Output delay -min (ns)", value=0.5, step=0.1, format="%.2f")
            d1, d2 = st.columns(2)
            g_add_drive = d1.checkbox("set_driving_cell", value=True)
            g_add_intrans = d2.checkbox("set_input_transition (alternative to driving_cell)")
            if g_add_drive and not g_add_intrans:
                g_drive_cell = st.text_input("Cell name", value="BUF_X4")
            else:
                g_drive_cell = "BUF_X4"
            if g_add_intrans and not g_add_drive:
                g_intrans_val = st.number_input("Transition (ns)", value=0.1, step=0.01, format="%.3f")
            else:
                g_intrans_val = 0.1
            g_add_load = st.checkbox("set_load", value=True)
            g_load_val = st.number_input("Load (pF)", value=0.05, step=0.01, format="%.3f") if g_add_load else 0.05

        # ── Design rules ─────────────────────────────────────────────────────
        with st.expander("📐 Design rule constraints", expanded=True):
            dr1, dr2, dr3 = st.columns(3)
            g_max_fo   = dr1.number_input("Max fanout",        value=20,   step=1)
            g_max_tr   = dr2.number_input("Max transition (ns)", value=0.2, step=0.01, format="%.3f")
            g_max_cap  = dr3.number_input("Max cap (pF)",       value=0.1,  step=0.01, format="%.3f")
            dr4, dr5 = st.columns(2)
            g_min_cap_en = dr4.checkbox("Min cap constraint")
            g_min_cap    = dr4.number_input("Min cap (pF)", value=0.01, step=0.001, format="%.4f") if g_min_cap_en else None
            g_max_area_en = dr5.checkbox("Max area constraint")
            g_max_area    = dr5.number_input("Max area", value=0.0, step=1.0, format="%.1f") if g_max_area_en else None

        # ── Operating conditions ─────────────────────────────────────────────
        with st.expander("🌡 Operating conditions"):
            g_add_oper = st.checkbox("Add set_operating_conditions")
            g_oper_name = st.text_input("Corner name (e.g. WORST, BEST, TYP)", value="WORST") if g_add_oper else "WORST"

        # ── Timing derate ─────────────────────────────────────────────────────
        with st.expander("📉 Timing derate — AOCV"):
            st.info("-late raises setup barrier · -early lowers hold barrier")
            g_add_derate = st.checkbox("Add set_timing_derate")
            if g_add_derate:
                d1, d2, d3, d4 = st.columns(4)
                g_dc_late  = d1.number_input("-late cell",   value=0.92, step=0.01, format="%.3f")
                g_dc_early = d2.number_input("-early cell",  value=1.08, step=0.01, format="%.3f")
                g_dn_late  = d3.number_input("-late net",    value=1.0,  step=0.01, format="%.3f")
                g_dn_early = d4.number_input("-early net",   value=1.0,  step=0.01, format="%.3f")
            else:
                g_dc_late, g_dc_early, g_dn_late, g_dn_early = 0.92, 1.08, 1.0, 1.0

        # ── Ideal networks & DFT ─────────────────────────────────────────────
        with st.expander("🧪 Ideal networks & DFT"):
            dft1, dft2 = st.columns(2)
            g_add_rst  = dft1.checkbox("Reset — ideal + false path", value=True)
            g_rst_port = dft1.text_input("Reset port", value="rst_n") if g_add_rst else "rst_n"
            g_add_scan = dft2.checkbox("Scan enable — case analysis + ideal")
            g_scan_port = dft2.text_input("Scan port", value="scan_en") if g_add_scan else "scan_en"

            g_add_pulse = st.checkbox("Min pulse width")
            g_pulse_val = st.number_input("Pulse (ns)", value=0.5, step=0.1, format="%.2f") if g_add_pulse else 0.5

            st.markdown("**set_case_analysis entries**")
            n_ca = st.number_input("Number of entries", min_value=0, max_value=10, value=0, step=1, key="nca")
            g_case_entries = []
            for i in range(int(n_ca)):
                ca1, ca2, ca3 = st.columns(3)
                ca_tgt  = ca1.text_input("Port/pin", key=f"cat{i}", placeholder="scan_en")
                ca_val  = ca2.selectbox("Value", ["0","1","rising","falling"], key=f"cav{i}")
                ca_type = ca3.selectbox("Type", ["port","pin"], key=f"catp{i}")
                if ca_tgt:
                    g_case_entries.append(CaseAnalysisEntry(target=ca_tgt, value=ca_val, obj_type=ca_type))

        # ── Disable timing arcs ──────────────────────────────────────────────
        with st.expander("🚫 Disable timing arcs"):
            st.warning("Only disable arcs that are physically non-functional. Always specify -from and -to pins.")
            n_da = st.number_input("Number of arcs", min_value=0, max_value=10, value=0, step=1, key="nda")
            g_disable_arcs = []
            for i in range(int(n_da)):
                da1, da2, da3 = st.columns(3)
                da_cell = da1.text_input("Cell", key=f"dac{i}", placeholder="U_MUX")
                da_from = da2.text_input("-from pin", key=f"daf{i}", placeholder="S0")
                da_to   = da3.text_input("-to pin",   key=f"dat{i}", placeholder="Z")
                if da_cell and da_from and da_to:
                    g_disable_arcs.append(DisableArc(cell=da_cell, from_pin=da_from, to_pin=da_to))

        # ── Timing exceptions ────────────────────────────────────────────────
        with st.expander("⏱ Timing exceptions"):
            st.markdown("**False paths**")
            n_fp = st.number_input("Number of false paths", min_value=0, max_value=20, value=0, step=1, key="nfp")
            g_false_paths = []
            for i in range(int(n_fp)):
                fp1, fp2 = st.columns(2)
                fp_from = fp1.text_input("From", key=f"fpf{i}", placeholder="rst_n")
                fp_to   = fp2.text_input("To",   key=f"fpt{i}", placeholder="FF_OUT/D")
                if fp_from and fp_to:
                    g_false_paths.append(FalsePath(from_obj=fp_from, to_obj=fp_to))

            st.markdown("**Multicycle paths** (-hold auto-added)")
            n_mc = st.number_input("Number of multicycle paths", min_value=0, max_value=20, value=0, step=1, key="nmc")
            g_mc_paths = []
            for i in range(int(n_mc)):
                mc1, mc2, mc3 = st.columns(3)
                mc_from   = mc1.text_input("From cell", key=f"mcf{i}", placeholder="U_REG_A")
                mc_to     = mc2.text_input("To cell",   key=f"mct{i}", placeholder="U_REG_B")
                mc_cycles = mc3.number_input("Cycles", value=2, min_value=2, step=1, key=f"mcc{i}")
                if mc_from and mc_to:
                    g_mc_paths.append(MultiCyclePath(from_cell=mc_from, to_cell=mc_to, cycles=mc_cycles))

            st.markdown("**Half-cycle paths** (rise↔fall, budget = period/2)")
            st.info("Requires paired -hold 0 — generated automatically.")
            n_hp = st.number_input("Number of half-cycle paths", min_value=0, max_value=8, value=0, step=1, key="nhp")
            g_half_paths = []
            for i in range(int(n_hp)):
                hp1, hp2 = st.columns(2)
                hp_clk = hp1.text_input("Clock name", key=f"hpc{i}", placeholder="clk_core")
                hp_dir = hp2.selectbox("Direction", [
                    "rise_to_fall", "fall_to_rise", "both"
                ], key=f"hpd{i}")
                if hp_clk:
                    g_half_paths.append(HalfCyclePath(clock=hp_clk, direction=hp_dir))

        # ── Power ─────────────────────────────────────────────────────────────
        with st.expander("⚡ Power constraints"):
            g_add_power = st.checkbox("Add power constraints")
            if g_add_power:
                pw1, pw2 = st.columns(2)
                g_dyn_pow  = pw1.number_input("Max dynamic power (mW)", value=100.0, step=1.0)
                g_leak_pow = pw2.number_input("Max leakage power (uW)",  value=10.0,  step=1.0)
            else:
                g_dyn_pow, g_leak_pow = 100.0, 10.0

        # ── Dont-use ──────────────────────────────────────────────────────────
        with st.expander("🚷 Dont-use cells"):
            du_raw = st.text_area(
                "Cell patterns (one per line)",
                placeholder="CLKBUF_X1\nINVD0\nBUFD1",
                height=80,
            )
            g_dont_use = [line.strip() for line in du_raw.splitlines() if line.strip()]

    # ── Build params and generate ─────────────────────────────────────────────
    params = SDCParams(
        design_name     = g_design,
        sdc_version     = g_sdc_ver,
        add_units       = g_units,
        time_unit       = g_time_u,
        cap_unit        = g_cap_u,
        res_unit        = g_res_u,
        clocks          = g_clocks or [ClockDef(name="clk_core", port="clk", period=5.0)],
        add_clk_jitter  = g_add_jitter,
        clk_jitter_val  = g_jitter_val,
        add_clk_transition = g_add_trans,
        clk_transition_val = g_trans_val,
        add_clk_gating  = g_add_gate,
        clk_gate_setup  = g_gate_setup,
        clk_gate_hold   = g_gate_hold,
        add_latency     = g_add_lat,
        latency_val     = g_lat_val,
        add_propagated  = g_add_prop,
        in_delay_max    = g_in_max,
        in_delay_min    = g_in_min,
        out_delay_max   = g_out_max,
        out_delay_min   = g_out_min,
        add_drive_cell  = g_add_drive and not g_add_intrans,
        drive_cell_name = g_drive_cell,
        add_input_transition = g_add_intrans and not g_add_drive,
        input_transition_val = g_intrans_val,
        add_load        = g_add_load,
        load_val        = g_load_val,
        max_fanout      = int(g_max_fo),
        max_transition  = g_max_tr,
        max_cap         = g_max_cap,
        min_cap         = g_min_cap,
        max_area        = g_max_area,
        add_oper_cond   = g_add_oper,
        oper_cond_name  = g_oper_name,
        add_derate      = g_add_derate,
        derate_cell_late  = g_dc_late,
        derate_cell_early = g_dc_early,
        derate_net_late   = g_dn_late,
        derate_net_early  = g_dn_early,
        add_ideal_rst   = g_add_rst,
        rst_port        = g_rst_port,
        add_scan        = g_add_scan,
        scan_port       = g_scan_port,
        add_min_pulse   = g_add_pulse,
        min_pulse_val   = g_pulse_val,
        case_entries    = g_case_entries,
        disable_arcs    = g_disable_arcs,
        false_paths     = g_false_paths,
        mc_paths        = g_mc_paths,
        half_paths      = g_half_paths,
        add_power       = g_add_power,
        max_dyn_power   = g_dyn_pow,
        max_leak_power  = g_leak_pow,
        dont_use        = g_dont_use,
    )

    sdc_output = generate_sdc(params)
    lines = sdc_output.count("\n") + 1

    with right:
        st.markdown(f"### 📄 `{g_design}.sdc` &nbsp; <span style='font-size:13px;color:#6b7280;font-weight:400'>{lines} lines · SDC v{g_sdc_ver}</span>", unsafe_allow_html=True)
        st.code(sdc_output, language="tcl")

        # ── NATIVE STREAMLIT DOWNLOAD — always works ───────────────────────
        st.download_button(
            label="⬇️ Download .sdc",
            data=sdc_output,
            file_name=f"{g_design or 'design'}.sdc",
            mime="text/plain",
            use_container_width=True,
            type="primary",
        )
        st.caption("File is ready to use — review all values before running synthesis.")

    # ════════════════════════════════════════════════════════════════════════
    # SECTION 1: LIVE SDC VALIDATION (inside Generator tab)
    # ════════════════════════════════════════════════════════════════════════
    st.divider()
    st.subheader("🛡 Live SDC Validation")

    with st.spinner("Running SDC checker..."):
        gen_check = check_sdc(sdc_output)

    gen_errors   = gen_check.errors
    gen_warnings = gen_check.warnings
    gen_info     = gen_check.info

    chk1, chk2, chk3, chk4 = st.columns(4)
    chk1.metric("❌ Errors",   len(gen_errors))
    chk2.metric("⚠️ Warnings", len(gen_warnings))
    chk3.metric("ℹ️ Info",     len(gen_info))
    chk4.metric("🕐 Clocks",   gen_check.stats.get("Clocks", 0))

    if gen_errors:
        st.error(f"**{len(gen_errors)} error{'s' if len(gen_errors)!=1 else ''}** found in generated SDC — review before synthesis.")
    elif gen_warnings:
        st.warning(f"No errors, but **{len(gen_warnings)} warning{'s' if len(gen_warnings)!=1 else ''}** need review.")
    else:
        st.success("✅ Generated SDC passed all checks — no errors or warnings.")

    if gen_errors or gen_warnings:
        with st.expander(f"View issues ({len(gen_errors)} errors, {len(gen_warnings)} warnings)"):
            for issue in gen_check.issues:
                icon = "🔴" if issue.sev == "error" else "🟡"
                st.markdown(f"{icon} **`{issue.code}`** — {issue.msg}")
    if gen_info:
        with st.expander(f"Best practice suggestions ({len(gen_info)})"):
            for item in gen_info:
                st.markdown(f"ℹ️ **`{item.code}`** — {item.msg}")

    # ════════════════════════════════════════════════════════════════════════
    # SECTION 2: QUICK MULTI-CORNER GENERATE (inside Generator tab)
    # ════════════════════════════════════════════════════════════════════════
    if st.session_state.corners:
        st.divider()
        st.subheader("🔲 Quick Multi-Corner Generate")
        st.caption(
            f"Generate per-corner SDCs from this template using your {len(st.session_state.corners)} defined corners. "
            "Corners are managed in the **MMC Corner Manager** tab."
        )

        qc_names = [c.name for c in st.session_state.corners]
        qc_selected = st.multiselect(
            "Select corners to generate",
            qc_names,
            default=qc_names,
            key="qc_sel_corners",
        )
        qc_corners = [c for c in st.session_state.corners if c.name in qc_selected]

        if st.button("⚡ Generate All Corner SDCs", type="primary", use_container_width=True, key="qc_gen_btn"):
            with st.spinner(f"Generating SDCs for {len(qc_corners)} corners..."):
                st.session_state.generated_sdcs = generate_corner_sdcs(params, qc_corners)
            st.success(f"Generated {len(st.session_state.generated_sdcs)} corner SDCs.")

        # Show results if available
        if st.session_state.generated_sdcs:
            qc_gen = st.session_state.generated_sdcs
            qc_gen_names = list(qc_gen.keys())

            # Download buttons row
            dl1, dl2, dl3 = st.columns(3)
            with dl1:
                zip_bytes = create_corner_zip(qc_gen)
                st.download_button(
                    "📦 Download All (.zip)",
                    data=zip_bytes,
                    file_name="corner_sdcs.zip",
                    mime="application/zip",
                    type="primary",
                    use_container_width=True,
                    key="qc_zip_dl",
                )
            with dl2:
                qc_dl_sel = st.selectbox("Download single corner", qc_gen_names, key="qc_dl_single")
                if qc_dl_sel:
                    st.download_button(
                        f"⬇️ {qc_dl_sel}.sdc",
                        data=qc_gen[qc_dl_sel],
                        file_name=f"{qc_dl_sel}.sdc",
                        mime="text/plain",
                        use_container_width=True,
                        key="qc_single_dl",
                    )
            with dl3:
                st.metric("Generated", len(qc_gen))

            # Per-corner SDC previews
            with st.expander(f"📄 Per-corner SDC previews ({len(qc_gen)} files)"):
                for corner_name, sdc_text in qc_gen.items():
                    with st.expander(f"📄 {corner_name}.sdc", expanded=False):
                        st.code(sdc_text, language="tcl")

            # Cross-corner consistency checks
            st.markdown("**🔗 Cross-Corner Consistency**")
            with st.spinner("Running cross-corner checks..."):
                qc_multi = check_sdc_multi(qc_gen)

            qc_m1, qc_m2, qc_m3 = st.columns(3)
            qc_m1.metric("❌ Errors",   len(qc_multi.errors))
            qc_m2.metric("⚠️ Warnings", len(qc_multi.warnings))
            qc_m3.metric("ℹ️ Info",     len(qc_multi.info))

            if qc_multi.errors:
                st.error(f"**{len(qc_multi.errors)} error{'s' if len(qc_multi.errors)!=1 else ''}** across corners.")
            elif qc_multi.warnings:
                st.warning(f"**{len(qc_multi.warnings)} warning{'s' if len(qc_multi.warnings)!=1 else ''}** across corners.")
            else:
                st.success("✅ Cross-corner consistency checks passed.")

            if qc_multi.issues:
                with st.expander(f"Cross-corner issues ({len(qc_multi.issues)})"):
                    for issue in qc_multi.issues:
                        icon = "🔴" if issue.sev == "error" else "🟡"
                        st.markdown(f"{icon} **`{issue.code}`** — {issue.msg}")

            if qc_multi.info:
                with st.expander(f"Cross-corner info ({len(qc_multi.info)})"):
                    for item in qc_multi.info:
                        st.markdown(f"ℹ️ **`{item.code}`** — {item.msg}")

            # Corner diff
            if len(qc_gen_names) >= 2:
                st.markdown("**🔍 Corner Diff**")
                qc_d1, qc_d2 = st.columns(2)
                with qc_d1:
                    qc_diff_a = st.selectbox("Corner A", qc_gen_names, index=0, key="qc_diff_a")
                with qc_d2:
                    qc_diff_b = st.selectbox("Corner B", qc_gen_names, index=min(1, len(qc_gen_names)-1), key="qc_diff_b")

                if qc_diff_a != qc_diff_b:
                    qc_diff_result = diff_corners(qc_gen[qc_diff_a], qc_gen[qc_diff_b], qc_diff_a, qc_diff_b)
                    n_diff = sum(1 for d in qc_diff_result if d.line_type != "equal")
                    st.caption(f"{n_diff} different lines between **{qc_diff_a}** and **{qc_diff_b}**")
                    if n_diff > 0:
                        diff_html = []
                        for d in qc_diff_result:
                            if d.line_type == "equal":
                                continue
                            elif d.line_type == "added":
                                diff_html.append(f'<div style="background:#E6FFE6;padding:2px 8px;font-family:monospace;font-size:12px;border-left:3px solid #22c55e;margin:1px 0"><b>+ {qc_diff_b}:</b> {d.text_b}</div>')
                            elif d.line_type == "removed":
                                diff_html.append(f'<div style="background:#FFE6E6;padding:2px 8px;font-family:monospace;font-size:12px;border-left:3px solid #ef4444;margin:1px 0"><b>- {qc_diff_a}:</b> {d.text_a}</div>')
                            elif d.line_type == "changed":
                                diff_html.append(f'<div style="background:#FFF8E1;padding:2px 8px;font-family:monospace;font-size:12px;border-left:3px solid #eab308;margin:1px 0"><b>~ {qc_diff_a}:</b> {d.text_a}</div>')
                                diff_html.append(f'<div style="background:#FFF8E1;padding:2px 8px;font-family:monospace;font-size:12px;border-left:3px solid #3b82f6;margin:1px 0"><b>~ {qc_diff_b}:</b> {d.text_b}</div>')
                        st.markdown("".join(diff_html), unsafe_allow_html=True)
                    else:
                        st.success("No differences between these corners.")
    else:
        st.divider()
        st.info("🔲 **Multi-Corner Generate** — Define corners in the **MMC Corner Manager** tab to generate per-corner SDCs from this template.")

    # ════════════════════════════════════════════════════════════════════════
    # SECTION 3: COMPARE AGAINST BASELINE (inside Generator tab)
    # ════════════════════════════════════════════════════════════════════════
    st.divider()
    st.subheader("🔍 Compare Against Baseline")
    st.caption("Upload an existing SDC to compare against your newly generated version — detects hidden changes that a text diff would miss.")

    bc_up, bc_paste = st.columns(2)
    with bc_up:
        baseline_file = st.file_uploader("Upload baseline .sdc", type=["sdc", "tcl", "txt"], key="gen_baseline_up")
    with bc_paste:
        baseline_text = st.text_area(
            "Or paste baseline SDC",
            height=80,
            placeholder="Paste an existing SDC to compare against...",
            key="gen_baseline_paste",
        )

    baseline_sdc = None
    if baseline_file:
        baseline_sdc = baseline_file.read().decode("utf-8", errors="replace")
    elif baseline_text.strip():
        baseline_sdc = baseline_text

    if st.button("🔍 Compare with Baseline", type="primary", use_container_width=True, key="gen_compare_btn"):
        if not baseline_sdc:
            st.warning("Provide a baseline SDC (upload or paste) to compare against.")
        else:
            with st.spinner("Analyzing constraint changes..."):
                gen_cmp_result = analyze_constraint_changes(baseline_sdc, sdc_output)

            gen_cmp_stats = gen_cmp_result.stats
            gcs1, gcs2, gcs3, gcs4 = st.columns(4)
            gcs1.metric("🔴 Fatal",     gen_cmp_stats.get("fatal", 0))
            gcs2.metric("🟡 Warnings",   gen_cmp_stats.get("warnings", 0))
            gcs3.metric("ℹ️ Info",       gen_cmp_stats.get("info", 0))
            gcs4.metric("Total changes", gen_cmp_stats.get("total_changes", 0))

            if not gen_cmp_result.changes:
                st.success("✅ Generated SDC is identical to baseline (no constraint changes detected).")
            else:
                # Fatal changes
                if gen_cmp_result.fatal_changes:
                    st.error(f"**{len(gen_cmp_result.fatal_changes)} fatal change{'s' if len(gen_cmp_result.fatal_changes)!=1 else ''}** detected.")
                    for c in gen_cmp_result.fatal_changes:
                        with st.expander(f"🔴 `{c.rule.rule_id}` — {c.explanation[:80]}..."):
                            st.markdown(f'<span class="fatal-badge">Fatal</span>', unsafe_allow_html=True)
                            st.markdown(f"**{c.rule.description}**")
                            if c.v1_text:
                                st.markdown(f"**Baseline:** `{c.v1_text}`")
                            if c.v2_text:
                                st.markdown(f"**Generated:** `{c.v2_text}`")
                            st.markdown(f"**Impact:** {c.explanation}")

                # Warning changes
                if gen_cmp_result.warnings:
                    for c in gen_cmp_result.warnings:
                        with st.expander(f"🟡 `{c.rule.rule_id}` — {c.explanation[:80]}..."):
                            st.markdown(f'<span class="warn-badge">Warning</span>', unsafe_allow_html=True)
                            st.markdown(f"**{c.rule.description}**")
                            if c.v1_text:
                                st.markdown(f"**Baseline:** `{c.v1_text}`")
                            if c.v2_text:
                                st.markdown(f"**Generated:** `{c.v2_text}`")
                            st.markdown(f"**Impact:** {c.explanation}")

                # Info changes
                if gen_cmp_result.info_changes:
                    for c in gen_cmp_result.info_changes:
                        with st.expander(f"ℹ️ `{c.rule.rule_id}` — {c.explanation[:80]}..."):
                            st.markdown(f'<span class="info-badge">Info</span>', unsafe_allow_html=True)
                            st.markdown(f"**{c.rule.description}**")
                            if c.v1_text:
                                st.markdown(f"**Baseline:** `{c.v1_text}`")
                            if c.v2_text:
                                st.markdown(f"**Generated:** `{c.v2_text}`")
                            st.markdown(f"**Impact:** {c.explanation}")

                # Text diff
                with st.expander("📄 Side-by-side Text Diff"):
                    diff_lines = list(difflib.unified_diff(
                        baseline_sdc.splitlines(),
                        sdc_output.splitlines(),
                        fromfile="Baseline",
                        tofile="Generated",
                        lineterm="",
                    ))
                    if diff_lines:
                        diff_html = []
                        for line in diff_lines:
                            if line.startswith("+"):
                                diff_html.append(f'<div style="background:#E6FFE6;padding:2px 8px;font-family:monospace;font-size:12px">{line}</div>')
                            elif line.startswith("-"):
                                diff_html.append(f'<div style="background:#FFE6E6;padding:2px 8px;font-family:monospace;font-size:12px">{line}</div>')
                            elif line.startswith("@@"):
                                diff_html.append(f'<div style="background:#E6F1FB;padding:2px 8px;font-family:monospace;font-size:12px;font-weight:600">{line}</div>')
                            else:
                                diff_html.append(f'<div style="padding:2px 8px;font-family:monospace;font-size:12px;color:#6b7280">{line}</div>')
                        st.markdown("".join(diff_html), unsafe_allow_html=True)
                    else:
                        st.info("No text differences found.")


# ════════════════════════════════════════════════════════════════════════════
# MMC CORNER MANAGER TAB
# ════════════════════════════════════════════════════════════════════════════
with tab_mmc_mgr:
    st.subheader("🔲 MMC Corner Manager")
    st.caption("Define PVT timing corners for multi-corner SDC generation")

    # ── Preset selector + import/export ────────────────────────────────────
    mgr_row1 = st.columns([2, 1, 1])
    with mgr_row1[0]:
        preset_name = st.selectbox(
            "Load corner preset",
            list(CORNER_PRESETS.keys()),
            index=0,
            key="preset_select",
        )
    with mgr_row1[1]:
        if st.button("📥 Load Preset", use_container_width=True):
            st.session_state.corners = [Corner(**corner_to_dict(c)) for c in CORNER_PRESETS[preset_name]]
            st.session_state.generated_sdcs = {}
            st.rerun()
    with mgr_row1[2]:
        if st.session_state.corners:
            json_data = corners_to_json(st.session_state.corners)
            st.download_button(
                "📤 Export JSON",
                data=json_data,
                file_name="corners.json",
                mime="application/json",
                use_container_width=True,
            )

    # ── Import JSON ────────────────────────────────────────────────────────
    with st.expander("📥 Import corners from JSON file"):
        imported_file = st.file_uploader("Upload corners JSON", type=["json"], key="import_corners")
        if imported_file:
            try:
                text = imported_file.read().decode("utf-8")
                imported_corners = corners_from_json(text)
                st.session_state.corners = imported_corners
                st.success(f"Imported {len(imported_corners)} corners.")
                st.rerun()
            except Exception as e:
                st.error(f"Import failed: {e}")

    st.divider()

    # ── Main layout: Corner list + Add/Edit form ───────────────────────────
    col_list, col_form = st.columns([3, 2])

    with col_form:
        st.markdown("**➕ Add / Edit Corner**")

        editing = st.session_state.editing_corner_idx is not None
        edit_c = st.session_state.corners[st.session_state.editing_corner_idx] if editing else None

        fc_name  = st.text_input("Corner name", value=edit_c.name if edit_c else "", key="fc_name")
        fc_proc  = st.selectbox("Process type", ["SSG", "TT", "FFG", "SS", "FF", "SF", "FS"],
                                index=["SSG", "TT", "FFG", "SS", "FF", "SF", "FS"].index(edit_c.process_type) if edit_c else 0,
                                key="fc_proc")
        fc_v     = st.number_input("Voltage (V)", value=edit_c.voltage if edit_c else 0.72,
                                   min_value=0.01, max_value=2.0, step=0.01, format="%.3f", key="fc_v")
        fc_t     = st.number_input("Temperature (°C)", value=edit_c.temperature if edit_c else -40.0,
                                   min_value=-55.0, max_value=175.0, step=1.0, format="%.0f", key="fc_t")
        fc_opc   = st.text_input("Operating condition", value=edit_c.operating_condition if edit_c else "",
                                 placeholder="e.g. SSG_0P72V_M40C", key="fc_opc")

        dc1, dc2 = st.columns(2)
        fc_de    = dc1.number_input("Cell early", value=edit_c.derate_cell_early if edit_c else 1.08,
                                    min_value=0.5, max_value=1.5, step=0.01, format="%.3f", key="fc_de")
        fc_dl    = dc2.number_input("Cell late", value=edit_c.derate_cell_late if edit_c else 0.92,
                                    min_value=0.5, max_value=1.5, step=0.01, format="%.3f", key="fc_dl")
        dc3, dc4 = st.columns(2)
        fc_ne    = dc3.number_input("Net early", value=edit_c.derate_net_early if edit_c else 1.0,
                                    min_value=0.5, max_value=1.5, step=0.01, format="%.3f", key="fc_ne")
        fc_nl    = dc4.number_input("Net late", value=edit_c.derate_net_late if edit_c else 1.0,
                                    min_value=0.5, max_value=1.5, step=0.01, format="%.3f", key="fc_nl")
        fc_us    = st.number_input("Uncertainty scale", value=edit_c.uncertainty_scale if edit_c else 1.0,
                                   min_value=0.1, max_value=3.0, step=0.1, format="%.2f", key="fc_us")

        btn_col1, btn_col2 = st.columns(2)
        with btn_col1:
            btn_label = "✅ Update Corner" if editing else "➕ Add Corner"
            if st.button(btn_label, use_container_width=True, type="primary"):
                new_corner = Corner(
                    name=fc_name.strip(),
                    operating_condition=fc_opc.strip(),
                    voltage=fc_v,
                    temperature=fc_t,
                    process_type=fc_proc,
                    derate_cell_early=fc_de,
                    derate_cell_late=fc_dl,
                    derate_net_early=fc_ne,
                    derate_net_late=fc_nl,
                    uncertainty_scale=fc_us,
                )
                errors = validate_corner(new_corner)
                if errors:
                    for e in errors:
                        st.warning(e)
                elif not fc_name.strip():
                    st.warning("Corner name is required.")
                else:
                    if editing:
                        st.session_state.corners[st.session_state.editing_corner_idx] = new_corner
                        st.session_state.editing_corner_idx = None
                    else:
                        # Check duplicate name
                        existing_names = [c.name for c in st.session_state.corners]
                        if fc_name.strip() in existing_names:
                            st.warning(f'Corner "{fc_name.strip()}" already exists.')
                        else:
                            st.session_state.corners.append(new_corner)
                    st.session_state.generated_sdcs = {}
                    st.rerun()
        with btn_col2:
            if editing:
                if st.button("❌ Cancel", use_container_width=True):
                    st.session_state.editing_corner_idx = None
                    st.rerun()

    with col_list:
        if not st.session_state.corners:
            st.info("No corners defined yet. Load a preset or add corners manually.")
        else:
            st.markdown(f"**{len(st.session_state.corners)} corners defined**")

            for idx, c in enumerate(st.session_state.corners):
                with st.expander(f"🔲 {c.name}", expanded=False):
                    info_md = (
                        f"**Process:** {c.process_type}  |  "
                        f"**Voltage:** {c.voltage:.2f}V  |  "
                        f"**Temp:** {c.temperature:.0f}°C  \n"
                        f"**Cell early:** {c.derate_cell_early:.3f}  |  "
                        f"**Cell late:** {c.derate_cell_late:.3f}  |  "
                        f"**Net early:** {c.derate_net_early:.3f}  |  "
                        f"**Net late:** {c.derate_net_late:.3f}  \n"
                        f"**Uncertainty scale:** {c.uncertainty_scale:.2f}x  |  "
                        f"**Op condition:** {c.operating_condition or '(none)'}"
                    )
                    st.markdown(info_md)
                    ec1, ec2 = st.columns(2)
                    with ec1:
                        if st.button("✏️ Edit", key=f"edit_{idx}", use_container_width=True):
                            st.session_state.editing_corner_idx = idx
                            st.rerun()
                    with ec2:
                        if st.button("🗑 Delete", key=f"del_{idx}", use_container_width=True):
                            st.session_state.corners.pop(idx)
                            st.session_state.generated_sdcs = {}
                            st.rerun()

    # ── Corner Coverage Matrix ─────────────────────────────────────────────
    if st.session_state.corners:
        st.divider()
        st.subheader("📊 Corner Coverage Matrix")
        matrix = corner_matrix(st.session_state.corners)
        import pandas as pd
        df = pd.DataFrame(matrix).T
        st.dataframe(df, use_container_width=True)


# ════════════════════════════════════════════════════════════════════════════
# MMC SDC GENERATOR TAB
# ════════════════════════════════════════════════════════════════════════════
with tab_mmc_gen:
    st.subheader("📦 Multi-Corner SDC Generator")
    st.caption("Generate per-corner SDC files from a base template — compare, validate, and download")

    if not st.session_state.corners:
        st.warning("⚠️ No corners defined. Go to the **MMC Corner Manager** tab first.")
    else:
        st.info(f"📍 {len(st.session_state.corners)} corners available: {', '.join(c.name for c in st.session_state.corners)}")

        # ── Base template (simplified) ─────────────────────────────────────
        with st.expander("📝 Base SDC Template Configuration", expanded=True):
            mt_col1, mt_col2 = st.columns(2)
            with mt_col1:
                mg_design = st.text_input("Design name", value="MY_DESIGN", key="mmc_design")
                mg_sdc_ver = st.selectbox("SDC version", ["2.2", "2.1", "2.0"], index=0, key="mmc_sdc_ver")
            with mt_col2:
                mg_units = st.checkbox("Add set_units", value=True, key="mmc_units")
                if mg_units:
                    uc1, uc2 = st.columns(2)
                    mg_time_u = uc1.selectbox("Time unit", ["ns", "ps"], index=0, key="mmc_tu")
                    mg_cap_u  = uc2.selectbox("Cap unit",  ["pF", "fF"], index=0, key="mmc_cu")
                else:
                    mg_time_u, mg_cap_u = "ns", "pF"

            st.markdown("**Clocks**")
            mg_n_clocks = st.number_input("Number of clocks", min_value=1, max_value=4, value=1, step=1, key="mmc_nclk")
            mg_clocks = []
            for i in range(int(mg_n_clocks)):
                mc1, mc2, mc3 = st.columns(3)
                clk_name = mc1.text_input("Name", value=f"clk_{'core' if i==0 else f'div{i}'}", key=f"mmc_cn{i}")
                clk_port = mc2.text_input("Port", value="clk" if i==0 else f"clk{i}", key=f"mmc_cp{i}")
                clk_per  = mc3.number_input("Period (ns)", value=5.0 if i==0 else 10.0, step=0.1, format="%.3f", key=f"mmc_cper{i}")
                clk_unc  = st.number_input("Uncertainty (ns)", value=0.15, step=0.01, format="%.3f", key=f"mmc_cunc{i}")
                mg_clocks.append(ClockDef(name=clk_name, port=clk_port, period=clk_per, uncertainty=clk_unc))

            st.markdown("**I/O & Design Rules**")
            io_r1, io_r2 = st.columns(2)
            mg_in_max  = io_r1.number_input("Input delay -max", value=1.2, step=0.1, format="%.2f", key="mmc_inmax")
            mg_in_min  = io_r2.number_input("Input delay -min", value=0.4, step=0.1, format="%.2f", key="mmc_inmin")
            mg_out_max = io_r1.number_input("Output delay -max", value=1.5, step=0.1, format="%.2f", key="mmc_outmax")
            mg_out_min = io_r2.number_input("Output delay -min", value=0.5, step=0.1, format="%.2f", key="mmc_outmin")
            dr_r1, dr_r2, dr_r3 = st.columns(3)
            mg_max_fo  = dr_r1.number_input("Max fanout", value=20, step=1, key="mmc_fo")
            mg_max_tr  = dr_r2.number_input("Max transition", value=0.2, step=0.01, format="%.3f", key="mmc_tr")
            mg_max_cap = dr_r3.number_input("Max cap (pF)", value=0.1, step=0.01, format="%.3f", key="mmc_cap")

            st.markdown("**Ideal / DFT**")
            mg_rst = st.checkbox("Reset false path + ideal", value=True, key="mmc_rst")
            mg_rst_port = st.text_input("Reset port", value="rst_n", key="mmc_rstport") if mg_rst else "rst_n"
            mg_scan = st.checkbox("Scan enable case analysis", value=False, key="mmc_scan")
            mg_scan_port = st.text_input("Scan port", value="scan_en", key="mmc_scanport") if mg_scan else "scan_en"

        # ── Corner selection ────────────────────────────────────────────────
        corner_names = [c.name for c in st.session_state.corners]
        selected_corners_names = st.multiselect(
            "Select corners to generate",
            corner_names,
            default=corner_names,
            key="mmc_sel_corners",
        )
        selected_corners = [c for c in st.session_state.corners if c.name in selected_corners_names]

        if st.button("⚡ Generate All Corner SDCs", type="primary", use_container_width=True):
            base_params = SDCParams(
                design_name=mg_design,
                sdc_version=mg_sdc_ver,
                add_units=mg_units,
                time_unit=mg_time_u,
                cap_unit=mg_cap_u,
                res_unit="kOhm",
                clocks=mg_clocks or [ClockDef(name="clk_core", port="clk", period=5.0)],
                in_delay_max=mg_in_max,
                in_delay_min=mg_in_min,
                out_delay_max=mg_out_max,
                out_delay_min=mg_out_min,
                max_fanout=int(mg_max_fo),
                max_transition=mg_max_tr,
                max_cap=mg_max_cap,
                add_ideal_rst=mg_rst,
                rst_port=mg_rst_port,
                add_scan=mg_scan,
                scan_port=mg_scan_port,
            )
            with st.spinner(f"Generating SDCs for {len(selected_corners)} corners..."):
                st.session_state.generated_sdcs = generate_corner_sdcs(base_params, selected_corners)
            st.success(f"Generated {len(st.session_state.generated_sdcs)} corner SDCs.")

        # ── Results ────────────────────────────────────────────────────────
        if st.session_state.generated_sdcs:
            st.divider()
            gen = st.session_state.generated_sdcs
            gen_names = list(gen.keys())

            # Download buttons
            dl_cols = st.columns(3)
            with dl_cols[0]:
                zip_bytes = create_corner_zip(gen)
                st.download_button(
                    "📦 Download All (.zip)",
                    data=zip_bytes,
                    file_name="corner_sdcs.zip",
                    mime="application/zip",
                    type="primary",
                    use_container_width=True,
                )
            with dl_cols[1]:
                sel_dl = st.selectbox("Download single corner", gen_names, key="mmc_dl_single")
                if sel_dl:
                    st.download_button(
                        f"⬇️ {sel_dl}.sdc",
                        data=gen[sel_dl],
                        file_name=f"{sel_dl}.sdc",
                        mime="text/plain",
                        use_container_width=True,
                    )
            with dl_cols[2]:
                st.metric("Generated", len(gen))

            # ── Corner Diff View ───────────────────────────────────────────
            st.subheader("🔍 Corner Diff")
            if len(gen_names) >= 2:
                diff_c1, diff_c2 = st.columns(2)
                with diff_c1:
                    diff_a = st.selectbox("Corner A", gen_names, index=0, key="diff_a")
                with diff_c2:
                    diff_b = st.selectbox("Corner B", gen_names, index=min(1, len(gen_names)-1), key="diff_b")

                if diff_a != diff_b:
                    diff_result = diff_corners(gen[diff_a], gen[diff_b], diff_a, diff_b)
                    n_equal = sum(1 for d in diff_result if d.line_type == "equal")
                    n_diff  = len(diff_result) - n_equal

                    diff_stats = st.columns(3)
                    diff_stats[0].metric("Equal lines", n_equal)
                    diff_stats[1].metric("Different lines", n_diff)
                    diff_stats[2].metric("Total", len(diff_result))

                    # Render diff
                    diff_html = []
                    for d in diff_result:
                        if d.line_type == "equal":
                            continue  # Skip identical lines for brevity
                        elif d.line_type == "added":
                            diff_html.append(f'<div style="background:#E6FFE6;padding:2px 8px;font-family:monospace;font-size:12px;border-left:3px solid #22c55e;margin:1px 0"><b>+ {diff_b}:</b> {d.text_b}</div>')
                        elif d.line_type == "removed":
                            diff_html.append(f'<div style="background:#FFE6E6;padding:2px 8px;font-family:monospace;font-size:12px;border-left:3px solid #ef4444;margin:1px 0"><b>- {diff_a}:</b> {d.text_a}</div>')
                        elif d.line_type == "changed":
                            diff_html.append(f'<div style="background:#FFF8E1;padding:2px 8px;font-family:monospace;font-size:12px;border-left:3px solid #eab308;margin:1px 0"><b>~ {diff_a}:</b> {d.text_a}</div>')
                            diff_html.append(f'<div style="background:#FFF8E1;padding:2px 8px;font-family:monospace;font-size:12px;border-left:3px solid #3b82f6;margin:1px 0"><b>~ {diff_b}:</b> {d.text_b}</div>')

                    if diff_html:
                        st.markdown("".join(diff_html), unsafe_allow_html=True)
                    else:
                        st.success("No differences found between the two corners (excluding expected corner-specific lines).")
                else:
                    st.info("Select two different corners to compare.")
            else:
                st.info("Need at least 2 generated corners to diff.")

            # ── Cross-Corner Consistency ────────────────────────────────────
            st.subheader("🔗 Cross-Corner Consistency")
            with st.spinner("Running cross-corner checks..."):
                multi_result = check_sdc_multi(gen)

            multi_errors   = multi_result.errors
            multi_warnings = multi_result.warnings

            mc1, mc2, mc3 = st.columns(3)
            mc1.metric("❌ Errors", len(multi_errors))
            mc2.metric("⚠️ Warnings", len(multi_warnings))
            mc3.metric("ℹ️ Info", len(multi_result.info))

            if multi_errors:
                st.error(f"**{len(multi_errors)} error{'s' if len(multi_errors)!=1 else ''}** across corners.")
            elif multi_warnings:
                st.warning(f"**{len(multi_warnings)} warning{'s' if len(multi_warnings)!=1 else ''}** across corners.")
            else:
                st.success("✅ Cross-corner consistency checks passed.")

            if multi_result.issues:
                with st.expander(f"Issues ({len(multi_result.issues)})"):
                    for issue in multi_result.issues:
                        icon = "🔴" if issue.sev == "error" else "🟡"
                        st.markdown(f"{icon} **`{issue.code}`** — {issue.msg}")

            if multi_result.info:
                with st.expander(f"Info ({len(multi_result.info)})"):
                    for item in multi_result.info:
                        st.markdown(f"ℹ️ **`{item.code}`** — {item.msg}")

            # ── Per-corner SDC previews ─────────────────────────────────────
            st.subheader("📄 Generated SDCs")
            for corner_name, sdc_text in gen.items():
                with st.expander(f"📄 {corner_name}.sdc"):
                    st.code(sdc_text, language="tcl")


# ════════════════════════════════════════════════════════════════════════════
# CONSTRAINT CHANGE ANALYZER TAB
# ════════════════════════════════════════════════════════════════════════════
with tab_analyzer:
    st.subheader("🔍 Constraint Change Analyzer")
    st.caption(
        "Upload two SDC versions to detect hidden changes that can cause thousands of violations — "
        "inspired by [Ausdia's analysis of variable indirection and cascade failures]"
        "(https://www.ausdia.com/blog/6/not-much-change-in-constraints-leads-to-thousands-of-violations/filter/0)."
    )

    # ── File upload section ────────────────────────────────────────────────
    col_v1, col_v2 = st.columns(2)

    with col_v1:
        st.markdown("**📄 Version 1 (V1)**")
        sdc_v1_uploaded = st.file_uploader("Upload V1 .sdc", type=["sdc", "tcl", "txt"], key="ca_v1_up")
        sdc_v1_pasted = st.text_area(
            "Or paste V1 text", height=120,
            placeholder="set sdc_version 2.2\ncreate_clock -name clk_core -period 5.0 [get_ports clk]\n...",
            key="ca_v1_paste",
        )
        sdc_v1 = None
        if sdc_v1_uploaded:
            sdc_v1 = sdc_v1_uploaded.read().decode("utf-8", errors="replace")
        elif sdc_v1_pasted.strip():
            sdc_v1 = sdc_v1_pasted

        st.markdown("**📎 V1 linked TCL files**")
        v1_linked = st.file_uploader(
            "Upload variable definition files (source *.tcl)",
            type=["tcl", "sdc", "txt"], accept_multiple_files=True,
            key="ca_v1_links",
        )

    with col_v2:
        st.markdown("**📄 Version 2 (V2)**")
        sdc_v2_uploaded = st.file_uploader("Upload V2 .sdc", type=["sdc", "tcl", "txt"], key="ca_v2_up")
        sdc_v2_pasted = st.text_area(
            "Or paste V2 text", height=120,
            placeholder="set sdc_version 2.2\ncreate_clock -name clk_core -period 5.0 [get_ports clk]\n...",
            key="ca_v2_paste",
        )
        sdc_v2 = None
        if sdc_v2_uploaded:
            sdc_v2 = sdc_v2_uploaded.read().decode("utf-8", errors="replace")
        elif sdc_v2_pasted.strip():
            sdc_v2 = sdc_v2_pasted

        st.markdown("**📎 V2 linked TCL files**")
        v2_linked = st.file_uploader(
            "Upload variable definition files (source *.tcl)",
            type=["tcl", "sdc", "txt"], accept_multiple_files=True,
            key="ca_v2_links",
        )

    # ── Analyze button ─────────────────────────────────────────────────────
    analyze_clicked = st.button("🔍 Analyze Changes", type="primary", use_container_width=True)

    if analyze_clicked:
        if not sdc_v1 or not sdc_v2:
            st.warning("Both V1 and V2 SDC text must be provided.")
        else:
            # Read linked files
            linked_v1: Dict[str, str] = {}
            if v1_linked:
                for f in v1_linked:
                    linked_v1[f.name] = f.read().decode("utf-8", errors="replace")
            linked_v2: Dict[str, str] = {}
            if v2_linked:
                for f in v2_linked:
                    linked_v2[f.name] = f.read().decode("utf-8", errors="replace")

            with st.spinner("Analyzing constraint changes..."):
                st.session_state.analyzer_result = analyze_constraint_changes(
                    sdc_v1, sdc_v2,
                    linked_files_v1=linked_v1 or None,
                    linked_files_v2=linked_v2 or None,
                )
            st.success("Analysis complete.")

    # ── Results display ────────────────────────────────────────────────────
    result = st.session_state.analyzer_result
    if result:
        st.divider()

        # ── Summary metrics ────────────────────────────────────────────────
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("🔴 Fatal", result.stats.get("fatal", 0))
        s2.metric("🟡 Warnings", result.stats.get("warnings", 0))
        s3.metric("ℹ️ Info", result.stats.get("info", 0))
        s4.metric("Total changes", result.stats.get("total_changes", 0))

        sev2, sev3 = st.columns(2)
        sev2.metric("📥 V1 constraints", result.stats.get("v1_constraints", 0))
        sev3.metric("📥 V2 constraints", result.stats.get("v2_constraints", 0))

        # ── Download the semantic diff result ────────────────────────────────
        st.download_button(
            "⬇️ Download diff JSON",
            data=json.dumps(_jsonable(result), indent=2, ensure_ascii=False),
            file_name="constraint_diff.json",
            mime="application/json",
            use_container_width=True,
            key="analyzer_dl",
        )

        # ── Variable resolution info ────────────────────────────────────────
        if result.symbol_table_v1 or result.symbol_table_v2:
            with st.expander("📊 Variable Resolution View", expanded=False):
                v_col1, v_col2 = st.columns(2)
                if result.symbol_table_v1 and result.symbol_table_v1.variables:
                    with v_col1:
                        st.markdown(f"**V1 — {len(result.symbol_table_v1.variables)} variables**")
                        for name, binding in sorted(result.symbol_table_v1.variables.items()):
                            st.code(f"{name} = {binding.resolved_value}", language="tcl")
                if result.symbol_table_v2 and result.symbol_table_v2.variables:
                    with v_col2:
                        st.markdown(f"**V2 — {len(result.symbol_table_v2.variables)} variables**")
                        for name, binding in sorted(result.symbol_table_v2.variables.items()):
                            st.code(f"{name} = {binding.resolved_value}", language="tcl")

        if not result.changes:
            st.success("✅ No changes detected between V1 and V2.")
        else:
            # ── Fatal changes ──────────────────────────────────────────────
            fatals = result.fatal_changes
            if fatals:
                st.subheader(f"🔴 Fatal Changes ({len(fatals)})")
                st.error("These changes are likely to cause timing violations and require immediate attention.")
                for c in fatals:
                    with st.expander(f"🔴 `{c.rule.rule_id}` — {c.explanation[:80]}..."):
                        st.markdown(f'<span class="fatal-badge">Fatal</span>', unsafe_allow_html=True)
                        st.markdown(f"**{c.rule.description}**")
                        if c.v1_text:
                            st.markdown(f"**V1:** `{c.v1_text}`")
                        if c.v2_text:
                            st.markdown(f"**V2:** `{c.v2_text}`")
                        st.markdown(f"**Impact:** {c.explanation}")

            # ── Warnings ──────────────────────────────────────────────────
            warnings = result.warnings
            if warnings:
                st.subheader(f"🟡 Warnings ({len(warnings)})")
                for c in warnings:
                    with st.expander(f"🟡 `{c.rule.rule_id}` — {c.explanation[:80]}..."):
                        st.markdown(f'<span class="warn-badge">Warning</span>', unsafe_allow_html=True)
                        st.markdown(f"**{c.rule.description}**")
                        if c.v1_text:
                            st.markdown(f"**V1:** `{c.v1_text}`")
                        if c.v2_text:
                            st.markdown(f"**V2:** `{c.v2_text}`")
                        st.markdown(f"**Impact:** {c.explanation}")

            # ── Info changes ──────────────────────────────────────────────
            infos = result.info_changes
            if infos:
                st.subheader(f"ℹ️ Info ({len(infos)})")
                for c in infos:
                    with st.expander(f"ℹ️ `{c.rule.rule_id}` — {c.explanation[:80]}..."):
                        st.markdown(f'<span class="info-badge">Info</span>', unsafe_allow_html=True)
                        st.markdown(f"**{c.rule.description}**")
                        if c.v1_text:
                            st.markdown(f"**V1:** `{c.v1_text}`")
                        if c.v2_text:
                            st.markdown(f"**V2:** `{c.v2_text}`")
                        st.markdown(f"**Impact:** {c.explanation}")

            # ── Side-by-side text diff ────────────────────────────────────
            with st.expander("📄 Side-by-side Text Diff"):
                import difflib
                diff_lines = list(difflib.unified_diff(
                    sdc_v1.splitlines() if sdc_v1 else [],
                    sdc_v2.splitlines() if sdc_v2 else [],
                    fromfile="V1", tofile="V2",
                    lineterm="",
                ))
                if diff_lines:
                    diff_html = []
                    for line in diff_lines:
                        if line.startswith("+"):
                            diff_html.append(f'<div style="background:#E6FFE6;padding:2px 8px;font-family:monospace;font-size:12px">{line}</div>')
                        elif line.startswith("-"):
                            diff_html.append(f'<div style="background:#FFE6E6;padding:2px 8px;font-family:monospace;font-size:12px">{line}</div>')
                        elif line.startswith("@@"):
                            diff_html.append(f'<div style="background:#E6F1FB;padding:2px 8px;font-family:monospace;font-size:12px;font-weight:600">{line}</div>')
                        else:
                            diff_html.append(f'<div style="padding:2px 8px;font-family:monospace;font-size:12px;color:#6b7280">{line}</div>')
                    st.markdown("".join(diff_html), unsafe_allow_html=True)
                else:
                    st.info("No text-level differences (changes may be in linked variable files).")
    elif not analyze_clicked:
        st.info("Upload or paste two SDC versions and click **Analyze Changes** to see semantic differences.")


# ════════════════════════════════════════════════════════════════════════════
# CLOCK RELATIONS TAB
# ════════════════════════════════════════════════════════════════════════════
with tab_clock_rel:
    st.subheader("🕐 Clock Relation Analyzer")
    st.caption(
        "Analyzes all clock pairs in your SDC, infers correct relationships, and detects mismatches "
        "in `set_clock_groups` constraints. Inspired by "
        "[Ausdia's Clock Relations Quiz](https://www.ausdia.com/blog/5/seemingly-simple-clock-relations-quiz/filter/0)."
    )

    cr_col_up, cr_col_paste = st.columns([1, 2])
    with cr_col_up:
        cr_uploaded = st.file_uploader("Upload .sdc / .tcl / .txt", type=["sdc", "tcl", "txt"], key="cr_upload")
    with cr_col_paste:
        cr_pasted = st.text_area(
            "Or paste SDC text here", height=120,
            placeholder=(
                "create_clock -name CLKA -period 1.00 [get_ports CLKAB]\n"
                "create_clock -name CLKB -period 1.50 [get_ports CLKAB] -add\n"
                "create_clock -name CLKC -period 2.30 [get_ports CLKC]\n"
                "create_generated_clock -name CLKA_DIV2 -divide_by 2 -master_clock CLKA ..."
            ),
            key="cr_paste",
        )

    cr_text = None
    if cr_uploaded:
        cr_text = cr_uploaded.read().decode("utf-8", errors="replace")
    elif cr_pasted.strip():
        cr_text = cr_pasted

    cr_netlist = _netlist_upload_widget("clockrel")

    if cr_text and st.button("🔍 Analyze Clock Relations", type="primary", use_container_width=True, key="cr_analyze_btn"):
        with st.spinner("Analyzing clock relations..."):
            cr_result = clock_relations.analyze_clock_relations(cr_text)

        if cr_netlist is not None:
            cr_net_findings = validate_design_references(cr_text, cr_netlist)
            # Reference-resolution errors on lines containing a clock definition
            # are the ones that matter most here (a broken clock source port).
            cr_text_lines = cr_text.splitlines()
            clock_src_issues = [
                f for f in cr_net_findings
                if f.line and 0 < f.line <= len(cr_text_lines)
                and "create_" in cr_text_lines[f.line - 1] and "clock" in cr_text_lines[f.line - 1]
            ]
            if clock_src_issues:
                st.error(f"🧬 Netlist check: {len(clock_src_issues)} clock source port(s) not found in the netlist.")
                for f in clock_src_issues:
                    st.write(f"🔴 {f.msg}")
            elif cr_net_findings:
                st.warning(f"🧬 Netlist check: {len(cr_net_findings)} other design-reference issue(s) found — see Checker tab for full detail.")
            else:
                st.success("🧬 Netlist check: every clock source port matched a real port in the netlist.")

        if not cr_result.clocks:
            st.warning("No clock definitions found in the provided text.")
        else:
            st.divider()

            # ── Summary metrics ─────────────────────────────────────────────
            s = cr_result.stats
            rc1, rc2, rc3, rc4, rc5 = st.columns(5)
            rc1.metric("🕐 Clocks", s["clocks"])
            rc2.metric("🔗 Pairs", s["pairs"])
            rc3.metric("🟢 Correct", s["pairs"] - s["mismatches"] - s["missing"])
            rc4.metric("🔴 Mismatches", s["mismatches"])
            rc5.metric("⬜ Missing", s["missing"])

            # ── Download the clock relations result ──────────────────────────
            st.download_button(
                "⬇️ Download relations JSON",
                data=json.dumps(_jsonable(cr_result), indent=2, ensure_ascii=False),
                file_name="clock_relations.json",
                mime="application/json",
                use_container_width=True,
                key="clockrel_dl",
            )

            # ── Clock Relation Matrix ──────────────────────────────────────
            st.subheader("📊 Clock Relation Matrix")
            n_clocks = len(cr_result.clocks)
            clock_names = [c.name for c in cr_result.clocks]

            # Build pair lookup
            pair_map = {}
            for p in cr_result.pairs:
                key = tuple(sorted([p.clock_a, p.clock_b]))
                pair_map[key] = p

            # Build mismatch lookup
            mismatch_map = {}
            for m in cr_result.mismatches:
                key = tuple(sorted([m.clock_a, m.clock_b]))
                mismatch_map[key] = m

            # Build specified-relation lookup
            spec_map = {}
            for grp in cr_result.existing_groups:
                for (pair_key, grp_type) in grp['pairs']:
                    spec_map[pair_key] = grp_type

            # Render HTML matrix
            html = ['<table style="border-collapse:collapse;font-size:13px">']

            # Header row
            html.append('<tr><td style="padding:6px;font-weight:600"></td>')
            for name in clock_names:
                html.append(f'<td style="padding:6px;font-weight:600;text-align:center;background:#f8f9fa;border:1px solid #dee2e6">{name}</td>')
            html.append('</tr>')

            for i, ca in enumerate(clock_names):
                html.append(f'<tr><td style="padding:6px;font-weight:600;background:#f8f9fa;border:1px solid #dee2e6">{ca}</td>')
                for j, cb in enumerate(clock_names):
                    if i == j:
                        # Diagonal — clock name
                        html.append(f'<td style="padding:6px;text-align:center;border:1px solid #dee2e6;background:#e9ecef;font-weight:600">{ca}</td>')
                    elif i > j:
                        # Lower triangle — skip (mirror of upper)
                        html.append('<td style="padding:4px;border:1px solid #dee2e6"></td>')
                    else:
                        # Upper triangle — relationship
                        key = tuple(sorted([ca, cb]))
                        pair = pair_map.get(key)
                        if pair:
                            mismatch = mismatch_map.get(key)
                            spec_type = spec_map.get(key)

                            # Determine cell color
                            if mismatch:
                                color = "#FEE2E2"  # red — mismatch
                                border = "#EF4444"
                            elif spec_type == pair.inferred_relation:
                                color = "#DCFCE7"  # green — correct
                                border = "#22C55E"
                            elif spec_type:
                                color = "#FEF3C7"  # yellow — maybe OK
                                border = "#F59E0B"
                            elif pair.inferred_relation == "synchronous":
                                color = "#DBEAFE"  # blue — no constraint needed
                                border = "#3B82F6"
                            else:
                                color = "#F3F4F6"  # gray — missing
                                border = "#9CA3AF"

                            rel_abbr = {
                                "asynchronous": "ASYNC",
                                "synchronous": "SYNC",
                                "physically_exclusive": "PHY_EX",
                                "logically_exclusive": "LOG_EX",
                            }.get(pair.inferred_relation, "?")

                            title = f"Inferred: {pair.inferred_relation}\nReason: {pair.reason}"
                            if spec_type:
                                title += f"\nSDC specifies: {spec_type}"
                            if mismatch:
                                title += f"\nMISMATCH: {mismatch.msg[:100]}"

                            html.append(
                                f'<td style="padding:6px;text-align:center;border:2px solid {border};'
                                f'background:{color};cursor:help" title="{title.replace(chr(34), "&quot;")}">'
                                f'{rel_abbr}</td>'
                            )
                html.append('</tr>')
            html.append('</table>')

            st.markdown("".join(html), unsafe_allow_html=True)

            # Legend
            leg1, leg2, leg3, leg4, leg5 = st.columns(5)
            leg1.markdown('<span style="background:#DCFCE7;padding:2px 8px;border-radius:4px;font-size:12px">✅ Correct</span>', unsafe_allow_html=True)
            leg2.markdown('<span style="background:#FEE2E2;padding:2px 8px;border-radius:4px;font-size:12px">🔴 Mismatch</span>', unsafe_allow_html=True)
            leg3.markdown('<span style="background:#DBEAFE;padding:2px 8px;border-radius:4px;font-size:12px">🔵 Sync (no flag)</span>', unsafe_allow_html=True)
            leg4.markdown('<span style="background:#F3F4F6;padding:2px 8px;border-radius:4px;font-size:12px">⬜ Missing</span>', unsafe_allow_html=True)
            leg5.markdown('<span style="background:#FEF3C7;padding:2px 8px;border-radius:4px;font-size:12px">🟡 Needs review</span>', unsafe_allow_html=True)

            st.caption("Hover over cells for details. ASYNC=asynchronous, SYNC=synchronous, PHY_EX=physically exclusive, LOG_EX=logically exclusive.")

            # ── Mismatches ──────────────────────────────────────────────────
            mismatches = [m for m in cr_result.mismatches if m.severity == "warning"]
            if mismatches:
                st.subheader(f"🔴 Mismatches ({len(mismatches)})")
                st.error("These clock relationships are incorrectly specified and may cause SI pessimism or masked timing paths.")
                for m in mismatches:
                    with st.expander(f"🔴 `{m.code}` — {m.clock_a} / {m.clock_b}"):
                        st.markdown(f'<span class="warn-badge">Warning</span>', unsafe_allow_html=True)
                        st.markdown(f"**Specified:** `{m.specified}` → **Expected:** `{m.expected}`")
                        st.markdown(f"**{m.msg}**")

            # ── Missing relationships ──────────────────────────────────────
            missing = [m for m in cr_result.mismatches if m.severity == "info"]
            if missing:
                st.subheader(f"⬜ Missing Constraints ({len(missing)})")
                st.info("These clock pairs have no `set_clock_groups` constraint. Adding one is recommended for clarity.")
                for m in missing:
                    with st.expander(f"⬜ `{m.code}` — {m.clock_a} / {m.clock_b}"):
                        st.markdown(f'<span class="info-badge">Info</span>', unsafe_allow_html=True)
                        st.markdown(f"**Expected:** `{m.expected}`")
                        st.markdown(f"**{m.msg}**")

            # ── All clock pairs table ─────────────────────────────────────
            st.subheader("📋 All Clock Pairs")
            with st.expander(f"View all {len(cr_result.pairs)} pairs"):
                for p in cr_result.pairs:
                    icon = "✅" if p.confidence >= 1.0 else "⚠️"
                    st.markdown(f"{icon} **{p.clock_a}** ↔ **{p.clock_b}**: `{p.inferred_relation}` — {p.reason}")

            # ── Clock definitions ──────────────────────────────────────────
            st.subheader("📄 Clock Definitions")
            with st.expander(f"View {len(cr_result.clocks)} clocks"):
                for c in cr_result.clocks:
                    gen = " (generated)" if c.is_generated else ""
                    master = f" → master: {c.master_clock}" if c.master_clock else ""
                    st.code(f"{c.name}: period={c.period}ns, port={c.source_port}{gen}{master}", language="tcl")

    elif not cr_text:
        st.info("Upload an SDC file or paste text above to analyze clock relationships.")


# ════════════════════════════════════════════════════════════════════════════
# CONSTRAINT COVERAGE TAB
# ════════════════════════════════════════════════════════════════════════════
with tab_coverage:
    st.subheader("📊 Constraint Coverage Analyzer")
    st.caption(
        "Measures which constraint categories are covered vs. missing — "
        "gap analysis for signoff readiness. Identifies what's NOT in your SDC."
    )

    cv_col_up, cv_col_paste = st.columns([1, 2])
    with cv_col_up:
        cv_uploaded = st.file_uploader("Upload .sdc / .tcl / .txt", type=["sdc", "tcl", "txt"], key="cv_upload")
    with cv_col_paste:
        cv_pasted = st.text_area(
            "Or paste SDC text here", height=120,
            placeholder=(
                "set sdc_version 2.2\n"
                "set_units -time ns -capacitance pF\n"
                "create_clock -name clk -period 10.0 [get_ports clk]\n"
                "set_input_delay 2.0 -clock clk [all_inputs]\n"
                "..."
            ),
            key="cv_paste",
        )

    cv_text = None
    if cv_uploaded:
        cv_text = cv_uploaded.read().decode("utf-8", errors="replace")
    elif cv_pasted.strip():
        cv_text = cv_pasted

    cv_netlist = _netlist_upload_widget("coverage")

    if cv_text and st.button("📊 Analyze Coverage", type="primary", use_container_width=True, key="cv_analyze_btn"):
        with st.spinner("Analyzing constraint coverage..."):
            cv_result = parse_sdc_coverage(cv_text)
            cv_design_cov = analyze_coverage(cv_text, cv_netlist) if cv_netlist is not None else None

        if not cv_result.categories:
            st.warning("No constraint categories found.")
        else:
            st.divider()

            # ── Overall score ────────────────────────────────────────────────
            score = cv_result.score
            if score >= 80:
                score_color = "#059669"
                score_label = "Good"
            elif score >= 50:
                score_color = "#d97706"
                score_label = "Needs Work"
            else:
                score_color = "#dc2626"
                score_label = "Incomplete"

            st.markdown(
                f'<div style="text-align:center;margin:12px 0">'
                f'<span style="font-size:56px;font-weight:800;color:{score_color}">{score:.1f}%</span>'
                f'<br><span style="font-size:14px;color:#6b7280">Constraint Coverage — {cv_result.total_present} of {cv_result.total_items} items present</span>'
                f'</div>',
                unsafe_allow_html=True,
            )

            # ── Trust disclosure — coverage is a gap analysis, not correctness ──
            st.info(
                "Coverage is NOT correctness — a high score means the constraint categories "
                "are present, not that timing will pass. Verify each finding and run STA."
            )

            # ── Summary metrics ─────────────────────────────────────────────
            mc1, mc2, mc3, mc4 = st.columns(4)
            mc1.metric("📊 Coverage", f"{score:.0f}%")
            mc2.metric("✅ Present", cv_result.total_present)
            mc3.metric("❌ Missing", cv_result.total_missing)
            mc4.metric("📁 Categories", len(cv_result.categories))

            # ── Download the coverage evidence ───────────────────────────────
            st.download_button(
                "⬇️ Download coverage JSON",
                data=json.dumps({
                    "gap_analysis": _jsonable(cv_result),
                    "design_coverage": _jsonable(cv_design_cov) if cv_design_cov is not None else None,
                }, indent=2, ensure_ascii=False),
                file_name="coverage_evidence.json",
                mime="application/json",
                use_container_width=True,
                key="coverage_dl",
            )

            # ── Category cards ──────────────────────────────────────────────
            for cat in cv_result.categories:
                bar_color = "#059669" if cat.score >= 80 else "#d97706" if cat.score >= 50 else "#dc2626"
                with st.expander(f"{cat.icon} {cat.name} — {cat.score:.0f}% ({cat.covered}/{cat.total})", expanded=(cat.score < 80)):
                    # Progress bar
                    st.markdown(
                        f'<div style="background:#e5e7eb;border-radius:6px;height:12px;margin-bottom:12px">'
                        f'<div style="background:{bar_color};height:12px;border-radius:6px;width:{cat.score:.0f}%"></div>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )

                    # Items table
                    for item in cat.items:
                        if item.present:
                            icon = "✅"
                            color = "#059669"
                        elif item.is_critical:
                            icon = "🔴"
                            color = "#dc2626"
                        else:
                            icon = "❌"
                            color = "#6b7280"

                        st.markdown(
                            f'<span style="color:{color};font-weight:600">{icon}</span> '
                            f'<span style="font-size:13px">{item.name}</span>'
                            f' <span style="color:#6b7280;font-size:12px">{item.detail}</span>',
                            unsafe_allow_html=True,
                        )

            # ── Real-Design Port Coverage (only if a netlist was supplied) ──
            if cv_design_cov is not None:
                st.divider()
                st.subheader("🧬 Real-Design Port Coverage")
                st.caption(
                    "Coverage against the actual ports in your netlist, with structural evidence "
                    "per port — catches unconstrained real pins that a syntax-only pass can't see, "
                    "and avoids false positives on ports the design shows are clocks/resets by "
                    "how they actually connect."
                )
                all_ports = cv_design_cov.inputs + cv_design_cov.outputs
                constrained_n = sum(1 for p in all_ports if p.status == "CONSTRAINED")
                exempt_n = sum(1 for p in all_ports if p.status == "EXEMPT")
                unconstrained = [p for p in all_ports if p.status == "UNCONSTRAINED"]
                unknown = [p for p in all_ports if p.status == "UNKNOWN"]
                scoreable = len(all_ports) - exempt_n
                real_score = ((constrained_n) / scoreable * 100) if scoreable else 100.0

                rc1, rc2, rc3, rc4 = st.columns(4)
                rc1.metric("Real I/O Coverage", f"{real_score:.0f}%")
                rc2.metric("Ports in netlist", len(all_ports))
                rc3.metric("Unconstrained", len(unconstrained))
                rc4.metric("Unknown / ambiguous", len(unknown))

                if unconstrained:
                    with st.expander(f"⚠️ Unconstrained real ports ({len(unconstrained)})", expanded=True):
                        for p in unconstrained:
                            st.markdown(f"**{p.name}** ({p.direction}, {p.port_class}) — {p.evidence}")
                if unknown:
                    with st.expander(f"🔵 Unknown / ambiguous ports ({len(unknown)})"):
                        st.caption("No structural or naming evidence either way — reviewed manually, not guessed.")
                        for p in unknown:
                            st.markdown(f"**{p.name}** ({p.direction}) — {p.evidence}")
                if not unconstrained and not unknown:
                    st.success("✅ Every real I/O port in the netlist is constrained or structurally exempt.")

                if cv_design_cov.clocks:
                    with st.expander(f"🕐 Clock coverage ({len(cv_design_cov.clocks)})"):
                        for c in cv_design_cov.clocks:
                            resolved = "✅ resolved" if c.structurally_resolved else "⚠️ unresolved target"
                            st.markdown(f"**{c.name}** — period {c.period}ns, {resolved}, status: {c.status}")

            # ── Missing items summary ───────────────────────────────────────
            missing_items = []
            for cat in cv_result.categories:
                for item in cat.items:
                    if not item.present:
                        missing_items.append((cat.name, cat.icon, item))

            if missing_items:
                st.subheader(f"⚠️ Missing Items ({len(missing_items)})")
                st.info("These constraints are not defined in your SDC. Critical items (🔴) should be added before signoff.")

                for cat_name, cat_icon, item in missing_items:
                    crit = "🔴" if item.is_critical else "⚪"
                    st.markdown(
                        f"{crit} **{cat_name}** — {item.name}"
                        f"  \n> {item.detail}",
                    )

            # ── Download HTML report ────────────────────────────────────────
            st.divider()
            from reporter import generate_coverage_report
            cov_html = generate_coverage_report(cv_result, "coverage_report")
            st.download_button(
                "📥 Download HTML Report",
                data=cov_html,
                file_name="sdc_coverage_report.html",
                mime="text/html",
                use_container_width=True,
            )

    elif not cv_text:
        st.info("Upload an SDC file or paste text above to analyze constraint coverage.")


# ════════════════════════════════════════════════════════════════════════════
# CONSTRAINT INTERACTIONS TAB
# ════════════════════════════════════════════════════════════════════════════
with tab_interactions:
    st.subheader("🔗 Constraint Interactions")
    st.caption(
        "Finds duplicate, overriding, and contradictory constraints within a single SDC — "
        "the bugs that live *between* commands, not inside any one of them. Block-level scope."
    )

    ia_col_up, ia_col_paste = st.columns([1, 2])
    with ia_col_up:
        ia_uploaded = st.file_uploader("Upload .sdc / .tcl / .txt", type=["sdc", "tcl", "txt"], key="ia_upload")
    with ia_col_paste:
        ia_pasted = st.text_area(
            "Or paste SDC text here", height=140,
            placeholder=(
                "create_clock -name clk -period 5.0 [get_ports clk]\n"
                "set_clock_uncertainty -setup 0.15 [get_clocks clk]\n"
                "set_clock_uncertainty -setup 0.15 [get_clocks clk]\n"
                "set_max_delay 2.0 -from [get_ports data_in]\n"
                "set_min_delay 3.0 -from [get_ports data_in]\n"
            ),
            key="ia_paste",
        )

    ia_text = None
    if ia_uploaded:
        ia_text = ia_uploaded.read().decode("utf-8", errors="replace")
    elif ia_pasted.strip():
        ia_text = ia_pasted

    ia_netlist = _netlist_upload_widget("interactions")

    if ia_text and st.button("🔗 Analyze Interactions", type="primary", use_container_width=True, key="ia_analyze_btn"):
        with st.spinner("Analyzing constraint interactions..."):
            ia_result = analyze_interactions(ia_text, ia_netlist)

        st.divider()
        cats = {}
        for f in ia_result.findings:
            cats.setdefault(f["category"], []).append(f)

        ic1, ic2, ic3, ic4 = st.columns(4)
        ic1.metric("Total findings", len(ia_result.findings))
        ic2.metric("🔴 Conflicts", len(cats.get("DEFINITE_CONFLICT", [])) + len(cats.get("POSSIBLE_CONFLICT", [])))
        ic3.metric("🟡 Overrides", len(cats.get("OVERRIDE", [])))
        ic4.metric("🔵 Duplicates", len(cats.get("EXACT_DUPLICATE", [])) + len(cats.get("SEMANTIC_DUPLICATE", [])))

        # ── Download the interactions result ─────────────────────────────────
        st.download_button(
            "⬇️ Download interactions JSON",
            data=json.dumps(ia_result.to_dict() if hasattr(ia_result, "to_dict") else _jsonable(ia_result),
                            indent=2, ensure_ascii=False),
            file_name="interactions_evidence.json",
            mime="application/json",
            use_container_width=True,
            key="interactions_dl",
        )

        if not ia_result.findings:
            st.success("✅ No duplicate, overriding, or contradictory constraints found.")
        else:
            sev_icon = {"error": "🔴", "warning": "🟡", "info": "🔵"}
            for f in ia_result.findings:
                icon = sev_icon.get(f["severity"], "⚪")
                with st.expander(f"{icon} `{f['code']}` — {f['category'].replace('_', ' ').title()} (lines {f['line2']}↔{f['line']})"):
                    badge_cls = {"error": "err-badge", "warning": "warn-badge", "info": "info-badge"}.get(f["severity"], "info-badge")
                    st.markdown(f'<span class="{badge_cls}">{f["severity"].title()}</span>', unsafe_allow_html=True)
                    st.write(f["msg"])
                    st.caption(f"Command: `{f['command']}` · Confidence: {f['confidence']}")

        if ia_result.legal_multiples:
            with st.expander(f"ℹ️ Legal multiple-constraint patterns detected ({len(ia_result.legal_multiples)})"):
                st.caption("Multiple constraints on the same object that are valid by SDC semantics (e.g. -add clocks) — not flagged as findings.")
                for lm in ia_result.legal_multiples:
                    st.write(lm)
    elif not ia_text:
        st.info("Upload an SDC file or paste text above to analyze constraint interactions.")


# ════════════════════════════════════════════════════════════════════════════
# READINESS TAB
# ════════════════════════════════════════════════════════════════════════════
with tab_readiness:
    st.subheader("✅ Constraint Readiness")
    st.caption(
        "Aggregates the Checker's own findings into a signoff-readiness verdict across 7 "
        "dimensions (Clocks, I/O, Exceptions, Coverage, Consistency, Analysis Trust, Design Context). "
        "READY ≠ STA signoff — this is a pre-STA quality gate, not a timing tool."
    )

    rd_col_up, rd_col_paste = st.columns([1, 2])
    with rd_col_up:
        rd_uploaded = st.file_uploader("Upload .sdc / .tcl / .txt", type=["sdc", "tcl", "txt"], key="rd_upload")
    with rd_col_paste:
        rd_pasted = st.text_area(
            "Or paste SDC text here", height=140,
            placeholder=(
                "set sdc_version 2.2\n"
                "create_clock -name clk -period 5.0 [get_ports clk]\n"
                "..."
            ),
            key="rd_paste",
        )

    rd_text = None
    if rd_uploaded:
        rd_text = rd_uploaded.read().decode("utf-8", errors="replace")
    elif rd_pasted.strip():
        rd_text = rd_pasted

    if rd_text and st.button("✅ Assess Readiness", type="primary", use_container_width=True, key="rd_analyze_btn"):
        with st.spinner("Aggregating readiness evidence..."):
            rd_check_result = check_sdc(rd_text)
            rd_result = analyze_readiness(rd_check_result)

        st.divider()

        verdict_style = {
            "READY": ("success", "✅"),
            "READY_WITH_ADVISORIES": ("success", "✅"),
            "REVIEW_REQUIRED": ("warning", "🟡"),
            "BLOCKED": ("error", "🔴"),
            "INSUFFICIENT_CONTEXT": ("info", "🔵"),
        }
        style, icon = verdict_style.get(rd_result.overall, ("info", "⚪"))
        getattr(st, style)(f"{icon} **Overall: {rd_result.overall.replace('_', ' ').title()}** · mode: {rd_result.mode}")

        rc1, rc2, rc3 = st.columns(3)
        rc1.metric("🔴 Blockers", len(rd_result.blockers))
        rc2.metric("🟡 Review items", len(rd_result.review_items))
        rc3.metric("🔵 Advisories", len(rd_result.advisories))

        # ── Download the readiness evidence ──────────────────────────────────
        st.download_button(
            "⬇️ Download readiness JSON",
            data=json.dumps(rd_result.to_dict() if hasattr(rd_result, "to_dict") else _jsonable(rd_result),
                            indent=2, ensure_ascii=False),
            file_name="readiness_evidence.json",
            mime="application/json",
            use_container_width=True,
            key="readiness_dl",
        )

        st.subheader("📐 Readiness Dimensions")
        for dim_name, evidence in rd_result.dimensions.items():
            dim_icon = {
                "READY": "✅", "READY_WITH_ADVISORIES": "✅", "REVIEW_REQUIRED": "🟡",
                "BLOCKED": "🔴", "INSUFFICIENT_CONTEXT": "🔵", "NOT_APPLICABLE": "⚪",
            }.get(evidence.status, "⚪")
            with st.expander(f"{dim_icon} {dim_name} — {evidence.status.replace('_', ' ').title()}"):
                if evidence.summary:
                    st.caption(evidence.summary)
                for f in evidence.findings:
                    sev_icon = {"error": "🔴", "warning": "🟡", "info": "🔵"}.get(f.severity, "⚪")
                    st.markdown(f"{sev_icon} `{f.code}` — {f.msg}")
                    if f.action:
                        st.caption(f"Suggested action: {f.action} (priority {f.priority})")

        if rd_result.actions:
            st.subheader("🎯 Prioritized Actions")
            for a in rd_result.actions:
                st.markdown(f"**[{a['priority']}] {a['category'].replace('_', ' ').title()}** — {a['count']} finding(s): {', '.join(a['evidence'])}")

        if rd_result.notes:
            with st.expander("📝 Notes"):
                for n in rd_result.notes:
                    st.write(n)
    elif not rd_text:
        st.info("Upload an SDC file or paste text above to assess constraint readiness.")


# ════════════════════════════════════════════════════════════════════════════
# LINTER TAB
# ════════════════════════════════════════════════════════════════════════════
with tab_linter:
    from ui.tab_linter import render as render_linter
    render_linter()


# ════════════════════════════════════════════════════════════════════════════
# CONVERTER TAB
# ════════════════════════════════════════════════════════════════════════════
with tab_converter:
    from ui.tab_converter import render as render_converter
    render_converter()


# ════════════════════════════════════════════════════════════════════════════
# RULES REFERENCE TAB
# ════════════════════════════════════════════════════════════════════════════
with tab_rules_ref:
    from ui.tab_rules import render as render_rules
    render_rules()


# ════════════════════════════════════════════════════════════════════════════
# BUDGET TAB
# ════════════════════════════════════════════════════════════════════════════
with tab_budget:
    import json as _json
    import pathlib as _pathlib
    import tempfile as _tempfile

    from io_budget import (
        format_budget_report, generate_budget_sdcs, load_budget_manifest,
        validate_io_budgets,
    )
    from rta.engine.budget.budget_html import render_budget_html

    st.subheader("I/O Budget")
    st.caption(
        "Validate hierarchical block-to-block and block-to-pad I/O timing budgets "
        "across MMMC scenarios, and synthesize per-block SDC templates."
    )

    _demo_manifest = _os.path.join(_ROOT, "rta", "examples", "budget_demo", "io_budget.json")
    _demo_fileset = _os.path.join(_ROOT, "rta", "examples", "budget_demo", "rtl_fileset.json")

    _src_mode = st.radio(
        "Manifest source", ["Bundled demo", "Upload / paste"],
        horizontal=True, key="budget_source_mode",
    )

    _manifest_text = None
    _manifest_name = "io_budget.json"
    _block_files = []
    _demo_path = None

    if _src_mode == "Bundled demo":
        if _os.path.exists(_demo_manifest):
            st.caption(f"Using the shipped demo: `{_demo_manifest}`")
            _demo_path = _demo_manifest
        else:
            st.error("Bundled demo manifest not found in this installation.")
    else:
        _b_left, _b_right = st.columns([1, 2])
        with _b_left:
            _mf = st.file_uploader(
                "Upload io_budget.json / .yaml", type=["json", "yaml", "yml"],
                key="budget_manifest_upload",
            )
            _block_files = st.file_uploader(
                "Upload the referenced block .sdc files", type=["sdc", "tcl", "txt"],
                accept_multiple_files=True, key="budget_block_sdcs",
            ) or []
        with _b_right:
            _pasted_manifest = st.text_area(
                "Or paste manifest JSON / YAML", height=150, key="budget_manifest_paste",
                placeholder='{"chip": "demo_soc", "blocks": {"blk_tx": "sdcs/blk_tx.sdc"}, "interfaces": [...]}',
            )
        if _mf:
            _manifest_text = _mf.read().decode("utf-8-sig", errors="replace")
            _manifest_name = _mf.name
        elif _pasted_manifest.strip():
            _manifest_text = _pasted_manifest

    _o1, _o2, _o3 = st.columns(3)
    with _o1:
        _scenario_mode = st.selectbox(
            "Scenarios", ["all", "standard (4-corner MMMC)"], key="budget_scenario_mode"
        )
    with _o2:
        _check_cdc = st.checkbox("CDC validation", value=False, key="budget_check_cdc_flag")
    with _o3:
        _gen_sdcs = st.checkbox("Also generate block SDCs", value=False, key="budget_gen_sdcs_flag")

    if st.button("▶ Validate Budget", type="primary", key="run_budget_validation"):
        try:
            with _tempfile.TemporaryDirectory() as _td:
                if _demo_path:
                    _mpath = _demo_path
                else:
                    if not _manifest_text:
                        st.info("Upload or paste a budget manifest first.")
                        raise StopIteration
                    try:
                        _mdata = _json.loads(_manifest_text)
                    except Exception:
                        import yaml
                        _mdata = yaml.safe_load(_manifest_text)
                    _by_name = {}
                    for _uf in _block_files:
                        _by_name[_pathlib.Path(_uf.name).name] = _uf.read()
                    for _bname, _bpath in ((_mdata or {}).get("blocks") or {}).items():
                        _rel = _pathlib.Path(str(_bpath))
                        _content = _by_name.get(_rel.name)
                        if _content is None:
                            continue
                        _target = _pathlib.Path(_td) / _rel
                        _target.parent.mkdir(parents=True, exist_ok=True)
                        _target.write_bytes(_content)
                    _mpath = _os.path.join(_td, _manifest_name)
                    with open(_mpath, "w", encoding="utf-8") as _fh:
                        _fh.write(_manifest_text)

                _manifest = load_budget_manifest(_mpath)
                _required = (
                    ["functional_ss_slow", "functional_ff_fast", "scan_ss_slow", "scan_ff_fast"]
                    if _scenario_mode.startswith("standard") else None
                )
                _report = validate_io_budgets(
                    _manifest, required_scenarios=_required, check_cdc=_check_cdc
                )
                _findings = []
                for _f in getattr(_report, "findings", []) or []:
                    _findings.append({
                        "code": str(getattr(_f, "code", "")),
                        "severity": str(getattr(_f, "severity", "error")),
                        "interface": str(getattr(_f, "interface", "") or ""),
                        "scenario": str(getattr(_f, "scenario", "") or ""),
                        "message": str(getattr(_f, "message", "") or ""),
                    })
                _scen_rows = []
                for _sname, _sdef in (getattr(_manifest, "scenarios", {}) or {}).items():
                    if isinstance(_sdef, dict):
                        _scen_rows.append({"scenario": _sname, **_sdef})
                    else:
                        _scen_rows.append({
                            "scenario": _sname,
                            "mode": getattr(_sdef, "mode", ""),
                            "corner": getattr(_sdef, "corner", ""),
                            "check": getattr(_sdef, "check", ""),
                        })
                _gen_written = None
                if _gen_sdcs:
                    _outdir = _os.path.join(_td, "sdcs")
                    _gen_written = generate_budget_sdcs(_manifest, _outdir, per_scenario=True)
                st.session_state["budget_result"] = {
                    "summary": _report.to_dict().get("summary", {}),
                    "text": format_budget_report(_report, "text"),
                    "json": format_budget_report(_report, "json"),
                    "csv": format_budget_report(_report, "csv"),
                    "html": render_budget_html(
                        _manifest, _report, manifest_path=_mpath,
                        chip=getattr(_manifest, "chip", "") or "",
                    ),
                    "findings": _findings,
                    "scenarios": _scen_rows,
                    "generated": _gen_written,
                }
        except StopIteration:
            pass
        except Exception as _exc:
            st.error(f"Budget validation failed: {_exc}")

    _res = st.session_state.get("budget_result")
    if _res:
        _sum = _res["summary"]
        _k1, _k2, _k3, _k4 = st.columns(4)
        _k1.metric("Scenarios passed", f"{_sum.get('passed_checks', 0)}/{_sum.get('total_checks', 0)}")
        _k2.metric("Errors", _sum.get("active_errors", 0))
        _k3.metric("Warnings", _sum.get("warnings", 0))
        _k4.metric("Waived", _sum.get("waived", 0))
        st.code(_res["text"], language="text")
        _d1, _d2, _d3 = st.columns(3)
        _d1.download_button("⬇ JSON", _res["json"], file_name="budget_report.json",
                            mime="application/json", key="dl_budget_json")
        _d2.download_button("⬇ CSV", _res["csv"], file_name="budget_report.csv",
                            mime="text/csv", key="dl_budget_csv")
        _d3.download_button("⬇ HTML", _res["html"], file_name="budget_report.html",
                            mime="text/html", key="dl_budget_html")
        if _res["scenarios"]:
            with st.expander(f"🔲 Corner matrix ({len(_res['scenarios'])} scenario(s))", expanded=False):
                st.table(_res["scenarios"])
        if _res["findings"]:
            _sev_all = sorted({f["severity"] for f in _res["findings"]})
            _f1, _f2 = st.columns([2, 1])
            with _f2:
                _sev_sel = st.multiselect("Severity", _sev_all, default=_sev_all,
                                          key="budget_sev_filter")
            with _f1:
                _query = st.text_input("Filter findings (code, interface, message)",
                                       key="budget_find_q")
            _rows = [
                f for f in _res["findings"]
                if f["severity"] in _sev_sel
                and (not _query or _query.lower() in
                     f"{f['code']} {f['interface']} {f['scenario']} {f['message']}".lower())
            ]
            st.caption(f"{len(_rows)} of {len(_res['findings'])} finding(s)")
            st.dataframe(_rows, use_container_width=True, hide_index=True)
        if _res.get("generated"):
            st.success(f"Generated {len(_res['generated'])} block SDC artifact(s) under `sdcs/`.")
            st.json(_res["generated"])


# ════════════════════════════════════════════════════════════════════════════
# BENCHMARKS TAB
# ════════════════════════════════════════════════════════════════════════════
with tab_benchmarks:
    st.subheader("Benchmarks")
    st.caption(
        f"Real-design evidence · Ṛta v{APP_VERSION} · four unrelated open-source cores · "
        "Windows · Python 3.12"
    )
    _bm = st.columns(4)
    _bm[0].metric("Real cores", "4")
    _bm[1].metric("Budget checks", "2592")
    _bm[2].metric("Designs with SDC errors", "2")
    _bm[3].metric("Tool crashes", "0")

    st.markdown("##### SDC validation")
    st.table([
        {"Design": "dynamic_node", "Top": "dynamic_node_top_wrap", "Clock": "2.0 ns", "Errors": 692, "Warnings": 2, "Readiness": "BLOCKED"},
        {"Design": "tpu", "Top": "tpu", "Clock": "1.0 ns", "Errors": 0, "Warnings": 4, "Readiness": "REVIEW_REQUIRED"},
        {"Design": "tinyRocket", "Top": "RocketTile", "Clock": "1.2 ns", "Errors": 2, "Warnings": 1, "Readiness": "BLOCKED"},
        {"Design": "jpeg", "Top": "jpeg_encoder", "Clock": "1.0 ns", "Errors": 0, "Warnings": 4, "Readiness": "REVIEW_REQUIRED"},
    ])

    st.markdown("##### I/O budget (pad-block, 4-corner MMMC)")
    st.table([
        {"Design": "dynamic_node", "Interfaces": 16, "Scenario checks": 64, "Result": "PASS"},
        {"Design": "tpu", "Interfaces": 2, "Scenario checks": 8, "Result": "PASS"},
        {"Design": "tinyRocket", "Interfaces": 624, "Scenario checks": 2496, "Result": "PASS"},
        {"Design": "jpeg", "Interfaces": 6, "Scenario checks": 24, "Result": "PASS"},
    ])

    st.caption(
        "dynamic_node and tinyRocket fail on real properties of their upstream SDCs "
        "(I/O delays exceeding the 2.0 ns clock; no input/output delays), not tool failures. "
        "Raw transcripts and the reproduction script: benchmarks/real_design_evaluation_204/."
    )



