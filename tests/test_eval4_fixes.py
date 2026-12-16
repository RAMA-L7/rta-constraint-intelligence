"""Regression tests for fourth independent 2.0.3 re-check fixes (v2.0.4).

Every test asserts behavior for defects #1..#4 (must fail before fix, pass after).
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


def _write_aes_non_ansi_multi_module(work: Path) -> tuple[Path, Path]:
    """Create realistic aes_cipher_top style multi-module non-ANSI + param Verilog fixture."""
    (work / "aes_sbox.v").write_text(
        """
module aes_sbox (a, d);
input  [7:0] a;
output [7:0] d;
assign d = a;
endmodule
""",
        encoding="utf-8",
    )
    (work / "aes_cipher_top.v").write_text(
        """
module aes_cipher_top #(
    parameter integer DATA_W = 128
) (clk, rst, ld, done, key, text_in, text_out);
input                 clk, rst;
input                 ld;
output                done;
input  [DATA_W-1:0]   key;
input  [DATA_W-1:0]   text_in;
output [DATA_W-1:0]   text_out;

wire [7:0] s_out;
reg  [DATA_W-1:0] out_q;
reg  done_q;

aes_sbox u_sbox (.a(text_in[7:0]), .d(s_out));
assign done = done_q;
assign text_out = out_q;
endmodule
""",
        encoding="utf-8",
    )
    fs = work / "aes_fileset.json"
    fs.write_text(
        json.dumps(
            {
                "top_module": "aes_cipher_top",
                "root_dir": ".",
                "source_files": ["aes_sbox.v", "aes_cipher_top.v"],
            }
        ),
        encoding="utf-8",
    )
    sdc = work / "constraint.sdc"
    sdc.write_text(
        "create_clock -name clk -period 0.82 [get_ports clk]\n"
        "set_input_delay -max 0.16 -clock clk [get_ports ld]\n"
        "set_output_delay -max 0.16 -clock clk [get_ports done]\n",
        encoding="utf-8",
    )
    return fs, sdc


# ── P1 #1: --pad-block works on aes_cipher_top (non-ANSI + params + multi-mod) ─

def test_eval4_01_pad_block_works_on_aes_non_ansi_and_never_suggests_passed_flag(tmp_path: Path) -> None:
    fs, sdc = _write_aes_non_ansi_multi_module(tmp_path)
    out = tmp_path / "aes_budget.json"

    proc = _run_rta(
        "budget",
        "init-from-rtl",
        "--rtl-fileset",
        str(fs),
        "--pad-block",
        "--sdc",
        str(sdc),
        "-o",
        str(out),
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data.get("pad_block_mode") is True
    assert "pad_ring" in data["blocks"]
    assert data["clocks"]["clk"]["period_ns"] == 0.82
    assert len(data["interfaces"]) >= 1
    assert all(i["period_ns"] == 0.82 for i in data["interfaces"])

    # Edge: if --pad-block IS passed on a clock-only module with 0 data ports,
    # error must NOT suggest "or pass --pad-block".
    empty_sv = tmp_path / "clk_only.sv"
    empty_sv.write_text("module clk_only(input logic clk); endmodule\n", encoding="utf-8")
    empty_fs = tmp_path / "empty_fs.json"
    empty_fs.write_text(
        json.dumps({"top": "clk_only", "root_dir": ".", "source_files": ["clk_only.sv"]}),
        encoding="utf-8",
    )
    err_proc = _run_rta(
        "budget",
        "init-from-rtl",
        "--rtl-fileset",
        str(empty_fs),
        "--pad-block",
        "-o",
        str(tmp_path / "unused.json"),
    )
    assert err_proc.returncode == 2
    assert "pass --pad-block" not in err_proc.stderr


# ── P1 #2: Generated manifests do not fail CDC by default on real cores ──────

def test_eval4_02_generated_manifest_with_reset_exits_0_without_check_cdc_and_fails_with_check_cdc(tmp_path: Path) -> None:
    fs, sdc = _write_aes_non_ansi_multi_module(tmp_path)
    man = tmp_path / "aes_budget.json"
    p_init = _run_rta(
        "budget",
        "init-from-rtl",
        "--rtl-fileset",
        str(fs),
        "--pad-block",
        "--sdc",
        str(sdc),
        "-o",
        str(man),
    )
    assert p_init.returncode == 0, p_init.stderr
    m_data = json.loads(man.read_text(encoding="utf-8"))
    # Real reset port discovered, yet CDC validation stays opt-in (False) so default run exits 0
    assert any(r["name"] == "rst" for r in m_data.get("resets", []))
    assert m_data.get("cdc_validation") is False

    sdcs_dir = tmp_path / "sdcs"
    assert _run_rta("budget", "--manifest", str(man), "--generate-sdcs", str(sdcs_dir), "--per-scenario").returncode == 0

    # Without --check-cdc: exits 0 even though aes_cipher_top has rst + no scan port
    p_default = _run_rta("budget", "--manifest", str(sdcs_dir / "budget_manifest.json"))
    assert p_default.returncode == 0, f"{p_default.stdout}\n{p_default.stderr}"

    # With --check-cdc: still reports real CDC gaps (IOB-CDC-004 / IOB-CDC-005) and exits 1
    p_cdc = _run_rta("budget", "--manifest", str(sdcs_dir / "budget_manifest.json"), "--check-cdc")
    assert p_cdc.returncode == 1
    assert "IOB-CDC-005" in p_cdc.stdout or "IOB-CDC-004" in p_cdc.stdout


# ── P2 #3: Waived budget findings annotated cleanly in text & JSON summary ────

def test_eval4_03_waived_budget_findings_annotated_and_counted_once(tmp_path: Path) -> None:
    (tmp_path / "drv.sdc").write_text(
        "create_clock -name clk -period 10.0 [get_ports clk]\n"
        "set_output_delay -max 6.0 -clock clk [get_ports p_out]\n",
        encoding="utf-8",
    )
    (tmp_path / "rcv.sdc").write_text(
        "create_clock -name clk -period 10.0 [get_ports clk]\n"
        "set_input_delay -max 5.0 -clock clk [get_ports p_in]\n",
        encoding="utf-8",
    )
    man = tmp_path / "budget.json"
    man.write_text(
        json.dumps(
            {
                "chip": "demo",
                "blocks": {"drv": "drv.sdc", "rcv": "rcv.sdc"},
                "interfaces": [
                    {
                        "name": "drv_to_rcv",
                        "driver_block": "drv",
                        "receiver_block": "rcv",
                        "clock": "clk",
                        "period_ns": 10.0,
                        "scenarios": [
                            {
                                "scenario": "functional_ss_slow",
                                "mode": "functional",
                                "corner": "ss_slow",
                                "check": "setup",
                                "driver": {"port": "p_out", "output_delay_max_ns": 6.0},
                                "receiver": {"port": "p_in", "input_delay_max_ns": 5.0},
                                "setup_margin_ns": 0.5,
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    p_base = _run_rta("budget", "--manifest", str(man), "--format", "json")
    assert p_base.returncode == 1
    finding = json.loads(p_base.stdout)["findings"][0]

    waivers = tmp_path / "waivers.json"
    waivers.write_text(
        json.dumps(
            {
                "waivers": [
                    {
                        "id": finding["id"],
                        "rule_id": finding["code"],
                        "reason": "Evaluated in signoff STA",
                        "author": "sta-lead",
                        "expires_on": "2099-12-31",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    p_json = _run_rta("budget", "--manifest", str(man), "--waivers", str(waivers), "--format", "json")
    assert p_json.returncode == 0
    jdoc = json.loads(p_json.stdout)
    assert jdoc["summary"]["active_errors"] == 0
    assert jdoc["summary"]["waived"] == 1
    assert jdoc["summary"]["violations"] == 0
    assert jdoc["summary"]["total_findings"] == 1
    assert jdoc["findings"][0]["waived"] is True
    assert "signoff STA" in jdoc["findings"][0]["waiver_reason"]

    p_text = _run_rta("budget", "--manifest", str(man), "--waivers", str(waivers), "--format", "text")
    assert p_text.returncode == 0
    assert "1 waived (1 total)" in p_text.stdout
    assert "[WAIVED]" in p_text.stdout
    assert "Evaluated in signoff STA" in p_text.stdout


# ── P2 #4: Mismatched waiver rule_id vs id prefix is rejected loudly ─────────

def test_eval4_04_waiver_mismatched_rule_id_prefix_is_reported(tmp_path: Path) -> None:
    (tmp_path / "drv.sdc").write_text(
        "create_clock -name clk -period 10.0 [get_ports clk]\n"
        "set_output_delay -max 4.0 -clock clk [get_ports p_out]\n",
        encoding="utf-8",
    )
    (tmp_path / "rcv.sdc").write_text(
        "create_clock -name clk -period 10.0 [get_ports clk]\n"
        "set_input_delay -max 2.0 -clock clk [get_ports p_in]\n",
        encoding="utf-8",
    )
    man = tmp_path / "budget.json"
    man.write_text(
        json.dumps(
            {
                "chip": "demo",
                "blocks": {"drv": "drv.sdc", "rcv": "rcv.sdc"},
                "interfaces": [
                    {
                        "name": "drv_to_rcv",
                        "driver_block": "drv",
                        "receiver_block": "rcv",
                        "clock": "clk",
                        "period_ns": 10.0,
                        "scenarios": [
                            {
                                "scenario": "functional_ss_slow",
                                "mode": "functional",
                                "corner": "ss_slow",
                                "check": "setup",
                                "driver": {"port": "p_out", "output_delay_max_ns": 2.0},
                                "receiver": {"port": "p_in", "input_delay_max_ns": 2.0},
                                "setup_margin_ns": 0.5,
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    p_base = _run_rta("budget", "--manifest", str(man), "--format", "json")
    fid = json.loads(p_base.stdout)["findings"][0]["id"]
    assert fid.startswith("IOB-003:")

    bad_waivers = tmp_path / "bad_waivers.json"
    bad_waivers.write_text(
        json.dumps(
            {
                "waivers": [
                    {
                        "id": fid,
                        "rule_id": "IOB-001",
                        "reason": "Wrong rule_id copy-paste",
                        "author": "sta-lead",
                        "expires_on": "2099-12-31",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    p_bad = _run_rta("budget", "--manifest", str(man), "--waivers", str(bad_waivers))
    assert p_bad.returncode == 2
    assert "IOB-001" in p_bad.stderr
    assert "IOB-003" in p_bad.stderr


def test_eval4_05_four_core_pad_block_matrix_and_opt_in_cdc(tmp_path: Path) -> None:
    cores = [
        ("gcd", 0.25, "clk", "reset_n"),
        ("aes_cipher_top", 0.82, "clk", "rst"),
        ("picorv32", 0.90, "clk", "resetn"),
        ("sattva_sram", 950.0, "clk_i", "rst_ni"),
    ]
    for cname, period, cport, rport in cores:
        cdir = tmp_path / cname
        cdir.mkdir()
        if cname == "aes_cipher_top":
            fs, sdc = _write_aes_non_ansi_multi_module(cdir)
        else:
            (cdir / f"{cname}.sv").write_text(
                f"module {cname}(input logic {cport}, input logic {rport}, input logic req_i, output logic ack_o);\n"
                f"  assign ack_o = req_i;\n"
                f"endmodule\n",
                encoding="utf-8",
            )
            fs = cdir / "fs.json"
            fs.write_text(json.dumps({"top": cname, "root_dir": ".", "source_files": [f"{cname}.sv"]}), encoding="utf-8")
            sdc = cdir / f"{cname}.sdc"
            sdc.write_text(
                f"create_clock -name {cport} -period {period} [get_ports {cport}]\n"
                f"set_input_delay -max {period*0.2} -clock {cport} [get_ports req_i]\n"
                f"set_output_delay -max {period*0.2} -clock {cport} [get_ports ack_o]\n",
                encoding="utf-8",
            )
        man = cdir / "pad_manifest.json"
        p_init = _run_rta(
            "budget", "init-from-rtl", "--rtl-fileset", str(fs), "--pad-block", "--sdc", str(sdc), "-o", str(man)
        )
        assert p_init.returncode == 0, f"{cname}: {p_init.stderr}"
        mdoc = json.loads(man.read_text(encoding="utf-8"))
        assert any(abs(c["period_ns"] - period) < 1e-6 for c in mdoc["clocks"].values()), mdoc["clocks"]

        sdcs_out = cdir / "sdcs"
        assert _run_rta("budget", "--manifest", str(man), "--generate-sdcs", str(sdcs_out), "--per-scenario").returncode == 0
        # Default run exits 0 (CDC opt-in); --check-cdc still reports missing scan/reset isolation (exit 1)
        p_run = _run_rta("budget", "--manifest", str(sdcs_out / "budget_manifest.json"))
        assert p_run.returncode == 0, f"{cname}: {p_run.stdout}\n{p_run.stderr}"
        p_cdc = _run_rta("budget", "--manifest", str(sdcs_out / "budget_manifest.json"), "--check-cdc")
        assert p_cdc.returncode == 1, f"{cname}: expected CDC failure under --check-cdc"
