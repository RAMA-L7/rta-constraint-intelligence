from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict

import pytest

import cli
from rta.engine.budget.io_budget import load_budget_manifest, validate_io_budgets
from rta.engine.budget.netlist_validation import validate_budget_against_netlist
from rta.engine.context.design_context import DesignContext, parse_verilog


REPO_ROOT = Path(__file__).resolve().parent.parent
CROC_BUDGET = REPO_ROOT / "benchmarks" / "croc_budget" / "croc_io_budget.json"
CROC_NETLIST_MANIFEST = REPO_ROOT / "benchmarks" / "croc_budget" / "croc_netlist_manifest.json"


def _load_croc_inventory() -> Dict[str, Any]:
    return json.loads(CROC_NETLIST_MANIFEST.read_text(encoding="utf-8"))


def _load_croc_budget_dict() -> Dict[str, Any]:
    data = json.loads(CROC_BUDGET.read_text(encoding="utf-8"))
    base_dir = CROC_BUDGET.parent
    data["blocks"] = {k: str((base_dir / v).resolve()) for k, v in data["blocks"].items()}
    return data


def test_croc_budget_netlist_manifest_passes_all_five_interfaces() -> None:
    manifest = load_budget_manifest(CROC_BUDGET)
    ctx = DesignContext.from_inventory(_load_croc_inventory())

    report = validate_io_budgets(manifest, context=ctx)
    assert report.passed is True
    assert report.netlist_report is not None
    assert report.netlist_report.passed is True
    assert report.netlist_report.top_module == "croc_soc"
    assert report.netlist_report.findings == []

    by_iface = {c.interface: c for c in report.netlist_report.checks}
    assert set(by_iface.keys()) == {
        "core_to_sram",
        "core_to_uart",
        "croc_to_user",
        "uart_to_pad",
        "gpio_to_pad",
    }
    assert all(c.connected for c in by_iface.values())
    # Hierarchical wildcard and bus checks
    assert by_iface["core_to_sram"].driver.matched_objects == (
        "i_croc/i_main_xbar/xbar_mem_bank_obi_req[0]",
        "i_croc/i_main_xbar/xbar_mem_bank_obi_req[1]",
    )
    assert by_iface["core_to_sram"].receiver.matched_objects == (
        "i_croc/gen_sram_bank[0]/i_sram_shim/obi_req_i",
        "i_croc/gen_sram_bank[1]/i_sram_shim/obi_req_i",
    )
    assert by_iface["gpio_to_pad"].shared_nets == ("gpio_o",)


def test_netlist_unresolved_block_emits_iob_net_001(tmp_path: Path) -> None:
    budget = _load_croc_budget_dict()
    budget["blocks"]["ghost_block"] = budget["blocks"]["uart"]
    budget["interfaces"][1]["receiver_block"] = "ghost_block"
    bpath = tmp_path / "bad_block_budget.json"
    bpath.write_text(json.dumps(budget), encoding="utf-8")

    manifest = load_budget_manifest(bpath)
    ctx = DesignContext.from_inventory(_load_croc_inventory())
    nrep = validate_budget_against_netlist(manifest, ctx)

    assert nrep.passed is False
    codes = {f.code for f in nrep.findings}
    assert "IOB-NET-001" in codes
    assert any("ghost_block" in f.message for f in nrep.findings if f.code == "IOB-NET-001")


def test_netlist_unresolved_top_port_and_out_of_range_emits_iob_net_002(tmp_path: Path) -> None:
    budget = _load_croc_budget_dict()
    # Out-of-range bit on gpio_o[31:0]
    for sc in budget["interfaces"][4]["scenarios"]:
        sc["receiver"]["port"] = "gpio_o[99]"
    # Missing top port
    for sc in budget["interfaces"][3]["scenarios"]:
        sc["receiver"]["port"] = "nonexistent_pad_o"
    bpath = tmp_path / "bad_top_port.json"
    bpath.write_text(json.dumps(budget), encoding="utf-8")

    manifest = load_budget_manifest(bpath)
    ctx = DesignContext.from_inventory(_load_croc_inventory())
    nrep = validate_budget_against_netlist(manifest, ctx)

    assert nrep.passed is False
    net002 = [f for f in nrep.findings if f.code == "IOB-NET-002"]
    assert len(net002) == 2
    assert any("out of range" in f.message and "[31:0]" in f.message for f in net002)
    assert any("nonexistent_pad_o" in f.message for f in net002)


def test_netlist_unresolved_subblock_pin_and_bus_range_emits_iob_net_003(tmp_path: Path) -> None:
    budget = _load_croc_budget_dict()
    # Missing pin on uart
    for sc in budget["interfaces"][1]["scenarios"]:
        sc["receiver"]["port"] = "missing_obi_pin_i"
    # Out-of-range bus bit on i_croc/gpio_o[31:0]
    for sc in budget["interfaces"][4]["scenarios"]:
        sc["driver"]["port"] = "gpio_o[64]"
    bpath = tmp_path / "bad_sub_pin.json"
    bpath.write_text(json.dumps(budget), encoding="utf-8")

    manifest = load_budget_manifest(bpath)
    ctx = DesignContext.from_inventory(_load_croc_inventory())
    nrep = validate_budget_against_netlist(manifest, ctx)

    assert nrep.passed is False
    net003 = [f for f in nrep.findings if f.code == "IOB-NET-003"]
    assert len(net003) == 2
    assert any("missing_obi_pin_i" in f.message for f in net003)
    assert any("out of range" in f.message and "gpio_o[64]" in f.message for f in net003)


def test_netlist_direction_mismatch_emits_iob_net_004() -> None:
    inv = _load_croc_inventory()
    # Flip user_domain.user_sbr_obi_req_i from input to output
    inv["module_port_dirs"]["user_domain"]["user_sbr_obi_req_i"] = "output"

    manifest = load_budget_manifest(CROC_BUDGET)
    ctx = DesignContext.from_inventory(inv)
    nrep = validate_budget_against_netlist(manifest, ctx)

    assert nrep.passed is False
    net004 = [f for f in nrep.findings if f.code == "IOB-NET-004"]
    assert len(net004) == 1
    assert net004[0].interface == "croc_to_user"
    assert "direction mismatch" in net004[0].message


def test_netlist_disconnected_and_floating_emit_iob_net_005_and_006() -> None:
    # 1. Disconnected cross-block net -> IOB-NET-005
    inv_disc = _load_croc_inventory()
    inv_disc["pin_nets"]["i_user/user_sbr_obi_req_i"] = ["other_unconnected_net"]
    manifest = load_budget_manifest(CROC_BUDGET)
    nrep_disc = validate_budget_against_netlist(manifest, DesignContext.from_inventory(inv_disc))

    assert nrep_disc.passed is False
    assert any(f.code == "IOB-NET-005" and f.interface == "croc_to_user" for f in nrep_disc.findings)

    # 2. Floating pin -> IOB-NET-006
    inv_float = copy.deepcopy(_load_croc_inventory())
    inv_float["pin_nets"]["i_croc/i_obi_demux/uart_obi_req"] = []
    inv_float["net_pins"]["uart_obi_req"] = ["i_croc/i_uart/obi_req_i"]
    nrep_float = validate_budget_against_netlist(manifest, DesignContext.from_inventory(inv_float))

    assert nrep_float.passed is False
    assert any(f.code == "IOB-NET-006" and f.interface == "core_to_uart" for f in nrep_float.findings)


def test_cli_budget_report_with_netlist_manifest_json_and_html(tmp_path: Path, capsys) -> None:
    with pytest.raises(SystemExit) as exc_json:
        cli.main([
            "budget",
            "report",
            "--manifest", str(CROC_BUDGET),
            "--netlist-manifest", str(CROC_NETLIST_MANIFEST),
            "--format", "json",
        ])
    assert exc_json.value.code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["passed"] is True
    assert payload["netlist_validation"]["passed"] is True
    assert len(payload["netlist_validation"]["checks"]) == 5

    html_out = tmp_path / "netlist_budget.html"
    with pytest.raises(SystemExit) as exc_html:
        cli.main([
            "budget",
            "report",
            "--manifest", str(CROC_BUDGET),
            "--netlist-manifest", str(CROC_NETLIST_MANIFEST),
            "--format", "html",
            "-o", str(html_out),
        ])
    assert exc_html.value.code == 0
    html_text = html_out.read_text(encoding="utf-8")
    assert "Netlist Structural &amp; Connectivity Verification" in html_text
    assert "i_croc/i_main_xbar/xbar_mem_bank_obi_req[0]" in html_text
    assert "i_croc/i_uart/txd_o" in html_text


def test_cli_budget_report_structural_verilog_and_error_exit_code(tmp_path: Path, capsys) -> None:
    # Structural Verilog netlist connecting block A -> block B -> top port
    rtl = tmp_path / "mini_soc.v"
    rtl.write_text(
        """
module drv_blk (input clk_i, output logic data_o);
endmodule

module rcv_blk (input clk_i, input data_i, output logic pad_o);
endmodule

module mini_top (input clk_i, output [3:0] bus_o, output pad_o);
  wire n_link;
  drv_blk i_drv (.clk_i(clk_i), .data_o(n_link));
  rcv_blk i_rcv (.clk_i(clk_i), .data_i(n_link), .pad_o(pad_o));
endmodule
""",
        encoding="utf-8",
    )
    drv_sdc = tmp_path / "drv.sdc"
    drv_sdc.write_text("set_output_delay -clock clk_sys -max 2.0 [get_ports data_o]\n", encoding="utf-8")
    rcv_sdc = tmp_path / "rcv.sdc"
    rcv_sdc.write_text("set_input_delay -clock clk_sys -max 2.0 [get_ports data_i]\n", encoding="utf-8")
    top_sdc = tmp_path / "top.sdc"
    top_sdc.write_text("", encoding="utf-8")

    manifest_path = tmp_path / "mini_budget.json"
    manifest_data = {
        "version": 2,
        "chip": "mini_top",
        "blocks": {"drv_blk": str(drv_sdc), "rcv_blk": str(rcv_sdc)},
        "interfaces": [
            {
                "name": "drv_to_rcv",
                "driver_block": "drv_blk",
                "receiver_block": "rcv_blk",
                "clock": "clk_sys",
                "period_ns": 10.0,
                "scenarios": [
                    {
                        "scenario": "functional_ss_slow",
                        "mode": "functional",
                        "corner": "ss_slow",
                        "check": "setup",
                        "driver": {"port": "data_o", "output_delay_max_ns": 2.0},
                        "receiver": {"port": "data_i", "input_delay_max_ns": 2.0},
                        "interconnect_delay_ns": 0.5,
                        "setup_margin_ns": 0.5,
                    }
                ],
            }
        ],
    }
    manifest_path.write_text(json.dumps(manifest_data), encoding="utf-8")

    # Sanity check parse_verilog works too
    parsed = parse_verilog(rtl.read_text(encoding="utf-8"))
    assert parsed.context.top_module == "mini_top"

    with pytest.raises(SystemExit) as exc_ok:
        cli.main([
            "budget",
            "report",
            "--manifest", str(manifest_path),
            "--netlist", str(rtl),
            "--top", "mini_top",
            "--format", "json",
        ])
    assert exc_ok.value.code == 0
    ok_payload = json.loads(capsys.readouterr().out)
    assert ok_payload["netlist_validation"]["passed"] is True
    assert ok_payload["netlist_validation"]["checks"][0]["connected"] is True

    # Break connection by pointing to nonexistent receiver port -> must exit 1
    manifest_data["interfaces"][0]["scenarios"][0]["receiver"]["port"] = "missing_port"
    manifest_path.write_text(json.dumps(manifest_data), encoding="utf-8")
    with pytest.raises(SystemExit) as exc_bad:
        cli.main([
            "budget",
            "report",
            "--manifest", str(manifest_path),
            "--netlist", str(rtl),
            "--top", "mini_top",
            "--format", "text",
        ])
    assert exc_bad.value.code == 1
    assert "IOB-NET-003" in capsys.readouterr().out
