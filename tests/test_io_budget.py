"""Unit and CLI integration tests for Ṛta v2 Hierarchical SoC I/O-Budget Engine."""

import json
import sys
from pathlib import Path

import pytest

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
        assert "10/10 passed" in out_txt
        for iface in ("core_to_sram", "core_to_uart", "croc_to_user", "uart_to_pad", "gpio_to_pad"):
            assert iface in out_txt
        assert "functional_ss_slow" in out_txt
        assert "scan_ss_slow" in out_txt

        code_json, out_json, _ = _run_cli(
            ["budget", "--manifest", str(CROC_MANIFEST), "--format", "json"],
            capsys,
        )
        assert code_json == 0
        payload = json.loads(out_json)
        assert payload["passed"] is True
        assert payload["summary"]["total_checks"] == 10
        assert payload["summary"]["passed_checks"] == 10
        assert payload["summary"]["failed_checks"] == 0
        assert {r["mode"] for r in payload["results"]} == {"functional", "scan"}

        code_csv, out_csv, _ = _run_cli(
            ["budget", "--manifest", str(CROC_MANIFEST), "--format", "csv"],
            capsys,
        )
        assert code_csv == 0
        csv_lines = [ln for ln in out_csv.strip().splitlines() if ln]
        assert len(csv_lines) == 11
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
        assert rt_data["summary"]["passed_checks"] == 10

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
