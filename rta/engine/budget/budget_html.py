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

    all_findings = [f for r in report.results for f in r.findings]
    active_errors = [f for f in all_findings if not f.waived]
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

    warning_count = 0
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
    for f in missing_findings:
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

    # 7. Footer
    input_files_list = [budget_file] + [
        f"{b}: {p}" for b, p in sorted(manifest.blocks.items())
    ]
    footer_html = f"""
    <div class="footer">
      <div><strong>Ṛta v{_esc(APP_VERSION)}</strong> &middot; Inputs: <code>{_esc(' | '.join(input_files_list))}</code></div>
      <div class="disclaimer">
        Disclaimer: Budget PASS does not equal STA signoff. Hierarchical I/O-budget verification validates SDC constraint coverage, contract consistency, and arithmetic margin closure only; full static timing analysis (STA) across extracted parasitics and signoff PVT corners is still required.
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
{matrix_html}
{per_scenario_html}
{details_html}
{violations_html}
{coverage_html}
{footer_html}
</body>
</html>
"""
