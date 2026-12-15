"""Tests for the safe tkinter.Tcl SDC preprocessor and support_boundary integration."""

import builtins
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from checker import check_sdc
from finding_identity import identity_from_commands
from readiness_diff import build_snapshot
from sdc_preprocess import (
    LogicalCommand,
    collect_diagnostics,
    expand_tcl_sdc,
    preprocess_sdc,
)
from support_boundary import analyze_scope


def _probe_tcl() -> bool:
    """Return True if tkinter.Tcl() initializes and evaluates Tcl cleanly."""
    try:
        import tkinter
        return tkinter.Tcl().eval("expr {1 + 1}") == "2"
    except Exception:
        return False


_TCL_OK = _probe_tcl()
requires_tcl = pytest.mark.skipif(
    not _TCL_OK,
    reason="Tcl interpreter unavailable on this runner",
)


class TestSetAndExprMath:
    @requires_tcl
    def test_set_and_braced_expr_expansion(self):
        sdc = (
            "set sdc_version 2.2\n"
            "set base_period 10.0\n"
            "set half_period [expr {$base_period / 2.0}]\n"
            "create_clock -name sys_clk -period $half_period [get_ports sys_clk]\n"
            "set_input_delay -clock sys_clk -max [expr {$half_period * 0.4}] [get_ports data_in]\n"
        )
        cmds = expand_tcl_sdc(sdc)
        texts = [c.text for c in cmds]
        assert "set sdc_version 2.2" in texts
        assert "create_clock -name sys_clk -period 5.0 [get_ports sys_clk]" in texts
        assert "set_input_delay -clock sys_clk -max 2.0 [get_ports data_in]" in texts
        assert collect_diagnostics(cmds) == []

    @requires_tcl
    def test_preprocess_sdc_auto_triggers_on_braced_expr(self):
        sdc = (
            "set p 8.0\n"
            "create_clock -name clk -period [expr {$p / 2.0}] [get_ports clk]\n"
        )
        cmds = preprocess_sdc(sdc)
        assert any(
            c.text == "create_clock -name clk -period 4.0 [get_ports clk]"
            for c in cmds
        )
        assert collect_diagnostics(cmds) == []

    def test_preprocess_sdc_tcl_eval_false_disables_control_flow_expansion(self):
        sdc = (
            "foreach c {c1 c2} {\n"
            "    create_clock -name $c -period 10.0 [get_ports $c]\n"
            "}\n"
        )
        cmds = preprocess_sdc(sdc, tcl_eval=False)
        assert len(cmds) == 1
        assert cmds[0].text.startswith("foreach")


class TestForeachAndIfBranching:
    @requires_tcl
    def test_foreach_clock_and_port_loops(self):
        sdc = (
            "set clks {clk_a clk_b}\n"
            "set idx 0\n"
            "foreach c $clks {\n"
            "    set p [expr {10.0 + $idx * 2.0}]\n"
            "    create_clock -name $c -period $p [get_ports $c]\n"
            "    incr idx\n"
            "}\n"
            "foreach p {din_0 din_1} {\n"
            "    set_input_delay -clock clk_a -max 1.5 [get_ports $p]\n"
            "}\n"
        )
        cmds = preprocess_sdc(sdc)
        texts = [c.text for c in cmds]
        assert texts == [
            "create_clock -name clk_a -period 10.0 [get_ports clk_a]",
            "create_clock -name clk_b -period 12.0 [get_ports clk_b]",
            "set_input_delay -clock clk_a -max 1.5 [get_ports din_0]",
            "set_input_delay -clock clk_a -max 1.5 [get_ports din_1]",
        ]
        assert collect_diagnostics(cmds) == []

    @requires_tcl
    def test_if_else_mode_branching(self):
        template = (
            "set mode {mode}\n"
            "if {{$mode eq \"func\"}} {{\n"
            "    create_clock -name sys_clk -period 5.0 [get_ports clk]\n"
            "    set_case_analysis 0 [get_ports scan_en]\n"
            "}} else {{\n"
            "    create_clock -name scan_clk -period 20.0 [get_ports tck]\n"
            "    set_case_analysis 1 [get_ports scan_en]\n"
            "}}\n"
        )
        func_cmds = preprocess_sdc(template.format(mode="func"))
        assert [c.text for c in func_cmds] == [
            "create_clock -name sys_clk -period 5.0 [get_ports clk]",
            "set_case_analysis 0 [get_ports scan_en]",
        ]

        scan_cmds = preprocess_sdc(template.format(mode="scan"))
        assert [c.text for c in scan_cmds] == [
            "create_clock -name scan_clk -period 20.0 [get_ports tck]",
            "set_case_analysis 1 [get_ports scan_en]",
        ]

    @requires_tcl
    def test_query_stubs_and_multiword_args_preserved(self):
        sdc = (
            "foreach grp {{clk_a clk_b}} {\n"
            "    set_clock_groups -asynchronous -group [get_clocks $grp] -group [get_clocks clk_c]\n"
            "}\n"
            "if {1} {\n"
            "    set_false_path -from [all_inputs] -to [get_pins u_core/u_reg/D]\n"
            "    set_multicycle_path 2 -setup -from [get_cells u_core/*] -to [all_registers]\n"
            "    set_output_delay -clock clk_a -max 1.0 [all_outputs]\n"
            "    set_max_delay 3.0 -from [get_nets net_a] -to [get_ports out_b]\n"
            "}\n"
        )
        cmds = preprocess_sdc(sdc)
        texts = [c.text for c in cmds]
        assert texts[0] == (
            "set_clock_groups -asynchronous -group [get_clocks {clk_a clk_b}] "
            "-group [get_clocks clk_c]"
        )
        assert texts[1] == "set_false_path -from [all_inputs] -to [get_pins u_core/u_reg/D]"
        assert texts[2] == "set_multicycle_path 2 -setup -from [get_cells u_core/*] -to [all_registers]"
        assert texts[3] == "set_output_delay -clock clk_a -max 1.0 [all_outputs]"
        assert texts[4] == "set_max_delay 3.0 -from [get_nets net_a] -to [get_ports out_b]"

    def test_comment_with_control_word_does_not_trigger_tcl_eval(self):
        sdc = (
            "# foreach note: if we add more clocks later\n"
            "create_clock -name if_clk -period 10.0 [get_ports if_clk]\n"
        )
        cmds = preprocess_sdc(sdc)
        assert len(cmds) == 1
        assert cmds[0].text == "create_clock -name if_clk -period 10.0 [get_ports if_clk]"
        assert cmds[0].start_line == 2


class TestLineNumbersAndFindingIdentity:
    @requires_tcl
    def test_physical_line_numbers_preserved_across_loops_branches_and_continuations(self):
        sdc = (
            "# line 1 comment\n"
            "set p 10.0\n"
            "foreach c {c1 c2} {\n"
            "    create_clock -name $c \\\n"
            "        -period $p \\\n"
            "        [get_ports $c]\n"
            "}\n"
            "if {1} {\n"
            "    set_false_path -from [get_ports a] -to [get_ports b]\n"
            "}\n"
            "proc add_in {port dly} {\n"
            "    set_input_delay -clock c1 -max $dly [get_ports $port]\n"
            "}\n"
            "add_in din 2.0\n"
        )
        cmds = preprocess_sdc(sdc)
        assert len(cmds) == 4
        assert (cmds[0].start_line, cmds[0].end_line) == (4, 6)
        assert (cmds[1].start_line, cmds[1].end_line) == (4, 6)
        assert (cmds[2].start_line, cmds[2].end_line) == (9, 9)
        assert (cmds[3].start_line, cmds[3].end_line) == (14, 14)

    @requires_tcl
    def test_finding_identity_and_raw_comment_paths_intact(self):
        sdc = (
            "# corner: ss_0p81v_125c\n"
            "set sdc_version 2.2\n"
            "set mode func\n"
            "if {$mode eq \"func\"} {\n"
            "    create_clock -name clk_a -period 10.0 [get_ports clk_a]\n"
            "}\n"
            "foreach p {d0 d1} {\n"
            "    set_input_delay -clock clk_a -max 2.0 [get_ports $p]\n"
            "}\n"
            "set_output_delay -clock clk_a -max 2.0 [get_ports q0]\n"
        )
        result = check_sdc(sdc)
        # Raw-text corner comment (SDC-130) must remain intact
        assert not any(i.code == "SDC-130" for i in result.issues)
        # Expanded commands carry accurate physical line numbers for finding_identity
        clock_cmds = [c for c in result.logical if c.text.startswith("create_clock")]
        assert len(clock_cmds) == 1
        assert clock_cmds[0].start_line == 5
        ident = identity_from_commands(
            rule_id="SDC-013",
            cmd_text_a=clock_cmds[0].text,
        )
        assert ident.command == "create_clock"
        assert ident.clock == "clk_a" or ident.primary_object == "clk_a"
        snap = build_snapshot(result, source_name="tcl_loop.sdc")
        assert snap["schema_version"] == 2


class TestSandboxingAndFallback:
    @requires_tcl
    @pytest.mark.parametrize("unsafe_cmd", [
        "exec python --version",
        "open {TARGET_PATH} w",
        "file exists {TARGET_PATH}",
        "source {TARGET_PATH}",
        "socket localhost 80",
        "load evil.dll",
    ])
    def test_unsafe_tcl_commands_are_blocked_and_fall_back(self, tmp_path, unsafe_cmd):
        target = tmp_path / "should_not_exist.txt"
        cmd_line = unsafe_cmd.format(TARGET_PATH=str(target).replace("\\", "/"))
        sdc = (
            "create_clock -name clk -period 10.0 [get_ports clk]\n"
            f"{cmd_line}\n"
        )
        cmds = preprocess_sdc(sdc)
        assert not target.exists()
        diags = collect_diagnostics(cmds)
        assert any("Tcl safe-eval failed" in d for d in diags)
        # Unexpanded/failed Tcl must still flag TCL_EXECUTION_REQUIRED in support_boundary
        # (unsupported unsafe command names may also raise status to UNSUPPORTED).
        scope = analyze_scope(sdc)
        assert scope.tcl_execution_required >= 1
        assert scope.status in ("TCL_EXECUTION_REQUIRED", "UNSUPPORTED")

    @requires_tcl
    def test_tcl_error_syntax_and_unknown_var_fallback(self):
        sdc = (
            "if {1} {\n"
            "    create_clock -name clk -period $missing_var [get_ports clk]\n"
            "}\n"
        )
        cmds = expand_tcl_sdc(sdc)
        diags = collect_diagnostics(cmds)
        assert any("Tcl safe-eval failed" in d for d in diags)
        assert any("create_clock" in c.text for c in cmds)
        scope = analyze_scope(sdc)
        assert scope.status == "TCL_EXECUTION_REQUIRED"

    @requires_tcl
    def test_infinite_loop_terminated_by_command_limit(self):
        sdc = (
            "while {1} {\n"
            "    set x 1\n"
            "}\n"
        )
        cmds = preprocess_sdc(sdc)
        diags = collect_diagnostics(cmds)
        assert any("command count limit exceeded" in d for d in diags)

    def test_tkinter_unavailable_fallback(self, monkeypatch):
        real_import = builtins.__import__

        def _blocked_import(name, *args, **kwargs):
            if name == "tkinter":
                raise ImportError("No module named 'tkinter'")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", _blocked_import)
        sdc = (
            "set p 10.0\n"
            "create_clock -name clk -period [expr $p / 2.0] [get_ports clk]\n"
        )
        cmds = expand_tcl_sdc(sdc)
        diags = collect_diagnostics(cmds)
        assert any("Tcl safe-eval unavailable" in d for d in diags)
        assert any("create_clock -name clk -period 5.0 [get_ports clk]" in c.text for c in cmds)

    @requires_tcl
    def test_support_boundary_clears_expanded_tcl_without_false_positive(self):
        sdc = (
            "set p 5.0\n"
            "foreach c {clk_a clk_b} {\n"
            "    create_clock -name $c -period $p [get_ports $c]\n"
            "}\n"
            "if {1} {\n"
            "    set_input_delay -clock clk_a -max 1.0 [get_ports din]\n"
            "}\n"
        )
        scope = analyze_scope(sdc)
        assert scope.tcl_execution_required == 0
        assert scope.status != "TCL_EXECUTION_REQUIRED"
