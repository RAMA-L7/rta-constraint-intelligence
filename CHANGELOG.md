# Changelog

All notable changes to Ṛta (formerly SDC Tools) are documented here.

## [2.0.6] - 2026-12-17

### Added - Top-Level Depth, Governance & Cross-Check

- **Web Budget tab depth (`legacy/streamlit/app.py`)**: results persist across widget interactions (session state), a corner-matrix preview (scenario/mode/corner/check), a findings table with severity and free-text filters, JSON/CSV/HTML downloads, and per-scenario block SDC generation.
- **`rta budget approve --current`**: approves the manifest's current content without an STA proposal (`--manifest FILE --current --confirm`), recording the same governance audit trail. Verified with `verify-governance --require-approvals` -> `VERIFIED`.
- **Verilator cross-check on Windows (`rta/engine/budget/rtl_crosscheck.py`)**: Verilator's AST JSON can contain unescaped Windows path separators; a single-pass repair keeps valid escape pairs intact and doubles only invalid ones. Real Verilator 5.053 run on the demo design: exit 0, 69.23% match, 0 critical, 9 warnings.

### Changed - Budget Reports & Clock Inference

- **Text aggregation**: passing scenario checks are grouped per interface once a report exceeds 24 results. tinyRocket (624 interfaces, 2496 checks): 414 KB / 2500 lines -> 81.5 KB / 628 lines (-80%). Failures keep full detail; `--format json`/`csv` unchanged.
- **Clock ports**: ports such as `dbg_bus_clk_en`, `dma_bus_clk_en`, `ifu_bus_clk_en` are clock enables, not clocks. SweRV now resolves `core_clock = 1.75 ns` from its own SDC instead of defaulting a `clk_sys` clock to 10 ns.
- **Scale evidence**: SweRV (159k-line / 6 MB Verilog, 219 ports, 3754 instances) -> 458 pad interfaces, 1832/1832 scenarios PASS at 1.75 ns; netlist parse 4.7 s, `init-from-rtl` 9.2 s.

### Fixed

- Verilator AST parse failure (`Invalid \escape`) on Windows path separators.

## [2.0.5] - 2026-12-17

### Added - Web Console, Benchmarks, Block-Level Depth

- **Web console redesign (`legacy/streamlit/app.py`)**: dark EDA-pro theme, compact wrapped 14-tab bar, fixed left offset (the collapsed sidebar no longer reserves 236px), readable text in uploaders/expanders/alerts/metrics/buttons, the red tab indicator hidden, hero text overlap removed, and the two hero CTAs normalized to the same size.
- **Budget tab**: manifest upload or paste with optional block SDC uploads, 4-corner MMMC scenario option, CDC toggle, metrics, text report and JSON/CSV/HTML downloads, plus per-scenario block SDC generation.
- **Benchmarks tab + page**: four real open-source cores with per-design check and budget results, linked from the Home catalog and the business site (`features/benchmarks.html`), backed by `benchmarks/real_design_evaluation_204/` (raw transcripts, sample reports, `reproduce.ps1`).
- **Rules tab**: now lists all 174 checks across 15 modules, including the IOB engine rules and diagnostics (was 118).
- **Home catalog**: I/O Budget card added; card-to-tab navigation repaired; stale "119 rules" corrected to "174 checks".
- **Advanced-rule fixtures (`samples/advanced_rules/`)**: one real fixture per `SDC-150..157` (netlist companions for 151/152/153), guarded by `tests/test_advanced_rule_fixtures.py`.
- **SDC fuzzing (`tests/test_sdc_fuzz.py`)**: 41 deterministic adversarial cases.

### Changed - Block-Level Reports, Coverage & Netlist Input

- **Finding aggregation**: text reports group identical findings by rule/line/message and print counts (`SDC-008 x361`), capped at 40 groups with a pointer to `--verbose`/`--json`; `--verbose` and JSON/SARIF keep every finding.
- **`-add_delay` honored**: input/output delays are evaluated per target/clock/edge with SDC replace-or-accumulate semantics; accumulated violations are reported once with `(accumulated over N commands)`.
- **Object coverage**: design-aware `rta coverage` prints `Object coverage (ports): X% (n/m constrained)` next to the category checklist score.
- **Multi-file netlist**: `--netlist` is repeatable for `check`, `coverage`, `analyze` and `budget`.
- **Batch rollup**: each batch file message includes its top rule codes (`SDC-008 x361, SDC-009 x331`).
- **Performance**: linear-time source-line index in the checker and bisect-based DFT line counting (24k-line SDC: 52.1s to 24.5s); 50k-instance netlist parses in 3.6s.
- **Discovery gate**: `scripts/docs/site_discovery.py` now implements `--check`/write for real.
- **Dependency pin**: `streamlit>=1.35,<2` in the `web`/`all` extras.
- Mobile layout media query for the console.

### Fixed

- **ZeroDivisionError** on clocks with period 0 during input/output delay ratio analysis (found by the new fuzz suite).
- Web console contrast/layout regressions listed above.

## [2.0.4] - 2026-12-16

### Fixed — Non-ANSI `--pad-block` Support, Opt-In CDC Defaults & Waiver Diagnostics

- **Non-ANSI Verilog & `--pad-block` Resolution (`rta/engine/budget/rtl_netlist.py`)**: parses body-level `input`/`output`/`inout` declarations (`_SvPortDeclItem`) and module-body parameters before evaluating port ranges/directions, making `--pad-block` work on `aes_cipher_top`-style non-ANSI multi-module Verilog cores with real `--sdc` period extraction; eliminates misleading `--pad-block` suggestions when `--pad-block` was already supplied.
- **Opt-In CDC Validation for Generated Manifests (`rta/engine/budget/rtl_netlist.py`, `rta/engine/budget/cdc_validation.py`, `rta/engine/budget/io_budget.py`, `docs/`)**: preserves explicit `"cdc_validation": false` on `init-from-rtl`-generated manifests across `serialize_budget_manifest_dict` so default budget closure runs (`rta budget`) exit `0` on blocks without DFT scan ports while `rta budget --check-cdc` still enforces strict CDC checks.
- **Waived Finding Annotations & Summary Consistency (`rta/engine/budget/io_budget.py`, `rta/cli/cli.py`)**: annotates waived budget findings with `[WAIVED]` + `(waived: <reason>)` in text output and `"waived": true` + `"waiver_reason"` in JSON `findings[]`, excludes waived findings from active `violations` (`violations = active_errors + warnings`), exposes `waived` & `total_findings` in JSON `summary`, keeps `(N total)` arithmetic consistent, and prints `Waivers: active=... expired=... stale=...` in text mode.
- **Waiver `rule_id` Prefix Mismatch Guard (`rta/engine/diff/waivers.py`)**: rejects waivers whose `rule_id` disagrees with a `SDC-`/`CHG-`/`IOB-` rule prefix in `id` (`WaiverError`, `exit 2`) instead of silently ignoring them.

## [2.0.3] — 2026-12-16

### Fixed — Clock-Period Precedence, Flat On-Ramp, Safe-Tcl Parity, Waivers & Packaging

- **Explicit Clock-Period Precedence (`rta/engine/budget/rtl_netlist.py`, `rta/cli/cli.py`)**: enforces `--clock-period > --sdc > --seed > default` when synthesizing manifests from RTL, so explicit `--sdc` periods (including Tcl variables) override stale `--seed` block periods instead of being overwritten by seed SDCs, while emitting `conflict` warnings to `warnings[]` and `stderr`.
- **Flat-Core Budget On-Ramp (`rta/examples/budget_demo/flat_seed_template.json`, `rta/engine/budget/rtl_netlist.py`, `rta/engine/budget/netlist_validation.py`)**: preserves fail-closed `exit 2` (`[IOB-SCHEMA]`) by default on flat 0-interface RTL, names `rta/examples/budget_demo/flat_seed_template.json` and `--pad-block` in the actionable error, and adds opt-in `--pad-block` (`pad_ring` pseudo-block, `pad_block_mode: true`) so single-module designs run cleanly downstream.
- **Safe-Tcl `[expr]` Parity Across Commands (`rta/engine/preprocess/sdc_preprocess.py`, `rta/tools/convert/converter.py`, `rta/engine/rules/checker.py`, `rta/cli/cli.py`)**: adds `collect_syntax_errors()` excluding informational `[expr] evaluated:` notes so `rta check`, `rta convert`, and `rta diff` agree (`exit 0`) on unbraced Tcl expressions such as `[expr $clk_period * $clk_io_pct]`.
- **Budget Waiver IDs & Suppression (`rta/engine/budget/io_budget.py`, `rta/engine/budget/budget_sarif.py`)**: unifies SARIF `rta/budgetFindingId/v1` onto `compute_budget_finding_id()`, emits deterministic `id`s across text (`id=...`), JSON (`findings[].id`), and CSV (`finding_ids`), and applies `--waivers` across both timing-scenario and non-timing findings.
- **Strict `--netlist-manifest` Schema Validation (`rta/engine/context/design_context.py`, `docs/reference/json-schema.md`)**: `DesignContext.from_inventory()` rejects invalid/non-inventory JSON files (requiring non-empty `top_module` plus at least one of `ports`, `instances`, `modules`, `nets`, `pins`) cleanly with `exit 2` in both `rta check` and `rta budget`, and documents the schema alongside `rtl_fileset.json`.
- **STA Import Contract & Sample OpenSTA Report (`rta/examples/budget_demo/sample_opensta.rpt`, `rta/cli/cli.py`, `docs/reference/json-schema.md`, `docs/features/README-19-budget.md`)**: documents `{"records": [...]}` for `update-from-sta`, clarifies that `import-sta --manifest` is required, and ships a working OpenSTA sample matching `budget_demo/io_budget.json`.
- **Wheel Hygiene & Bundled Demo Fixes (`pyproject.toml`, `rta/examples/budget_demo/`)**: excludes `__pycache__` and `*.pyc`/`*.pyo` from package data; updates `budget_demo/` with `rst_sync`, `scan_en`, and functional/scan SDC isolation so `rta budget --check-cdc` exits `0`.
- **Budget Sub-Action Help (`rta/cli/cli.py`)**: `rta budget <action> --help` now prints action-specific usage, required vs. optional flags, and runnable examples.
- **Generated SDC Cleanliness (`rta/engine/trust/support_boundary.py`, `rta/tools/generate/generator.py`, `rta/engine/budget/io_budget.py`)**: marks `set_driving_cell -lib_cell/-pin` as interpreted so generated SDCs report `0` `partially_analyzed`, and uses ASCII-only comment separators in generated `.sdc` headers for cp850/legacy console compatibility while preserving UTF-8 output.

## [2.0.2] — 2026-12-16

### Fixed — Budget On-Ramp Honesty, SV Netlist Port Parsing & Encoding Tolerance

- **`init-from-rtl` Empty-Interface Fail-Closed (`rta/engine/budget/rtl_netlist.py`, `rta/cli/cli.py`)**: stops exiting `0` with an unusable `"interfaces": []` manifest on flat single-module cores; exits `2` (`[IOB-SCHEMA]`) and writes nothing unless interfaces are resolved or supplied via `--seed <manifest.json>`.
- **Real Clock Period Extraction (`rta/engine/budget/rtl_netlist.py`, `rta/cli/cli.py`)**: derives clock and interface periods from `--sdc FILE` (including Safe-Tcl variable expansion via `preprocess_sdc`), `--seed` block SDCs/clocks, or `--clock-period NAME=NS`; eliminates silent `10.0 ns` interface defaults and sets `"defaulted_clock_periods": true` + `warnings[]` + `stderr` warning whenever an explicit period is absent.
- **SystemVerilog ANSI `#(...)` Port Resolution (`rta/engine/context/design_context.py`)**: skips `#(...)` parameter lists and `import` statements before parsing module ports, tracks sticky ANSI port directions (`input clk, resetn,`), excludes `function`/`task` internal ports, handles parameterized module instances `#(...)`, and preserves gate-level `.v` netlist parsing.
- **BOM & Windows/PowerShell Encoding Tolerance (`rta/engine/preprocess/text_io.py`, `rta/cli/cli.py`, `rta/engine/**`)**: reads SDC and JSON files with `utf-8-sig` -> strict locale/`cp1252` fallback (emitting a `stderr` notice), adds `--encoding <ENC>`, and exits `2` naming the invalid byte offset/hex value with a UTF-8 hint on undecodable/binary files.

## [2.0.1] — 2026-12-15

### Fixed — Evaluation Correctness, CLI Parity, BOM Tolerance & Bundled Demo

- **Budget Summary Consistency (`rta/engine/budget/io_budget.py`, `rta/engine/budget/budget_html.py`)**: reports `Timing Scenarios: X/Y passed, Z failed` separately from `Findings: A error(s), W warning(s)` and surfaces non-timing (`netlist`, `cdc`, `governance`) failure counts/violations across text, JSON, and HTML outputs so failing non-timing runs never contradict themselves (`"FAIL ... 0 failed"`).
- **Exit-Code Contract Alignment (`rta/cli/cli.py`, `README.md`, `docs/`, `rta/business-site/`)**: explicitly aligns CLI `--help`, documentation, `index.html`, `llms.txt`, and `llms-full.txt` to Option (b) (`0` clean or warnings-only on `rta check` without blocking `--gate`; `1` blocker `ERROR`s / `--gate` failure / budget or governance violation / `lint --check`; `2` invalid input or schema error; `3` engine error).
- **Generator/Checker Coherence (`rta/cli/cli.py`, `rta/engine/budget/io_budget.py`, `rta/engine/rules/checker.py`)**: scales fast-clock delays in `rta generate` (`min_period <= 1.5 ns`) to avoid `SDC-008`/`SDC-009` and marks synthesized `generate_budget_sdcs` single-direction templates as partial I/O-budget scaffolds (`SDC-005`/`SDC-006` downgraded to warning) so round-trip `generate -> check` produces zero BLOCKERs.
- **CLI Flag Parity (`rta/cli/cli.py`, `rta/tools/report/reporter.py`)**: adds `--json` alias to `rta convert` and `--netlist`/`--top`/`--netlist-manifest` (with unconstrained port listing in HTML) to `rta report coverage`.
- **UTF-8 BOM Tolerance (`rta/cli/cli.py`, `rta/engine/**`)**: reads all JSON, YAML, manifest, and SDC inputs with `encoding="utf-8-sig"` so Windows/PowerShell-written BOM files parse cleanly.
- **Unified RTL Fileset Schema (`rta/engine/budget/rtl_netlist.py`, `docs/reference/json-schema.md`)**: accepts both `"top"` and `"top_module"` across `init-from-rtl` and `cross-check-rtl`, and documents the complete fileset schema.
- **Finding IDs in JSON Output (`rta/cli/cli.py`)**: emits deterministic `id` (`compute_finding_id`, matching SARIF `rta/findingId/v1`) in `rta check --json` `errors[]`, `warnings[]`, and `info[]` for direct `--waivers` authoring without SARIF.
- **PyPI README Links (`README.md`)**: converts relative links to absolute GitHub/Pages URLs so links work cleanly on PyPI (`twine check` verified).
- **Bundled Wheel Example (`rta/examples/budget_demo/`, `pyproject.toml`)**: ships a complete self-contained RTL+SDC I/O-budget example inside the wheel with quickstart docs in `README.md`, `docs/GETTING_STARTED.md`, and `docs/features/README-19-budget.md`.
- **Retired `rta web` Notice (`rta/cli/cli.py`, `README.md`, `docs/features/README-11-cli-user-guide.md`)**: points retired `rta web` directly to `rta check` / `rta budget` CLI and HTML workflows instead of the unmaintained Streamlit UI.
- **`rta-mcp --help` & `--version` (`rta/api/mcp_server.py`)**: adds `argparse` handling so `rta-mcp --help` and `rta-mcp --version` exit `0` immediately without blocking on `stdin`.

## [2.0.0] — 2026-12-10

### General Availability (GA) — Feature-Frozen Stable Release

- **Promotes Ṛta v2.0 to GA (`2.0.0`)**: locks the frozen `v2.0.0-beta.3` feature surface across `pyproject.toml` (`Development Status :: 5 - Production/Stable`), `APP_VERSION`, `RELEASE_NOTES`, and `RELEASE_EVIDENCE.json`, preserving 100% backward compatibility for unsigned, non-governed manifests and v1 SDC workflows.
- **CI Reliability Split (`.github/workflows/ci.yml`, `.github/workflows/ci-macos.yml`)**: moves the single `macos-latest` (`Python 3.11`) test slot into a dedicated non-blocking advisory workflow (`CI (macOS Advisory)`, `continue-on-error: true`) so intermittent GitHub hosted `macos-arm64` 15-minute runner queue capacity timeouts never block required Ubuntu/Windows (`3.10–3.12`), `gate`, and `lint` checks on `main`.
- **GA Exit Criteria & Release Documentation (`docs/release/V2_BETA_RELEASE_CHECKLIST.md`, `docs/release/RELEASE_NOTES_v2.0.0.md`, `README.md`)**: documents GA readiness gates, optional Ed25519 signing defaults (`.rta/governance_keys.json` remains unpopulated by default), solo `@RAMA-L7` `CODEOWNERS` / `enforce_admins: false` org migration notes, macOS runner capacity limitations, and the explicit disclaimer that budget/CDC/governance/CI PASS never replaces full-chip STA or formal CDC signoff.

## [2.0.0-beta.3] — 2026-12-10

### Added — Cryptographic Approval Signing, CODEOWNERS & CI Hardening

- **Optional Ed25519 Asymmetric Approval Signing** (`rta/engine/budget/ed25519.py`, `rta/engine/budget/governance.py`, `rta/engine/budget/sta_feedback.py`, `.rta/governance_keys.json`):
  - Zero-dependency pure-Python RFC 8032 Ed25519 signing/verification (`rta budget keygen`, `rta budget approve --signing-key`, `rta budget verify-governance [--public-key] [--key-config] [--require-signatures]`).
  - Signs `proposal_hash` and budget `content_hash` (plus `approver`, `revision`, `approved_at`) at approval time; catches modified payloads even if hashes are recomputed locally (`IOB-GOV-SIG`), while degrading cleanly for unsigned manifests or absent public key configurations.
- **Active `.github/CODEOWNERS` & Org Migration Guidance** (`.github/CODEOWNERS`): replaced placeholder handles with repo owner `@RAMA-L7` for active PR Code Owner routing and added an explicit `TODO` block documenting GitHub organization team slugs (`@your-org/soc-sta-leads`, `@your-org/soc-cdc-leads`, `@your-org/release-maintainers`).
- **Node 24 Action Upgrades** (`.github/workflows/*.yml`, `.github/actions/rta-gate/action.yml`): upgraded `actions/checkout@v7`, `actions/setup-python@v7`, `actions/upload-artifact@v7`, `actions/configure-pages@v6`, `actions/upload-pages-artifact@v5`, and `actions/deploy-pages@v5` to eliminate Node 20 deprecation warnings.
- **One-Command Croc Governance Lifecycle Demo** (`scripts/demo/governance_demo.py`, `tests/test_governance_demo.py`):
  - Stages an isolated copy of the PULP Croc budget manifest and block SDCs offline, assigns ownership & required approvers, imports a simulated OpenSTA timing report (`import-sta --strict`), generates a hashed revision proposal, proves tampered proposal rejection (`exit 2`, `IOB-GOV-TAMPER`) and manual rejection retention, approves the valid proposal with audit trail entries, prints revision history and budget-change diffs, confirms `verify-governance` PASS (`VERIFIED`), degrades gracefully when Surelog/Verilator are absent, and emits deterministic `governance_demo_report.html`, `governance_demo_audit.json`, and `governance_demo_changes.csv` artifacts.

## [2.0.0-beta.2] — 2026-12-10

### Added — Budget Governance, Ownership & Audit Trail

- **Tamper-Evident Budget Governance Engine** (`rta/engine/budget/governance.py`):
  - Extended budget schema with optional top-level fields (`owner`, `required_approvers[]`, `approvals[]`, `revision`, `revision_history[]`, `change_reason`, `approval_status`, `approved_by`, `approved_at`, `content_hash`) while keeping legacy manifests 100% backward-compatible.
  - Added canonical SHA-256 `content_hash`, per-revision `entry_hash` + `previous_content_hash` chaining (`IOB-GOV-001`, `IOB-GOV-002`), and `proposal_hash` / `source_content_hash` integrity checks to detect unauthorized manual edits, stale proposals (`IOB-GOV-STALE`), tampered proposals (`IOB-GOV-TAMPER`), double approvals (`IOB-GOV-DOUBLE-APPROVAL`), and unauthorized approvers (`IOB-GOV-APPROVER`).
- **Governance CLI Subcommands** (`rta/cli/cli.py`, `rta/engine/budget/sta_feedback.py`):
  - `rta budget owner set` / `rta budget owner show` for ownership and required-approver assignment with immutable revision entries.
  - Hardened `rta budget approve` / `rta budget reject` to record approver, timestamp, `proposal_hash`, `content_hash`, immutable `revision_history[]` & `approvals[]` entries, and retain original budgets on rejection.
  - `rta budget history` and `rta budget export-changes` (with optional `--against`, `--from-revision`, `--to-revision`) across `text`, `json`, `csv`, and offline `html` outputs.
  - `rta budget verify-governance` (`--require-approvals`, `--fail-on-missing-owner`, `--fail-on-unapproved-change`, `--base-ref <git-ref>`, `--format {text,json}`) to verify `content_hash`, `revision_history` `entry_hash` chains, `approvals[]` (`proposal_hash` + `content_hash`), `required_approvers`, `approval_status`, and Git base-ref diffs (exiting `0` valid/skipped, `1` governance violation, `2` schema/input error, and degrading gracefully outside Git repositories).
- **CI Workflow & CODEOWNERS Guidance** (`.github/workflows/budget-governance.yml`, `docs/governance/CODEOWNERS.example`): added `pull_request` governance verification workflow uploading JSON report artifacts plus example CODEOWNERS + branch-protection guidance for interface/STA owners.
- **Governance & Change Diff Reports** (`rta/engine/budget/budget_html.py`, `rta/engine/budget/io_budget.py`):
  - Added Governance Status, Revision History, Approval Audit Trail, and Budget-Change Diff sections across HTML, JSON, CSV (for governed manifests), and text reports without affecting legacy outputs or claiming STA/CDC signoff equivalence.
- **Tests** (`tests/test_budget_governance.py`): added unit and CLI coverage for backward compatibility, owner assignment, proposal approval, double-approval blocking, tampered/stale proposal rejection, rejection reasons, revision history, content-hash mismatch detection, and governance/diff report generation.

## [2.0.0-beta.1] — 2026-12-09

### Added — Post-Release Hardening & External RTL Cross-Check

- **External SystemVerilog Cross-Check (`rta budget cross-check-rtl`)** (`rta/engine/budget/rtl_crosscheck.py`):
  - Optional Surelog (preferred) and Verilator frontend integration without adding required install dependencies; automatically selects `--json-only` (`.tree.json` + `.meta.json`) for Verilator `>= 5.046`, `--xml-only` for legacy Verilator `4.0..5.045`, and rejects `< 4.0` with `[IOB-XCHK-UNSUP-VER]`, recording tool name, version, invocation mode, output files, and parser limitations.
  - Compares internal elaboration against external ASTs across module count, instance hierarchy, port directions, bus ranges, net connectivity, generated instance names, and unsupported SV constructs.
  - Classifies discrepancies cleanly (`CRITICAL`: endpoint/connectivity mismatch; `WARNING`: hierarchy/naming/bus-range mismatch; `INFO`: unsupported construct/parser limitation) with computed match rate and actionable remediation.
  - Adds self-contained HTML and JSON report sections (`--format html|json|text` or `--cross-check-rtl` inside `rta budget report`).
  - Returns exit `2` with actionable installation instructions and a full JSON/HTML report containing internal elaboration stats when the requested external tool is unavailable.
- **Internal Bus-Range Inventory** (`rta/engine/budget/rtl_netlist.py`): populated `RtlContextInfo.module_port_ranges` across evaluated sub-module ports for parameter-aware bus width cross-checking.
- **Synthetic & CLI Tests** (`tests/test_rtl_crosscheck.py`): added unit/CLI tests covering hierarchy, generate-for loops, parameterized modules, bus connections, conditional generates, missing modules, unknown instances, Verilator XML parsing, and external tool unavailability.
- **Real STA Timing Report Import Adapters** (`rta/engine/budget/sta_adapters.py`, `rta budget import-sta`): added deterministic parsers for Synopsys PrimeTime (`report_timing`), Cadence Tempus (`report_timing`), and OpenSTA (`report_checks`) converting raw STA paths directly into validated `sta_feedback.json` or directly feeding `rta budget update-from-sta` / `rta budget report --feedback`.
- **STA-Report Regression Corpus & Strict Mode** (`tests/fixtures/sta_reports/`, `tests/test_sta_corpus.py`, `rta budget import-sta --strict`): added multi-tool/multi-style regression fixtures with `manifest.yaml`, structured coverage reporting (`parsed_reports`, `mapped_paths`, `unmapped_paths`, `warnings`, `unsupported_constructs`), actionable file/line/tool/scenario/interface/port diagnostics, and `--strict` failure mode (exit `2` on unmapped paths or parse warnings).

## [2.0.0-beta] — 2026-12-09

### Added — Hierarchical SoC I/O-Budget Engine, MMMC, CDC & Reproducible Croc E2E

- **Hierarchical I/O-Budget Engine (`rta budget`)** — validates block-to-block and block-to-pad `set_output_delay`/`set_input_delay` contracts, detects SDC-vs-contract drift (`IOB-001`..`IOB-007`), and synthesizes clean per-block `.sdc` templates (`--generate-sdcs`).
- **4-Scenario MMMC Matrix** — standard setup/hold corners (`functional_ss_slow`, `functional_ff_fast`, `scan_ss_slow`, `scan_ff_fast`), `--require-scenarios`, `--per-scenario` SDC emission, budget baseline snapshots (`--save-baseline`), and CI gates (`--gate {BLOCKERS_ONLY,NO_REGRESSIONS,STRICT}`).
- **Real-RTL & Modeled-Netlist Structural Validation** — SystemVerilog RTL fileset elaboration (`--rtl-fileset`, `rta budget init-from-rtl`), modeled-manifest diffing (`--compare-manifest`, `IOB-CMP-001`..`007`), and cross-block connectivity checks (`IOB-NET-001`..`006`).
- **Crossing-Type-Aware CDC Validation (`rta budget cdc` / `--check-cdc`)** — validates clock domain relationships, `set_clock_groups`, explicit `crossing_type` contracts (`control`, `data`, `quasi_static`, `reset`, `scan`, `source_synchronous`, `custom`), reset synchronizers, scan isolation, and cross-domain consistency (`IOB-CDC-001`..`006`).
- **Closed-Loop STA Feedback (`update-from-sta` / `approve` / `reject`)** — deterministically proposes budget delay revisions preserving configured margins; requires explicit `--confirm` approval before updating approved manifests.
- **Reports & Pre-STA Tooling** — self-contained offline HTML reports (`--format html`, `--open`, `--include-timestamp`), CSV reports, SARIF 2.1.0 (`--format sarif` for `check` and `budget`), OpenSTA/Yosys manifest exporters (`scripts/`), structured `--waivers`, sandboxed safe-Tcl preprocessing, and reproducible PULP Croc end-to-end demo (`scripts/demo_croc_e2e.py`).

### Fixed — Release-Readiness Hardening

- Added missing root shim modules (`io_budget`, `sta_feedback`, `waivers`) to `pyproject.toml` `[tool.setuptools] py-modules` and widened the packaging shim test in `rta/tests/test_evidence.py` so installed CLI console scripts (`rta budget`, `rta check --waivers`) never fail with `ModuleNotFoundError`.
- Added `tool_version` and `chip` stale-baseline rejection (exit `2`) to `rta budget --baseline --gate`.
- Updated `SARIF_SCHEMA` to the live OASIS SARIF 2.1.0 Errata 01 schema URL and fixed `rta.engine.budget.budget_sarif` registry fallback import.
- Synchronized package metadata, `APP_VERSION`, `RELEASE_NOTES`, and `RELEASE_EVIDENCE.json` to `2.0.0b0`.

### Included from `feat/mcp-multi-source`

- **MCP multi-source: advisory context sources (14 tools total)** (`rta/sources/`, `rta/api/access.py`) behind deny-by-default role controls (`RTA_MCP_ROLE`, `RTA_MCP_ALLOW_MUTATIONS=1`).

*(Note: Budget PASS, CDC PASS, and CI gate PASS validate contract consistency, structural connectivity, and crossing classification only; they never substitute for full STA signoff or formal CDC signoff.)*

## [Unreleased]

### Added — MCP multi-source: advisory context sources (14 tools total)

The MCP server gains six **advisory context-source** tools around the eight
frozen engine tools — 14 tools total. Sources supply context only; they cannot
produce or change a verdict.

- **`rta/sources/`** — a local documentation corpus (`corpus`), a GitHub issue
  tracker (`github`), and an owned SQLite store of recorded runs (`store`),
  behind one adapter envelope (`ok` / `degraded` / `cached` / `fetched_at` /
  `error` / `note`).
- **Six new tools** — `rta_sources_health` (configuration, breaker state, cache
  stats, active role; never calls the network), `rta_source_docs_search`,
  `rta_source_issues_search`, `rta_source_store_query`,
  `rta_source_store_record` (the only mutating tool), and `rta_investigate`
  (engine payload plus matching docs and issues in one call).
- **`rta/api/access.py`** — deny-by-default role boundary (`reader` <
  `engineer` < `maintainer`); an unset or unrecognised `RTA_MCP_ROLE` falls
  back to `reader`; a tool listed in no role is allowed for nobody; mutations
  additionally require `RTA_MCP_ALLOW_MUTATIONS=1`. A denied call returns
  `isError: true` with `code: "FORBIDDEN"` naming the required role, and is
  recorded in the audit trail.
- **Reliability policy** — per-source timeout, retry, circuit breaker, and
  cache controls, all environment-configurable (`RTA_SOURCE_*`); auth/quota
  failures deliberately do not trip the breaker.
- **No new runtime dependencies** — stdlib `urllib`, `sqlite3`, `json`,
  `hashlib`. The eight engine tools are unchanged, still first, and still the
  authority; no source can fake a PASS or change a verdict.

### Documentation

- `docs/features/README-18-mcp-multi-source.md` — the three sources, the role
  matrix, configuration reference, and the per-source failure matrix.
- `docs/features/README-16-mcp-server.md` — pointer to the context-source layer.
- `rta/docs/company/ADR_001_mcp_multi_source.md` — the architecture decision,
  currently **Proposed**.
- README now surfaces the 14-tool / advisory-source model alongside the engine
  catalog.

### Notes

- Committed on branch `feat/mcp-multi-source` (PR pending); **not yet released**.
- GitHub transport behaviour is covered by deterministic tests; **live GitHub
  API behaviour has not yet been exercised**.
- Known limitations: corpus ranking is lexical (not semantic); the store is
  single-machine and unencrypted; sources cannot validate anything; composite
  issue search uses the rule ids that fired.

## [1.5.12] — 2026-09-30

### Fixed — correctness and safety remediation (release-gate validated)

18 defects fixed and pinned by 43 permanent regression tests (both mirrors).
Highlights:

- **F-01**: bounded Tcl `[expr]` evaluation — no fabricated delay/ratio
  evidence; no false SDC-008/009 on `[expr]`-style SDCs.
- **F-02**: `rta lint` with no flags is a preview; it no longer overwrites
  its input file.
- **N-07/N-08**: lint preserves Tcl evaluation order (`set` definitions,
  `current_design`) and is idempotent (no banner accretion).
- **M07/N-13**: malformed Tcl (bracket/brace/quote/backslash) is disclosed as
  SDC-000 by `check`, surfaced by `analyze clock-relations`, and hard-fails
  `diff`/`convert`; multi-clock files are fully parsed.
- **M02**: a generated clock with no primary clock is disclosed (SDC-049) on
  `check` and `analyze clock-relations` alike.
- **N-01/N-02/N-03/N-04/N-05/N-06/N-09/N-10/N-11/N-12/C-2**: explicit
  dispositions instead of silent wrong behavior (forward vars, malformed
  netlists, unloadable custom rules, typo'd rule fields, bad CLI input,
  format coercion, virtual-clock flag, severity:error rules, stale-baseline
  gates).

### Documentation

- README `web` command row corrected (retired, exits 1).

Full evidence: `04_remediation_campaign/` and `05_release_gate/` in the
benchmark workspace (transcripts, replays, hashes).

## [1.5.11] — 2026-08-24

### Added — Context-Aware Constraint Analysis

Ṛta findings now carry machine-readable **relevant context**: the timing,
object, and design evidence the engine actually used, with explicit states
(`RESOLVED` / `NOT_AVAILABLE` / `NOT_SUPPORTED` / `AMBIGUOUS` /
`NOT_VALIDATED`) so consumers can see exactly where the evidence ends.
Missing context is disclosed, never invented. No AI/LLM anywhere; all
context is deterministically derived.

**⚠ Machine-readable contract change (additive):** the CLI JSON output now
includes a `"context"` key on every error/warning finding that has relevant
context, interaction findings include `"context"`, and API issue objects
include `"context"`. This is an additive change — existing consumers that
ignore unknown keys are unaffected — but downstream parsers should be aware
that new findings data is present. HTML reports additionally render an
"Evidence:" line per contextual finding; the workspace UI shows an
"Evidence & context" section per finding detail. Findings without relevant
context have no `context` key/value (`null`), exactly as before.

Context is populated for the externally validated findings:
SDC-008 (delay/clock/period/ratio/resolution), SDC-021 (canonical endpoint
keys, rule scope `IDENTICAL_ENDPOINTS_ONLY`, ambiguity state), SDC-027
(datapath flag + endpoints), SDC-036 (affected object/scope/resolution),
SDC-150 (documentation-proximity evidence), and interaction findings such as
SDC-068 (explicit analysis type + values by line).

Trust boundaries unchanged: coverage ≠ correctness, coverage ≠
completeness, READY ≠ signoff. No STA-equivalence or signoff claims.

## [1.5.10] — 2026-08-24

### Fixed

- **SDC-068 — clock uncertainty setup/hold distinction** (external
  engineer field feedback). Uncertainty constraints written in value-first
  form (`set_clock_uncertainty 0.08 -hold [get_clocks {CLK_A}]`) were
  incorrectly grouped as an override of each other. The interaction
  analyzer now interprets value-first uncertainty according to its
  analysis type, so a `-setup` and a `-hold` constraint on the same clock
  are separate constraints and never reported as duplicates/overrides.
  Same-type re-specification (two setups or two holds with different
  values) is still correctly reported as an override.

- **SDC-021 — multicycle endpoint matching** (external engineer field
  feedback). Multicycle setup/hold pairing compared raw endpoint text, so
  semantically equivalent expressions such as
  `[get_clocks CLK_A]` and `[get_clocks {CLK_A}]`
  did not match, producing a false "no -hold fix" warning even though the
  hold correction existed elsewhere in the file. Endpoints are now
  canonicalized (brace forms, bare tokens, flag order), including
  hierarchical names containing bit selects (`u_core/clk[1]/…`). Source
  and destination scope remain distinct: a hold on reversed or different
  scope never satisfies a setup. SDC-021 remains an existence check on
  provably identical endpoints; hold values are not judged.

### Added

- **External engineering feedback regression fixture**
  `samples/external_feedback_regression.sdc` — a realistic multi-domain
  subsystem SDC permanently capturing the externally reported patterns,
  with semantic tests in `tests/test_external_feedback_fixture.py` and
  unit regression tests in `tests/test_external_feedback_cases.py`.
  This fixture proves correct handling of these specific patterns; it is
  not proof of complete SDC validation.

### Verified (already correct — no behavior change)

- SDC-008 input-delay vs clock-period sanity check
- SDC-027 `set_max_delay` without `-datapath_only` review warning
- SDC-036 broad `set_disable_timing` review warning
- SDC-150 undocumented timing-exception / case-analysis lint

All six behaviors were additionally cross-checked on a second,
structurally independent SDC architecture with deliberately varied syntax
(18/18 checks passed). Standing trust boundaries are unchanged:
coverage ≠ correctness, coverage ≠ completeness, READY ≠ signoff. No
STA-equivalence or signoff claims are made.

## [1.5.9] — 2026-08-23

### Added

- **MCP server** (`rta/api/mcp_server.py`, console script `rta-mcp`) —
  expose the frozen deterministic backend as Model Context Protocol tools
  over stdio (JSON-RPC 2.0, newline-delimited). Any MCP client
  (OpenCode, Claude Desktop/Code, Cursor, …) can now call the engine
  directly:
  - Tools: `rta_analyze` (full pipeline incl. netlist context, baseline
    diff, CI gate, custom rules), `rta_lint`, `rta_convert`,
    `rta_generate`, `rta_snapshot`, `rta_diff`, `rta_corners`, `rta_rules`.
  - Pure Python standard library — no new runtime dependencies, offline
    capable, CI and clean-room safe (same contract as `api_server.py`).
  - Thin adapter only: imports the JSON serialization layer from
    `rta.api.api_server`; authority modules are never modified, engine
    failures surface as MCP tool errors (`isError`) and can never fake a
    PASS. Empty/missing SDC returns structured errors (P1-6 contract).
  - Server version is derived from `rules_registry.APP_VERSION`
    (single source of truth).
- **Documentation**: new feature page
  [`docs/features/README-16-mcp-server.md`](docs/features/README-16-mcp-server.md)
  — client registration (OpenCode / Claude Desktop / Claude Code /
  Cursor), tool catalog, example sessions, architecture and trust
  boundary, troubleshooting.
- **Documentation**: new exercises guide
  [`docs/features/README-17-mcp-exercises.md`](docs/features/README-17-mcp-exercises.md)
  — 11 hands-on exercises + a capstone workflow covering every MCP tool,
  each built on the `samples/` files with "modify it" variants for
  engineers' own designs.

## [1.5.8] — 2026-08-13

### Added

- After writing any HTML report (`rta report ... -o file.html` and
  `rta analyze all ... -o report.html`), the CLI now prints how to open it
  (`Open with: start file.html` on Windows, `open file.html` on
  macOS/Linux). Documented in the README Signoff Reports section.
- **`rta whats-new`** — see what changed in each release straight from
  the terminal. Prints the release notes for the latest versions (notes
  ship inside the wheel, so it works offline), tells you when your
  installed version is behind and shows the exact upgrade command, and
  `--all` prints the full changelog. Registry: 840 tests (2 new CLI
  tests).

### Added — workspace UX rebuild (Phase E) + visual foundation (Phase F)

- **Tool home** — the tool opens on a capability home, not a results
  dashboard: positioning line, beginner CTAs (Test Drive / Validate), the
  full 19-capability catalog in business-site order, and the standing trust
  line.
- **Feature-first catalog** — all capabilities visible as cards (no "More
  Tools"), each with its own entry point; URL targets (CI · Reports · Trust ·
  Documentation) open via real buttons.
- **Navigation cleanup** — Quick Actions / global Import / Settings menus
  removed; sidebar is minimal (Home · Test Drive · Feedback · dark mode ·
  What's New); visible "← Back to Home" on every non-home view.
- **Dark mode** — sidebar toggle applies a full app-wide dark palette
  (background, cards, inputs, tables, buttons) and reliably returns to light.
- **Visual design foundation** — design tokens (shadows, focus ring,
  accent), typography scale with tabular engineering values, card/panel/
  button system, segmented tab rail, mono input surfaces, crisp tables.
- **Catalog grid** — true row-major 3-per-row layout; every card in a row is
  equal-height with bottom-aligned "Open" buttons.

### Fixed — P1 corrections (VLSI Engineering Acceptance sprint)

- **Consistent source locations (P1-1):** every checker finding that maps to
  a concrete SDC command now carries a reliable `line` in CLI text, JSON, and
  the API. Absence findings (e.g. no `set_propagated_clock`) stay at line 0
  rather than fabricating a location. No rule IDs, severities, or messages
  changed.
- **Clock-relations consistency (P1-2 + P1-7):** the engine now separates
  `mismatches` (SDC-060-style warnings) from `missing_constraints` (SDC-062
  missing clock-group constraints, labelled **Missing Constraints** in the
  CLI). `stats.mismatches` always equals `len(mismatches)` and
  `stats.missing` equals `len(missing_constraints)` in both CLI JSON and the
  API — the contradiction (0 vs 18) is gone.
- **Generator never emits broken SDC (P1-3):** generating without an
  operating condition no longer emits a malformed `set_operating_conditions
  -max` line — the section is omitted entirely. Generated SDC passes its own
  linter and checker.
- **Coverage CLI trust disclosure (P1-4):** `rta coverage` now prints
  "Coverage is NOT correctness" and the JSON exposes a structured
  `trust.coverage_is_not_correctness` field.
- **WebUI SDC-only coverage (P1-5):** the Coverage page now shows the
  SDC-only 39-category score, present/total, category breakdown, and missing
  categories when no netlist is supplied, with the "Coverage is NOT
  correctness" callout and the design-aware distinction preserved.
- **API empty-input validation (P1-6):** `/api/analyze`, `/api/lint`, and
  `/api/convert` return HTTP 400 with a structured error for missing, empty,
  or whitespace-only SDC instead of `ok: true` with an empty analysis.

  Test count: **887 pytest tests** (29 files) — 23 new P1 regression tests in
  `rta/tests/test_p1_corrections.py`.

## [1.5.7] — 2026-08-13

### Added

- **Business site** (`rta/business-site/`) — premium marketing pages for the
  product, published to GitHub Pages. Includes the Brand North Star
  ("Ṛta brings order to timing intent…"), per-feature detail pages with
  install commands, a searchable Rules catalog page (all rules with
  filters), and the lockup logo as the brand mark.
- **Engineer test kit** (`engineer_test_kit/`) — self-contained per-feature
  fixture sets (SDC + netlist pairs) with README + machine-readable
  manifest, so a real engineer can validate every promised feature.
- **Workspace navigation** — the tool header now links to the business
  site (Features / Why Ṛta / Rules / Install); sidebar links point at the
  `rta-constraint-intelligence` repo instead of the legacy `sdc-tools`.

### Fixed

- **`rst_n` reset trees were invisible to SDC-151/152/153.** The pin
  classifier recognized `rst`/`reset`/`rstn` but not `rst_n` (the most
  common reset naming in real designs), so the reset-tree checks silently
  never fired for most blocks — even though the rule messages cite
  `rst_n`. `_pin_role` in `design_context.py` + `async_reset_check.py` now
  also match `rst_n` / `reset_n` / `arst_n`.
- **Semantic diff missed the highest-signal changes.** A clock period
  *increase* (e.g. 10 → 12 ns) produced no finding (only decreases fired,
  CHG-CK-001); IO delay value changes were misreported as remove+add
  pairs instead of a matched CHG-IO-001. Diff now emits CHG-CK-006 for
  period increases and matches IO delays on endpoint+mode so value
  changes report as a modification.

## [1.5.6] — 2026-08-12

### Added

- **AOCV/POCV-aware derate methodology (Feature F4)** — new module
  `rta/engine/analysis/derate_methodology.py` with two info-level rules:
  - `SDC-156` (info) Flat derate on advanced-node flow — the file signals a
    <=16nm methodology (small-node token in a `set_operating_conditions`
    name like `SS_0P72V_16C`, an `Nnm` mention, or a POCV/AOCV keyword in a
    named condition) but only flat `set_timing_derate` values are used.
  - `SDC-157` (info) Derate methodology mix — flat derates coexist with
    sigma/table-based derates in one file.
  - Both advisory by approved decision (info, never warning); provable-only
    — temperatures (25C/125C) and voltage fractions (0P7V) never match a
    node hint. Zero noise on the golden/valid/readiness corpus.
- Root shim + `py-modules` entry for `derate_methodology`.
- Registry: 119 rules total (SDC-156/157, added_version 1.5.6).

### Fixed

- Registry `added_version` drift: SDC-151/152/153 correctly report 1.5.4
  (previously clobbered to 1.5.5 by the F3 version-bump sed).

## [1.5.5] — 2026-08-12

### Added

- **DFT / scan-mode constraint completeness (Feature F3)** — new module
  `rta/engine/analysis/dft_scan_check.py` with two rules:
  - `SDC-154` (warning) Scan enable without mode coverage — a
    `scan_en`/`scan_enable`/`test_mode`-style signal referenced in the SDC
    with NO mode-value `set_case_analysis`. A single-value assignment
    (`set_case_analysis 0` **or** `1`) is legitimate per-mode practice
    (function and shift modes live in separate corner files — verified
    against the project's own READY fixtures HR02/HR12).
  - `SDC-155` (warning) Scan false path too broad — a fully-blanket false
    path (`-from [all_inputs] -to [all_registers]`, `*`) in a DFT design, or
    a cut matching all flops while the netlist shows a scan chain. Phase B
    detects scan-chain shapes (SI→Q→SI→Q shift chains) from `net_pins` only
    — zero touch to `design_context.py`. Includes the lock-up latch guard.
- Root shim + `py-modules` entry (the v1.5.2 wheel-bug lesson); 11 new tests.

### Fixed

- Readiness golden fixtures HR02/HR12 carried undocumented
  `set_case_analysis` lines that F1's SDC-150 (v1.5.2) legitimately flagged
  — added the inline rationale comments F1's rule prescribes, restoring the
  fixtures' intended READY status (readiness golden back to 15/15).

## [1.5.4] — 2026-08-12

### Added

- **Async reset & CDC structural completeness (Feature F2)** — new module
  `rta/engine/analysis/async_reset_check.py` with three design-aware rules:
  - `SDC-151` (warning) Unconstrained reset tree — a net structurally driving
    ≥2 flip-flop reset pins with no timing exception touching it.
  - `SDC-152` (warning) Suspect blanket false path — a wildcard
    `set_false_path` (`-from [all_inputs]` / `*`) covers a reset tree while no
    targeted exception exists, hiding the sync-input vs deassertion distinction.
  - `SDC-153` (warning) Reset synchronizer input unconstrained — a reset tree
    whose net also drives data input(s), the async-reset synchronizer shape.
  - Provable-only: all three rules run ONLY when a netlist is supplied
    (`--netlist` / design context); SDC-only mode stays completely silent.
    Fixed ≥2 reset-pin threshold (documented), zero noise on the existing
    `netlist_aware` fixture corpus.

## [1.5.3] — 2026-08-12

### Fixed

- **Packaging: root shim `rationale_lint.py` added to `py-modules`.** The
  v1.5.2 wheel shipped without it, so the installed package's checker
  silently skipped the rationale-lint import (guarded try/except) and
  SDC-150 never fired from an installed `rta` — despite working in the repo.
  New regression test `test_all_root_shims_in_py_modules` fails the suite if
  any root shim is missing from `py-modules`, so this class of bug is caught
  by pytest, not by a manual release check.

## [1.5.2] — 2026-08-12

### Added

- **Rationale-comment linting (`SDC-150`)** — Feature F1. Flags
  `set_false_path` / `set_multicycle_path` / `set_case_analysis` lines that
  lack a substantive explanatory comment (within 3 lines above or inline,
  incl. multiline continuation lines). Enforces the advice SDC-020 already
  gives, turning an advisory fix suggestion into an enforceable check. Pure
  text / line-proximity — runs in SDC-only and design-aware modes, no netlist
  needed. 781 pytest tests, 112 rules.

## [1.5.1] — 2026-08-12

### Added

- **`rta analyze all` — one-shot full-block E2E run.** Runs check + coverage + clock relations + constraint interactions + readiness over the same SDC (+ optional netlist) and emits one combined result in three modes: text summary, `--json`, or a single self-contained HTML report (`-o report.html`). Exit code matches `rta check` (0 = no errors, 1 = errors), so it doubles as a CI gate. Verified design-aware with `--netlist design.v --top top`.
- **CLI netlist parity.** `rta coverage --netlist`, `rta analyze clock-relations --netlist`, and `rta report check --netlist` now expose the design-aware analysis that was previously UI-only — same deterministic engine, no engine changes.
- **CI + PyPI badges** in the README (live GitHub Actions status and PyPI version).
- CLI user guide documents the new one-shot workflow (`docs/features/README-11-cli-user-guide.md`).

### Fixed

- Evidence manifest and public docs re-synced to the current test count (767 pytest tests) after new CLI tests landed.

## [1.5.0] — 2026-08-11

### ✨ New Features

- **Netlist-Aware Cross-Checks** — `design_context.py` / `design_coverage.py` resolve `get_ports`/`get_pins`/`get_cells` against a real RTL or gate-level Verilog file via structural pin/net connectivity (not name-matching). Available in Checker, Coverage, and Clock Relations tabs; block-level scope, full-chip planned.
- **Constraint Interactions** (`constraint_interactions.py`) — new tab detecting exact duplicates, silent overrides, and contradictory constraints (e.g. `set_max_delay` < `set_min_delay` on the same endpoints) within a single SDC.
- **Constraint Readiness** (`constraint_readiness.py`) — new tab aggregating Checker evidence into a 7-dimension signoff-readiness verdict (Clocks, I/O, Exceptions, Coverage, Consistency, Analysis Trust, Design Context) with prioritized fix-actions. Explicitly not an STA signoff tool.
- **`smoke_test.py`** — standalone engine regression test (no browser/Streamlit required); run after any change for fast pass/fail feedback.
- Rebranded project to **Ṛta**; engine reorganized under `rta/` as a proper package (top-level modules are now thin migration shims for backward compatibility).
- Premium visual redesign of the web UI (light, flat, single-accent theme) — navigation kept as the original flat tab bar by design; new tabs added alongside existing ones rather than restructuring around them.

### 🐛 Bug Fixes

- **Packaging / `pip install`** — raised the `pyproject.toml` build-system floor to `setuptools>=77.0.1`. The PEP 639 SPDX license expression (`license = "MIT"` + `license-files`) cannot be parsed by older setuptools (verified: 68.1.2 fails with a `project.license` configuration error; 77.0.1 builds — 77.0.0 was yanked from PyPI). `release_cleanroom.py` now builds the wheel itself from a fresh venv pinned to the declared floor, so this class of regression is caught by the gate instead of slipping past a pre-built wheel.

### 🚀 First PyPI Release under the Ṛta name

- **`rta-constraint-intelligence` v1.5.0 published to PyPI** — `pip install rta-constraint-intelligence` now installs the package and the `rta` command (wheel + sdist, `License-Expression: MIT`, Python ≥ 3.10). The short name `rta` was already taken on PyPI, so the distribution keeps the full name; the `rta` console script is unaffected.
- CLI help/usage text now consistently says `rta` (the legacy `sdc-tools` name was dropped in the rebrand and is no longer installed as a command).
- New [`docs/features/README-11-cli-user-guide.md`](docs/features/README-11-cli-user-guide.md) — engineer-facing guide covering all 12 CLI commands, exit codes, CI gates, netlist-aware checks, and a tested workflow.

### 🔧 Notes

- All 95 pre-existing rule codes retained with identical severity/behavior — verified via direct functional comparison, not just static diff.
- 16 new rule codes added (`SDC-046`–`SDC-070` range) covering undefined-clock references and the interactions/design-context checks above.

## [1.3.0] — 2026-07-25

### ✨ New Features

- **SDC Linter** (`rta lint`) — Format & reorganize SDC files with consistent section ordering, spacing, and formatting
- **SDC Converter** (`rta convert`) — Parse SDC files to structured JSON/YAML for tool integration
- **Batch Processor** (`rta batch`) — Process all SDC files in a directory (check, lint, report)
- **CSV/Markdown output** (`rta check --format csv/markdown`) — Machine-readable output for CI/CD
- **Line numbers in checker** — Error/warning messages now show source line numbers
- **Dark mode support** — Full dark theme with `prefers-color-scheme` and Streamlit dark mode toggle
- **10-tab Web UI** — Added Linter, Converter, and Rules Reference tabs to Streamlit app
- **GitHub Actions CI** — Automated test pipeline on Python 3.10/3.11/3.12 across Linux, Windows, macOS

### 🐛 Bug Fixes

- **SDC-008/009 regex** — Fixed checker regex to handle flags between command and value (e.g., `set_input_delay -max 6.0`)
- **pyproject.toml** — Fixed unquoted wildcard key that caused TOML parse error

### 📝 Documentation

- **CHANGELOG.md** — New file documenting all version history
- **CONTRIBUTING.md** — New file with testing guidelines and development setup
- **README.md** — Updated to 13 features, added lint/convert/batch sections
- **10 feature docs** — Complete feature documentation in `docs/features/`
- **3 new sample SDCs** — `buggy_no_clocks.sdc`, `warning_heavy.sdc`, `multi_corner_template.sdc`

### 🧪 Testing

- **311 tests** — Comprehensive test suite covering all 15+ modules
- **Code review** — Fixed 10 issues from cross-module code review
- **Test files**: `test_linter.py`, `test_converter.py`, `test_batch_runner.py` (new)

### 🏗️ Infrastructure

- **Dockerfile** — Updated to include new modules (linter, converter, batch_runner, ui/)
- **.gitignore** — Added `graphify-out/`, `.pytest_cache`, IDE files, log files
- **Version bump** — Updated to v1.3.0 across all files

---

## [1.2.0] — 2026-07-24

### ✨ New Features

- **Clock Relation Analyzer** (`sdc-tools analyze clock-relations`) — Detect incorrect `set_clock_groups` constraints (SDC-060..063)
- **Rules Reference tab** — Searchable table of all SDC rule codes with engineering context
- **MMC integration in SDC Generator** — Live validation + multi-corner generation + baseline comparison
- **HTML Clock Relations Report** — Visual clock matrix with mismatch highlighting

### 🐛 Bug Fixes

- **Virtual clock detection** — Improved virtual clock identification in checker
- **Derate value extraction** — Fixed regex for extracting derate values

### 📝 Documentation

- **Clock Relations feature doc** (`docs/features/README-04-clock-relations.md`)
- **Rules Registry feature doc** (`docs/features/README-08-rules-registry.md`)
- **Updated feature docs** for Checker and Coverage modules

---

## [1.1.0] — 2026-07-23

### ✨ New Features

- **Constraint Change Analyzer** (`sdc-tools diff`) — Semantic SDC diff with 20 change detection rules (CHG-*)
- **TCL Variable Resolution** (`tcl_resolver.py`) — Resolve `$VARNAME` references in linked TCL files
- **Wildcard Pattern Analyzer** (`wildcard_analyzer.py`) — Risk-score wildcard patterns in SDC object specs
- **MMC SDC Generator** — Generate per-corner SDC files with cross-corner checks
- **MMC Corner Manager** — PVT corner presets (3-corner, 5-corner, 8-corner, custom)
- **Coverage Gap Analysis** (`sdc-tools coverage`) — 39-item analysis across 6 constraint categories
- **Custom Rules Engine** (`sdc-tools check --custom-rules`) — YAML-based project-specific validation policies
- **Rules Registry** — Centralized documentation for all 60+ rule codes

### 📦 Packaging

- **PyPI package** — `pip install sdc-tools`
- **Docker image** — `ramal7/sdc-tools`
- **Pre-commit hooks** — `.pre-commit-config.yaml` for SDC validation

### 📝 Documentation

- **8 feature docs** in `docs/features/`
- **Master README** with project structure, CLI reference, quick-start examples

---

## [1.0.0] — 2026-07-22

### ✨ Initial Release

- **SDC Checker** (`sdc-tools check`) — 40+ semantic checks for SDC files
  - 11 error rules (SDC-001..011)
  - 18 warning rules (SDC-020..037)
  - 17 best-practice info rules (SDC-100..126)
- **SDC Generator** (`sdc-tools generate`) — Generate complete SDC from CLI parameters
  - Clock definitions (primary, generated, virtual)
  - I/O constraints with timing
  - Design rules, derate, power constraints
- **JSON output** (`--json`) — Machine-readable output
- **JUnit XML output** (`--junit`) — CI/CD integration
- **HTML Reports** (`sdc-tools report`) — Self-contained signoff reports
- **Streamlit Web UI** (`sdc-tools web`) — Interactive browser interface
