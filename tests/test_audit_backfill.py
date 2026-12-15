"""Audit test backfill covering previously unasserted IOB-* diagnostics and SDC-*/CHG-* rules."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from checker import check_sdc
from constraint_diff import analyze_constraint_changes
from design_context import (
    DesignContext,
    parse_verilog,
    load_netlist_manifest,
    validate_design_references,
)
from mmc import check_sdc_multi
from rules_registry import get_rule
from rta.engine.budget.governance import (
    GovernanceError,
    set_budget_ownership,
    sign_approval_entry,
    verify_budget_governance,
)
from rta.engine.budget.io_budget import load_budget_manifest, validate_io_budgets
from rta.engine.budget.netlist_validation import validate_budget_against_netlist


def _write(tmp_path: Path, rel: str, content: str) -> Path:
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return p


class TestUntestedIobDiagnostics:
    """Literal assertions for IOB-004, IOB-CMP-001..007, and IOB-GOV-003/004/KEY."""

    def test_iob_004_receiver_sdc_drift(self, tmp_path: Path) -> None:
        _write(
            tmp_path,
            "drv.sdc",
            "create_clock -name clk -period 10.0 [get_ports clk]\n"
            "set_output_delay -max 2.0 -clock clk [get_ports tx]\n",
        )
        _write(
            tmp_path,
            "rcv.sdc",
            "create_clock -name clk -period 10.0 [get_ports clk]\n"
            "set_input_delay -max 4.5 -clock clk [get_ports rx]\n",
        )
        mpath = _write(
            tmp_path,
            "budget.json",
            json.dumps(
                {
                    "chip": "soc",
                    "blocks": {"u_drv": "drv.sdc", "u_rcv": "rcv.sdc"},
                    "interfaces": [
                        {
                            "name": "link",
                            "driver_block": "u_drv",
                            "receiver_block": "u_rcv",
                            "clock": "clk",
                            "period_ns": 10.0,
                            "scenarios": [
                                {
                                    "scenario": "functional_ss_slow",
                                    "mode": "functional",
                                    "corner": "ss_slow",
                                    "check": "setup",
                                    "driver": {"port": "tx", "output_delay_max_ns": 2.0},
                                    "receiver": {"port": "rx", "input_delay_max_ns": 3.0},
                                    "interconnect_delay_ns": 0.5,
                                    "setup_margin_ns": 0.5,
                                }
                            ],
                        }
                    ],
                }
            ),
        )
        report = validate_io_budgets(load_budget_manifest(str(mpath)))
        assert not report.passed
        assert any(f.code == "IOB-004" and f.port == "rx" for f in report.findings)

    def test_iob_cmp_001_through_007_manifest_vs_rtl_mismatches(self, tmp_path: Path) -> None:
        rtl = _write(
            tmp_path,
            "soc.v",
            "module blk_drv(input clk, output [3:0] tx, output [1:0] disconn_o);\nendmodule\n"
            "module blk_rcv(input clk, input [3:0] rx, input [1:0] disconn_i);\nendmodule\n"
            "module real_top(input clk, output [7:0] pad_bus, output dir_ok);\n"
            "  wire [3:0] w_bus;\n"
            "  wire [1:0] w_a, w_b;\n"
            "  blk_drv u_drv(.clk(clk), .tx(w_bus), .disconn_o(w_a));\n"
            "  blk_rcv u_rcv(.clk(clk), .rx(w_bus), .disconn_i(w_b));\n"
            "endmodule\n",
        )
        rtl_ctx = parse_verilog(rtl.read_text(encoding="utf-8"), top="real_top").context
        assert rtl_ctx is not None

        # Modeled Verilog intentionally introduces all 7 mismatch classes (IOB-CMP-001..007)
        man_v = _write(
            tmp_path,
            "modeled.v",
            "module blk_drv_wrong(input clk, output [3:0] tx, output [1:0] disconn_o);\nendmodule\n"
            "module blk_rcv(input clk, input [3:0] rx, input [1:0] disconn_i);\nendmodule\n"
            "module wrong_top(input clk, output [3:0] pad_bus, input dir_ok, output ghost_port);\n"
            "  wire [3:0] w_bus;\n"
            "  wire [1:0] w_shared;\n"
            "  blk_drv_wrong u_drv(.clk(clk), .tx(w_bus), .disconn_o(w_shared));\n"
            "  blk_rcv u_rcv(.clk(clk), .rx(w_bus), .disconn_i(w_shared));\n"
            "  blk_rcv u_missing(.clk(clk), .rx(w_bus), .disconn_i(w_shared));\n"
            "endmodule\n",
        )
        man_ctx = parse_verilog(man_v.read_text(encoding="utf-8"), top="wrong_top").context
        assert man_ctx is not None

        _write(
            tmp_path,
            "drv.sdc",
            "create_clock -name clk -period 10.0 [get_ports clk]\n"
            "set_output_delay -max 2.0 -clock clk [get_ports {tx[*] disconn_o[*]}]\n",
        )
        _write(
            tmp_path,
            "rcv.sdc",
            "create_clock -name clk -period 10.0 [get_ports clk]\n"
            "set_input_delay -max 2.0 -clock clk [get_ports {rx[*] disconn_i[*]}]\n",
        )
        bpath = _write(
            tmp_path,
            "budget.json",
            json.dumps(
                {
                    "chip": "soc",
                    "blocks": {"u_drv": "drv.sdc", "u_rcv": "rcv.sdc"},
                    "interfaces": [
                        {
                            "name": "good_bus",
                            "driver_block": "u_drv",
                            "receiver_block": "u_rcv",
                            "clock": "clk",
                            "period_ns": 10.0,
                            "scenarios": [
                                {
                                    "scenario": "functional_ss_slow",
                                    "mode": "functional",
                                    "corner": "ss_slow",
                                    "check": "setup",
                                    "driver": {"port": "tx[3:0]", "output_delay_max_ns": 2.0},
                                    "receiver": {"port": "rx[3:0]", "input_delay_max_ns": 2.0},
                                }
                            ],
                        },
                        {
                            "name": "disconn_if",
                            "driver_block": "u_drv",
                            "receiver_block": "u_rcv",
                            "clock": "clk",
                            "period_ns": 10.0,
                            "scenarios": [
                                {
                                    "scenario": "functional_ss_slow",
                                    "mode": "functional",
                                    "corner": "ss_slow",
                                    "check": "setup",
                                    "driver": {"port": "disconn_o[1:0]", "output_delay_max_ns": 2.0},
                                    "receiver": {"port": "disconn_i[1:0]", "input_delay_max_ns": 2.0},
                                }
                            ],
                        },
                    ],
                }
            ),
        )
        manifest = load_budget_manifest(str(bpath))

        report = validate_budget_against_netlist(
            manifest,
            rtl_ctx,
            block_instances={"u_drv": "u_drv", "u_rcv": "u_rcv"},
            compare_manifest_ctx=man_ctx,
        )
        codes = {f.code for f in report.findings}
        for expected in (
            "IOB-CMP-001",
            "IOB-CMP-002",
            "IOB-CMP-003",
            "IOB-CMP-004",
            "IOB-CMP-005",
            "IOB-CMP-006",
            "IOB-CMP-007",
        ):
            assert expected in codes, f"Missing {expected} in {sorted(codes)}"

    def test_iob_gov_003_004_and_key_errors(self, tmp_path: Path) -> None:
        _write(tmp_path, "blk.sdc", "create_clock -name clk -period 10.0 [get_ports clk]\n")
        mpath = _write(
            tmp_path,
            "gov_budget.json",
            json.dumps(
                {
                    "chip": "soc",
                    "blocks": {"drv": "blk.sdc", "rcv": "blk.sdc"},
                    "interfaces": [
                        {
                            "name": "if0",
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
                                    "driver": {"port": "a", "output_delay_max_ns": 1.0},
                                    "receiver": {"port": "b", "input_delay_max_ns": 1.0},
                                }
                            ],
                        }
                    ],
                }
            ),
        )
        # Initialize governance owner + required_approvers=["bob"], then attach stale approval
        set_budget_ownership(str(mpath), owner="alice", required_approvers=["bob"])
        data = json.loads(mpath.read_text(encoding="utf-8"))
        cur_hash = data["content_hash"]
        data["approval_status"] = "approved"
        data["approvals"] = [
            {
                "approver": "alice",  # not in required_approvers -> IOB-GOV-004
                "revision": data["revision"],
                "proposal_hash": "sha256:0000",  # too short -> IOB-GOV-003
                "content_hash": "sha256:stale_hash",  # mismatch -> IOB-GOV-003
                "timestamp": "2026-12-11T00:00:00Z",
            }
        ]
        mpath.write_text(json.dumps(data, indent=2), encoding="utf-8")

        res = verify_budget_governance(str(mpath), require_approvals=True)
        codes = {f["code"] for f in res["findings"]}
        assert res["exit_code"] == 1
        assert "IOB-GOV-003" in codes
        assert "IOB-GOV-004" in codes
        assert cur_hash != "sha256:stale_hash"

        # Invalid/missing key_config raises IOB-GOV-KEY
        with pytest.raises(GovernanceError, match=r"IOB-GOV-KEY"):
            verify_budget_governance(str(mpath), key_config=str(tmp_path / "missing_keys.json"))

        # Malformed signing key raises IOB-GOV-KEY
        bad_key = _write(tmp_path, "bad.key", "{not-a-valid-ed25519-key}")
        with pytest.raises(GovernanceError, match=r"IOB-GOV-KEY"):
            sign_approval_entry(
                data["approvals"][0],
                signing_key_path=str(bad_key),
            )


class TestUntriggeredSdcRules:
    """Real engine coverage for the SDC-* rules flagged as untriggered in fixture corpus."""

    def test_checker_syntax_derate_and_info_rules(self) -> None:
        sdc = (
            "# Setup constraints\n"
            "create_clock -name clk -period 10.0 [get_ports clk]\n"
            "set_input_delay -max 2.0 -clock clk [get_ports din]\n"
            "set_output_delay -max 2.0 -clock clk [get_ports dout]\n"
            "set_clock_groups -group {clk}\n"  # SDC-031
            "set_timing_derate -late -cell_delay 1.10\n"  # SDC-033 + SDC-041
            "set_timing_derate -early -net_delay 0.90\n"  # SDC-042 (triggers when also -early missing? keep separate below)
            "set_data_check -from [get_pins u1/D] -to [get_pins u2/D] 0.5\n"  # SDC-034
            "set_clock_gating_check -setup 0.2 [get_clocks clk]\n"  # SDC-124
            "set_voltage 0.9\n"  # SDC-125
            "set_operating_conditions -max WORST\n"  # SDC-131 (with second below)
            "set_operating_conditions -min BEST\n"
        )
        res = check_sdc(sdc)
        codes = {i.code for i in res.errors + res.warnings + res.info}
        for c in ("SDC-031", "SDC-034", "SDC-041", "SDC-042", "SDC-124", "SDC-125", "SDC-131"):
            assert c in codes, f"Missing {c} in {sorted(codes)}"

        # Late-only derate without -early -> SDC-033 + SDC-043
        sdc_late_only = (
            "create_clock -name clk -period 10.0 [get_ports clk]\n"
            "set_input_delay -max 2.0 -clock clk [get_ports din]\n"
            "set_output_delay -max 2.0 -clock clk [get_ports dout]\n"
            "set_timing_derate -late -net_delay 1.15\n"
        )
        res2 = check_sdc(sdc_late_only)
        codes2 = {i.code for i in res2.errors + res2.warnings + res2.info}
        assert "SDC-033" in codes2
        assert "SDC-043" in codes2

    def test_design_context_coverage_reset_and_interactions(self) -> None:
        rtl = (
            "module dff(input clk, input d, input rst_n, output reg q);\n"
            "  always @(posedge clk or negedge rst_n) q <= (!rst_n) ? 1'b0 : d;\n"
            "endmodule\n"
            "module sub_m(input a, output b);\n"
            "  assign b = a;\n"
            "endmodule\n"
            "module top(input clk, input rst_n, input din_unconstrained, output dout_unconstrained,\n"
            "           input [3:0] dbus, output [3:0] obus);\n"
            "  wire rst_sync;\n"
            "  sub_m u_sub(.a(din_unconstrained), .b(dout_unconstrained));\n"
            "  dff f1(.clk(clk), .d(din_unconstrained), .rst_n(rst_n), .q(rst_sync));\n"
            "  dff f2(.clk(clk), .d(rst_n), .rst_n(rst_n), .q(obus[0]));\n"
            "  dff f3(.clk(clk), .d(dbus[0]), .rst_n(rst_n), .q(obus[1]));\n"
            "endmodule\n"
        )
        ctx = parse_verilog(rtl, top="top").context
        assert ctx is not None

        # Trigger SDC-055/056/057/064/065/066
        sdc_cov = (
            "create_clock -name clk -period 10.0 [get_ports clk]\n"
            "set_input_delay -max 2.0 -clock clk [get_ports dbus[0]]\n"  # SDC-066 partial bus
            "set_output_delay -max 2.0 -clock clk [get_ports obus[0]]\n"
            "set_false_path -from [get_ports nonexistent_port]\n"  # SDC-055
            "set_false_path -from [get_ports nomatch_*]\n"  # SDC-056
            "set_false_path -through [get_pins u_missing_inst/p]\n"  # SDC-057
        )
        res_cov = check_sdc(sdc_cov, context=ctx)
        codes_cov = {i.code for i in res_cov.errors + res_cov.warnings + res_cov.info}
        for c in ("SDC-055", "SDC-056", "SDC-057", "SDC-064", "SDC-065", "SDC-066"):
            assert c in codes_cov, f"Missing {c} in {sorted(codes_cov)}"

        # Trigger SDC-151 cleanly on reset tree (only reset pins driven, no false path)
        rtl_151 = (
            "module dff(input clk, input d, input rst_n, output reg q);\n"
            "  always @(posedge clk or negedge rst_n) q <= (!rst_n) ? 1'b0 : d;\n"
            "endmodule\n"
            "module top(input clk, input rst_n, input d1, input d2, output q1, output q2);\n"
            "  dff f1(.clk(clk), .d(d1), .rst_n(rst_n), .q(q1));\n"
            "  dff f2(.clk(clk), .d(d2), .rst_n(rst_n), .q(q2));\n"
            "endmodule\n"
        )
        ctx_151 = parse_verilog(rtl_151, top="top").context
        assert ctx_151 is not None
        res_151 = check_sdc("create_clock -name clk -period 10.0 [get_ports clk]\n", context=ctx_151)
        assert "SDC-151" in {i.code for i in res_151.warnings}

        # Trigger SDC-067 (exact duplicate), SDC-068 (override), SDC-070 (exception overlap)
        sdc_ia = (
            "create_clock -name clk -period 10.0 [get_ports clk]\n"
            "set_input_delay -max 2.0 -clock clk [get_ports din_unconstrained]\n"
            "set_input_delay -max 2.0 -clock clk [get_ports din_unconstrained]\n"  # SDC-067
            "set_input_delay -max 3.0 -clock clk [get_ports dbus]\n"
            "set_input_delay -max 4.0 -clock clk [get_ports dbus]\n"  # SDC-068
            "set_multicycle_path 2 -setup -from [get_clocks clk] -to [get_clocks clk]\n"  # SDC-070
            "set_false_path -from [get_clocks clk] -to [get_clocks clk]\n"
        )
        res_ia = check_sdc(sdc_ia)
        codes_ia = {i.code for i in res_ia.issues + res_ia.info}
        for c in ("SDC-067", "SDC-068", "SDC-070"):
            assert c in codes_ia, f"Missing {c} in {sorted(codes_ia)}"

        # Explicit blanket false path on reset net -> SDC-152
        sdc_blanket = (
            "create_clock -name clk -period 10.0 [get_ports clk]\n"
            "set_false_path -from [all_inputs]\n"
        )
        res_blanket = check_sdc(sdc_blanket, context=ctx)
        assert "SDC-152" in {i.code for i in res_blanket.warnings}

        # Sync-stage input fed by reset net -> SDC-153
        res_153 = check_sdc("create_clock -name clk -period 10.0 [get_ports clk]\n", context=ctx)
        assert "SDC-153" in {i.code for i in res_153.warnings}

        # Name-heuristic SDC-059 when netlist lacks pin/flop evidence on data-named port
        rtl_minimal = "module m(input clk, input data_in, output data_out);\nendmodule\n"
        ctx_min = parse_verilog(rtl_minimal, top="m").context
        assert ctx_min is not None
        res_min = check_sdc("create_clock -name clk -period 10.0 [get_ports clk]\n", context=ctx_min)
        codes_min = {i.code for i in res_min.errors + res_min.warnings}
        assert "SDC-059" in codes_min

    def test_clock_relations_sdc_061_and_mmc_051_053(self) -> None:
        # SDC-061: generated clock and parent clock wrongly declared physically_exclusive
        sdc_cg = (
            "create_clock -name clk -period 10.0 [get_ports clk]\n"
            "create_generated_clock -name clk_div2 -source [get_ports clk] -divide_by 2 [get_pins u_div/Q]\n"
            "set_clock_groups -physically_exclusive -group {clk} -group {clk_div2}\n"
        )
        res_cg = check_sdc(sdc_cg)
        assert any(i.code == "SDC-061" for i in res_cg.warnings + res_cg.errors + res_cg.info)

        # SDC-051 and SDC-053 via check_sdc_multi across 2 corners
        worst = (
            "create_clock -name clk -period 10.0 [get_ports clk]\n"
            "set_input_delay -max 2.0 -clock clk [get_ports din]\n"
            "set_false_path -from [get_ports rst_n]\n"
        )
        best = (
            "create_clock -name clk -period 8.0 [get_ports clk]\n"
            "set_input_delay -max 2.0 -clock clk [get_ports din]\n"
        )
        merged = check_sdc_multi({"worst": worst, "best": best})
        codes_m = {i.code for i in merged.errors + merged.warnings + merged.info}
        assert "SDC-051" in codes_m
        assert "SDC-053" in codes_m


class TestUntriggeredChgDiffRules:
    """Semantic diff coverage for emittable audit-flagged CHG-* rules + registry/module metadata checks."""

    def test_semantic_diff_chg_rules(self) -> None:
        long_pad = "sig_with_very_long_hierarchical_identifier_padding_beyond_sixty"
        v1 = (
            "create_clock -name clk_main -period 10.0 [get_ports clk]\n"
            "create_generated_clock -name gclk -source [get_ports clk] -divide_by 2 [get_pins u/Q]\n"
            "set_clock_uncertainty -setup 0.2 [get_clocks clk_main]\n"
            "set_timing_derate -early -cell_delay 1.15\n"
            "set_timing_derate -late -cell_delay 0.85\n"
            "set_multicycle_path 2 -setup -from [get_ports m1] -to [get_ports m2]\n"
            "set_multicycle_path 2 -setup -from [get_ports x1] -to [get_ports x2]\n"
            "set_operating_conditions -analysis_type bc_wc -library typ_lib_0123456 -max WORST\n"
            f"set_max_delay -from [get_ports {long_pad}] -to [get_ports out_a] -val 4.0\n"
        )
        v2 = (
            "create_clock -name clk_renamed -period 10.0 [get_ports clk]\n"  # CHG-CK-004
            "create_generated_clock -name gclk -source [get_ports clk] -divide_by 4 [get_pins u/Q]\n"  # CHG-CK-005
            "set_clock_uncertainty -setup 0.4 [get_clocks clk_main]\n"  # CHG-CK-003
            "set_timing_derate -early -cell_delay 1.05\n"  # CHG-DR-001
            "set_timing_derate -late -cell_delay 0.95\n"  # CHG-DR-002
            "set_multicycle_path 3 -setup -from [get_ports x1] -to [get_ports x2]\n"  # CHG-MCP-003 (+ MCP-001 removed m1/m2)
            "set_operating_conditions -analysis_type bc_wc -library typ_lib_0123456 -max TYP\n"  # CHG-OC-001
            f"set_max_delay -from [get_ports {long_pad}] -to [get_ports out_a] -val 6.0\n"  # CHG-GEN-003
        )
        diff_res = analyze_constraint_changes(v1, v2)
        codes = {c.rule.rule_id for c in diff_res.changes}
        for expected in (
            "CHG-CK-003",
            "CHG-CK-004",
            "CHG-CK-005",
            "CHG-DR-001",
            "CHG-DR-002",
            "CHG-GEN-003",
            "CHG-MCP-001",
            "CHG-MCP-003",
            "CHG-OC-001",
        ):
            assert expected in codes, f"Missing {expected} in {sorted(codes)}"

    def test_false_path_pairing_emits_fp_002_wc_001_wc_002(self) -> None:
        v1 = (
            "set_false_path -from [get_ports p*] -to [get_pins u/D]\n"
            "set_false_path -from [get_ports *] -to [get_pins u/Q]\n"
            "set_false_path -from [get_ports a] -to [get_ports b]\n"
            "set_false_path -from [get_ports unrel_1] -to [get_ports unrel_2]\n"
        )
        v2 = (
            "set_false_path -from [get_ports *] -to [get_pins u/D]\n"  # CHG-WC-001 (broadened)
            "set_false_path -from [get_ports q*] -to [get_pins u/Q]\n"  # CHG-WC-002 (narrowed)
            "set_false_path -from [get_ports a] -to [get_ports b] -through [get_pins u/Z]\n"  # CHG-FP-002
            "set_false_path -from [get_ports unrel_3] -to [get_ports unrel_4]\n"  # stays CHG-FP-001 + CHG-FP-003
        )
        res = analyze_constraint_changes(v1, v2)
        codes = {c.rule.rule_id for c in res.changes}
        for expected in ("CHG-FP-002", "CHG-WC-001", "CHG-WC-002", "CHG-FP-001", "CHG-FP-003"):
            assert expected in codes, f"Missing {expected} in {sorted(codes)}"

    def test_sdc_058_emits_on_ambiguous_or_missing_top_module(self) -> None:
        multi = parse_verilog("module top_a(input clk); endmodule\nmodule top_b(input clk); endmodule\n")
        assert multi.context is None
        assert any("[SDC-058]" in e for e in multi.errors)

        missing = parse_verilog("module top_a(input clk); endmodule\n", top="nope")
        assert missing.context is None
        assert any("[SDC-058]" in e for e in missing.errors)

        findings = validate_design_references(
            "create_clock -name clk -period 10.0 [get_ports clk]\n",
            DesignContext(top_module=""),
        )
        assert any(f.code == "SDC-058" for f in findings)
