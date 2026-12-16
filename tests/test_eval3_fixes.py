"""Regression tests for third blind evaluation fixes (v2.0.3).

Every test asserts behavior for one of the 11 evaluation defects (#1..#11).
"""

from __future__ import annotations

import csv
import io
import json
import subprocess
import sys
from pathlib import Path

try:
    import tomllib
except ImportError:  # pragma: no cover
    import tomli as tomllib  # type: ignore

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


# ── P0 #1: Clock period precedence (--clock-period > --sdc > seed > default) ─

def test_eval3_01_clock_period_precedence_and_conflict_warning(tmp_path: Path) -> None:
    (tmp_path / "hier.sv").write_text(
        """
module top_p (input logic clk, input logic d_i, output logic q_o);
  logic mid;
  b1 u_1 (.clk(clk), .d(d_i), .o(mid));
  b2 u_2 (.clk(clk), .i(mid), .q(q_o));
endmodule
module b1 (input logic clk, input logic d, output logic o); assign o = d; endmodule
module b2 (input logic clk, input logic i, output logic q); assign q = i; endmodule
""",
        encoding="utf-8",
    )
    (tmp_path / "fs.json").write_text(
        json.dumps({"top": "top_p", "root_dir": ".", "source_files": ["hier.sv"]}),
        encoding="utf-8",
    )
    (tmp_path / "seed_blk.sdc").write_text(
        "create_clock -name clk -period 10.0 [get_ports clk]\n",
        encoding="utf-8",
    )
    seed = tmp_path / "seed.json"
    seed.write_text(
        json.dumps(
            {
                "chip": "top_p",
                "blocks": {"b1": "seed_blk.sdc", "b2": "seed_blk.sdc"},
                "clocks": {"clk": {"period_ns": 10.0, "port": "clk"}},
                "interfaces": [
                    {
                        "name": "b1_to_b2",
                        "driver_block": "b1",
                        "receiver_block": "b2",
                        "clock": "clk",
                        "period_ns": 10.0,
                        "scenarios": [
                            {
                                "scenario": "functional_ss_slow",
                                "mode": "functional",
                                "corner": "ss_slow",
                                "check": "setup",
                                "driver": {"port": "o", "output_delay_max_ns": 0.1},
                                "receiver": {"port": "i", "input_delay_max_ns": 0.1},
                                "setup_margin_ns": 0.02,
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    explicit_sdc = tmp_path / "override.sdc"
    explicit_sdc.write_text(
        "set clk_period 0.25\n"
        "create_clock -name clk -period $clk_period [get_ports clk]\n",
        encoding="utf-8",
    )
    out = tmp_path / "out.json"
    proc = _run_rta(
        "budget",
        "init-from-rtl",
        "--rtl-fileset",
        str(tmp_path / "fs.json"),
        "--seed",
        str(seed),
        "--sdc",
        str(explicit_sdc),
        "--output",
        str(out),
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["clocks"]["clk"]["period_ns"] == 0.25
    assert data["clocks"]["clk"]["period_source"] == "sdc"
    assert data["interfaces"][0]["period_ns"] == 0.25
    assert "conflict" in proc.stderr.lower() or "conflict" in " ".join(data.get("warnings", [])).lower()

    # --clock-period beats --sdc
    out_cli = tmp_path / "out_cli.json"
    proc_cli = _run_rta(
        "budget",
        "init-from-rtl",
        "--rtl-fileset",
        str(tmp_path / "fs.json"),
        "--seed",
        str(seed),
        "--sdc",
        str(explicit_sdc),
        "--clock-period",
        "clk=0.5",
        "--output",
        str(out_cli),
    )
    assert proc_cli.returncode == 0, proc_cli.stderr
    data_cli = json.loads(out_cli.read_text(encoding="utf-8"))
    assert data_cli["clocks"]["clk"]["period_ns"] == 0.5
    assert data_cli["clocks"]["clk"]["period_source"] == "cli"


# ── P0 #2: Budget on-ramp template + opt-in --pad-block ─────────────────────

def test_eval3_02_flat_seed_template_and_opt_in_pad_block(tmp_path: Path) -> None:
    (tmp_path / "gcd.sv").write_text(
        "module gcd(input logic clk, input logic req_val, output logic resp_val); assign resp_val = req_val; endmodule\n",
        encoding="utf-8",
    )
    fs = tmp_path / "fs.json"
    fs.write_text(json.dumps({"top": "gcd", "root_dir": ".", "source_files": ["gcd.sv"]}), encoding="utf-8")
    sdc = tmp_path / "gcd.sdc"
    sdc.write_text(
        "create_clock -name clk -period 0.25 [get_ports clk]\n"
        "set_input_delay -max 0.05 -clock clk [get_ports req_val]\n"
        "set_output_delay -max 0.05 -clock clk [get_ports resp_val]\n",
        encoding="utf-8",
    )

    # Without --seed or --pad-block: still exits 2 and points to bundled template path
    flat_err = _run_rta("budget", "init-from-rtl", "--rtl-fileset", str(fs), "--sdc", str(sdc), "-o", str(tmp_path / "none.json"))
    assert flat_err.returncode == 2
    assert "flat_seed_template.json" in flat_err.stderr
    assert "--pad-block" in flat_err.stderr
    assert not (tmp_path / "none.json").exists()

    # Shipped flat_seed_template.json exists and drives runnable downstream manifest
    tmpl = ROOT / "rta" / "examples" / "budget_demo" / "flat_seed_template.json"
    assert tmpl.is_file()
    seeded_out = tmp_path / "seeded.json"
    p_tmpl = _run_rta(
        "budget",
        "init-from-rtl",
        "--rtl-fileset",
        str(fs),
        "--seed",
        str(tmpl),
        "--sdc",
        str(sdc),
        "-o",
        str(seeded_out),
    )
    assert p_tmpl.returncode == 0, p_tmpl.stderr
    s_data = json.loads(seeded_out.read_text(encoding="utf-8"))
    assert len(s_data["interfaces"]) >= 1
    assert s_data["clocks"]["clk"]["period_ns"] == 0.25

    # Opt-in --pad-block generates clearly labeled pad_ring interfaces & closes downstream
    pad_out = tmp_path / "pad_budget.json"
    p_pad = _run_rta(
        "budget",
        "init-from-rtl",
        "--rtl-fileset",
        str(fs),
        "--sdc",
        str(sdc),
        "--pad-block",
        "-o",
        str(pad_out),
    )
    assert p_pad.returncode == 0, p_pad.stderr
    p_data = json.loads(pad_out.read_text(encoding="utf-8"))
    assert p_data.get("pad_block_mode") is True
    assert "pad_ring" in p_data["blocks"]
    assert len(p_data["interfaces"]) >= 1
    assert all(i["period_ns"] == 0.25 for i in p_data["interfaces"])
    # Synthesizing SDCs + running rta budget works cleanly (exit 0)
    sdcs_dir = tmp_path / "pad_sdcs"
    assert _run_rta("budget", "--manifest", str(pad_out), "--generate-sdcs", str(sdcs_dir), "--per-scenario").returncode == 0
    assert _run_rta("budget", "--manifest", str(sdcs_dir / "budget_manifest.json"), "--require-scenarios", "standard").returncode == 0


# ── P1 #3: Command parity on unbraced Tcl [expr $a * $b] ────────────────────

def test_eval3_03_unbraced_tcl_expr_parity_across_check_convert_diff(tmp_path: Path) -> None:
    sdc = tmp_path / "sattva.sdc"
    sdc.write_text(
        "set clk_period 950.0\n"
        "set clk_io_pct 0.2\n"
        "create_clock -name clk -period $clk_period [get_ports clk]\n"
        "set_input_delay -max [expr $clk_period * $clk_io_pct] -clock clk [get_ports din]\n"
        "set_output_delay -max [expr $clk_period * $clk_io_pct] -clock clk [get_ports dout]\n",
        encoding="utf-8",
    )
    sdc2 = tmp_path / "sattva_v2.sdc"
    sdc2.write_text(
        "set clk_period 900.0\n"
        "set clk_io_pct 0.2\n"
        "create_clock -name clk -period $clk_period [get_ports clk]\n"
        "set_input_delay -max [expr $clk_period * $clk_io_pct] -clock clk [get_ports din]\n"
        "set_output_delay -max [expr $clk_period * $clk_io_pct] -clock clk [get_ports dout]\n",
        encoding="utf-8",
    )
    p_chk = _run_rta("check", str(sdc), "--json")
    p_conv = _run_rta("convert", str(sdc), "--json")
    p_diff = _run_rta("diff", str(sdc), str(sdc2), "--json")

    assert p_chk.returncode == 0, p_chk.stderr
    assert p_conv.returncode == 0, p_conv.stderr
    assert p_diff.returncode == 0, p_diff.stderr
    conv_json = json.loads(p_conv.stdout)
    assert conv_json["clocks"][0]["period"] == 950.0
    assert conv_json["input_delays"][0]["value"] == 190.0


# ── P1 #4: Budget waiver IDs in text, JSON, CSV matching SARIF + --waivers ──

def test_eval3_04_budget_waiver_ids_across_formats_and_suppression(tmp_path: Path) -> None:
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

    p_sarif = _run_rta("budget", "--manifest", str(man), "--format", "sarif")
    p_json = _run_rta("budget", "--manifest", str(man), "--format", "json")
    p_text = _run_rta("budget", "--manifest", str(man), "--format", "text")
    p_csv = _run_rta("budget", "--manifest", str(man), "--format", "csv")

    assert p_sarif.returncode == 1
    sarif_id = json.loads(p_sarif.stdout)["runs"][0]["results"][0]["fingerprints"]["rta/budgetFindingId/v1"]
    j_doc = json.loads(p_json.stdout)
    json_id = j_doc["findings"][0]["id"]
    rule_id = j_doc["findings"][0]["code"]
    assert json_id == sarif_id
    assert json_id in p_text.stdout
    rows = list(csv.DictReader(io.StringIO(p_csv.stdout)))
    assert "finding_ids" in rows[0]
    assert json_id in rows[0]["finding_ids"]

    waivers = tmp_path / "waivers.json"
    waivers.write_text(
        json.dumps(
            {
                "waivers": [
                    {
                        "id": json_id,
                        "rule_id": rule_id,
                        "reason": "Evaluated and temporarily accepted",
                        "author": "soc-lead",
                        "expires_on": "2099-12-31",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    p_waived = _run_rta("budget", "--manifest", str(man), "--waivers", str(waivers), "--format", "json")
    assert p_waived.returncode == 0
    w_doc = json.loads(p_waived.stdout)
    assert w_doc["passed"] is True
    assert w_doc["waivers"]["active_count"] == 1


# ── P1 #5: --netlist-manifest strict validation in check & budget ───────────

def test_eval3_05_netlist_manifest_validation_rejects_non_design_context(tmp_path: Path) -> None:
    sdc = tmp_path / "b.sdc"
    sdc.write_text(
        "create_clock -name clk -period 10.0 [get_ports clk]\n"
        "set_input_delay -max 1.0 -clock clk [get_ports in_a]\n"
        "set_output_delay -max 1.0 -clock clk [get_ports out_b]\n",
        encoding="utf-8",
    )
    bad_nm = tmp_path / "not_a_design_context.json"
    bad_nm.write_text(
        json.dumps({"top": "wrong_schema", "source_files": ["a.sv"]}),
        encoding="utf-8",
    )

    chk = _run_rta("check", str(sdc), "--netlist-manifest", str(bad_nm))
    assert chk.returncode == 2
    assert "top_module" in chk.stderr

    demo_dir = ROOT / "rta" / "examples" / "budget_demo"
    bud = _run_rta(
        "budget",
        "--manifest",
        str(demo_dir / "io_budget.json"),
        "--netlist-manifest",
        str(bad_nm),
    )
    assert bud.returncode == 2
    assert "top_module" in bud.stderr


# ── P1 #6: STA import + update-from-sta round-trip + shipped OpenSTA sample ─

def test_eval3_06_sta_sample_roundtrip_and_docs(tmp_path: Path) -> None:
    sample_rpt = ROOT / "rta" / "examples" / "budget_demo" / "sample_opensta.rpt"
    assert sample_rpt.is_file()
    demo_man = ROOT / "rta" / "examples" / "budget_demo" / "io_budget.json"

    fb_out = tmp_path / "sta_feedback.json"
    p_imp = _run_rta(
        "budget",
        "import-sta",
        "--manifest",
        str(demo_man),
        "--sta-report",
        str(sample_rpt),
        "--strict",
        "-o",
        str(fb_out),
    )
    assert p_imp.returncode == 0, p_imp.stderr
    fb_doc = json.loads(fb_out.read_text(encoding="utf-8"))
    assert "records" in fb_doc and len(fb_doc["records"]) >= 1

    prop_out = tmp_path / "proposed.json"
    p_upd = _run_rta(
        "budget",
        "update-from-sta",
        "--manifest",
        str(demo_man),
        "--feedback",
        str(fb_out),
        "--format",
        "json",
        "-o",
        str(prop_out),
    )
    assert p_upd.returncode == 0, p_upd.stderr
    prop_doc = json.loads(prop_out.read_text(encoding="utf-8"))
    assert "records" in prop_doc or "proposals" in prop_doc or "interfaces" in prop_doc

    # Verify schema docs explicitly mention {"records": [...]}
    schema_doc = (ROOT / "docs" / "reference" / "json-schema.md").read_text(encoding="utf-8")
    assert '"records"' in schema_doc


# ── P2 #7: Exclude __pycache__ and *.pyc from packaged wheel data ──────────

def test_eval3_07_pyproject_excludes_pycache_and_pyc() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    excl = data.get("tool", {}).get("setuptools", {}).get("exclude-package-data", {})
    all_excl = excl.get("*", [])
    assert any("*.pyc" in pat for pat in all_excl)
    assert any("__pycache__" in pat for pat in all_excl)


# ── P2 #8: Bundled demo passes --check-cdc cleanly ─────────────────────────

def test_eval3_08_bundled_demo_passes_check_cdc() -> None:
    demo = ROOT / "rta" / "examples" / "budget_demo"
    proc = _run_rta(
        "budget",
        "--manifest",
        str(demo / "io_budget.json"),
        "--rtl-fileset",
        str(demo / "rtl_fileset.json"),
        "--require-scenarios",
        "standard",
        "--check-cdc",
        "--format",
        "json",
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    doc = json.loads(proc.stdout)
    assert doc["passed"] is True
    assert doc["cdc_validation"]["passed"] is True
    codes = {f["code"] for f in doc["cdc_validation"].get("findings", [])}
    assert "IOB-CDC-004" not in codes
    assert "IOB-CDC-005" not in codes


# ── P2 #9: Sub-action specific help on `rta budget init-from-rtl --help` ───

def test_eval3_09_budget_subaction_help_shows_action_flags() -> None:
    p_init = _run_rta("budget", "init-from-rtl", "--help")
    assert p_init.returncode == 0
    assert "--rtl-fileset" in p_init.stdout
    assert "--sdc" in p_init.stdout
    assert "--clock-period" in p_init.stdout
    assert "--seed" in p_init.stdout
    assert "--pad-block" in p_init.stdout

    p_imp = _run_rta("budget", "import-sta", "--help")
    assert p_imp.returncode == 0
    assert "--manifest" in p_imp.stdout
    assert "required" in p_imp.stdout.lower()


# ── P2 #10: rta generate driving_cell options analyzed (no SCOPE-PARTIAL) ────

def test_eval3_10_generate_does_not_trigger_partial_ignored_driving_cell(tmp_path: Path) -> None:
    sdc = tmp_path / "gen.sdc"
    assert _run_rta("generate", "--design", "TOP", "--clock", "clk=10.0:clk", "-o", str(sdc)).returncode == 0
    chk = _run_rta("check", str(sdc), "--json")
    assert chk.returncode == 0
    scope = json.loads(chk.stdout)["analysis_scope"]
    assert scope["partially_analyzed"] == 0, scope
    dc_entries = [c for c in scope.get("constructs", []) if c["command"] == "set_driving_cell"]
    assert dc_entries and dc_entries[0]["ignored_options"] == []


# ── P2 #11: Generated SDCs use ASCII-only comment separators ───────────────

def test_eval3_11_generated_sdcs_use_ascii_comment_separators(tmp_path: Path) -> None:
    from rta.tools.generate.generator import SDCParams, generate_sdc
    from rta.engine.budget.io_budget import generate_budget_sdcs, load_budget_manifest

    txt = generate_sdc(SDCParams(design_name="DEMO"))
    for line in txt.splitlines():
        if line.lstrip().startswith("#"):
            assert "\u2500" not in line, f"Box-drawing char in comment: {line!r}"
            assert "\u2014" not in line, f"Em-dash char in comment: {line!r}"

    manifest = load_budget_manifest(ROOT / "rta" / "examples" / "budget_demo" / "io_budget.json")
    out = tmp_path / "sdcs"
    written = generate_budget_sdcs(manifest, out, per_scenario=True)
    for k, p in written.items():
        if str(p).endswith(".sdc"):
            for line in Path(p).read_text(encoding="utf-8").splitlines():
                if line.lstrip().startswith("#"):
                    assert "\u2500" not in line
                    assert "\u2014" not in line
