"""Unit and CLI integration tests for Ṛta v2 Hierarchical SoC I/O-Budget Engine."""

import json
import sys
from pathlib import Path

import pytest


def _probe_tcl() -> bool:
    """Return True if tkinter.Tcl() initializes and evaluates Tcl cleanly."""
    try:
        import tkinter
        return tkinter.Tcl().eval("expr {1 + 1}") == "2"
    except Exception:
        return False


_TCL_OK = _probe_tcl()
requires_tcl = pytest.mark.skipif(
    not _TCL_OK,
    reason="Tcl interpreter unavailable on this runner",
)

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cli
from io_budget import (
    BudgetManifestError,
    extract_io_delays,
    load_budget_manifest,
    validate_budget_data,
    validate_io_budgets,
)

CROC_MANIFEST = ROOT / "benchmarks" / "croc_budget" / "croc_io_budget.json"


def _run_cli(argv, capsys):
    with pytest.raises(SystemExit) as exc_info:
        cli.main(argv)
    captured = capsys.readouterr()
    return exc_info.value.code, captured.out, captured.err


def _write_case(tmp_path: Path, blocks_sdc: dict, interfaces: list) -> Path:
    blocks_map = {}
    for bname, content in blocks_sdc.items():
        p = tmp_path / f"{bname}.sdc"
        p.write_text(content, encoding="utf-8")
        blocks_map[bname] = p.name
    mpath = tmp_path / "manifest.json"
    mpath.write_text(
        json.dumps({"blocks": blocks_map, "interfaces": interfaces}, indent=2),
        encoding="utf-8",
    )
    return mpath


class TestCrocBenchmarkClosure:
    def test_croc_io_budget_clean_closure_cli_text_json_csv(self, capsys):
        assert CROC_MANIFEST.is_file(), "PULP Croc benchmark manifest missing"

        code, out_txt, _ = _run_cli(
            ["budget", "--manifest", str(CROC_MANIFEST)],
            capsys,
        )
        assert code == 0
        assert "20/20 passed" in out_txt
        for iface in ("core_to_sram", "core_to_uart", "croc_to_user", "uart_to_pad", "gpio_to_pad"):
            assert iface in out_txt
        for sc in ("functional_ss_slow", "functional_ff_fast", "scan_ss_slow", "scan_ff_fast"):
            assert sc in out_txt

        code_json, out_json, _ = _run_cli(
            ["budget", "--manifest", str(CROC_MANIFEST), "--format", "json"],
            capsys,
        )
        assert code_json == 0
        payload = json.loads(out_json)
        assert payload["passed"] is True
        assert payload["summary"]["total_checks"] == 20
        assert payload["summary"]["passed_checks"] == 20
        assert payload["summary"]["failed_checks"] == 0
        assert {r["mode"] for r in payload["results"]} == {"functional", "scan"}
        assert {r["check"] for r in payload["results"]} == {"setup", "hold"}

        code_csv, out_csv, _ = _run_cli(
            ["budget", "--manifest", str(CROC_MANIFEST), "--format", "csv"],
            capsys,
        )
        assert code_csv == 0
        csv_lines = [ln for ln in out_csv.strip().splitlines() if ln]
        assert len(csv_lines) == 21
        assert all(ln.endswith(",PASS") for ln in csv_lines[1:])


class TestBudgetViolationDetection:
    def test_setup_budget_overrun_returns_exit_1(self, tmp_path, capsys):
        mpath = _write_case(
            tmp_path,
            blocks_sdc={
                "drv": "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
                       "set_output_delay -max -clock clk_sys 5.5 [get_ports req_o]\n",
                "rcv": "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
                       "set_input_delay -max -clock clk_sys 4.5 [get_ports req_i]\n",
            },
            interfaces=[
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
                            "driver": {"port": "req_o", "output_delay_max_ns": 5.5},
                            "receiver": {"port": "req_i", "input_delay_max_ns": 4.5},
                            "interconnect_delay_ns": 0.4,
                            "setup_margin_ns": 0.5,
                        }
                    ],
                }
            ],
        )

        code, out, _ = _run_cli(
            ["budget", "--manifest", str(mpath), "--format", "json"],
            capsys,
        )
        assert code == 1
        data = json.loads(out)
        assert data["passed"] is False
        assert any(f["code"] == "IOB-005" for f in data["findings"])
        assert data["results"][0]["slack_ns"] == pytest.approx(-0.9)

    def test_hold_budget_violation_returns_exit_1(self, tmp_path, capsys):
        mpath = _write_case(
            tmp_path,
            blocks_sdc={
                "drv": "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
                       "set_output_delay -min -clock clk_sys 0.1 [get_ports req_o]\n",
                "rcv": "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
                       "set_input_delay -min -clock clk_sys 0.1 [get_ports req_i]\n",
            },
            interfaces=[
                {
                    "name": "drv_to_rcv",
                    "driver_block": "drv",
                    "receiver_block": "rcv",
                    "clock": "clk_sys",
                    "period_ns": 10.0,
                    "scenarios": [
                        {
                            "scenario": "functional_ff_fast",
                            "mode": "functional",
                            "check": "hold",
                            "driver": {"port": "req_o", "output_delay_min_ns": 0.1},
                            "receiver": {"port": "req_i", "input_delay_min_ns": 0.1},
                            "interconnect_delay_ns": 0.05,
                            "hold_margin_ns": 0.4,
                        }
                    ],
                }
            ],
        )

        code, out, _ = _run_cli(
            ["budget", "--manifest", str(mpath), "--format", "json"],
            capsys,
        )
        assert code == 1
        data = json.loads(out)
        assert any(f["code"] == "IOB-006" for f in data["findings"])

    def test_sdc_vs_budget_drift_returns_exit_1(self, tmp_path, capsys):
        mpath = _write_case(
            tmp_path,
            blocks_sdc={
                "drv": "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
                       "set_output_delay -max -clock clk_sys 5.2 [get_ports req_o]\n",
                "rcv": "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
                       "set_input_delay -max -clock clk_sys 3.5 [get_ports req_i]\n",
            },
            interfaces=[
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
                            "driver": {"port": "req_o", "output_delay_max_ns": 4.0},
                            "receiver": {"port": "req_i", "input_delay_max_ns": 3.5},
                            "interconnect_delay_ns": 0.5,
                            "setup_margin_ns": 0.5,
                        }
                    ],
                }
            ],
        )

        code, out, _ = _run_cli(
            ["budget", "--manifest", str(mpath), "--format", "json"],
            capsys,
        )
        assert code == 1
        data = json.loads(out)
        assert any(f["code"] == "IOB-003" for f in data["findings"])

    def test_missing_receiver_port_constraint_returns_exit_1(self, tmp_path, capsys):
        mpath = _write_case(
            tmp_path,
            blocks_sdc={
                "drv": "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
                       "set_output_delay -max -clock clk_sys 3.5 [get_ports req_o]\n",
                "rcv": "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
                       "set_input_delay -max -clock clk_sys 3.5 [get_ports other_port]\n",
            },
            interfaces=[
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
                            "driver": {"port": "req_o", "output_delay_max_ns": 3.5},
                            "receiver": {"port": "req_i", "input_delay_max_ns": 3.5},
                            "interconnect_delay_ns": 0.5,
                            "setup_margin_ns": 0.5,
                        }
                    ],
                }
            ],
        )

        code, out, _ = _run_cli(
            ["budget", "--manifest", str(mpath), "--format", "json"],
            capsys,
        )
        assert code == 1
        data = json.loads(out)
        assert any(f["code"] == "IOB-002" for f in data["findings"])


class TestSchemaValidationAndGeneration:
    @pytest.mark.parametrize("bad_data", [
        [],
        {},
        {"blocks": {}, "interfaces": []},
        {"blocks": {"a": "a.sdc"}, "interfaces": []},
        {
            "blocks": {"a": "a.sdc"},
            "interfaces": [
                {
                    "name": "bad_ref",
                    "driver_block": "missing_blk",
                    "receiver_block": "a",
                    "clock": "clk",
                    "period_ns": 10.0,
                    "scenarios": [],
                }
            ],
        },
        {
            "blocks": {"a": "a.sdc"},
            "interfaces": [
                {
                    "name": "bad_period",
                    "driver_block": "a",
                    "receiver_block": "a",
                    "clock": "clk",
                    "period_ns": -5.0,
                    "scenarios": [
                        {
                            "scenario": "s1",
                            "mode": "functional",
                            "check": "setup",
                            "driver": {"port": "p1", "output_delay_max_ns": 1.0},
                            "receiver": {"port": "p2", "input_delay_max_ns": 1.0},
                        }
                    ],
                }
            ],
        },
    ])
    def test_validate_budget_data_rejects_invalid_schemas(self, bad_data):
        with pytest.raises(BudgetManifestError):
            validate_budget_data(bad_data)

    def test_cli_exit_2_on_missing_malformed_or_missing_block_sdc(self, tmp_path, capsys):
        # Missing manifest
        code, _, err = _run_cli(
            ["budget", "--manifest", str(tmp_path / "nope.json")],
            capsys,
        )
        assert code == 2
        assert "budget:" in err

        # Malformed JSON
        bad_json = tmp_path / "bad.json"
        bad_json.write_text("{bad", encoding="utf-8")
        code, _, err = _run_cli(
            ["budget", "--manifest", str(bad_json)],
            capsys,
        )
        assert code == 2
        assert "budget:" in err

        # Valid JSON pointing to nonexistent block SDC
        missing_sdc = tmp_path / "missing_sdc.json"
        missing_sdc.write_text(
            json.dumps({
                "blocks": {"drv": "does_not_exist.sdc", "rcv": "also_missing.sdc"},
                "interfaces": [
                    {
                        "name": "i1",
                        "driver_block": "drv",
                        "receiver_block": "rcv",
                        "clock": "clk",
                        "period_ns": 10.0,
                        "scenarios": [
                            {
                                "scenario": "s1",
                                "mode": "functional",
                                "check": "setup",
                                "driver": {"port": "p1", "output_delay_max_ns": 2.0},
                                "receiver": {"port": "p2", "input_delay_max_ns": 2.0},
                            }
                        ],
                    }
                ],
            }),
            encoding="utf-8",
        )
        code, _, err = _run_cli(
            ["budget", "--manifest", str(missing_sdc)],
            capsys,
        )
        assert code == 2
        assert "does not exist" in err

    def test_generate_sdcs_roundtrip_passes_rta_budget_with_exit_0(self, tmp_path, capsys):
        gen_dir = tmp_path / "generated_sdcs"
        code, out, _ = _run_cli(
            ["budget", "--manifest", str(CROC_MANIFEST), "--generate-sdcs", str(gen_dir), "--format", "json"],
            capsys,
        )
        assert code == 0
        gen_info = json.loads(out)
        assert set(gen_info["generated"].keys()) == {"croc_top", "croc_domain", "user_domain", "uart", "sram"}
        for p in gen_info["generated"].values():
            assert Path(p).is_file()

        # Copy Croc manifest into gen_dir (blocks already match basenames) and run `rta budget` on generated SDCs
        roundtrip_manifest = gen_dir / "croc_io_budget.json"
        roundtrip_manifest.write_text(CROC_MANIFEST.read_text(encoding="utf-8"), encoding="utf-8")

        rt_code, rt_out, _ = _run_cli(
            ["budget", "--manifest", str(roundtrip_manifest), "--format", "json"],
            capsys,
        )
        assert rt_code == 0
        rt_data = json.loads(rt_out)
        assert rt_data["passed"] is True
        assert rt_data["summary"]["passed_checks"] == 20

    @requires_tcl
    def test_extract_io_delays_supports_tcl_variables_and_wildcards(self):
        sdc = (
            "set TCK 10.0\n"
            "set DLY [expr {$TCK * 0.4}]\n"
            "create_clock -name clk_sys -period $TCK [get_ports clk_i]\n"
            "set_output_delay -max -clock clk_sys $DLY [get_ports {gpio_o[*]}]\n"
        )
        delays = extract_io_delays(sdc)
        assert len(delays) == 1
        assert delays[0].kind == "output"
        assert delays[0].clock == "clk_sys"
        assert delays[0].delay_ns == pytest.approx(4.0)
        assert delays[0].ports == ("gpio_o[*]",)


class TestModeCornerMatrixAndCiGate:
    def test_mode_corner_schema_rejects_mismatched_interface_definition(self):
        bad = {
            "blocks": {"a": "a.sdc", "b": "b.sdc"},
            "scenarios": {
                "functional_ff_fast": {"mode": "functional", "corner": "ff_fast", "check": "hold"},
            },
            "interfaces": [
                {
                    "name": "i1",
                    "driver_block": "a",
                    "receiver_block": "b",
                    "clock": "clk",
                    "period_ns": 10.0,
                    "scenarios": [
                        {
                            "scenario": "functional_ff_fast",
                            "mode": "scan",  # conflicts with scenarios.functional_ff_fast
                            "check": "hold",
                            "driver": {"port": "p1", "output_delay_min_ns": 0.4},
                            "receiver": {"port": "p2", "input_delay_min_ns": 0.4},
                        }
                    ],
                }
            ],
        }
        with pytest.raises(BudgetManifestError, match="conflicts"):
            validate_budget_data(bad)

    def test_missing_scenario_detection_iob_007_and_require_standard(self, tmp_path, capsys):
        drv = tmp_path / "drv.sdc"
        rcv = tmp_path / "rcv.sdc"
        drv.write_text(
            "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
            "set_output_delay -max -clock clk_sys 3.5 [get_ports p_out]\n"
            "set_output_delay -min -clock clk_sys 0.4 [get_ports p_out]\n",
            encoding="utf-8",
        )
        rcv.write_text(
            "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
            "set_input_delay -max -clock clk_sys 4.0 [get_ports p_in]\n"
            "set_input_delay -min -clock clk_sys 0.35 [get_ports p_in]\n",
            encoding="utf-8",
        )
        # Manifest declares 4 standard scenarios, but interface only implements 2
        mpath = tmp_path / "incomplete_matrix.json"
        mpath.write_text(
            json.dumps({
                "blocks": {"drv": "drv.sdc", "rcv": "rcv.sdc"},
                "scenarios": {
                    "functional_ss_slow": {"mode": "functional", "corner": "ss_slow", "check": "setup"},
                    "functional_ff_fast": {"mode": "functional", "corner": "ff_fast", "check": "hold"},
                    "scan_ss_slow": {"mode": "scan", "corner": "ss_slow", "check": "setup"},
                    "scan_ff_fast": {"mode": "scan", "corner": "ff_fast", "check": "hold"},
                },
                "interfaces": [
                    {
                        "name": "if_a",
                        "driver_block": "drv",
                        "receiver_block": "rcv",
                        "clock": "clk_sys",
                        "period_ns": 10.0,
                        "scenarios": [
                            {
                                "scenario": "functional_ss_slow",
                                "driver": {"port": "p_out", "output_delay_max_ns": 3.5},
                                "receiver": {"port": "p_in", "input_delay_max_ns": 4.0},
                                "interconnect_delay_ns": 0.5,
                                "setup_margin_ns": 0.5,
                            },
                            {
                                "scenario": "functional_ff_fast",
                                "driver": {"port": "p_out", "output_delay_min_ns": 0.4},
                                "receiver": {"port": "p_in", "input_delay_min_ns": 0.35},
                                "interconnect_delay_ns": 0.2,
                                "hold_margin_ns": 0.2,
                            },
                        ],
                    }
                ],
            }),
            encoding="utf-8",
        )

        code, out, _ = _run_cli(
            ["budget", "--manifest", str(mpath), "--format", "json"],
            capsys,
        )
        assert code == 1
        data = json.loads(out)
        iob7 = [f for f in data["findings"] if f["code"] == "IOB-007"]
        assert {f["scenario"] for f in iob7} == {"scan_ss_slow", "scan_ff_fast"}

        # --require-scenarios standard on a minimal manifest also detects missing scenarios
        m2 = _write_case(
            tmp_path / "min" if (tmp_path / "min").exists() else tmp_path,
            blocks_sdc={"drv": drv.read_text(), "rcv": rcv.read_text()},
            interfaces=[
                {
                    "name": "if_min",
                    "driver_block": "drv",
                    "receiver_block": "rcv",
                    "clock": "clk_sys",
                    "period_ns": 10.0,
                    "scenarios": [
                        {
                            "scenario": "functional_ss_slow",
                            "mode": "functional",
                            "check": "setup",
                            "driver": {"port": "p_out", "output_delay_max_ns": 3.5},
                            "receiver": {"port": "p_in", "input_delay_max_ns": 4.0},
                            "interconnect_delay_ns": 0.5,
                            "setup_margin_ns": 0.5,
                        }
                    ],
                }
            ],
        )
        code_req, out_req, _ = _run_cli(
            ["budget", "--manifest", str(m2), "--require-scenarios", "standard", "--format", "json"],
            capsys,
        )
        assert code_req == 1
        req_data = json.loads(out_req)
        assert len([f for f in req_data["findings"] if f["code"] == "IOB-007"]) == 3

    def test_per_scenario_sdc_generation_resolution_and_filter(self, tmp_path, capsys):
        gen_dir = tmp_path / "per_sc_sdcs"
        code, out, _ = _run_cli(
            [
                "budget",
                "--manifest", str(CROC_MANIFEST),
                "--generate-sdcs", str(gen_dir),
                "--per-scenario",
                "--format", "json",
            ],
            capsys,
        )
        assert code == 0
        gen_info = json.loads(out)["generated"]
        assert "manifest" in gen_info
        for sc in ("functional_ss_slow", "functional_ff_fast", "scan_ss_slow", "scan_ff_fast"):
            assert (gen_dir / sc / "croc_domain.sdc").is_file()
            assert (gen_dir / sc / "uart.sdc").is_file()

        # Generated per-scenario budget_manifest.json validates cleanly via per-scenario resolution
        rt_code, rt_out, _ = _run_cli(
            ["budget", "--manifest", gen_info["manifest"], "--format", "json"],
            capsys,
        )
        assert rt_code == 0
        rt_data = json.loads(rt_out)
        assert rt_data["passed"] is True
        assert rt_data["summary"]["passed_checks"] == 20

        # --scenario filter restricts evaluation to that single scenario
        f_code, f_out, _ = _run_cli(
            [
                "budget",
                "--manifest", gen_info["manifest"],
                "--scenario", "scan_ff_fast",
                "--format", "json",
            ],
            capsys,
        )
        assert f_code == 0
        f_data = json.loads(f_out)
        assert f_data["summary"]["total_checks"] == 5
        assert {r["scenario"] for r in f_data["results"]} == {"scan_ff_fast"}

    def test_budget_ci_gate_no_regressions_and_strict(self, tmp_path, capsys):
        baseline_file = tmp_path / "budget_baseline.json"
        # Save baseline from clean Croc run
        c_save, _, _ = _run_cli(
            [
                "budget",
                "--manifest", str(CROC_MANIFEST),
                "--save-baseline", str(baseline_file),
                "--format", "json",
            ],
            capsys,
        )
        assert c_save == 0
        assert baseline_file.is_file()

        # Same manifest against baseline with STRICT gate passes (exit 0)
        c_pass, out_pass, _ = _run_cli(
            [
                "budget",
                "--manifest", str(CROC_MANIFEST),
                "--baseline", str(baseline_file),
                "--gate", "STRICT",
                "--format", "json",
            ],
            capsys,
        )
        assert c_pass == 0
        assert json.loads(out_pass)["gate"]["result"] == "PASS"

        # Create a mutated copy where uart_to_pad functional_ss_slow slack regresses (still < 10ns)
        mut_dir = tmp_path / "mut"
        mut_dir.mkdir()
        for p in CROC_MANIFEST.parent.glob("*.sdc"):
            text = p.read_text(encoding="utf-8")
            if p.name == "uart.sdc":
                text = text.replace(
                    "set_output_delay -max -clock clk_sys 3.0 [get_ports {txd_o}]",
                    "set_output_delay -max -clock clk_sys 3.5 [get_ports {txd_o}]",
                )
            (mut_dir / p.name).write_text(text, encoding="utf-8")
        mut_manifest_data = json.loads(CROC_MANIFEST.read_text(encoding="utf-8"))
        for iface in mut_manifest_data["interfaces"]:
            if iface["name"] == "uart_to_pad":
                for sc in iface["scenarios"]:
                    if sc["scenario"] == "functional_ss_slow":
                        sc["driver"]["output_delay_max_ns"] = 3.5
        mut_manifest = mut_dir / "croc_io_budget.json"
        mut_manifest.write_text(json.dumps(mut_manifest_data, indent=2), encoding="utf-8")

        # NO_REGRESSIONS still passes because uart_to_pad still passes closure
        c_nr, out_nr, _ = _run_cli(
            [
                "budget",
                "--manifest", str(mut_manifest),
                "--baseline", str(baseline_file),
                "--gate", "NO_REGRESSIONS",
                "--format", "json",
            ],
            capsys,
        )
        assert c_nr == 0
        assert json.loads(out_nr)["gate"]["result"] == "PASS"

        # STRICT fails due to slack regression (-0.5ns)
        c_strict, out_strict, _ = _run_cli(
            [
                "budget",
                "--manifest", str(mut_manifest),
                "--baseline", str(baseline_file),
                "--gate", "STRICT",
                "--format", "json",
            ],
            capsys,
        )
        assert c_strict == 1
        strict_data = json.loads(out_strict)
        assert strict_data["gate"]["result"] == "FAIL"
        assert len(strict_data["diff"]["slack_regressions"]) == 1

        # Drop scan_ff_fast from gpio_to_pad -> NO_REGRESSIONS fails (newly missing scenario)
        for iface in mut_manifest_data["interfaces"]:
            if iface["name"] == "gpio_to_pad":
                iface["scenarios"] = [s for s in iface["scenarios"] if s["scenario"] != "scan_ff_fast"]
        mut_manifest.write_text(json.dumps(mut_manifest_data, indent=2), encoding="utf-8")

        c_miss, out_miss, _ = _run_cli(
            [
                "budget",
                "--manifest", str(mut_manifest),
                "--baseline", str(baseline_file),
                "--gate", "NO_REGRESSIONS",
                "--format", "json",
            ],
            capsys,
        )
        assert c_miss == 1
        assert json.loads(out_miss)["gate"]["result"] == "FAIL"

        # NO_REGRESSIONS without --baseline returns exit 2
        c_bad, _, err_bad = _run_cli(
            ["budget", "--manifest", str(CROC_MANIFEST), "--gate", "NO_REGRESSIONS"],
            capsys,
        )
        assert c_bad == 2
        assert "--baseline" in err_bad

        # Stale baseline (different tool_version) returns exit 2 with [IOB-BASELINE]
        stale_snap = json.loads(baseline_file.read_text(encoding="utf-8"))
        stale_snap["tool_version"] = "1.5.12"
        stale_file = tmp_path / "stale_version.json"
        stale_file.write_text(json.dumps(stale_snap), encoding="utf-8")
        c_stale, out_stale, _ = _run_cli(
            [
                "budget",
                "--manifest", str(CROC_MANIFEST),
                "--baseline", str(stale_file),
                "--gate", "STRICT",
                "--format", "json",
            ],
            capsys,
        )
        assert c_stale == 2
        stale_gate = json.loads(out_stale)["gate"]
        assert stale_gate["exit_code"] == 2
        assert "[IOB-BASELINE]" in stale_gate["reasons"][0]

        # Chip-mismatched baseline returns exit 2 with [IOB-BASELINE]
        chip_snap = json.loads(baseline_file.read_text(encoding="utf-8"))
        chip_snap["chip"] = "other_soc"
        chip_file = tmp_path / "stale_chip.json"
        chip_file.write_text(json.dumps(chip_snap), encoding="utf-8")
        c_chip, out_chip, _ = _run_cli(
            [
                "budget",
                "--manifest", str(CROC_MANIFEST),
                "--baseline", str(chip_file),
                "--gate", "NO_REGRESSIONS",
                "--format", "json",
            ],
            capsys,
        )
        assert c_chip == 2
        chip_gate = json.loads(out_chip)["gate"]
        assert chip_gate["exit_code"] == 2
        assert "[IOB-BASELINE]" in chip_gate["reasons"][0]
