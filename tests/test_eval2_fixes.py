"""Regression tests for second blind evaluation fixes (v2.0.2).

Covers:
  - P0 #1: init-from-rtl fails exit 2 with [IOB-SCHEMA] on flat 0-interface RTL
    (writes nothing) unless interfaces are supplied via --seed.
  - P0 #2: Clock periods derive from SDCs (including Tcl variables like
    `set clk_period 0.25`) via --sdc or --seed blocks, or surface defaults loudly.
  - P1 #3: check --netlist resolves ANSI SystemVerilog #(...) parameter lists,
    sticky direction lists (`input clk, resetn,`), functions, and gate-level .v.
  - P2 #4: cp1252 ANSI / locale fallback with stderr note, --encoding override,
    and actionable invalid-byte exit 2 errors across SDC and JSON inputs.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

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


# ── P0 #1: Flat design init-from-rtl fails closed (exit 2, writes nothing) ──

def test_init_from_rtl_flat_design_exits_two_and_writes_nothing(tmp_path: Path) -> None:
    (tmp_path / "gcd.sv").write_text(
        """
module gcd #(parameter int W = 16) (
  input  logic         clk,
  input  logic         reset,
  input  logic [W-1:0] req_msg,
  output logic [W-1:0] resp_msg
);
  assign resp_msg = req_msg;
endmodule
""",
        encoding="utf-8",
    )
    fs_path = tmp_path / "rtl_fileset.json"
    fs_path.write_text(
        json.dumps({"top": "gcd", "root_dir": ".", "source_files": ["gcd.sv"]}),
        encoding="utf-8",
    )
    out_manifest = tmp_path / "proposed.json"
    proc = _run_rta(
        "budget",
        "init-from-rtl",
        "--rtl-fileset",
        str(fs_path),
        "--output",
        str(out_manifest),
    )
    assert proc.returncode == 2
    assert "[IOB-SCHEMA]" in proc.stderr
    assert "--seed" in proc.stderr
    assert not out_manifest.exists(), "must not emit an empty unusable manifest"


# ── P0 #2: Variable-based SDC clock periods (no silent 10 ns fabrication) ───

def test_init_from_rtl_variable_sdc_clock_period_standing_guard(tmp_path: Path) -> None:
    """Standing guard: an SDC with 0.25 ns via Tcl variable must yield 0.25 ns, never 10."""
    (tmp_path / "top.sv").write_text(
        """
module chip_top (
  input  logic       clk,
  input  logic       rst_n,
  input  logic [7:0] d_i,
  output logic [7:0] q_o
);
  logic [7:0] mid_w;
  sub_drv u_drv (.clk_i(clk), .d_i(d_i), .o_o(mid_w));
  sub_rcv u_rcv (.clk_i(clk), .i_i(mid_w), .q_o(q_o));
endmodule
module sub_drv (input logic clk_i, input logic [7:0] d_i, output logic [7:0] o_o);
  assign o_o = d_i;
endmodule
module sub_rcv (input logic clk_i, input logic [7:0] i_i, output logic [7:0] q_o);
  assign q_o = i_i;
endmodule
""",
        encoding="utf-8",
    )
    (tmp_path / "rtl_fileset.json").write_text(
        json.dumps({"top": "chip_top", "root_dir": ".", "source_files": ["top.sv"]}),
        encoding="utf-8",
    )

    for period_ns in (0.25, 0.82, 0.9, 950.0):
        sdc = tmp_path / f"timing_{period_ns}.sdc"
        sdc.write_text(
            f"set clk_period {period_ns}\n"
            "create_clock -name core_clk -period $clk_period [get_ports clk]\n",
            encoding="utf-8",
        )
        out_manifest = tmp_path / f"manifest_{period_ns}.json"
        proc = _run_rta(
            "budget",
            "init-from-rtl",
            "--rtl-fileset",
            str(tmp_path / "rtl_fileset.json"),
            "--sdc",
            str(sdc),
            "--output",
            str(out_manifest),
        )
        assert proc.returncode == 0, proc.stderr
        data = json.loads(out_manifest.read_text(encoding="utf-8"))
        assert not data.get("defaulted_clock_periods")
        assert data["clocks"]["core_clk"]["period_ns"] == period_ns
        assert data["clocks"]["core_clk"]["period_source"] == "sdc"
        assert all(iface["period_ns"] == period_ns for iface in data["interfaces"])

    # Also prove flat design + --seed carrying blocks SDC derives exact 0.25 ns period
    (tmp_path / "flat.sv").write_text(
        "module flat_core (input logic clk, input logic d_i, output logic q_o); assign q_o = d_i; endmodule\n",
        encoding="utf-8",
    )
    (tmp_path / "flat_fs.json").write_text(
        json.dumps({"top": "flat_core", "root_dir": ".", "source_files": ["flat.sv"]}),
        encoding="utf-8",
    )
    (tmp_path / "flat.sdc").write_text(
        "set clk_period 0.25\ncreate_clock -name clk -period $clk_period [get_ports clk]\n",
        encoding="utf-8",
    )
    seed_path = tmp_path / "seed_flat.json"
    seed_path.write_text(
        json.dumps(
            {
                "chip": "flat_core",
                "blocks": {"flat_core": "flat.sdc", "ext_pad": "flat.sdc"},
                "interfaces": [
                    {
                        "name": "core_to_pad",
                        "driver_block": "flat_core",
                        "receiver_block": "ext_pad",
                        "clock": "clk",
                        "scenarios": [
                            {
                                "scenario": "functional_ss_slow",
                                "mode": "functional",
                                "corner": "ss_slow",
                                "check": "setup",
                                "driver": {"port": "q_o", "output_delay_max_ns": 0.1},
                                "receiver": {"port": "d_i", "input_delay_max_ns": 0.1},
                                "setup_margin_ns": 0.02,
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    flat_out = tmp_path / "flat_out.json"
    p_seed = _run_rta(
        "budget",
        "init-from-rtl",
        "--rtl-fileset",
        str(tmp_path / "flat_fs.json"),
        "--seed",
        str(seed_path),
        "--output",
        str(flat_out),
    )
    assert p_seed.returncode == 0, p_seed.stderr
    flat_data = json.loads(flat_out.read_text(encoding="utf-8"))
    assert flat_data["clocks"]["clk"]["period_ns"] == 0.25
    assert flat_data["interfaces"][0]["period_ns"] == 0.25

    # When no SDC or --clock-period is supplied on hierarchical RTL, default must be flagged loudly
    def_out = tmp_path / "defaulted.json"
    p_def = _run_rta(
        "budget",
        "init-from-rtl",
        "--rtl-fileset",
        str(tmp_path / "rtl_fileset.json"),
        "--output",
        str(def_out),
    )
    assert p_def.returncode == 0
    assert "Warning:" in p_def.stderr
    def_data = json.loads(def_out.read_text(encoding="utf-8"))
    assert def_data["defaulted_clock_periods"] is True
    assert def_data["clocks"]["clk_sys"]["period_source"] == "default_unverified"


# ── P1 #3: check --netlist handles SystemVerilog #(...) ANSI ports & .v ─────

def test_check_netlist_sv_ansi_parameter_header_and_yosys_verilog(tmp_path: Path) -> None:
    """Reproduces picorv32.sv #(...) + `input clk, resetn,` + function inputs, plus Yosys .v."""
    sv_file = tmp_path / "picorv32.sv"
    sv_file.write_text(
        """
module picorv32 #(
  parameter [0:0] ENABLE_COUNTERS = 1,
  parameter [31:0] STACKADDR = 32'hffffffff
) (
  input clk, resetn,
  output reg trap,

  output reg        mem_valid,
  output reg        mem_instr,
  input             mem_ready,

  output reg [31:0] mem_addr,
  output reg [31:0] mem_wdata,
  input      [31:0] mem_rdata
);
  function [31:0] helper_fn;
    input [31:0] fn_only_arg;
    begin
      helper_fn = fn_only_arg + 1;
    end
  endfunction

  always @(posedge clk) begin
    if (!resetn) begin
      trap <= 1'b0;
      mem_valid <= 1'b0;
    end else begin
      mem_valid <= 1'b1;
      mem_addr <= helper_fn(mem_rdata);
    end
  end
endmodule
""",
        encoding="utf-8",
    )
    sdc = tmp_path / "picorv32.sdc"
    sdc.write_text(
        "create_clock -name clk -period 0.9 [get_ports clk]\n"
        "set_input_delay -max 0.2 -clock clk [get_ports {resetn mem_ready mem_rdata[*]}]\n"
        "set_output_delay -max 0.2 -clock clk [get_ports {trap mem_valid mem_instr mem_addr[*] mem_wdata[*]}]\n",
        encoding="utf-8",
    )
    proc = _run_rta("check", str(sdc), "--netlist", str(sv_file), "--top", "picorv32", "--json")
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    codes = {e["code"] for e in data["errors"]}
    assert "SDC-055" not in codes, data["errors"]

    cov_proc = _run_rta("coverage", str(sdc), "--netlist", str(sv_file), "--top", "picorv32", "--json")
    assert cov_proc.returncode == 0, cov_proc.stderr
    cov_payload = json.loads(cov_proc.stdout)
    cov_data = cov_payload["design_aware"]
    assert cov_data["outputs"]["total"] == 5
    assert cov_data["outputs"]["constrained"] == 5
    assert cov_data["inputs"]["total"] == 4  # resetn, mem_ready, mem_rdata, clk
    # Function input `fn_only_arg` must NOT leak into top-level module ports
    warn_msgs = " ".join(w["msg"] for w in data["warnings"])
    assert "fn_only_arg" not in warn_msgs

    # Gate-level Yosys-style Verilog (.v) regression guard
    v_file = tmp_path / "yosys_gate.v"
    v_file.write_text(
        """
module gate_top(clk, in_d, out_q);
  input clk;
  input in_d;
  output out_q;
  wire n1;
  SKY130_FD_SC_HD__DFXT_1 u_ff (.CLK(clk), .D(in_d), .Q(n1));
  SKY130_FD_SC_HD__BUF_1 u_buf (.A(n1), .X(out_q));
endmodule
""",
        encoding="utf-8",
    )
    v_sdc = tmp_path / "gate.sdc"
    v_sdc.write_text(
        "create_clock -name clk -period 10.0 [get_ports clk]\n"
        "set_input_delay -max 2.0 -clock clk [get_ports in_d]\n"
        "set_output_delay -max 2.0 -clock clk [get_ports out_q]\n",
        encoding="utf-8",
    )
    vp = _run_rta("check", str(v_sdc), "--netlist", str(v_file), "--top", "gate_top", "--json")
    assert vp.returncode == 0, vp.stderr
    vdata = json.loads(vp.stdout)
    assert vdata["errors"] == []
    vcov = json.loads(_run_rta("coverage", str(v_sdc), "--netlist", str(v_file), "--top", "gate_top", "--json").stdout)
    assert vcov["design_aware"]["outputs"]["constrained"] == 1


# ── P2 #4: Encoding tolerance (PowerShell cp1252 + --encoding + invalid byte) ─

def test_cp1252_encoding_fallback_and_bad_byte_error(tmp_path: Path) -> None:
    # 1. PowerShell ANSI (cp1252) SDC with curly quotes (\x93/\x94) & accented char (\xe9)
    cp_sdc = tmp_path / "ansi_ps.sdc"
    cp_sdc.write_bytes(
        b"# R\xe9sum\xe9 \x93timing\x94 generated by PowerShell 5.1\n"
        b"create_clock -name clk -period 10.0 [get_ports clk]\n"
        b"set_input_delay -max 2.0 -clock clk [get_ports in_a]\n"
        b"set_output_delay -max 2.0 -clock clk [get_ports out_b]\n"
    )
    proc = _run_rta("check", str(cp_sdc), "--json")
    assert proc.returncode == 0, proc.stderr
    assert "decoded as cp1252 (not UTF-8)" in proc.stderr or "decoded as " in proc.stderr
    assert json.loads(proc.stdout)["errors"] == []

    # Explicit --encoding cp1252 suppresses warning note
    proc_exp = _run_rta("check", str(cp_sdc), "--encoding", "cp1252", "--json")
    assert proc_exp.returncode == 0
    assert "decoded as" not in proc_exp.stderr

    # 2. cp1252 JSON manifest (budget_demo copy with cp1252 description)
    cp_fs = tmp_path / "rtl_fileset.json"
    (tmp_path / "m.sv").write_text(
        "module top_c(input logic clk, input logic d, output logic q); "
        "blk_x u_x(.c(clk), .d(d), .q(q)); endmodule\n"
        "module blk_x(input logic c, input logic d, output logic q); assign q = d; endmodule\n",
        encoding="utf-8",
    )
    cp_fs.write_bytes(
        (
            '{"chip": "Caf\xe9", "top": "top_c", "root_dir": ".", "source_files": ["m.sv"]}\n'
        ).encode("cp1252")
    )
    from rta.engine.budget.rtl_netlist import load_rtl_fileset
    fs = load_rtl_fileset(cp_fs)
    assert fs.chip == "Café"

    # 3. Invalid non-cp1252/binary byte sequence -> exit 2 with byte hex & UTF-8 hint
    bad_sdc = tmp_path / "corrupt.sdc"
    bad_sdc.write_bytes(b"create_clock -name clk -period 10 [get_ports clk]\n# \x81\x8d\n")
    p_bad = _run_rta("check", str(bad_sdc))
    assert p_bad.returncode == 2
    assert "0x81" in p_bad.stderr
    assert "UTF-8" in p_bad.stderr


# ── Standing check: bundled budget_demo still passes 4/4 cleanly ─────────────

def test_bundled_budget_demo_still_passes_four_scenarios() -> None:
    demo = ROOT / "rta" / "examples" / "budget_demo"
    proc = _run_rta(
        "budget",
        "--manifest",
        str(demo / "io_budget.json"),
        "--rtl-fileset",
        str(demo / "rtl_fileset.json"),
        "--require-scenarios",
        "standard",
        "--format",
        "json",
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["passed"] is True
    assert data["summary"]["passed_checks"] == 4
    assert data["summary"]["failed_checks"] == 0


# ── Four-core blind evaluation profiles (gcd / aes / picorv32 / sattva_sram) ─

def test_four_core_profiles_periods_flat_guard_and_check_counts(tmp_path: Path) -> None:
    """Validates gcd (0.25ns), aes_cipher_top (0.82ns), picorv32 (0.9ns), sattva_sram (950ns)."""
    cores = [
        ("gcd", 0.25, "clk", "module gcd #(parameter W=16)(input clk, reset, input [W-1:0] a, output reg [W-1:0] y); assign y = a; endmodule\n"),
        ("aes_cipher_top", 0.82, "clk", "module aes_cipher_top(input clk, rst, ld, output done, output [127:0] text_out); assign done = ld; assign text_out = 128'h0; endmodule\n"),
        ("picorv32", 0.9, "clk", "module picorv32 #(parameter [0:0] BARREL=1)(input clk, resetn, output reg trap, output reg mem_valid); assign trap = !resetn; endmodule\n"),
        ("sattva_sram", 950.0, "clk", "module sattva_sram(input clk, csb, input [7:0] addr, output reg [31:0] rdata); always @(posedge clk) if (!csb) rdata <= {24'h0, addr}; endmodule\n"),
    ]
    for name, period_ns, clk_port, rtl_src in cores:
        cdir = tmp_path / name
        cdir.mkdir()
        rtl_file = cdir / f"{name}.sv"
        rtl_file.write_text(rtl_src, encoding="utf-8")
        fs_file = cdir / "rtl_fileset.json"
        fs_file.write_text(json.dumps({"top": name, "root_dir": ".", "source_files": [f"{name}.sv"]}), encoding="utf-8")
        # Warn-heavy / 4-warning style SDC (no uncertainty, no -min, no propagated clock -> 0 errors, >=3 warnings)
        sdc_file = cdir / f"{name}.sdc"
        sdc_file.write_text(
            f"set clk_period {period_ns}\n"
            f"create_clock -name {clk_port} -period $clk_period [get_ports {clk_port}]\n"
            f"set_input_delay -max {round(period_ns * 0.2, 4)} -clock {clk_port} [all_inputs]\n"
            f"set_output_delay -max {round(period_ns * 0.2, 4)} -clock {clk_port} [all_outputs]\n",
            encoding="utf-8",
        )

        # 1. check --netlist on SV core: 0 errors (no false SDC-055), base SDC warnings preserved
        chk_sdc = _run_rta("check", str(sdc_file), "--json")
        chk = _run_rta("check", str(sdc_file), "--netlist", str(rtl_file), "--top", name, "--json")
        assert chk.returncode == 0, f"{name}: {chk.stderr}"
        chk_data = json.loads(chk.stdout)
        sdc_data = json.loads(chk_sdc.stdout)
        assert chk_data["summary"]["errors"] == 0, chk_data["errors"]
        assert [w["code"] for w in sdc_data["warnings"]] == ["SDC-028", "SDC-029", "SDC-030"]
        for req_code in ("SDC-028", "SDC-029", "SDC-030"):
            assert req_code in {w["code"] for w in chk_data["warnings"]}
        assert "SDC-055" not in {w["code"] for w in chk_data["warnings"]}

        # 2. init-from-rtl alone on flat core exits 2 with [IOB-SCHEMA] and writes nothing
        flat_out = cdir / "flat_out.json"
        p_flat = _run_rta("budget", "init-from-rtl", "--rtl-fileset", str(fs_file), "--sdc", str(sdc_file), "--output", str(flat_out))
        assert p_flat.returncode == 2
        assert "[IOB-SCHEMA]" in p_flat.stderr
        assert not flat_out.exists()

        # 3. init-from-rtl with --seed + --sdc yields exact period_ns (never 10.0) and usable interfaces
        seed = cdir / "seed.json"
        seed.write_text(
            json.dumps({
                "chip": name,
                "blocks": {name: f"{name}.sdc", "pad_ring": f"{name}.sdc"},
                "interfaces": [{
                    "name": f"{name}_to_pad",
                    "driver_block": name,
                    "receiver_block": "pad_ring",
                    "clock": clk_port,
                    "scenarios": [{
                        "scenario": "functional_ss_slow", "mode": "functional", "corner": "ss_slow", "check": "setup",
                        "driver": {"port": "all_out", "output_delay_max_ns": round(period_ns * 0.2, 4)},
                        "receiver": {"port": "all_out", "input_delay_max_ns": round(period_ns * 0.2, 4)},
                        "setup_margin_ns": round(period_ns * 0.05, 4),
                    }],
                }],
            }),
            encoding="utf-8",
        )
        seeded_out = cdir / "seeded.json"
        p_ok = _run_rta("budget", "init-from-rtl", "--rtl-fileset", str(fs_file), "--seed", str(seed), "--output", str(seeded_out))
        assert p_ok.returncode == 0, f"{name}: {p_ok.stderr}"
        manifest = json.loads(seeded_out.read_text(encoding="utf-8"))
        assert manifest["clocks"][clk_port]["period_ns"] == period_ns
        assert manifest["interfaces"][0]["period_ns"] == period_ns
        assert len(manifest["interfaces"]) == 1

