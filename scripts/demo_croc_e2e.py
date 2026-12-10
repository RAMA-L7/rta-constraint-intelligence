#!/usr/bin/env python3
"""Reproducible end-to-end PULP Croc workflow demo:

  RTL -> budget manifest -> SDC generation -> netlist validation -> CDC validation
  -> STA feedback -> proposal -> approval -> HTML / CSV / SARIF report -> CI gate
"""

from __future__ import annotations

import argparse
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import cli  # noqa: E402


DEFAULT_FILESET = REPO_ROOT / "benchmarks" / "croc_budget" / "croc_rtl_fileset.json"
DEFAULT_SEED = REPO_ROOT / "benchmarks" / "croc_budget" / "croc_cdc_budget.json"
DEFAULT_FEEDBACK = REPO_ROOT / "benchmarks" / "croc_budget" / "sta_feedback.json"
DEFAULT_OUT_DIR = REPO_ROOT / "benchmarks" / "croc_budget" / "demo_out"


def _invoke_rta(argv: List[str]) -> int:
    """Run ``cli.main(argv)`` capturing stdout cleanly and returning its exit code."""
    buf = io.StringIO()
    with redirect_stdout(buf):
        try:
            cli.main(argv)
            return 0
        except SystemExit as exc:
            return int(exc.code) if isinstance(exc.code, int) else 0


def run_croc_e2e_demo(
    out_dir: str | Path = DEFAULT_OUT_DIR,
    *,
    rtl_fileset: Path = DEFAULT_FILESET,
    seed_budget: Path = DEFAULT_SEED,
    sta_feedback: Path = DEFAULT_FEEDBACK,
    approver: str = "alice@example.com",
    verbose: bool = True,
) -> Dict[str, Any]:
    """Execute the complete reproducible PULP Croc workflow into ``out_dir``."""
    out_path = Path(out_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)

    init_manifest = out_path / "01_croc_budget.json"
    sdc_dir = out_path / "02_generated_sdcs"
    gen_manifest = sdc_dir / "budget_manifest.json"
    netlist_json = out_path / "03_netlist_validation.json"
    baseline_snap = out_path / "04_baseline_snapshot.json"
    cdc_json = out_path / "04_cdc_validation.json"
    proposal_json = out_path / "05_sta_proposal.json"
    report_html = out_path / "07_croc_budget_report.html"
    report_csv = out_path / "07_croc_budget_report.csv"
    report_sarif = out_path / "07_croc_budget_report.sarif"
    gate_json = out_path / "08_ci_gate.json"

    stages: List[Dict[str, Any]] = []

    def _run_step(name: str, argv: List[str], expected_codes: tuple = (0,)) -> None:
        rc = _invoke_rta(argv)
        stages.append({"stage": name, "exit_code": rc, "cmd": "rta " + " ".join(argv)})
        if verbose:
            print(f"[{name}] exit={rc} :: rta {' '.join(argv)}")
        if rc not in expected_codes:
            raise RuntimeError(f"Demo stage '{name}' failed with exit code {rc} (expected {expected_codes})")

    # 1. RTL -> budget manifest
    _run_step(
        "1_rtl_to_budget_manifest",
        [
            "budget", "init-from-rtl",
            "--rtl-fileset", str(rtl_fileset),
            "--seed", str(seed_budget),
            "--output", str(init_manifest),
        ],
    )

    # 2. budget manifest -> per-scenario SDC generation
    _run_step(
        "2_sdc_generation",
        [
            "budget",
            "--manifest", str(init_manifest),
            "--generate-sdcs", str(sdc_dir),
            "--per-scenario",
        ],
    )

    # 3. Real RTL structural & connectivity validation
    _run_step(
        "3_netlist_validation",
        [
            "budget", "report",
            "--manifest", str(gen_manifest),
            "--rtl-fileset", str(rtl_fileset),
            "--format", "json",
            "--output", str(netlist_json),
        ],
    )

    # 4. Crossing-type-aware CDC validation + baseline snapshot
    _run_step(
        "4_cdc_validation",
        [
            "budget", "cdc",
            "--manifest", str(gen_manifest),
            "--rtl-fileset", str(rtl_fileset),
            "--save-baseline", str(baseline_snap),
            "--format", "json",
            "--output", str(cdc_json),
        ],
    )

    # 5. STA feedback -> revision proposal (approved budget untouched)
    _run_step(
        "5_sta_feedback_proposal",
        [
            "budget", "update-from-sta",
            "--manifest", str(gen_manifest),
            "--feedback", str(sta_feedback),
            "--output", str(proposal_json),
        ],
    )

    # 6. Explicit user approval -> update manifest & re-sync generated SDCs
    _run_step(
        "6_approve_and_resync_sdcs",
        [
            "budget", "approve",
            "--proposal", str(proposal_json),
            "--confirm",
            "--approver", approver,
            "--reason", "Rebalance croc_to_user budget based on OpenSTA slack feedback",
            "--timestamp", "2026-12-09T00:00:00Z",
        ],
    )
    _run_step(
        "6b_regenerate_approved_sdcs",
        [
            "budget",
            "--manifest", str(gen_manifest),
            "--generate-sdcs", str(sdc_dir),
            "--per-scenario",
        ],
    )

    # 7. HTML / CSV / SARIF reports
    _run_step(
        "7a_report_html",
        [
            "budget", "report",
            "--manifest", str(gen_manifest),
            "--rtl-fileset", str(rtl_fileset),
            "--check-cdc",
            "--proposal", str(proposal_json),
            "--baseline", str(baseline_snap),
            "--gate", "NO_REGRESSIONS",
            "--chip", "pulp_croc",
            "--format", "html",
            "--output", str(report_html),
        ],
    )
    _run_step(
        "7b_report_csv",
        [
            "budget", "report",
            "--manifest", str(gen_manifest),
            "--check-cdc",
            "--format", "csv",
            "--output", str(report_csv),
        ],
    )
    _run_step(
        "7c_report_sarif",
        [
            "budget", "report",
            "--manifest", str(gen_manifest),
            "--rtl-fileset", str(rtl_fileset),
            "--check-cdc",
            "--proposal", str(proposal_json),
            "--baseline", str(baseline_snap),
            "--gate", "NO_REGRESSIONS",
            "--format", "sarif",
            "--output", str(report_sarif),
        ],
    )

    # 8. CI Gate
    _run_step(
        "8_ci_gate",
        [
            "budget",
            "--manifest", str(gen_manifest),
            "--rtl-fileset", str(rtl_fileset),
            "--check-cdc",
            "--baseline", str(baseline_snap),
            "--gate", "NO_REGRESSIONS",
            "--format", "json",
            "--output", str(gate_json),
        ],
    )

    summary = {
        "out_dir": str(out_path),
        "stages": stages,
        "artifacts": {
            "init_manifest": str(init_manifest),
            "generated_manifest": str(gen_manifest),
            "netlist_report": str(netlist_json),
            "cdc_report": str(cdc_json),
            "baseline_snapshot": str(baseline_snap),
            "sta_proposal": str(proposal_json),
            "html_report": str(report_html),
            "csv_report": str(report_csv),
            "sarif_report": str(report_sarif),
            "ci_gate": str(gate_json),
        },
        "gate_result": json.loads(gate_json.read_text(encoding="utf-8")).get("gate", {}),
    }
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Run reproducible PULP Croc end-to-end Ṛta demo.")
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="Directory for generated demo artifacts")
    ap.add_argument("--quiet", action="store_true", help="Suppress stage progress output")
    args = ap.parse_args()
    summary = run_croc_e2e_demo(args.out_dir, verbose=not args.quiet)
    if not args.quiet:
        print("CI Gate Verdict:", json.dumps(summary["gate_result"]))


if __name__ == "__main__":
    main()
