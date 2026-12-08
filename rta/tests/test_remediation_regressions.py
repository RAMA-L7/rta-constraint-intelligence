"""
Permanent regression tests for the defect-remediation campaign.

Every test here pins a defect that was reproduced on the dev tree, fixed in
product source, and re-verified. Each test states the fixture, the expected
result, and the exact failure condition so a future change that reintroduces
the defect fails loudly.

Defect ids (see 04_remediation_campaign/DEFECT_STATUS.md):
    F-01  [expr] delay mis-read as a literal (false SDC-008/009)
    F-02  `rta lint FILE` (no flag) overwrote its input file
    C-2   custom-rule {value} placeholder rendered empty
    M02   generated clock with no primary clock produced no finding
    M07   malformed Tcl (unclosed bracket/brace/quote) produced no syntax finding
    N-01  forward `$var` silently resolved (clock period 0.0, CLOCKS READY)
    N-02  malformed Verilog accepted as design context
    N-03  unloadable/missing custom-rules file => warning + exit 0
    N-04  typo'd `field` => false "All values within threshold" PASS
    N-05  `generate -c clk=notanumber` => uncaught ValueError traceback
    N-06  `batch check <missing dir>` => uncaught FileNotFoundError
    N-07  lint reordered constraints above their `set` definitions
    N-08  lint not idempotent (banner accreted)
    N-09  MCP `rta_convert` silently coerced format='xml' to json
    N-10  clock-relations reported a virtual clock as virtual:false
    N-11  severity:error custom rule never reached errors[]/readiness/exit
    N-12  STRICT gate failed open on a stale-tool-version baseline
"""

import json
import os
import shutil
import subprocess
import sys

import pytest

# ── Paths / helpers ──────────────────────────────────────────────────────────

# Locate the repository root (works from both tests/ and rta/tests/).
_ROOT = os.path.dirname(os.path.abspath(__file__))
for _ in range(5):
    if os.path.exists(os.path.join(_ROOT, "cli.py")):
        break
    _ROOT = os.path.dirname(_ROOT)
CLI_SCRIPT = os.path.join(_ROOT, "cli.py")

from checker import check_sdc
from custom_rules import load_ruleset, apply_rules
from linter import lint_sdc
from sdc_preprocess import preprocess_sdc
from clock_relations import parse_clocks_from_sdc
from design_context import parse_verilog
import readiness_diff as rd


def run_cli(*args: str) -> subprocess.CompletedProcess:
    proc = subprocess.run([sys.executable, CLI_SCRIPT] + list(args),
                          capture_output=True, timeout=60)
    proc.stdout = proc.stdout.decode("utf-8", errors="replace")
    proc.stderr = proc.stderr.decode("utf-8", errors="replace")
    return proc


_TMP_SDC: dict = {}


def _tmp_sdc(text: str) -> str:
    """Write ``text`` to a temp file once and return its path (CLI-level tests)."""
    import tempfile
    key = f"sdc{len(_TMP_SDC)}_{abs(hash(text)) % 10**8}.sdc"
    if key not in _TMP_SDC:
        d = tempfile.gettempdir()
        p = os.path.join(d, key)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        _TMP_SDC[key] = p
    return _TMP_SDC[key]


def _codes(result):
    return [i.code for i in result.errors]


# A minimal, valid SDC with a 10 ns core clock (shared by several tests).
CLOCKED = (
    "set sdc_version 2.2\n"
    "create_clock -name clk_core -period 10.0 [get_ports clk_core]\n"
    "set_propagated_clock [get_clocks clk_core]\n"
)

# A fully constrained, error-free SDC (readiness READY_WITH_ADVISORIES).
CLEAN = (
    "set sdc_version 2.2\n"
    "create_clock -name clk_core -period 10.0 [get_ports clk_core]\n"
    "set_propagated_clock [get_clocks clk_core]\n"
    "set_input_delay -max 2.0 -min 0.5 -clock clk_core [get_ports din]\n"
    "set_output_delay -max 3.0 -min 1.0 -clock clk_core [get_ports dout]\n"
)


# ── F-01: [expr] must not be mis-read as a literal ──────────────────────────

class TestF01ExprDelays:
    def test_expr_delay_no_false_ratio_errors(self):
        # Regression: SDC-008/SDC-009 were raised with a FABRICATED context
        # (`delay=10.0, ratio=1.0` taken from the first literal INSIDE the
        # expression text) for a delay that is actually below the period.
        text = (CLOCKED +
                "set_input_delay -max [expr 10.0 * 0.5] -clock clk_core [get_ports din]\n"
                "set_output_delay -max [expr 10.0 * 0.5] -clock clk_core [get_ports dout]\n")
        result = check_sdc(text)
        assert "SDC-008" not in _codes(result)
        assert "SDC-009" not in _codes(result)

    def test_expr_evaluator_matches_tcl(self):
        # The bounded evaluator must agree with Tcl 8.6 on the supported subset.
        cases = {
            "5.0 * 2": "10.0",
            "2+3": "5",
            "(2+3)*4": "20",
            "5%3": "2",
            "max(3,7.5)": "7.5",
            "7/2": "3",
            "7.0/2": "3.5",
            "0.25*0.2": "0.05",
        }
        for expr, expect in cases.items():
            text = f"set_input_delay -max [expr {expr}] -clock c [get_ports din]\n"
            cmds = preprocess_sdc(text)
            assert cmds, expr
            assert str(expect) in cmds[0].text, f"{expr!r} → {cmds[0].text!r}"

    def test_unresolvable_expr_is_disclosed_not_guessed(self):
        # A construct outside the supported subset keeps its original text and
        # carries an explicit diagnostic — no value is guessed.
        text = "set_input_delay -max [expr [foo 1]] -clock c [get_ports din]\n"
        cmds = preprocess_sdc(text)
        assert any("could not be evaluated" in d for d in (cmds[0].diagnostics or []))


# ── F-02: `lint` with no flags is a preview ─────────────────────────────────

class TestF02LintPreview:
    def test_no_flag_does_not_modify_input(self, tmp_path):
        src = tmp_path / "in.sdc"
        original = ("set sdc_version 2.2\n"
                    "set P 2.5\n"
                    "create_clock -name c -period $P [get_ports clk]\n")
        src.write_text(original, encoding="utf-8")
        proc = run_cli("lint", str(src))
        assert proc.returncode == 0
        assert src.read_text(encoding="utf-8") == original  # input untouched
        assert proc.stdout.strip()  # preview printed

    def test_fix_writes_in_place(self, tmp_path):
        src = tmp_path / "in.sdc"
        src.write_text(CLOCKED, encoding="utf-8")
        run_cli("lint", str(src), "--fix")
        assert src.read_text(encoding="utf-8") != CLOCKED

    def test_output_writes_named_file_only(self, tmp_path):
        src = tmp_path / "in.sdc"
        src.write_text(CLOCKED, encoding="utf-8")
        out = tmp_path / "out.sdc"
        run_cli("lint", str(src), "-o", str(out))
        assert out.exists()
        assert src.read_text(encoding="utf-8") == CLOCKED


# ── C-2 / N-04: custom-rule value templating and missing fields ─────────────

def _write_rule(tmp_path, body):
    p = tmp_path / "rules.yaml"
    p.write_text(body, encoding="utf-8")
    return load_ruleset(str(p))


class TestCustomRuleValues:
    def test_value_placeholder_is_rendered(self, tmp_path):
        rs = _write_rule(tmp_path, (
            "name: t\nrules:\n"
            "  - id: MY-VAL\n    command: create_clock\n    condition: value_above\n"
            "    field: period\n    threshold: 10.0\n    severity: warning\n"
            "    message: \"Clock period {value}ns exceeds 10ns limit\"\n"))
        text = "create_clock -name c -period 12.0 [get_ports clk]\n"
        results = apply_rules(text, rs)
        assert results and not results[0].passed
        assert "12.0" in results[0].msg  # {value} populated

    def test_missing_field_fails_closed(self, tmp_path):
        # N-04: a field no command exposes must NOT report a false PASS.
        rs = _write_rule(tmp_path, (
            "name: t\nrules:\n"
            "  - id: MY-NOFIELD\n    command: create_clock\n    condition: value_above\n"
            "    field: nonexistent_field\n    threshold: 0.0\n    severity: warning\n"
            "    message: \"m {value}\"\n"))
        text = "create_clock -name c -period 12.0 [get_ports clk]\n"
        results = apply_rules(text, rs)
        assert results and results[0].passed is False

    def test_threshold_placeholder(self, tmp_path):
        rs = _write_rule(tmp_path, (
            "name: t\nrules:\n"
            "  - id: MY-T\n    command: create_clock\n    condition: value_above\n"
            "    field: period\n    threshold: 10.0\n    severity: warning\n"
            "    message: \"period {value} over {threshold}\"\n"))
        r = apply_rules("create_clock -name c -period 12.0 [get_ports clk]\n", rs)
        assert "10" in r[0].msg and "12.0" in r[0].msg


# ── M02: generated clock without a primary clock ────────────────────────────

class TestM02GeneratedWithoutPrimary:
    def test_generated_only_reports_sdc049(self):
        text = ("create_generated_clock -name gen -source [get_pins u/clk] "
                "-divide_by 2 [get_pins u/gen]\n")
        result = check_sdc(text)
        assert "SDC-049" in _codes(result)
        assert result.stats.get("Clocks", 0) == 0


# ── M07: malformed Tcl must produce a syntax finding ────────────────────────

class TestM07MalformedTcl:
    @pytest.mark.parametrize("text", [
        "create_clock -name c -period 10.0 [get_ports clk\n",       # unclosed [
        "set_input_delay -max 1 -clock c [get_ports {a b]\n",        # unclosed {
        'set_input_delay -max 1 -clock c [get_ports "din]\n',        # unterminated "
        "set P 1 \\",                                               # dangling backslash at EOF
    ])
    def test_malformed_produces_sdc000(self, text):
        result = check_sdc(text)
        assert "SDC-000" in _codes(result), _codes(result)


# ── N-01: forward $var must not be silently resolved ────────────────────────

class TestN01ForwardVar:
    def test_forward_variable_reports_sdc050(self):
        text = ("create_clock -name c -period $P [get_ports clk]\n"
                "set P 10.0\n")
        result = check_sdc(text)
        assert "SDC-050" in _codes(result)


# ── N-02: malformed Verilog must not become design context ──────────────────

class TestN02MalformedNetlist:
    def test_missing_endmodule_is_an_error(self):
        bad = "module t (input clk, output y);\n  leaf u1 (.a(clk) .y(y));\n"
        out = parse_verilog(bad)
        assert out.errors
        assert out.context is None

    def test_valid_netlist_still_parses(self):
        good = ("module leaf (input a, output y);\nendmodule\n"
                "module top (input clk, output y);\n  leaf u1 (.a(clk), .y(y));\nendmodule\n")
        out = parse_verilog(good, top="top")
        assert not out.errors and out.context is not None


# ── N-03 / N-05 / N-06 / N-11: CLI error handling & exit codes ──────────────

class TestCliErrorHandling:
    def test_missing_custom_rules_exit_2(self, tmp_path):
        sdc = tmp_path / "a.sdc"
        sdc.write_text(CLOCKED, encoding="utf-8")
        proc = run_cli("check", str(sdc), "--custom-rules", str(tmp_path / "nope.yaml"))
        assert proc.returncode == 2

    def test_malformed_custom_rules_exit_2(self, tmp_path):
        sdc = tmp_path / "a.sdc"
        sdc.write_text(CLOCKED, encoding="utf-8")
        bad = tmp_path / "bad.yaml"
        bad.write_text("rules:\n  - id: X\n   field: y\n      threshold: [\n", encoding="utf-8")
        proc = run_cli("check", str(sdc), "--custom-rules", str(bad))
        assert proc.returncode == 2

    def test_generate_bad_period_exit_2(self):
        proc = run_cli("generate", "-c", "clk=notanumber")
        assert proc.returncode == 2
        assert "Traceback" not in proc.stderr

    def test_batch_missing_directory_exit_2(self, tmp_path):
        proc = run_cli("batch", "check", str(tmp_path / "does_not_exist"))
        assert proc.returncode == 2

    def test_severity_error_rule_fails_the_run(self, tmp_path):
        sdc = tmp_path / "p12.sdc"
        sdc.write_text("create_clock -name c -period 12.0 [get_ports clk]\n", encoding="utf-8")
        rules = tmp_path / "r.yaml"
        rules.write_text(
            "name: t\nrules:\n"
            "  - id: MY-ERR\n    command: create_clock\n    condition: value_above\n"
            "    field: period\n    threshold: 10.0\n    severity: error\n"
            "    message: \"policy error for {value}\"\n", encoding="utf-8")
        proc = run_cli("check", str(sdc), "--custom-rules", str(rules), "--json")
        assert proc.returncode == 1
        data = json.loads(proc.stdout)
        assert any(e["code"] == "MY-ERR" for e in data["errors"])
        assert data["constraint_readiness"]["overall"] in ("BLOCKED", "REVIEW_REQUIRED")


# ── N-07 / N-08: lint must preserve evaluation order and be idempotent ──────

class TestLintOrderAndIdempotence:
    ORFS_LIKE = (
        "current_design gcd\n"
        "\n"
        "set clk_name core_clock\n"
        "set clk_period 0.25\n"
        "set clk_io_pct 0.2\n"
        "\n"
        "create_clock -name $clk_name -period $clk_period [get_ports clk]\n"
        "set_input_delay [expr $clk_period * $clk_io_pct] -clock $clk_name [get_ports din]\n"
    )

    def test_current_design_stays_first(self):
        out = lint_sdc(self.ORFS_LIKE, fix=True).formatted_text
        lines = [l.strip() for l in out.splitlines() if l.strip() and not l.startswith("#")]
        assert lines[0] == "current_design gcd"

    def test_set_defs_before_uses(self):
        out = lint_sdc(self.ORFS_LIKE, fix=True).formatted_text
        assert out.index("set clk_period 0.25") < out.index("create_clock")

    @pytest.mark.parametrize("text", [
        ORFS_LIKE,
        "set P 2.5\ncreate_clock -name c -period $P [get_ports clk]\n",
        CLOCKED,
    ])
    def test_idempotent(self, text):
        t1 = lint_sdc(text, fix=True).formatted_text
        t2 = lint_sdc(t1, fix=True).formatted_text
        t3 = lint_sdc(t2, fix=True).formatted_text
        assert t1 == t2 == t3

    def test_formatted_output_is_tcl_valid(self, tmp_path):
        tclsh = shutil.which("tclsh")
        if not tclsh:
            pytest.skip("tclsh not available")
        out = lint_sdc(self.ORFS_LIKE, fix=True).formatted_text
        sd = tmp_path / "fmt.sdc"
        sd.write_text(out, encoding="utf-8")
        stub = tmp_path / "stub.tcl"
        stub.write_text(
            "proc get_ports {args} {return P}\n"
            "proc get_pins {args} {return P}\n"
            "proc get_clocks {args} {return P}\n"
            "proc all_inputs {args} {return P}\n"
            "proc all_outputs {args} {return P}\n"
            "proc unknown {cmd args} {return {}}\n", encoding="utf-8")
        run = tmp_path / "run.tcl"
        run.write_text(
            f'source "{stub.as_posix()}"\n'
            f'if {{[catch {{source "{sd.as_posix()}"}} m]}} {{puts "ERR $m"; exit 2}}\n'
            "puts OK\n", encoding="utf-8")
        proc = subprocess.run([tclsh, str(run)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stdout + proc.stderr


# ── N-09: MCP/API convert must reject an unknown format ─────────────────────

class TestN09ConvertFormat:
    def test_unknown_format_rejected(self):
        from rta.api.api_server import convert_sdc_json
        with pytest.raises(ValueError):
            convert_sdc_json(CLOCKED, "xml")

    def test_known_formats_work(self):
        from rta.api.api_server import convert_sdc_json
        assert convert_sdc_json(CLOCKED, "json")["format"] == "json"
        assert convert_sdc_json(CLOCKED, "yaml")["format"] == "yaml"


# ── N-10: virtual clock flag ────────────────────────────────────────────────

class TestN10VirtualClock:
    def test_clocks_without_a_port_are_virtual(self):
        text = ("create_clock -name vclk -period 8.0\n"
                "create_clock -name pclk -period 10.0 [get_ports clk]\n")
        clocks = {c.name: c for c in parse_clocks_from_sdc(text)}
        assert clocks["vclk"].is_virtual is True
        assert clocks["pclk"].is_virtual is False
        assert clocks["pclk"].source_port == "clk"


# ── N-13: primary-clock parsing must not swallow the next line ──────────────

class TestN13ClockParsing:
    def test_all_primary_clocks_are_parsed(self):
        # A clock WITHOUT `[get_ports]` used to consume the following physical
        # line (its trailing `\s+` matched the newline), so only the first clock
        # was ever reported.
        text = ("create_clock -name a -period 5.0 [get_ports clk_a]\n"
                "create_clock -name b -period 20.0 [get_ports clk_b]\n"
                "create_clock -name c -period 2.0 [get_ports clk_c]\n")
        names = [c.name for c in parse_clocks_from_sdc(text)]
        assert names == ["a", "b", "c"]

    def test_virtual_clock_does_not_hide_following_clock(self):
        text = ("create_clock -name vclk -period 8.0\n"
                "create_clock -name pclk -period 10.0 [get_ports clk]\n")
        names = [c.name for c in parse_clocks_from_sdc(text)]
        assert names == ["vclk", "pclk"]


# ── N-12: a baseline-dependent gate must fail closed on version drift ───────

class TestN12StaleBaselineGate:
    def _snap(self, text=CLEAN):
        return rd.build_snapshot(check_sdc(text), source_name="t.sdc")

    def test_strict_fails_closed_on_tool_version_drift(self):
        cur = self._snap()
        base = self._snap()
        base["tool_version"] = "0.0.0-stale"
        diff = rd.diff_snapshots(base, cur)
        g = rd.evaluate_gate(rd.POLICY_STRICT, base, cur, diff)
        assert g["result"] == "FAIL"
        assert g["exit_code"] == rd.EXIT_INVALID
        assert any("version" in r for r in g["reasons"])

    def test_same_version_still_passes(self):
        cur = self._snap()
        base = self._snap()
        diff = rd.diff_snapshots(base, cur)
        g = rd.evaluate_gate(rd.POLICY_STRICT, base, cur, diff)
        assert g["result"] == "PASS"


# ── Release-gate: the four residual cross-interface rows (M07/M02 class) ────

MALFORMED = "create_clock -name clk -period 10.0 [get_ports clk\n"
GENERATED_ONLY = ("create_generated_clock -name gen -source [get_pins u/clk] "
                  "-divide_by 2 [get_pins u/gen]\n")


class TestReleaseGateResiduals:
    """B-C06-17 / B-C08-06 / B-C10-06 / B-C10-07 — no interface may present an
    unparseable or masterless clock set as clean (cross-interface consistency)."""

    def test_diff_refuses_malformed_input(self):
        # B-C06-17: a change list computed from an unparseable file is
        # fabricated evidence → exit 2 with the syntax diagnostic named.
        proc = run_cli("diff", _tmp_sdc(CLEAN), _tmp_sdc(MALFORMED), "--json")
        assert proc.returncode == 2, (proc.stdout, proc.stderr)
        assert "SDC-000" in proc.stderr or "not valid SDC" in proc.stderr

    def test_convert_refuses_malformed_input(self):
        # B-C08-06: the converter must not serialize a file Tcl cannot parse
        # (its port field swallowed the rest of the file) → exit 2.
        proc = run_cli("convert", _tmp_sdc(MALFORMED), "-f", "json")
        assert proc.returncode == 2, (proc.stdout, proc.stderr)
        assert "not valid SDC" in proc.stderr

    def test_convert_clean_file_still_works(self):
        proc = run_cli("convert", _tmp_sdc(CLOCKED), "-f", "json")
        assert proc.returncode == 0
        data = json.loads(proc.stdout)
        assert data["clocks"][0]["name"] == "clk_core"

    def test_analyze_discloses_malformed_input(self):
        # B-C10-06: diagnostics must be present in the analyze JSON payload.
        from clock_relations import analyze_clock_relations
        r = analyze_clock_relations(MALFORMED)
        assert r.diagnostics, "lexical syntax findings swallowed"
        assert "unclosed" in r.diagnostics[0]

    def test_analyze_discloses_missing_primary(self):
        # B-C10-07: analyze must agree with check (SDC-049) that a
        # generated-clock-only file has no master — never a clean report.
        from clock_relations import analyze_clock_relations
        r = analyze_clock_relations(GENERATED_ONLY)
        assert any(d["code"] == "SDC-049" for d in r.disclosures)

    def test_analyze_clean_file_no_disclosures(self):
        from clock_relations import analyze_clock_relations
        r = analyze_clock_relations(CLOCKED)
        assert r.diagnostics == [] and r.disclosures == []

    def test_api_convert_surfaces_syntax_error(self):
        # The API/MCP layer must not return a silent 200-shape for invalid SDC.
        from rta.api import api_server
        try:
            api_server.convert_sdc_json(MALFORMED, "json")
            raised = None
        except api_server._SDCSyntaxError as e:
            raised = e
        except ValueError:
            raised = None
            assert False, "unexpected ValueError"
        assert raised is not None and raised.body["diagnostics"]

    def test_api_clock_relations_carries_disclosures(self):
        from rta.api.api_server import serialize_clock_relations
        out = serialize_clock_relations(GENERATED_ONLY)
        assert any(d["code"] == "SDC-049" for d in out["disclosures"])
        out2 = serialize_clock_relations(MALFORMED)
        assert out2["diagnostics"]
