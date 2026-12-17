"""Release notes for the ``rta whats-new`` command.

This module ships inside the wheel, so ``rta whats-new`` works offline in
any environment — it does not need the git repo or a network connection.
Keep in sync with CHANGELOG.md: append the new version here on every
release (newest first).
"""

#: version -> list of bullet lines describing what changed in that release.
RELEASE_NOTES: dict[str, list[str]] = {
    "2.0.6": [
        "Top-Level Usability & Depth: text budget reports aggregate passing "
        "scenario checks per interface (tinyRocket 624 interfaces: 414 KB -> "
        "81.5 KB), clock-enable ports (`*_clk_en`) are no longer treated as "
        "clocks (SweRV resolves its real 1.75 ns `core_clock` instead of a "
        "defaulted 10 ns clock), and the web Budget tab gains a corner-matrix "
        "preview, severity/text finding filters, and results that persist "
        "across widget interactions.",
        "Governance & Cross-Check: `rta budget approve --manifest FILE "
        "--current --confirm` approves the manifest as it stands with the same "
        "audit trail, and the Verilator RTL cross-check now works on Windows "
        "(unescaped path separators in Verilator's AST JSON are repaired; "
        "demo design: 69.23% match, 0 critical).",
        "Scale Evidence: SweRV (159k-line / 6 MB Verilog, 219 ports, 3754 "
        "instances) yields 458 pad interfaces and 1832/1832 passing budget "
        "scenarios at the real 1.75 ns period.",
    ],
    "2.0.5": [
        "Web Console & Benchmarks: the Streamlit console gets the dark EDA-pro "
        "theme, a compact wrapped 14-tab bar, a Budget tab (manifest upload, "
        "4-corner MMMC, CDC option, JSON/CSV/HTML downloads, per-scenario SDC "
        "generation) and a Benchmarks tab; the Home catalog gains an I/O Budget "
        "card and card-to-tab navigation works again (`st.tabs` needs "
        "`on_change=\"rerun\"` and label state).",
        "Block-Level Depth: text reports aggregate identical findings with "
        "counts (`SDC-008 x361`), `-add_delay` is honored with "
        "replace-or-accumulate semantics (no more SCOPE-PARTIAL), object-level "
        "port coverage is reported next to the category checklist, `--netlist` "
        "is repeatable for multi-file RTL, batch summaries carry per-file top "
        "rule codes, and `samples/advanced_rules/` ships one fixture per "
        "SDC-150..157 guarded by tests.",
        "Rules & Discovery: the web Rules tab lists all 174 checks (was 118), "
        "and `site_discovery.py` finally has a real `--check` entry point "
        "instead of silently exiting 0.",
        "Performance & Robustness: linear-time source-line lookup and bisect "
        "based DFT line counting cut a 24k-line SDC check from 52s to 24.5s; "
        "a deterministic fuzzing suite found and fixed a ZeroDivisionError on "
        "zero-period clocks; the Streamlit extra is pinned below 2.0.",
    ],
    "2.0.4": [
        "Non-ANSI Verilog & `--pad-block` On-Ramp (`init-from-rtl`): parses "
        "non-ANSI body `input`/`output`/`inout` declarations and module-body "
        "parameters so cores like `aes_cipher_top` synthesize `pad_ring` "
        "interfaces and real SDC periods cleanly with `--pad-block` (never "
        "recommending `--pad-block` when it was already supplied).",
        "Opt-In CDC Defaults & Waiver Accuracy: `init-from-rtl` defaults to "
        "`\"cdc_validation\": false` so blocks without scan ports pass default "
        "budget closure (`exit 0`) while `--check-cdc` still enforces strict CDC "
        "checks; waived budget findings are explicitly `[WAIVED]`-annotated in "
        "text/JSON with consistent totals, and `--waivers` rejects `rule_id` vs "
        "`id` prefix mismatches (`exit 2`).",
    ],
    "2.0.3": [
        "Budget On-Ramp Precedence & Flat-Core Path (`init-from-rtl`): enforces "
        "`--clock-period > --sdc > --seed > default` period precedence with conflict "
        "warnings, retains exit 2 (`[IOB-SCHEMA]`) on flat 0-interface RTL while "
        "shipping `flat_seed_template.json` + opt-in `--pad-block` (`pad_ring`) mode.",
        "CLI Parity, Waivers, Schema Validation & Packaging Hygiene: unifies "
        "Safe-Tcl `[expr ...]` evaluation across `check`/`convert`/`diff`, emits "
        "deterministic budget finding `id`s (`rta/budgetFindingId/v1`) in text/JSON/CSV "
        "with full `--waivers` suppression, enforces `--netlist-manifest` "
        "`DesignContext` validation, wires sub-action `--help` for `rta budget "
        "<action>`, ships a CDC-clean `budget_demo/` + `sample_opensta.rpt`, "
        "analyzes `set_driving_cell -lib_cell/-pin`, emits ASCII SDC comments, and "
        "excludes `__pycache__`/`*.pyc` from wheels.",
    ],
    "2.0.2": [
        "Budget On-Ramp Correctness (`init-from-rtl`): flat RTL designs with zero "
        "resolved interfaces now fail closed (exit 2, `[IOB-SCHEMA]`) writing no "
        "output unless `--seed` supplies interfaces; real clock periods derive from "
        "`--sdc` (resolving Safe-Tcl variables like `$clk_period`), `--seed` "
        "blocks/clocks, or `--clock-period`, and any unverified fallback default "
        "is loudly flagged (`defaulted_clock_periods: true` + `stderr` warning).",
        "SystemVerilog Netlist Parsing & Encoding Tolerance: `check --netlist` "
        "and `coverage --netlist` now skip `#(...)` parameter lists, track sticky "
        "ANSI port directions (`input clk, resetn,`), ignore function/task ports, "
        "and support `--encoding` / PowerShell cp1252 fallback with clear diagnostics.",
    ],
    "2.0.1": [
        "Evaluation Correctness & Honesty Fixes: eliminates contradictory "
        "`FAIL ... 0 failed` budget summaries when non-timing (netlist/CDC/governance) "
        "checks fail, aligns all CLI/docs/discovery outputs with exit code 0 on "
        "warnings-only `rta check` (exit 1 on blocker errors or `--gate` failure), "
        "and ensures `rta generate` / `rta budget --generate-sdcs` outputs pass "
        "`rta check` with zero BLOCKERs.",
        "CLI Parity, Waivers & Bundled Packaging: adds `--json` on `rta convert`, "
        "`--netlist`/`--top` on `rta report coverage`, deterministic finding `id` "
        "(matching SARIF `rta/findingId/v1`) in `rta check --json` for `--waivers`, "
        "`utf-8-sig` BOM tolerance across all inputs, `"
        "`top`/`top_module` parity in RTL filesets, `rta-mcp --help` / `--version`, "
        "CLI migration notice for retired `rta web`, absolute URLs in PyPI README, "
        "and bundled `rta/examples/budget_demo/` inside the wheel.",
    ],
    "2.0.0": [
        "General Availability (GA) Release: promotes the frozen v2 feature set "
        "(Hierarchical SoC I/O-Budget Engine, 4-Corner MMMC Matrix, Real-RTL & "
        "Modeled-Netlist Connectivity, Type-Aware CDC Validation, Optional "
        "Surelog/Verilator Cross-Check, PrimeTime/Tempus/OpenSTA Report Adapters, "
        "Closed-Loop STA Feedback Proposals, SHA-256 Governance Audit Trails, and "
        "Optional RFC 8032 Ed25519 Approval Signing) with zero new dependencies "
        "and full backward compatibility for unsigned, non-governed manifests.",
        "CI Stability & Documentation Hardening: splits macOS (`macos-latest`, "
        "Python 3.11) into a non-blocking advisory workflow "
        "(`.github/workflows/ci-macos.yml`) to isolate GitHub hosted `arm64` "
        "runner queue delays from required Ubuntu/Windows checks, finalizes "
        "`v2.0.0` GA exit criteria in `docs/release/V2_BETA_RELEASE_CHECKLIST.md`, "
        "and reiterates that budget/governance/CI PASS never replaces full-chip "
        "STA or CDC signoff.",
    ],
    "2.0.0b3": [
        "Optional Ed25519 Approval Signing (`rta budget keygen`, "
        "`approve --signing-key`, `verify-governance --require-signatures`): "
        "zero-dependency RFC 8032 Ed25519 signing binds `proposal_hash` and "
        "budget `content_hash` into `.rta/governance_keys.json` verification, "
        "catching forged hashes while degrading cleanly when keys are absent.",
        "Reproducible Croc Governance Demo & CI Hardening: added offline demo "
        "`scripts/demo/governance_demo.py`, updated `.github/CODEOWNERS` with "
        "active `@RAMA-L7` owner routing and org-team migration instructions, "
        "and upgraded GitHub Actions workflows to Node 24 majors (`@v7`/`@v6`/`@v5`).",
    ],
    "2.0.0b2": [
        "Budget Governance & Audit Trail (`owner set/show`, `history`, "
        "`export-changes`): optional top-level governance metadata (`owner`, "
        "`required_approvers[]`, `approvals[]`, `revision`, `revision_history[]`, "
        "`change_reason`, `approval_status`, `approved_by`, `approved_at`, "
        "`content_hash`) with SHA-256 tamper detection, immutable history "
        "entries, double-approval blocking, stale/tampered proposal rejection, "
        "and HTML/JSON/CSV audit reports.",
        "CI Governance Enforcement (`rta budget verify-governance`, "
        "`.github/workflows/budget-governance.yml`, `CODEOWNERS.example`): "
        "recomputes content hashes, validates revision chains and approvals "
        "against `required_approvers`, detects unapproved Git `--base-ref` "
        "changes (degrading gracefully outside Git), skips legacy non-governed "
        "manifests cleanly, and blocks unapproved PR edits on GitHub.",
    ],
    "2.0.0b1": [
        "External RTL Cross-Check (`rta budget cross-check-rtl`): optional "
        "Surelog (preferred) and Verilator frontend integration (auto-selecting "
        "`--json-only` for Verilator >= 5.046 and legacy `--xml-only` for "
        "4.0..5.045) comparing internal RTL elaboration against external ASTs "
        "with CRITICAL / WARNING / INFO classification and HTML/JSON/text reports. "
        "Neither external tool is required for installation.",
        "Real STA Timing Report Import Adapters (`rta budget import-sta`): "
        "deterministic parsers for Synopsys PrimeTime, Cadence Tempus, and "
        "OpenSTA reports producing `sta_feedback.json` or directly feeding "
        "`rta budget update-from-sta` / `rta budget report --feedback`, with "
        "path-mapping coverage reporting, `--strict` unmapped/warning enforcement, "
        "and a 14-fixture regression corpus.",
    ],
    "2.0.0b0": [
        "Hierarchical SoC I/O-Budget Engine (`rta budget`): block-to-block and "
        "block-to-pad delay budget validation, SDC-vs-contract drift detection "
        "(IOB-001..IOB-007), and clean block SDC synthesis (`--generate-sdcs`).",
        "4-Scenario MMMC Matrix: standard functional/scan setup & hold corners "
        "(`functional_ss_slow`, `functional_ff_fast`, `scan_ss_slow`, "
        "`scan_ff_fast`), `--require-scenarios`, per-scenario SDC generation "
        "(`--per-scenario`), baseline snapshots, and CI gates (`--gate`).",
        "Real-RTL & Modeled-Netlist Validation: SystemVerilog RTL fileset "
        "elaboration (`--rtl-fileset`, `rta budget init-from-rtl`), modeled-manifest "
        "diffing (`--compare-manifest`, IOB-CMP-001..007), and cross-block "
        "connectivity checks (IOB-NET-001..006).",
        "Type-Aware CDC Validation (`rta budget cdc` / `--check-cdc`): clock "
        "relationships, clock groups, crossing types (`control`, `data`, "
        "`quasi_static`, `reset`, `scan`, `source_synchronous`, `custom`), reset "
        "synchronizers, scan isolation, and cross-domain consistency "
        "(IOB-CDC-001..006).",
        "Closed-Loop STA Feedback (`update-from-sta` / `approve` / `reject`): "
        "deterministic delay revision proposals preserving setup/hold margins "
        "with explicit `--confirm` approval workflow.",
        "Reports & CI Integrations: self-contained offline HTML reports, CSV, "
        "SARIF 2.1.0 (`--format sarif` for both `check` and `budget`), OpenSTA/"
        "Yosys netlist manifest exporters, structured `--waivers`, and "
        "sandboxed safe-Tcl preprocessing.",
    ],
    "1.5.12": [
        "Correctness: inline Tcl `[expr ...]` I/O delays are evaluated with "
        "Tcl-matching semantics (bounded, deterministic evaluator). False "
        "SDC-008/009 blockers on `[expr]`-style SDCs (the ORFS house style) "
        "are gone, and a genuinely violating delay is reported with its true "
        "value and ratio.",
        "Safety: `rta lint FILE` with no flags is a preview and never touches "
        "the input; only `--fix` writes in place and only `-o` writes the "
        "named file.",
        "Lint: Tcl variable definitions and `current_design` keep their "
        "evaluation order (lint output that stopped evaluating under Tcl is "
        "fixed), and repeated lint passes are idempotent (no banner accretion).",
        "Disclosure: malformed Tcl (unclosed bracket/brace, unterminated "
        "quote, dangling backslash) is reported as SDC-000 by `check`, "
        "surfaced by `analyze clock-relations`, and hard-fails `diff`/" 
        "`convert` (exit 2) instead of fabricating change lists or structure.",
        "Disclosure: a generated clock with no primary `create_clock` is "
        "reported consistently (SDC-049) by both `check` and "
        "`analyze clock-relations`; forward-referenced `$variables` are "
        "reported (SDC-050), never silently resolved.",
        "Fail-closed: custom-rule files that cannot be loaded are invalid "
        "input (exit 2); violated `severity: error` custom rules now count as "
        "errors (readiness + exit code); a CI gate refuses a baseline built "
        "by a different validator version (exit 2, with a regeneration reason); "
        "malformed Verilog netlists are rejected instead of becoming bogus "
        "design context; `rta generate`/`rta batch` invalid input exits 2 "
        "instead of a traceback.",
        "API/MCP: `rta_convert` rejects unsupported formats (no silent JSON "
        "coercion) and surfaces lexical syntax diagnostics (HTTP 422 / "
        "SDC_SYNTAX) instead of serializing an unparseable file.",
        "Docs: README `web` command row corrected (retired, exits 1).",
    ],
    "1.5.11": [
        "Context-Aware Constraint Analysis: key findings (SDC-008/021/027/"
        "036/150 and interaction findings such as SDC-068) now carry "
        "machine-readable relevant context with explicit states (RESOLVED / "
        "NOT_AVAILABLE / NOT_SUPPORTED / AMBIGUOUS / NOT_VALIDATED). Missing "
        "context is disclosed, never invented; no AI anywhere.",
        "CONTRACT NOTE (additive): CLI JSON findings include a new 'context' "
        "key, API issue objects include 'context', and HTML reports render an "
        "'Evidence:' line per contextual finding. Existing consumers ignoring "
        "unknown keys are unaffected.",
        "The workspace UI shows an 'Evidence & context' section per finding "
        "detail. Trust boundaries unchanged: coverage != correctness, "
        "coverage != completeness, READY != signoff.",
    ],
    "1.5.10": [
        "SDC-068 fix (external field feedback): value-first clock "
        "uncertainty ('set_clock_uncertainty 0.08 -hold ...') is now "
        "interpreted per analysis type — a setup and a hold uncertainty on "
        "the same clock are separate constraints, no longer misreported as "
        "an override. Same-type re-specification is still an override.",
        "SDC-021 fix (external field feedback): multicycle setup/hold "
        "pairing now canonicalizes endpoint expressions, so '[get_clocks "
        "CLK_A]' and '[get_clocks {CLK_A}]' match (including bit-select "
        "hierarchical names). Source/destination scope stays distinct; "
        "reversed or different scopes never satisfy each other.",
        "New external-feedback regression fixture "
        "samples/external_feedback_regression.sdc with automated tests "
        "capturing the reported patterns. Trust boundaries unchanged: "
        "coverage != correctness, coverage != completeness, READY != "
        "signoff.",
    ],
    "1.5.9": [
        "MCP server (rta-mcp): use the full deterministic engine from "
        "OpenCode, Claude Desktop/Code, Cursor, or any MCP client — 8 tools "
        "(analyze, lint, convert, generate, snapshot, diff, corners, rules) "
        "over stdio. Pure stdlib, offline capable, thin adapter over the "
        "frozen backend; the engine can never fake a PASS.",
        "New guides: docs/features/README-16-mcp-server.md (setup + tool "
        "catalog) and README-17-mcp-exercises.md (11 hands-on exercises "
        "for every tool using the samples/ files).",
    ],
    "1.5.8": [
        "After writing any HTML report the CLI now prints how to open it: "
        "'start report.html' on Windows, 'open report.html' on macOS/Linux.",
        "README documents the report-open hint and links the live surfaces.",
        "P1 corrections from the VLSI Engineering Acceptance report: consistent "
        "source line numbers on all checker findings (CLI/JSON/API), clock-relations "
        "output now separates mismatches from missing constraints with consistent "
        "stats, the SDC generator never emits a malformed set_operating_conditions "
        "line, coverage CLI discloses 'coverage is NOT correctness', the webui shows "
        "SDC-only category coverage, and the API rejects empty/missing SDC with "
        "HTTP 400 for analyze/lint/convert.",
        "Workspace UX rebuild: the tool now opens on a capability home with all "
        "19 features visible as cards (no More Tools), each with its own entry "
        "point; Quick Actions / global Import / Settings menus removed; sidebar "
        "is minimal with a full-app dark mode toggle; catalog cards are "
        "equal-height in a row-major grid; back navigation everywhere.",
    ],
    "1.5.7": [
        "rst_n (and reset_n / arst_n) reset trees are now detected by "
        "SDC-151/152/153 — previously the most common reset naming was "
        "silently invisible.",
        "Semantic diff now reports clock period increases (CHG-CK-006) and "
        "matches IO delay value changes as modifications (CHG-IO-001).",
        "New surfaces: business site (GitHub Pages), engineer test kit "
        "(engineer_test_kit/), workspace header nav to the business site.",
    ],
    "1.5.6": [
        "AOCV/POCV derate methodology rules: SDC-156 (flat derate on an "
        "advanced-node flow, info) and SDC-157 (flat + sigma derates mixed, info).",
    ],
    "1.5.5": [
        "DFT / scan-mode completeness: SDC-154 (scan enable without mode "
        "coverage) and SDC-155 (scan false path too broad).",
    ],
    "1.5.4": [
        "Async reset & CDC structural completeness: SDC-151 (unconstrained "
        "reset tree), SDC-152 (suspect blanket false path), SDC-153 (reset "
        "synchronizer input).",
    ],
    "1.5.3": [
        "Packaging fix: rationale lint shipped in the wheel (SDC-150).",
    ],
    "1.5.2": [
        "Rationale-comment linting (SDC-150): timing exceptions without an "
        "explanatory comment are flagged.",
    ],
    "1.5.1": [
        "One-shot 'rta analyze all' + netlist CLI parity, published to PyPI.",
    ],
}


def latest_version() -> str:
    """Return the newest version present in the notes (keys are newest-first)."""
    return next(iter(RELEASE_NOTES))


def notes_for(version: str) -> list[str]:
    """Return the bullet list for a version, or [] if unknown."""
    return RELEASE_NOTES.get(version, [])
