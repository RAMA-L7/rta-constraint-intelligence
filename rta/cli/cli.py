"""
Ṛta — Command-line interface
Wrap checker, generator, diff, corners, clock relations, and rules into
a Unix-style CLI for terminal use, CI/CD, and script automation.

Usage:
    rta check sample.sdc
    rta check sample.sdc --json
    rta check sample.sdc --junit --output report.xml
    rta generate --design MY_CHIP --clock clk=5.0:sys_clk > output.sdc
    rta diff old.sdc new.sdc
    rta corners list
    rta corners show "Classic 3-corner (Worst/Typ/Best)"
    rta analyze clock-relations input.sdc
    rta rules list
    rta rules show SDC-060
"""

import argparse
import io
import json
import sys
import os
import textwrap

from rta.engine.preprocess.text_io import InputEncodingError, read_text_auto

from rules_registry import (
    APP_VERSION,
    PRODUCT_NAME,
    get_all_checks,
    get_all_iob_rules,
    get_all_rules,
    get_check_counts,
    get_check_family,
    get_iob_diagnostic_codes,
    get_iob_engine_rules,
    get_rule,
    get_rules_by_module,
)
from rta.engine.meta.release_notes import RELEASE_NOTES, latest_version


# ── Output helpers ───────────────────────────────────────────────────────────

class OutputWriter:
    """Collect output lines and optionally write to file."""

    def __init__(self, output_file: str = ""):
        self.lines: list[str] = []
        self.output_file = output_file
        self._json_written = False

    def write(self, text: str = "") -> None:
        self.lines.append(text)

    def writeln(self, text: str = "") -> None:
        self.lines.append(text)

    def flush(self) -> None:
        # When json_out() already wrote the file directly (--json --output), a
        # trailing flush() must NOT clobber it with the (empty) text lines.
        if self._json_written:
            return
        text = "\n".join(self.lines)
        if self.output_file:
            _write_output_file(self.output_file, text)
        else:
            sys.stdout.reconfigure(encoding="utf-8") if hasattr(sys.stdout, "reconfigure") else None
            print(text)

    def json_out(self, obj) -> None:
        text = json.dumps(obj, indent=2, default=str)
        if self.output_file:
            _write_output_file(self.output_file, text)
        else:
            print(text)
        # Guard BOTH modes: a later flush() must never emit an empty artifact
        # (file mode) or a trailing empty line (stdout mode) after JSON output.
        self._json_written = True


def _write_output_file(path: str, text: str) -> None:
    """Write output to ``path``, failing cleanly (exit 2) instead of a traceback.

    Bad output paths (missing directory, permission denied) are invalid
    invocations per the CLI exit-code contract, so they must produce a clear
    diagnostic and exit 2 — never an uncaught exception.
    """
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    except OSError as e:
        fatal(f"cannot write output file '{path}': {e}", code=2)


def fatal(msg: str, code: int = 1):
    print(f"Error: {msg}", file=sys.stderr)
    sys.exit(code)    # CI gate exit codes (Phase 12) — used only when --gate is requested.
EXIT_GATE_FAILED = 1


def _load_policy_file(path: str, encoding: str = "auto") -> dict:
    """Load + validate a declarative CUSTOM policy file. Fails safely (exit 2)."""
    from policy_engine import load_policy
    try:
        raw = read_text_auto(path, encoding=encoding)
    except Exception as e:
        fatal(f"cannot read policy '{path}': {e}", code=2)
    pol, errs = load_policy(raw)
    if pol is None:
        fatal(f"policy '{path}' is invalid: {'; '.join(errs)}", code=2)
    return pol


def _fmt_cov_bucket(b: dict) -> str:
    """Format a coverage bucket dict like '7 constrained, 1 unconstrained'."""
    parts = []
    if b.get("constrained"):
        parts.append(f"{b['constrained']} constrained")
    if b.get("unconstrained"):
        parts.append(f"{b['unconstrained']} unconstrained")
    if b.get("partial"):
        parts.append(f"{b['partial']} partial")
    if b.get("exempt"):
        parts.append(f"{b['exempt']} exempt")
    if b.get("unknown"):
        parts.append(f"{b['unknown']} unknown")
    if b.get("not_applicable"):
        parts.append(f"{b['not_applicable']} n/a")
    if not parts:
        parts.append("0 total")
    return f"{b.get('total', 0)} ports — " + ", ".join(parts)


# ── Subcommand: check ────────────────────────────────────────────────────────

def _read_baseline(path: str, encoding: str = "auto") -> dict:
    """Load + validate a readiness baseline snapshot. Fails safely (exit 2)."""
    from readiness_diff import load_snapshot
    try:
        raw = read_text_auto(path, encoding=encoding)
    except Exception as e:
        fatal(f"cannot read baseline '{path}': {e}", code=2)
    snap, errs = load_snapshot(raw)
    if snap is None:
        fatal(f"baseline '{path}' is invalid: {'; '.join(errs)}", code=2)
    return snap


def _render_readiness_diff(diff: dict) -> list[str]:
    """Human-readable READINESS DIFF section (kept concise)."""
    lines: list[str] = []
    compat = diff.get("compatibility", {}).get("status", "?")
    rdy = diff.get("readiness", {})
    lines.append(f"  Readiness diff: {rdy.get('baseline', '?')} → {rdy.get('current', '?')} "
                 f"({rdy.get('overall_delta', '?')}, classification: {diff.get('classification', '?')})")
    lines.append(f"    compatibility: {compat}")
    if diff.get("compatibility", {}).get("reasons"):
        for r_ in diff["compatibility"]["reasons"][:4]:
            lines.append(f"      reason: {r_}")
    nb = diff.get("findings", {}).get("new_blockers", [])
    rb = diff.get("findings", {}).get("resolved_blockers", [])
    nr = diff.get("findings", {}).get("new_review", [])
    rr = diff.get("findings", {}).get("resolved_review", [])
    lines.append(f"    new blockers: {len(nb)}  resolved blockers: {len(rb)}  "
                 f"new review: {len(nr)}  resolved review: {len(rr)}")
    debt = diff.get("debt", {}) or {}
    ex = debt.get("existing") or {}
    nd = debt.get("new_debt") or {}
    rd = debt.get("resolved_debt") or {}
    if ex or nd or rd:
        lines.append("    debt: existing="
                     f"{ex.get('blockers', 0)}B/{ex.get('review', 0)}R/{ex.get('advisories', 0)}A "
                     f"new={nd.get('blockers', 0)}B/{nd.get('review', 0)}R/{nd.get('advisories', 0)}A "
                     f"resolved={rd.get('blockers', 0)}B/{rd.get('review', 0)}R/{rd.get('advisories', 0)}A")
    for b in nb[:6]:
        ln = f" :{b['line']}" if b.get("line") else ""
        lines.append(f"    NEW BLOCKER [{b['code']}]{ln} {b['msg'][:90]}")
    for b in rb[:6]:
        ln = f" :{b['line']}" if b.get("line") else ""
        lines.append(f"    RESOLVED BLOCKER [{b['code']}]{ln} {b['msg'][:90]}")
    for c in diff.get("findings", {}).get("changed", [])[:6]:
        lines.append(f"    CHANGED [{c['code']}] {c['before']['msg'][:60]} → {c['after']['msg'][:60]}")
    cov = diff.get("coverage", {}) or {}
    for side in ("inputs", "outputs"):
        b = (cov.get(side) or {}).get("newly_unconstrained", [])
        if b:
            lines.append(f"    coverage: {len(b)} {side} newly unconstrained: {', '.join(b[:8])}")
    trust_regs = diff.get("trust", {}).get("regressions", [])
    if trust_regs:
        trust_str = "; ".join(
            "{} {}→{}".format(t.get("command", ""), t.get("from", ""), t.get("to", ""))
            for t in trust_regs[:5])
        lines.append(f"    trust regressions: {trust_str}")
    int_new = diff.get("interactions", {}).get("new", [])
    if int_new:
        lines.append(f"    interaction regressions: {len(int_new)}")
    gate = diff.get("gate")
    if gate:
        lines.append(f"    gate [{gate.get('policy')}]{' (' + gate.get('policy_name', '') + ')' if gate.get('policy_name') else ''}: "
                     f"{gate.get('result')} (exit {gate.get('exit_code')})")
        for g_ in gate.get("reasons", [])[:4]:
            lines.append(f"      {g_}")
    return lines


_TEXT_GROUP_LIMIT = 40


def _emit_grouped(out, items, prefix="  ", msg_chars=120):
    """Print findings grouped by (code, line, line2, message) with counts.

    Keeps the text report readable when one constraint expands into hundreds of
    per-port findings (e.g. SDC-008 on [all_inputs]); ``--verbose`` and the
    JSON/SARIF outputs still list every finding individually.
    """
    def _get(item, key, default=None):
        if isinstance(item, dict):
            return item.get(key, default)
        return getattr(item, key, default)

    groups = {}
    order = []
    for it in items:
        key = (_get(it, "code", ""), _get(it, "line", 0) or 0,
               _get(it, "line2", 0) or 0, _get(it, "msg", ""))
        if key not in groups:
            groups[key] = 0
            order.append(key)
        groups[key] += 1

    for key in order[:_TEXT_GROUP_LIMIT]:
        code, line, line2, msg = key
        ln = f" :{line}" if line else ""
        ln2 = f" ↔:{line2}" if line2 else ""
        suffix = f"  (×{groups[key]})" if groups[key] > 1 else ""
        text = msg if len(msg) <= msg_chars else msg[:msg_chars - 1] + "…"
        out.writeln(f"{prefix}[{code}]{ln}{ln2} {text}{suffix}")
    hidden_groups = len(order) - _TEXT_GROUP_LIMIT
    if hidden_groups > 0:
        hidden = sum(groups[k] for k in order[_TEXT_GROUP_LIMIT:])
        out.writeln(
            f"{prefix}... {hidden_groups} more group(s), {hidden} finding(s) hidden; "
            f"use --verbose or --json for the full list"
        )


def cmd_check(args):
    """Validate an SDC file and report errors / warnings / info."""
    from checker import check_sdc, Issue

    try:
        text = args.file.read()
    except Exception as e:
        fatal(f"cannot read {args.file.name}: {e}")
    finally:
        args.file.close()

    # Optional design context (Phase 8): --netlist FILE | --netlist-manifest JSON [--top NAME]
    context, design_note = _load_design_context(args)

    result = check_sdc(text, context=context)

    # ── Custom rules (N-3 / N-11 remediation) ───────────────────────────────
    # Loaded BEFORE the baseline/gate so a violated `severity: error` rule is
    # part of errors[]/readiness/the snapshot/the gate/the exit code.
    #   * N-3: a missing or unloadable rules file is invalid input → exit 2.
    #     It previously printed a stderr warning and carried on with exit 0,
    #     silently skipping the policy the user explicitly asked for.
    #   * N-11: a violated rule declared `severity: error` is promoted into
    #     result.issues, so it counts as a real error (readiness + exit code).
    custom_results: list = []
    custom_rulesets: list = []
    if args.custom_rules:
        from custom_rules import load_ruleset, apply_rules
        for rules_path in args.custom_rules:
            try:
                rs = load_ruleset(rules_path)
            except Exception as e:
                fatal(f"cannot load custom rules '{rules_path}': {e}", code=2)
            custom_rulesets.append(rs)
            custom_results.extend(apply_rules(text, rs))

    _promoted_custom = 0
    for r in custom_results:
        if (not r.passed) and str(r.rule.severity).lower() == "error":
            result.issues.append(Issue(
                sev="error", code=r.rule.id,
                msg=f"[custom rule {r.rule.id}/{r.rule.name}] {r.msg}"))
            _promoted_custom += 1
    if _promoted_custom:
        try:
            from constraint_readiness import analyze_readiness
            result.readiness = analyze_readiness(result).to_dict()
        except Exception:
            pass

    # ── Structured waivers (--waivers FILE) ─────────────────────────────────
    waiver_report = None
    if getattr(args, "waivers", ""):
        from waivers import WaiverError, apply_waivers, load_waivers
        try:
            waiver_entries = load_waivers(args.waivers)
        except WaiverError as e:
            fatal(f"waivers: {e}", code=2)
        _ctx_mode = "DESIGN_AWARE" if context is not None else "SDC_ONLY"
        _, waiver_report = apply_waivers(result, waiver_entries, context_mode=_ctx_mode)
        if waiver_report.active_count:
            try:
                from constraint_readiness import analyze_readiness
                result.readiness = analyze_readiness(result).to_dict()
            except Exception:
                pass

    # ── Readiness baseline / diff / CI gate (Phase 12) ──────────────────────
    # --save-baseline writes a snapshot; --baseline compares against a
    # previously saved snapshot; --gate evaluates an opt-in CI policy and
    # overrides the exit code per the documented contract:
    #   0 = pass, 1 = gate failed, 2 = invalid invocation/input, 3 = engine fail.
    # Without --gate, existing exit behavior (1 if errors else 0) is preserved.
    baseline_snap = None
    readiness_diff = None
    gate_result = None
    if getattr(args, "save_baseline", ""):
        from readiness_diff import build_snapshot, snapshot_to_json
        snap = build_snapshot(result, context=context, source_name=args.file.name)
        try:
            with open(args.save_baseline, "w", encoding="utf-8") as f:
                f.write(snapshot_to_json(snap))
        except Exception as e:
            fatal(f"cannot write baseline '{args.save_baseline}': {e}", code=2)
    if getattr(args, "baseline", ""):
        from readiness_diff import build_snapshot, diff_snapshots
        baseline_snap = _read_baseline(args.baseline)
        cur_snap = build_snapshot(result, context=context, source_name=args.file.name)
        readiness_diff = diff_snapshots(baseline_snap, cur_snap)
    # --gate is ALWAYS evaluated when requested — even without --baseline, so a
    # baseline-dependent policy (NO_READINESS_REGRESSION / STRICT) correctly
    # fails with exit 2 (invalid invocation) instead of silently passing.
    if getattr(args, "gate", ""):
        from readiness_diff import build_snapshot, evaluate_gate
        policy_data = None
        if args.gate == "CUSTOM":
            if not getattr(args, "gate_policy", ""):
                fatal("--gate CUSTOM requires --gate-policy FILE", code=2)
            policy_data = _load_policy_file(args.gate_policy)
        if readiness_diff is None:
            cur_snap = build_snapshot(result, context=context, source_name=args.file.name)
            readiness_diff = {}
        gate_result = evaluate_gate(args.gate, baseline_snap, cur_snap, readiness_diff,
                                    policy_data=policy_data)
        readiness_diff["gate"] = gate_result

    out = OutputWriter(args.output)

    if args.format == "csv":
        out.writeln("code,severity,line,message")
        for i in result.issues:
            msg = i.msg.replace('"', '""')
            out.writeln(f'{i.code},{i.sev},{i.line or ""},"{msg}"')
        if args.verbose:
            for i in result.info:
                msg = i.msg.replace('"', '""')
                out.writeln(f'{i.code},info,{i.line or ""},"{msg}"')

    elif args.format == "markdown":
        out.writeln("# SDC Check Results")
        out.writeln(f"\n**File:** `{args.file.name}`")
        out.writeln(f"\n| Code | Severity | Line | Message |")
        out.writeln(f"|------|----------|------|---------|")
        for i in result.issues:
            ln = str(i.line) if i.line else ""
            msg = i.msg[:80]
            out.writeln(f"| {i.code} | {i.sev} | {ln} | {msg} |")
        if args.verbose:
            for i in result.info:
                ln = str(i.line) if i.line else ""
                out.writeln(f"| {i.code} | info | {ln} | {i.msg[:80]} |")

    elif args.format == "sarif":
        from rta.cli.sarif import build_sarif_report
        _ctx_mode = "DESIGN_AWARE" if context is not None else "SDC_ONLY"
        sarif_doc = build_sarif_report(
            result,
            args.file.name,
            verbose=args.verbose,
            context_mode=_ctx_mode,
            waiver_report=waiver_report,
        )
        out.json_out(sarif_doc)

    elif args.json:
        from rta.engine.diff.waivers import compute_finding_id
        _ctx_mode = "DESIGN_AWARE" if context is not None else "SDC_ONLY"
        _logical = getattr(result, "logical", None)
        data = {
            "version": APP_VERSION,
            "file": args.file.name,
            "errors": [{"id": compute_finding_id(i, logical=_logical, context_mode=_ctx_mode),
                         "code": i.code, "msg": i.msg, "line": i.line,
                         "line2": i.line2,
                         "context": getattr(i, "context", None)}
                        for i in result.errors],
            "warnings": [{"id": compute_finding_id(i, logical=_logical, context_mode=_ctx_mode),
                           "code": i.code, "msg": i.msg, "line": i.line,
                           "line2": i.line2,
                           "context": getattr(i, "context", None)}
                          for i in result.warnings],
            "info": [{"id": compute_finding_id(i, logical=_logical, context_mode=_ctx_mode),
                      "code": i.code, "msg": i.msg, "line": i.line} for i in result.info],
            "stats": result.stats,
            "summary": {
                "errors": len(result.errors),
                "warnings": len(result.warnings),
                "info": len(result.info),
                "clocks": result.stats.get("Clocks", 0),
            },
            "analysis_scope": result.scope,
            "constraint_coverage": result.coverage,
            "constraint_interactions": getattr(result, "interactions", {}) or {},
            "constraint_readiness": getattr(result, "readiness", {}) or {},
        }
        if readiness_diff:
            data["readiness_diff"] = readiness_diff
        if custom_results:
            data["custom_rules"] = [
                {"id": r.rule.id, "name": r.rule.name, "severity": r.rule.severity,
                 "passed": r.passed, "message": r.msg}
                for r in custom_results
            ]
            data["summary"]["custom_rules_total"] = len(custom_results)
            data["summary"]["custom_rules_failed"] = sum(1 for r in custom_results if not r.passed)
        if waiver_report is not None:
            data["waivers"] = waiver_report.to_dict()
        out.json_out(data)

    elif args.junit:
        _write_junit(out, result, args.file.name)

    else:
        # Text table output
        sep = "-" * 60
        out.writeln(f"Ṛta v{APP_VERSION} — Checker Results")
        out.writeln(f"File: {args.file.name}")
        out.writeln()
        if design_note:
            out.writeln(f"  {design_note}")
            out.writeln(sep)

        # Summary row
        err_c = len(result.errors)
        warn_c = len(result.warnings)
        info_c = len(result.info)
        clk_c = result.stats.get("Clocks", 0) or result.stats.get("clocks", 0)
        out.writeln(f"  {'Errors:':<16} {err_c}")
        out.writeln(f"  {'Warnings:':<16} {warn_c}")
        out.writeln(f"  {'Info:':<16} {info_c}")
        out.writeln(f"  {'Clocks:':<16} {clk_c}")
        out.writeln(sep)

        # ── Analysis scope / trust disclosure (Phase 7) ────────────────────
        # A "no errors" result must never read as "everything proven correct".
        _scope = getattr(result, "scope", {}) or {}
        if _scope:
            _qual = {"NETLIST_REQUIRED": " (object refs need design context)",
                     "PARTIALLY_VALIDATED": " (some options not value-analyzed)",
                     "UNSUPPORTED": " (unsupported constructs present)",
                     "TCL_EXECUTION_REQUIRED": " (Tcl execution constructs present)"}.get(
                _scope.get("status"), "")
            out.writeln(f"  Analysis scope: {_scope.get('status', 'NOT_VALIDATED')}{_qual}")
            out.writeln(f"    commands={_scope.get('commands_found', 0)} "
                        f"full={_scope.get('fully_analyzed', 0)} "
                        f"partial={_scope.get('partially_analyzed', 0)} "
                        f"netlist={_scope.get('netlist_required', 0)} "
                        f"unsupported={_scope.get('unsupported', 0) + _scope.get('tcl_execution_required', 0)}")
            if _scope.get("ignored_options"):
                out.writeln(f"    ignored options: {', '.join(sorted(set(_scope['ignored_options']))[:8])}")
            if _scope.get("unknown_options"):
                out.writeln(f"    unknown options: {', '.join(sorted(set(_scope['unknown_options']))[:8])}")
            out.writeln(sep)

        # ── Design constraint coverage (Phase 9) ───────────────────────────
        # Coverage answers "was something constrained?", NOT "was it
        # constrained correctly?" — shown only in design-aware mode.
        _cov = getattr(result, "coverage", None) or {}
        if _cov.get("summary"):
            s = _cov["summary"]
            out.writeln("  Constraint coverage (design-aware):")
            out.writeln(f"    inputs:  {_fmt_cov_bucket(s['inputs'])}")
            out.writeln(f"    outputs: {_fmt_cov_bucket(s['outputs'])}")
            out.writeln(f"    clocks:  {s['clocks']['defined']} defined, "
                        f"{s['clocks']['structurally_resolved']} structurally resolved, "
                        f"{s['clocks']['no_structural_fanout']} with no structural fanout")
            exc = s["exceptions"]
            out.writeln(f"    exceptions: {exc['total']} total "
                        f"(resolved={exc['objects_resolved']}, "
                        f"empty={exc['empty_collection']}, "
                        f"partial={exc['partially_resolved']})")
            out.writeln("    coverage is NOT correctness — a fully covered design can still have timing errors.")
            out.writeln(sep)

        # ── Constraint interactions (Phase 10) ─────────────────────────────
        # Semantic interactions: exact duplicates, silent overrides, provable
        # conflicts (SDC-069) and exception overlaps needing STA (SDC-070).
        _int = getattr(result, "interactions", None) or {}
        if _int.get("summary"):
            s = _int["summary"]
            out.writeln("  Constraint interactions:")
            out.writeln(f"    analyzed={s.get('constraints_analyzed', 0)} "
                        f"duplicates={s.get('exact_duplicates', 0)} "
                        f"overrides={s.get('overrides', 0)} "
                        f"conflicts={s.get('definite_conflicts', 0)} "
                        f"need-sta={s.get('possible_conflicts', 0)} "
                        f"legal-multiples={s.get('legal_multiples', 0)}")
            for f in _int.get("findings", []):
                ln = f" :{f['line']}" if f.get("line") else ""
                ln2 = f" ↔:{f['line2']}" if f.get("line2") else ""
                out.writeln(f"  [{f['code']}]{ln}{ln2} {f['msg']}")
            out.writeln(sep)

        # ── Readiness diff vs baseline (Phase 12) ──────────────────────────
        # Semantic comparison against a saved readiness snapshot: what became
        # better/worse/unchanged, and the optional CI gate verdict.
        if readiness_diff:
            out.writeln("  READINESS DIFF (vs baseline):")
            for _l in _render_readiness_diff(readiness_diff):
                out.writeln(_l)
            out.writeln("    CI PASS ≠ timing pass — the gate only checks for disallowed "
                        "constraint-readiness regressions under the selected policy.")
            out.writeln(sep)

        # ── Constraint readiness (Phase 11) ────────────────────────────────
        # Handoff-oriented verdict aggregated from checker + scope + coverage +
        # interactions. READY never means "timing passes".
        _rdy = getattr(result, "readiness", None) or {}
        if _rdy.get("overall"):
            out.writeln(f"  Constraint readiness: {_rdy['overall']} "
                        f"(mode={_rdy.get('mode', 'SDC_ONLY')})")
            for dim, ev in sorted(_rdy.get("dimensions", {}).items()):
                out.writeln(f"    {dim.replace('_', ' '):<18} {ev.get('status', '—')}")
                if ev.get("summary"):
                    out.writeln(f"      {ev['summary']}")
            _emit_grouped(out, _rdy.get("blockers", []), "    BLOCKER ", msg_chars=90)
            for r in _rdy.get("review_items", [])[:6]:
                ln = f" :{r['line']}" if r.get("line") else ""
                ln2 = f" ↔:{r['line2']}" if r.get("line2") else ""
                out.writeln(f"    REVIEW  [{r['code']}]{ln}{ln2} {r['msg'][:90]}")
            if _rdy.get("actions"):
                acts = ", ".join(f"{a['priority']} {a['category']}"
                                 for a in _rdy["actions"][:5])
                out.writeln(f"    actions: {acts}")
            if _rdy.get("limited_design_verification"):
                out.writeln("    limited design verification (SDC-only mode) — upload a netlist to verify object references")
            out.writeln("    NOTE: constraint-readiness review, NOT an STA timing signoff — READY does not mean setup/hold passes.")
            out.writeln(sep)

        # Errors
        if result.errors:
            if args.verbose:
                out.writeln(f"\n  ERRORS  ({len(result.errors)}):")
                for i in result.errors:
                    ln = f" :{i.line}" if i.line else ""
                    out.writeln(f"  [{i.code}]{ln} {i.msg}")
            else:
                _emit_grouped(out, result.errors, "  ")

        # Warnings
        if result.warnings:
            if args.verbose:
                out.writeln(f"\n  WARNINGS  ({len(result.warnings)}):")
                for i in result.warnings:
                    ln = f" :{i.line}" if i.line else ""
                    out.writeln(f"  [{i.code}]{ln} {i.msg}")
            else:
                _emit_grouped(out, result.warnings, "  ")

        # Info
        if result.info and args.verbose:
            out.writeln(f"\n  INFO  ({len(result.info)}):")
            for i in result.info:
                ln = f" :{i.line}" if i.line else ""
                out.writeln(f"  [{i.code}]{ln} {i.msg}")

        # Stats
        if result.stats and args.verbose:
            out.writeln(f"\n  Stats:")
            for k, v in sorted(result.stats.items()):
                out.writeln(f"    {k}: {v}")

        # Custom rules (text output)
        if custom_results:
            out.writeln(f"\n  Custom Rules ({len(custom_results)} rules):")
            for r in custom_results:
                status = "PASS" if r.passed else "FAIL"
                out.writeln(f"    [{status}] {r.rule.id} — {r.msg}")
            fail_count = sum(1 for r in custom_results if not r.passed)
            out.writeln(f"  Custom rules: {fail_count} failed / {len(custom_results)} total")

        # Waivers summary (text output)
        if waiver_report is not None:
            out.writeln(
                f"\n  Waivers: active={waiver_report.active_count} "
                f"expired={waiver_report.expired_count} "
                f"stale={waiver_report.stale_count}"
            )
            for exp in waiver_report.expired:
                out.writeln(
                    f"    [EXPIRED WAIVER] {exp['id']} ({exp['rule_id']}) "
                    f"expired on {exp.get('expires_on', '')} — finding remains active"
                )
            for st in waiver_report.stale:
                out.writeln(
                    f"    [STALE WAIVER] {st['id']} ({st['rule_id']}) "
                    f"did not match any current finding"
                )

    out.flush()

    # CI gate exit-code contract (only when --gate requested).
    if gate_result is not None:
        sys.exit(gate_result.get("exit_code", EXIT_GATE_FAILED))
    sys.exit(1 if result.errors else 0)


def _write_junit(out: OutputWriter, result, filename: str):
    """Write JUnit XML for CI integration."""
    import xml.sax.saxutils as saxutils

    total = len(result.errors) + len(result.warnings) + len(result.info)
    out.writeln('<?xml version="1.0" encoding="UTF-8"?>')
    out.writeln(f'<testsuite name="rta" tests="{total}" errors="{len(result.errors)}" failures="{len(result.warnings)}">')
    out.writeln(f'  <properties><property name="file" value="{saxutils.escape(filename)}"/></properties>')

    for i in result.errors:
        out.writeln(f'  <testcase classname="checker" name="{saxutils.escape(i.code)}">')
        out.writeln(f'    <error message="{saxutils.escape(i.msg)}"/>')
        out.writeln('  </testcase>')

    for i in result.warnings:
        out.writeln(f'  <testcase classname="checker" name="{saxutils.escape(i.code)}">')
        out.writeln(f'    <failure message="{saxutils.escape(i.msg)}"/>')
        out.writeln('  </testcase>')

    for i in result.info:
        out.writeln(f'  <testcase classname="checker" name="{saxutils.escape(i.code)}"/>')

    out.writeln('</testsuite>')


# ── Subcommand: generate ─────────────────────────────────────────────────────

def cmd_generate(args):
    """Generate a complete SDC file from CLI parameters."""
    from generator import SDCParams, ClockDef, generate_sdc

    clocks: list[ClockDef] = []
    for clk_str in args.clock or []:
        parts = clk_str.split("=", 1)
        name = parts[0]
        rest = parts[1] if len(parts) > 1 else "5.0"
        period = 5.0
        port = ""
        # N-5: a non-numeric period (e.g. `--clock clk=notanumber`) used to
        # raise an uncaught ValueError traceback. It is invalid invocation →
        # exit 2 with a clear message, never a stack trace.
        try:
            if ":" in rest:
                period_str, port = rest.split(":", 1)
                period = float(period_str)
            else:
                period = float(rest)
        except ValueError:
            fatal(f"invalid clock spec '{clk_str}': period must be a number "
                  f"(expected NAME=PERIOD[:PORT])", code=2)

        clocks.append(ClockDef(
            name=name,
            clk_type="primary",
            port=port or name,
            period=period,
            uncertainty=args.uncertainty,
        ))

    # P1-3: --operating-condition defaults to "" (empty string), so `is not
    # None` was always True — that emitted a broken `set_operating_conditions
    # -max ` (empty value) whenever no operating condition was supplied. Only
    # enable the operating-conditions section when a real name was given.
    min_period = min((c.period for c in clocks if c.period and c.period > 0), default=5.0)
    in_max = min(1.2, round(min_period * 0.25, 3))
    in_min = min(0.4, round(min_period * 0.08, 3))
    out_max = min(1.5, round(min_period * 0.30, 3))
    out_min = min(0.5, round(min_period * 0.10, 3))

    p = SDCParams(
        design_name=args.design,
        sdc_version=args.sdc_version,
        clocks=clocks,
        add_units=True,
        in_delay_max=in_max,
        in_delay_min=in_min,
        out_delay_max=out_max,
        out_delay_min=out_min,
        add_oper_cond=bool(args.operating_condition),
        oper_cond_name=args.operating_condition or "",
        add_derate=args.derate,
        derate_cell_early=1.08,
        derate_cell_late=0.92,
        add_ideal_rst=args.ideal_reset,
        rst_port=args.reset_port,
        add_propagated=args.propagated,
        add_scan=args.scan,
        scan_port=args.scan_port,
    )

    sdc_text = generate_sdc(p)

    if args.output:
        _write_output_file(args.output, sdc_text)
        print(f"Written to {args.output}")
    else:
        sys.stdout.reconfigure(encoding="utf-8") if hasattr(sys.stdout, "reconfigure") else None
        print(sdc_text)


# ── Subcommand: diff ─────────────────────────────────────────────────────────

def cmd_diff(args):
    """Compare two SDC files semantically."""
    from constraint_diff import analyze_constraint_changes

    try:
        v1_text = args.v1.read()
        v2_text = args.v2.read()
    except Exception as e:
        fatal(f"cannot read: {e}")
    finally:
        args.v1.close()
        args.v2.close()

    linked_v1 = _load_linked_files(args.linked_v1) if args.linked_v1 else None
    linked_v2 = _load_linked_files(args.linked_v2) if args.linked_v2 else None

    result = analyze_constraint_changes(v1_text, v2_text, linked_v1, linked_v2)

    # Release-gate remediation (B-C06-17 / M07 class): a change list computed
    # from a file Tcl cannot parse is fabricated evidence. When either side is
    # lexically invalid the diff refuses to emit semantic conclusions (exit 2)
    # and names the syntax findings instead.
    from sdc_preprocess import preprocess_sdc as _pp, collect_syntax_errors as _cd
    _diags = _cd(_pp(v1_text)) + _cd(_pp(v2_text))
    if _diags:
        for d in _diags:
            print(f"  [SDC-000] {d}", file=sys.stderr)
        fatal("cannot diff: at least one input is not valid SDC "
              "(lexical syntax error — see diagnostics)", code=2)

    out = OutputWriter(args.output)

    if args.json:
        data = {
            "version": APP_VERSION,
            "files": {"v1": args.v1.name, "v2": args.v2.name},
            "stats": result.stats,
            "changes": [
                {
                    "rule": c.rule.rule_id,
                    "severity": c.rule.severity,
                    "type": c.constraint_type,
                    "category": c.category,
                    "explanation": c.explanation,
                    "v1_text": c.v1_text,
                    "v2_text": c.v2_text,
                }
                for c in result.changes
            ],
        }
        out.json_out(data)
    else:
        out.writeln(f"Ṛta v{APP_VERSION} — Constraint Change Analysis")
        out.writeln(f"  V1: {args.v1.name}")
        out.writeln(f"  V2: {args.v2.name}")
        out.writeln()
        out.writeln(f"  {'Constraints V1:':<20} {result.stats.get('v1_constraints', 0)}")
        out.writeln(f"  {'Constraints V2:':<20} {result.stats.get('v2_constraints', 0)}")
        out.writeln(f"  {'Added:':<20} {result.stats.get('added', 0)}")
        out.writeln(f"  {'Removed:':<20} {result.stats.get('removed', 0)}")
        out.writeln(f"  {'Modified:':<20} {result.stats.get('modified', 0)}")
        out.writeln(f"  {'Fatal:':<20} {result.stats.get('fatal', 0)}")
        out.writeln(f"  {'Warnings:':<20} {result.stats.get('warnings', 0)}")
        out.writeln(f"  {'Info:':<20} {result.stats.get('info', 0)}")
        out.writeln()

        for c in result.changes:
            label = f"[{c.rule.rule_id}]"
            out.writeln(f"  {c.rule.severity.upper():>7} {label:<15} {c.explanation}")
            if args.verbose and c.v1_text:
                out.writeln(f"           V1: {c.v1_text[:80]}")
            if args.verbose and c.v2_text:
                out.writeln(f"           V2: {c.v2_text[:80]}")

    out.flush()


def _load_linked_files(paths: list[str], encoding: str = "auto"):
    """Load linked TCL files by reading each path directly.

    paths may be specified multiple times: --linked-v1 file1.tcl --linked-v1 file2.tcl
    Returns {filename: content} dict for the constraint_diff API.
    """
    files = {}
    for path in paths:
        try:
            files[os.path.basename(path)] = read_text_auto(path, encoding=encoding)
        except Exception as e:
            print(f"Warning: cannot load linked file '{path}': {e}", file=sys.stderr)
    return files


# ── Subcommand: budget ───────────────────────────────────────────────────────

def cmd_budget(args):
    """Validate hierarchical SoC I/O timing budgets or synthesize block SDCs."""
    import json as _json
    from pathlib import Path
    import tempfile
    import webbrowser
    from io_budget import (
        BUDGET_GATE_POLICIES,
        BudgetManifestError,
        STANDARD_SCENARIO_MATRIX,
        apply_budget_waivers,
        build_budget_snapshot,
        diff_budget_snapshots,
        evaluate_budget_gate,
        format_budget_report,
        generate_budget_sdcs,
        load_budget_manifest,
        load_budget_snapshot,
        render_budget_html,
        validate_io_budgets,
    )

    action = getattr(args, "action", None)
    if action == "cross-check-rtl":
        from rta.engine.budget.rtl_crosscheck import (
            cross_check_rtl,
            format_crosscheck_text,
            render_crosscheck_html,
        )
        from rta.engine.budget.rtl_netlist import RtlFilesetError, load_rtl_fileset

        rtl_fs_path = (getattr(args, "rtl_fileset", "") or getattr(args, "manifest_pos", "") or "").strip()
        if not rtl_fs_path:
            fatal("budget cross-check-rtl: --rtl-fileset JSON is required", code=2)
        try:
            fs = load_rtl_fileset(rtl_fs_path, top_override=getattr(args, "top", "") or "")
            xc = cross_check_rtl(
                fs,
                tool=getattr(args, "tool", "auto") or "auto",
                tool_bin=getattr(args, "tool_bin", "") or "",
            )
        except RtlFilesetError as e:
            fatal(f"budget cross-check-rtl: {e}", code=2)

        req_fmt = str(getattr(args, "format", "text") or "text").lower()
        out_path = str(getattr(args, "output", "") or "")
        if req_fmt == "text" and out_path:
            if out_path.lower().endswith(".json"):
                req_fmt = "json"
            elif out_path.lower().endswith(".html"):
                req_fmt = "html"

        out = OutputWriter(out_path)
        if req_fmt == "html":
            out.write(render_crosscheck_html(xc))
        elif req_fmt == "json":
            out.json_out(xc.to_dict())
        else:
            out.writeln(format_crosscheck_text(xc))
        out.flush()
        if getattr(args, "open", False) and req_fmt == "html" and out_path:
            webbrowser.open(Path(out_path).resolve().as_uri())
        if xc.error_message and xc.exit_code == 2:
            sys.stderr.write(f"Error: {xc.error_message}\nAction: {xc.recommended_action}\n")
        sys.exit(xc.exit_code)

    if action == "init-from-rtl":
        from rta.engine.budget.rtl_netlist import (
            RtlFilesetError,
            generate_budget_manifest_from_rtl,
            load_rtl_fileset,
        )

        enc = getattr(args, "encoding", "auto") or "auto"
        rtl_fs_path = (getattr(args, "rtl_fileset", "") or getattr(args, "manifest_pos", "") or "").strip()
        if not rtl_fs_path:
            fatal("budget init-from-rtl: --rtl-fileset JSON is required", code=2)
        seed_path = (getattr(args, "seed", "") or "").strip()
        seed_data = None
        if seed_path:
            try:
                seed_data = _json.loads(read_text_auto(seed_path, encoding=enc))
            except (OSError, InputEncodingError, _json.JSONDecodeError) as e:
                fatal(f"budget init-from-rtl: cannot read seed '{seed_path}': {e}", code=2)
        cli_clk_periods = {}
        for spec in getattr(args, "clock_period", []) or []:
            if "=" not in spec:
                fatal(f"budget init-from-rtl: --clock-period expects NAME=PERIOD_NS, got {spec!r}", code=2)
            ck, cv = spec.split("=", 1)
            try:
                val_f = float(cv)
                if val_f <= 0:
                    raise ValueError("period must be > 0")
            except ValueError as e:
                fatal(f"budget init-from-rtl: invalid clock period {spec!r}: {e}", code=2)
            cli_clk_periods[ck.strip()] = val_f
        try:
            fs = load_rtl_fileset(
                rtl_fs_path,
                top_override=getattr(args, "top", "") or "",
                encoding=enc,
            )
            payload, _ctx, _info = generate_budget_manifest_from_rtl(
                fs,
                seed_manifest=seed_data,
                sdc_paths=getattr(args, "sdc", []) or [],
                seed_path=Path(seed_path) if seed_path else None,
                clock_periods=cli_clk_periods,
                pad_block=bool(getattr(args, "pad_block", False)),
                encoding=enc,
            )
        except RtlFilesetError as e:
            fatal(f"budget init-from-rtl: {e}", code=2)
        for w in payload.get("warnings", []):
            print(f"Warning: {w}", file=sys.stderr)
        out = OutputWriter(args.output)
        out.json_out(payload)
        out.flush()
        sys.exit(0)

    if action == "import-sta":
        from rta.engine.budget.sta_adapters import (
            convert_paths_to_feedback,
            parse_sta_report_detailed,
        )
        from sta_feedback import StaFeedbackError

        manifest_flag = getattr(args, "manifest", "") or ""
        manifest_pos = getattr(args, "manifest_pos", "") or ""
        manifest_path = manifest_flag or manifest_pos
        if not manifest_path:
            fatal("budget import-sta: --manifest FILE is required", code=2)

        report_files: List[str] = list(getattr(args, "sta_report", []) or [])
        fb_arg = getattr(args, "feedback", "") or ""
        if fb_arg:
            report_files.insert(0, fb_arg)
        if not report_files:
            fatal("budget import-sta: --sta-report FILE or --feedback FILE is required", code=2)

        req_sta_tool = (getattr(args, "sta_tool", "auto") or "auto").lower()
        if req_sta_tool == "auto" and (getattr(args, "tool", "auto") or "auto") in ("primetime", "tempus", "opensta", "json"):
            req_sta_tool = getattr(args, "tool")
        elif getattr(args, "tool", "auto") in ("surelog", "verilator"):
            fatal("budget import-sta: '--tool' for import-sta must be primetime, tempus, opensta, json, or auto", code=2)

        strict_mode = bool(getattr(args, "strict", False))
        try:
            manifest = load_budget_manifest(manifest_path, require_sdcs=False)
            parsed_paths = []
            json_records: List[Dict[str, Any]] = []
            tools_used = set()
            all_warnings: List[Dict[str, Any]] = []
            all_unsup: List[Dict[str, Any]] = []
            for rpath in report_files:
                det = parse_sta_report_detailed(rpath, tool=req_sta_tool)
                tools_used.add(det.tool)
                all_warnings.extend(det.warnings)
                all_unsup.extend(det.unsupported_constructs)
                if det.tool == "json":
                    from sta_feedback import load_sta_feedback
                    json_records.extend(r.to_dict() for r in load_sta_feedback(rpath))
                else:
                    parsed_paths.extend(det.paths)

            unmapped: List[Dict[str, Any]] = []
            if parsed_paths:
                payload, unmapped = convert_paths_to_feedback(
                    parsed_paths,
                    manifest,
                    scenario=getattr(args, "scenario", "") or "",
                    mode=getattr(args, "mode", "") or "",
                    corner=getattr(args, "corner", "") or "",
                    chip=getattr(args, "chip", "") or "",
                    interface=getattr(args, "interface", "") or "",
                    block=getattr(args, "block", "") or "",
                    parsed_reports=len(report_files),
                    parse_warnings=all_warnings,
                    unsupported_constructs=all_unsup,
                )
                if json_records:
                    payload["records"] = json_records + payload["records"]
                    payload["coverage"]["mapped_records"] = len(payload["records"])
            else:
                payload = {
                    "chip": (getattr(args, "chip", "") or manifest.chip or "soc_chip"),
                    "source_tool": "json",
                    "records": json_records,
                    "coverage": {
                        "parsed_reports": len(report_files),
                        "parsed_paths": len(json_records),
                        "mapped_paths": len(json_records),
                        "mapped_records": len(json_records),
                        "unmapped_paths": 0,
                        "warnings": len(all_warnings),
                        "unsupported_constructs": len(all_unsup),
                    },
                    "unmapped_paths": [],
                    "warnings": all_warnings,
                    "unsupported_constructs": all_unsup,
                }
        except (BudgetManifestError, StaFeedbackError) as e:
            fatal(f"budget import-sta: {e}", code=2)

        strict_fail_msg = ""
        if strict_mode and (unmapped or all_warnings):
            off = unmapped[0] if unmapped else all_warnings[0]
            payload["strict_failed"] = True
            strict_fail_msg = (
                f"[IOB-STA-STRICT] file='{off.get('file', '-')}' line={off.get('line', 0)} "
                f"tool='{off.get('tool', '-')}' scenario='{off.get('scenario', '-')}' "
                f"interface='{off.get('interface', '-')}' port='{off.get('port', '-')}' "
                f"reason='{off.get('reason', 'unmapped path or parse warning')}'"
            )

        out = OutputWriter(args.output)
        if getattr(args, "format", "text") == "text" and not args.output:
            cov = payload["coverage"]
            out.writeln(
                f"Imported {len(payload['records'])} STA feedback record(s) "
                f"[tools={', '.join(sorted(tools_used))}] for chip '{payload['chip']}'"
            )
            out.writeln(
                f"  Coverage: reports={cov['parsed_reports']} parsed_paths={cov['parsed_paths']} "
                f"mapped={cov['mapped_paths']} unmapped={cov['unmapped_paths']} "
                f"warnings={cov['warnings']} unsupported={cov['unsupported_constructs']}"
            )
        else:
            out.json_out(payload)
        out.flush()
        if strict_fail_msg:
            fatal(f"budget import-sta: {strict_fail_msg}", code=2)
        sys.exit(0)

    if action == "update-from-sta":
        from sta_feedback import (
            StaFeedbackError,
            analyze_sta_feedback,
            format_proposal_text,
        )
        from rta.engine.budget.sta_adapters import load_sta_feedback_or_report

        manifest_flag = getattr(args, "manifest", "") or ""
        manifest_pos = getattr(args, "manifest_pos", "") or ""
        manifest_path = manifest_flag or manifest_pos
        if not manifest_path:
            fatal("budget update-from-sta: --manifest FILE is required", code=2)
        report_files: List[str] = list(getattr(args, "sta_report", []) or [])
        feedback_path = getattr(args, "feedback", "") or ""
        if feedback_path:
            report_files.insert(0, feedback_path)
        if not report_files:
            fatal("budget update-from-sta: --feedback FILE or --sta-report FILE is required", code=2)

        req_sta_tool = (getattr(args, "sta_tool", "auto") or "auto").lower()
        if req_sta_tool == "auto" and (getattr(args, "tool", "auto") or "auto") in ("primetime", "tempus", "opensta", "json"):
            req_sta_tool = getattr(args, "tool")

        try:
            manifest = load_budget_manifest(manifest_path, require_sdcs=True)
            report = validate_io_budgets(manifest)
            records, _meta = load_sta_feedback_or_report(
                report_files,
                manifest=manifest,
                tool=req_sta_tool,
                scenario=getattr(args, "scenario", "") or "",
                mode=getattr(args, "mode", "") or "",
                corner=getattr(args, "corner", "") or "",
                chip=getattr(args, "chip", "") or "",
                interface=getattr(args, "interface", "") or "",
                block=getattr(args, "block", "") or "",
                strict=bool(getattr(args, "strict", False)),
            )
            proposal = analyze_sta_feedback(
                manifest,
                records,
                budget_report=report,
                manifest_path=manifest_path,
                feedback_path=", ".join(report_files),
            )
        except (BudgetManifestError, StaFeedbackError) as e:
            fatal(f"budget update-from-sta: {e}", code=2)

        if args.format == "html":
            html_doc = render_budget_html(
                manifest,
                report,
                manifest_path=manifest_path,
                chip=getattr(args, "chip", "") or "",
                include_timestamp=getattr(args, "include_timestamp", False),
                sta_proposal=proposal,
            )
            out = OutputWriter(args.output)
            out.write(html_doc)
            out.flush()
            if getattr(args, "open", False) and args.output:
                webbrowser.open(Path(args.output).resolve().as_uri())
        elif args.output:
            try:
                Path(args.output).write_text(_json.dumps(proposal, indent=2) + "\n", encoding="utf-8")
            except OSError as e:
                fatal(f"cannot write proposal '{args.output}': {e}", code=2)
            if args.format == "json":
                print(_json.dumps(proposal, indent=2))
            else:
                print(format_proposal_text(proposal))
        else:
            if args.format == "json":
                print(_json.dumps(proposal, indent=2))
            else:
                print(format_proposal_text(proposal))
        sys.exit(1 if proposal["summary"]["conflicts"] > 0 else 0)

    if action == "approve":
        from sta_feedback import StaFeedbackError, approve_proposal, format_proposal_text, load_proposal

        proposal_path = getattr(args, "proposal", "") or getattr(args, "manifest_pos", "") or ""
        if not proposal_path and getattr(args, "current", False):
            # Approve the manifest as it stands: synthesize a no-op proposal from
            # its current content so the same governance audit trail applies.
            import tempfile
            from io_budget import load_budget_manifest, serialize_budget_manifest_dict
            from rta.engine.budget.governance import compute_proposal_hash

            _target = getattr(args, "manifest", "") or ""
            if not _target:
                fatal("budget approve --current: --manifest FILE is required", code=2)
            try:
                _manifest_obj = load_budget_manifest(_target)
            except Exception as e:
                fatal(f"budget approve --current: {e}", code=2)
            _proposal = {
                "schema_version": 1,
                "source_manifest": _target,
                "summary": {"revisions_proposed": 0, "matched": 0, "missing": 0, "conflicts": 0},
                "proposals": [],
                "proposed_manifest": serialize_budget_manifest_dict(_manifest_obj),
            }
            _proposal["proposal_hash"] = compute_proposal_hash(_proposal)
            with tempfile.NamedTemporaryFile(
                "w", suffix=".proposal.json", delete=False, encoding="utf-8"
            ) as _tmp:
                _json.dump(_proposal, _tmp, indent=2)
                proposal_path = _tmp.name
        if not proposal_path:
            fatal("budget approve: --proposal FILE is required (or --current with --manifest)", code=2)
        try:
            proposal = load_proposal(proposal_path)
        except StaFeedbackError as e:
            fatal(f"budget approve: {e}", code=2)

        confirmed = bool(getattr(args, "confirm", False) or getattr(args, "yes", False))
        if not confirmed:
            if sys.stdin.isatty():
                rev_cnt = proposal.get("summary", {}).get("revisions_proposed", 0)
                target_lbl = getattr(args, "output", "") or getattr(args, "manifest", "") or proposal.get("source_manifest", "")
                ans = input(f"Apply {rev_cnt} proposed budget revision(s) to '{target_lbl}'? [y/N]: ").strip().lower()
                if ans in ("y", "yes"):
                    confirmed = True
                else:
                    print("Approval cancelled; original budget unchanged.")
                    sys.exit(1)
            else:
                fatal("budget approve: explicit confirmation required (re-run with --confirm)", code=2)

        target_manifest = getattr(args, "output", "") or getattr(args, "manifest", "") or proposal.get("source_manifest", "")
        try:
            updated = approve_proposal(
                proposal,
                confirm=confirmed,
                approver=getattr(args, "approver", "") or "",
                reason=getattr(args, "reason", "") or "",
                target_manifest_path=target_manifest,
                proposal_path=proposal_path,
                timestamp=getattr(args, "timestamp", "") or "",
                signing_key=getattr(args, "signing_key", "") or "",
                key_id=getattr(args, "key_id", "") or "",
            )
        except StaFeedbackError as e:
            fatal(f"budget approve: {e}", code=2)

        if args.format == "json":
            print(_json.dumps(updated, indent=2))
        else:
            print(f"Approved proposal '{proposal_path}' -> updated budget '{target_manifest}'.")
            print(format_proposal_text(updated))
        sys.exit(0)

    if action == "reject":
        from sta_feedback import StaFeedbackError, format_proposal_text, load_proposal, reject_proposal

        proposal_path = getattr(args, "proposal", "") or getattr(args, "manifest_pos", "") or ""
        if not proposal_path:
            fatal("budget reject: --proposal FILE is required", code=2)
        reason = getattr(args, "reason", "") or ""
        if not reason.strip():
            fatal("budget reject: --reason TEXT is required", code=2)
        try:
            proposal = load_proposal(proposal_path)
            updated = reject_proposal(
                proposal,
                reason=reason,
                reviewer=getattr(args, "reviewer", "") or "",
                proposal_path=getattr(args, "output", "") or proposal_path,
                timestamp=getattr(args, "timestamp", "") or "",
            )
        except StaFeedbackError as e:
            fatal(f"budget reject: {e}", code=2)

        if args.format == "json":
            print(_json.dumps(updated, indent=2))
        else:
            print(f"Rejected proposal '{proposal_path}'; original budget unchanged.")
            print(format_proposal_text(updated))
        sys.exit(0)

    if action == "owner":
        from rta.engine.budget.governance import (
            GovernanceError,
            build_history_report,
            format_history_text,
            set_budget_ownership,
        )

        sub_pos = getattr(args, "manifest_pos", "") or ""
        extra_pos = getattr(args, "extra_pos", "") or ""
        manifest_flag = getattr(args, "manifest", "") or ""

        if sub_pos in ("set", "show"):
            owner_op = sub_pos
            manifest_path = manifest_flag or extra_pos
        else:
            manifest_path = manifest_flag or sub_pos
            has_set_args = bool(getattr(args, "owner", "") or getattr(args, "required_approvers", ""))
            owner_op = "set" if has_set_args else "show"

        if not manifest_path:
            fatal(f"budget owner {owner_op}: --manifest FILE is required", code=2)

        if owner_op == "show":
            try:
                hist = build_history_report(manifest_path)
            except GovernanceError as e:
                fatal(f"budget owner show: {e}", code=2)
            out = OutputWriter(args.output)
            if args.format == "json":
                out.json_out({
                    "manifest": manifest_path,
                    "chip": hist.get("chip", ""),
                    "owner": hist.get("owner", ""),
                    "required_approvers": hist.get("required_approvers", []),
                    "revision": hist.get("revision", 0),
                    "approval_status": hist.get("approval_status", "draft"),
                    "integrity_status": hist.get("integrity_status", "LEGACY_UNTRACKED"),
                })
            else:
                out.writeln(format_history_text(hist))
            out.flush()
            sys.exit(0 if hist.get("integrity_valid", True) else 1)

        raw_owner = getattr(args, "owner", "")
        owner_val = raw_owner if raw_owner else None
        raw_req_app = getattr(args, "required_approvers", "") or ""
        req_app_list = (
            [x.strip() for x in raw_req_app.split(",") if x.strip()]
            if raw_req_app
            else None
        )
        out_path = getattr(args, "output", "") or ""
        try:
            res = set_budget_ownership(
                manifest_path,
                owner=owner_val,
                required_approvers=req_app_list,
                reason=getattr(args, "reason", "") or "",
                author=getattr(args, "approver", "") or getattr(args, "reviewer", "") or "",
                timestamp=getattr(args, "timestamp", "") or "",
                output_path=out_path,
            )
        except GovernanceError as e:
            fatal(f"budget owner set: {e}", code=2)

        if args.format == "json":
            print(_json.dumps(res, indent=2))
        else:
            print(
                f"Updated budget governance on '{res['manifest']}' -> "
                f"owner='{res['owner'] or '-'}', "
                f"required_approvers={res['required_approvers']}, "
                f"revision={res['revision']}, "
                f"content_hash={res['content_hash']}"
            )
        sys.exit(0)

    if action == "history":
        from rta.engine.budget.governance import (
            GovernanceError,
            build_history_report,
            format_history_csv,
            format_history_text,
            render_governance_html_document,
        )

        manifest_path = (getattr(args, "manifest", "") or getattr(args, "manifest_pos", "") or "").strip()
        if not manifest_path:
            fatal("budget history: --manifest FILE is required", code=2)
        try:
            hist = build_history_report(manifest_path)
        except GovernanceError as e:
            fatal(f"budget history: {e}", code=2)

        req_fmt = str(getattr(args, "format", "text") or "text").lower()
        out_path = str(getattr(args, "output", "") or "")
        if req_fmt == "text" and out_path:
            if out_path.lower().endswith(".json"):
                req_fmt = "json"
            elif out_path.lower().endswith(".csv"):
                req_fmt = "csv"
            elif out_path.lower().endswith(".html"):
                req_fmt = "html"

        out = OutputWriter(out_path)
        if req_fmt == "json":
            out.json_out(hist)
        elif req_fmt == "csv":
            out.writeln(format_history_csv(hist))
        elif req_fmt == "html":
            out.write(render_governance_html_document(hist, title="Budget Governance & Revision History"))
        else:
            out.writeln(format_history_text(hist))
        out.flush()
        if getattr(args, "open", False) and req_fmt == "html" and out_path:
            webbrowser.open(Path(out_path).resolve().as_uri())
        sys.exit(0 if hist.get("integrity_valid", True) else 1)

    if action == "export-changes":
        from rta.engine.budget.governance import (
            GovernanceError,
            build_change_diff_report,
            format_change_diff_csv,
            format_change_diff_text,
            render_governance_html_document,
        )

        manifest_path = (getattr(args, "manifest", "") or getattr(args, "manifest_pos", "") or "").strip()
        if not manifest_path:
            fatal("budget export-changes: --manifest FILE is required", code=2)
        try:
            diff_rep = build_change_diff_report(
                manifest_path,
                against_path=getattr(args, "against", "") or "",
                from_revision=getattr(args, "from_revision", None),
                to_revision=getattr(args, "to_revision", None),
            )
        except GovernanceError as e:
            fatal(f"budget export-changes: {e}", code=2)

        req_fmt = str(getattr(args, "format", "text") or "text").lower()
        out_path = str(getattr(args, "output", "") or "")
        if req_fmt == "text" and out_path:
            if out_path.lower().endswith(".json"):
                req_fmt = "json"
            elif out_path.lower().endswith(".csv"):
                req_fmt = "csv"
            elif out_path.lower().endswith(".html"):
                req_fmt = "html"

        out = OutputWriter(out_path)
        if req_fmt == "json":
            out.json_out(diff_rep)
        elif req_fmt == "csv":
            out.writeln(format_change_diff_csv(diff_rep))
        elif req_fmt == "html":
            out.write(render_governance_html_document(diff_rep, title="Budget Change Diff & Audit Report"))
        else:
            out.writeln(format_change_diff_text(diff_rep))
        out.flush()
        if getattr(args, "open", False) and req_fmt == "html" and out_path:
            webbrowser.open(Path(out_path).resolve().as_uri())
        sys.exit(0 if diff_rep.get("integrity_valid", True) else 1)

    if action == "verify-governance":
        from rta.engine.budget.governance import (
            GovernanceError,
            format_verify_governance_text,
            verify_budget_governance,
        )

        manifest_path = (getattr(args, "manifest", "") or getattr(args, "manifest_pos", "") or "").strip()
        if not manifest_path:
            fatal("budget verify-governance: --manifest FILE is required", code=2)

        req_fmt = str(getattr(args, "format", "text") or "text").lower()
        out_path = str(getattr(args, "output", "") or "")
        if req_fmt == "text" and out_path and out_path.lower().endswith(".json"):
            req_fmt = "json"
        if req_fmt not in ("text", "json"):
            fatal(
                f"budget verify-governance: unsupported --format '{req_fmt}' (expected 'text' or 'json')",
                code=2,
            )

        try:
            ver = verify_budget_governance(
                manifest_path,
                require_approvals=bool(getattr(args, "require_approvals", False)),
                fail_on_missing_owner=bool(getattr(args, "fail_on_missing_owner", False)),
                fail_on_unapproved_change=bool(getattr(args, "fail_on_unapproved_change", False)),
                base_ref=getattr(args, "base_ref", "") or "",
                key_config=getattr(args, "key_config", "") or "",
                public_key=getattr(args, "public_key", "") or "",
                require_signatures=bool(getattr(args, "require_signatures", False)),
            )
        except GovernanceError as e:
            fatal(f"budget verify-governance: {e}", code=2)

        out = OutputWriter(out_path)
        if req_fmt == "json":
            out.json_out(ver)
        else:
            out.writeln(format_verify_governance_text(ver))
        out.flush()
        sys.exit(ver["exit_code"])

    if action == "keygen":
        from rta.engine.budget.governance import GovernanceError, generate_governance_keypair_files

        priv_out = (getattr(args, "output", "") or getattr(args, "manifest_pos", "") or "").strip()
        if not priv_out:
            fatal("budget keygen: --output FILE is required for private signing key", code=2)
        try:
            res = generate_governance_keypair_files(
                priv_out,
                public_out=getattr(args, "public_out", "") or "",
                key_id=getattr(args, "key_id", "") or "",
                approver=getattr(args, "approver", "") or "",
                update_key_config=getattr(args, "update_key_config", "") or "",
            )
        except GovernanceError as e:
            fatal(f"budget keygen: {e}", code=2)

        if getattr(args, "format", "text") == "json":
            print(_json.dumps(res, indent=2))
        else:
            print(
                f"Generated Ed25519 governance keypair:\n"
                f"  key_id: {res['key_id']}\n"
                f"  public_key: {res['public_key']}\n"
                f"  private_key_file: {res['private_key_file']}"
            )
        sys.exit(0)

    manifest_flag = getattr(args, "manifest", "") or ""
    manifest_pos = getattr(args, "manifest_pos", "") or ""
    if manifest_flag and manifest_pos and manifest_flag != manifest_pos:
        fatal("budget: specify manifest either positionally or via --manifest, not both", code=2)
    manifest_path = manifest_flag or manifest_pos
    if not manifest_path:
        fatal("budget: --manifest FILE is required", code=2)

    open_browser = getattr(args, "open", False)
    if open_browser and args.format != "html":
        fatal("budget: --open requires --format html", code=2)

    gen_dir = getattr(args, "generate_sdcs", "")
    try:
        manifest = load_budget_manifest(manifest_path, require_sdcs=not bool(gen_dir))
    except BudgetManifestError as e:
        fatal(f"budget: {e}", code=2)

    out = OutputWriter(args.output)

    if gen_dir:
        per_sc = getattr(args, "per_scenario", False)
        try:
            written = generate_budget_sdcs(manifest, gen_dir, per_scenario=per_sc)
        except BudgetManifestError as e:
            fatal(f"budget: {e}", code=2)
        if args.format == "json":
            out.json_out({"generated": written})
        else:
            out.writeln(f"Generated {len(written)} artifact(s) in '{gen_dir}':")
            for bname, dest in sorted(written.items()):
                out.writeln(f"  {bname}: {dest}")
        out.flush()
        sys.exit(0)

    req_sc_raw = (getattr(args, "require_scenarios", "") or "").strip()
    req_scenarios = None
    if req_sc_raw:
        if req_sc_raw.lower() == "standard":
            req_scenarios = list(STANDARD_SCENARIO_MATRIX.keys())
        else:
            req_scenarios = [s.strip() for s in req_sc_raw.split(",") if s.strip()]

    sc_filter = (getattr(args, "scenario", "") or "").strip() or None

    rtl_fileset_path = (getattr(args, "rtl_fileset", "") or "").strip()
    compare_manifest_path = (getattr(args, "compare_manifest", "") or "").strip()
    netlist_file_arg = getattr(args, "netlist", None)
    netlist_manifest_arg = (getattr(args, "netlist_manifest", "") or "").strip()

    design_ctx = None
    rtl_info = None
    compare_ctx = None
    validation_source = "manifest_only"

    if rtl_fileset_path:
        if netlist_file_arg is not None:
            for _fh in (netlist_file_arg if isinstance(netlist_file_arg, (list, tuple)) else [netlist_file_arg]):
                try:
                    _fh.close()
                except Exception:
                    pass
            fatal("budget: cannot combine --rtl-fileset with --netlist", code=2)
        if compare_manifest_path and netlist_manifest_arg and compare_manifest_path != netlist_manifest_arg:
            fatal("budget: specify at most one modeled manifest via --compare-manifest or --netlist-manifest", code=2)

        from rta.engine.budget.rtl_netlist import RtlFilesetError, elaborate_rtl_fileset, load_rtl_fileset
        try:
            fs = load_rtl_fileset(rtl_fileset_path, top_override=getattr(args, "top", "") or "")
            design_ctx, rtl_info = elaborate_rtl_fileset(fs)
        except RtlFilesetError as e:
            fatal(f"budget: {e}", code=2)
        validation_source = "real_rtl"

        cmp_path = compare_manifest_path or netlist_manifest_arg
        if cmp_path:
            from design_context import NetlistManifestError, load_netlist_manifest
            try:
                compare_ctx = load_netlist_manifest(cmp_path)
            except (NetlistManifestError, ValueError) as e:
                fatal(f"compare manifest: {e}", code=2)
            validation_source = "both"
    else:
        design_ctx, _design_note = _load_design_context(args)
        if netlist_file_arg is not None:
            validation_source = "real_rtl"
        if compare_manifest_path:
            if design_ctx is None or netlist_file_arg is None:
                fatal("budget: --compare-manifest requires --rtl-fileset or --netlist", code=2)
            from design_context import NetlistManifestError, load_netlist_manifest
            try:
                compare_ctx = load_netlist_manifest(compare_manifest_path)
            except (NetlistManifestError, ValueError) as e:
                fatal(f"compare manifest: {e}", code=2)
            validation_source = "both"

    check_cdc = bool(getattr(args, "check_cdc", False) or action == "cdc")

    try:
        report = validate_io_budgets(
            manifest,
            required_scenarios=req_scenarios,
            scenario_filter=sc_filter,
            context=design_ctx,
            rtl_info=rtl_info,
            validation_source=validation_source,
            compare_manifest_ctx=compare_ctx,
            check_cdc=check_cdc,
        )
    except BudgetManifestError as e:
        fatal(f"budget: {e}", code=2)

    waiver_report = None
    waivers_path = getattr(args, "waivers", "") or ""
    if waivers_path:
        from waivers import WaiverError, load_waivers
        try:
            waiver_entries = load_waivers(waivers_path)
        except WaiverError as e:
            fatal(f"waivers: {e}", code=2)
        waiver_report = apply_budget_waivers(report, waiver_entries)

    save_baseline = getattr(args, "save_baseline", "") or ""
    baseline_path = getattr(args, "baseline", "") or ""
    gate_policy = getattr(args, "gate", "") or ""

    cur_snap = None
    baseline_snap = None
    budget_diff = None
    gate_result = None

    if save_baseline or baseline_path or gate_policy:
        cur_snap = build_budget_snapshot(manifest, report, source_name=manifest_path)

    if save_baseline:
        try:
            with open(save_baseline, "w", encoding="utf-8") as bf:
                bf.write(_json.dumps(cur_snap, indent=2))
        except OSError as e:
            fatal(f"cannot write budget baseline '{save_baseline}': {e}", code=2)

    if baseline_path:
        try:
            baseline_snap = load_budget_snapshot(baseline_path)
        except BudgetManifestError as e:
            fatal(f"budget: {e}", code=2)
        budget_diff = diff_budget_snapshots(baseline_snap, cur_snap)

    if gate_policy:
        if gate_policy.upper() not in BUDGET_GATE_POLICIES:
            fatal(f"budget: unknown --gate policy '{gate_policy}'", code=2)
        try:
            gate_result = evaluate_budget_gate(gate_policy, baseline_snap, cur_snap, budget_diff)
        except BudgetManifestError as e:
            fatal(f"budget: {e}", code=2)

    sta_proposal = None
    proposal_arg = getattr(args, "proposal", "") or ""
    feedback_arg = getattr(args, "feedback", "") or ""
    if proposal_arg:
        from sta_feedback import StaFeedbackError, load_proposal
        try:
            sta_proposal = load_proposal(proposal_arg)
        except StaFeedbackError as e:
            fatal(f"budget: {e}", code=2)
    elif feedback_arg or getattr(args, "sta_report", None):
        from sta_feedback import StaFeedbackError, analyze_sta_feedback
        from rta.engine.budget.sta_adapters import load_sta_feedback_or_report
        rfiles = list(getattr(args, "sta_report", []) or [])
        if feedback_arg:
            rfiles.insert(0, feedback_arg)
        req_sta_tool = (getattr(args, "sta_tool", "auto") or "auto").lower()
        try:
            records, _meta = load_sta_feedback_or_report(
                rfiles,
                manifest=manifest,
                tool=req_sta_tool,
                scenario=getattr(args, "scenario", "") or "",
                mode=getattr(args, "mode", "") or "",
                corner=getattr(args, "corner", "") or "",
                chip=getattr(args, "chip", "") or "",
                interface=getattr(args, "interface", "") or "",
                block=getattr(args, "block", "") or "",
                strict=bool(getattr(args, "strict", False)),
            )
            sta_proposal = analyze_sta_feedback(
                manifest,
                records,
                budget_report=report,
                manifest_path=manifest_path,
                feedback_path=", ".join(rfiles),
            )
        except StaFeedbackError as e:
            fatal(f"budget: {e}", code=2)

    crosscheck_report = None
    if getattr(args, "cross_check_rtl", False):
        if not rtl_fileset_path:
            fatal("budget: --cross-check-rtl requires --rtl-fileset JSON", code=2)
        from rta.engine.budget.rtl_crosscheck import cross_check_rtl
        crosscheck_report = cross_check_rtl(
            fs,
            tool=getattr(args, "tool", "auto") or "auto",
            tool_bin=getattr(args, "tool_bin", "") or "",
        )

    if args.format == "html":
        html_doc = render_budget_html(
            manifest,
            report,
            manifest_path=manifest_path,
            chip=getattr(args, "chip", "") or "",
            include_timestamp=getattr(args, "include_timestamp", False),
            waiver_report=waiver_report,
            gate_result=gate_result,
            sta_proposal=sta_proposal,
            crosscheck_report=crosscheck_report,
        )
        target_path = args.output
        if open_browser and not target_path:
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    suffix=".html",
                    prefix="rta_budget_",
                    delete=False,
                    encoding="utf-8",
                ) as tf:
                    tf.write(html_doc)
                    target_path = tf.name
            except OSError as e:
                fatal(f"cannot write temporary HTML report: {e}", code=2)
        else:
            out.write(html_doc)
            out.flush()
        if open_browser and target_path:
            webbrowser.open(Path(target_path).resolve().as_uri())
    elif args.format == "sarif":
        from rta.engine.budget.budget_sarif import build_budget_sarif_report

        sarif_doc = build_budget_sarif_report(
            manifest,
            report,
            manifest_path=manifest_path,
            waiver_report=waiver_report,
            gate_result=gate_result,
            sta_proposal=sta_proposal,
        )
        out.json_out(sarif_doc)
        out.flush()
    elif args.format == "json":
        payload = report.to_dict()
        if report.netlist_report is not None:
            payload["netlist_validation"] = report.netlist_report.to_dict()
        if getattr(report, "cdc_report", None) is not None and (
            check_cdc
            or report.cdc_report.strict_mode
            or report.cdc_report.findings
            or any(ic.driver_clock != ic.receiver_clock for ic in report.cdc_report.interface_checks)
        ):
            payload["cdc_validation"] = report.cdc_report.to_dict()
        if waiver_report is not None:
            payload["waivers"] = waiver_report.to_dict()
        if budget_diff is not None:
            payload["diff"] = budget_diff
        if gate_result is not None:
            payload["gate"] = gate_result
        if sta_proposal is not None:
            payload["sta_feedback"] = sta_proposal
        if crosscheck_report is not None:
            payload["rtl_crosscheck"] = crosscheck_report.to_dict()
        out.json_out(payload)
        out.flush()
    else:
        out.writeln(format_budget_report(report, fmt=args.format))
        if args.format == "text" and waiver_report is not None:
            out.writeln("-" * 72)
            out.writeln(
                f"  Waivers: active={waiver_report.active_count} "
                f"expired={waiver_report.expired_count} "
                f"stale={waiver_report.stale_count}"
            )
            for exp in waiver_report.expired:
                out.writeln(
                    f"  [EXPIRED WAIVER] {exp.get('id')} ({exp.get('rule_id')}) "
                    f"expired on {exp.get('expires_on', '')}"
                )
            for st in waiver_report.stale:
                out.writeln(
                    f"  [STALE WAIVER] {st.get('id')} ({st.get('rule_id')}) "
                    f"matched no active finding"
                )
        if args.format == "text" and gate_result is not None:
            out.writeln("-" * 72)
            out.writeln(
                f"  Budget Gate [{gate_result['policy']}]: {gate_result['result']} "
                f"(exit {gate_result['exit_code']})"
            )
            for rsn in gate_result.get("reasons", []):
                out.writeln(f"    - {rsn}")
        out.flush()

    if gate_result is not None:
        sys.exit(gate_result["exit_code"])
    sys.exit(0 if report.passed else 1)


# ── Subcommand: corners ──────────────────────────────────────────────────────

def cmd_corners(args):
    """Manage and inspect PVT corner presets."""
    from corner_manager import CORNER_PRESETS, corner_matrix, validate_corner

    out = OutputWriter(args.output)

    if args.action == "list":
        out.writeln(f"Available corner presets ({len(CORNER_PRESETS)}):")
        out.writeln()
        for name, corners in CORNER_PRESETS.items():
            if not corners:
                out.writeln(f"  {name}")
            else:
                out.writeln(f"  {name}  ({len(corners)} corners)")

    elif args.action == "show":
        name = args.preset_name
        corners = CORNER_PRESETS.get(name)
        if corners is None:
            # Try partial match
            matches = [k for k in CORNER_PRESETS if name.lower() in k.lower()]
            if len(matches) == 1:
                corners = CORNER_PRESETS[matches[0]]
                name = matches[0]
            elif len(matches) > 1:
                fatal(f"'{name}' matches multiple presets: {matches}")
            else:
                fatal(f"preset '{name}' not found. Use 'corners list' to see available.")

        out.writeln(f"Preset: {name}")
        out.writeln(f"Corners: {len(corners)}")
        out.writeln()

        for c in corners:
            out.writeln(f"  {c.name}")
            out.writeln(f"    Process: {c.process_type}  V={c.voltage:.2f}V  T={c.temperature:.0f}°C")
            out.writeln(f"    Op Cond: {c.operating_condition or '(none)'}")
            out.writeln(f"    Derate:  cell_early={c.derate_cell_early:.3f}  cell_late={c.derate_cell_late:.3f}")
            out.writeln(f"             net_early={c.derate_net_early:.3f}   net_late={c.derate_net_late:.3f}")
            out.writeln(f"    Uncertainty scale: {c.uncertainty_scale:.2f}")
            errors = validate_corner(c)
            if errors:
                for e in errors:
                    out.writeln(f"    ⚠  {e}")
            out.writeln()

    out.flush()


# ── Subcommand: analyze ──────────────────────────────────────────────────────

def cmd_analyze(args):
    """Analyze an SDC file (clock relations, or `all` for the full E2E run)."""
    if args.analysis_type == "clock-relations":
        _analyze_clock_relations(args)
    elif args.analysis_type == "all":
        _analyze_all(args)
    else:
        fatal(f"unknown analysis type: {args.analysis_type}")


def _analyze_all(args):
    """One-shot E2E: check + coverage + clock relations + interactions + readiness.

    Runs every deterministic engine over the same SDC (+ optional netlist) and
    emits a single combined result. Purely orchestration — the engine modules
    themselves are unchanged.
    """
    from checker import check_sdc
    import clock_relations as cr
    from coverage import parse_sdc_coverage

    try:
        text = args.file.read()
    except Exception as e:
        fatal(f"cannot read {args.file.name}: {e}")
    finally:
        args.file.close()

    ctx, design_note = _load_design_context(args)

    # 1. Checker (includes scope, interactions, readiness, coverage when ctx)
    check = check_sdc(text, context=ctx)
    # 2. Coverage (category gap analysis)
    cov = parse_sdc_coverage(text, args.file.name)
    # 3. Clock relations
    clock = cr.analyze_clock_relations(text)

    out = OutputWriter(args.output)

    if args.output.lower().endswith(".html"):
        _write_analyze_all_html(args, text, check, cov, clock, ctx)
        sys.exit(1 if check.errors else 0)

    if args.json:
        data = {
            "version": APP_VERSION,
            "file": args.file.name,
            "check": {
                "errors": [{"code": i.code, "msg": i.msg, "line": i.line} for i in check.errors],
                "warnings": [{"code": i.code, "msg": i.msg, "line": i.line} for i in check.warnings],
                "info": [{"code": i.code, "msg": i.msg} for i in check.info],
                "stats": check.stats,
                "analysis_scope": check.scope,
            },
            "coverage": {
                "score_pct": round(cov.score, 1),
                "total_present": cov.total_present,
                "total_items": cov.total_items,
                "missing": cov.total_missing,
            },
            "clock_relations": {
                "stats": clock.stats,
                "mismatches": [
                    {"code": m.code, "severity": m.severity, "clock_a": m.clock_a,
                     "clock_b": m.clock_b, "message": m.msg}
                    for m in clock.mismatches
                ],
                "missing_constraints": [
                    {"code": m.code, "severity": m.severity, "clock_a": m.clock_a,
                     "clock_b": m.clock_b, "message": m.msg}
                    for m in clock.missing_constraints
                ],
                "advisories": [
                    {"code": m.code, "severity": m.severity, "clock_a": m.clock_a,
                     "clock_b": m.clock_b, "message": m.msg}
                    for m in clock.advisories
                ],
            },
            "constraint_interactions": getattr(check, "interactions", {}) or {},
            "constraint_readiness": getattr(check, "readiness", {}) or {},
        }
        if ctx is not None:
            from design_coverage import analyze_coverage as analyze_design_coverage
            data["design_aware_coverage"] = analyze_design_coverage(text, ctx).summary()
        out.json_out(data)
    else:
        sep = "-" * 60
        out.writeln(f"Ṛta v{APP_VERSION} — Full Analysis (E2E)")
        out.writeln(f"File: {args.file.name}")
        if design_note:
            out.writeln(f"  {design_note}")
        out.writeln(sep)

        out.writeln(f"  Checker:    {len(check.errors)} errors, {len(check.warnings)} warnings, "
                    f"{len(check.info)} info")
        out.writeln(f"  Coverage:   {cov.score:.1f}%  ({cov.total_present}/{cov.total_items} items, "
                    f"{cov.total_missing} missing)")
        out.writeln(f"  Clocks:     {clock.stats.get('clocks', 0)} defined, "
                    f"{clock.stats.get('pairs', 0)} pairs, "
                    f"{clock.stats.get('mismatches', 0)} mismatches")
        _int = getattr(check, "interactions", {}) or {}
        _is = _int.get("summary", {})
        if _is:
            out.writeln(f"  Interactions: {_is.get('constraints_analyzed', 0)} analyzed, "
                        f"{_is.get('exact_duplicates', 0)} duplicates, "
                        f"{_is.get('overrides', 0)} overrides, "
                        f"{_is.get('definite_conflicts', 0)} conflicts")
        _rdy = getattr(check, "readiness", {}) or {}
        if _rdy.get("overall"):
            out.writeln(f"  Readiness:  {_rdy['overall']} (mode={_rdy.get('mode', 'SDC_ONLY')})")
            for dim, ev in sorted(_rdy.get("dimensions", {}).items()):
                out.writeln(f"    {dim.replace('_', ' '):<18} {ev.get('status', '—')}")
        out.writeln(sep)

        # Findings (most severe first)
        if check.errors:
            out.writeln("\nErrors:")
            for i in check.errors:
                ln = f" :{i.line}" if i.line else ""
                out.writeln(f"  [{i.code}]{ln} {i.msg}")
        if check.warnings:
            out.writeln("\nWarnings:")
            for i in check.warnings:
                ln = f" :{i.line}" if i.line else ""
                out.writeln(f"  [{i.code}]{ln} {i.msg}")
        if clock.mismatches:
            out.writeln("\nClock relation mismatches:")
            for m in clock.mismatches:
                out.writeln(f"  [{m.code}] {m.clock_a} vs {m.clock_b}: {m.msg}")
        if clock.missing_constraints:
            out.writeln("\nClock relation missing constraints:")
            for m in clock.missing_constraints:
                out.writeln(f"  [{m.code}] {m.clock_a} vs {m.clock_b}: {m.msg}")
        if clock.advisories:
            out.writeln("\nClock relation advisories:")
            for m in clock.advisories:
                out.writeln(f"  [{m.code}] {m.clock_a} vs {m.clock_b}: {m.msg}")
        out.writeln("\n  NOTE: constraint-readiness review, NOT an STA timing signoff.")

    out.flush()
    sys.exit(1 if check.errors else 0)


def _write_analyze_all_html(args, text, check, cov, clock, ctx):
    """Compose the one-shot E2E HTML report for `rta analyze all -o x.html`.

    Reuses the reporter's existing section helpers — this is presentation
    only; every number comes from the same engines the text/JSON paths use.
    """
    from reporter import esc, _page, _summary_metrics, _badge, _table, _issue_rows

    err_c, warn_c, info_c = len(check.errors), len(check.warnings), len(check.info)
    total = err_c + warn_c + info_c
    stats = check.stats or {}

    body = _summary_metrics([
        (str(total), "Total Issues", "blue"),
        (str(err_c), "Errors", "red"),
        (str(warn_c), "Warnings", "yellow"),
        (f"{cov.score:.0f}%", "Coverage", "green"),
    ])
    body += _badge(err_c, "Errors", "red") + _badge(warn_c, "Warnings", "yellow")

    # ── Issues ────────────────────────────────────────────────────────────────
    rows = _issue_rows(check.errors, "error", "ERROR")
    rows += _issue_rows(check.warnings, "warn", "WARNING")
    if args.verbose:
        rows += _issue_rows(check.info, "info", "INFO")
    table = _table(["Code", "Severity", "Message", "Rule"], rows) if rows else ""
    body += f"""<div class="section">
<div class="section-title">Issues</div>
{table if table else '<div class="empty-state">No issues found.</div>'}
</div>"""

    # ── Coverage (SDC category gaps) ─────────────────────────────────────────
    cat_rows = ""
    for cat in getattr(cov, "categories", []) or []:
        name = getattr(cat, "name", cat.get("name", "") if isinstance(cat, dict) else str(cat))
        present = getattr(cat, "present", cat.get("present", 0) if isinstance(cat, dict) else 0)
        total_c = getattr(cat, "total", cat.get("total", 0) if isinstance(cat, dict) else 0)
        cat_rows += f"<tr><td>{esc(str(name))}</td><td>{present}/{total_c}</td></tr>\n"
    body += f"""<div class="section">
<div class="section-title">Coverage — {cov.score:.1f}% ({cov.total_present}/{cov.total_items} items, {cov.total_missing} missing)</div>
{_table(["Category", "Present"], cat_rows) if cat_rows else '<div class="empty-state">No categories.</div>'}
</div>"""

    # ── Clock relations ──────────────────────────────────────────────────────
    # P1-2: mismatches / missing constraints / advisories are separate
    # semantic categories — each rendered under its own label, never merged
    # under a single "mismatches" heading.
    mm = clock.mismatches or []
    missing_mm = clock.missing_constraints or []
    adv_mm = clock.advisories or []

    def _cr_rows(items):
        return "".join(
            f"<tr><td>{esc(m.clock_a)}</td><td>{esc(m.clock_b)}</td><td><code>{esc(m.code)}</code></td><td>{esc(m.msg)}</td></tr>\n"
            for m in items
        )

    cr_html = ""
    if mm:
        cr_html += f"""<div class="section">
<div class="section-title">Clock Relation Mismatches ({len(mm)})</div>
{_table(["Clock A", "Clock B", "Code", "Message"], _cr_rows(mm))}
</div>"""
    if missing_mm:
        cr_html += f"""<div class="section">
<div class="section-title">Clock Relation Missing Constraints ({len(missing_mm)})</div>
{_table(["Clock A", "Clock B", "Code", "Message"], _cr_rows(missing_mm))}
</div>"""
    if adv_mm:
        cr_html += f"""<div class="section">
<div class="section-title">Clock Relation Advisories ({len(adv_mm)})</div>
{_table(["Clock A", "Clock B", "Code", "Message"], _cr_rows(adv_mm))}
</div>"""
    if not (mm or missing_mm or adv_mm):
        cr_html = '<div class="empty-state">No clock relation mismatches.</div>'
    body += f"""<div class="section">
<div class="section-title">Clock Relations — {clock.stats.get('clocks', 0)} clocks, {clock.stats.get('pairs', 0)} pairs</div>
{cr_html}
</div>"""

    # ── Constraint interactions ──────────────────────────────────────────────
    _int = getattr(check, "interactions", {}) or {}
    _is = _int.get("summary", {}) or {}
    if _is:
        stat_rows = "".join(
            f'<div class="stat-item"><span class="stat-key">{esc(str(k).replace("_", " ").title())}</span><span class="stat-val">{esc(v)}</span></div>'
            for k, v in sorted(_is.items())
        )
        body += f"""<div class="section">
<div class="section-title">Constraint Interactions</div>
<div class="stats-grid">{stat_rows}</div>
</div>"""

    # ── Constraint readiness ─────────────────────────────────────────────────
    _rdy = getattr(check, "readiness", {}) or {}
    if _rdy.get("overall"):
        dim_rows = "".join(
            f'<div class="stat-item"><span class="stat-key">{esc(d.replace("_", " ").title())}</span><span class="stat-val">{esc(ev.get("status", "—"))}</span></div>'
            for d, ev in sorted(_rdy.get("dimensions", {}).items())
        )
        body += f"""<div class="section">
<div class="section-title">Constraint Readiness — {esc(_rdy['overall'])} (mode={esc(_rdy.get('mode', 'SDC_ONLY'))})</div>
<div class="stats-grid">{dim_rows}</div>
</div>"""

    # ── Design-aware coverage (netlist given) ───────────────────────────────
    if ctx is not None:
        from design_coverage import analyze_coverage as analyze_design_coverage
        dc = analyze_design_coverage(text, ctx).summary()
        dc_rows = "".join(
            f'<div class="stat-item"><span class="stat-key">{esc(k.replace("_", " ").title())}</span><span class="stat-val">{esc(v)}</span></div>'
            for k, v in sorted(dc.items())
        )
        body += f"""<div class="section">
<div class="section-title">Design-Aware Coverage (top={esc(ctx.top_module)})</div>
<div class="stats-grid">{dc_rows}</div>
</div>"""

    html = _page(
        f"Full Analysis — {os.path.basename(args.file.name)}",
        f"Ṛta v{APP_VERSION} — check + coverage + clock relations + interactions + readiness",
        body,
    )
    with open(args.output, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"Written to {args.output}")
    _print_report_open_hint(args.output)


def _analyze_clock_relations(args):
    """Analyze clock pairs and detect set_clock_groups mismatches."""
    import clock_relations as cr

    try:
        text = args.file.read()
    except Exception as e:
        fatal(f"cannot read {args.file.name}: {e}")
    finally:
        args.file.close()

    ctx, design_note = _load_design_context(args)

    result = cr.analyze_clock_relations(text)

    # Netlist cross-check: reference-resolution findings on lines that define
    # a clock are the ones that matter most here (a broken clock source port).
    clock_net_findings = []
    if ctx is not None:
        from design_context import validate_design_references
        net_findings = validate_design_references(text, ctx)
        text_lines = text.splitlines()
        clock_net_findings = [
            f for f in net_findings
            if f.line and 0 < f.line <= len(text_lines)
            and "create_" in text_lines[f.line - 1] and "clock" in text_lines[f.line - 1]
        ]

    out = OutputWriter(args.output)

    if args.json:
        data = {
            "version": APP_VERSION,
            "file": args.file.name,
            "stats": result.stats,
            "clocks": [
                {"name": c.name, "period": c.period, "source": c.source_port,
                 "generated": c.is_generated, "virtual": c.is_virtual}
                for c in result.clocks
            ],
            # Release-gate remediation (B-C10-06 / B-C10-07): lexical syntax
            # findings and semantic disclosures are always present (possibly
            # empty) so a clean-looking result is a checked result.
            "diagnostics": list(result.diagnostics),
            "disclosures": list(result.disclosures),
            # P1-2/P1-7: stats.mismatches == len(mismatches),
            # stats.missing == len(missing_constraints) — always.
            "mismatches": [
                {"code": m.code, "severity": m.severity, "clock_a": m.clock_a,
                 "clock_b": m.clock_b, "specified": m.specified, "expected": m.expected,
                 "message": m.msg}
                for m in result.mismatches
            ],
            "missing_constraints": [
                {"code": m.code, "severity": m.severity, "clock_a": m.clock_a,
                 "clock_b": m.clock_b, "specified": m.specified, "expected": m.expected,
                 "message": m.msg}
                for m in result.missing_constraints
            ],
            "advisories": [
                {"code": m.code, "severity": m.severity, "clock_a": m.clock_a,
                 "clock_b": m.clock_b, "specified": m.specified, "expected": m.expected,
                 "message": m.msg}
                for m in result.advisories
            ],
            "pairs": [
                {"clock_a": p.clock_a, "clock_b": p.clock_b,
                 "inferred": p.inferred_relation, "reason": p.reason}
                for p in result.pairs
            ],
        }
        if clock_net_findings:
            data["netlist_check"] = {
                "top": ctx.top_module,
                "clock_source_issues": [
                    {"code": f.code, "line": f.line, "msg": f.msg}
                    for f in clock_net_findings
                ],
            }
        out.json_out(data)
    else:
        out.writeln(f"Ṛta v{APP_VERSION} — Clock Relations Analysis")
        out.writeln(f"File: {args.file.name}")
        if design_note:
            out.writeln(f"  {design_note}")
        out.writeln()
        # Release-gate remediation: lexical syntax findings + disclosures are
        # printed in both formats so text output cannot hide them either.
        for _d in result.diagnostics:
            out.writeln(f"  [SDC-000] {_d}")
        for _d in result.disclosures:
            out.writeln(f"  [{_d['code']}] {_d['severity'].upper()} {_d['message']}")
        out.writeln(f"  {'Clocks:':<24} {result.stats.get('clocks', 0)}")
        out.writeln(f"  {'Pairs:':<24} {result.stats.get('pairs', 0)}")
        out.writeln(f"  {'Synchronous:':<24} {result.stats.get('synchronous', 0)}")
        out.writeln(f"  {'Asynchronous:':<24} {result.stats.get('asynchronous', 0)}")
        out.writeln(f"  {'Physically Exclusive:':<24} {result.stats.get('physically_exclusive', 0)}")
        out.writeln(f"  {'Mismatches:':<24} {result.stats.get('mismatches', 0)}")
        out.writeln(f"  {'Missing Constraints:':<24} {result.stats.get('missing', 0)}")
        out.writeln(f"  {'Advisories:':<24} {result.stats.get('advisories', 0)}")
        out.writeln()

        # P1-2: each section label matches the semantic category. `mismatches`
        # holds warning-severity real conflicts; SDC-062 findings are missing
        # constraints, NEVER labeled as mismatches.
        if result.mismatches:
            out.writeln("Mismatches:")
            for m in result.mismatches:
                out.writeln(f"  [{m.code}] WARN  {m.clock_a} vs {m.clock_b}")
                out.writeln(f"          Specified: {m.specified}")
                out.writeln(f"          Expected:  {m.expected}")
                out.writeln(f"          {m.msg}")
                out.writeln()

        if result.missing_constraints:
            out.writeln("Missing Constraints:")
            for m in result.missing_constraints:
                out.writeln(f"  [{m.code}] INFO  {m.clock_a} vs {m.clock_b}")
                out.writeln(f"          Specified: {m.specified}")
                out.writeln(f"          Expected:  {m.expected}")
                out.writeln(f"          {m.msg}")
                out.writeln()

        if result.advisories:
            out.writeln("Advisories:")
            for m in result.advisories:
                out.writeln(f"  [{m.code}] INFO  {m.clock_a} vs {m.clock_b}")
                out.writeln(f"          Specified: {m.specified}")
                out.writeln(f"          Expected:  {m.expected}")
                out.writeln(f"          {m.msg}")
                out.writeln()

        # Netlist cross-check of clock source ports (only when a netlist was given)
        if clock_net_findings:
            out.writeln("Netlist check — clock source ports:")
            for f in clock_net_findings:
                ln = f" :{f.line}" if f.line else ""
                out.writeln(f"  [{f.code}]{ln} {f.msg}")
            out.writeln()

        if result.pairs and args.verbose:
            out.writeln("All Clock Pairs:")
            for p in result.pairs:
                out.writeln(f"  {p.clock_a:<20}  {p.clock_b:<20}  {p.inferred_relation:<22}  ({p.reason[:50]})")

        # Clock definitions
        if args.verbose:
            out.writeln("\nClock Definitions:")
            for c in result.clocks:
                gen = f"  gen={c.master_clock}/{c.divide_by}" if c.is_generated else ""
                virt = "  VIRTUAL" if c.is_virtual else ""
                out.writeln(f"  {c.name:<20}  period={c.period:<8}  port={c.source_port}{gen}{virt}")

    out.flush()


# ── Subcommand: rules ────────────────────────────────────────────────────────

def cmd_rules(args):
    """Look up rule codes from the Rules Registry."""
    out = OutputWriter(args.output)

    if args.action == "list":
        family = getattr(args, "family", "all") or "all"
        if family == "sdc":
            rules = get_all_rules()
        elif family == "iob":
            rules = get_all_iob_rules()
        elif family == "iob-engine":
            rules = get_iob_engine_rules()
        elif family == "iob-diagnostic":
            rules = get_iob_diagnostic_codes()
        else:
            rules = get_all_checks()

        # Filter by module
        if args.module:
            rules = [r for r in rules if r.module == args.module]

        # Filter by severity
        if args.severity:
            rules = [r for r in rules if r.severity == args.severity]

        # Search
        if args.search:
            q = args.search.lower()
            rules = [r for r in rules if q in r.code.lower() or q in r.short_name.lower() or q in r.description.lower()]

        counts = get_check_counts()
        if args.json:
            data = [
                {"code": r.code, "severity": r.severity, "name": r.short_name,
                 "family": get_check_family(r.code),
                 "module": r.module, "description": r.description, "added": r.added_version}
                for r in rules
            ]
            out.json_out(data)
        else:
            out.writeln(
                f"Ṛta v{APP_VERSION} — {PRODUCT_NAME}: "
                f"{counts['total_checks']} total checks "
                f"({counts['sdc_chg_rules']} SDC/CHG rules + "
                f"{counts['iob_engine_rules']} IOB engine rules + "
                f"{counts['iob_diagnostic_codes']} IOB diagnostic codes)"
            )
            if family != "all" or args.module or args.severity or args.search:
                filters = []
                if family != "all":
                    filters.append(f"family={family}")
                if args.module:
                    filters.append(f"module={args.module}")
                if args.severity:
                    filters.append(f"severity={args.severity}")
                if args.search:
                    filters.append(f"search='{args.search}'")
                out.writeln(f"  Showing {len(rules)} of {counts['total_checks']} (Filters: {', '.join(filters)})")
            out.writeln()
            out.writeln(f"  {'Code':<24} {'Sev':>7} {'Family':<15} {'Module':<18} {'Name'}")
            out.writeln(f"  {'-'*24} {'-'*7} {'-'*15} {'-'*18} {'-'*40}")
            for r in rules:
                fam = get_check_family(r.code)
                out.writeln(f"  {r.code:<24} {r.severity:>7} {fam:<15} {r.module:<18} {r.short_name}")

    elif args.action == "show":
        code = args.code.upper()
        rule = get_rule(code)
        if not rule:
            fatal(f"rule '{code}' not found. Use 'rules list' to see available.")
        fam = get_check_family(rule.code)
        if args.json:
            out.json_out({
                "code": rule.code,
                "severity": rule.severity,
                "name": rule.short_name,
                "family": fam,
                "description": rule.description,
                "why_matters": rule.why_matters,
                "fix": rule.fix,
                "module": rule.module,
                "added_version": rule.added_version,
                "reference_url": rule.reference_url,
            })
        else:
            out.writeln(f"  Code:       {rule.code}")
            out.writeln(f"  Family:     {fam}")
            out.writeln(f"  Severity:   {rule.severity}")
            out.writeln(f"  Name:       {rule.short_name}")
            out.writeln(f"  Module:     {rule.module}")
            out.writeln(f"  Added:      v{rule.added_version}")
            out.writeln(f"  Description: {rule.description}")
            out.writeln(f"  Why:        {rule.why_matters}")
            out.writeln(f"  Fix:        {rule.fix}")
            if rule.reference_url:
                out.writeln(f"  Reference:  {rule.reference_url}")

    out.flush()


# ── Subcommand: coverage ─────────────────────────────────────────────────────

def _load_design_context(args):
    """Parse optional --netlist or --netlist-manifest into a DesignContext; returns (ctx, note).

    Shared by check / coverage / analyze / report check so the netlist flags
    behave identically across commands (additive — the core parser module is
    never touched here).
    """
    netlist = getattr(args, "netlist", None)
    manifest = getattr(args, "netlist_manifest", "")
    netlist_files = []
    if netlist:
        netlist_files = netlist if isinstance(netlist, (list, tuple)) else [netlist]
    if netlist_files and manifest:
        for _fh in netlist_files:
            try:
                _fh.close()
            except Exception:
                pass
        fatal("cannot specify both --netlist and --netlist-manifest", code=2)
    if not netlist_files and not manifest:
        return None, ""
    if manifest:
        from design_context import load_netlist_manifest, NetlistManifestError
        try:
            ctx = load_netlist_manifest(manifest, encoding=getattr(args, "encoding", "auto") or "auto")
        except (NetlistManifestError, ValueError) as e:
            fatal(f"netlist manifest: {e}", code=2)
    else:
        _texts = []
        for _fh in netlist_files:
            try:
                _texts.append(_fh.read())
            except Exception as e:
                fatal(f"cannot read netlist {_fh.name}: {e}")
            finally:
                _fh.close()
        v_text = "\n".join(_texts)
        from design_context import parse_verilog
        outcome = parse_verilog(v_text, top=getattr(args, "top", "") or "")
        if outcome.errors:
            # N-2: malformed netlist is invalid input → exit 2.
            fatal(f"netlist: {outcome.errors[0]}", code=2)
        ctx = outcome.context
    counts = ctx.object_counts()
    note = (f"Design context: {ctx.top_module} "
            f"({counts['ports']} ports, {counts['instances']} instances)")
    return ctx, note


def cmd_coverage(args):
    """Analyze constraint coverage in an SDC file."""
    from coverage import parse_sdc_coverage

    try:
        text = args.file.read()
    except Exception as e:
        fatal(f"cannot read {args.file.name}: {e}")
    finally:
        args.file.close()

    ctx, design_note = _load_design_context(args)

    result = parse_sdc_coverage(text, args.file.name)
    # Optional design-aware port coverage (SDC-064..066) when a netlist is given.
    design_cov = None
    if ctx is not None:
        from design_coverage import analyze_coverage as analyze_design_coverage
        design_cov = analyze_design_coverage(text, ctx)

    out = OutputWriter(args.output)

    if args.json:
        data = {
            "version": APP_VERSION,
            "file": args.file.name,
            "score_pct": round(result.score, 1),
            "total_items": result.total_items,
            "total_present": result.total_present,
            "total_missing": result.total_missing,
            # P1-4: the trust meaning is part of the contract — coverage is a
            # presence gap-analysis, never a correctness verdict.
            "coverage_is_not_correctness": True,
            "categories": [
                {
                    "name": cat.name,
                    "score": round(cat.score, 1),
                    "covered": cat.covered,
                    "total": cat.total,
                    "missing": cat.missing,
                    "items": [
                        {"name": it.name, "present": it.present, "critical": it.is_critical, "detail": it.detail}
                        for it in cat.items
                    ],
                }
                for cat in result.categories
            ],
        }
        if design_cov is not None:
            data["design_aware"] = design_cov.summary()
            data["design_context"] = {
                "top": ctx.top_module,
                "ports": ctx.object_counts()["ports"],
                "instances": ctx.object_counts()["instances"],
            }
        out.json_out(data)
    else:
        out.writeln(f"Ṛta v{APP_VERSION} — Constraint Coverage Analysis")
        out.writeln(f"File: {args.file.name}")
        if design_note:
            out.writeln(f"  {design_note}")
        out.writeln()
        out.writeln(f"  Rule-category coverage: {result.score:.1f}%  ({result.total_present}/{result.total_items} items)")
        out.writeln(f"  Missing: {result.total_missing}")
        # Object coverage answers "how many real ports are constrained?" instead
        # of "how many checklist categories are present?" - the two can differ a
        # lot, and the object number is the one a signoff owner cares about.
        if design_cov is not None:
            _ds = design_cov.summary()
            _tot = sum(_ds[k]["total"] - _ds[k].get("exempt", 0) - _ds[k].get("not_applicable", 0)
                       for k in ("inputs", "outputs"))
            _cov = sum(_ds[k].get("constrained", 0) + _ds[k].get("partial", 0)
                       for k in ("inputs", "outputs"))
            _pct = (100.0 * _cov / _tot) if _tot else 0.0
            out.writeln(f"  Object coverage (ports): {_pct:.1f}%  ({_cov}/{_tot} constrained)")
        # P1-4: coverage is a presence gap-analysis, never a correctness
        # verdict — the standalone CLI must state it like every other surface.
        out.writeln("  Coverage is NOT correctness — a fully covered SDC can still have timing errors.")
        out.writeln("-" * 60)

        if args.missing_only:
            # Compact: only show missing items
            for cat in result.categories:
                missing = [it for it in cat.items if not it.present]
                if missing:
                    out.writeln(f"\n  {cat.icon} {cat.name}: {cat.score:.0f}%  ({cat.covered}/{cat.total})")
                    for item in missing:
                        crit = " *" if item.is_critical else ""
                        out.writeln(f"    [N] {item.name}{crit}")
                        if item.detail:
                            out.writeln(f"         {item.detail}")
        else:
            # Full output: show all categories
            for cat in result.categories:
                bar = _bar_chart(cat.score)
                out.writeln(f"\n  {cat.icon} {cat.name}: {cat.score:.0f}%  {bar}  ({cat.covered}/{cat.total})")
                for item in cat.items:
                    mark = "Y" if item.present else "N"
                    crit = " *" if item.is_critical and not item.present else ""
                    out.writeln(f"    [{mark}] {item.name}{crit}")
                    if item.detail:
                        out.writeln(f"         {item.detail}")

        # Design-aware port coverage (only when a netlist was supplied)
        if design_cov is not None:
            out.writeln("-" * 60)
            out.writeln("Design-aware port coverage (netlist supplied):")
            s = design_cov.summary()
            out.writeln(f"    inputs:  {_fmt_cov_bucket(s['inputs'])}")
            out.writeln(f"    outputs: {_fmt_cov_bucket(s['outputs'])}")
            out.writeln(f"    clocks:  {s['clocks']['defined']} defined, "
                        f"{s['clocks']['structurally_resolved']} structurally resolved")
            exc = s["exceptions"]
            out.writeln(f"    exceptions: {exc['total']} total "
                        f"(resolved={exc['objects_resolved']}, empty={exc['empty_collection']})")
            out.writeln("    coverage is NOT correctness — a fully covered design can still have timing errors.")

    out.flush()


def _bar_chart(pct: float, width: int = 20) -> str:
    """Simple ASCII bar chart: [████████░░░░░░░░░░░░]"""
    filled = int(pct / 100 * width)
    return "[" + "#" * filled + "." * (width - filled) + "]"


# ── Subcommand: web ───────────────────────────────────────────────────────────

def cmd_whats_new(args):
    """Print recent release notes so engineers can see what changed."""
    versions = list(RELEASE_NOTES)
    if not args.all:
        versions = versions[:3]
    for i, v in enumerate(versions):
        header = f"{PRODUCT_NAME} (Ṛta v{v}) — what changed"
        if i == 0:
            header += "  (latest)"
        print(header)
        bullets = RELEASE_NOTES[v]
        if not bullets:
            print("  (no release notes)")
        for b in bullets:
            print(f"  • {b}")
        print()
    if not args.all and latest_version() != APP_VERSION:
        print(f"You are on v{APP_VERSION}. Upgrade with:")
        print("  pip install -U rta-constraint-intelligence")
    elif latest_version() == APP_VERSION:
        print("You are up to date.")
    print("Full changelog: https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/CHANGELOG.md")


def cmd_web(args):
    """Print CLI migration notice for the retired workspace web UI."""
    import sys

    sys.exit(
        "Ṛta — the workspace web UI at :8501 has been retired.\n"
        "Use the deterministic CLI and self-contained HTML reports instead:\n\n"
        "    rta check design.sdc --format sarif -o results.sarif\n"
        "    rta budget report --manifest io_budget.json --format html -o budget_report.html\n\n"
        "(legacy/streamlit/app.py remains unmaintained for archival reference only)."
    )


# ── Subcommand: report ───────────────────────────────────────────────────────

def cmd_report(args):
    """Generate formatted signoff reports (HTML)."""
    from reporter import generate_check_report, generate_diff_report, generate_clock_report, generate_coverage_report

    if args.report_type == "check":
        from checker import check_sdc
        try:
            text = args.file.read()
        except Exception as e:
            fatal(f"cannot read {args.file.name}: {e}")
        finally:
            args.file.close()

        ctx, _ = _load_design_context(args)
        result = check_sdc(text, context=ctx)
        # Phase 12: optional readiness-diff section in the report when a
        # baseline snapshot is supplied (--baseline).
        diff_for_report = None
        if getattr(args, "baseline", ""):
            baseline_snap = _read_baseline(args.baseline)
            from readiness_diff import build_snapshot, diff_snapshots
            cur_snap = build_snapshot(result, context=ctx, source_name=args.file.name)
            diff_for_report = diff_snapshots(baseline_snap, cur_snap)
            if getattr(args, "gate", ""):
                from readiness_diff import evaluate_gate
                policy_data = None
                if args.gate == "CUSTOM":
                    if not getattr(args, "gate_policy", ""):
                        fatal("--gate CUSTOM requires --gate-policy FILE", code=2)
                    policy_data = _load_policy_file(args.gate_policy)
                diff_for_report["gate"] = evaluate_gate(
                    args.gate, baseline_snap, cur_snap, diff_for_report,
                    policy_data=policy_data)
        html = generate_check_report(result, args.file.name, verbose=args.verbose,
                                     readiness_diff=diff_for_report)
        _write_report(html, args.output)

    elif args.report_type == "diff":
        from constraint_diff import analyze_constraint_changes

        linked_v1 = _load_linked_files(getattr(args, "linked_v1", [])) if getattr(args, "linked_v1", None) else None
        linked_v2 = _load_linked_files(getattr(args, "linked_v2", [])) if getattr(args, "linked_v2", None) else None
        v1_name = getattr(args, "v1_name", None) or (getattr(args, "v1", None) and args.v1.name)
        v2_name = getattr(args, "v2_name", None) or (getattr(args, "v2", None) and args.v2.name)

        try:
            v1_text = args.v1.read()
            v2_text = args.v2.read()
        except Exception as e:
            fatal(f"cannot read diff files: {e}")
        finally:
            args.v1.close()
            args.v2.close()

        result = analyze_constraint_changes(v1_text, v2_text, linked_v1, linked_v2)
        html = generate_diff_report(result, v1_name or "", v2_name or "")
        _write_report(html, args.output)

    elif args.report_type == "clock-relations":
        import clock_relations as cr

        try:
            text = args.cr_file.read()
        except Exception as e:
            fatal(f"cannot read {args.cr_file.name}: {e}")
        finally:
            args.cr_file.close()

        result = cr.analyze_clock_relations(text)
        html = generate_clock_report(result, args.cr_file.name)
        _write_report(html, args.output)

    elif args.report_type == "coverage":
        from coverage import parse_sdc_coverage

        try:
            text = args.cov_file.read()
        except Exception as e:
            fatal(f"cannot read {args.cov_file.name}: {e}")
        finally:
            args.cov_file.close()

        result = parse_sdc_coverage(text, args.cov_file.name)
        ctx, design_note = _load_design_context(args)
        design_cov = None
        if ctx is not None:
            from design_coverage import analyze_coverage as analyze_design_coverage
            design_cov = analyze_design_coverage(text, ctx)
        html = generate_coverage_report(
            result,
            args.cov_file.name,
            design_cov=design_cov,
            design_note=design_note,
        )
        _write_report(html, args.output)

    else:
        fatal(f"unknown report type: {args.report_type}")


def _print_report_open_hint(output_path: str):
    """Print how to open a generated HTML report on the current platform."""
    if os.name == "nt":
        hint = f"start {output_path}"
    else:
        hint = f"open {output_path}"
    print(f"Open with: {hint}")


def _write_report(html: str, output_path: str):
    """Write HTML to file or stdout."""
    if output_path:
        try:
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(html)
        except OSError as e:
            fatal(f"cannot write report '{output_path}': {e}", code=2)
        print(f"Written to {output_path}")
        _print_report_open_hint(output_path)
    else:
        sys.stdout.reconfigure(encoding="utf-8") if hasattr(sys.stdout, "reconfigure") else None
        print(html)


# ── Subcommand: lint ─────────────────────────────────────────────────────────────

def cmd_lint(args):
    """Lint / reformat an SDC file.

    F-02 remediation: the documented contract (README + ``lint --help``) is

        rta lint design.sdc               # preview formatted output
        rta lint design.sdc --fix         # fix in-place
        rta lint design.sdc --check       # exit 1 if not clean
        rta lint design.sdc --output f    # write to file

    The no-flag mode is a PREVIEW: it must print the formatted text and never
    touch the input file. Only ``--fix`` writes in place; only ``-o`` writes
    to the named file. The previous implementation passed ``fix=not --check``
    with ``output_path=filepath`` even when no write was requested, so the
    "preview" silently overwrote its input.
    """
    from linter import lint_sdc_file

    filepath = args.file
    if not os.path.exists(filepath):
        fatal(f"file not found: {filepath}")

    # Which file (if any) may be written: -o target, or the input on --fix.
    # No-flag preview and --check write NOTHING.
    output_path = ""
    if args.output:
        output_path = args.output
    elif args.fix:
        output_path = filepath

    try:
        result = lint_sdc_file(
            filepath,
            fix=bool(output_path) and not args.check,
            output_path=output_path or None,
            encoding=getattr(args, "encoding", "auto") or "auto",
        )
    except InputEncodingError as e:
        fatal(f"cannot read '{filepath}': {e}", code=2)

    if args.check:
        for issue in result.issues:
            print(f"  {issue}")
        if result.warnings > 0:
            print(f"  {result.warnings} issue(s) found")
            sys.exit(1)
        print("  SDC file is lint-clean")
        return

    if args.output:
        print(f"Formatted SDC written to {args.output}")
    elif not args.fix:
        # Preview mode: formatted text to stdout; the input file is untouched.
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except AttributeError:
            pass
        if not result.formatted_text:
            # Formatting was skipped (no write target) — compute it for preview.
            from linter import lint_sdc
            preview = lint_sdc(result.original_text, fix=True)
            result.formatted_text = preview.formatted_text
        print(result.formatted_text or result.original_text)

    if result.issues:
        print(f"\n  Lint: {result.warnings} warning(s), {result.fixed} fix(es)", file=sys.stderr)


# ── Subcommand: convert ──────────────────────────────────────────────────────────

def cmd_convert(args):
    """Convert SDC to JSON or YAML."""
    from converter import sdc_to_json, sdc_to_yaml, parse_sdc

    try:
        text = args.file.read()
    except Exception as e:
        fatal(f"cannot read {args.file.name}: {e}")
    finally:
        args.file.close()

    # Release-gate remediation (B-C08-06 / M07 class): a file Tcl cannot parse
    # must not be silently serialized — the converter would fabricate structure
    # (a clock whose port field swallowed the rest of the file). Invalid input
    # → exit 2 with the lexical diagnostics, mirroring `check`/`netlist`.
    parsed = parse_sdc(text, args.file.name)
    if parsed.diagnostics:
        for d in parsed.diagnostics:
            print(f"  [SDC-000] {d}", file=sys.stderr)
        fatal(f"cannot convert '{args.file.name}': input is not valid SDC "
              f"(lexical syntax error — see diagnostics)", code=2)

    use_json = bool(getattr(args, "json", False))
    fmt = "json" if use_json else args.format
    if fmt == "yaml":
        output = sdc_to_yaml(text, args.file.name)
    else:
        output = sdc_to_json(text, args.file.name)

    if args.output:
        _write_output_file(args.output, output)
        print(f"Written to {args.output}")
    else:
        print(output)


# ── Subcommand: batch ────────────────────────────────────────────────────────────

def cmd_batch(args):
    """Batch process SDC files in a directory."""
    from batch_runner import batch_check, batch_report, batch_lint

    # N-6: a missing (or non-directory) batch path used to escape as an
    # uncaught FileNotFoundError traceback. It is invalid input → exit 2.
    if not os.path.isdir(args.directory):
        fatal(f"batch directory not found: {args.directory}", code=2)

    try:
        if args.batch_command == "check":
            summary = batch_check(args.directory, verbose=args.verbose)
        elif args.batch_command == "report":
            summary = batch_report(args.directory, args.report_type, output_dir=args.output_dir)
        elif args.batch_command == "lint":
            summary = batch_lint(args.directory, fix=args.fix)
        else:
            fatal(f"unknown batch command: {args.batch_command}")
    except (FileNotFoundError, NotADirectoryError) as e:
        fatal(f"batch input error: {e}", code=2)

    print(summary.print_summary())

    if summary.errors > 0:
        for r in summary.results:
            if r.status == "error":
                print(f"  ✗ {r.filepath}: {r.message}")
    sys.exit(1 if summary.errors > 0 else 0)


# ── Main CLI ─────────────────────────────────────────────────────────────────

class _DecodedTextFile(io.StringIO):
    """In-memory text stream carrying the source filename after BOM/locale decode."""

    def __init__(self, text: str, name: str) -> None:
        super().__init__(text)
        self.name = name


def _open_decoded_arg(val, encoding: str = "auto"):
    """Decode a CLI path argument using read_text_auto, exiting 2 on error."""
    if val is None or hasattr(val, "read"):
        return val
    path_str = str(val)
    if path_str == "-":
        return _DecodedTextFile(sys.stdin.read(), "<stdin>")
    try:
        text = read_text_auto(path_str, encoding=encoding)
    except FileNotFoundError:
        fatal(f"file not found: '{path_str}'", code=2)
    except (OSError, InputEncodingError) as exc:
        fatal(f"cannot read '{path_str}': {exc}", code=2)
    return _DecodedTextFile(text, path_str)


def _add_encoding_arg(subparser: argparse.ArgumentParser) -> None:
    subparser.add_argument(
        "--encoding",
        default="auto",
        metavar="ENC",
        help="Input text encoding (default: auto = UTF-8-SIG then system locale/cp1252 fallback)",
    )


def _add_netlist_args(subparser: argparse.ArgumentParser, netlist_help: str) -> None:
    """Register mutually exclusive --netlist / --netlist-manifest and --top."""
    group = subparser.add_mutually_exclusive_group()
    group.add_argument(
        "--netlist", "-n",
        default=None,
        action="append",
        metavar="FILE",
        help=netlist_help,
    )
    group.add_argument(
        "--netlist-manifest",
        default="",
        metavar="JSON",
        help="Optional JSON netlist manifest (DesignContext inventory) for design-aware analysis",
    )
    subparser.add_argument(
        "--top",
        default="",
        help="Top module name (required if netlist has multiple candidates)",
    )


def build_parser() -> argparse.ArgumentParser:
    # `rta` is the Ṛta entry point (the legacy `sdc-tools` name was dropped in
    # the rebrand). Help text follows the invoked name when run as `rta`.
    _invoked = os.path.basename(sys.argv[0]).replace(".exe", "")
    prog = _invoked if _invoked == "rta" else "rta"
    counts = get_check_counts()
    parser = argparse.ArgumentParser(
        prog=prog,
        description=f"{PRODUCT_NAME} — deterministic SDC constraint & SoC I/O-budget verification toolkit",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            Examples:
              rta check sample.sdc
              rta check sample.sdc --json
              rta check sample.sdc --junit --output results.xml
              rta generate --design MY_CHIP --clock clk=10.0:sys_clk > output.sdc
              rta diff old.sdc new.sdc
              rta corners list
              rta corners show "Classic 3-corner"
              rta analyze clock-relations input.sdc
              rta rules list --module checker
              rta rules show SDC-060
        """),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=(
            f"Ṛta v{APP_VERSION} — {PRODUCT_NAME} "
            f"({counts['total_checks']} checks: "
            f"{counts['sdc_chg_rules']} SDC/CHG rules + "
            f"{counts['iob_engine_rules']} IOB engine rules + "
            f"{counts['iob_diagnostic_codes']} IOB diagnostic codes)"
        ),
    )

    sub = parser.add_subparsers(dest="command", help="Available commands")

    # ── check ──
    p_check = sub.add_parser("check", help="Validate an SDC file", description="Parse and validate an SDC file, reporting errors, warnings, and best-practice suggestions. Exit codes: 0=no errors (warnings/info allowed), 1=blocker errors or --gate failed, 2=invalid input, 3=engine failure.")
    p_check.add_argument("file", help="Path to .sdc file")
    _add_encoding_arg(p_check)
    p_check.add_argument("--json", action="store_true", help="Output JSON")
    p_check.add_argument("--junit", action="store_true", help="Output JUnit XML (for CI)")
    p_check.add_argument("--output", "-o", default="", help="Write output to file instead of stdout")
    p_check.add_argument("--verbose", "-v", action="store_true", help="Show info items and stats")
    p_check.add_argument("--custom-rules", action="append", default=[], metavar="YAML", help="Path to custom rules YAML file (repeatable)")
    p_check.add_argument("--format", "-f", choices=["text", "csv", "markdown", "sarif"], default="text", help="Output format (default: text)")
    p_check.add_argument("--waivers", default="", metavar="FILE", help="Optional JSON/YAML waivers file keyed by deterministic finding ID")
    _add_netlist_args(
        p_check,
        "Optional Verilog netlist for design-aware validation (SDC-055..059) and constraint coverage (SDC-064..066); repeat --netlist for multi-file RTL",
    )
    # ── Readiness baseline / CI gate (Phase 12) ──
    p_check.add_argument("--save-baseline", default="", metavar="JSON",
                         help="Write a machine-readable readiness snapshot to this JSON file")
    p_check.add_argument("--baseline", default="", metavar="JSON",
                         help="Compare against a previously saved readiness baseline snapshot")
    p_check.add_argument("--gate", choices=["BLOCKERS_ONLY", "NO_READINESS_REGRESSION", "STRICT", "CUSTOM"],
                         default="", help="Opt-in CI quality gate. Exit codes: 0=pass, 1=gate failed, "
                         "2=invalid input, 3=engine failure. Never enabled by default.")
    p_check.add_argument("--gate-policy", default="", metavar="FILE",
                         help="Declarative CUSTOM policy file (JSON or YAML) — required when --gate CUSTOM. "
                         "Policies are inert data: they select which existing diff evidence fails the gate.")

    # ── generate ──
    p_gen = sub.add_parser("generate", help="Generate an SDC file", description="Generate a complete synthesis-ready SDC file from CLI parameters.")
    p_gen.add_argument("--design", "-d", default="MY_DESIGN", help="Design name (default: MY_DESIGN)")
    p_gen.add_argument("--clock", "-c", action="append", default=[], metavar="NAME=PERIOD[:PORT]", help="Add a clock, e.g. clk=10.0:sys_clk")
    p_gen.add_argument("--uncertainty", "-u", type=float, default=0.15, help="Clock uncertainty in ns (default: 0.15)")
    p_gen.add_argument("--sdc-version", default="2.2", help="SDC version (default: 2.2)")
    p_gen.add_argument("--operating-condition", default="", help="Operating condition name")
    p_gen.add_argument("--derate", action="store_true", help="Add AOCV timing derate")
    p_gen.add_argument("--ideal-reset", action="store_true", help="Add set_ideal_network + set_false_path on reset")
    p_gen.add_argument("--reset-port", default="rst_n", help="Reset port name (default: rst_n)")
    p_gen.add_argument("--propagated", action="store_true", help="Add set_propagated_clock")
    p_gen.add_argument("--scan", action="store_true", help="Add DFT scan mode case analysis")
    p_gen.add_argument("--scan-port", default="scan_mode", help="Scan port name (default: scan_mode)")
    p_gen.add_argument("--output", "-o", default="", help="Output file path")

    # ── diff ──
    p_diff = sub.add_parser("diff", help="Compare two SDC files (semantic diff)", description="Detect hidden changes between SDC versions with semantic constraint comparison, TCL variable resolution, and wildcard drift detection.")
    p_diff.add_argument("v1", help="First (older) SDC file")
    p_diff.add_argument("v2", help="Second (newer) SDC file")
    _add_encoding_arg(p_diff)
    p_diff.add_argument("--linked-v1", action="append", default=[], metavar="FILE", help="TCL file with V1 variable definitions (repeatable)")
    p_diff.add_argument("--linked-v2", action="append", default=[], metavar="FILE", help="TCL file with V2 variable definitions (repeatable)")
    p_diff.add_argument("--json", action="store_true", help="Output JSON")
    p_diff.add_argument("--output", "-o", default="", help="Write output to file")
    p_diff.add_argument("--verbose", "-v", action="store_true", help="Show V1/V2 text for changes")

    # ── corners ──
    p_corners = sub.add_parser("corners", help="List / inspect PVT corner presets", description="Manage and inspect predefined PVT timing corner collections.")
    p_corners.add_argument("action", choices=["list", "show"], help="list: available presets; show: preset details")
    p_corners.add_argument("preset_name", nargs="?", default="", help="Preset name to show (partial match OK)")
    p_corners.add_argument("--output", "-o", default="", help="Write output to file")

    # ── budget ──
    p_budget = sub.add_parser(
        "budget",
        help="Validate hierarchical SoC I/O timing budgets",
        description="Verify block-to-block and block-to-pad I/O delay budgets across scenarios or synthesize block .sdc templates.",
    )
    p_budget.add_argument(
        "action",
        nargs="?",
        choices=[
            "report", "cdc", "init-from-rtl", "update-from-sta",
            "approve", "reject", "owner", "history", "export-changes",
            "verify-governance", "keygen", "cross-check-rtl", "import-sta",
        ],
        default=None,
        help="Optional sub-action: report, cdc, init-from-rtl, update-from-sta, approve, reject, owner, history, export-changes, verify-governance, keygen, cross-check-rtl, import-sta",
    )
    p_budget.add_argument("manifest_pos", nargs="?", default="", metavar="MANIFEST",
                          help="Optional positional path to JSON/YAML I/O-budget manifest (or 'set'/'show' for 'owner')")
    p_budget.add_argument("extra_pos", nargs="?", default="", help=argparse.SUPPRESS)
    p_budget.add_argument("--manifest", "-m", default="", metavar="FILE",
                          help="Path to JSON/YAML I/O-budget manifest (required for import-sta and most budget sub-actions)")
    p_budget.add_argument("--feedback", default="", metavar="FILE",
                          help="Path to STA feedback JSON or raw PrimeTime/Tempus/OpenSTA timing report")
    p_budget.add_argument("--sta-report", action="append", default=[], metavar="FILE",
                          help="Repeatable path to PrimeTime, Tempus, or OpenSTA timing report for import-sta / update-from-sta")
    p_budget.add_argument("--sta-tool", choices=["auto", "primetime", "tempus", "opensta", "json"], default="auto",
                          help="STA report format for import-sta / update-from-sta (default: auto)")
    p_budget.add_argument("--interface", default="",
                          help="Optional interface name filter/disambiguator for STA report import")
    p_budget.add_argument("--block", default="",
                          help="Optional block name disambiguator for STA report import")
    p_budget.add_argument("--mode", default="",
                          help="Optional mode override (functional/scan) for STA report import")
    p_budget.add_argument("--corner", default="",
                          help="Optional corner override (e.g. ss_slow, ff_fast) for STA report import")
    p_budget.add_argument("--strict", action="store_true",
                          help="Fail (exit 2) on any unmapped STA path or parse warning")
    p_budget.add_argument("--proposal", default="", metavar="FILE",
                          help="Path to STA budget proposal JSON for approve, reject, or report")
    p_budget.add_argument("--current", action="store_true",
                          help="With approve: approve the manifest's current content (requires --manifest)")
    p_budget.add_argument("--confirm", "--yes", action="store_true", dest="confirm",
                          help="Explicit confirmation required to apply approved budget revisions")
    p_budget.add_argument("--approver", default="", help="Approver identifier for budget approve / owner set")
    p_budget.add_argument("--reviewer", default="", help="Reviewer identifier for budget reject")
    p_budget.add_argument("--reason", default="", help="Approval/ownership note or required rejection reason")
    p_budget.add_argument("--owner", default="", help="Budget owner identifier for 'budget owner set'")
    p_budget.add_argument("--required-approvers", "--approvers", default="", dest="required_approvers", metavar="LIST",
                          help="Comma-separated required approver identifiers for 'budget owner set'")
    p_budget.add_argument("--timestamp", default="", help="Optional ISO-8601 UTC timestamp for deterministic governance actions")
    p_budget.add_argument("--against", default="", metavar="FILE",
                          help="Optional baseline manifest for 'budget export-changes' comparison")
    p_budget.add_argument("--from-revision", type=int, default=None, help="Starting revision filter for 'budget export-changes'")
    p_budget.add_argument("--to-revision", type=int, default=None, help="Ending revision filter for 'budget export-changes'")
    p_budget.add_argument("--require-approvals", action="store_true",
                          help="Require approved status and matching approvals[] entry in 'budget verify-governance'")
    p_budget.add_argument("--fail-on-missing-owner", action="store_true",
                          help="Fail if manifest lacks 'owner' in 'budget verify-governance'")
    p_budget.add_argument("--fail-on-unapproved-change", action="store_true",
                          help="Fail if changed vs --base-ref without new matching approval in 'budget verify-governance'")
    p_budget.add_argument("--base-ref", default="", metavar="GIT_REF",
                          help="Base Git ref/SHA for change comparison in 'budget verify-governance'")
    p_budget.add_argument("--signing-key", default="", metavar="FILE",
                          help="Optional Ed25519 private signing key JSON/PEM for 'budget approve'")
    p_budget.add_argument("--key-id", default="", help="Optional key identifier for 'budget approve' / 'budget keygen'")
    p_budget.add_argument("--public-key", default="", metavar="KEY_OR_FILE",
                          help="Optional Ed25519 public key string or file for 'budget verify-governance'")
    p_budget.add_argument("--key-config", default="", metavar="FILE",
                          help="Optional governance key config JSON (defaults to .rta/governance_keys.json)")
    p_budget.add_argument("--require-signatures", action="store_true",
                          help="Require valid Ed25519 signatures on approvals in 'budget verify-governance'")
    p_budget.add_argument("--public-out", default="", metavar="FILE",
                          help="Optional output path for public key JSON in 'budget keygen'")
    p_budget.add_argument("--update-key-config", default="", metavar="FILE",
                          help="Register generated public key into repo key config JSON in 'budget keygen'")
    p_budget.add_argument("--seed", default="", metavar="FILE",
                          help="Optional seed I/O-budget JSON (or blocks SDC mapping) when running init-from-rtl")
    p_budget.add_argument("--sdc", action="append", default=[], metavar="FILE",
                          help="SDC file(s) used by init-from-rtl to derive real create_clock periods (repeatable)")
    p_budget.add_argument("--clock-period", action="append", default=[], metavar="NAME=NS",
                          help="Explicit clock period override in ns for init-from-rtl, e.g. clk=0.25 (repeatable)")
    p_budget.add_argument("--pad-block", action="store_true",
                          help="Opt-in for flat designs: synthesize 'pad_ring' boundary pseudo-block interfaces when RTL has no internal sub-blocks")
    _add_encoding_arg(p_budget)
    p_budget.add_argument("--format", "-f", choices=["text", "json", "csv", "html", "sarif"], default="text",
                          help="Output format (default: text)")
    p_budget.add_argument("--generate-sdcs", default="", metavar="DIR",
                          help="Synthesize clean block .sdc files from manifest into DIR")
    p_budget.add_argument("--per-scenario", action="store_true",
                          help="With --generate-sdcs, emit per-scenario subdirectories and budget_manifest.json")
    p_budget.add_argument("--scenario", default="",
                          help="Filter budget evaluation to a single scenario name")
    p_budget.add_argument("--require-scenarios", default="", metavar="LIST",
                          help="Comma-separated required scenarios or 'standard' for the 4-scenario matrix")
    p_budget.add_argument("--waivers", default="", metavar="FILE",
                          help="Optional JSON/YAML waivers file for budget findings")
    p_budget.add_argument("--save-baseline", default="", metavar="JSON",
                          help="Write a deterministic budget baseline snapshot to JSON")
    p_budget.add_argument("--baseline", default="", metavar="JSON",
                          help="Compare against a saved budget baseline snapshot")
    p_budget.add_argument("--gate", choices=["BLOCKERS_ONLY", "NO_REGRESSIONS", "STRICT"],
                          default="", help="CI regression gate for I/O budgets (exit 0=pass, 1=fail, 2=invalid)")
    p_budget.add_argument("--chip", default="",
                          help="Optional chip/design name shown in HTML report header")
    p_budget.add_argument("--include-timestamp", action="store_true",
                          help="Include UTC generation timestamp in HTML report header")
    p_budget.add_argument("--open", action="store_true",
                          help="Open generated HTML report in the default browser (requires --format html)")
    p_budget.add_argument("--output", "-o", default="", help="Write output to file instead of stdout")
    p_budget.add_argument("--check-cdc", action="store_true",
                          help="Run strict clock-domain and CDC-aware validation (clock relations, groups, async crossings, resets, scan mode)")
    p_budget.add_argument("--rtl-fileset", default="", metavar="JSON",
                          help="Optional real RTL fileset manifest (SystemVerilog sources, includes, macros, parameters)")
    p_budget.add_argument("--tool", choices=["auto", "surelog", "verilator", "primetime", "tempus", "opensta", "json"], default="auto",
                          help="Optional external RTL/STA tool selector (default: auto)")
    p_budget.add_argument("--tool-bin", default="", metavar="PATH",
                          help="Explicit path to external surelog or verilator binary for cross-check-rtl")
    p_budget.add_argument("--cross-check-rtl", action="store_true",
                          help="Include external RTL frontend cross-check section in budget report")
    p_budget.add_argument("--compare-manifest", default="", metavar="JSON",
                          help="Optional modeled netlist manifest to diff against real elaborated RTL")
    _add_netlist_args(
        p_budget,
        "Optional Verilog netlist to validate budget ports, pins, wildcards, and cross-block connectivity; repeat --netlist for multi-file RTL",
    )

    # ── analyze ──
    p_analyze = sub.add_parser("analyze", help="Analyze clock relations / constraints", description="Deep analysis of SDC content such as clock relation inference and mismatch detection.")
    p_analyze.add_argument("analysis_type", choices=["clock-relations", "all"], help="Type of analysis: clock-relations, or all (full E2E run)")
    p_analyze.add_argument("file", help="SDC file to analyze")
    _add_encoding_arg(p_analyze)
    p_analyze.add_argument("--json", action="store_true", help="Output JSON")
    p_analyze.add_argument("--output", "-o", default="", help="Write output to file")
    p_analyze.add_argument("--verbose", "-v", action="store_true", help="Show all clock pairs and definitions")
    _add_netlist_args(
        p_analyze,
        "Optional Verilog netlist — cross-checks clock source ports against real design objects",
    )

    # ── rules ──
    p_rules = sub.add_parser("rules", help="Look up rule and diagnostic codes from the unified catalog", description="Search, list, and inspect all SDC-NNN, CHG-XXX-NNN, and IOB-* rule/diagnostic codes with descriptions and engineering context.")
    p_rules.add_argument("action", choices=["list", "show"], help="list: all rules & diagnostics; show: single rule details")
    p_rules.add_argument("code", nargs="?", default="", help="Rule code, e.g. SDC-060 or IOB-001 (for show)")
    p_rules.add_argument("--family", choices=["all", "sdc", "iob", "iob-engine", "iob-diagnostic"], default="all", help="Filter by family: all, sdc, iob, iob-engine, iob-diagnostic")
    p_rules.add_argument("--module", "-m", default="", help="Filter by module: checker, mmc, clock_relations, constraint_diff, design_context, design_coverage, io_budget, netlist_validation, cdc_validation, rtl_netlist, rtl_crosscheck, governance, sta_adapters, sta_feedback")
    p_rules.add_argument("--severity", "-s", default="", help="Filter by severity: error, warning, info, fatal")
    p_rules.add_argument("--search", default="", help="Search text in code, name, description")
    p_rules.add_argument("--json", action="store_true", help="Output JSON")
    p_rules.add_argument("--output", "-o", default="", help="Write output to file")

    # ── web ──
    p_whats_new = sub.add_parser("whats-new", help="Show what changed in recent releases",
        description="Print the release notes for the latest versions of Ṛta, plus an upgrade hint if you are behind.")
    p_whats_new.add_argument("--all", action="store_true",
        help="Show the full changelog instead of the default 3 most recent releases")
    sub.add_parser("web", help="Notice that the workspace web UI has been retired",
                   description="Print how to use the Ṛta CLI and HTML report workflows (the workspace web UI has been retired).")

    # ── coverage ──
    p_cov = sub.add_parser("coverage", help="Analyze constraint coverage", description="Measure which constraint categories are covered vs. missing in an SDC file — gap analysis for signoff readiness.")
    p_cov.add_argument("file", help="SDC file to analyze")
    _add_encoding_arg(p_cov)
    p_cov.add_argument("--json", action="store_true", help="Output JSON")
    p_cov.add_argument("--missing-only", action="store_true", help="Show only missing items")
    p_cov.add_argument("--output", "-o", default="", help="Write output to file")
    _add_netlist_args(
        p_cov,
        "Optional Verilog netlist — design-aware port-level coverage (SDC-064..066) in addition to the category gap analysis",
    )

    # ── report ──
    p_report = sub.add_parser("report", help="Generate HTML signoff reports", description="Generate professional HTML signoff reports from checker, diff, or analysis results.")
    rsub = p_report.add_subparsers(dest="report_type", help="Report type")

    # report check
    p_rcheck = rsub.add_parser("check", help="SDC quality report")
    p_rcheck.add_argument("file", help="SDC file to report on")
    _add_encoding_arg(p_rcheck)
    p_rcheck.add_argument("--verbose", "-v", action="store_true", help="Include info-level items in report")
    p_rcheck.add_argument("--output", "-o", default="", help="Output HTML file")
    p_rcheck.add_argument("--baseline", default="", metavar="JSON",
                          help="Optional readiness baseline snapshot to include a Readiness Diff section")
    _add_netlist_args(
        p_rcheck,
        "Optional Verilog netlist — report includes design-aware findings (SDC-055..066)",
    )
    p_rcheck.add_argument("--gate", choices=["BLOCKERS_ONLY", "NO_READINESS_REGRESSION", "STRICT", "CUSTOM"],
                          default="", help="Optional CI gate verdict included in the report (requires --baseline)")
    p_rcheck.add_argument("--gate-policy", default="", metavar="FILE",
                          help="Declarative CUSTOM policy file — required when --gate CUSTOM")

    # report diff
    p_rdiff = rsub.add_parser("diff", help="SDC change impact report")
    p_rdiff.add_argument("v1", help="First (older) SDC file")
    p_rdiff.add_argument("v2", help="Second (newer) SDC file")
    _add_encoding_arg(p_rdiff)
    p_rdiff.add_argument("--v1-name", default="", help="Label for V1 (default: filename)")
    p_rdiff.add_argument("--v2-name", default="", help="Label for V2 (default: filename)")
    p_rdiff.add_argument("--linked-v1", action="append", default=[], metavar="FILE", help="TCL file with V1 variable definitions (repeatable)")
    p_rdiff.add_argument("--linked-v2", action="append", default=[], metavar="FILE", help="TCL file with V2 variable definitions (repeatable)")
    p_rdiff.add_argument("--output", "-o", default="", help="Output HTML file")

    # report clock-relations
    p_rcr = rsub.add_parser("clock-relations", help="Clock relations analysis report")
    p_rcr.add_argument("cr_file", metavar="file", help="SDC file to analyze")
    _add_encoding_arg(p_rcr)
    p_rcr.add_argument("--output", "-o", default="", help="Output HTML file")

    # report coverage
    p_rcov = rsub.add_parser("coverage", help="Constraint coverage analysis report")
    p_rcov.add_argument("cov_file", metavar="file", help="SDC file to analyze")
    _add_encoding_arg(p_rcov)
    p_rcov.add_argument("--output", "-o", default="", help="Output HTML file")
    _add_netlist_args(
        p_rcov,
        "Optional Verilog netlist — include design-aware port coverage (SDC-064..066)",
    )

    # ── lint ──
    p_lint = sub.add_parser("lint", help="Lint / reformat SDC file",
                            description="Reorganize and clean up SDC constraint files — consistent section ordering, spacing, and formatting.")
    p_lint.add_argument("file", help="SDC file path")
    _add_encoding_arg(p_lint)
    p_lint.add_argument("--check", action="store_true", help="Check mode: exit 1 if not lint-clean (no output)")
    p_lint.add_argument("--fix", action="store_true", help="Fix in-place (overwrite file)")
    p_lint.add_argument("--output", "-o", default="", help="Write formatted output to file")

    # ── convert ──
    p_conv = sub.add_parser("convert", help="Convert SDC to JSON/YAML",
                            description="Parse an SDC file and output structured JSON or YAML for tool integration.")
    p_conv.add_argument("file", help="SDC file path")
    _add_encoding_arg(p_conv)
    p_conv.add_argument("--format", "-f", default="json", choices=["json", "yaml"], help="Output format (default: json)")
    p_conv.add_argument("--json", action="store_true", help="Output JSON (alias for --format json)")
    p_conv.add_argument("--output", "-o", default="", help="Write output to file instead of stdout")

    # ── batch ──
    p_batch = sub.add_parser("batch", help="Batch process SDC files",
                             description="Run a command across all .sdc files in a directory.")
    bsub = p_batch.add_subparsers(dest="batch_command", help="Batch operation")

    p_batch_check = bsub.add_parser("check", help="Check all .sdc files in directory")
    p_batch_check.add_argument("directory", help="Directory containing .sdc files")
    p_batch_check.add_argument("--verbose", "-v", action="store_true", help="Show per-file details")

    p_batch_report = bsub.add_parser("report", help="Generate reports for all .sdc files")
    p_batch_report.add_argument("report_type", choices=["check", "coverage"], help="Report type")
    p_batch_report.add_argument("directory", help="Directory containing .sdc files")
    p_batch_report.add_argument("--output-dir", "-o", default="", help="Directory for generated reports")

    p_batch_lint = bsub.add_parser("lint", help="Lint all .sdc files in directory")
    p_batch_lint.add_argument("directory", help="Directory containing .sdc files")
    p_batch_lint.add_argument("--fix", action="store_true", help="Fix files in-place")

    return parser


_BUDGET_ACTION_HELP: dict[str, dict[str, object]] = {
    "report": {
        "summary": "Validate I/O timing budgets and render text, json, csv, html, or sarif report.",
        "required": ["--manifest"],
        "options": [
            "--manifest", "--format", "--output", "--open", "--chip", "--include-timestamp",
            "--scenario", "--require-scenarios", "--waivers", "--check-cdc",
            "--netlist", "--netlist-manifest", "--top", "--rtl-fileset", "--compare-manifest",
            "--cross-check-rtl", "--tool", "--tool-bin", "--baseline", "--save-baseline",
            "--gate", "--proposal", "--generate-sdcs", "--per-scenario", "--encoding",
        ],
        "example": "rta budget report --manifest io_budget.json --format html -o budget_report.html",
    },
    "cdc": {
        "summary": "Run strict clock-domain and CDC-aware validation on cross-clock budget interfaces.",
        "required": ["--manifest"],
        "options": ["--manifest", "--format", "--output", "--rtl-fileset", "--netlist", "--top", "--encoding"],
        "example": "rta budget cdc --manifest io_budget.json --rtl-fileset rtl_fileset.json",
    },
    "init-from-rtl": {
        "summary": "Elaborate RTL fileset and generate a structural + CDC-classified I/O-budget manifest.",
        "required": ["--rtl-fileset"],
        "options": ["--rtl-fileset", "--top", "--sdc", "--clock-period", "--seed", "--pad-block", "--output", "--encoding"],
        "example": "rta budget init-from-rtl --rtl-fileset rtl_fileset.json --sdc block.sdc -o io_budget.json",
    },
    "import-sta": {
        "summary": "Parse PrimeTime, Tempus, or OpenSTA timing reports against a required budget manifest into STA feedback JSON.",
        "required": ["--manifest", "--sta-report"],
        "options": ["--manifest", "--sta-report", "--sta-tool", "--interface", "--block", "--mode", "--corner", "--strict", "--format", "--output", "--encoding"],
        "example": "rta budget import-sta --manifest io_budget.json --sta-report opensta.rpt --strict -o sta_feedback.json",
    },
    "update-from-sta": {
        "summary": "Analyze STA feedback JSON ({'records': [...]}) and propose timing budget revisions without altering approved budgets.",
        "required": ["--manifest", "--feedback"],
        "options": ["--manifest", "--feedback", "--format", "--output", "--encoding"],
        "example": "rta budget update-from-sta --manifest io_budget.json --feedback sta_feedback.json -o proposed.json",
    },
    "approve": {
        "summary": "Approve and apply a proposed budget revision (requires explicit --confirm and records immutable history).",
        "required": ["--manifest", "--proposal", "--confirm", "--approver"],
        "options": ["--manifest", "--proposal", "--confirm", "--approver", "--reason", "--signing-key", "--key-id", "--timestamp", "--output", "--encoding"],
        "example": "rta budget approve --manifest io_budget.json --proposal proposed.json --confirm --approver sta-lead -o approved.json",
    },
    "reject": {
        "summary": "Reject a proposed budget revision with an explicit --reason while keeping the original budget intact.",
        "required": ["--manifest", "--proposal", "--reason"],
        "options": ["--manifest", "--proposal", "--reviewer", "--reason", "--timestamp", "--output", "--encoding"],
        "example": "rta budget reject --manifest io_budget.json --proposal proposed.json --reviewer sta-lead --reason \"margin too tight\" -o rejected.json",
    },
    "owner": {
        "summary": "Show or assign budget owner and required approvers ('owner set' / 'owner show').",
        "required": ["--manifest"],
        "options": ["--manifest", "--owner", "--required-approvers", "--approver", "--reason", "--timestamp", "--format", "--output", "--encoding"],
        "example": "rta budget owner set --manifest io_budget.json --owner soc-lead --required-approvers sta-lead,rtl-lead",
    },
    "history": {
        "summary": "Display the tamper-evident revision history and approval audit trail of a governed budget manifest.",
        "required": ["--manifest"],
        "options": ["--manifest", "--format", "--output", "--encoding"],
        "example": "rta budget history --manifest io_budget.json --format json",
    },
    "export-changes": {
        "summary": "Export auditable budget change diffs (vs --against baseline or across revision history).",
        "required": ["--manifest"],
        "options": ["--manifest", "--against", "--from-revision", "--to-revision", "--format", "--output", "--encoding"],
        "example": "rta budget export-changes --manifest io_budget.json --format csv -o changes.csv",
    },
    "verify-governance": {
        "summary": "Verify SHA-256 content_hash, entry_hash chain, required approvals, Ed25519 signatures, and Git base-ref diffs.",
        "required": ["--manifest"],
        "options": ["--manifest", "--require-approvals", "--fail-on-missing-owner", "--fail-on-unapproved-change", "--base-ref", "--require-signatures", "--public-key", "--key-config", "--format", "--output", "--encoding"],
        "example": "rta budget verify-governance --manifest io_budget.json --require-approvals --base-ref origin/main",
    },
    "keygen": {
        "summary": "Generate an Ed25519 signing keypair and optionally register the public key in .rta/governance_keys.json.",
        "required": ["--output"],
        "options": ["--key-id", "--output", "--public-out", "--update-key-config", "--encoding"],
        "example": "rta budget keygen --key-id sta-lead-2026 -o sta_lead.key.json --update-key-config .rta/governance_keys.json",
    },
    "cross-check-rtl": {
        "summary": "Cross-check internal RTL elaboration against an optional external SystemVerilog frontend (Surelog or Verilator).",
        "required": ["--rtl-fileset"],
        "options": ["--rtl-fileset", "--top", "--tool", "--tool-bin", "--format", "--output", "--encoding"],
        "example": "rta budget cross-check-rtl --rtl-fileset rtl_fileset.json --tool surelog -o rtl_crosscheck.json",
    },
}


def _maybe_print_budget_subaction_help(argv: list[str] | None, parser: argparse.ArgumentParser) -> bool:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if len(raw_argv) < 3 or raw_argv[0] != "budget":
        return False
    if "-h" not in raw_argv and "--help" not in raw_argv:
        return False
    action = raw_argv[1]
    meta = _BUDGET_ACTION_HELP.get(action)
    if meta is None:
        return False

    budget_parser = None
    for act in parser._actions:
        if isinstance(act, argparse._SubParsersAction):
            budget_parser = act.choices.get("budget")
            break
    if budget_parser is None:
        return False

    opt_lookup: dict[str, argparse.Action] = {}
    for act in budget_parser._actions:
        for opt in act.option_strings:
            opt_lookup[opt] = act

    req_flags = list(meta.get("required", []))  # type: ignore[arg-type]
    all_flags = list(meta.get("options", []))   # type: ignore[arg-type]
    req_set = set(req_flags)

    print(f"usage: rta budget {action} [options]\n")
    print(f"{meta['summary']}\n")
    if req_flags:
        print("required arguments:")
        for flg in req_flags:
            act = opt_lookup.get(flg)
            if act:
                opts = ", ".join(act.option_strings)
                mv = f" {act.metavar}" if act.metavar else (" VALUE" if act.nargs != 0 and act.const is not True else "")
                print(f"  {opts}{mv:<12}  [required] {act.help or ''}")
        print()
    print("options:")
    print("  -h, --help            Show this sub-action help message and exit")
    for flg in all_flags:
        if flg in req_set:
            continue
        act = opt_lookup.get(flg)
        if act:
            opts = ", ".join(act.option_strings)
            mv = f" {act.metavar}" if act.metavar else ""
            print(f"  {opts}{mv:<12}  {act.help or ''}")
    print(f"\nexample:\n  {meta['example']}")
    return True


def main(argv: list[str] | None = None):
    # Force UTF-8 on stdout/stderr so the Unicode brand (Ṛta) survives Windows
    # consoles and pipes with a non-UTF-8 locale (cp1252 etc.).
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    parser = build_parser()
    if _maybe_print_budget_subaction_help(argv, parser):
        sys.exit(0)
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        sys.exit(0)

    _enc = getattr(args, "encoding", "auto") or "auto"
    if args.command in ("check", "analyze", "coverage", "report", "convert"):
        if hasattr(args, "file"):
            args.file = _open_decoded_arg(args.file, encoding=_enc)
        for _attr in ("cr_file", "cov_file"):
            if hasattr(args, _attr):
                setattr(args, _attr, _open_decoded_arg(getattr(args, _attr), encoding=_enc))
    if args.command in ("diff", "report"):
        for _attr in ("v1", "v2"):
            if hasattr(args, _attr):
                setattr(args, _attr, _open_decoded_arg(getattr(args, _attr), encoding=_enc))
    if getattr(args, "netlist", None):
        args.netlist = [_open_decoded_arg(p, encoding=_enc) for p in args.netlist]

    # Dispatch
    dispatch = {
        "check": cmd_check,
        "generate": cmd_generate,
        "diff": cmd_diff,
        "corners": cmd_corners,
        "budget": cmd_budget,
        "analyze": cmd_analyze,
        "rules": cmd_rules,
        "coverage": cmd_coverage,
        "report": cmd_report,
        "web": cmd_web,
        "whats-new": cmd_whats_new,
        "lint": cmd_lint,
        "convert": cmd_convert,
        "batch": cmd_batch,
    }
    dispatch[args.command](args)


if __name__ == "__main__":
    main()