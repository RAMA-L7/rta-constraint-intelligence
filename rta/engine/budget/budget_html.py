"""Self-contained offline HTML report renderer for Ṛta Hierarchical SoC I/O Budgets.

Produces a single standalone HTML document with inline CSS only:
  - No external JavaScript, CDNs, fonts, or stylesheets
  - Deterministic output by default (generation timestamp omitted unless enabled)
  - Escapes all engineering names/paths/messages cleanly via ``html.escape``
"""

import datetime
import html
import os
from typing import Any, Dict, List, Optional, Tuple

from rules_registry import APP_VERSION


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


_BUDGET_CSS = """
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  max-width: 1180px; margin: 0 auto; padding: 28px 24px;
  color: #1f2937; background: #ffffff; line-height: 1.5;
}
h1 { font-size: 24px; font-weight: 700; color: #111827; margin-bottom: 4px; }
h2 { font-size: 14px; font-weight: 400; color: #6b7280; margin-bottom: 18px; }
.header-card {
  background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px;
  padding: 18px 22px; margin-bottom: 18px;
}
.meta-grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 8px 18px; margin-top: 10px; font-size: 13px;
}
.meta-item { display: flex; flex-direction: column; }
.meta-label {
  font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em;
  color: #64748b; font-weight: 600;
}
.meta-val { color: #0f172a; word-break: break-all; }
.metrics { display: flex; gap: 12px; margin: 16px 0 20px 0; flex-wrap: wrap; }
.metric {
  background: #f9fafb; border: 1px solid #e5e7eb; border-radius: 10px;
  padding: 14px 20px; min-width: 125px; text-align: center; flex: 1 1 125px;
}
.metric .num { font-size: 28px; font-weight: 700; line-height: 1.1; }
.metric .label {
  font-size: 11px; color: #6b7280; text-transform: uppercase;
  letter-spacing: 0.06em; margin-top: 4px;
}
.metric.green .num { color: #059669; }
.metric.red .num { color: #dc2626; }
.metric.amber .num { color: #b45309; }
.metric.blue .num { color: #2563eb; }
.section {
  border: 1px solid #e5e7eb; border-radius: 10px; padding: 16px 20px;
  margin: 16px 0; background: #ffffff;
}
.section-title {
  font-size: 13px; font-weight: 700; margin-bottom: 10px;
  text-transform: uppercase; letter-spacing: 0.05em; color: #334155;
}
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; margin: 4px 0 6px 0; font-size: 13px; }
th {
  text-align: left; padding: 8px 10px; background: #f1f5f9;
  border-bottom: 2px solid #cbd5e1; font-weight: 600; white-space: nowrap;
  color: #1e293b;
}
td { padding: 7px 10px; border-bottom: 1px solid #e5e7eb; vertical-align: top; }
tr:hover td { background: #f8fafc; }
code {
  font-family: 'Cascadia Code', 'Fira Code', 'Consolas', monospace;
  font-size: 12px; background: #f3f4f6; padding: 1px 5px; border-radius: 4px;
  word-break: break-word;
}
.pill {
  display: inline-block; padding: 2px 9px; border-radius: 999px;
  font-size: 11px; font-weight: 700; letter-spacing: 0.03em; white-space: nowrap;
}
.pill-pass { background: #d1fae5; color: #065f46; border: 1px solid #a7f3d0; }
.pill-fail { background: #fee2e2; color: #991b1b; border: 1px solid #fecaca; }
.pill-missing { background: #fef3c7; color: #92400e; border: 1px solid #fde68a; }
.pill-waived { background: #dbeafe; color: #1e40af; border: 1px solid #bfdbfe; }
.pill-cat-drift { background: #ffedd5; color: #9a3412; border: 1px solid #fed7aa; }
.pill-cat-closure { background: #fee2e2; color: #991b1b; border: 1px solid #fecaca; }
.pill-cat-missing { background: #fef3c7; color: #92400e; border: 1px solid #fde68a; }
.matrix-table td, .matrix-table th { text-align: center; }
.matrix-table th:first-child, .matrix-table td:first-child { text-align: left; font-weight: 600; }
.num-cell { font-variant-numeric: tabular-nums; white-space: nowrap; }
.empty-state { color: #64748b; font-style: italic; padding: 8px 0; font-size: 13px; }
.legend { display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; font-size: 12px; }
.footer {
  font-size: 12px; color: #475569; margin-top: 24px;
  border-top: 1px solid #cbd5e1; padding-top: 14px;
}
.disclaimer {
  margin-top: 8px; padding: 10px 14px; border-radius: 6px;
  background: #fffbeb; border: 1px solid #fde68a; color: #78350f;
  font-weight: 600;
}
"""


def _status_pill(status: str) -> str:
    cls = {
        "PASS": "pill-pass",
        "FAIL": "pill-fail",
        "MISSING": "pill-missing",
        "WAIVED": "pill-waived",
    }.get(status, "pill-missing")
    return f'<span class="pill {cls}">{_esc(status)}</span>'


def _fmt_sdc_vals(vals: Tuple[float, ...]) -> str:
    if not vals:
        return "missing"
    return ", ".join(f"{v:g}ns" for v in vals)


def _fmt_delta(contract_val: float, sdc_vals: Tuple[float, ...]) -> str:
    if not sdc_vals:
        return "N/A"
    best = min(sdc_vals, key=lambda v: abs(v - contract_val))
    diff = best - contract_val
    return f"{diff:+g}ns"


def _violation_category(code: str) -> Tuple[str, str]:
    if code in ("IOB-001", "IOB-002"):
        return "Missing Budget", "pill-cat-missing"
    if code in ("IOB-003", "IOB-004"):
        return "Contract Drift", "pill-cat-drift"
    return "Closure Overrun", "pill-cat-closure"


def render_governance_html_section(
    gov_data: Any,
    *,
    change_diff_report: Optional[Dict[str, Any]] = None,
) -> str:
    """Render Governance Status, Revision History, Approval Audit Trail, and Change Diffs as an HTML section."""
    gd = gov_data.to_dict() if hasattr(gov_data, "to_dict") else dict(gov_data or {})
    integrity_st = str(gd.get("integrity_status", "LEGACY_UNTRACKED") or "LEGACY_UNTRACKED")
    int_cls = {
        "VERIFIED": "pill-pass",
        "TAMPERED": "pill-fail",
        "LEGACY_UNTRACKED": "pill-missing",
    }.get(integrity_st, "pill-missing")
    int_pill = f"<span class='pill {int_cls}'>{_esc(integrity_st)}</span>"

    app_st = str(gd.get("approval_status", "draft") or "draft").upper()
    app_cls = {
        "APPROVED": "pill-pass",
        "REJECTED": "pill-fail",
        "PROPOSED": "pill-waived",
        "DRAFT": "pill-missing",
    }.get(app_st, "pill-missing")
    app_pill = f"<span class='pill {app_cls}'>{_esc(app_st)}</span>"

    req_app = ", ".join(gd.get("required_approvers") or []) or "(none)"
    findings = gd.get("findings") or gd.get("integrity_findings") or []
    find_html = ""
    if findings:
        frows = "".join(
            f"<tr><td><code>{_esc(f.get('code', ''))}</code></td>"
            f"<td><code>{_esc(f.get('field', ''))}</code></td>"
            f"<td><code>{_esc(f.get('expected_value', ''))}</code></td>"
            f"<td><code>{_esc(f.get('actual_value', ''))}</code></td>"
            f"<td>{_esc(f.get('message', ''))}</td></tr>"
            for f in findings
        )
        find_html = (
            "<div style='margin:10px 0;'>"
            "<strong style='font-size:12px;color:#991b1b;'>Governance Integrity Alerts</strong>"
            "<div class='table-wrap'><table><thead><tr>"
            "<th>Code</th><th>Field</th><th>Expected</th><th>Actual</th><th>Message</th>"
            f"</tr></thead><tbody>{frows}</tbody></table></div></div>"
        )

    history = list(gd.get("revision_history") or gd.get("revisions") or [])
    if history:
        hrows = "".join(
            "<tr>"
            f"<td class='num-cell'>{_esc(e.get('revision', ''))}</td>"
            f"<td><code>{_esc(e.get('timestamp', '-'))}</code></td>"
            f"<td><code>{_esc(e.get('action', '-'))}</code></td>"
            f"<td>{_esc(e.get('author', '-'))}</td>"
            f"<td><code>{_esc(str(e.get('approval_status', '-')).upper())}</code></td>"
            f"<td>{_esc(e.get('change_reason', '-'))}</td>"
            f"<td><code>{_esc(str(e.get('content_hash', '-'))[:23])}</code></td>"
            f"<td><code>{_esc(str(e.get('proposal_hash', '') or '-')[:23])}</code></td>"
            f"<td class='num-cell'>{len(e.get('changes', []) or [])}</td>"
            "</tr>"
            for e in history
        )
        hist_html = (
            "<div style='margin-top:12px;'>"
            "<strong style='font-size:12px;'>Revision History</strong>"
            "<div class='table-wrap'><table><thead><tr>"
            "<th>Rev</th><th>Timestamp</th><th>Action</th><th>Author</th>"
            "<th>Status</th><th>Change Reason</th><th>Content Hash</th>"
            "<th>Proposal Hash</th><th>Changes</th>"
            f"</tr></thead><tbody>{hrows}</tbody></table></div></div>"
        )
    else:
        hist_html = (
            "<div style='margin-top:10px;'>"
            "<strong style='font-size:12px;'>Revision History</strong>"
            "<p class='empty-state'>No revisions recorded yet. Assign an owner via <code>rta budget owner set</code> or approve a proposal.</p>"
            "</div>"
        )

    approvals = list(gd.get("approvals") or [])
    if approvals:
        arows = "".join(
            "<tr>"
            f"<td class='num-cell'>{_esc(a.get('revision', ''))}</td>"
            f"<td>{_esc(a.get('approver', '-'))}</td>"
            f"<td><code>{_esc(a.get('approved_at', '-'))}</code></td>"
            f"<td><code>{_esc(str(a.get('proposal_hash', '-') or '-')[:23])}</code></td>"
            f"<td><code>{_esc(str(a.get('content_hash', '-') or '-')[:23])}</code></td>"
            f"<td>{_esc(a.get('reason', '-'))}</td>"
            "</tr>"
            for a in approvals
        )
        app_html = (
            "<div style='margin-top:12px;'>"
            "<strong style='font-size:12px;'>Approval Audit Trail</strong>"
            "<div class='table-wrap'><table><thead><tr>"
            "<th>Rev</th><th>Approver</th><th>Approved At</th>"
            "<th>Proposal Hash</th><th>Content Hash</th><th>Reason</th>"
            f"</tr></thead><tbody>{arows}</tbody></table></div></div>"
        )
    else:
        app_html = (
            "<div style='margin-top:10px;'>"
            "<strong style='font-size:12px;'>Approval Audit Trail</strong>"
            "<p class='empty-state'>No explicit approvals recorded.</p>"
            "</div>"
        )

    if change_diff_report is not None and "changes" in change_diff_report:
        flat_changes = list(change_diff_report.get("changes") or [])
    else:
        flat_changes = []
        for e in history:
            for d in e.get("changes", []) or []:
                flat_changes.append({
                    "revision": e.get("revision"),
                    "author": e.get("author", ""),
                    "timestamp": e.get("timestamp", ""),
                    **d,
                })

    if flat_changes:
        crows = "".join(
            "<tr>"
            f"<td class='num-cell'>{_esc(c.get('revision', ''))}</td>"
            f"<td><code>{_esc(c.get('category', '-'))}</code></td>"
            f"<td><code>{_esc(c.get('interface', '-'))}</code></td>"
            f"<td><code>{_esc(c.get('scenario', '-'))}</code></td>"
            f"<td><code>{_esc(c.get('field', '-'))}</code></td>"
            f"<td><code>{_esc(c.get('before'))}</code></td>"
            f"<td><code>{_esc(c.get('after'))}</code></td>"
            f"<td>{_esc(c.get('author') or '-')} <span style='font-size:11px;color:#64748b'>{_esc(c.get('timestamp') or '')}</span></td>"
            "</tr>"
            for c in flat_changes
        )
        diff_html = (
            "<div style='margin-top:12px;'>"
            "<strong style='font-size:12px;'>Budget-Change Diff Report</strong>"
            "<div class='table-wrap'><table><thead><tr>"
            "<th>Rev</th><th>Category</th><th>Interface</th><th>Scenario</th>"
            "<th>Field</th><th>Before</th><th>After</th><th>Actor &amp; Time</th>"
            f"</tr></thead><tbody>{crows}</tbody></table></div></div>"
        )
    else:
        diff_html = ""

    return (
        "<div class='section'>"
        f"<div class='section-title'>Budget Governance, Ownership &amp; Audit Trail {app_pill} {int_pill}</div>"
        "<div class='meta-grid'>"
        f"<div class='meta-item'><span class='meta-label'>Owner</span><span class='meta-val'><code>{_esc(gd.get('owner') or '(unassigned)')}</code></span></div>"
        f"<div class='meta-item'><span class='meta-label'>Required Approvers</span><span class='meta-val'><code>{_esc(req_app)}</code></span></div>"
        f"<div class='meta-item'><span class='meta-label'>Revision</span><span class='meta-val'>{_esc(gd.get('revision', 0))}</span></div>"
        f"<div class='meta-item'><span class='meta-label'>Approved By / At</span><span class='meta-val'>{_esc(gd.get('approved_by') or '-')} @ <code>{_esc(gd.get('approved_at') or '-')}</code></span></div>"
        f"<div class='meta-item'><span class='meta-label'>Latest Change Reason</span><span class='meta-val'>{_esc(gd.get('change_reason') or '-')}</span></div>"
        f"<div class='meta-item'><span class='meta-label'>Content Hash</span><span class='meta-val'><code>{_esc(gd.get('content_hash') or gd.get('computed_content_hash') or '-')}</code></span></div>"
        "</div>"
        f"{find_html}{hist_html}{app_html}{diff_html}"
        "</div>"
    )


def render_budget_html(
    manifest: Any,
    report: Any,
    *,
    manifest_path: str = "",
    chip: str = "",
    timestamp: str = "",
    include_timestamp: bool = False,
    waiver_report: Any = None,
    gate_result: Optional[Dict[str, Any]] = None,
    sta_proposal: Optional[Dict[str, Any]] = None,
    crosscheck_report: Any = None,
) -> str:
    """Render a self-contained offline HTML report for a hierarchical I/O budget run."""
    chip_label = chip or getattr(manifest, "chip", "") or "(unspecified)"
    budget_file = manifest_path or os.path.join(getattr(manifest, "manifest_dir", "."), "manifest.json")
    sdc_sources = ", ".join(
        f"{b}: {p}" for b, p in sorted(getattr(manifest, "raw_blocks", {}).items() or manifest.blocks.items())
    )
    if timestamp:
        ts_display = timestamp
    elif include_timestamp:
        ts_display = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    else:
        ts_display = "deterministic (omitted)"

    all_scenarios: List[str] = list(getattr(manifest, "scenarios", {}).keys())
    for iface in manifest.interfaces:
        for sc in iface.scenarios:
            if sc.scenario not in all_scenarios:
                all_scenarios.append(sc.scenario)

    # Map scenario name -> (mode, corner, check)
    sc_meta: Dict[str, Tuple[str, str, str]] = {}
    for sname, sdef in getattr(manifest, "scenarios", {}).items():
        sc_meta[sname] = (sdef.mode, sdef.corner, sdef.check)
    for res in report.results:
        if res.scenario not in sc_meta:
            sc_meta[res.scenario] = (res.mode, getattr(res, "corner", "") or "-", res.check)

    by_pair: Dict[Tuple[str, str], Any] = {}
    for res in report.results:
        by_pair[(res.interface, res.scenario)] = res

    scenario_findings = [f for r in report.results for f in r.findings]
    all_findings = list(getattr(report, "findings", None) or scenario_findings)
    if not all_findings and scenario_findings:
        all_findings = scenario_findings
    active_errors = [
        f
        for f in all_findings
        if not f.waived and str(getattr(f, "severity", "error")).lower() in ("error", "fatal")
    ]
    active_warnings_list = [
        f
        for f in all_findings
        if not f.waived and str(getattr(f, "severity", "")).lower() == "warning"
    ]
    waived_findings = [f for f in all_findings if f.waived]

    missing_findings = [f for f in active_errors if f.is_missing]
    contract_violations = [f for f in active_errors if not f.is_missing]

    # Missing interface x scenario matrix cells (omitted from manifest)
    missing_cells: List[Tuple[str, str, str]] = []
    for iface in manifest.interfaces:
        defined_sc = {sc.scenario for sc in iface.scenarios}
        for sc_name in all_scenarios:
            if sc_name not in defined_sc:
                missing_cells.append((iface.name, sc_name, "scenario omitted from interface"))

    warning_count = len(active_warnings_list)
    if waiver_report is not None:
        warning_count += getattr(waiver_report, "expired_count", 0) + getattr(waiver_report, "stale_count", 0)
    warning_count += len(missing_cells)

    overall_status = "PASS" if report.passed else "FAIL"
    overall_color = "green" if report.passed else "red"

    # 1. Header
    header_html = f"""
    <div class="header-card">
      <h1>Ṛta Hierarchical SoC I/O-Budget Report {_status_pill(overall_status)}</h1>
      <h2>Deterministic block-to-block and block-to-pad timing contract verification</h2>
      <div class="meta-grid">
        <div class="meta-item"><span class="meta-label">Chip / Design</span><span class="meta-val"><code>{_esc(chip_label)}</code></span></div>
        <div class="meta-item"><span class="meta-label">Budget File</span><span class="meta-val"><code>{_esc(budget_file)}</code></span></div>
        <div class="meta-item"><span class="meta-label">Tool Version</span><span class="meta-val">Ṛta v{_esc(APP_VERSION)}</span></div>
        <div class="meta-item"><span class="meta-label">Generation Timestamp</span><span class="meta-val">{_esc(ts_display)}</span></div>
        <div class="meta-item" style="grid-column: 1 / -1;"><span class="meta-label">SDC Sources</span><span class="meta-val"><code>{_esc(sdc_sources)}</code></span></div>
      </div>
    </div>
    """

    # 2. Executive Summary
    summary_html = f"""
    <div class="metrics">
      <div class="metric {overall_color}"><div class="num">{_esc(overall_status)}</div><div class="label">Overall Status</div></div>
      <div class="metric blue"><div class="num">{len(manifest.interfaces)}</div><div class="label">Interfaces</div></div>
      <div class="metric blue"><div class="num">{len(all_scenarios)}</div><div class="label">Scenarios</div></div>
      <div class="metric"><div class="num">{report.total_checks}</div><div class="label">Checks</div></div>
      <div class="metric {'red' if active_errors else 'green'}"><div class="num">{len(active_errors)}</div><div class="label">Errors</div></div>
      <div class="metric {'amber' if warning_count else ''}"><div class="num">{warning_count}</div><div class="label">Warnings</div></div>
      <div class="metric blue"><div class="num">{len(waived_findings)}</div><div class="label">Waived</div></div>
    </div>
    """

    # 3. Scenario Matrix (interface vs scenario: PASS / FAIL / MISSING / WAIVED)
    matrix_hdr_cells = []
    for sc in all_scenarios:
        m_mode, m_corner, m_chk = sc_meta.get(sc, ("-", "-", "-"))
        matrix_hdr_cells.append(
            f"<th>{_esc(sc)}<br><span style='font-size:11px;font-weight:400;color:#64748b'>"
            f"{_esc(m_mode)} / {_esc(m_corner)} / {_esc(m_chk)}</span></th>"
        )
    matrix_hdr = "".join(matrix_hdr_cells)
    matrix_rows: List[str] = []
    for iface in manifest.interfaces:
        cells: List[str] = []
        for sc_name in all_scenarios:
            res = by_pair.get((iface.name, sc_name))
            if res is None:
                cells.append(f"<td>{_status_pill('MISSING')}</td>")
            else:
                st = res.effective_status
                detail = (
                    f"<div style='font-size:11px;color:#64748b;margin-top:2px;'>missing</div>"
                    if st == "MISSING"
                    else f"<div style='font-size:11px;color:#64748b;margin-top:2px;'>slack {res.slack_ns:+.3f}ns</div>"
                )
                cells.append(f"<td>{_status_pill(st)}{detail}</td>")
        matrix_rows.append(f"<tr><td><code>{_esc(iface.name)}</code></td>{''.join(cells)}</tr>")

    matrix_html = f"""
    <div class="section">
      <div class="section-title">Scenario Matrix</div>
      <div class="legend">
        <span>{_status_pill('PASS')} Budget &amp; SDC closed</span>
        <span>{_status_pill('FAIL')} Contract drift or timing overrun</span>
        <span>{_status_pill('MISSING')} Missing SDC delay or omitted scenario</span>
        <span>{_status_pill('WAIVED')} Active waiver applied</span>
      </div>
      <div class="table-wrap">
        <table class="matrix-table">
          <thead><tr><th>Interface</th>{matrix_hdr}</tr></thead>
          <tbody>{''.join(matrix_rows)}</tbody>
        </table>
      </div>
    </div>
    """

    # 4. Interface Details
    detail_rows: List[str] = []
    for r in report.results:
        st = r.effective_status
        drv_sdc = _fmt_sdc_vals(r.driver_sdc_values)
        rcv_sdc = _fmt_sdc_vals(r.receiver_sdc_values)
        drv_delta = _fmt_delta(r.driver_delay_ns, r.driver_sdc_values)
        rcv_delta = _fmt_delta(r.receiver_delay_ns, r.receiver_sdc_values)
        corner_disp = getattr(r, "corner", "") or "-"
        detail_rows.append(
            f"<tr>"
            f"<td><code>{_esc(r.interface)}</code><br><span style='font-size:11px;color:#64748b'>{_esc(r.scenario)} ({_esc(r.mode)}/{_esc(corner_disp)}/{_esc(r.check)})</span></td>"
            f"<td><code>{_esc(r.driver_block)}</code> &rarr; <code>{_esc(r.receiver_block)}</code></td>"
            f"<td><code>{_esc(r.clock)}</code><br><span style='font-size:11px;color:#64748b'>{r.period_ns:g}ns</span></td>"
            f"<td><code>{_esc(r.driver_port)}</code> &rarr; <code>{_esc(r.receiver_port)}</code></td>"
            f"<td class='num-cell'>drv {r.driver_delay_ns:g}ns<br>rcv {r.receiver_delay_ns:g}ns<br>ic {r.interconnect_delay_ns:g}ns</td>"
            f"<td class='num-cell'>drv {_esc(drv_sdc)}<br>rcv {_esc(rcv_sdc)}</td>"
            f"<td class='num-cell'>drv {_esc(drv_delta)}<br>rcv {_esc(rcv_delta)}<br>slack {r.slack_ns:+.3f}ns</td>"
            f"<td class='num-cell'>{r.margin_ns:g}ns</td>"
            f"<td>{_status_pill(st)}</td>"
            f"</tr>"
        )

    details_html = f"""
    <div class="section">
      <div class="section-title">Interface Details</div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Interface / Scenario</th>
              <th>Driver &rarr; Receiver</th>
              <th>Clock / Period</th>
              <th>Ports</th>
              <th>Budget Values</th>
              <th>SDC Values</th>
              <th>Delta / Slack</th>
              <th>Margin</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>{''.join(detail_rows)}</tbody>
        </table>
      </div>
    </div>
    """

    # 5. Violations Table (explicitly separating contract violations vs missing budgets)
    viol_rows: List[str] = []
    for f in all_findings:
        cat_label, cat_cls = _violation_category(f.code)
        waive_note = f" <span class='pill pill-waived'>WAIVED: {_esc(f.waiver_reason)}</span>" if f.waived else ""
        viol_rows.append(
            f"<tr>"
            f"<td>{_esc(f.severity.upper())}</td>"
            f"<td><code>{_esc(f.code)}</code><br><span class='pill {cat_cls}'>{_esc(cat_label)}</span></td>"
            f"<td><code>{_esc(f.interface)}</code></td>"
            f"<td>{_esc(f.scenario)}</td>"
            f"<td><code>{_esc(f.port or '-')}</code></td>"
            f"<td><code>{_esc(f.clock or '-')}</code></td>"
            f"<td class='num-cell'>{_esc(f.expected_value or '-')}</td>"
            f"<td class='num-cell'>{_esc(f.actual_value or '-')}</td>"
            f"<td class='num-cell'>{_esc(f.delta or '-')}</td>"
            f"<td>{_esc(f.message)}{waive_note}</td>"
            f"</tr>"
        )

    if viol_rows:
        viol_body = f"""
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Severity</th><th>Rule Code</th><th>Interface</th><th>Scenario</th>
                <th>Port</th><th>Clock</th><th>Expected Value</th><th>Actual Value</th>
                <th>Delta</th><th>Message</th>
              </tr>
            </thead>
            <tbody>{''.join(viol_rows)}</tbody>
          </table>
        </div>
        """
    else:
        viol_body = '<p class="empty-state">No budget violations or missing SDC constraints detected.</p>'

    violations_html = f"""
    <div class="section">
      <div class="section-title">Violations &amp; Findings ({len(contract_violations)} contract violations, {len(missing_findings)} missing budgets, {len(waived_findings)} waived)</div>
      {viol_body}
    </div>
    """

    # 6. Budget Coverage (missing budgets by interface, scenario, and check type)
    cov_rows: List[str] = []
    for f in [x for x in scenario_findings if not x.waived and x.is_missing]:
        if f.code == "IOB-007":
            side = "Missing scenario entry"
        elif f.code == "IOB-001":
            side = "Driver output delay"
        else:
            side = "Receiver input delay"
        cov_rows.append(
            f"<tr>"
            f"<td><code>{_esc(f.interface)}</code></td>"
            f"<td>{_esc(f.scenario)}</td>"
            f"<td>{_esc(f.check)}</td>"
            f"<td><code>{_esc(f.code)}</code> ({side})</td>"
            f"<td><code>{_esc(f.port or '-')}</code></td>"
            f"</tr>"
        )
    for iface_name, sc_name, note in missing_cells:
        if any(f.code == "IOB-007" and f.interface == iface_name and f.scenario == sc_name for f in missing_findings):
            continue
        cov_rows.append(
            f"<tr>"
            f"<td><code>{_esc(iface_name)}</code></td>"
            f"<td>{_esc(sc_name)}</td>"
            f"<td>-</td>"
            f"<td>Matrix gap ({_esc(note)})</td>"
            f"<td>-</td>"
            f"</tr>"
        )

    setup_total = sum(1 for r in report.results if r.check == "setup")
    hold_total = sum(1 for r in report.results if r.check == "hold")
    setup_missing = sum(1 for r in report.results if r.check == "setup" and r.effective_status == "MISSING")
    hold_missing = sum(1 for r in report.results if r.check == "hold" and r.effective_status == "MISSING")

    if cov_rows:
        cov_table = f"""
        <div class="table-wrap">
          <table>
            <thead><tr><th>Interface</th><th>Scenario</th><th>Check Type</th><th>Missing Budget Kind</th><th>Port</th></tr></thead>
            <tbody>{''.join(cov_rows)}</tbody>
          </table>
        </div>
        """
    else:
        cov_table = '<p class="empty-state">All defined interface scenarios have matching driver and receiver SDC constraints.</p>'

    coverage_html = f"""
    <div class="section">
      <div class="section-title">Budget Coverage</div>
      <p style="font-size:13px;color:#334155;margin-bottom:10px;">
        Setup checks: <strong>{setup_total - setup_missing}/{setup_total}</strong> covered ({setup_missing} missing) &middot;
        Hold checks: <strong>{hold_total - hold_missing}/{hold_total}</strong> covered ({hold_missing} missing) &middot;
        Matrix gaps: <strong>{len(missing_cells)}</strong>
      </p>
      {cov_table}
    </div>
    """

    # 6b. Per-Scenario Breakdown Sections
    per_scenario_blocks: List[str] = []
    for sc_name in all_scenarios:
        sc_results = [r for r in report.results if r.scenario == sc_name]
        m_mode, m_corner, m_chk = sc_meta.get(sc_name, ("-", "-", "-"))
        n_pass = sum(1 for r in sc_results if r.effective_status == "PASS")
        n_fail = sum(1 for r in sc_results if r.effective_status == "FAIL")
        n_miss = sum(1 for r in sc_results if r.effective_status == "MISSING")
        n_waiv = sum(1 for r in sc_results if r.effective_status == "WAIVED")
        non_missing_slacks = [r.slack_ns for r in sc_results if r.effective_status != "MISSING"]
        worst_slack = f"{min(non_missing_slacks):+.3f}ns" if non_missing_slacks else "N/A"
        sc_status = "FAIL" if (n_fail or n_miss) else ("WAIVED" if n_waiv and not n_pass else "PASS")
        sc_rows: List[str] = []
        for r in sc_results:
            st = r.effective_status
            sc_rows.append(
                f"<tr>"
                f"<td><code>{_esc(r.interface)}</code></td>"
                f"<td><code>{_esc(r.driver_port)}</code> &rarr; <code>{_esc(r.receiver_port)}</code></td>"
                f"<td class='num-cell'>{r.driver_delay_ns:g}ns</td>"
                f"<td class='num-cell'>{r.interconnect_delay_ns:g}ns</td>"
                f"<td class='num-cell'>{r.receiver_delay_ns:g}ns</td>"
                f"<td class='num-cell'>{r.margin_ns:g}ns</td>"
                f"<td class='num-cell'>{r.slack_ns:+.3f}ns</td>"
                f"<td>{_status_pill(st)}</td>"
                f"</tr>"
            )
        per_scenario_blocks.append(
            f"<div class='section'>"
            f"<div class='section-title'>Scenario: {_esc(sc_name)} {_status_pill(sc_status)}</div>"
            f"<p style='font-size:12px;color:#475569;margin-bottom:8px;'>"
            f"Mode: <strong>{_esc(m_mode)}</strong> &middot; Corner: <strong>{_esc(m_corner)}</strong> &middot; "
            f"Check: <strong>{_esc(m_chk)}</strong> &middot; "
            f"Pass={n_pass}, Fail={n_fail}, Missing={n_miss}, Waived={n_waiv} &middot; "
            f"Worst slack: <strong>{_esc(worst_slack)}</strong></p>"
            f"<div class='table-wrap'><table><thead><tr>"
            f"<th>Interface</th><th>Ports</th><th>Driver</th><th>Interconnect</th>"
            f"<th>Receiver</th><th>Margin</th><th>Slack</th><th>Status</th>"
            f"</tr></thead><tbody>{''.join(sc_rows)}</tbody></table></div>"
            f"</div>"
        )
    per_scenario_html = "\n".join(per_scenario_blocks)

    gate_html = ""
    if gate_result:
        g_pill = _status_pill("PASS" if gate_result.get("result") == "PASS" else "FAIL")
        g_reasons = ", ".join(gate_result.get("reasons", [])) or "No regressions detected"
        gate_html = (
            f"<div class='section'><div class='section-title'>CI Budget Gate ({_esc(gate_result.get('policy', ''))}) {g_pill}</div>"
            f"<p style='font-size:13px;color:#334155;'>{_esc(g_reasons)}</p></div>"
        )

    sta_html = ""
    if sta_proposal:
        sta_sum = sta_proposal.get("summary", {})
        overall_app = str(sta_proposal.get("approval_status", "proposed")).upper()
        app_cls = {
            "APPROVED": "pill-pass",
            "REJECTED": "pill-fail",
            "PROPOSED": "pill-waived",
        }.get(overall_app, "pill-waived")
        app_pill = f"<span class='pill {app_cls}'>{_esc(overall_app)}</span>"
        sta_rows: List[str] = []
        for p in sta_proposal.get("proposals", []):
            fb_st = str(p.get("feedback_status", "missing_feedback"))
            fb_pill_cls = {
                "matched": "pill-pass",
                "missing_feedback": "pill-missing",
                "conflict": "pill-fail",
            }.get(fb_st, "pill-missing")
            fb_pill = f"<span class='pill {fb_pill_cls}'>{_esc(fb_st.upper())}</span>"

            p_app = str(p.get("approval_status", overall_app)).upper()
            p_app_cls = {
                "APPROVED": "pill-pass",
                "REJECTED": "pill-fail",
                "PROPOSED": "pill-waived",
            }.get(p_app, "pill-waived")
            p_app_pill = f"<span class='pill {p_app_cls}'>{_esc(p_app)}</span>"

            cur = p.get("current_budget", {})
            prop = p.get("proposed_budget", {})
            sta_act = p.get("sta_actual") or {}
            if p.get("revision_needed"):
                rev_cell = (
                    f"<strong>drv {prop.get('driver_delay_ns', 0):g}ns / "
                    f"rcv {prop.get('receiver_delay_ns', 0):g}ns</strong>"
                )
            else:
                rev_cell = "<span style='color:#64748b'>No revision needed</span>"

            sta_slack_disp = (
                f"{sta_act['worst_slack_ns']:+.3f}ns"
                if isinstance(sta_act.get("worst_slack_ns"), (int, float))
                else "N/A"
            )
            worst_p = p.get("worst_path") or "-"
            sta_rows.append(
                f"<tr>"
                f"<td><code>{_esc(p.get('interface'))}</code><br>"
                f"<span style='font-size:11px;color:#64748b'>{_esc(p.get('scenario'))} ({_esc(p.get('check'))})</span></td>"
                f"<td>{fb_pill}</td>"
                f"<td class='num-cell'>drv {cur.get('driver_delay_ns', 0):g}ns<br>rcv {cur.get('receiver_delay_ns', 0):g}ns<br>margin {cur.get('margin_ns', 0):g}ns</td>"
                f"<td class='num-cell'>{_esc(sta_slack_disp)}</td>"
                f"<td class='num-cell'>{p.get('utilization_pct', 0.0):.1f}%</td>"
                f"<td class='num-cell'>{p.get('remaining_margin_ns', 0.0):+.3f}ns</td>"
                f"<td class='num-cell'>{rev_cell}<br><span style='font-size:11px;color:#64748b'>slack {p.get('slack_before_ns', 0.0):+.3f} &rarr; {p.get('slack_after_ns', 0.0):+.3f}ns</span></td>"
                f"<td><code>{_esc(worst_p)}</code></td>"
                f"<td>{p_app_pill}<br><span style='font-size:11px;color:#475569'>{_esc(p.get('change_reason', ''))}</span></td>"
                f"</tr>"
            )
        dec_note = ""
        if sta_proposal.get("decision_reason"):
            dec_note = f"<p style='font-size:12px;color:#334155;margin-bottom:8px;'><strong>Decision note:</strong> {_esc(sta_proposal['decision_reason'])}</p>"
        sta_html = (
            f"<div class='section'>"
            f"<div class='section-title'>STA Feedback &amp; Proposed Budget Revisions {app_pill}</div>"
            f"<p style='font-size:13px;color:#334155;margin-bottom:8px;'>"
            f"Matched: <strong>{sta_sum.get('matched', 0)}/{sta_sum.get('total_pairs', 0)}</strong> &middot; "
            f"Missing feedback: <strong>{sta_sum.get('missing_feedback', 0)}</strong> &middot; "
            f"Conflicts: <strong>{sta_sum.get('conflicts', 0)}</strong> &middot; "
            f"Revisions proposed: <strong>{sta_sum.get('revisions_proposed', 0)}</strong>"
            f"</p>{dec_note}"
            f"<div class='table-wrap'><table><thead><tr>"
            f"<th>Interface / Scenario</th><th>STA Status</th><th>Current Budget</th>"
            f"<th>STA Slack</th><th>Utilization</th><th>Remaining Margin</th>"
            f"<th>Proposed Revision</th><th>Worst Path</th><th>Approval &amp; Reason</th>"
            f"</tr></thead><tbody>{''.join(sta_rows)}</tbody></table></div>"
            f"</div>"
        )

    netlist_html = ""
    net_rep = getattr(report, "netlist_report", None)
    if net_rep is not None:
        n_pill = _status_pill("PASS" if net_rep.passed else "FAIL")
        vsrc = getattr(net_rep, "validation_source", "manifest_only")
        vsrc_badge = {
            "real_rtl": "<span class='pill pill-pass'>REAL RTL</span>",
            "both": "<span class='pill pill-pass'>REAL RTL + MANIFEST</span>",
            "manifest_only": "<span class='pill pill-waived'>MANIFEST ONLY</span>",
        }.get(vsrc, f"<span class='pill pill-waived'>{_esc(vsrc.upper())}</span>")

        rtl_files = getattr(net_rep, "rtl_files", []) or []
        gen_insts = getattr(net_rep, "generated_instances", []) or []
        rtl_meta_html = ""
        if rtl_files:
            file_items = "".join(f"<li><code>{_esc(rf)}</code></li>" for rf in rtl_files[:250])
            rtl_meta_html = (
                f"<details style='margin:6px 0 10px 0;font-size:12px;color:#334155;'>"
                f"<summary style='cursor:pointer;font-weight:600;'>"
                f"Real RTL source files analyzed ({len(rtl_files)}) &middot; "
                f"Generated instances elaborated ({len(gen_insts)})"
                f"</summary>"
                f"<ul style='margin:6px 0 0 18px;columns:2;'>{file_items}</ul>"
                f"</details>"
            )

        hier_rows: List[str] = []
        for bname, rb in sorted(net_rep.resolved_blocks.items()):
            role_lbl = "TOP" if rb.is_top else "BLOCK"
            ipaths = ", ".join(rb.instance_paths) if rb.instance_paths else rb.module
            hier_rows.append(
                f"<tr>"
                f"<td><code>{_esc(bname)}</code></td>"
                f"<td>{_esc(role_lbl)}</td>"
                f"<td><code>{_esc(rb.module)}</code></td>"
                f"<td><code>{_esc(ipaths)}</code></td>"
                f"</tr>"
            )
        hier_html = (
            f"<div class='table-wrap' style='margin-bottom:12px;'><table><thead><tr>"
            f"<th>Budget Block</th><th>Scope</th><th>Resolved Module(s)</th><th>Resolved Hierarchy Path(s)</th>"
            f"</tr></thead><tbody>{''.join(hier_rows)}</tbody></table></div>"
        )

        n_rows: List[str] = []
        for chk in net_rep.checks:
            c_pill = _status_pill("PASS" if chk.connected else "FAIL")
            drv_objs = ", ".join(chk.driver.matched_objects) or "UNRESOLVED"
            rcv_objs = ", ".join(chk.receiver.matched_objects) or "UNRESOLVED"
            nets_disp = ", ".join(chk.shared_nets) or (
                f"drv={list(chk.driver.connected_nets)} vs rcv={list(chk.receiver.connected_nets)}"
            )
            n_rows.append(
                f"<tr>"
                f"<td><code>{_esc(chk.interface)}</code></td>"
                f"<td><code>{_esc(chk.driver_block)}</code> &rarr; <code>{_esc(chk.receiver_block)}</code></td>"
                f"<td><code>{_esc(drv_objs)}</code></td>"
                f"<td><code>{_esc(rcv_objs)}</code></td>"
                f"<td><code>{_esc(nets_disp)}</code></td>"
                f"<td>{c_pill}</td>"
                f"</tr>"
            )

        cmp_html = ""
        mc = getattr(net_rep, "manifest_comparison", None)
        if mc is not None:
            mc_pill = (
                "<span class='pill pill-pass'>MATCH</span>"
                if mc.matched
                else f"<span class='pill pill-fail'>MISMATCH ({len(mc.differences)})</span>"
            )
            if mc.differences:
                cmp_rows: List[str] = []
                for d in mc.differences:
                    cmp_rows.append(
                        f"<tr>"
                        f"<td><code>{_esc(d.category)}</code></td>"
                        f"<td><code>{_esc(d.object_id)}</code></td>"
                        f"<td><code>{_esc(d.manifest_value)}</code></td>"
                        f"<td><code>{_esc(d.rtl_value)}</code></td>"
                        f"<td>{_esc(d.message)}</td>"
                        f"</tr>"
                    )
                cmp_body = (
                    f"<div class='table-wrap'><table><thead><tr>"
                    f"<th>Category</th><th>Object</th><th>Modeled Manifest</th>"
                    f"<th>Real RTL</th><th>Difference</th>"
                    f"</tr></thead><tbody>{''.join(cmp_rows)}</tbody></table></div>"
                )
            else:
                cmp_body = "<p class='empty-state'>Modeled netlist manifest matches real RTL across all checked modules, instances, ports, directions, bus ranges, and connectivity.</p>"
            cmp_html = (
                f"<div style='margin-top:14px;'>"
                f"<div style='font-size:13px;font-weight:700;color:#0f172a;margin-bottom:6px;'>"
                f"Manifest vs Real RTL Comparison {mc_pill}</div>"
                f"{cmp_body}</div>"
            )

        netlist_html = (
            f"<div class='section'>"
            f"<div class='section-title'>Netlist Structural &amp; Connectivity Verification "
            f"({_esc(net_rep.top_module)}) {vsrc_badge} {n_pill}</div>"
            f"{rtl_meta_html}"
            f"{hier_html}"
            f"<div class='table-wrap'><table><thead><tr>"
            f"<th>Interface</th><th>Blocks</th><th>Resolved Driver</th>"
            f"<th>Resolved Receiver</th><th>Connecting Net(s)</th><th>Connectivity</th>"
            f"</tr></thead><tbody>{''.join(n_rows)}</tbody></table></div>"
            f"{cmp_html}"
            f"</div>"
        )

    cdc_html = ""
    cdc_rep = getattr(report, "cdc_report", None)
    if cdc_rep is not None and (
        cdc_rep.strict_mode
        or cdc_rep.findings
        or any(ic.driver_clock != ic.receiver_clock for ic in cdc_rep.interface_checks)
    ):
        cdc_pill = _status_pill("PASS" if cdc_rep.passed else "FAIL")
        mode_badge = (
            "<span class='pill pill-pass'>STRICT CDC</span>"
            if cdc_rep.strict_mode
            else "<span class='pill pill-waived'>AUTO CDC CHECK</span>"
        )
        cdc_rows: List[str] = []
        for ic in cdc_rep.interface_checks:
            ipill = _status_pill("PASS" if ic.passed else "FAIL")
            dp = f"{ic.driver_period_ns:g}ns" if ic.driver_period_ns is not None else "-"
            rp = f"{ic.receiver_period_ns:g}ns" if ic.receiver_period_ns is not None else "-"
            stages_disp = str(ic.synchronizer_stages) if ic.synchronizer_stages is not None else "-"
            owner_rat = ""
            if ic.owner and ic.rationale:
                owner_rat = f"{_esc(ic.owner)}: {_esc(ic.rationale)}"
            elif ic.owner or ic.rationale:
                owner_rat = _esc(ic.owner or ic.rationale)
            else:
                owner_rat = "-"
            cdc_rows.append(
                f"<tr>"
                f"<td><code>{_esc(ic.interface)}</code></td>"
                f"<td><code>{_esc(ic.scenario)}</code></td>"
                f"<td><code>{_esc(ic.driver_clock)}</code> ({_esc(dp)}) &rarr; <code>{_esc(ic.receiver_clock)}</code> ({_esc(rp)})</td>"
                f"<td>{_esc(ic.relationship)}</td>"
                f"<td><code>{_esc(ic.crossing_type or '-')}</code></td>"
                f"<td><code>{_esc(ic.protocol or ic.synchronizer or '-')}</code></td>"
                f"<td>{_esc(stages_disp)}</td>"
                f"<td>{_esc(ic.stability_assumption or '-')}</td>"
                f"<td>{owner_rat}</td>"
                f"<td>{_esc(ic.cdc_reason or '-')}</td>"
                f"<td>{ipill}</td>"
                f"</tr>"
            )
        cdc_find_html = ""
        if cdc_rep.findings:
            cf_rows = "".join(
                f"<tr><td><code>{_esc(f.code)}</code></td>"
                f"<td><code>{_esc(f.interface)}</code></td>"
                f"<td><code>{_esc(f.scenario)}</code></td>"
                f"<td><code>{_esc(f.clock)}</code></td>"
                f"<td>{_esc(f.message)}</td></tr>"
                for f in cdc_rep.findings
            )
            cdc_find_html = (
                f"<div style='margin-top:10px;'><strong style='font-size:12px;'>CDC Findings &amp; Exact Reasons</strong>"
                f"<div class='table-wrap'><table><thead><tr>"
                f"<th>Code</th><th>Interface</th><th>Scenario</th><th>Clock</th><th>Exact Reason</th>"
                f"</tr></thead><tbody>{cf_rows}</tbody></table></div></div>"
            )
        rst_html = ""
        if cdc_rep.reset_checks:
            r_rows = "".join(
                f"<tr><td><code>{_esc(r.get('reset', ''))}</code></td>"
                f"<td><code>{_esc(r.get('synchronizer', ''))}</code></td>"
                f"<td>{'Yes' if r.get('sdc_constrained') else 'No'}</td>"
                f"<td>{_status_pill(str(r.get('status', 'FAIL')))}</td></tr>"
                for r in cdc_rep.reset_checks
            )
            rst_html = (
                f"<div style='margin-top:10px;'><strong style='font-size:12px;'>Reset Synchronization Checks</strong>"
                f"<div class='table-wrap'><table><thead><tr>"
                f"<th>Reset</th><th>Synchronizer</th><th>SDC Exception</th><th>Status</th>"
                f"</tr></thead><tbody>{r_rows}</tbody></table></div></div>"
            )
        scan_html = ""
        if cdc_rep.scan_checks:
            s_rows = "".join(
                f"<tr><td><code>{_esc(s.get('scan_signal', ''))}</code></td>"
                f"<td><code>{_esc(s.get('scan_clock', ''))}</code></td>"
                f"<td><code>{_esc(', '.join(f'{k}={chr(47).join(v)}' for k, v in sorted((s.get('case_analysis_signals') or {}).items())) or 'none')}</code></td>"
                f"<td>{_status_pill(str(s.get('status', 'FAIL')))}</td></tr>"
                for s in cdc_rep.scan_checks
            )
            scan_html = (
                f"<div style='margin-top:10px;'><strong style='font-size:12px;'>Scan-Mode Clocking Checks</strong>"
                f"<div class='table-wrap'><table><thead><tr>"
                f"<th>DFT / Scan Signal</th><th>Scan Clock</th><th>Case Analysis</th><th>Status</th>"
                f"</tr></thead><tbody>{s_rows}</tbody></table></div></div>"
            )
        cdc_html = (
            f"<div class='section'>"
            f"<div class='section-title'>Clock-Domain &amp; CDC Validation {mode_badge} {cdc_pill}</div>"
            f"<p style='font-size:12px;color:#475569;margin-bottom:8px;'>"
            f"Clocks: <strong>{len(cdc_rep.clocks_discovered)}</strong> &middot; "
            f"Declared clock groups: <strong>{len(cdc_rep.declared_clock_groups)}</strong> &middot; "
            f"Missing clock groups: <strong>{len(cdc_rep.missing_clock_groups)}</strong> &middot; "
            f"CDC violations: <strong>{len(cdc_rep.findings)}</strong></p>"
            f"<div class='table-wrap'><table><thead><tr>"
            f"<th>Interface</th><th>Scenario</th><th>Clocks (Drv &rarr; Rcv)</th>"
            f"<th>Relationship</th><th>Crossing Type</th><th>Protocol</th><th>Stages</th>"
            f"<th>Stability Assumption</th><th>Owner &amp; Rationale</th><th>CDC Reason</th><th>Status</th>"
            f"</tr></thead><tbody>{''.join(cdc_rows)}</tbody></table></div>"
            f"{cdc_find_html}{rst_html}{scan_html}"
            f"</div>"
        )

    crosscheck_html = ""
    if crosscheck_report is not None:
        from rta.engine.budget.rtl_crosscheck import render_crosscheck_html_section
        crosscheck_html = render_crosscheck_html_section(crosscheck_report)

    governance_html = ""
    gov_rep = getattr(report, "governance_report", None)
    if gov_rep is not None:
        governance_html = render_governance_html_section(gov_rep)

    # 7. Footer
    input_files_list = [budget_file] + [
        f"{b}: {p}" for b, p in sorted(manifest.blocks.items())
    ]
    footer_html = f"""
    <div class="footer">
      <div><strong>Ṛta v{_esc(APP_VERSION)}</strong> &middot; Inputs: <code>{_esc(' | '.join(input_files_list))}</code></div>
      <div class="disclaimer">
        Disclaimer: Budget PASS does not equal STA signoff or formal CDC signoff. Hierarchical I/O-budget verification validates SDC constraint coverage, contract consistency, crossing classification, and arithmetic margin closure only; full static timing analysis (STA) and dedicated CDC signoff across extracted parasitics and signoff PVT corners remain required.
      </div>
    </div>
    """

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ṛta I/O-Budget Report — {_esc(chip_label)}</title>
<style>{_BUDGET_CSS}</style>
</head>
<body>
{header_html}
{summary_html}
{gate_html}
{governance_html}
{matrix_html}
{per_scenario_html}
{sta_html}
{netlist_html}
{crosscheck_html}
{cdc_html}
{details_html}
{violations_html}
{coverage_html}
{footer_html}
</body>
</html>
"""
