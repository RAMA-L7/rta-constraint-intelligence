"""Tests for netlist manifest loading, validation, CLI flags, and exporters."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI_SCRIPT = str(REPO_ROOT / "cli.py")
YOSYS_EXPORTER = REPO_ROOT / "scripts" / "export_manifest_yosys.py"
OPENSTA_EXPORTER = REPO_ROOT / "scripts" / "export_manifest_opensta.tcl"

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from checker import check_sdc
from design_context import (
    DesignContext,
    NetlistManifestError,
    load_netlist_manifest,
)

# Load scripts/export_manifest_yosys.py directly so tests work regardless of
# whether scripts/ has an __init__.py.
_spec = importlib.util.spec_from_file_location("export_manifest_yosys", str(YOSYS_EXPORTER))
assert _spec is not None and _spec.loader is not None
_yosys_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_yosys_mod)
yosys_json_to_manifest = _yosys_mod.yosys_json_to_manifest


def run_cli(*args: str) -> subprocess.CompletedProcess:
    """Run the Ṛta CLI and decode stdout/stderr safely as UTF-8."""
    proc = subprocess.run(
        [sys.executable, CLI_SCRIPT, *args],
        capture_output=True,
        timeout=30,
    )
    proc.stdout = proc.stdout.decode("utf-8", errors="replace")
    proc.stderr = proc.stderr.decode("utf-8", errors="replace")
    return proc


def _valid_manifest() -> dict:
    """Return a minimal hierarchical manifest matching the Phase 7/9 schema."""
    return {
        "top_module": "chip_top",
        "modules": ["chip_top", "core", "dff_sync"],
        "ports": [
            {"name": "clk", "direction": "input", "msb": None, "lsb": None},
            {"name": "rst_n", "direction": "input", "msb": None, "lsb": None},
            {"name": "data_in", "direction": "input", "msb": 7, "lsb": 0},
            {"name": "data_out", "direction": "output", "msb": 7, "lsb": 0},
        ],
        "instances": [
            {"path": "u_core", "name": "u_core", "module": "core", "parent": ""},
            {"path": "u_core/u_reg0", "name": "u_reg0", "module": "dff_sync", "parent": "u_core"},
        ],
        "nets": [
            {"name": "clk", "msb": None, "lsb": None},
            {"name": "rst_n", "msb": None, "lsb": None},
            {"name": "data_in", "msb": 7, "lsb": 0},
            {"name": "data_out", "msb": 7, "lsb": 0},
            {"name": "u_core/w_q", "msb": 7, "lsb": 0},
        ],
        "pins": [
            "u_core/clk",
            "u_core/din",
            "u_core/dout",
            "u_core/u_reg0/CLK",
            "u_core/u_reg0/D",
            "u_core/u_reg0/Q",
        ],
        "module_port_dirs": {
            "chip_top": {
                "clk": "input",
                "rst_n": "input",
                "data_in": "input",
                "data_out": "output",
            },
            "core": {"clk": "input", "din": "input", "dout": "output"},
            "dff_sync": {"CLK": "input", "D": "input", "Q": "output"},
        },
        "pin_nets": {
            "u_core/clk": ["clk"],
            "u_core/din": ["data_in"],
            "u_core/dout": ["data_out"],
            "u_core/u_reg0/CLK": ["clk"],
            "u_core/u_reg0/D": ["data_in"],
            "u_core/u_reg0/Q": ["u_core/w_q"],
        },
        "net_pins": {
            "clk": ["u_core/clk", "u_core/u_reg0/CLK"],
            "data_in": ["u_core/din", "u_core/u_reg0/D"],
            "data_out": ["u_core/dout"],
            "u_core/w_q": ["u_core/u_reg0/Q"],
        },
    }


def _clean_sdc() -> str:
    return (
        "set sdc_version 2.2\n"
        "create_clock -name sys_clk -period 5.0 [get_ports clk]\n"
        "set_input_delay -max 1.5 -min 0.3 -clock sys_clk [get_ports data_in]\n"
        "set_output_delay -max 1.5 -min 0.3 -clock sys_clk [get_ports data_out]\n"
    )


def _hierarchical_sdc() -> str:
    return (
        _clean_sdc()
        + "set_false_path -from [get_ports rst_n]\n"
        + "set_multicycle_path -setup 2 -from [get_cells u_core/u_reg0] -to [get_pins u_core/u_reg0/D]\n"
        + "set_multicycle_path -hold 1 -from [get_cells u_core/u_reg0] -to [get_pins u_core/u_reg0/D]\n"
    )


def _sample_yosys_json() -> dict:
    """Build a realistic hierarchical Yosys write_json payload."""
    return {
        "creator": "Yosys 0.40",
        "modules": {
            "chip_top": {
                "attributes": {"top": "00000000000000000000000000000001"},
                "ports": {
                    "clk": {"direction": "input", "bits": [2]},
                    "rst_n": {"direction": "input", "bits": [3]},
                    "data_in": {
                        "direction": "input",
                        "offset": 0,
                        "upto": 0,
                        "bits": [4, 5, 6, 7],
                    },
                    "data_out": {
                        "direction": "output",
                        "offset": 0,
                        "upto": 0,
                        "bits": [8, 9, 10, 11],
                    },
                },
                "cells": {
                    "u_core": {
                        "hide_name": 0,
                        "type": "core",
                        "port_directions": {
                            "clk": "input",
                            "rst_n": "input",
                            "din": "input",
                            "dout": "output",
                        },
                        "connections": {
                            "clk": [2],
                            "rst_n": [3],
                            "din": [4, 5, 6, 7],
                            "dout": [8, 9, 10, 11],
                        },
                    }
                },
                "netnames": {
                    "clk": {"hide_name": 0, "bits": [2]},
                    "rst_n": {"hide_name": 0, "bits": [3]},
                    "data_in": {"hide_name": 0, "bits": [4, 5, 6, 7]},
                    "data_out": {"hide_name": 0, "bits": [8, 9, 10, 11]},
                },
            },
            "core": {
                "attributes": {},
                "ports": {
                    "clk": {"direction": "input", "bits": [10]},
                    "rst_n": {"direction": "input", "bits": [11]},
                    "din": {"direction": "input", "bits": [12, 13, 14, 15]},
                    "dout": {"direction": "output", "bits": [16, 17, 18, 19]},
                },
                "cells": {
                    "u_reg0": {
                        "hide_name": 0,
                        "type": "DFF_X1",
                        "port_directions": {
                            "CLK": "input",
                            "RSTN": "input",
                            "D": "input",
                            "Q": "output",
                        },
                        "connections": {
                            "CLK": [10],
                            "RSTN": [11],
                            "D": [12, 13, 14, 15],
                            "Q": [20, 21, 22, 23],
                        },
                    },
                    "u_buf": {
                        "hide_name": 0,
                        "type": "BUF_X1",
                        "port_directions": {"A": "input", "Z": "output"},
                        "connections": {
                            "A": [20, 21, 22, 23],
                            "Z": [16, 17, 18, 19],
                        },
                    },
                },
                "netnames": {
                    "clk": {"hide_name": 0, "bits": [10]},
                    "rst_n": {"hide_name": 0, "bits": [11]},
                    "din": {"hide_name": 0, "bits": [12, 13, 14, 15]},
                    "dout": {"hide_name": 0, "bits": [16, 17, 18, 19]},
                    "w_stage": {"hide_name": 0, "bits": [20, 21, 22, 23]},
                    "$auto$internal": {"hide_name": 1, "bits": [20]},
                },
            },
        },
    }


# ── 1. Valid manifest loading & checker integration ───────────────────────────

class TestValidNetlistManifest:
    def test_from_inventory_populates_all_fields_and_connectivity(self):
        ctx = DesignContext.from_inventory(_valid_manifest())
        assert ctx.top_module == "chip_top"
        assert ctx.modules == {"chip_top", "core", "dff_sync"}
        assert ctx.port_exists("clk")
        assert ctx.port_exists("data_in")
        assert ctx.ports["data_in"].is_bus()
        assert (ctx.ports["data_in"].msb, ctx.ports["data_in"].lsb) == (7, 0)
        assert ctx.cell_exists("u_core")
        assert ctx.cell_exists("u_core/u_reg0")
        assert ctx.instances["u_core/u_reg0"].parent == "u_core"
        assert ctx.instances["u_core/u_reg0"].module == "dff_sync"
        assert ctx.pin_exists("u_core/u_reg0/D")
        assert ctx.net_exists("u_core/w_q")
        assert ctx.net_exists("data_in")
        assert ctx.pin_direction("u_core/u_reg0/D") == "input"
        assert ctx.pin_direction("u_core/u_reg0/Q") == "output"
        assert "u_core/u_reg0/D" in ctx.net_loads("data_in")
        assert "u_core/u_reg0/Q" in ctx.net_drivers("u_core/w_q")

    def test_load_netlist_manifest_roundtrip(self, tmp_path: Path):
        mpath = tmp_path / "manifest.json"
        mpath.write_text(json.dumps(_valid_manifest()), encoding="utf-8")
        ctx = load_netlist_manifest(str(mpath))
        assert ctx.top_module == "chip_top"
        assert ctx.object_counts() == {
            "modules": 3,
            "ports": 4,
            "instances": 2,
            "nets": 5,
            "pins": 6,
        }

    def test_check_sdc_passes_valid_and_catches_invalid_refs(self):
        ctx = DesignContext.from_inventory(_valid_manifest())

        res_ok = check_sdc(_clean_sdc(), context=ctx)
        assert not any(
            i.code in ("SDC-055", "SDC-056", "SDC-057") for i in res_ok.issues
        )
        assert res_ok.scope.get("status") == "VALIDATED"
        assert res_ok.scope.get("design", {}).get("top_module") == "chip_top"

        res_hier = check_sdc(_hierarchical_sdc(), context=ctx)
        assert not any(
            i.code in ("SDC-055", "SDC-056", "SDC-057") for i in res_hier.issues
        )

        bad_sdc = (
            _hierarchical_sdc()
            + "set_false_path -from [get_ports missing_port]\n"
            + "set_false_path -to [get_pins u_core/u_reg0/BOGUS]\n"
            + "set_false_path -from [get_cells missing_cell]\n"
            + "set_false_path -to [get_pins u_missing/u_reg0/D]\n"
            + "set_false_path -from [get_ports does_not_exist_*]\n"
        )
        res_bad = check_sdc(bad_sdc, context=ctx)
        codes = {i.code for i in res_bad.issues}
        assert "SDC-055" in codes
        assert "SDC-056" in codes
        assert "SDC-057" in codes


# ── 2. Invalid schema / malformed JSON / missing file ─────────────────────────

class TestManifestSchemaValidation:
    @pytest.mark.parametrize(
        "bad_payload",
        [
            [],
            "not-a-dict",
            123,
            {"top_module": 42},
            {"modules": "not-a-list"},
            {"modules": [123]},
            {"modules": [""]},
            {"ports": "not-a-list"},
            {"ports": ["not-a-dict"]},
            {"ports": [{"direction": "input"}]},  # missing name
            {"ports": [{"name": "", "direction": "input"}]},
            {"ports": [{"name": "clk", "direction": "bogus"}]},
            {"ports": [{"name": "data", "direction": "input", "msb": True, "lsb": 0}]},
            {"ports": [{"name": "data", "direction": "input", "msb": "7", "lsb": 0}]},
            {"ports": [{"name": "data", "direction": "input", "msb": 7, "lsb": False}]},
            {"instances": "not-a-list"},
            {"instances": ["not-a-dict"]},
            {"instances": [{"name": "u1", "module": "m", "parent": ""}]},  # missing path
            {"instances": [{"path": ""}]},
            {"instances": [{"path": "u1", "module": 99}]},
            {"nets": "not-a-list"},
            {"nets": [{"msb": 3}]},  # missing name
            {"nets": [{"name": "n", "lsb": True}]},
            {"pins": "not-a-list"},
            {"pins": [123]},
            {"pins": [""]},
            {"module_port_dirs": "not-a-dict"},
            {"module_port_dirs": {"m": ["not-a-dict"]}},
            {"module_port_dirs": {"m": {"p": "internal"}}},
            {"pin_nets": "not-a-dict"},
            {"pin_nets": {"u1/D": "clk"}},
            {"pin_nets": {"u1/D": [123]}},
            {"net_pins": "not-a-dict"},
            {"net_pins": {"clk": [None]}},
        ],
    )
    def test_from_inventory_rejects_invalid_schema(self, bad_payload):
        assert issubclass(NetlistManifestError, ValueError)
        with pytest.raises(NetlistManifestError):
            DesignContext.from_inventory(bad_payload)  # type: ignore[arg-type]

    def test_load_netlist_manifest_missing_and_malformed(self, tmp_path: Path):
        with pytest.raises(NetlistManifestError):
            load_netlist_manifest(str(tmp_path / "does_not_exist.json"))

        bad_json = tmp_path / "malformed.json"
        bad_json.write_text("{not valid json", encoding="utf-8")
        with pytest.raises(NetlistManifestError):
            load_netlist_manifest(str(bad_json))

        non_obj = tmp_path / "array.json"
        non_obj.write_text("[1, 2, 3]", encoding="utf-8")
        with pytest.raises(NetlistManifestError):
            load_netlist_manifest(str(non_obj))


# ── 3. CLI --netlist-manifest integration & exit code 2 contracts ─────────────

class TestCliNetlistManifest:
    def test_cli_check_valid_manifest_and_bad_refs(self, tmp_path: Path):
        mpath = tmp_path / "manifest.json"
        mpath.write_text(json.dumps(_valid_manifest()), encoding="utf-8")

        sdc_ok = tmp_path / "ok.sdc"
        sdc_ok.write_text(_clean_sdc(), encoding="utf-8")
        proc_ok = run_cli("check", str(sdc_ok), "--netlist-manifest", str(mpath), "--json")
        assert proc_ok.returncode == 0, proc_ok.stderr
        payload = json.loads(proc_ok.stdout)
        assert payload["analysis_scope"]["status"] == "VALIDATED"
        assert payload["analysis_scope"]["design"]["top_module"] == "chip_top"

        sdc_bad = tmp_path / "bad.sdc"
        sdc_bad.write_text(
            _clean_sdc() + "set_false_path -from [get_ports no_such_port]\n",
            encoding="utf-8",
        )
        proc_bad = run_cli("check", str(sdc_bad), "--netlist-manifest", str(mpath), "--json")
        assert proc_bad.returncode == 1
        bad_payload = json.loads(proc_bad.stdout)
        assert any(e["code"] == "SDC-055" for e in bad_payload["errors"])

    def test_cli_other_commands_accept_valid_manifest(self, tmp_path: Path):
        mpath = tmp_path / "manifest.json"
        mpath.write_text(json.dumps(_valid_manifest()), encoding="utf-8")
        sdc_ok = tmp_path / "ok.sdc"
        sdc_ok.write_text(_clean_sdc(), encoding="utf-8")
        html_out = tmp_path / "report.html"

        p_cov = run_cli("coverage", str(sdc_ok), "--netlist-manifest", str(mpath), "--json")
        assert p_cov.returncode == 0, p_cov.stderr
        assert json.loads(p_cov.stdout)["design_context"]["top"] == "chip_top"

        p_ana = run_cli("analyze", "all", str(sdc_ok), "--netlist-manifest", str(mpath), "--json")
        assert p_ana.returncode == 0, p_ana.stderr
        assert json.loads(p_ana.stdout)["check"]["analysis_scope"]["design"]["top_module"] == "chip_top"

        p_rep = run_cli(
            "report", "check", str(sdc_ok),
            "--netlist-manifest", str(mpath),
            "--output", str(html_out),
        )
        assert p_rep.returncode == 0, p_rep.stderr
        assert html_out.exists()

    @pytest.mark.parametrize(
        "cmd_prefix",
        [
            ["check"],
            ["analyze", "all"],
            ["coverage"],
            ["report", "check"],
        ],
    )
    def test_cli_exit_2_on_missing_malformed_and_invalid_schema(
        self, tmp_path: Path, cmd_prefix: list[str]
    ):
        sdc = tmp_path / "design.sdc"
        sdc.write_text(_clean_sdc(), encoding="utf-8")

        missing = tmp_path / "missing.json"
        p_missing = run_cli(*cmd_prefix, str(sdc), "--netlist-manifest", str(missing))
        assert p_missing.returncode == 2

        malformed = tmp_path / "bad.json"
        malformed.write_text("{broken", encoding="utf-8")
        p_malformed = run_cli(*cmd_prefix, str(sdc), "--netlist-manifest", str(malformed))
        assert p_malformed.returncode == 2

        bad_schema = tmp_path / "bad_schema.json"
        bad_schema.write_text(
            json.dumps({"top_module": "top", "ports": [{"name": "a", "msb": True}]}),
            encoding="utf-8",
        )
        p_schema = run_cli(*cmd_prefix, str(sdc), "--netlist-manifest", str(bad_schema))
        assert p_schema.returncode == 2

    @pytest.mark.parametrize(
        "cmd_prefix",
        [
            ["check"],
            ["analyze", "all"],
            ["analyze", "clock-relations"],
            ["coverage"],
            ["report", "check"],
        ],
    )
    def test_cli_exit_2_on_netlist_and_manifest_conflict(
        self, tmp_path: Path, cmd_prefix: list[str]
    ):
        sdc = tmp_path / "design.sdc"
        sdc.write_text(_clean_sdc(), encoding="utf-8")
        verilog = tmp_path / "design.v"
        verilog.write_text("module chip_top(input clk); endmodule\n", encoding="utf-8")
        mpath = tmp_path / "manifest.json"
        mpath.write_text(json.dumps(_valid_manifest()), encoding="utf-8")

        proc = run_cli(
            *cmd_prefix,
            str(sdc),
            "--netlist", str(verilog),
            "--netlist-manifest", str(mpath),
        )
        assert proc.returncode == 2
        err_low = proc.stderr.lower()
        assert "not allowed with argument" in err_low or "cannot specify both" in err_low


# ── 4. Yosys JSON exporter tests ──────────────────────────────────────────────

class TestYosysManifestExporter:
    def test_yosys_json_to_manifest_hierarchical_and_check_sdc(self):
        manifest = yosys_json_to_manifest(_sample_yosys_json())
        assert manifest["top_module"] == "chip_top"
        assert set(manifest["modules"]) >= {"chip_top", "core", "DFF_X1", "BUF_X1"}

        ports_by_name = {p["name"]: p for p in manifest["ports"]}
        assert ports_by_name["clk"] == {"name": "clk", "direction": "input", "msb": None, "lsb": None}
        assert ports_by_name["data_in"] == {"name": "data_in", "direction": "input", "msb": 3, "lsb": 0}
        assert ports_by_name["data_out"] == {"name": "data_out", "direction": "output", "msb": 3, "lsb": 0}

        inst_by_path = {i["path"]: i for i in manifest["instances"]}
        assert inst_by_path["u_core"] == {
            "path": "u_core", "name": "u_core", "module": "core", "parent": "",
        }
        assert inst_by_path["u_core/u_reg0"] == {
            "path": "u_core/u_reg0", "name": "u_reg0", "module": "DFF_X1", "parent": "u_core",
        }
        assert inst_by_path["u_core/u_buf"] == {
            "path": "u_core/u_buf", "name": "u_buf", "module": "BUF_X1", "parent": "u_core",
        }

        assert "u_core/u_reg0/CLK" in manifest["pins"]
        assert "u_core/u_reg0/D" in manifest["pins"]
        assert "u_core/u_buf/Z" in manifest["pins"]

        # Internal submodule net stays hierarchical; port-connected bits map to top nets.
        net_names = {n["name"]: n for n in manifest["nets"]}
        assert "u_core/w_stage" in net_names
        assert net_names["u_core/w_stage"]["msb"] == 3
        assert net_names["u_core/w_stage"]["lsb"] == 0
        assert "clk" in manifest["pin_nets"]["u_core/u_reg0/CLK"]
        assert "u_core/u_reg0/CLK" in manifest["net_pins"]["clk"]
        assert "data_in" in manifest["pin_nets"]["u_core/u_reg0/D"]
        assert "u_core/w_stage" in manifest["pin_nets"]["u_core/u_reg0/Q"]
        assert "data_out" in manifest["pin_nets"]["u_core/u_buf/Z"]
        assert manifest["module_port_dirs"]["DFF_X1"]["CLK"] == "input"
        assert manifest["module_port_dirs"]["DFF_X1"]["Q"] == "output"

        # Loads cleanly via DesignContext.from_inventory and resolves hierarchical objects.
        ctx = DesignContext.from_inventory(manifest)
        base_sdc = (
            "set sdc_version 2.2\n"
            "create_clock -name clk -period 5.0 [get_ports clk]\n"
            "set_input_delay -max 1.5 -min 0.2 -clock clk [get_ports data_in[2]]\n"
            "set_output_delay -max 1.5 -min 0.2 -clock clk [get_ports data_out]\n"
        )
        res_base = check_sdc(base_sdc, context=ctx)
        assert not any(i.code in ("SDC-055", "SDC-056", "SDC-057") for i in res_base.issues)
        assert res_base.scope["status"] == "VALIDATED"

        sdc = (
            base_sdc
            + "set_false_path -from [get_ports rst_n]\n"
            + "set_multicycle_path -setup 2 -from [get_cells u_core/u_reg0] -to [get_pins u_core/u_buf/A]\n"
            + "set_multicycle_path -hold 1 -from [get_cells u_core/u_reg0] -to [get_pins u_core/u_buf/A]\n"
            + "set_max_transition 0.2 [get_nets u_core/w_stage]\n"
        )
        res = check_sdc(sdc, context=ctx)
        assert not any(i.code in ("SDC-055", "SDC-056", "SDC-057") for i in res.issues)

        # Invalid hierarchical pin/cell/net is still caught.
        bad_res = check_sdc(
            sdc + "set_false_path -to [get_pins u_core/u_reg0/MISSING]\n",
            context=ctx,
        )
        assert any(i.code == "SDC-055" for i in bad_res.issues)

    def test_yosys_upto_bus_and_top_override(self):
        data = {
            "modules": {
                "a": {"ports": {"p": {"direction": "input", "offset": 0, "upto": 1, "bits": [2, 3, 4]}}},
                "b": {"ports": {"q": {"direction": "output", "bits": [2]}}},
            }
        }
        with pytest.raises(ValueError, match="multiple candidate top"):
            yosys_json_to_manifest(data)
        m = yosys_json_to_manifest(data, top="a")
        assert m["top_module"] == "a"
        assert m["ports"][0] == {"name": "p", "direction": "input", "msb": 0, "lsb": 2}

    def test_yosys_cli_end_to_end_with_rta_check(self, tmp_path: Path):
        yosys_file = tmp_path / "yosys.json"
        manifest_file = tmp_path / "manifest.json"
        sdc_file = tmp_path / "chip.sdc"
        yosys_file.write_text(json.dumps(_sample_yosys_json()), encoding="utf-8")
        sdc_file.write_text(
            "set sdc_version 2.2\n"
            "create_clock -name clk -period 5.0 [get_ports clk]\n"
            "set_input_delay -max 1.5 -min 0.2 -clock clk [get_ports data_in]\n"
            "set_output_delay -max 1.5 -min 0.2 -clock clk [get_ports data_out]\n"
            "set_false_path -from [get_ports rst_n]\n",
            encoding="utf-8",
        )

        exp = subprocess.run(
            [
                sys.executable,
                str(YOSYS_EXPORTER),
                str(yosys_file),
                "-o",
                str(manifest_file),
                "--top",
                "chip_top",
            ],
            capture_output=True,
            timeout=30,
        )
        assert exp.returncode == 0, exp.stderr.decode("utf-8", errors="replace")
        assert manifest_file.exists()

        ctx = load_netlist_manifest(str(manifest_file))
        assert ctx.top_module == "chip_top"

        proc = run_cli("check", str(sdc_file), "--netlist-manifest", str(manifest_file), "--json")
        assert proc.returncode == 0, proc.stderr
        assert json.loads(proc.stdout)["analysis_scope"]["status"] == "VALIDATED"

    def test_yosys_cli_error_exit_2(self, tmp_path: Path):
        bad = tmp_path / "bad.json"
        bad.write_text("{bad", encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(YOSYS_EXPORTER), str(bad)],
            capture_output=True,
            timeout=30,
        )
        assert proc.returncode == 2


# ── 5. OpenSTA Tcl exporter structural & optional tclsh smoke test ────────────

class TestOpenStaManifestExporter:
    def test_opensta_tcl_structure_and_schema_keys(self):
        assert OPENSTA_EXPORTER.exists(), f"missing {OPENSTA_EXPORTER}"
        tcl = OPENSTA_EXPORTER.read_text(encoding="utf-8")

        # Must be pure Tcl without external tcllib json dependency.
        assert "package require json" not in tcl
        assert "json_escape" in tcl

        # Standard OpenSTA object/property commands.
        for cmd in (
            "current_design",
            "get_ports",
            "get_property",
            "get_cells -hierarchical",
            "get_pins -hierarchical",
            "get_nets -hierarchical",
            "get_nets -of_objects",
            "get_pins -of_objects",
        ):
            assert cmd in tcl, f"expected OpenSTA command {cmd!r} in exporter"

        # Required manifest schema keys.
        for key in (
            "top_module",
            "modules",
            "ports",
            "instances",
            "nets",
            "pins",
            "module_port_dirs",
            "pin_nets",
            "net_pins",
        ):
            assert f'\\"{key}\\"' in tcl, f"expected JSON key {key!r} in exporter"

    def test_opensta_tcl_with_mock_sta_if_tclsh_available(self, tmp_path: Path):
        tclsh = shutil.which("tclsh") or shutil.which("tclsh86t")
        if not tclsh:
            pytest.skip("tclsh not available in PATH")

        out_json = tmp_path / "opensta_manifest.json"
        harness = tmp_path / "mock_sta.tcl"
        tcl_script_posix = OPENSTA_EXPORTER.as_posix()
        out_json_posix = out_json.as_posix()

        harness.write_text(
            f"""
set ::env(RTA_OPENSTA_NO_AUTORUN) 1
proc current_design {{}} {{ return "chip_top" }}
proc get_name {{obj}} {{ return $obj }}
proc get_ports {{pat}} {{ return [list clk {{data_in[0]}} {{data_in[1]}} data_out] }}
proc get_cells {{args}} {{ return [list u_core u_core/u_reg0] }}
proc get_pins {{args}} {{
    if {{[lindex $args 0] eq "-of_objects"}} {{
        set n [lindex $args 1]
        if {{$n eq "clk"}} {{ return [list u_core/clk u_core/u_reg0/CLK] }}
        if {{$n eq {{data_in[0]}}}} {{ return [list {{u_core/u_reg0/D[0]}}] }}
        return [list]
    }}
    return [list u_core/clk u_core/u_reg0/CLK {{u_core/u_reg0/D[0]}} u_core/u_reg0/Q]
}}
proc get_nets {{args}} {{
    if {{[lindex $args 0] eq "-of_objects"}} {{
        set p [lindex $args 1]
        if {{$p eq "u_core/clk" || $p eq "u_core/u_reg0/CLK"}} {{ return [list clk] }}
        if {{$p eq {{u_core/u_reg0/D[0]}}}} {{ return [list {{data_in[0]}}] }}
        return [list]
    }}
    return [list clk {{data_in[0]}} {{data_in[1]}} data_out]
}}
proc get_property {{obj prop}} {{
    if {{$prop eq "full_name"}} {{ return $obj }}
    if {{$prop eq "direction"}} {{
        if {{$obj eq "data_out" || $obj eq "u_core/u_reg0/Q"}} {{ return "output" }}
        return "input"
    }}
    if {{$prop eq "ref_name"}} {{
        if {{$obj eq "u_core"}} {{ return "core" }}
        if {{$obj eq "u_core/u_reg0"}} {{ return "DFF_X1" }}
    }}
    return ""
}}
source "{tcl_script_posix}"
rta_export_manifest "{out_json_posix}"
""",
            encoding="utf-8",
        )
        proc = subprocess.run([tclsh, str(harness)], capture_output=True, timeout=15)
        assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
        ctx = load_netlist_manifest(str(out_json))
        assert ctx.top_module == "chip_top"
        assert ctx.ports["data_in"].msb == 1
        assert ctx.ports["data_in"].lsb == 0
        assert ctx.pin_exists("u_core/u_reg0/D")
        assert "u_core/u_reg0/CLK" in ctx.net_pins["clk"]
