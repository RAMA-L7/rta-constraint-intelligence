from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict

import pytest

import cli
from rta.engine.budget.io_budget import load_budget_manifest, validate_io_budgets
from rta.engine.budget.netlist_validation import validate_budget_against_netlist
from rta.engine.budget.rtl_netlist import (
    RtlFilesetError,
    elaborate_rtl_fileset,
    load_rtl_fileset,
)
from rta.engine.context.design_context import DesignContext


REPO_ROOT = Path(__file__).resolve().parent.parent
CROC_BUDGET = REPO_ROOT / "benchmarks" / "croc_budget" / "croc_io_budget.json"
CROC_FILESET = REPO_ROOT / "benchmarks" / "croc_budget" / "croc_rtl_fileset.json"
CROC_MANIFEST = REPO_ROOT / "benchmarks" / "croc_budget" / "croc_netlist_manifest.json"
_SKIP_NO_CROC = pytest.mark.skipif(
    not (REPO_ROOT / "benchmarks" / "croc" / "rtl" / "croc_soc.sv").is_file(),
    reason="PULP Croc benchmark RTL checkout not present",
)


def _croc_budget_dict_abs() -> Dict[str, Any]:
    data = json.loads(CROC_BUDGET.read_text(encoding="utf-8"))
    base = CROC_BUDGET.parent
    data["blocks"] = {k: str((base / v).resolve()) for k, v in data["blocks"].items()}
    return data


@_SKIP_NO_CROC
def test_real_croc_rtl_parsing_and_five_interfaces() -> None:
    fs = load_rtl_fileset(CROC_FILESET)
    assert fs.top_module == "croc_soc"
    assert len(fs.source_files) >= 160

    ctx, info = elaborate_rtl_fileset(fs)
    assert ctx.top_module == "croc_soc"
    assert "croc_chip" in ctx.modules
    assert "croc_domain" in ctx.modules
    assert "user_domain" in ctx.modules
    # Conditional generate iDMAEnable == 0 selects gen_no_dma branch cleanly
    assert "i_croc/gen_no_dma/i_obi_err_sbr_idma_cfg" in ctx.instances
    assert "i_croc/gen_dma/i_croc_idma" not in ctx.instances
    # Parameter GpioCount=32 from fileset applied to croc_soc and croc_domain
    assert ctx.ports["gpio_o"].msb == 31 and ctx.ports["gpio_o"].lsb == 0

    manifest = load_budget_manifest(CROC_BUDGET)
    report = validate_io_budgets(manifest, context=ctx, rtl_info=info, validation_source="real_rtl")
    assert report.passed is True
    nr = report.netlist_report
    assert nr is not None
    assert nr.passed is True
    assert nr.validation_source == "real_rtl"
    assert len(nr.rtl_files) == len(fs.source_files)

    by_if = {c.interface: c for c in nr.checks}
    assert set(by_if.keys()) == {
        "core_to_sram",
        "core_to_uart",
        "croc_to_user",
        "uart_to_pad",
        "gpio_to_pad",
    }
    assert all(c.connected for c in by_if.values())


@_SKIP_NO_CROC
def test_generated_sram_bank_and_gpio_resolution_on_real_croc_rtl() -> None:
    fs = load_rtl_fileset(CROC_FILESET)
    ctx, info = elaborate_rtl_fileset(fs)

    # Generated SRAM banks from `for (genvar i = 0; i < NumSramBanks; i++) begin : gen_sram_bank`
    assert "i_croc/gen_sram_bank[0]/i_sram_shim" in info.generated_instances
    assert "i_croc/gen_sram_bank[1]/i_sram_shim" in info.generated_instances
    assert "i_croc/gen_sram_bank[0]/i_sram" in info.generated_instances
    assert "i_croc/gen_sram_bank[1]/i_sram" in info.generated_instances

    manifest = load_budget_manifest(CROC_BUDGET)
    nr = validate_budget_against_netlist(manifest, ctx, rtl_info=info, validation_source="real_rtl")
    by_if = {c.interface: c for c in nr.checks}
    sram_chk = by_if["core_to_sram"]
    assert sram_chk.connected is True
    assert sram_chk.driver.matched_objects == (
        "i_croc/xbar_mem_bank_obi_req[0]",
        "i_croc/xbar_mem_bank_obi_req[1]",
    )
    assert sram_chk.receiver.matched_objects == (
        "i_croc/gen_sram_bank[0]/i_sram_shim/obi_req_i",
        "i_croc/gen_sram_bank[1]/i_sram_shim/obi_req_i",
    )


def test_missing_rtl_file_raises_error_and_cli_exit_2(tmp_path: Path) -> None:
    bad_fs = {
        "top_module": "mini_top",
        "root_dir": ".",
        "source_files": ["does_not_exist.sv"],
    }
    fs_path = tmp_path / "missing_fileset.json"
    fs_path.write_text(json.dumps(bad_fs), encoding="utf-8")

    with pytest.raises(RtlFilesetError, match="missing RTL source file"):
        load_rtl_fileset(fs_path)

    with pytest.raises(SystemExit) as exc:
        cli.main([
            "budget", "report",
            "--manifest", str(CROC_BUDGET),
            "--rtl-fileset", str(fs_path),
        ])
    assert exc.value.code == 2


def test_unknown_top_module_raises_error_and_cli_exit_2(tmp_path: Path) -> None:
    sv = tmp_path / "tiny.sv"
    sv.write_text("module real_mod (input logic a, output logic y); assign y = a; endmodule\n", encoding="utf-8")
    fs_path = tmp_path / "bad_top_fs.json"
    fs_path.write_text(json.dumps({"top_module": "nonexistent_top", "source_files": [sv.name]}), encoding="utf-8")

    fs = load_rtl_fileset(fs_path)
    with pytest.raises(RtlFilesetError, match="not found in RTL fileset"):
        elaborate_rtl_fileset(fs)

    with pytest.raises(SystemExit) as exc:
        cli.main([
            "budget", "report",
            "--manifest", str(CROC_BUDGET),
            "--rtl-fileset", str(CROC_FILESET),
            "--top", "no_such_top_module",
        ])
    assert exc.value.code == 2


@_SKIP_NO_CROC
def test_real_rtl_invalid_instance_path_and_invalid_port_direction(tmp_path: Path) -> None:
    fs = load_rtl_fileset(CROC_FILESET)
    ctx, info = elaborate_rtl_fileset(fs)

    # 1. Invalid instance path override via block_instances -> IOB-NET-001
    manifest = load_budget_manifest(CROC_BUDGET)
    nr_inst = validate_budget_against_netlist(
        manifest,
        ctx,
        block_instances={"uart": "i_croc/i_nonexistent_uart"},
        rtl_info=info,
        validation_source="real_rtl",
    )
    assert nr_inst.passed is False
    assert any(f.code == "IOB-NET-001" for f in nr_inst.findings)

    # 2. Invalid port direction against real RTL -> IOB-NET-004
    bad_dir_budget = _croc_budget_dict_abs()
    # user_sbr_obi_rsp_o is an output on user_domain; claiming it as receiver input fails IOB-NET-004
    for sc in bad_dir_budget["interfaces"][2]["scenarios"]:
        sc["receiver"]["port"] = "user_sbr_obi_rsp_o"
    # uart_rx_i is an input on croc_top; claiming it as top pad output receiver fails IOB-NET-004
    for sc in bad_dir_budget["interfaces"][3]["scenarios"]:
        sc["receiver"]["port"] = "uart_rx_i"
    bpath = tmp_path / "bad_dir.json"
    bpath.write_text(json.dumps(bad_dir_budget), encoding="utf-8")

    nr_dir = validate_budget_against_netlist(
        load_budget_manifest(bpath),
        ctx,
        rtl_info=info,
        validation_source="real_rtl",
    )
    assert nr_dir.passed is False
    dir_findings = [f for f in nr_dir.findings if f.code == "IOB-NET-004"]
    assert len(dir_findings) == 2


def test_real_rtl_disconnected_interface(tmp_path: Path) -> None:
    sv = tmp_path / "disc_soc.sv"
    sv.write_text(
        """
module mod_a (input logic clk_i, output logic tx_o);
endmodule
module mod_b (input logic clk_i, input logic rx_i);
endmodule
module disc_top (input logic clk_i);
  logic net_a, net_b;
  mod_a u_a (.clk_i, .tx_o(net_a));
  mod_b u_b (.clk_i, .rx_i(net_b));
endmodule
""",
        encoding="utf-8",
    )
    a_sdc = tmp_path / "mod_a.sdc"
    a_sdc.write_text("set_output_delay -clock clk_sys -max 2.0 [get_ports tx_o]\n", encoding="utf-8")
    b_sdc = tmp_path / "mod_b.sdc"
    b_sdc.write_text("set_input_delay -clock clk_sys -max 2.0 [get_ports rx_i]\n", encoding="utf-8")

    budget_p = tmp_path / "budget.json"
    budget_p.write_text(json.dumps({
        "chip": "disc_top",
        "blocks": {"mod_a": str(a_sdc), "mod_b": str(b_sdc)},
        "interfaces": [{
            "name": "a_to_b",
            "driver_block": "mod_a",
            "receiver_block": "mod_b",
            "clock": "clk_sys",
            "period_ns": 10.0,
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "corner": "ss_slow",
                "check": "setup",
                "driver": {"port": "tx_o", "output_delay_max_ns": 2.0},
                "receiver": {"port": "rx_i", "input_delay_max_ns": 2.0},
                "interconnect_delay_ns": 0.2,
                "setup_margin_ns": 0.5,
            }],
        }],
    }), encoding="utf-8")
    fs_p = tmp_path / "fs.json"
    fs_p.write_text(json.dumps({"top_module": "disc_top", "source_files": [sv.name]}), encoding="utf-8")

    fs = load_rtl_fileset(fs_p)
    ctx, info = elaborate_rtl_fileset(fs)
    nr = validate_budget_against_netlist(load_budget_manifest(budget_p), ctx, rtl_info=info, validation_source="real_rtl")
    assert nr.passed is False
    assert any(f.code == "IOB-NET-005" and f.interface == "a_to_b" for f in nr.findings)


@_SKIP_NO_CROC
def test_croc_compare_manifest_reports_mismatches_and_blocks_silent_pass(tmp_path: Path, capsys) -> None:
    html_out = tmp_path / "compare_report.html"
    with pytest.raises(SystemExit) as exc:
        cli.main([
            "budget", "report",
            "--manifest", str(CROC_BUDGET),
            "--rtl-fileset", str(CROC_FILESET),
            "--compare-manifest", str(CROC_MANIFEST),
            "--format", "html",
            "-o", str(html_out),
        ])
    # Must NOT silently pass when modeled manifest disagrees with real RTL
    assert exc.value.code == 1
    html_text = html_out.read_text(encoding="utf-8")
    assert "REAL RTL + MANIFEST" in html_text
    assert "Manifest vs Real RTL Comparison" in html_text
    assert "MISMATCH" in html_text
    assert "obi_xbar.xbar_mem_bank_obi_req[0]" in html_text
    assert "obi_demux.uart_obi_req" in html_text
    assert "Real RTL source files analyzed" in html_text

    # Also verify JSON payload fields
    with pytest.raises(SystemExit) as exc_json:
        cli.main([
            "budget", "report",
            "--manifest", str(CROC_BUDGET),
            "--rtl-fileset", str(CROC_FILESET),
            "--compare-manifest", str(CROC_MANIFEST),
            "--format", "json",
        ])
    assert exc_json.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    nv = payload["netlist_validation"]
    assert nv["validation_source"] == "both"
    assert len(nv["rtl_files"]) >= 160
    mc = nv["manifest_comparison"]
    assert mc["matched"] is False
    cats = {d["category"] for d in mc["differences"]}
    assert "port" in cats
    assert "connectivity" in cats


def test_manifest_vs_rtl_mismatch_all_categories_and_clean_match(tmp_path: Path) -> None:
    sv = tmp_path / "mini.sv"
    sv.write_text(
        """
module drv_real (input logic clk_i, output logic data_o);
endmodule
module rcv_real (input logic clk_i, input logic data_i);
endmodule
module mini_real #(parameter int Width = 8) (
  input  logic clk_i,
  output logic [Width-1:0] bus_o
);
  logic link_sig;
  drv_real i_drv (.clk_i, .data_o(link_sig));
  rcv_real i_rcv (.clk_i, .data_i(link_sig));
endmodule
""",
        encoding="utf-8",
    )
    drv_sdc = tmp_path / "drv.sdc"
    drv_sdc.write_text("set_output_delay -clock clk_sys -max 2.0 [get_ports data_o]\n", encoding="utf-8")
    rcv_sdc = tmp_path / "rcv.sdc"
    rcv_sdc.write_text("set_input_delay -clock clk_sys -max 2.0 [get_ports data_i]\n", encoding="utf-8")

    budget_p = tmp_path / "mini_budget.json"
    budget_p.write_text(json.dumps({
        "chip": "mini_real",
        "blocks": {"drv_real": str(drv_sdc), "rcv_real": str(rcv_sdc)},
        "interfaces": [{
            "name": "drv_to_rcv",
            "driver_block": "drv_real",
            "receiver_block": "rcv_real",
            "clock": "clk_sys",
            "period_ns": 10.0,
            "scenarios": [{
                "scenario": "functional_ss_slow",
                "mode": "functional",
                "corner": "ss_slow",
                "check": "setup",
                "driver": {"port": "data_o", "output_delay_max_ns": 2.0},
                "receiver": {"port": "data_i", "input_delay_max_ns": 2.0},
                "interconnect_delay_ns": 0.2,
                "setup_margin_ns": 0.5,
            }],
        }],
    }), encoding="utf-8")
    fs_p = tmp_path / "fs.json"
    fs_p.write_text(json.dumps({"top_module": "mini_real", "source_files": [sv.name]}), encoding="utf-8")

    fs = load_rtl_fileset(fs_p)
    rtl_ctx, info = elaborate_rtl_fileset(fs)
    manifest = load_budget_manifest(budget_p)

    # 1. Exact matching modeled manifest -> MATCH and passed == True
    matching_inv = {
        "top_module": "mini_real",
        "ports": [
            {"name": "clk_i", "direction": "input", "msb": None, "lsb": None},
            {"name": "bus_o", "direction": "output", "msb": 7, "lsb": 0},
        ],
        "instances": [
            {"path": "i_drv", "name": "i_drv", "module": "drv_real", "parent": "mini_real"},
            {"path": "i_rcv", "name": "i_rcv", "module": "rcv_real", "parent": "mini_real"},
        ],
        "pins": ["i_drv/data_o", "i_rcv/data_i"],
        "module_port_dirs": {
            "drv_real": {"clk_i": "input", "data_o": "output"},
            "rcv_real": {"clk_i": "input", "data_i": "input"},
        },
        "pin_nets": {"i_drv/data_o": ["link_sig"], "i_rcv/data_i": ["link_sig"]},
        "net_pins": {"link_sig": ["i_drv/data_o", "i_rcv/data_i"]},
    }
    clean_rep = validate_budget_against_netlist(
        manifest,
        rtl_ctx,
        rtl_info=info,
        validation_source="real_rtl",
        compare_manifest_ctx=DesignContext.from_inventory(matching_inv),
    )
    assert clean_rep.passed is True
    assert clean_rep.manifest_comparison is not None
    assert clean_rep.manifest_comparison.matched is True

    # 2. Introduce mismatches across top_module, module_name, instance_path, port, direction, bus_range, connectivity
    bad_inv = copy.deepcopy(matching_inv)
    bad_inv["top_module"] = "wrong_top"
    bad_inv["ports"][1]["direction"] = "input"
    bad_inv["ports"][1]["msb"] = 15
    bad_inv["ports"].append({"name": "extra_port", "direction": "output", "msb": None, "lsb": None})
    bad_inv["instances"][0]["module"] = "wrong_drv_mod"
    bad_inv["instances"].append({"path": "i_ghost", "name": "i_ghost", "module": "rcv_real", "parent": "mini_real"})
    bad_inv["module_port_dirs"]["drv_real"]["data_o"] = "input"
    bad_inv["pin_nets"]["i_rcv/data_i"] = ["broken_net"]

    diff_rep = validate_budget_against_netlist(
        manifest,
        rtl_ctx,
        rtl_info=info,
        validation_source="real_rtl",
        compare_manifest_ctx=DesignContext.from_inventory(bad_inv),
    )
    assert diff_rep.passed is False
    mc = diff_rep.manifest_comparison
    assert mc is not None and mc.matched is False
    cats = {d.category for d in mc.differences}
    assert {"top_module", "module_name", "instance_path", "port", "direction", "bus_range", "connectivity"} <= cats
