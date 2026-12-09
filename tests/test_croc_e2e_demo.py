"""End-to-end integration tests for the reproducible PULP Croc demo workflow."""

from __future__ import annotations

import csv
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import cli  # noqa: E402
from demo_croc_e2e import DEFAULT_FILESET, run_croc_e2e_demo  # noqa: E402
from rta.engine.budget.io_budget import load_budget_manifest  # noqa: E402


def _run_cli(argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        try:
            cli.main(argv)
            return 0, buf.getvalue()
        except SystemExit as exc:
            code = int(exc.code) if isinstance(exc.code, int) else 0
            return code, buf.getvalue()


@pytest.mark.skipif(
    not DEFAULT_FILESET.exists()
    or not (REPO_ROOT / "benchmarks" / "croc" / "rtl" / "croc_soc.sv").exists(),
    reason="PULP Croc benchmark RTL checkout not present",
)
def test_croc_e2e_demo_pipeline_and_artifacts(tmp_path: Path):
    demo_dir = tmp_path / "demo"
    summary = run_croc_e2e_demo(demo_dir, verbose=False)

    assert len(summary["stages"]) == 11
    assert all(s["exit_code"] == 0 for s in summary["stages"])
    assert summary["gate_result"]["result"] == "PASS"
    assert summary["gate_result"]["exit_code"] == 0

    artifacts = summary["artifacts"]
    for name, path_str in artifacts.items():
        assert Path(path_str).is_file(), f"Missing artifact {name}: {path_str}"

    # 1. RTL-generated manifest
    init_data = json.loads(Path(artifacts["init_manifest"]).read_text(encoding="utf-8"))
    assert init_data["chip"] == "pulp_croc"
    assert len(init_data["interfaces"]) >= 6

    # 2. Per-scenario generated SDCs with clock groups, scan case analysis & reset exceptions
    gen_sdc_dir = Path(artifacts["generated_manifest"]).parent
    for scen, expected_scan in [
        ("functional_ss_slow", "0"),
        ("functional_ff_fast", "0"),
        ("scan_ss_slow", "1"),
        ("scan_ff_fast", "1"),
    ]:
        top_sdc = (gen_sdc_dir / scen / "croc_top.sdc").read_text(encoding="utf-8")
        assert "set_clock_groups -asynchronous" in top_sdc
        assert f"set_case_analysis {expected_scan} [get_ports testmode_i]" in top_sdc
        assert "set_max_delay" in top_sdc
        assert "set_false_path -hold" in top_sdc

    # 3. Netlist validation against real RTL
    netlist_data = json.loads(Path(artifacts["netlist_report"]).read_text(encoding="utf-8"))
    assert netlist_data["passed"] is True
    assert netlist_data["netlist_validation"]["passed"] is True
    assert netlist_data["netlist_validation"]["validation_source"] == "real_rtl"
    assert netlist_data["netlist_validation"]["top_module"] == "croc_soc"

    # 4. CDC validation
    cdc_data = json.loads(Path(artifacts["cdc_report"]).read_text(encoding="utf-8"))
    assert cdc_data["passed"] is True
    assert cdc_data["summary"]["violations"] == 0
    cdc_sec = cdc_data["cdc_validation"]
    assert cdc_sec["passed"] is True
    assert len(cdc_sec["clocks_discovered"]) >= 3
    assert len(cdc_sec["findings"]) == 0

    # 5 & 6. STA proposal approved
    proposal_data = json.loads(Path(artifacts["sta_proposal"]).read_text(encoding="utf-8"))
    assert proposal_data["approval_status"] == "approved"
    assert proposal_data["summary"]["revisions_proposed"] >= 1

    # 7a. Self-contained HTML report
    html_text = Path(artifacts["html_report"]).read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in html_text
    assert "<style>" in html_text
    assert "http://" not in html_text.replace("http://www.w3.org", "")
    assert "https://" not in html_text

    # 7b. CSV report
    with open(artifacts["csv_report"], newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) >= 24

    # 7c. SARIF 2.1.0 report
    sarif_data = json.loads(Path(artifacts["sarif_report"]).read_text(encoding="utf-8"))
    assert sarif_data["version"] == "2.1.0"
    assert "$schema" in sarif_data
    run = sarif_data["runs"][0]
    assert run["tool"]["driver"]["name"] == "Rta"
    props = run["properties"]
    assert props["passed"] is True
    assert props["netlist_validation"]["passed"] is True
    assert props["cdc_validation"]["passed"] is True
    assert props["gate"]["result"] == "PASS"
    assert props["sta_feedback"]["approval_status"] == "approved"

    # 8. CI Gate verdict
    gate_data = json.loads(Path(artifacts["ci_gate"]).read_text(encoding="utf-8"))
    assert gate_data["gate"]["result"] == "PASS"


@pytest.mark.skipif(
    not DEFAULT_FILESET.exists()
    or not (REPO_ROOT / "benchmarks" / "croc" / "rtl" / "croc_soc.sv").exists(),
    reason="PULP Croc benchmark RTL checkout not present",
)
def test_init_from_rtl_without_seed_produces_loadable_manifest(tmp_path: Path):
    out_manifest = tmp_path / "rtl_budget.json"
    code, _ = _run_cli(
        [
            "budget",
            "init-from-rtl",
            "--rtl-fileset",
            str(DEFAULT_FILESET),
            "--output",
            str(out_manifest),
        ]
    )
    assert code == 0
    assert out_manifest.is_file()

    manifest = load_budget_manifest(out_manifest, require_sdcs=False)
    assert manifest.chip == "pulp_croc"
    assert len(manifest.blocks) >= 1
    assert len(manifest.interfaces) >= 1
    assert len(manifest.scenarios) == 4

    sdc_dir = tmp_path / "sdcs"
    gen_code, _ = _run_cli(
        [
            "budget",
            "--manifest",
            str(out_manifest),
            "--generate-sdcs",
            str(sdc_dir),
            "--per-scenario",
        ]
    )
    assert gen_code == 0
    gen_manifest = load_budget_manifest(sdc_dir / "budget_manifest.json", require_sdcs=True)
    assert gen_manifest.chip == "pulp_croc"


def test_budget_report_sarif_on_failing_manifest(tmp_path: Path):
    drv_sdc = tmp_path / "drv.sdc"
    rcv_sdc = tmp_path / "rcv.sdc"
    drv_sdc.write_text(
        "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
        "set_output_delay -max -clock clk_sys 6.0 [get_ports out_bus]\n",
        encoding="utf-8",
    )
    rcv_sdc.write_text(
        "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
        "set_input_delay -max -clock clk_sys 5.0 [get_ports in_bus]\n",
        encoding="utf-8",
    )
    manifest_path = tmp_path / "failing_budget.json"
    manifest_path.write_text(
        json.dumps(
            {
                "chip": "test_chip",
                "blocks": {"drv": str(drv_sdc), "rcv": str(rcv_sdc)},
                "scenarios": {
                    "functional_ss_slow": {
                        "mode": "functional",
                        "corner": "ss_slow",
                        "check": "setup",
                    }
                },
                "interfaces": [
                    {
                        "name": "drv_to_rcv",
                        "driver_block": "drv",
                        "receiver_block": "rcv",
                        "clock": "clk_sys",
                        "period_ns": 10.0,
                        "scenarios": [
                            {
                                "scenario": "functional_ss_slow",
                                "mode": "functional",
                                "check": "setup",
                                "driver": {"port": "out_bus", "output_delay_max_ns": 6.0},
                                "receiver": {"port": "in_bus", "input_delay_max_ns": 5.0},
                                "interconnect_delay_ns": 0.5,
                                "setup_margin_ns": 0.5,
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    sarif_out = tmp_path / "failing.sarif"
    code, _ = _run_cli(
        [
            "budget",
            "report",
            "--manifest",
            str(manifest_path),
            "--format",
            "sarif",
            "--output",
            str(sarif_out),
        ]
    )
    assert code == 1
    sarif = json.loads(sarif_out.read_text(encoding="utf-8"))
    assert sarif["version"] == "2.1.0"
    run = sarif["runs"][0]
    assert len(run["results"]) >= 1
    first = run["results"][0]
    assert first["ruleId"]
    assert first["level"] == "error"
    assert "rta/budgetFindingId/v1" in first["fingerprints"]
    assert first["properties"]["interface"] == "drv_to_rcv"
    assert run["properties"]["passed"] is False
