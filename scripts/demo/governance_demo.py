#!/usr/bin/env python3
"""Reproducible offline PULP Croc I/O-budget governance lifecycle demo.

Executes the full deterministic governance lifecycle in a single command without
network access, LLM calls, or mandatory external EDA binaries (Surelog/Verilator):
  1. Stage an isolated copy of the Croc I/O-budget manifest & block SDCs.
  2. Assign budget ownership & required approvers (creating revision 1 + content_hash).
  3. Import a simulated OpenSTA timing report (``rta budget import-sta --strict``).
  4. Generate a signed/hashed revision proposal (``rta budget update-from-sta``).
  5. Demonstrate tamper rejection (modified proposal blocked with exit 2 / IOB-GOV-TAMPER)
     and manual rejection (retaining original budget).
  6. Approve the valid proposal with explicit confirmation & authorized approver.
  7. Print revision history & change diff, and emit HTML/JSON/CSV governance artifacts.
  8. Run ``rta budget verify-governance`` to confirm VERIFIED / PASS (exit 0).

Note: Governance / demo PASS verifies provenance, hash integrity, and contract closure
only — it never replaces full-chip STA signoff or formal CDC signoff.
"""

from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import cli  # noqa: E402
from rta.engine.budget.io_budget import generate_budget_sdcs, load_budget_manifest  # noqa: E402

DEFAULT_CROC_BUDGET_DIR = REPO_ROOT / "benchmarks" / "croc_budget"
DEFAULT_OUT_DIR = REPO_ROOT / "benchmarks" / "croc_budget" / "governance_demo_out"

_SIMULATED_OPENSTA_REPORT = """\
Design: pulp_croc
Scenario: functional_ss_slow
Startpoint: i_croc/i_main_xbar/mgr_ports_req_o_reg (rising edge-triggered flip-flop clocked by clk_sys)
Endpoint: user_sbr_obi_req_o (output port clocked by clk_sys)
Path Group: clk_sys
Path Type: max

  Delay    Time   Description
---------------------------------------------------------
   0.00    0.00   clock clk_sys (rise edge)
   0.20    0.20 ^ i_croc/i_main_xbar/mgr_ports_req_o_reg/CP
   3.85    4.05 ^ user_sbr_obi_req_o (out)
           4.05   data arrival time

  10.00   10.00   clock clk_sys (rise edge)
  -6.40    3.60   output external delay
           3.60   data required time
---------------------------------------------------------
           3.60   data required time
          -4.05   data arrival time
---------------------------------------------------------
          -0.45   slack (VIOLATED)

Startpoint: user_sbr_obi_req_i (input port clocked by clk_sys)
Endpoint: i_user/u_obi_slave/req_q (rising edge-triggered flip-flop clocked by clk_sys)
Path Group: clk_sys
Path Type: max

  Delay    Time   Description
---------------------------------------------------------
   0.00    0.00   clock clk_sys (rise edge)
   0.00    0.00 ^ user_sbr_obi_req_i (in)
   3.60    3.60 ^ i_user/u_obi_slave/req_q/D
           3.60   data arrival time

  10.00   10.00   clock clk_sys (rise edge)
  -5.00    5.00   data required time
---------------------------------------------------------
           5.00   data required time
          -3.60   data arrival time
---------------------------------------------------------
           1.40   slack (MET)
"""


def _invoke_cli(argv: List[str]) -> tuple[int, str, str]:
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    with redirect_stdout(out_buf), redirect_stderr(err_buf):
        try:
            cli.main(argv)
            code = 0
        except SystemExit as exc:
            code = int(exc.code) if isinstance(exc.code, int) else 0
    return code, out_buf.getvalue(), err_buf.getvalue()


def _detect_optional_rtl_status() -> Dict[str, Any]:
    rtl_fileset = DEFAULT_CROC_BUDGET_DIR / "croc_rtl_fileset.json"
    croc_soc_sv = REPO_ROOT / "benchmarks" / "croc" / "rtl" / "croc_soc.sv"
    surelog_bin = shutil.which("surelog")
    verilator_bin = shutil.which("verilator")

    info: Dict[str, Any] = {
        "croc_rtl_present": croc_soc_sv.is_file() and rtl_fileset.is_file(),
        "external_tools": {
            "surelog": {"available": bool(surelog_bin), "path": surelog_bin or ""},
            "verilator": {"available": bool(verilator_bin), "path": verilator_bin or ""},
        },
        "crosscheck_status": "SKIPPED_EXTERNAL_TOOLS_ABSENT" if not (surelog_bin or verilator_bin) else "AVAILABLE",
    }
    if info["croc_rtl_present"]:
        from rta.engine.budget.rtl_netlist import elaborate_rtl_fileset, load_rtl_fileset
        fs = load_rtl_fileset(str(rtl_fileset))
        ctx, rtl_info = elaborate_rtl_fileset(fs)
        info["internal_elaboration"] = {
            "top_module": rtl_info.top_module,
            "module_count": len(rtl_info.modules_seen),
            "instance_count": len(getattr(ctx, "instances", {})),
            "generated_instances": len(rtl_info.generated_instances),
            "rtl_files": len(rtl_info.source_files),
        }
    return info


def run_croc_governance_demo(
    out_dir: str | Path = DEFAULT_OUT_DIR,
    *,
    verbose: bool = True,
) -> Dict[str, Any]:
    """Run the complete deterministic PULP Croc governance demo into ``out_dir``."""
    out_path = Path(out_dir).resolve()
    ws_dir = out_path / "workspace"
    ws_dir.mkdir(parents=True, exist_ok=True)

    # 1. Stage Croc manifest and block SDCs cleanly inside isolated workspace
    src_manifest = DEFAULT_CROC_BUDGET_DIR / "croc_io_budget.json"
    if not src_manifest.is_file():
        raise FileNotFoundError(f"Croc benchmark manifest not found: {src_manifest}")

    shutil.copy2(src_manifest, ws_dir / "croc_io_budget.json")
    for sdc_name in ("croc_top.sdc", "croc_domain.sdc", "user_domain.sdc", "uart.sdc", "sram.sdc"):
        shutil.copy2(DEFAULT_CROC_BUDGET_DIR / sdc_name, ws_dir / sdc_name)

    prev_cwd = Path.cwd()
    os.chdir(out_path)
    try:
        return _execute_demo_in_cwd(out_path, verbose=verbose)
    finally:
        os.chdir(prev_cwd)


def _execute_demo_in_cwd(out_path: Path, *, verbose: bool = True) -> Dict[str, Any]:
    """Execute demo steps using relative workspace paths for cross-directory determinism."""
    manifest_rel = "workspace/croc_io_budget.json"
    manifest_path = Path(manifest_rel)
    steps: List[Dict[str, Any]] = []

    def _run(name: str, argv: List[str], expected_codes: tuple[int, ...] = (0,)) -> tuple[int, str, str]:
        rc, out, err = _invoke_cli(argv)
        steps.append({"step": name, "exit_code": rc, "cmd": "rta " + " ".join(argv)})
        if rc not in expected_codes:
            raise RuntimeError(f"Demo step '{name}' failed (exit={rc}, expected={expected_codes}):\n{err or out}")
        return rc, out, err

    # 2. Assign ownership & required approvers (revision 1 + initial content_hash)
    _run(
        "1_owner_set",
        [
            "budget", "owner", "set",
            "--manifest", manifest_rel,
            "--owner", "soc-lead@example.com",
            "--required-approvers", "timing-lead@example.com,arch-lead@example.com",
            "--reason", "Assign PULP Croc I/O budget ownership and required approvers",
            "--approver", "soc-lead@example.com",
            "--timestamp", "2026-12-10T00:00:00Z",
        ],
    )

    # 3. Simulated OpenSTA timing report -> deterministic STA import
    sta_rpt_rel = "workspace/opensta_croc_functional_ss_slow.rpt"
    Path(sta_rpt_rel).write_text(_SIMULATED_OPENSTA_REPORT, encoding="utf-8")
    sta_fb_rel = "workspace/sta_feedback_imported.json"
    _run(
        "2_import_sta",
        [
            "budget", "import-sta",
            "--manifest", manifest_rel,
            "--sta-report", sta_rpt_rel,
            "--sta-tool", "opensta",
            "--scenario", "functional_ss_slow",
            "--interface", "croc_to_user",
            "--strict",
            "--format", "json",
            "--output", sta_fb_rel,
        ],
    )
    import_cov = json.loads(Path(sta_fb_rel).read_text(encoding="utf-8")).get("coverage", {})

    # 4. Generate proposal with source_content_hash & proposal_hash (budget untouched)
    proposal_valid_rel = "workspace/proposal_valid.json"
    _run(
        "3_update_from_sta",
        [
            "budget", "update-from-sta",
            "--manifest", manifest_rel,
            "--feedback", sta_fb_rel,
            "--output", proposal_valid_rel,
        ],
    )
    valid_prop = json.loads(Path(proposal_valid_rel).read_text(encoding="utf-8"))

    # 5a. Show rejection of a tampered proposal (IOB-GOV-TAMPER)
    tampered_prop = json.loads(json.dumps(valid_prop))
    for iface in tampered_prop["proposed_manifest"]["interfaces"]:
        if iface["name"] == "croc_to_user":
            iface["scenarios"][0]["driver"]["output_delay_max_ns"] = 8.5
    proposal_tampered_rel = "workspace/proposal_tampered.json"
    Path(proposal_tampered_rel).write_text(json.dumps(tampered_prop, indent=2), encoding="utf-8")

    pre_tamper_bytes = manifest_path.read_bytes()
    tamper_rc, _, tamper_err = _run(
        "4a_reject_tampered_proposal",
        [
            "budget", "approve",
            "--proposal", proposal_tampered_rel,
            "--confirm",
            "--approver", "timing-lead@example.com",
        ],
        expected_codes=(2,),
    )
    assert manifest_path.read_bytes() == pre_tamper_bytes, "Tampered proposal modified manifest!"
    assert "IOB-GOV-TAMPER" in tamper_err, f"Expected IOB-GOV-TAMPER, got: {tamper_err}"

    # 5b. Also record explicit human review rejection on a copy (retains original budget)
    proposal_rejected_rel = "workspace/proposal_rejected.json"
    shutil.copy2(proposal_valid_rel, proposal_rejected_rel)
    _run(
        "4b_manual_reject_sample",
        [
            "budget", "reject",
            "--proposal", proposal_rejected_rel,
            "--reviewer", "arch-lead@example.com",
            "--reason", "Hold for pipeline review before signoff",
            "--timestamp", "2026-12-10T00:02:00Z",
        ],
    )
    assert manifest_path.read_bytes() == pre_tamper_bytes, "Rejection modified original manifest!"

    # 6. Approve valid proposal with explicit confirmation & authorized approver
    _run(
        "5_approve_valid_proposal",
        [
            "budget", "approve",
            "--proposal", proposal_valid_rel,
            "--confirm",
            "--approver", "timing-lead@example.com",
            "--reason", "Approve OpenSTA-guided croc_to_user budget rebalance",
            "--timestamp", "2026-12-10T00:05:00Z",
        ],
    )

    # Re-synthesize block SDCs in workspace so block SDCs match newly approved croc_to_user delays
    approved_manifest_obj = load_budget_manifest(manifest_rel, require_sdcs=False)
    generate_budget_sdcs(approved_manifest_obj, "workspace", per_scenario=False)

    # 7. Print revision history & change diff, verify governance, and write the 3 required artifacts
    _, hist_text, _ = _run(
        "6a_history_text",
        ["budget", "history", "--manifest", manifest_rel],
    )
    _, hist_json_raw, _ = _run(
        "6b_history_json",
        ["budget", "history", "--manifest", manifest_rel, "--format", "json"],
    )
    history_payload = json.loads(hist_json_raw)

    changes_csv_rel = "governance_demo_changes.csv"
    _run(
        "6c_export_changes_csv",
        [
            "budget", "export-changes",
            "--manifest", manifest_rel,
            "--format", "csv",
            "--output", changes_csv_rel,
        ],
    )
    _, changes_text, _ = _run(
        "6d_export_changes_text",
        ["budget", "export-changes", "--manifest", manifest_rel],
    )

    html_report_rel = "governance_demo_report.html"
    _run(
        "7_governance_html_report",
        [
            "budget", "report",
            "--manifest", manifest_rel,
            "--proposal", proposal_valid_rel,
            "--chip", "pulp_croc",
            "--format", "html",
            "--output", html_report_rel,
        ],
    )

    _, verify_json_raw, _ = _run(
        "8_verify_governance",
        [
            "budget", "verify-governance",
            "--manifest", manifest_rel,
            "--require-approvals",
            "--fail-on-missing-owner",
            "--format", "json",
        ],
    )
    verify_payload = json.loads(verify_json_raw)

    rtl_optional = _detect_optional_rtl_status()
    audit_payload = {
        "schema_version": 1,
        "demo": "pulp_croc_governance_lifecycle",
        "chip": "pulp_croc",
        "deterministic": True,
        "offline": True,
        "disclaimer": (
            "Governance approval, verify-governance PASS, and budget PASS validate contract provenance, "
            "hash integrity, and arithmetic margin closure only; they do not equal STA signoff or formal CDC signoff."
        ),
        "artifacts": {
            "html_report": html_report_rel,
            "audit_json": "governance_demo_audit.json",
            "changes_csv": changes_csv_rel,
        },
        "sta_import_coverage": import_cov,
        "tampered_proposal_check": {
            "exit_code": tamper_rc,
            "blocked": True,
            "error_code": "IOB-GOV-TAMPER",
            "message": tamper_err.strip(),
        },
        "verify_governance": verify_payload,
        "governance_history": history_payload,
        "optional_rtl_status": rtl_optional,
        "steps": steps,
    }
    audit_json_path = out_path / "governance_demo_audit.json"
    audit_json_path.write_text(json.dumps(audit_payload, indent=2) + "\n", encoding="utf-8")

    html_report_path = out_path / html_report_rel
    changes_csv_path = out_path / changes_csv_rel

    if verbose:
        print("=" * 72)
        print("Ṛta PULP Croc Governance Demo — Reproducible Lifecycle Summary")
        print("=" * 72)
        print(hist_text)
        print("-" * 72)
        print(changes_text)
        print("-" * 72)
        print(f"Tampered proposal blocked: exit={tamper_rc} (IOB-GOV-TAMPER)")
        print(
            f"verify-governance: {verify_payload['status']} | "
            f"revision={verify_payload['revision']} | "
            f"content_hash={verify_payload['content_hash']}"
        )
        print(f"Artifacts written in '{out_path}':")
        print(f"  - {html_report_path.name}")
        print(f"  - {audit_json_path.name}")
        print(f"  - {changes_csv_path.name}")
        print(
            "Note: Governance PASS and budget PASS validate provenance and contract closure only — "
            "never STA signoff or formal CDC signoff."
        )

    return {
        "out_dir": str(out_path),
        "verify_governance": verify_payload,
        "audit": audit_payload,
        "artifacts": {
            "html_report": str(html_report_path),
            "audit_json": str(audit_json_path),
            "changes_csv": str(changes_csv_path),
        },
    }


def main(argv: List[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    ap = argparse.ArgumentParser(
        description="Run the reproducible offline PULP Croc I/O-budget governance lifecycle demo.",
    )
    ap.add_argument(
        "--out-dir", "-o",
        default=str(DEFAULT_OUT_DIR),
        help=f"Output directory for governance demo artifacts (default: {DEFAULT_OUT_DIR})",
    )
    ap.add_argument("--quiet", "-q", action="store_true", help="Suppress stdout summary")
    args = ap.parse_args(argv)
    run_croc_governance_demo(args.out_dir, verbose=not args.quiet)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
