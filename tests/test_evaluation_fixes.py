"""Regression tests covering all 11 defects from the v2.0.0 blind real-design evaluation."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from rta.api.mcp_server import serve as mcp_serve
from rta.engine.budget.budget_html import render_budget_html
from rta.engine.budget.io_budget import (
    generate_budget_sdcs,
    load_budget_manifest,
    format_budget_report,
    validate_io_budgets,
)
from rta.engine.budget.rtl_netlist import elaborate_rtl_fileset, load_rtl_fileset
from rta.engine.rules.checker import check_sdc

ROOT = Path(__file__).resolve().parents[1]


def _run_rta(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "rta.cli.cli", *args],
        cwd=str(cwd or ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )


# ── P0 #1: Budget summary honesty when non-timing checks fail ────────────────

def test_budget_summary_consistent_on_non_timing_failure(tmp_path: Path) -> None:
    """When timing scenarios pass but CDC/RTL connectivity fails, summary never says 'PASS' or '0 failed' alone."""
    (tmp_path / "rtl.sv").write_text(
        """
module top_soc (input logic clk_sys, input logic rst_ni, output logic [7:0] out_o);
  blk_a u_a (.clk_i(clk_sys), .out_o(out_o));
endmodule
module blk_a (input logic clk_i, output logic [7:0] out_o);
  assign out_o = 8'h00;
endmodule
""",
        encoding="utf-8",
    )
    (tmp_path / "rtl_fileset.json").write_text(
        json.dumps({"top": "top_soc", "root_dir": ".", "source_files": ["rtl.sv"]}),
        encoding="utf-8",
    )
    (tmp_path / "blk_a.sdc").write_text(
        "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
        "set_output_delay -max 2.0 -clock clk_sys [get_ports out_o[*]]\n",
        encoding="utf-8",
    )
    # Missing block blk_missing in RTL forces an IOB-NET-001 error even though timing scenarios pass
    (tmp_path / "blk_b.sdc").write_text(
        "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
        "set_input_delay -max 2.0 -clock clk_sys [get_ports nonexistent_in]\n",
        encoding="utf-8",
    )
    manifest_path = tmp_path / "budget.json"
    manifest_path.write_text(
        json.dumps(
            {
                "chip": "demo",
                "blocks": {"blk_a": "blk_a.sdc", "blk_b": "blk_b.sdc"},
                "interfaces": [
                    {
                        "name": "a_to_b",
                        "driver_block": "blk_a",
                        "receiver_block": "blk_b",
                        "clock": "clk_sys",
                        "period_ns": 10.0,
                        "scenarios": [
                            {
                                "scenario": "functional_ss_slow",
                                "mode": "functional",
                                "corner": "ss_slow",
                                "check": "setup",
                                "driver": {"port": "out_o[*]", "output_delay_max_ns": 2.0},
                                "receiver": {"port": "nonexistent_in", "input_delay_max_ns": 2.0},
                                "setup_margin_ns": 0.5,
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    manifest = load_budget_manifest(manifest_path)
    rtl_fs = load_rtl_fileset(tmp_path / "rtl_fileset.json")
    ctx, rtl_info = elaborate_rtl_fileset(rtl_fs)
    report = validate_io_budgets(manifest, context=ctx, rtl_info=rtl_info)
    assert report.passed is False
    data = report.to_dict()
    assert data["summary"]["passed_checks"] == 1
    assert data["summary"]["failed_checks"] == 0
    assert data["summary"]["active_errors"] >= 1
    assert data["summary"]["violations"] >= 1

    text = format_budget_report(report, fmt="text")
    assert "Hierarchical I/O-Budget Report — FAIL" in text
    assert "Timing Scenarios: 1/1 passed, 0 failed" in text
    assert "non-timing failures:" in text
    assert "0 failed (1 violations)" not in text

    html = render_budget_html(manifest, report)
    assert f">{data['summary']['active_errors']}</div><div class=\"label\">Errors</div>" in html
    assert "IOB-NET-" in html


# ── P0 #2: Exit-code contract (warnings-only exits 0; --gate STRICT exits 1) ─

def test_check_warnings_only_exits_zero_and_gate_strict_exits_one(tmp_path: Path) -> None:
    sdc = tmp_path / "warn_only.sdc"
    # Valid clock + both input/output delays, missing set_clock_uncertainty -> warning only, 0 errors
    sdc.write_text(
        "create_clock -name clk -period 10.0 [get_ports clk]\n"
        "set_input_delay -max 2.0 -clock clk [get_ports in_a]\n"
        "set_output_delay -max 2.0 -clock clk [get_ports out_b]\n",
        encoding="utf-8",
    )
    proc = _run_rta("check", str(sdc), "--json")
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["summary"]["errors"] == 0
    assert payload["summary"]["warnings"] >= 1

    # Save baseline that already has -min delays & propagated clock, so warn_only adds NEW findings -> exits 1 under STRICT
    clean_sdc = tmp_path / "clean.sdc"
    clean_sdc.write_text(
        "set sdc_version 2.2\n"
        "create_clock -name clk -period 10.0 [get_ports clk]\n"
        "set_propagated_clock [get_clocks clk]\n"
        "set_clock_uncertainty 0.1 [get_clocks clk]\n"
        "set_input_delay -max 2.0 -clock clk [get_ports in_a]\n"
        "set_input_delay -min 0.2 -clock clk [get_ports in_a]\n"
        "set_output_delay -max 2.0 -clock clk [get_ports out_b]\n"
        "set_output_delay -min 0.2 -clock clk [get_ports out_b]\n"
        "set_driving_cell -lib_cell BUFX2 [all_inputs]\n"
        "set_load 0.05 [all_outputs]\n",
        encoding="utf-8",
    )
    base_json = tmp_path / "baseline.json"
    p_base = _run_rta("check", str(clean_sdc), "--save-baseline", str(base_json))
    assert p_base.returncode == 0, p_base.stderr

    p_gate = _run_rta("check", str(sdc), "--baseline", str(base_json), "--gate", "STRICT")
    assert p_gate.returncode == 1


# ── P0 #3: Round-trip generate -> check produces zero BLOCKER errors ──────────

def test_roundtrip_cli_generate_to_check_no_blockers(tmp_path: Path) -> None:
    for period in ("10.0", "1.0"):
        out_sdc = tmp_path / f"gen_{period}.sdc"
        gen = _run_rta(
            "generate",
            "--design",
            "DEMO_BLK",
            "--clock",
            f"clk_sys={period}:clk_i",
            "--output",
            str(out_sdc),
        )
        assert gen.returncode == 0, gen.stderr
        chk = _run_rta("check", str(out_sdc), "--json")
        assert chk.returncode == 0, f"period={period}: {chk.stdout}\n{chk.stderr}"
        data = json.loads(chk.stdout)
        assert data["errors"] == [], f"Unexpected blockers for period={period}: {data['errors']}"


def test_roundtrip_budget_generate_sdcs_to_check_no_blockers(tmp_path: Path) -> None:
    manifest_src = ROOT / "rta" / "examples" / "budget_demo" / "io_budget.json"
    manifest = load_budget_manifest(manifest_src)
    out_dir = tmp_path / "out_sdcs"
    written = generate_budget_sdcs(manifest, out_dir, per_scenario=True)
    assert len(written) >= 2
    for sdc_path in written.values():
        if not str(sdc_path).endswith(".sdc"):
            continue
        res = check_sdc(Path(sdc_path).read_text(encoding="utf-8"))
        assert res.errors == [], f"{sdc_path} had BLOCKERs: {res.errors}"

    # Verify non-generated single-direction SDC still triggers SDC-006 error
    plain_driver = "create_clock -name clk -period 10.0 [get_ports clk]\nset_input_delay -max 2.0 -clock clk [get_ports a]\n"
    res_plain = check_sdc(plain_driver, "plain.sdc")
    assert any(e.code == "SDC-006" for e in res_plain.errors)


# ── P1 #4: CLI flag parity (convert --json, report coverage --netlist/--top) ─

def test_convert_json_flag_and_report_coverage_netlist_flags(tmp_path: Path) -> None:
    sdc = tmp_path / "blk.sdc"
    sdc.write_text(
        "create_clock -name clk -period 10.0 [get_ports clk]\n"
        "set_input_delay -max 2.0 -clock clk [get_ports data_i]\n"
        "set_output_delay -max 2.0 -clock clk [get_ports data_o]\n",
        encoding="utf-8",
    )
    netlist = tmp_path / "blk.v"
    netlist.write_text(
        "module blk(input clk, input data_i, input missing_port_i, output data_o);\nendmodule\n",
        encoding="utf-8",
    )

    conv = _run_rta("convert", str(sdc), "--json")
    assert conv.returncode == 0, conv.stderr
    parsed = json.loads(conv.stdout)
    assert "clocks" in parsed

    cov_html = tmp_path / "cov.html"
    rcov = _run_rta(
        "report",
        "coverage",
        str(sdc),
        "--netlist",
        str(netlist),
        "--top",
        "blk",
        "-o",
        str(cov_html),
    )
    assert rcov.returncode == 0, rcov.stderr
    html_text = cov_html.read_text(encoding="utf-8")
    assert "Design-Aware Port Coverage" in html_text
    assert "missing_port_i" in html_text


# ── P1 #5: UTF-8 BOM tolerance across JSON & SDC inputs ──────────────────────

def test_utf8_bom_tolerance_across_inputs(tmp_path: Path) -> None:
    sdc = tmp_path / "bom.sdc"
    sdc.write_text(
        "create_clock -name clk -period 10.0 [get_ports clk]\n"
        "set_input_delay -max 2.0 -clock clk [get_ports in_p]\n"
        "set_output_delay -max 2.0 -clock clk [get_ports out_p]\n",
        encoding="utf-8-sig",
    )
    chk = _run_rta("check", str(sdc), "--json")
    assert chk.returncode == 0, chk.stderr
    assert json.loads(chk.stdout)["errors"] == []

    rtl = tmp_path / "top.sv"
    rtl.write_text("module top_bom(input logic clk, input logic d, output logic q); endmodule\n", encoding="utf-8")
    fs = tmp_path / "rtl_fileset.json"
    fs.write_text(
        json.dumps({"top": "top_bom", "root_dir": ".", "source_files": ["top.sv"]}),
        encoding="utf-8-sig",
    )
    loaded = load_rtl_fileset(fs)
    assert loaded.top_module == "top_bom"


# ── P1 #6: RTL fileset schema accepts both "top" and "top_module" ────────────

def test_rtl_fileset_accepts_top_and_top_module(tmp_path: Path) -> None:
    (tmp_path / "m.sv").write_text(
        """
module my_chip (input logic clk_i, input logic d_i, output logic q_o);
  logic mid_w;
  blk_a u_a (.clk_i(clk_i), .d_i(d_i), .out_o(mid_w));
  blk_b u_b (.clk_i(clk_i), .in_i(mid_w), .q_o(q_o));
endmodule
module blk_a (input logic clk_i, input logic d_i, output logic out_o);
  assign out_o = d_i;
endmodule
module blk_b (input logic clk_i, input logic in_i, output logic q_o);
  assign q_o = in_i;
endmodule
""",
        encoding="utf-8",
    )
    for key in ("top", "top_module"):
        p = tmp_path / f"fs_{key}.json"
        p.write_text(json.dumps({key: "my_chip", "root_dir": ".", "source_files": ["m.sv"]}), encoding="utf-8")
        out_json = tmp_path / f"draft_{key}.json"
        proc = _run_rta("budget", "init-from-rtl", "--rtl-fileset", str(p), "--output", str(out_json))
        assert proc.returncode == 0, f"{key}: {proc.stderr}"
        assert json.loads(out_json.read_text(encoding="utf-8"))["chip"] == "my_chip"


# ── P1 #7: Finding IDs in `rta check --json` match SARIF & work with --waivers ─

def test_check_json_emits_finding_id_matching_sarif_and_waivers(tmp_path: Path) -> None:
    sdc = tmp_path / "sample.sdc"
    sdc.write_text(
        "create_clock -name clk -period 10.0 [get_ports clk]\n"
        "set_input_delay -max 2.0 -clock clk [get_ports in_a]\n"
        "set_output_delay -max 2.0 -clock clk [get_ports out_b]\n",
        encoding="utf-8",
    )
    j_proc = _run_rta("check", str(sdc), "--json")
    s_proc = _run_rta("check", str(sdc), "--format", "sarif")
    assert j_proc.returncode == 0
    assert s_proc.returncode == 0

    j_doc = json.loads(j_proc.stdout)
    s_doc = json.loads(s_proc.stdout)

    json_ids = {item["id"] for item in j_doc["warnings"]}
    sarif_ids = {
        res["fingerprints"]["rta/findingId/v1"]
        for res in s_doc["runs"][0]["results"]
    }
    assert json_ids
    assert json_ids == sarif_ids

    target = j_doc["warnings"][0]
    waivers_path = tmp_path / "waivers.json"
    waivers_path.write_text(
        json.dumps(
            {
                "waivers": [
                    {
                        "id": target["id"],
                        "rule_id": target["code"],
                        "reason": "Known intentional block test omission",
                        "author": "sta-owner",
                        "expires_on": "2099-12-31",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    w_proc = _run_rta("check", str(sdc), "--waivers", str(waivers_path), "--json")
    assert w_proc.returncode == 0
    w_doc = json.loads(w_proc.stdout)
    assert w_doc["waivers"]["active_count"] == 1
    assert target["id"] not in {item["id"] for item in w_doc["warnings"]}


# ── P2 #9: Packaged budget_demo passes budget + RTL validation ───────────────

def test_packaged_budget_demo_passes() -> None:
    demo_dir = ROOT / "rta" / "examples" / "budget_demo"
    proc = _run_rta(
        "budget",
        "--manifest",
        str(demo_dir / "io_budget.json"),
        "--rtl-fileset",
        str(demo_dir / "rtl_fileset.json"),
        "--require-scenarios",
        "standard",
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    assert "Hierarchical I/O-Budget Report — PASS" in proc.stdout


# ── P2 #10: Retired `rta web` points to CLI instead of Streamlit UI ──────────

def test_rta_web_retired_points_to_cli() -> None:
    proc = _run_rta("web")
    assert proc.returncode == 1
    combined = proc.stdout + proc.stderr
    assert "retired" in combined.lower()
    assert "rta check" in combined
    assert "The product tool is the Streamlit UI" not in combined


# ── P3 #11: `rta-mcp --help` exits 0 without hanging on stdin ────────────────

def test_rta_mcp_help_and_version_exit_cleanly(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        mcp_serve(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "rta-mcp" in out
    assert "RTA_MCP_ALLOW_MUTATIONS" in out

    proc = subprocess.run(
        [sys.executable, "-m", "rta.api.mcp_server", "--help"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0
    assert "usage: rta-mcp" in proc.stdout
