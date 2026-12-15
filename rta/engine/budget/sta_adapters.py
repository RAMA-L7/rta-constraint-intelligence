"""Import adapters for real PrimeTime, Tempus, and OpenSTA timing reports.

Converts raw static timing analysis text reports from:
  - Synopsys PrimeTime (``report_timing``)
  - Cadence Tempus (``report_timing``)
  - OpenSTA (``report_checks``)

into validated ``StaFeedbackRecord`` documents matching the canonical
``sta_feedback.json`` schema consumed by ``rta budget update-from-sta``.

All parsing is deterministic (regex + finite state per path block, no LLMs).
STA feedback proposals adjust I/O-budget contracts only and never substitute
for full-chip STA signoff.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from io_budget import (
        STANDARD_SCENARIO_MATRIX,
        BudgetInterface,
        BudgetManifest,
        _ports_match,
    )
    from sta_feedback import (
        StaFeedbackError,
        StaFeedbackRecord,
        load_sta_feedback,
        validate_sta_feedback_data,
    )
except ImportError:  # pragma: no cover
    from rta.engine.budget.io_budget import (
        STANDARD_SCENARIO_MATRIX,
        BudgetInterface,
        BudgetManifest,
        _ports_match,
    )
    from rta.engine.budget.sta_feedback import (
        StaFeedbackError,
        StaFeedbackRecord,
        load_sta_feedback,
        validate_sta_feedback_data,
    )


VALID_STA_TOOLS = ("auto", "primetime", "tempus", "opensta", "json")


class StaAdapterError(StaFeedbackError):
    """Raised when an external STA timing report cannot be parsed or mapped."""


@dataclass(frozen=True)
class ParsedStaPath:
    """Normalized timing path extracted from PrimeTime, Tempus, or OpenSTA output."""

    tool: str               # "primetime" | "tempus" | "opensta"
    startpoint: str
    endpoint: str
    port: str
    direction: str          # "input" | "output" | ""
    clock: str
    check_type: str         # "setup" | "hold"
    arrival_ns: float
    required_ns: float
    slack_ns: float
    scenario: str = ""
    design: str = ""
    source_report: str = ""
    line: int = 0

    @property
    def worst_path(self) -> str:
        if self.startpoint and self.endpoint:
            return f"{self.startpoint} -> {self.endpoint}"
        return self.endpoint or self.startpoint or self.port


@dataclass
class ParseDetail:
    """Detailed parse result carrying paths, warnings, and unsupported constructs."""

    tool: str
    source_file: str
    paths: List[ParsedStaPath]
    warnings: List[Dict[str, Any]]
    unsupported_constructs: List[Dict[str, Any]]


def _diag_entry(
    *,
    file: str = "",
    line: int = 0,
    tool: str = "",
    scenario: str = "",
    interface: str = "",
    port: str = "",
    reason: str = "",
    construct: str = "",
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "file": file,
        "line": line,
        "tool": tool,
        "scenario": scenario,
        "interface": interface,
        "port": port,
        "reason": reason,
    }
    if construct:
        out["construct"] = construct
    return out


def _infer_corner_from_text(chunk: str) -> str:
    """Infer scenario hint from Operating Conditions / Corner directives."""
    m = re.search(r"^\s*(?:Operating\s+Conditions|Corner|Library)\s*:\s*(\S+)", chunk, re.M | re.I)
    if not m:
        return ""
    tok = m.group(1).strip().lower()
    if "scan" in tok and "ff" in tok:
        return "scan_ff_fast"
    if "scan" in tok and "ss" in tok:
        return "scan_ss_slow"
    if "ff" in tok or "fast" in tok or "min" in tok:
        return "functional_ff_fast"
    if "ss" in tok or "slow" in tok or "max" in tok:
        return "functional_ss_slow"
    return ""


def _scan_sta_unsupported(chunk: str, *, file: str, line: int, tool: str, scenario: str, port: str) -> List[Dict[str, Any]]:
    hits: List[Dict[str, Any]] = []
    checks = [
        ("time_borrowing", re.compile(r"\btime\s+borrowed\s+from\b", re.I),
         "Latch time borrowing present; arrival/required treated deterministically as reported"),
        ("crpr_derate", re.compile(r"\bclock\s+reconvergence\s+pessimism\b|\bCRPR\b", re.I),
         "CRPR adjustment present in path report"),
        ("aocv_pocv", re.compile(r"\b(?:AOCV|POCV|sigma)\s+derate\b", re.I),
         "Statistical/path-based OCV derate annotation present"),
    ]
    for kind, rx, msg in checks:
        if rx.search(chunk):
            hits.append(_diag_entry(
                file=file,
                line=line,
                tool=tool,
                scenario=scenario,
                interface="",
                port=port,
                reason=msg,
                construct=kind,
            ))
    return hits


# ── Format detection ─────────────────────────────────────────────────────────

def detect_sta_tool(text: str, source_name: str = "") -> str:
    """Heuristically identify PrimeTime, Tempus, OpenSTA, or JSON STA feedback."""
    stripped = text.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        return "json"

    has_tempus = bool(
        re.search(r"^\s*Path\s+\d+\s*:\s*(?:MET|VIOLATED)\b", text, re.M)
        or re.search(r"^\s*Beginpoint\s*:", text, re.M)
        or re.search(r"^\s*Analysis\s+View\s*:", text, re.M)
        or re.search(r"^\s*=\s*Slack\s+Time\s+", text, re.M)
        or re.search(r"^\s*Path\s+Check\s+View\s+Beginpoint\s+Endpoint\s+Arrival\s+Required\s+Slack\b", text, re.M)
    )
    if has_tempus:
        return "tempus"

    has_opensta_cols = bool(re.search(r"^\s*Delay\s+Time\s+Description\s*$", text, re.M))
    has_opensta_row = bool(
        re.search(r"^\s*[+-]?\d+(?:\.\d+)?\s+data\s+(?:arrival|required)\s+time\s*$", text, re.M)
        or re.search(r"^\s*[+-]?\d+(?:\.\d+)?\s+slack\s+\((?:MET|VIOLATED|unconstrained)\)\s*$", text, re.M)
    )
    if has_opensta_cols or has_opensta_row:
        return "opensta"

    has_pt = bool(
        re.search(r"^\s*Report\s*:\s*timing\b", text, re.M)
        or re.search(r"^\s*Endpoint\s+Path\s+Delay\s+Path\s+Required\s+Slack\b", text, re.M)
        or re.search(r"^\s*data\s+arrival\s+time\s+[+-]?\d", text, re.M)
        or re.search(r"^\s*slack\s+\((?:MET|VIOLATED)\)\s+[+-]?\d", text, re.M)
    )
    if has_pt:
        return "primetime"

    if re.search(r"^\s*Startpoint\s*:", text, re.M) and re.search(r"^\s*Endpoint\s*:", text, re.M):
        return "primetime"

    raise StaAdapterError(
        f"[IOB-STA-FORMAT] file='{source_name or '<input>'}' line=1 tool='auto' "
        f"scenario='-' interface='-' port='-' "
        f"reason='unrecognized STA report format; expected PrimeTime, Tempus, OpenSTA, or JSON (or pass --sta-tool explicitly)'"
    )


# ── Shared port / edge cleanup helpers ───────────────────────────────────────

def _clean_point_name(raw: str) -> str:
    """Strip inline clock/port parenthetical comments from a Startpoint/Endpoint string."""
    s = raw.strip()
    s = re.sub(r"\s*\([^)]*\)\s*$", "", s).strip()
    return s


def _infer_point_clock(block_text: str) -> str:
    for rx in (
        re.compile(r"\bclocked\s+by\s+([A-Za-z_]\w*)", re.I),
        re.compile(r"\bchecked\s+with\s+.*?\bof\s+'([^']+)'", re.I),
        re.compile(r"\btriggered\s+by\s+.*?\bof\s+'([^']+)'", re.I),
    ):
        m = rx.search(block_text)
        if m:
            return m.group(1).strip()
    return ""


def _infer_io_port_and_dir(
    sp_block: str,
    ep_block: str,
    sp_name: str,
    ep_name: str,
) -> Tuple[str, str]:
    """Infer external I/O port name and direction ('input' or 'output')."""
    if re.search(r"\boutput\s+port\b", ep_block, re.I) or re.search(r"\(out\)\b", ep_block, re.I):
        return ep_name, "output"
    if re.search(r"\binput\s+port\b", sp_block, re.I) or re.search(r"\(in\)\b", sp_block, re.I):
        return sp_name, "input"
    if re.search(r"\boutput\s+external\s+delay\b", ep_block + "\n" + sp_block, re.I):
        return ep_name, "output"
    if re.search(r"\binput\s+external\s+delay\b", ep_block + "\n" + sp_block, re.I):
        return sp_name, "input"
    # Fallback heuristic: scalar top port has no hierarchical '/' separator
    if ep_name and "/" not in ep_name and ("/" in sp_name or not sp_name):
        return ep_name, "output"
    if sp_name and "/" not in sp_name and ("/" in ep_name or not ep_name):
        return sp_name, "input"
    return ep_name or sp_name, ""


# ── PrimeTime parser ─────────────────────────────────────────────────────────

def _parse_primetime_summary_table(
    lines: List[str],
    *,
    source_report: str,
    default_design: str,
    default_scen: str,
    default_check: str,
    unsupported: List[Dict[str, Any]],
) -> List[ParsedStaPath]:
    """Parse PrimeTime tabular summary lines (``Endpoint Path Delay Path Required Slack``)."""
    paths: List[ParsedStaPath] = []
    cur_scen = default_scen
    cur_check = default_check
    in_table = False
    row_rx = re.compile(
        r"^\s*(\S+)\s+\(([^)]+)\)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)(?:\s+\((MET|VIOLATED)\))?\s*$"
    )
    for idx, ln in enumerate(lines):
        m_sc = re.match(r"^\s*Scenario\s*:\s*(\S+)", ln)
        if m_sc:
            cur_scen = m_sc.group(1).strip()
            continue
        op_sc = _infer_corner_from_text(ln)
        if op_sc:
            cur_scen = op_sc
        if re.match(r"^\s*-delay_type\s+min\b", ln, re.I) or re.match(r"^\s*Path\s+Type\s*:\s*min\b", ln, re.I):
            cur_check = "hold"
        if re.match(r"^\s*Endpoint\s+Path\s+Delay\s+Path\s+Required\s+Slack\b", ln):
            in_table = True
            continue
        if not in_table or re.match(r"^\s*-{5,}\s*$", ln):
            continue
        m = row_rx.match(ln)
        if not m:
            continue
        ep = m.group(1).strip()
        meta_tok = m.group(2).strip()
        arr_v = float(m.group(3))
        req_v = float(m.group(4))
        slk_v = float(m.group(5))
        clk = ""
        direction = ""
        for part in meta_tok.split(","):
            pt = part.strip()
            if pt.lower() in ("in", "input"):
                direction = "input"
            elif pt.lower() in ("out", "output"):
                direction = "output"
            elif not clk:
                clk = pt
        if not direction:
            direction = "output" if "/" not in ep else "input"
        unsupported.append(_diag_entry(
            file=source_report,
            line=idx + 1,
            tool="primetime",
            scenario=cur_scen,
            interface="",
            port=ep,
            reason="PrimeTime summary table lacks detailed Launch/Capture Startpoint path",
            construct="summary_table",
        ))
        paths.append(
            ParsedStaPath(
                tool="primetime",
                startpoint="(summary)",
                endpoint=ep,
                port=ep,
                direction=direction,
                clock=clk,
                check_type=cur_check,
                arrival_ns=arr_v,
                required_ns=req_v,
                slack_ns=slk_v,
                scenario=cur_scen,
                design=default_design,
                source_report=source_report,
                line=idx + 1,
            )
        )
    return paths


def parse_primetime_detailed(text: str, source_report: str = "") -> ParseDetail:
    """Parse Synopsys PrimeTime ``report_timing`` output with warnings & unsupported constructs."""
    design_m = re.search(r"^\s*Design\s*:\s*(\S+)", text, re.M)
    default_design = design_m.group(1).strip() if design_m else ""
    scen_hdr_m = re.search(r"^\s*Scenario\s*:\s*(\S+)", text, re.M)
    default_scen = scen_hdr_m.group(1).strip() if scen_hdr_m else _infer_corner_from_text(text)
    default_check = "hold" if re.search(r"-delay_type\s+min\b", text, re.I) else "setup"

    lines = text.splitlines()
    warnings: List[Dict[str, Any]] = []
    unsupported: List[Dict[str, Any]] = []
    starts = [idx for idx, ln in enumerate(lines) if re.match(r"^\s*Startpoint\s*:", ln)]
    if not starts:
        sum_paths = _parse_primetime_summary_table(
            lines,
            source_report=source_report or "<input>",
            default_design=default_design,
            default_scen=default_scen,
            default_check=default_check,
            unsupported=unsupported,
        )
        if sum_paths:
            return ParseDetail("primetime", source_report or "<input>", sum_paths, warnings, unsupported)
        raise StaAdapterError(
            f"[IOB-STA-PARSE] file='{source_report or '<input>'}' line=1 tool='primetime' "
            f"scenario='{default_scen or '-'}' interface='-' port='-' "
            f"reason='no PrimeTime timing paths (Startpoint: or summary table) found'"
        )

    paths: List[ParsedStaPath] = []
    for pos, start_idx in enumerate(starts):
        end_idx = starts[pos + 1] if pos + 1 < len(starts) else len(lines)
        raw_chunk_lines = lines[start_idx:end_idx]
        # Stop before any trailing Scenario:/Operating Conditions: banner belonging to the next path
        trim_idx = len(raw_chunk_lines)
        for rel_i, rel_ln in enumerate(raw_chunk_lines):
            if rel_i > 0 and re.match(r"^\s*(?:Scenario|Operating\s+Conditions)\s*:", rel_ln, re.I):
                if any(re.search(r"^\s*slack\s+\(", prev_l, re.I) for prev_l in raw_chunk_lines[:rel_i]):
                    trim_idx = rel_i
                    break
        chunk = "\n".join(raw_chunk_lines[:trim_idx])
        pre_chunk = "\n".join(lines[:start_idx + 1])

        sp_m = re.search(
            r"^\s*Startpoint\s*:\s*(.+?)(?=\n\s*(?:Endpoint|Path\s+Group|Path\s+Type|Scenario)\s*:|\Z)",
            chunk,
            re.M | re.S,
        )
        ep_m = re.search(
            r"^\s*Endpoint\s*:\s*(.+?)(?=\n\s*(?:Path\s+Group|Path\s+Type|Scenario|Operating|Point)\s*:|\n\s*Point\s+|\Z)",
            chunk,
            re.M | re.S,
        )
        sp_raw = sp_m.group(1).strip() if sp_m else ""
        ep_raw = ep_m.group(1).strip() if ep_m else ""
        sp_name = _clean_point_name(sp_raw.splitlines()[0] if sp_raw else "")
        ep_name = _clean_point_name(ep_raw.splitlines()[0] if ep_raw else "")

        grp_m = re.search(r"^\s*Path\s+Group\s*:\s*(\S+)", chunk, re.M)
        typ_m = re.search(r"^\s*Path\s+Type\s*:\s*(\S+)", chunk, re.M)
        sc_m = re.search(r"^\s*Scenario\s*:\s*(\S+)", chunk, re.M)
        if not sc_m:
            all_pre_sc = re.findall(r"^\s*Scenario\s*:\s*(\S+)", pre_chunk, re.M)
            pre_op = _infer_corner_from_text("\n".join(lines[max(0, start_idx - 10):start_idx + 1]))
            scenario = all_pre_sc[-1].strip() if all_pre_sc else (pre_op or default_scen)
        else:
            scenario = sc_m.group(1).strip()

        clock = grp_m.group(1).strip() if grp_m else _infer_point_clock(sp_raw + "\n" + ep_raw)
        ptype = (typ_m.group(1).strip().lower() if typ_m else default_check)
        check_type = "hold" if ptype == "min" else "setup"
        port_name, direction = _infer_io_port_and_dir(sp_raw + "\n" + chunk, ep_raw + "\n" + chunk, sp_name, ep_name)

        unsupported.extend(
            _scan_sta_unsupported(
                chunk,
                file=source_report or "<input>",
                line=start_idx + 1,
                tool="primetime",
                scenario=scenario,
                port=port_name,
            )
        )

        if re.search(r"slack\s+\(unconstrained\)", chunk, re.I):
            warnings.append(_diag_entry(
                file=source_report or "<input>",
                line=start_idx + 1,
                tool="primetime",
                scenario=scenario,
                interface="",
                port=port_name,
                reason="unconstrained timing path skipped (no required time / budget check possible)",
                construct="unconstrained_path",
            ))
            continue

        arr_matches = re.findall(r"^\s*data\s+arrival\s+time\s+([+-]?\d+(?:\.\d+)?)\s*$", chunk, re.M)
        req_matches = re.findall(r"^\s*data\s+required\s+time\s+([+-]?\d+(?:\.\d+)?)\s*$", chunk, re.M)
        slk_m = re.search(r"^\s*slack\s+\((?:MET|VIOLATED)\)\s+([+-]?\d+(?:\.\d+)?)\s*$", chunk, re.M)
        if not arr_matches or not req_matches or not slk_m:
            warnings.append(_diag_entry(
                file=source_report or "<input>",
                line=start_idx + 1,
                tool="primetime",
                scenario=scenario,
                interface="",
                port=port_name,
                reason="incomplete PrimeTime path block (missing data arrival/required time or slack)",
            ))
            continue

        arr_val = abs(float(arr_matches[-1])) if re.search(r"^\s*data\s+arrival\s+time\s+-", chunk, re.M) and len(arr_matches) > 1 else float(arr_matches[0])
        req_val = float(req_matches[0])
        slack_val = float(slk_m.group(1))

        paths.append(
            ParsedStaPath(
                tool="primetime",
                startpoint=sp_name,
                endpoint=ep_name,
                port=port_name,
                direction=direction,
                clock=clock,
                check_type=check_type,
                arrival_ns=arr_val,
                required_ns=req_val,
                slack_ns=slack_val,
                scenario=scenario,
                design=default_design,
                source_report=source_report,
                line=start_idx + 1,
            )
        )

    if not paths:
        raise StaAdapterError(
            f"[IOB-STA-PARSE] file='{source_report or '<input>'}' line=1 tool='primetime' "
            f"scenario='{default_scen or '-'}' interface='-' port='-' "
            f"reason='found Startpoint headers but 0 complete arrival/required/slack timing paths'"
        )
    return ParseDetail("primetime", source_report or "<input>", paths, warnings, unsupported)


def parse_primetime_report(text: str, source_report: str = "") -> List[ParsedStaPath]:
    """Parse Synopsys PrimeTime ``report_timing`` output into ``ParsedStaPath`` records."""
    return parse_primetime_detailed(text, source_report=source_report).paths


# ── OpenSTA parser ───────────────────────────────────────────────────────────

def parse_opensta_detailed(text: str, source_report: str = "") -> ParseDetail:
    """Parse OpenSTA ``report_checks`` output with warnings & unsupported constructs."""
    design_m = re.search(r"^\s*(?:Design|Top)\s*:\s*(\S+)", text, re.M)
    default_design = design_m.group(1).strip() if design_m else ""
    scen_hdr_m = re.search(r"^\s*(?:Scenario|Corner)\s*:\s*(\S+)", text, re.M)
    default_scen = scen_hdr_m.group(1).strip() if scen_hdr_m else ""

    lines = text.splitlines()
    warnings: List[Dict[str, Any]] = []
    unsupported: List[Dict[str, Any]] = []
    starts = [idx for idx, ln in enumerate(lines) if re.match(r"^\s*Startpoint\s*:", ln)]
    if not starts:
        raise StaAdapterError(
            f"[IOB-STA-PARSE] file='{source_report or '<input>'}' line=1 tool='opensta' "
            f"scenario='{default_scen or '-'}' interface='-' port='-' "
            f"reason='no OpenSTA timing paths (Startpoint:) found'"
        )

    paths: List[ParsedStaPath] = []
    for pos, start_idx in enumerate(starts):
        end_idx = starts[pos + 1] if pos + 1 < len(starts) else len(lines)
        chunk = "\n".join(lines[start_idx:end_idx])

        sp_m = re.search(
            r"^\s*Startpoint\s*:\s*(.+?)(?=\n\s*(?:Endpoint|Path\s+Group|Path\s+Type)\s*:|\Z)",
            chunk,
            re.M | re.S,
        )
        ep_m = re.search(
            r"^\s*Endpoint\s*:\s*(.+?)(?=\n\s*(?:Path\s+Group|Path\s+Type|Delay)\s*|\Z)",
            chunk,
            re.M | re.S,
        )
        sp_raw = sp_m.group(1).strip() if sp_m else ""
        ep_raw = ep_m.group(1).strip() if ep_m else ""
        sp_name = _clean_point_name(sp_raw.splitlines()[0] if sp_raw else "")
        ep_name = _clean_point_name(ep_raw.splitlines()[0] if ep_raw else "")

        grp_m = re.search(r"^\s*Path\s+Group\s*:\s*(\S+)", chunk, re.M)
        typ_m = re.search(r"^\s*Path\s+Type\s*:\s*(\S+)", chunk, re.M)
        sc_m = re.search(r"^\s*(?:Scenario|Corner)\s*:\s*(\S+)", chunk, re.M)

        clock = grp_m.group(1).strip() if grp_m else _infer_point_clock(sp_raw + "\n" + ep_raw)
        ptype = (typ_m.group(1).strip().lower() if typ_m else "max")
        check_type = "hold" if ptype == "min" else "setup"
        scenario = sc_m.group(1).strip() if sc_m else default_scen
        port_name, direction = _infer_io_port_and_dir(sp_raw + "\n" + chunk, ep_raw + "\n" + chunk, sp_name, ep_name)

        unsupported.extend(
            _scan_sta_unsupported(
                chunk,
                file=source_report or "<input>",
                line=start_idx + 1,
                tool="opensta",
                scenario=scenario,
                port=port_name,
            )
        )

        if re.search(r"slack\s+\(unconstrained\)", chunk, re.I):
            warnings.append(_diag_entry(
                file=source_report or "<input>",
                line=start_idx + 1,
                tool="opensta",
                scenario=scenario,
                interface="",
                port=port_name,
                reason="unconstrained OpenSTA path skipped",
                construct="unconstrained_path",
            ))
            continue

        arr_m = re.search(r"^\s*([+-]?\d+(?:\.\d+)?)\s+data\s+arrival\s+time\s*$", chunk, re.M)
        if not arr_m:
            arr_m = re.search(r"^\s*data\s+arrival\s+time\s+([+-]?\d+(?:\.\d+)?)\s*$", chunk, re.M)
        req_m = re.search(r"^\s*([+-]?\d+(?:\.\d+)?)\s+data\s+required\s+time\s*$", chunk, re.M)
        if not req_m:
            req_m = re.search(r"^\s*data\s+required\s+time\s+([+-]?\d+(?:\.\d+)?)\s*$", chunk, re.M)
        slk_m = re.search(r"^\s*([+-]?\d+(?:\.\d+)?)\s+slack\s+\((?:MET|VIOLATED)\)\s*$", chunk, re.M)
        if not slk_m:
            slk_m = re.search(r"^\s*slack\s+\((?:MET|VIOLATED)\)\s+([+-]?\d+(?:\.\d+)?)\s*$", chunk, re.M)

        if not arr_m or not req_m or not slk_m:
            warnings.append(_diag_entry(
                file=source_report or "<input>",
                line=start_idx + 1,
                tool="opensta",
                scenario=scenario,
                interface="",
                port=port_name,
                reason="incomplete OpenSTA path block (missing data arrival/required time or slack)",
            ))
            continue

        paths.append(
            ParsedStaPath(
                tool="opensta",
                startpoint=sp_name,
                endpoint=ep_name,
                port=port_name,
                direction=direction,
                clock=clock,
                check_type=check_type,
                arrival_ns=float(arr_m.group(1)),
                required_ns=float(req_m.group(1)),
                slack_ns=float(slk_m.group(1)),
                scenario=scenario,
                design=default_design,
                source_report=source_report,
                line=start_idx + 1,
            )
        )

    if not paths:
        raise StaAdapterError(
            f"[IOB-STA-PARSE] file='{source_report or '<input>'}' line=1 tool='opensta' "
            f"scenario='{default_scen or '-'}' interface='-' port='-' "
            f"reason='found Startpoint headers but 0 complete data arrival/required/slack blocks'"
        )
    return ParseDetail("opensta", source_report or "<input>", paths, warnings, unsupported)


def parse_opensta_report(text: str, source_report: str = "") -> List[ParsedStaPath]:
    """Parse OpenSTA ``report_checks`` output into ``ParsedStaPath`` records."""
    return parse_opensta_detailed(text, source_report=source_report).paths


# ── Cadence Tempus parser ────────────────────────────────────────────────────

def _parse_tempus_summary_table(
    lines: List[str],
    *,
    source_report: str,
    default_design: str,
    unsupported: List[Dict[str, Any]],
) -> List[ParsedStaPath]:
    """Parse Tempus compact summary table lines."""
    paths: List[ParsedStaPath] = []
    in_table = False
    row_rx = re.compile(
        r"^\s*\d+\s+(Setup|Hold)\s+(\S+)\s+(\S+)\s+(\S+)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)(?:\s+(\S+))?\s*$",
        re.I,
    )
    for idx, ln in enumerate(lines):
        if re.match(r"^\s*Path\s+Check\s+View\s+Beginpoint\s+Endpoint\s+Arrival\s+Required\s+Slack\b", ln, re.I):
            in_table = True
            continue
        if not in_table or re.match(r"^\s*-{5,}\s*$", ln):
            continue
        m = row_rx.match(ln)
        if not m:
            continue
        chk = "hold" if m.group(1).lower() == "hold" else "setup"
        view = m.group(2).strip()
        sp = m.group(3).strip()
        ep = m.group(4).strip()
        arr_v = float(m.group(5))
        req_v = float(m.group(6))
        slk_v = float(m.group(7))
        clk = (m.group(8) or "").strip()
        port_nm, direction = _infer_io_port_and_dir(sp, ep, sp, ep)
        unsupported.append(_diag_entry(
            file=source_report,
            line=idx + 1,
            tool="tempus",
            scenario=view,
            interface="",
            port=port_nm,
            reason="Tempus summary table parsed without detailed pin trace",
            construct="summary_table",
        ))
        paths.append(
            ParsedStaPath(
                tool="tempus",
                startpoint=sp,
                endpoint=ep,
                port=port_nm,
                direction=direction,
                clock=clk,
                check_type=chk,
                arrival_ns=arr_v,
                required_ns=req_v,
                slack_ns=slk_v,
                scenario=view,
                design=default_design,
                source_report=source_report,
                line=idx + 1,
            )
        )
    return paths


def parse_tempus_detailed(text: str, source_report: str = "") -> ParseDetail:
    """Parse Cadence Tempus ``report_timing`` output with warnings & unsupported constructs."""
    design_m = re.search(r"^\s*(?:Design|Topmodule|Module)\s*:\s*(\S+)", text, re.M)
    default_design = design_m.group(1).strip() if design_m else ""

    lines = text.splitlines()
    warnings: List[Dict[str, Any]] = []
    unsupported: List[Dict[str, Any]] = []
    starts = [idx for idx, ln in enumerate(lines) if re.match(r"^\s*Path\s+\d+\s*:", ln)]
    if not starts:
        starts = [idx for idx, ln in enumerate(lines) if re.match(r"^\s*Endpoint\s*:", ln)]
    if not starts:
        sum_paths = _parse_tempus_summary_table(
            lines,
            source_report=source_report or "<input>",
            default_design=default_design,
            unsupported=unsupported,
        )
        if sum_paths:
            return ParseDetail("tempus", source_report or "<input>", sum_paths, warnings, unsupported)
        raise StaAdapterError(
            f"[IOB-STA-PARSE] file='{source_report or '<input>'}' line=1 tool='tempus' "
            f"scenario='-' interface='-' port='-' "
            f"reason='no Cadence Tempus timing paths (Path N:, Endpoint:, or summary table) found'"
        )

    paths: List[ParsedStaPath] = []
    for pos, start_idx in enumerate(starts):
        end_idx = starts[pos + 1] if pos + 1 < len(starts) else len(lines)
        chunk = "\n".join(lines[start_idx:end_idx])

        hdr_ln = lines[start_idx]
        check_type = "hold" if re.search(r"\b(?:Hold|Early)\b", hdr_ln, re.I) else "setup"

        ep_m = re.search(r"^\s*Endpoint\s*:\s*(.+)$", chunk, re.M)
        bp_m = re.search(r"^\s*(?:Beginpoint|Startpoint)\s*:\s*(.+)$", chunk, re.M)
        ep_raw = ep_m.group(1).strip() if ep_m else ""
        bp_raw = bp_m.group(1).strip() if bp_m else ""

        ep_name = _clean_point_name(ep_raw.split()[0] if ep_raw else "")
        sp_name = _clean_point_name(bp_raw.split()[0] if bp_raw else "")

        grp_m = re.search(r"^\s*Path\s+Groups?\s*:\s*\{?([A-Za-z_]\w*)\}?", chunk, re.M)
        clock = grp_m.group(1).strip() if grp_m else _infer_point_clock(ep_raw + "\n" + bp_raw)

        view_m = re.search(r"^\s*Analysis\s+View\s*:\s*(\S+)", chunk, re.M)
        scenario = view_m.group(1).strip() if view_m else ""

        has_out_ext = bool(re.search(r"\bOutput\s+Delay\b|\bExternal\s+Delay\b.*output|\boutput\s+port\b", chunk, re.I))
        has_in_ext = bool(re.search(r"\bInput\s+Delay\b|\bExternal\s+Delay\b.*input|\binput\s+port\b", chunk, re.I))
        if has_out_ext and "/" not in ep_name:
            port_name, direction = ep_name, "output"
        elif has_in_ext and "/" not in sp_name:
            port_name, direction = sp_name, "input"
        else:
            port_name, direction = _infer_io_port_and_dir(bp_raw + "\n" + chunk, ep_raw + "\n" + chunk, sp_name, ep_name)

        unsupported.extend(
            _scan_sta_unsupported(
                chunk,
                file=source_report or "<input>",
                line=start_idx + 1,
                tool="tempus",
                scenario=scenario,
                port=port_name,
            )
        )

        req_m = re.search(r"^\s*=?\s*(?:Data\s+)?Required\s+Time\s+([+-]?\d+(?:\.\d+)?)", chunk, re.M | re.I)
        arr_m = re.search(r"^\s*[-=]?\s*(?:Data\s+)?Arrival\s+Time\s+([+-]?\d+(?:\.\d+)?)", chunk, re.M | re.I)
        slk_m = re.search(r"^\s*=?\s*Slack\s+Time\s+([+-]?\d+(?:\.\d+)?)", chunk, re.M | re.I)
        if not req_m or not arr_m or not slk_m:
            warnings.append(_diag_entry(
                file=source_report or "<input>",
                line=start_idx + 1,
                tool="tempus",
                scenario=scenario,
                interface="",
                port=port_name,
                reason="incomplete Tempus path block (missing Required Time / Arrival Time / Slack Time)",
            ))
            continue

        paths.append(
            ParsedStaPath(
                tool="tempus",
                startpoint=sp_name,
                endpoint=ep_name,
                port=port_name,
                direction=direction,
                clock=clock,
                check_type=check_type,
                arrival_ns=float(arr_m.group(1)),
                required_ns=float(req_m.group(1)),
                slack_ns=float(slk_m.group(1)),
                scenario=scenario,
                design=default_design,
                source_report=source_report,
                line=start_idx + 1,
            )
        )

    if not paths:
        raise StaAdapterError(
            f"[IOB-STA-PARSE] file='{source_report or '<input>'}' line=1 tool='tempus' "
            f"scenario='-' interface='-' port='-' "
            f"reason='found Tempus path headers but 0 complete Required/Arrival/Slack blocks'"
        )
    return ParseDetail("tempus", source_report or "<input>", paths, warnings, unsupported)


def parse_tempus_report(text: str, source_report: str = "") -> List[ParsedStaPath]:
    """Parse Cadence Tempus ``report_timing`` output into ``ParsedStaPath`` records."""
    return parse_tempus_detailed(text, source_report=source_report).paths


# ── Unified file reader + BudgetManifest mapping ─────────────────────────────

def parse_sta_report_detailed(path: str | Path, *, tool: str = "auto") -> ParseDetail:
    """Read and parse a PrimeTime, Tempus, OpenSTA, or JSON file with diagnostics."""
    p = Path(path)
    req_tool = str(tool or "auto").strip().lower()
    if req_tool not in VALID_STA_TOOLS:
        raise StaAdapterError(
            f"[IOB-STA-TOOL] file='{path}' line=0 tool='{tool}' scenario='-' interface='-' port='-' "
            f"reason='unsupported STA tool (expected one of {', '.join(VALID_STA_TOOLS)})'"
        )
    try:
        raw = p.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise StaAdapterError(
            f"[IOB-STA-FILE] file='{path}' line=0 tool='{req_tool}' scenario='-' interface='-' port='-' "
            f"reason='cannot read STA report: {exc}'"
        ) from exc
    except UnicodeDecodeError as exc:
        raise StaAdapterError(
            f"[IOB-STA-FILE] file='{path}' line=0 tool='{req_tool}' scenario='-' interface='-' port='-' "
            f"reason='STA report is not valid UTF-8: {exc}'"
        ) from exc

    detected = detect_sta_tool(raw, str(p)) if req_tool == "auto" else req_tool
    src_name = p.name
    if detected == "json":
        return ParseDetail("json", str(p), [], [], [])
    if detected == "primetime":
        return parse_primetime_detailed(raw, source_report=src_name)
    if detected == "tempus":
        return parse_tempus_detailed(raw, source_report=src_name)
    if detected == "opensta":
        return parse_opensta_detailed(raw, source_report=src_name)
    raise StaAdapterError(
        f"[IOB-STA-TOOL] file='{path}' line=0 tool='{detected}' scenario='-' interface='-' port='-' "
        f"reason='cannot parse format'"
    )


def parse_sta_report(path: str | Path, *, tool: str = "auto") -> Tuple[str, List[ParsedStaPath]]:
    """Read and parse a PrimeTime, Tempus, or OpenSTA report file."""
    det = parse_sta_report_detailed(path, tool=tool)
    return det.tool, det.paths


def _strip_bus_index(name: str) -> str:
    return re.sub(r"\[[^\]]+\]$", "", name.strip())


def _port_matches_contract(reported_port: str, contract_port: str) -> bool:
    if not reported_port or not contract_port:
        return False
    if _ports_match(reported_port, contract_port):
        return True
    base_rep = _strip_bus_index(reported_port)
    base_ctr = _strip_bus_index(contract_port)
    if base_rep == base_ctr and ("[" in reported_port or "[" in contract_port):
        return True
    return False


def _resolve_scenario_meta(
    manifest: BudgetManifest,
    path_obj: ParsedStaPath,
    scenario_override: str,
    mode_override: str,
    corner_override: str,
    matched_iface: Optional[BudgetInterface],
) -> Tuple[str, str, str]:
    sc_name = scenario_override or path_obj.scenario
    if sc_name and sc_name in manifest.scenarios:
        sdef = manifest.scenarios[sc_name]
        return sc_name, mode_override or sdef.mode, corner_override or sdef.corner

    if sc_name and matched_iface is not None:
        for sc in matched_iface.scenarios:
            if sc.scenario == sc_name:
                inferred_corner = sc.corner or (
                    STANDARD_SCENARIO_MATRIX[sc.scenario][1]
                    if sc.scenario in STANDARD_SCENARIO_MATRIX
                    else ("ss_slow" if sc.check == "setup" else "ff_fast")
                )
                return sc.scenario, mode_override or sc.mode, corner_override or inferred_corner

    # Auto-pick scenario matching check_type if unambiguous in manifest
    if not sc_name and matched_iface is not None:
        cand_scs = [
            sc for sc in matched_iface.scenarios
            if sc.check == path_obj.check_type
            and (not mode_override or sc.mode == mode_override)
            and (not corner_override or sc.corner == corner_override)
        ]
        # Prefer functional when multiple modes exist unless mode_override is specified
        func_scs = [sc for sc in cand_scs if sc.mode == "functional"]
        pick = func_scs[0] if len(func_scs) == 1 else (cand_scs[0] if len(cand_scs) == 1 else None)
        if pick is not None:
            inferred_corner = pick.corner or (
                STANDARD_SCENARIO_MATRIX[pick.scenario][1]
                if pick.scenario in STANDARD_SCENARIO_MATRIX
                else ("ss_slow" if pick.check == "setup" else "ff_fast")
            )
            return pick.scenario, mode_override or pick.mode, corner_override or inferred_corner

    if not sc_name:
        sc_name = "functional_ss_slow" if path_obj.check_type == "setup" else "functional_ff_fast"
    mode_val = mode_override or ("scan" if "scan" in sc_name.lower() else "functional")
    corner_val = corner_override or (
        "ff_fast" if ("ff" in sc_name.lower() or path_obj.check_type == "hold") else "ss_slow"
    )
    return sc_name, mode_val, corner_val


def _disambiguate_candidates(
    candidates: List[Tuple[BudgetInterface, str]],
    path_obj: ParsedStaPath,
    iface_override: str,
    block_override: str,
) -> Optional[Tuple[BudgetInterface, str]]:
    if not candidates:
        return None
    if iface_override:
        filtered = [c for c in candidates if c[0].name == iface_override]
        if filtered:
            return filtered[0]
    if block_override:
        filtered = [
            c for c in candidates
            if (c[1] == "output" and c[0].driver_block == block_override)
            or (c[1] == "input" and c[0].receiver_block == block_override)
        ]
        if filtered:
            return filtered[0]
    if len(candidates) == 1:
        return candidates[0]

    # Disambiguate using clock or instance name inside worst_path
    wp_low = path_obj.worst_path.lower()
    if path_obj.clock:
        clk_filt = [
            c for c in candidates
            if any(
                (sc.clock or c[0].clock) == path_obj.clock
                for sc in c[0].scenarios
            )
        ]
        if len(clk_filt) == 1:
            return clk_filt[0]
    block_filt = [
        c for c in candidates
        if (c[1] == "output" and c[0].driver_block.lower() in wp_low)
        or (c[1] == "input" and c[0].receiver_block.lower() in wp_low)
        or c[0].name.replace("_to_", "").lower() in wp_low
        or any(tok in wp_low for tok in (c[0].driver_block.lower(), c[0].receiver_block.lower()))
    ]
    if len(block_filt) == 1:
        return block_filt[0]
    return candidates[0]


def convert_paths_to_feedback(
    paths: Sequence[ParsedStaPath],
    manifest: BudgetManifest,
    *,
    scenario: str = "",
    mode: str = "",
    corner: str = "",
    chip: str = "",
    interface: str = "",
    block: str = "",
    worst_only: bool = True,
    parsed_reports: int = 1,
    parse_warnings: Optional[Sequence[Dict[str, Any]]] = None,
    unsupported_constructs: Optional[Sequence[Dict[str, Any]]] = None,
    allow_empty_mapped: bool = False,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Map parsed STA paths to validated ``sta_feedback.json`` records using ``manifest``."""
    chip_name = (
        chip.strip()
        or manifest.chip
        or next((p.design for p in paths if p.design), "")
        or "soc_chip"
    )
    unmapped: List[Dict[str, Any]] = []
    raw_records: List[StaFeedbackRecord] = []

    for p in paths:
        candidates: List[Tuple[BudgetInterface, str]] = []
        for iface in manifest.interfaces:
            if interface and iface.name != interface:
                continue
            for sc in iface.scenarios:
                if sc.check != p.check_type:
                    continue
                if p.direction in ("output", "") and _port_matches_contract(p.port, sc.driver_port):
                    candidates.append((iface, "output"))
                    break
                if p.direction in ("input", "") and _port_matches_contract(p.port, sc.receiver_port):
                    candidates.append((iface, "input"))
                    break

        picked = _disambiguate_candidates(candidates, p, interface, block)
        if picked is None:
            sc_hint = scenario or p.scenario or "-"
            iface_hint = interface or "-"
            reason_txt = (
                f"no matching interface/port contract found in manifest for port '{p.port}' "
                f"({p.direction or '?'}, {p.check_type}, clock '{p.clock or '?'}')"
            )
            unmapped.append({
                "file": p.source_report or "-",
                "line": p.line,
                "tool": p.tool,
                "scenario": sc_hint,
                "interface": iface_hint,
                "port": p.port,
                "reason": reason_txt,
                "source_report": p.source_report,
                "direction": p.direction or "unknown",
                "clock": p.clock,
                "check_type": p.check_type,
                "worst_path": p.worst_path,
            })
            continue

        iface_obj, resolved_dir = picked
        matched_sc_list = [
            sc for sc in iface_obj.scenarios
            if sc.check == p.check_type
        ]
        contract_port = p.port
        if matched_sc_list:
            contract_port = (
                matched_sc_list[0].driver_port
                if resolved_dir == "output"
                else matched_sc_list[0].receiver_port
            )

        sc_name, mode_val, corner_val = _resolve_scenario_meta(
            manifest, p, scenario, mode, corner, iface_obj
        )
        clk_name = p.clock or iface_obj.clock or "clk"
        raw_records.append(
            StaFeedbackRecord(
                chip=chip_name,
                scenario=sc_name,
                mode=mode_val,
                corner=corner_val,
                check_type=p.check_type,
                interface=iface_obj.name,
                driver_block=iface_obj.driver_block,
                receiver_block=iface_obj.receiver_block,
                clock=clk_name,
                port=contract_port,
                direction=resolved_dir,
                arrival_ns=round(p.arrival_ns, 6),
                required_ns=round(p.required_ns, 6),
                slack_ns=round(p.slack_ns, 6),
                worst_path=p.worst_path,
                source_report=p.source_report or f"{p.tool}.rpt",
            )
        )

    if worst_only:
        by_key: Dict[Tuple[str, str, str, str, str], StaFeedbackRecord] = {}
        for rec in raw_records:
            key = (rec.interface, rec.scenario, rec.check_type, rec.port, rec.direction)
            prev = by_key.get(key)
            if prev is None or rec.slack_ns < prev.slack_ns:
                by_key[key] = rec
        final_records = list(by_key.values())
    else:
        final_records = raw_records

    if not final_records and not allow_empty_mapped:
        u0 = unmapped[0] if unmapped else {
            "file": "-",
            "line": 0,
            "tool": sorted({p.tool for p in paths})[0] if paths else "auto",
            "scenario": scenario or "-",
            "interface": interface or "-",
            "port": "-",
            "reason": "no timing paths matched manifest contracts",
        }
        raise StaAdapterError(
            f"[IOB-STA-MAP] file='{u0['file']}' line={u0['line']} tool='{u0['tool']}' "
            f"scenario='{u0['scenario']}' interface='{u0['interface']}' port='{u0['port']}' "
            f"reason='0 STA paths mapped: {u0['reason']}' "
            f"— pass --interface/--block or verify port names against the budget manifest"
        )

    w_list = list(parse_warnings or [])
    u_const = list(unsupported_constructs or [])
    coverage = {
        "parsed_reports": parsed_reports,
        "parsed_paths": len(paths),
        "mapped_paths": len(raw_records),
        "mapped_records": len(final_records),
        "unmapped_paths": len(unmapped),
        "warnings": len(w_list),
        "unsupported_constructs": len(u_const),
    }
    payload: Dict[str, Any] = {
        "chip": chip_name,
        "source_tool": sorted({p.tool for p in paths})[0] if paths else "",
        "records": [r.to_dict() for r in final_records],
        "coverage": coverage,
        "unmapped_paths": unmapped,
        "warnings": w_list,
        "unsupported_constructs": u_const,
    }
    validate_sta_feedback_data(payload)
    return payload, unmapped


def load_sta_feedback_or_report(
    paths: Sequence[str | Path],
    *,
    manifest: Optional[BudgetManifest] = None,
    tool: str = "auto",
    scenario: str = "",
    mode: str = "",
    corner: str = "",
    chip: str = "",
    interface: str = "",
    block: str = "",
    strict: bool = False,
) -> Tuple[List[StaFeedbackRecord], Dict[str, Any]]:
    """Load canonical JSON STA feedback or real PrimeTime/Tempus/OpenSTA timing reports."""
    if not paths:
        raise StaAdapterError(
            "[IOB-STA-FILE] file='-' line=0 tool='auto' scenario='-' interface='-' port='-' "
            "reason='no STA feedback or report file provided'"
        )

    all_records: List[StaFeedbackRecord] = []
    parsed_paths: List[ParsedStaPath] = []
    tools_seen: List[str] = []
    all_warnings: List[Dict[str, Any]] = []
    all_unsup: List[Dict[str, Any]] = []
    json_records_count = 0

    for fpath in paths:
        det = parse_sta_report_detailed(fpath, tool=tool)
        tools_seen.append(det.tool)
        all_warnings.extend(det.warnings)
        all_unsup.extend(det.unsupported_constructs)
        if det.tool == "json":
            loaded = load_sta_feedback(str(fpath))
            all_records.extend(loaded)
            json_records_count += len(loaded)
        else:
            parsed_paths.extend(det.paths)

    unmapped: List[Dict[str, Any]] = []
    coverage: Dict[str, Any] = {
        "parsed_reports": len(paths),
        "parsed_paths": len(parsed_paths) + json_records_count,
        "mapped_paths": json_records_count,
        "mapped_records": json_records_count,
        "unmapped_paths": 0,
        "warnings": len(all_warnings),
        "unsupported_constructs": len(all_unsup),
    }

    if parsed_paths:
        if manifest is None:
            p0 = parsed_paths[0]
            raise StaAdapterError(
                f"[IOB-STA-MAP] file='{p0.source_report}' line={p0.line} tool='{p0.tool}' "
                f"scenario='{p0.scenario or '-'}' interface='-' port='{p0.port}' "
                f"reason='importing raw PrimeTime/Tempus/OpenSTA reports requires --manifest FILE to map ports'"
            )
        doc, unmapped = convert_paths_to_feedback(
            parsed_paths,
            manifest,
            scenario=scenario,
            mode=mode,
            corner=corner,
            chip=chip,
            interface=interface,
            block=block,
            parsed_reports=len(paths),
            parse_warnings=all_warnings,
            unsupported_constructs=all_unsup,
        )
        all_records.extend(validate_sta_feedback_data(doc))
        coverage = dict(doc["coverage"])
        coverage["parsed_paths"] = len(parsed_paths) + json_records_count
        coverage["mapped_paths"] = coverage.get("mapped_paths", 0) + json_records_count
        coverage["mapped_records"] = len(all_records)

    if strict and (unmapped or all_warnings):
        offender = unmapped[0] if unmapped else all_warnings[0]
        raise StaAdapterError(
            f"[IOB-STA-STRICT] file='{offender.get('file', '-')}' line={offender.get('line', 0)} "
            f"tool='{offender.get('tool', '-')}' scenario='{offender.get('scenario', '-')}' "
            f"interface='{offender.get('interface', '-')}' port='{offender.get('port', '-')}' "
            f"reason='{offender.get('reason', 'unmapped path or parse warning under --strict')}'"
        )

    meta = {
        "tools_detected": sorted(set(tools_seen)),
        "records_count": len(all_records),
        "coverage": coverage,
        "unmapped_paths": unmapped,
        "warnings": all_warnings,
        "unsupported_constructs": all_unsup,
    }
    return all_records, meta
