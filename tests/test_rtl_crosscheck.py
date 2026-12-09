"""Unit and CLI tests for external SystemVerilog RTL cross-check integration."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import cli  # noqa: E402
from rta.engine.budget.io_budget import load_budget_manifest, render_budget_html, validate_io_budgets  # noqa: E402
from rta.engine.budget.rtl_crosscheck import (  # noqa: E402
    _parse_verilator_json_tree,
    _parse_verilator_version,
    _parse_verilator_xml,
    _select_verilator_mode,
    cross_check_rtl,
    render_crosscheck_html,
)
from rta.engine.budget.rtl_netlist import load_rtl_fileset  # noqa: E402


SYNTHETIC_SV = """\
module leaf_reg #(
  parameter int WIDTH = 8
) (
  input  logic             clk_i,
  input  logic [WIDTH-1:0] d_i,
  output logic [WIDTH-1:0] q_o
);
  always_ff @(posedge clk_i) q_o <= d_i;
endmodule

module bus_bridge #(
  parameter int LANES = 2,
  parameter int WIDTH = 8,
  parameter bit ENABLE_AUX = 1'b1
) (
  input  logic             clk_i,
  input  logic [WIDTH-1:0] bus_in,
  output logic [WIDTH-1:0] bus_out,
  output logic             aux_o
);
  genvar i;
  generate
    for (i = 0; i < LANES; i = i + 1) begin : gen_lane
      leaf_reg #(.WIDTH(WIDTH)) u_lane (
        .clk_i (clk_i),
        .d_i   (bus_in),
        .q_o   (bus_out)
      );
    end
  endgenerate

  generate
    if (ENABLE_AUX) begin : gen_aux
      leaf_reg #(.WIDTH(1)) u_aux (
        .clk_i (clk_i),
        .d_i   (bus_in[0]),
        .q_o   (aux_o)
      );
    end
  endgenerate
endmodule

module synth_top #(
  parameter int WIDTH = 8
) (
  input  logic             clk_i,
  input  logic [WIDTH-1:0] data_i,
  output logic [WIDTH-1:0] data_o,
  output logic             aux_o
);
  logic [WIDTH-1:0] mid_bus;

  bus_bridge #(.LANES(2), .WIDTH(WIDTH), .ENABLE_AUX(1)) u_bridge (
    .clk_i   (clk_i),
    .bus_in  (data_i),
    .bus_out (mid_bus),
    .aux_o   (aux_o)
  );

  leaf_reg #(.WIDTH(WIDTH)) u_out (
    .clk_i (clk_i),
    .d_i   (mid_bus),
    .q_o   (data_o)
  );
endmodule
"""


def _write_synthetic_fileset(tmp_path: Path, extra_sv: str = "") -> Path:
    sv_path = tmp_path / "synth_top.sv"
    sv_path.write_text(SYNTHETIC_SV + extra_sv, encoding="utf-8")
    fs_path = tmp_path / "synth_fileset.json"
    fs_path.write_text(
        json.dumps(
            {
                "chip": "synth_chip",
                "top_module": "synth_top",
                "root_dir": ".",
                "source_files": ["synth_top.sv"],
                "parameters": {"WIDTH": 8},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return fs_path


def _install_fake_tool(tmp_path: Path, name: str, payload: dict) -> str:
    """Create a Python launcher stub simulating external Surelog/Verilator AST output."""
    stub_py = tmp_path / f"fake_{name}.py"
    stub_py.write_text(
        "import json, os, sys\n"
        "if '--version' in sys.argv:\n"
        f"    print('{name} 5.0.0-test')\n"
        "    sys.exit(0)\n"
        "out_p = os.environ.get('RTA_AST_JSON_OUT')\n"
        f"payload = {json.dumps(payload)!r}\n"
        "if out_p:\n"
        "    open(out_p, 'w', encoding='utf-8').write(payload)\n",
        encoding="utf-8",
    )
    if sys.platform == "win32":
        bat = tmp_path / f"{name}.cmd"
        bat.write_text(f'@echo off\r\n"{sys.executable}" "{stub_py}" %*\r\n', encoding="utf-8")
        return str(bat)
    sh = tmp_path / name
    sh.write_text(f'#!/usr/bin/env sh\nexec "{sys.executable}" "{stub_py}" "$@"\n', encoding="utf-8")
    sh.chmod(0o755)
    return str(sh)


def _baseline_payload_for_synthetic() -> dict:
    return {
        "top_module": "synth_top",
        "modules": ["bus_bridge", "leaf_reg", "synth_top"],
        "instances": {
            "u_bridge": "bus_bridge",
            "u_bridge/gen_lane[0]/u_lane": "leaf_reg",
            "u_bridge/gen_lane[1]/u_lane": "leaf_reg",
            "u_bridge/gen_aux/u_aux": "leaf_reg",
            "u_out": "leaf_reg",
        },
        "module_ports": {
            "synth_top": {
                "clk_i": {"direction": "input", "range": "scalar"},
                "data_i": {"direction": "input", "range": "[7:0]"},
                "data_o": {"direction": "output", "range": "[7:0]"},
                "aux_o": {"direction": "output", "range": "scalar"},
            },
            "bus_bridge": {
                "clk_i": {"direction": "input", "range": "scalar"},
                "bus_in": {"direction": "input", "range": "[7:0]"},
                "bus_out": {"direction": "output", "range": "[7:0]"},
                "aux_o": {"direction": "output", "range": "scalar"},
            },
            "leaf_reg": {
                "clk_i": {"direction": "input", "range": "scalar"},
                "d_i": {"direction": "input", "range": "[7:0]"},
                "q_o": {"direction": "output", "range": "[7:0]"},
            },
        },
        "net_connections": {
            "clk_i": [
                "clk_i",
                "u_bridge/clk_i",
                "u_bridge/gen_aux/u_aux/clk_i",
                "u_bridge/gen_lane[0]/u_lane/clk_i",
                "u_bridge/gen_lane[1]/u_lane/clk_i",
                "u_out/clk_i",
            ],
            "data_i": [
                "data_i",
                "u_bridge/bus_in",
                "u_bridge/gen_lane[0]/u_lane/d_i",
                "u_bridge/gen_lane[1]/u_lane/d_i",
            ],
            "mid_bus": [
                "u_bridge/bus_out",
                "u_bridge/gen_lane[0]/u_lane/q_o",
                "u_bridge/gen_lane[1]/u_lane/q_o",
                "u_out/d_i",
            ],
            "data_o": ["data_o", "u_out/q_o"],
            "aux_o": ["aux_o", "u_bridge/aux_o", "u_bridge/gen_aux/u_aux/q_o"],
            "u_bridge/bus_in[0]": ["u_bridge/gen_aux/u_aux/d_i"],
        },
        "generated_instances": [
            "u_bridge/gen_aux/u_aux",
            "u_bridge/gen_lane[0]/u_lane",
            "u_bridge/gen_lane[1]/u_lane",
        ],
        "unsupported_constructs": [],
    }


def _run_cli(argv, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    cap = capsys.readouterr()
    return exc.value.code, cap.out, cap.err


def test_synthetic_rtl_hierarchy_generate_loops_params_bus_and_clean_match(tmp_path: Path):
    fs_path = _write_synthetic_fileset(tmp_path)
    fs = load_rtl_fileset(fs_path)
    fake_surelog = _install_fake_tool(tmp_path, "surelog", _baseline_payload_for_synthetic())

    rep = cross_check_rtl(fs, tool="surelog", tool_bin=fake_surelog)
    assert rep.tool_available is True
    assert rep.tool_used == "surelog"
    assert rep.status == "PASS"
    assert rep.exit_code == 0
    assert rep.match_rate == 100.0
    assert rep.critical_count == 0
    assert rep.warning_count == 0
    # Verify hierarchy, generate-for loop, conditional generate, parameter width & bus connection
    ir = rep.internal_result
    assert ir["module_count"] == 3
    assert "u_bridge/gen_lane[0]/u_lane" in ir["instances"]
    assert "u_bridge/gen_lane[1]/u_lane" in ir["instances"]
    assert "u_bridge/gen_aux/u_aux" in ir["instances"]
    assert ir["module_ports"]["synth_top"]["data_i"]["range"] == "[7:0]"
    assert {"u_bridge/bus_out", "u_out/d_i", "u_bridge/gen_lane[0]/u_lane/q_o"} <= set(ir["net_connections"]["mid_bus"])


def test_crosscheck_missing_module_direction_connectivity_and_warning_categories(tmp_path: Path):
    fs_path = _write_synthetic_fileset(
        tmp_path,
        extra_sv="\ninterface dummy_if; logic req; modport master (output req); endinterface\n",
    )
    fs = load_rtl_fileset(fs_path)
    ext = _baseline_payload_for_synthetic()
    # 1. Missing module referenced in external hierarchy -> CRITICAL
    ext["modules"].append("ext_only_mod")
    ext["instances"]["u_unknown_inst"] = "ext_only_mod"
    # 2. Port direction mismatch -> CRITICAL
    ext["module_ports"]["synth_top"]["data_o"]["direction"] = "input"
    # 3. Bus range mismatch -> WARNING
    ext["module_ports"]["synth_top"]["data_i"]["range"] = "[15:0]"
    # 4. Net connectivity mismatch -> CRITICAL
    ext["net_connections"]["mid_bus"] = ["u_bridge/bus_out"]

    fake_verilator = _install_fake_tool(tmp_path, "verilator", ext)
    rep = cross_check_rtl(fs, tool="verilator", tool_bin=fake_verilator)
    assert rep.status == "FAIL"
    assert rep.exit_code == 1
    assert rep.critical_count >= 3
    assert rep.warning_count >= 2
    assert rep.info_count >= 1
    assert rep.match_rate is not None and rep.match_rate < 100.0

    by_cat_sev = {(d.category, d.severity) for d in rep.differences}
    assert ("module_count", "CRITICAL") in by_cat_sev
    assert ("port_direction", "CRITICAL") in by_cat_sev
    assert ("net_connectivity", "CRITICAL") in by_cat_sev
    assert ("bus_range", "WARNING") in by_cat_sev
    assert ("instance_hierarchy", "WARNING") in by_cat_sev
    assert ("unsupported_construct", "INFO") in by_cat_sev

    html_doc = render_crosscheck_html(rep)
    assert "Internal (" in html_doc
    assert "External (" in html_doc
    assert "Match rate:" in html_doc
    assert "Recommended Action:" in html_doc
    assert "Unsupported Constructs" in html_doc


def test_verilator_xml_parser_handles_generate_brackets_and_ranges():
    xml_doc = """\
<verilator_xml>
  <netlist>
    <typetable>
      <basicdtype id="1" name="logic"/>
      <basicdtype id="2" name="logic" left="7" right="0"/>
    </typetable>
    <module name="leaf" origName="leaf">
      <var name="clk_i" dir="input" dtype_id="1"/>
      <var name="q_o" dir="output" dtype_id="2"/>
    </module>
    <module name="top" origName="top" topModule="1">
      <var name="clk_i" dir="input" dtype_id="1"/>
      <var name="out_bus" dir="output" dtype_id="2"/>
      <instance name="gen__BRA__0__KET__/u_leaf" origName="gen__BRA__0__KET__/u_leaf" submodname="leaf">
        <pin port="clk_i"><varref name="clk_i"/></pin>
        <pin port="q_o"><varref name="out_bus"/></pin>
      </instance>
    </module>
  </netlist>
</verilator_xml>
"""
    summary = _parse_verilator_xml(xml_doc, "top", "Verilator 5.020")
    assert summary.top_module == "top"
    assert summary.modules == ["leaf", "top"]
    assert summary.instances == {"gen[0]/u_leaf": "leaf"}
    assert "gen[0]/u_leaf" in summary.generated_instances
    assert summary.module_ports["top"]["out_bus"] == {"direction": "output", "range": "[7:0]"}
    assert "gen[0]/u_leaf/q_o" in summary.net_connections["out_bus"]


def test_external_tool_unavailable_returns_exit_2_and_writes_actionable_report(
    tmp_path: Path, monkeypatch, capsys
):
    fs_path = _write_synthetic_fileset(tmp_path)
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("RTA_SURELOG_BIN", raising=False)
    monkeypatch.delenv("RTA_VERILATOR_BIN", raising=False)

    out_json = tmp_path / "rtl_crosscheck.json"
    code, _, err = _run_cli(
        [
            "budget",
            "cross-check-rtl",
            "--rtl-fileset",
            str(fs_path),
            "--tool",
            "surelog",
            "--output",
            str(out_json),
        ],
        capsys,
    )
    assert code == 2
    assert "[IOB-XCHK-UNAVAIL]" in err
    assert "surelog" in err.lower()
    assert out_json.is_file()
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["status"] == "UNAVAILABLE"
    assert payload["tool_available"] is False
    assert payload["match_rate"] is None
    assert payload["internal_result"]["module_count"] == 3
    assert "Install surelog" in payload["recommended_action"]


def test_cli_cross_check_rtl_and_budget_html_report_section(tmp_path: Path, capsys):
    fs_path = _write_synthetic_fileset(tmp_path)
    fake_surelog = _install_fake_tool(tmp_path, "surelog", _baseline_payload_for_synthetic())
    out_json = tmp_path / "xc.json"
    out_html = tmp_path / "xc.html"

    c1, _, _ = _run_cli(
        [
            "budget",
            "cross-check-rtl",
            "--rtl-fileset",
            str(fs_path),
            "--tool",
            "surelog",
            "--tool-bin",
            fake_surelog,
            "--output",
            str(out_json),
        ],
        capsys,
    )
    assert c1 == 0
    xc_data = json.loads(out_json.read_text(encoding="utf-8"))
    assert xc_data["status"] == "PASS"
    assert xc_data["match_rate"] == 100.0

    c2, _, _ = _run_cli(
        [
            "budget",
            "cross-check-rtl",
            "--rtl-fileset",
            str(fs_path),
            "--tool",
            "surelog",
            "--tool-bin",
            fake_surelog,
            "--output",
            str(out_html),
        ],
        capsys,
    )
    assert c2 == 0
    assert "External RTL Cross-Check" in out_html.read_text(encoding="utf-8")

    # Verify embedding inside render_budget_html cleanly
    drv_sdc = tmp_path / "top.sdc"
    rcv_sdc = tmp_path / "sub.sdc"
    drv_sdc.write_text("create_clock -name clk_i -period 10.0 [get_ports clk_i]\nset_output_delay -max -clock clk_i 2.0 [get_ports data_o]\n", encoding="utf-8")
    rcv_sdc.write_text("create_clock -name clk_i -period 10.0 [get_ports clk_i]\nset_input_delay -max -clock clk_i 2.0 [get_ports d_i]\n", encoding="utf-8")
    mpath = tmp_path / "budget.json"
    mpath.write_text(
        json.dumps(
            {
                "chip": "synth_chip",
                "blocks": {"synth_top": str(drv_sdc), "u_out": str(rcv_sdc)},
                "interfaces": [
                    {
                        "name": "top_to_out",
                        "driver_block": "synth_top",
                        "receiver_block": "u_out",
                        "clock": "clk_i",
                        "period_ns": 10.0,
                        "scenarios": [
                            {
                                "scenario": "functional_ss_slow",
                                "mode": "functional",
                                "check": "setup",
                                "driver": {"port": "data_o", "output_delay_max_ns": 2.0},
                                "receiver": {"port": "d_i", "input_delay_max_ns": 2.0},
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    manifest = load_budget_manifest(mpath)
    rep = validate_io_budgets(manifest)
    merged_html = render_budget_html(manifest, rep, crosscheck_report=xc_data)
    assert "External RTL Cross-Check (surelog)" in merged_html


def _install_verilator_mode_stub(
    tmp_path: Path,
    version_banner: str,
    mode_script_body: str,
) -> str:
    stub_py = tmp_path / "stub_verilator.py"
    stub_py.write_text(
        "import json, pathlib, sys\n"
        "if '--version' in sys.argv:\n"
        f"    print({version_banner!r})\n"
        "    sys.exit(0)\n"
        f"{mode_script_body}\n",
        encoding="utf-8",
    )
    if sys.platform == "win32":
        bat = tmp_path / "verilator.cmd"
        bat.write_text(f'@echo off\r\n"{sys.executable}" "{stub_py}" %*\r\n', encoding="utf-8")
        return str(bat)
    sh = tmp_path / "verilator"
    sh.write_text(f'#!/usr/bin/env sh\nexec "{sys.executable}" "{stub_py}" "$@"\n', encoding="utf-8")
    sh.chmod(0o755)
    return str(sh)


def test_verilator_version_parsing_and_mode_selection():
    assert _parse_verilator_version("Verilator 5.020 2024-01-01 rev v5.020") == (5, 20)
    assert _parse_verilator_version("Verilator 5.046 2026-03-01 rev v5.046") == (5, 46)
    assert _parse_verilator_version("Verilator 3.922") == (3, 922)
    assert _parse_verilator_version("not-verilator") is None

    m_leg, v_leg, err_leg = _select_verilator_mode("Verilator 5.020 2024-01-01")
    assert (m_leg, v_leg, err_leg) == ("verilator --xml-only", "5.020", None)

    m_mod, v_mod, err_mod = _select_verilator_mode("Verilator 5.046 2026-03-01")
    assert (m_mod, v_mod, err_mod) == ("verilator --json-only", "5.046", None)

    m_uns, v_uns, err_uns = _select_verilator_mode("Verilator 3.922")
    assert m_uns == "unsupported_version"
    assert v_uns == "3.922"
    assert err_uns and "[IOB-XCHK-UNSUP-VER]" in err_uns


def test_verilator_json_ast_parser_tree_and_meta():
    tree_data = {
        "type": "NETLIST",
        "typeTablep": {
            "typesp": [
                {"addr": "0x1", "name": "logic"},
                {"addr": "0x2", "name": "logic", "left": 7, "right": 0},
            ]
        },
        "modulesp": [
            {
                "type": "MODULE",
                "origName": "leaf",
                "stmtsp": [
                    {"type": "VAR", "origName": "clk_i", "dir": "INPUT", "dtypep": "0x1"},
                    {"type": "VAR", "origName": "q_o", "dir": "OUTPUT", "dtypep": "0x99"},
                ],
            },
            {
                "type": "MODULE",
                "origName": "top",
                "topModule": 1,
                "stmtsp": [
                    {"type": "VAR", "origName": "clk_i", "dir": "INPUT", "dtypep": "0x1"},
                    {"type": "VAR", "origName": "out_bus", "dir": "OUTPUT", "dtypep": "0x2"},
                    {
                        "type": "CELL",
                        "origName": "gen__BRA__0__KET__/u_leaf",
                        "submodName": "leaf",
                        "pinsp": [
                            {"type": "PIN", "name": "clk_i", "exprp": {"type": "VARREF", "name": "clk_i"}},
                            {"type": "PIN", "name": "q_o", "exprp": {"type": "VARREF", "name": "out_bus"}},
                        ],
                    },
                ],
            },
        ],
    }
    meta_data = {"types": {"0x99": {"name": "logic [7:0]"}}}
    summary = _parse_verilator_json_tree(tree_data, meta_data, "top", "Verilator 5.046")
    assert summary.source == "verilator"
    assert summary.top_module == "top"
    assert summary.modules == ["leaf", "top"]
    assert summary.instances == {"gen[0]/u_leaf": "leaf"}
    assert "gen[0]/u_leaf" in summary.generated_instances
    assert summary.module_ports["top"]["out_bus"] == {"direction": "output", "range": "[7:0]"}
    assert summary.module_ports["leaf"]["q_o"] == {"direction": "output", "range": "[7:0]"}
    assert "gen[0]/u_leaf/q_o" in summary.net_connections["out_bus"]


def test_legacy_and_modern_verilator_invocations_and_unsupported_version(tmp_path: Path):
    sv_path = tmp_path / "mini.sv"
    sv_path.write_text(
        "module leaf(input logic clk_i, output logic [7:0] q_o);\nendmodule\n"
        "module mini_top(input logic clk_i, output logic [7:0] out_bus);\n"
        "  leaf u_leaf(.clk_i(clk_i), .q_o(out_bus));\n"
        "endmodule\n",
        encoding="utf-8",
    )
    fs_path = tmp_path / "mini_fs.json"
    fs_path.write_text(
        json.dumps({"chip": "mini", "top_module": "mini_top", "root_dir": ".", "source_files": ["mini.sv"]}),
        encoding="utf-8",
    )
    fs = load_rtl_fileset(fs_path)

    # 1. Legacy Verilator (5.020) -> --xml-only -> verilator.xml
    leg_dir = tmp_path / "leg"
    leg_dir.mkdir()
    xml_body = (
        "assert '--xml-only' in sys.argv and '--json-only' not in sys.argv\n"
        "out_p = sys.argv[sys.argv.index('--xml-output') + 1]\n"
        "pathlib.Path(out_p).write_text('''<verilator_xml><netlist>"
        "<typetable><basicdtype id='1' name='logic'/><basicdtype id='2' name='logic' left='7' right='0'/></typetable>"
        "<module name='leaf' origName='leaf'><var name='clk_i' dir='input' dtype_id='1'/><var name='q_o' dir='output' dtype_id='2'/></module>"
        "<module name='mini_top' origName='mini_top' topModule='1'><var name='clk_i' dir='input' dtype_id='1'/><var name='out_bus' dir='output' dtype_id='2'/>"
        "<instance name='u_leaf' origName='u_leaf' submodname='leaf'><pin port='clk_i'><varref name='clk_i'/></pin><pin port='q_o'><varref name='out_bus'/></pin></instance>"
        "</module></netlist></verilator_xml>''', encoding='utf-8')\n"
    )
    leg_bin = _install_verilator_mode_stub(leg_dir, "Verilator 5.020 2024-01-01 rev v5.020", xml_body)
    rep_leg = cross_check_rtl(fs, tool="verilator", tool_bin=leg_bin)
    assert rep_leg.status == "PASS"
    assert rep_leg.exit_code == 0
    assert rep_leg.invocation_mode == "verilator --xml-only"
    assert rep_leg.output_files == ["verilator.xml"]
    assert rep_leg.version_detection["parsed_version"] == "5.020"

    # 2. Modern Verilator (5.046) -> --json-only -> .tree.json + .meta.json
    mod_dir = tmp_path / "mod"
    mod_dir.mkdir()
    json_body = (
        "assert '--json-only' in sys.argv and '--xml-only' not in sys.argv\n"
        "mdir = pathlib.Path(sys.argv[sys.argv.index('--Mdir') + 1])\n"
        "(mdir / 'Vmini_top.tree.meta.json').write_text(json.dumps({'types': {'t1': {'name': 'logic'}, 't2': {'left': 7, 'right': 0}}}), encoding='utf-8')\n"
        "(mdir / 'Vmini_top.tree.json').write_text(json.dumps({"
        "'type': 'NETLIST', 'modulesp': ["
        "{'type': 'MODULE', 'origName': 'leaf', 'stmtsp': ["
        "{'type': 'VAR', 'origName': 'clk_i', 'dir': 'INPUT', 'dtypep': 't1'},"
        "{'type': 'VAR', 'origName': 'q_o', 'dir': 'OUTPUT', 'dtypep': 't2'}]},"
        "{'type': 'MODULE', 'origName': 'mini_top', 'topModule': 1, 'stmtsp': ["
        "{'type': 'VAR', 'origName': 'clk_i', 'dir': 'INPUT', 'dtypep': 't1'},"
        "{'type': 'VAR', 'origName': 'out_bus', 'dir': 'OUTPUT', 'dtypep': 't2'},"
        "{'type': 'CELL', 'origName': 'u_leaf', 'submodName': 'leaf', 'pinsp': ["
        "{'type': 'PIN', 'name': 'clk_i', 'exprp': {'type': 'VARREF', 'name': 'clk_i'}},"
        "{'type': 'PIN', 'name': 'q_o', 'exprp': {'type': 'VARREF', 'name': 'out_bus'}}]}]}]}), encoding='utf-8')\n"
    )
    mod_bin = _install_verilator_mode_stub(mod_dir, "Verilator 5.046 2026-03-01 rev v5.046", json_body)
    rep_mod = cross_check_rtl(fs, tool="verilator", tool_bin=mod_bin)
    assert rep_mod.status == "PASS"
    assert rep_mod.exit_code == 0
    assert rep_mod.invocation_mode == "verilator --json-only"
    assert sorted(rep_mod.output_files) == ["Vmini_top.tree.json", "Vmini_top.tree.meta.json"]
    assert rep_mod.version_detection["selected_invocation_mode"] == "verilator --json-only"
    assert any("--json-only" in lim for lim in rep_mod.parser_limitations)

    # 3. Unsupported Verilator version (< 4.0)
    uns_dir = tmp_path / "unsup"
    uns_dir.mkdir()
    uns_bin = _install_verilator_mode_stub(uns_dir, "Verilator 3.922 2018-01-01", "sys.exit(0)")
    rep_uns = cross_check_rtl(fs, tool="verilator", tool_bin=uns_bin)
    assert rep_uns.status == "UNSUPPORTED"
    assert rep_uns.exit_code == 2
    assert rep_uns.invocation_mode == "unsupported_version"
    assert "[IOB-XCHK-UNSUP-VER]" in rep_uns.error_message


def test_missing_verilator_returns_unavailable(tmp_path: Path, monkeypatch):
    fs_path = _write_synthetic_fileset(tmp_path)
    fs = load_rtl_fileset(fs_path)
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("RTA_SURELOG_BIN", raising=False)
    monkeypatch.delenv("RTA_VERILATOR_BIN", raising=False)

    rep = cross_check_rtl(fs, tool="verilator")
    assert rep.tool_available is False
    assert rep.tool_used == "verilator"
    assert rep.status == "UNAVAILABLE"
    assert rep.exit_code == 2
    assert rep.invocation_mode == "unavailable"
    assert rep.version_detection["tool_name"] == "verilator"
