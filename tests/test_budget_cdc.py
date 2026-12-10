from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any, Dict

import pytest

import cli
from rta.engine.budget.io_budget import (
    BudgetManifestError,
    format_budget_report,
    load_budget_manifest,
    validate_io_budgets,
)
from rta.engine.context.design_context import DesignContext


REPO_ROOT = Path(__file__).resolve().parent.parent
CROC_BUDGET = REPO_ROOT / "benchmarks" / "croc_budget" / "croc_io_budget.json"
CROC_CDC_BUDGET = REPO_ROOT / "benchmarks" / "croc_budget" / "croc_cdc_budget.json"
CROC_FILESET = REPO_ROOT / "benchmarks" / "croc_budget" / "croc_rtl_fileset.json"
_SKIP_NO_CROC = pytest.mark.skipif(
    not (REPO_ROOT / "benchmarks" / "croc" / "rtl" / "croc_soc.sv").is_file(),
    reason="PULP Croc benchmark RTL checkout not present",
)


def _write_case(
    tmp_path: Path,
    blocks_sdc: Dict[str, str],
    interfaces: list,
    **extra: Any,
) -> Path:
    blocks = {}
    for bname, txt in blocks_sdc.items():
        p = tmp_path / f"{bname}.sdc"
        p.write_text(txt, encoding="utf-8")
        blocks[bname] = p.name
    payload: Dict[str, Any] = {"blocks": blocks, "interfaces": interfaces}
    payload.update(extra)
    mp = tmp_path / "budget.json"
    mp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return mp


@_SKIP_NO_CROC
def test_croc_cdc_budget_passes_and_emits_all_report_formats(tmp_path: Path, capsys) -> None:
    html_out = tmp_path / "croc_cdc.html"

    # 1. JSON format
    with pytest.raises(SystemExit) as exc_json:
        cli.main([
            "budget", "cdc",
            "--manifest", str(CROC_CDC_BUDGET),
            "--rtl-fileset", str(CROC_FILESET),
            "--format", "json",
        ])
    assert exc_json.value.code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["passed"] is True
    assert payload["summary"]["total_checks"] == 24
    assert payload["summary"]["passed_checks"] == 24
    cv = payload["cdc_validation"]
    assert cv["passed"] is True
    assert cv["summary"]["clocks"] >= 3
    assert cv["summary"]["violations"] == 0
    assert {ic["crossing_type"] for ic in cv["interface_checks"]} == {"data", "control", "quasi_static", "source_synchronous"}
    assert any(ic["stability_assumption"] for ic in cv["interface_checks"])
    assert all(ic["owner"] and ic["rationale"] for ic in cv["interface_checks"])

    # 2. CSV format includes CDC columns while ending every row cleanly
    with pytest.raises(SystemExit) as exc_csv:
        cli.main([
            "budget", "cdc",
            "--manifest", str(CROC_CDC_BUDGET),
            "--format", "csv",
        ])
    assert exc_csv.value.code == 0
    csv_out = capsys.readouterr().out
    rows = list(csv.reader(io.StringIO(csv_out)))
    assert len(rows) == 25
    assert {"crossing_type", "protocol", "synchronizer_stages", "stability_assumption", "owner", "rationale", "cdc_reason"} <= set(rows[0])
    assert all(r[-1] == "PASS" for r in rows[1:])

    # 3. Text format includes crossing type & metadata
    with pytest.raises(SystemExit) as exc_txt:
        cli.main(["budget", "cdc", "--manifest", str(CROC_CDC_BUDGET), "--format", "text"])
    assert exc_txt.value.code == 0
    txt_out = capsys.readouterr().out
    assert "type=quasi_static" in txt_out
    assert "stability=" in txt_out
    assert "owner=" in txt_out

    # 4. HTML format renders all requested columns cleanly
    with pytest.raises(SystemExit) as exc_html:
        cli.main([
            "budget", "cdc",
            "--manifest", str(CROC_CDC_BUDGET),
            "--rtl-fileset", str(CROC_FILESET),
            "--format", "html",
            "-o", str(html_out),
        ])
    assert exc_html.value.code == 0
    html_txt = html_out.read_text(encoding="utf-8")
    assert "Clock-Domain &amp; CDC Validation" in html_txt
    assert "Crossing Type" in html_txt
    assert "Stability Assumption" in html_txt
    assert "Owner &amp; Rationale" in html_txt
    assert "quasi_static" in html_txt
    assert "source_synchronous" in html_txt


@_SKIP_NO_CROC
def test_croc_baseline_budget_cdc_audit_catches_missing_groups_resets_and_scan(capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main([
            "budget", "report",
            "--manifest", str(CROC_BUDGET),
            "--rtl-fileset", str(CROC_FILESET),
            "--check-cdc",
            "--format", "json",
        ])
    assert exc.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["passed"] is False
    codes = {f["code"] for f in payload["cdc_validation"]["findings"]}
    assert "IOB-CDC-002" in codes
    assert "IOB-CDC-004" in codes
    assert "IOB-CDC-005" in codes


def test_cross_clock_interface_requires_valid_crossing_type(tmp_path: Path) -> None:
    # 1. Missing crossing_type on cross-clock interface -> BudgetManifestError
    mp_missing = _write_case(
        tmp_path,
        blocks_sdc={
            "a": "create_clock -name clk_a -period 10.0 [get_ports ca_i]\nset_output_delay -max -clock clk_a 2.0 [get_ports p_o]\n",
            "b": "create_clock -name clk_b -period 20.0 [get_ports cb_i]\nset_input_delay -max -clock clk_b 2.0 [get_ports p_i]\n",
        },
        interfaces=[{
            "name": "a_to_b",
            "driver_block": "a",
            "receiver_block": "b",
            "clock": "clk_a",
            "period_ns": 10.0,
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "check": "setup",
                "driver": {"port": "p_o", "clock": "clk_a", "output_delay_max_ns": 2.0},
                "receiver": {"port": "p_i", "clock": "clk_b", "input_delay_max_ns": 2.0},
                "interconnect_delay_ns": 0.2,
                "setup_margin_ns": 0.5,
            }],
        }],
    )
    with pytest.raises(BudgetManifestError, match="requires explicit 'crossing_type'"):
        load_budget_manifest(mp_missing)

    # 2. Unknown crossing_type -> never silently accepted
    mp_unknown = _write_case(
        tmp_path,
        blocks_sdc={
            "a": "create_clock -name clk_a -period 10.0 [get_ports ca_i]\n",
            "b": "create_clock -name clk_b -period 20.0 [get_ports cb_i]\n",
        },
        interfaces=[{
            "name": "a_to_b",
            "driver_block": "a",
            "receiver_block": "b",
            "clock": "clk_a",
            "period_ns": 10.0,
            "crossing_type": "mystery_cdc",
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "check": "setup",
                "driver": {"port": "p_o", "clock": "clk_a", "output_delay_max_ns": 2.0},
                "receiver": {"port": "p_i", "clock": "clk_b", "input_delay_max_ns": 2.0},
            }],
        }],
    )
    with pytest.raises(BudgetManifestError, match="crossing_type must be one of"):
        load_budget_manifest(mp_unknown)


def test_valid_2ff_control_crossing_and_stages_check(tmp_path: Path) -> None:
    mp = _write_case(
        tmp_path,
        blocks_sdc={
            "drv": (
                "create_clock -name clk_100 -period 10.0 [get_ports clk1_i]\n"
                "create_clock -name clk_40 -period 25.0 [get_ports clk2_i]\n"
                "set_clock_groups -asynchronous -group {clk_100} -group {clk_40}\n"
                "set_output_delay -max -clock clk_100 3.0 [get_ports irq_o]\n"
            ),
            "rcv": (
                "create_clock -name clk_100 -period 10.0 [get_ports clk1_i]\n"
                "create_clock -name clk_40 -period 25.0 [get_ports clk2_i]\n"
                "set_clock_groups -asynchronous -group {clk_100} -group {clk_40}\n"
                "set_input_delay -max -clock clk_40 3.0 [get_ports irq_i]\n"
                "set_max_delay 6.5 -from [get_ports irq_o] -to [get_ports irq_i]\n"
            ),
        },
        interfaces=[{
            "name": "ctrl_irq",
            "driver_block": "drv",
            "receiver_block": "rcv",
            "clock": "clk_100",
            "period_ns": 10.0,
            "crossing_type": "control",
            "protocol": "2ff",
            "synchronizer_stages": 2,
            "owner": "soc-ctrl",
            "rationale": "Single-bit level interrupt synchronized with 2FF",
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "check": "setup",
                "driver": {"port": "irq_o", "clock": "clk_100", "output_delay_max_ns": 3.0},
                "receiver": {"port": "irq_i", "clock": "clk_40", "input_delay_max_ns": 3.0},
                "interconnect_delay_ns": 0.5,
                "setup_margin_ns": 0.5,
            }],
        }],
    )
    rep = validate_io_budgets(load_budget_manifest(mp), check_cdc=True)
    assert rep.passed is True
    ic = rep.cdc_report.interface_checks[0]
    assert ic.crossing_type == "control"
    assert ic.protocol == "2ff"
    assert ic.synchronizer_stages == 2


def test_valid_async_fifo_data_and_invalid_multibit_data_without_protocol(tmp_path: Path) -> None:
    blocks_sdc = {
        "drv": (
            "create_clock -name clk_a -period 10.0 [get_ports clk_a_i]\n"
            "create_clock -name clk_b -period 12.0 [get_ports clk_b_i]\n"
            "set_clock_groups -asynchronous -group {clk_a} -group {clk_b}\n"
            "set_output_delay -max -clock clk_a 3.0 [get_ports data_bus[*]]\n"
        ),
        "rcv": (
            "create_clock -name clk_a -period 10.0 [get_ports clk_a_i]\n"
            "create_clock -name clk_b -period 12.0 [get_ports clk_b_i]\n"
            "set_clock_groups -asynchronous -group {clk_a} -group {clk_b}\n"
            "set_input_delay -max -clock clk_b 3.0 [get_ports fifo_din[*]]\n"
            "set_max_delay 6.5 -from [get_ports data_bus[*]] -to [get_ports fifo_din[*]]\n"
        ),
    }

    # 1. Valid async_fifo data crossing (gray-coded pointers + valid/ready)
    mp_ok = _write_case(
        tmp_path,
        blocks_sdc=blocks_sdc,
        interfaces=[{
            "name": "dma_fifo",
            "driver_block": "drv",
            "receiver_block": "rcv",
            "clock": "clk_a",
            "period_ns": 10.0,
            "crossing_type": "data",
            "protocol": "async_fifo",
            "data_width": 32,
            "gray_coded": True,
            "synchronizer_stages": 2,
            "owner": "dma-team",
            "rationale": "32-bit DMA stream buffered in dual-clock Gray-pointer async FIFO",
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "check": "setup",
                "driver": {"port": "data_bus[*]", "clock": "clk_a", "output_delay_max_ns": 3.0},
                "receiver": {"port": "fifo_din[*]", "clock": "clk_b", "input_delay_max_ns": 3.0},
                "interconnect_delay_ns": 0.4,
                "setup_margin_ns": 0.5,
            }],
        }],
    )
    assert validate_io_budgets(load_budget_manifest(mp_ok), check_cdc=True).passed is True

    # 2. Invalid multi-bit data crossing using plain 2ff (bit-wise independent) -> IOB-CDC-003
    mp_bad = _write_case(
        tmp_path,
        blocks_sdc=blocks_sdc,
        interfaces=[{
            "name": "dma_raw_bus",
            "driver_block": "drv",
            "receiver_block": "rcv",
            "clock": "clk_a",
            "period_ns": 10.0,
            "crossing_type": "data",
            "protocol": "2ff",
            "data_width": 32,
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "check": "setup",
                "driver": {"port": "data_bus[*]", "clock": "clk_a", "output_delay_max_ns": 3.0},
                "receiver": {"port": "fifo_din[*]", "clock": "clk_b", "input_delay_max_ns": 3.0},
                "interconnect_delay_ns": 0.4,
                "setup_margin_ns": 0.5,
            }],
        }],
    )
    rep_bad = validate_io_budgets(load_budget_manifest(mp_bad), check_cdc=True)
    assert rep_bad.passed is False
    assert any(f.code == "IOB-CDC-003" and "multi-bit" in f.message for f in rep_bad.findings)


def test_valid_quasi_static_configuration_crossing_without_synchronizer(tmp_path: Path) -> None:
    blocks_sdc = {
        "cfg": (
            "create_clock -name clk_apb -period 20.0 [get_ports pclk_i]\n"
            "create_clock -name clk_core -period 10.0 [get_ports clk_i]\n"
            "set_clock_groups -asynchronous -group {clk_apb} -group {clk_core}\n"
            "set_output_delay -max -clock clk_apb 4.0 [get_ports cfg_mode[*]]\n"
        ),
        "core": (
            "create_clock -name clk_apb -period 20.0 [get_ports pclk_i]\n"
            "create_clock -name clk_core -period 10.0 [get_ports clk_i]\n"
            "set_clock_groups -asynchronous -group {clk_apb} -group {clk_core}\n"
            "set_input_delay -max -clock clk_core 4.0 [get_ports cfg_mode_i[*]]\n"
        ),
    }

    # Valid quasi_static: NO generic synchronizer needed, explicit stability_assumption + rationale required
    mp_ok = _write_case(
        tmp_path,
        blocks_sdc=blocks_sdc,
        interfaces=[{
            "name": "cfg_strap",
            "driver_block": "cfg",
            "receiver_block": "core",
            "clock": "clk_apb",
            "period_ns": 10.0,
            "crossing_type": "quasi_static",
            "stability_assumption": "Written once during boot while core_en=0 and held constant at runtime",
            "data_width": 8,
            "owner": "soc-boot",
            "rationale": "Static configuration CSRs never toggle during active core execution",
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "check": "setup",
                "driver": {"port": "cfg_mode[*]", "clock": "clk_apb", "output_delay_max_ns": 4.0},
                "receiver": {"port": "cfg_mode_i[*]", "clock": "clk_core", "input_delay_max_ns": 4.0},
                "interconnect_delay_ns": 0.5,
                "setup_margin_ns": 0.5,
            }],
        }],
    )
    rep_ok = validate_io_budgets(load_budget_manifest(mp_ok), check_cdc=True)
    assert rep_ok.passed is True

    # Missing stability_assumption -> flagged cleanly by IOB-CDC-003
    mp_missing = _write_case(
        tmp_path,
        blocks_sdc=blocks_sdc,
        interfaces=[{
            "name": "cfg_strap",
            "driver_block": "cfg",
            "receiver_block": "core",
            "clock": "clk_apb",
            "period_ns": 10.0,
            "crossing_type": "quasi_static",
            "rationale": "Missing stability assumption test",
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "check": "setup",
                "driver": {"port": "cfg_mode[*]", "clock": "clk_apb", "output_delay_max_ns": 4.0},
                "receiver": {"port": "cfg_mode_i[*]", "clock": "clk_core", "input_delay_max_ns": 4.0},
                "interconnect_delay_ns": 0.5,
                "setup_margin_ns": 0.5,
            }],
        }],
    )
    rep_bad = validate_io_budgets(load_budget_manifest(mp_missing), check_cdc=True)
    assert rep_bad.passed is False
    assert any(f.code == "IOB-CDC-003" and "stability_assumption" in f.message for f in rep_bad.findings)


def test_invalid_reset_crossing_without_synchronizer_iob_cdc_004(tmp_path: Path) -> None:
    mp = _write_case(
        tmp_path,
        blocks_sdc={
            "pmu": (
                "create_clock -name clk_rtc -period 50.0 [get_ports ref_clk_i]\n"
                "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
                "set_clock_groups -asynchronous -group {clk_rtc} -group {clk_sys}\n"
                "set_output_delay -max -clock clk_rtc 5.0 [get_ports pmu_rst_no]\n"
            ),
            "soc": (
                "create_clock -name clk_rtc -period 50.0 [get_ports ref_clk_i]\n"
                "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
                "set_clock_groups -asynchronous -group {clk_rtc} -group {clk_sys}\n"
                "set_input_delay -max -clock clk_sys 2.0 [get_ports sys_rst_ni]\n"
            ),
        },
        interfaces=[{
            "name": "pmu_reset",
            "driver_block": "pmu",
            "receiver_block": "soc",
            "clock": "clk_rtc",
            "period_ns": 10.0,
            "crossing_type": "reset",
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "check": "setup",
                "driver": {"port": "pmu_rst_no", "clock": "clk_rtc", "output_delay_max_ns": 5.0},
                "receiver": {"port": "sys_rst_ni", "clock": "clk_sys", "input_delay_max_ns": 2.0},
                "interconnect_delay_ns": 0.5,
                "setup_margin_ns": 0.5,
            }],
        }],
    )
    rep = validate_io_budgets(load_budget_manifest(mp), check_cdc=True)
    assert rep.passed is False
    assert any(f.code == "IOB-CDC-004" and "reset" in f.message.lower() for f in rep.findings)


def test_valid_source_synchronous_interface_without_2ff(tmp_path: Path) -> None:
    mp = _write_case(
        tmp_path,
        blocks_sdc={
            "tx_phy": (
                "create_clock -name clk_tx -period 10.0 [get_ports tx_clk_i]\n"
                "set_output_delay -max -clock clk_tx 2.5 [get_ports rgmii_txd[*]]\n"
            ),
            "rx_mac": (
                "create_clock -name clk_rx -period 10.0 [get_ports rx_clk_i]\n"
                "set_input_delay -max -clock clk_rx 2.5 [get_ports rgmii_rxd[*]]\n"
            ),
        },
        interfaces=[{
            "name": "rgmii_ssync",
            "driver_block": "tx_phy",
            "receiver_block": "rx_mac",
            "clock": "clk_tx",
            "period_ns": 10.0,
            "crossing_type": "source_synchronous",
            "protocol": "source_sync_ddr",
            "data_width": 4,
            "owner": "io-phy",
            "rationale": "Center-aligned RGMII DDR source-synchronous data+clock bus",
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "check": "setup",
                "driver": {"port": "rgmii_txd[*]", "clock": "clk_tx", "output_delay_max_ns": 2.5},
                "receiver": {"port": "rgmii_rxd[*]", "clock": "clk_rx", "input_delay_max_ns": 2.5},
                "interconnect_delay_ns": 0.6,
                "setup_margin_ns": 0.5,
            }],
        }],
    )
    rep = validate_io_budgets(load_budget_manifest(mp), check_cdc=True)
    assert rep.passed is True
    ic = rep.cdc_report.interface_checks[0]
    assert ic.crossing_type == "source_synchronous"
    assert ic.protocol == "source_sync_ddr"


def test_custom_crossing_missing_owner_and_rationale_fails_iob_cdc_003(tmp_path: Path) -> None:
    blocks_sdc = {
        "a": (
            "create_clock -name clk_a -period 10.0 [get_ports clk_a_i]\n"
            "create_clock -name clk_b -period 10.0 [get_ports clk_b_i]\n"
            "set_clock_groups -asynchronous -group {clk_a} -group {clk_b}\n"
            "set_output_delay -max -clock clk_a 2.0 [get_ports cust_o]\n"
        ),
        "b": (
            "create_clock -name clk_a -period 10.0 [get_ports clk_a_i]\n"
            "create_clock -name clk_b -period 10.0 [get_ports clk_b_i]\n"
            "set_clock_groups -asynchronous -group {clk_a} -group {clk_b}\n"
            "set_input_delay -max -clock clk_b 2.0 [get_ports cust_i]\n"
        ),
    }

    mp_missing = _write_case(
        tmp_path,
        blocks_sdc=blocks_sdc,
        interfaces=[{
            "name": "cust_cdc",
            "driver_block": "a",
            "receiver_block": "b",
            "clock": "clk_a",
            "period_ns": 10.0,
            "crossing_type": "custom",
            "protocol": "mcp_hold_certified",
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "check": "setup",
                "driver": {"port": "cust_o", "clock": "clk_a", "output_delay_max_ns": 2.0},
                "receiver": {"port": "cust_i", "clock": "clk_b", "input_delay_max_ns": 2.0},
                "interconnect_delay_ns": 0.2,
                "setup_margin_ns": 0.5,
            }],
        }],
    )
    rep_bad = validate_io_budgets(load_budget_manifest(mp_missing), check_cdc=True)
    assert rep_bad.passed is False
    f_msgs = [f.message for f in rep_bad.findings if f.code == "IOB-CDC-003"]
    assert any("owner" in m and "rationale" in m for m in f_msgs)

    # Supplying owner + rationale + approved validation method passes cleanly
    mp_ok = _write_case(
        tmp_path,
        blocks_sdc=blocks_sdc,
        interfaces=[{
            "name": "cust_cdc",
            "driver_block": "a",
            "receiver_block": "b",
            "clock": "clk_a",
            "period_ns": 10.0,
            "crossing_type": "custom",
            "protocol": "mcp_hold_certified",
            "owner": "cdc-signoff@example.com",
            "rationale": "Mesochronous PLL-aligned integer phase window verified in SpyGlass CDC",
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "check": "setup",
                "driver": {"port": "cust_o", "clock": "clk_a", "output_delay_max_ns": 2.0},
                "receiver": {"port": "cust_i", "clock": "clk_b", "input_delay_max_ns": 2.0},
                "interconnect_delay_ns": 0.2,
                "setup_margin_ns": 0.5,
            }],
        }],
    )
    rep_ok = validate_io_budgets(load_budget_manifest(mp_ok), check_cdc=True)
    assert rep_ok.passed is True


def test_driver_receiver_clock_relationship_conflicts_iob_cdc_001(tmp_path: Path) -> None:
    mp = _write_case(
        tmp_path,
        blocks_sdc={
            "blk_a": (
                "create_clock -name clk_a -period 10.0 [get_ports clk_a_i]\n"
                "set_output_delay -max -clock clk_a 2.0 [get_ports req_o]\n"
            ),
            "blk_b": (
                "create_clock -name clk_b -period 8.0 [get_ports clk_b_i]\n"
                "set_clock_groups -asynchronous -group {clk_a} -group {clk_b}\n"
                "set_input_delay -max -clock clk_b 2.0 [get_ports req_i]\n"
            ),
        },
        interfaces=[{
            "name": "a_to_b",
            "driver_block": "blk_a",
            "receiver_block": "blk_b",
            "clock": "clk_a",
            "period_ns": 10.0,
            "clock_relationship": "synchronous",
            "crossing_type": "control",
            "protocol": "2ff",
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "check": "setup",
                "driver": {"port": "req_o", "clock": "clk_a", "output_delay_max_ns": 2.0},
                "receiver": {"port": "req_i", "clock": "clk_b", "input_delay_max_ns": 2.0},
                "interconnect_delay_ns": 0.2,
                "setup_margin_ns": 0.5,
            }],
        }],
    )
    rep = validate_io_budgets(load_budget_manifest(mp))
    assert rep.passed is False
    assert any(f.code == "IOB-CDC-001" for f in rep.findings)


def test_missing_clock_groups_detected_iob_cdc_002(tmp_path: Path) -> None:
    mp = _write_case(
        tmp_path,
        blocks_sdc={
            "blk_a": (
                "create_clock -name clk_fast -period 5.0 [get_ports clk_fast_i]\n"
                "set_output_delay -max -clock clk_fast 1.5 [get_ports data_o]\n"
            ),
            "blk_b": (
                "create_clock -name clk_slow -period 20.0 [get_ports clk_slow_i]\n"
                "set_input_delay -max -clock clk_slow 1.5 [get_ports data_i]\n"
                "set_max_delay 4.0 -from [get_ports data_o] -to [get_ports data_i]\n"
            ),
        },
        interfaces=[{
            "name": "fast_to_slow",
            "driver_block": "blk_a",
            "receiver_block": "blk_b",
            "clock": "clk_fast",
            "period_ns": 5.0,
            "clock_relationship": "asynchronous",
            "crossing_type": "control",
            "protocol": "2ff",
            "synchronizer_stages": 2,
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "check": "setup",
                "driver": {"port": "data_o", "clock": "clk_fast", "output_delay_max_ns": 1.5},
                "receiver": {"port": "data_i", "clock": "clk_slow", "input_delay_max_ns": 1.5},
                "interconnect_delay_ns": 0.3,
                "setup_margin_ns": 0.2,
            }],
        }],
    )
    rep = validate_io_budgets(load_budget_manifest(mp))
    assert rep.passed is False
    assert any(f.code == "IOB-CDC-002" for f in rep.findings)


def test_scan_mode_clocking_and_case_analysis_inversion_iob_cdc_005(tmp_path: Path) -> None:
    func_sdc = (
        "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
        "set_case_analysis 0 [get_ports scan_en]\n"
        "set_output_delay -max -clock clk_sys 2.0 [get_ports q_o]\n"
    )
    rcv_sdc = (
        "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
        "set_input_delay -max -clock clk_sys 2.0 [get_ports d_i]\n"
    )
    (tmp_path / "drv_func.sdc").write_text(func_sdc, encoding="utf-8")
    (tmp_path / "drv_scan_bad.sdc").write_text(func_sdc, encoding="utf-8")
    (tmp_path / "rcv.sdc").write_text(rcv_sdc, encoding="utf-8")

    mp = tmp_path / "scan_budget.json"
    mp.write_text(json.dumps({
        "blocks": {"drv": "drv_func.sdc", "rcv": "rcv.sdc"},
        "scan": {"enable_signal": "scan_en", "functional_value": "0", "scan_value": "1"},
        "scenarios": {
            "functional_ss_slow": {"mode": "functional", "corner": "ss_slow", "check": "setup", "blocks": {"drv": "drv_func.sdc"}},
            "scan_ss_slow": {"mode": "scan", "corner": "ss_slow", "check": "setup", "blocks": {"drv": "drv_scan_bad.sdc"}},
        },
        "interfaces": [{
            "name": "scan_if",
            "driver_block": "drv",
            "receiver_block": "rcv",
            "clock": "clk_sys",
            "period_ns": 10.0,
            "crossing_type": "scan",
            "scenarios": [
                {
                    "scenario": "functional_ss_slow",
                    "driver": {"port": "q_o", "output_delay_max_ns": 2.0},
                    "receiver": {"port": "d_i", "input_delay_max_ns": 2.0},
                    "interconnect_delay_ns": 0.2,
                    "setup_margin_ns": 0.5,
                },
                {
                    "scenario": "scan_ss_slow",
                    "driver": {"port": "q_o", "output_delay_max_ns": 2.0},
                    "receiver": {"port": "d_i", "input_delay_max_ns": 2.0},
                    "interconnect_delay_ns": 0.2,
                    "setup_margin_ns": 0.5,
                },
            ],
        }],
    }), encoding="utf-8")
    rep_bad = validate_io_budgets(load_budget_manifest(mp), check_cdc=True)
    assert rep_bad.passed is False
    assert any(f.code == "IOB-CDC-005" and "inversion" in f.message for f in rep_bad.findings)

    (tmp_path / "drv_scan_bad.sdc").write_text(
        func_sdc.replace("set_case_analysis 0", "set_case_analysis 1"),
        encoding="utf-8",
    )
    rep_good = validate_io_budgets(load_budget_manifest(mp), check_cdc=True)
    assert rep_good.passed is True


def test_cross_domain_budget_consistency_period_mismatch_iob_cdc_006(tmp_path: Path) -> None:
    mp = _write_case(
        tmp_path,
        blocks_sdc={
            "drv": (
                "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
                "set_output_delay -max -clock clk_sys 3.0 [get_ports sig_o]\n"
            ),
            "rcv": (
                "create_clock -name clk_sys -period 8.0 [get_ports clk_i]\n"
                "set_input_delay -max -clock clk_sys 3.0 [get_ports sig_i]\n"
            ),
        },
        interfaces=[{
            "name": "drv_to_rcv",
            "driver_block": "drv",
            "receiver_block": "rcv",
            "clock": "clk_sys",
            "period_ns": 10.0,
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "check": "setup",
                "driver": {"port": "sig_o", "output_delay_max_ns": 3.0},
                "receiver": {"port": "sig_i", "input_delay_max_ns": 3.0},
                "interconnect_delay_ns": 0.5,
                "setup_margin_ns": 0.5,
            }],
        }],
    )
    rep = validate_io_budgets(load_budget_manifest(mp))
    assert rep.passed is False
    cdc006 = [f for f in rep.findings if f.code == "IOB-CDC-006"]
    assert len(cdc006) >= 2
    assert any("cross-block period mismatch" in f.message for f in cdc006)
    assert any("budget period inconsistency" in f.message for f in cdc006)
