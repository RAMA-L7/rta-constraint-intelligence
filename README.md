# Ṛta

> **Ṛta brings order to timing intent, transforming constraints into trusted engineering knowledge through deterministic precision.**

<p align="center">
<!-- METRICS:start:version_badge -->
  <img src="https://img.shields.io/badge/Version-2.0.0-blue" alt="Version">
<!-- METRICS:end:version_badge -->
  <img src="https://img.shields.io/badge/Python-3.10+-yellow" alt="Python">
  <img src="https://img.shields.io/badge/License-MIT-green" alt="License">
  <img src="https://img.shields.io/badge/Platform-Linux%20%7C%20macOS%20%7C%20Windows-gray" alt="Platform">
  <img src="https://img.shields.io/badge/Scope-Block--Level-lightgrey" alt="Scope">
  <img src="https://img.shields.io/github/actions/workflow/status/RAMA-L7/rta-constraint-intelligence/ci.yml?branch=main" alt="CI">
  <img src="https://img.shields.io/pypi/v/rta-constraint-intelligence" alt="PyPI version">
</p>

<p align="center">
  <a href="https://RAMA-L7.github.io/rta-constraint-intelligence/">🌐 Business Site</a> ·
  <a href="https://pypi.org/project/rta-constraint-intelligence/">📦 PyPI</a> ·
  <a href="docs/features/README-11-cli-user-guide.md">📖 CLI User Guide</a> ·
  <a href="rta/evidence/manifest/RELEASE_EVIDENCE.json">🧾 Release Evidence</a>
</p>

---

## What is Ṛta?

**SDC (Synopsys Design Constraints)** files are the standard way to define timing, power, and design rule constraints for digital synthesis. A single mistake in an SDC file — a missing clock, an incorrect derate, an overly broad wildcard, a constraint pointing at a port that doesn't exist — can cause silicon failure or thousands of false timing violations.

Ṛta is a **deterministic constraint-quality layer that runs before STA** — not an STA engine, not a timing signoff tool, and not "AI-powered" (no LLMs anywhere in the analysis path). It covers the full SDC lifecycle:

```
  Write ──▶ Validate ──▶ Generate ──▶ Review ──▶ Readiness ──▶ Signoff
   │            │             │            │            │            │
   ▼            ▼             ▼            ▼            ▼            ▼
  Rules      Checker      Generator    Diff/Matrix  Interactions   STA
  Engine    (+ netlist)                + Coverage    + Readiness  (external)
```

**READY ≠ STA signoff. Coverage ≠ correctness. CI pass ≠ timing closure.** Ṛta is honest about what it does and doesn't prove.

**Scope:** block-level SDC validation and hierarchical SoC I/O-budget verification (`rta budget`) across real RTL/netlists, 4-corner MMMC scenarios, and type-aware CDC contracts.

---

## 🆕 What's New

### v2.0.0 (General Availability — latest)

- 🏛️ **Production-Ready v2 Platform** — promotes the deterministic Hierarchical SoC I/O-Budget Engine (`rta budget`), 4-corner MMMC matrix, SystemVerilog RTL + netlist connectivity validator, type-aware CDC validation (`rta budget cdc`), PrimeTime/Tempus/OpenSTA report adapters (`rta budget import-sta`), closed-loop STA proposal workflow (`update-from-sta`/`approve`/`reject`), optional Surelog/Verilator RTL cross-check, SHA-256 governance audit trails, and optional RFC 8032 Ed25519 approval signing (`rta budget keygen`, `--signing-key`) to General Availability (`2.0.0`).
- ⚙️ **CI Reliability & Advisory macOS Workflow** — isolates GitHub hosted `macos-latest` (`arm64`) Python `3.11` runs into `.github/workflows/ci-macos.yml` (`continue-on-error: true`) so intermittent hosted macOS runner capacity queue delays never block required Ubuntu/Windows checks on `main`.
- **Scope & Signoff Honesty:** Budget PASS, CDC PASS, Governance PASS, and CI PASS verify contract closure and provenance only — never full-chip STA or formal CDC signoff. See [`docs/release/RELEASE_NOTES_v2.0.0.md`](docs/release/RELEASE_NOTES_v2.0.0.md) and [`docs/release/V2_BETA_RELEASE_CHECKLIST.md`](docs/release/V2_BETA_RELEASE_CHECKLIST.md).

### v2.0.0-beta.1 (Post-Release Hardening)

- 🔬 **Optional External RTL Cross-Check (`rta budget cross-check-rtl`)** — compares Ṛta's internal SystemVerilog elaborator against optional Surelog (preferred) or Verilator frontends (modules, hierarchy, port directions, bus ranges, net connectivity, generated instances, unsupported constructs) with `CRITICAL` / `WARNING` / `INFO` classification, match rate, HTML/JSON reports, and clear remediation when neither tool is installed.

### v2.0.0-beta (Hierarchical SoC I/O-Budget, MMMC, CDC & Real-RTL Validation)

- 🧱 **Hierarchical SoC I/O-Budget Engine (`rta budget`)** — validates driver/receiver `set_output_delay` / `set_input_delay` contracts across block boundaries, catches SDC-vs-contract drift (`IOB-001`..`IOB-007`), and synthesizes clean per-block `.sdc` files (`--generate-sdcs`).
- 🌐 **4-Scenario MMMC Matrix** — standard setup/hold corners (`functional_ss_slow`, `functional_ff_fast`, `scan_ss_slow`, `scan_ff_fast`), `--require-scenarios`, `--per-scenario` SDC emission, baseline snapshots, and `--gate` CI checks.
- 🔍 **Real-RTL & Modeled-Netlist Connectivity** — SystemVerilog RTL fileset elaboration (`--rtl-fileset`, `rta budget init-from-rtl`), modeled-manifest diffing (`--compare-manifest`, `IOB-CMP-001`..`007`), and cross-block pin/bus resolution (`IOB-NET-001`..`006`).
- ⏱️ **Crossing-Type-Aware CDC Validation (`rta budget cdc` / `--check-cdc`)** — verifies clock relationships, `set_clock_groups`, explicit `crossing_type` contracts (`control`, `data`, `quasi_static`, `reset`, `scan`, `source_synchronous`, `custom`), reset synchronizers, and scan clocking (`IOB-CDC-001`..`006`).
- 🔁 **Closed-Loop STA Feedback (`update-from-sta` / `approve` / `reject`)** — converts OpenSTA path slack into margin-preserving budget revision proposals that require explicit `--confirm` approval before modifying approved manifests.
- 📊 **Offline HTML, CSV & SARIF 2.1.0 Reports** — `--format html` (inline CSS, zero external requests), `--format csv`, `--format sarif` for both `check` and `budget`, OpenSTA/Yosys manifest exporters, structured `--waivers`, and sandboxed safe-Tcl preprocessing.
- 🧪 **Reproducible PULP Croc End-to-End Demo** — run `python scripts/demo_croc_e2e.py` from real Croc RTL through CI gate.

### 🧩 Multi-source MCP — 14 tools

- 📚 **Six advisory context tools join the eight engine tools** — the MCP server now
  exposes **14 tools**. Next to `rta_analyze`, `rta_diff`, `rta_rules` and the rest
  it adds a local **docs corpus** (`rta_source_docs_search`), a **GitHub issue
  tracker** (`rta_source_issues_search`), an owned **SQLite store** of recorded runs
  (`rta_source_store_query` / `rta_source_store_record`), a configuration/health
  readout (`rta_sources_health`), and **`rta_investigate`** — engine payload plus
  matching docs and issues in one call.
- ⚖️ **Sources are advisory — they never decide.** A context source supplies
  evidence and context; it cannot produce or change a verdict. The deterministic
  engine stays the sole authority, exactly as before.
- 🔒 **Deny-by-default access.** The default `reader` role reaches only the eight
  engine tools, `rta_sources_health`, and the local docs search; `engineer` and
  `maintainer` unlock the rest, and the single mutating tool additionally needs
  `RTA_MCP_ALLOW_MUTATIONS=1`. A denied call returns `FORBIDDEN` naming the required
  role.
- 🧱 **No new runtime dependencies** — stdlib `urllib`, `sqlite3`, `json`, `hashlib`;
  everything except the GitHub search works offline.
- 📄 **Status:** shipped in `v2.0.0`; the decision
  is recorded in [`ADR_001`](rta/docs/company/ADR_001_mcp_multi_source.md) as
  **Proposed**. Guide: [Multi-Source MCP](docs/features/README-18-mcp-multi-source.md).
  GitHub transport behaviour is covered by deterministic tests — live GitHub API
  behaviour has not yet been exercised. Known limits: corpus ranking is lexical (not
  semantic), and the store is single-machine and unencrypted.

### v1.5.12

- 🧭 **Context-Aware Constraint Analysis** — key findings now carry
  machine-readable relevant context (resolved clocks, canonical endpoints,
  rule scope, design-context availability) with explicit states
  (`RESOLVED` / `NOT_AVAILABLE` / `NOT_SUPPORTED` / `AMBIGUOUS` /
  `NOT_VALIDATED`). Missing context is disclosed, never invented.
- ⚠️ **Additive JSON/API contract change**: findings include a new
  `"context"` key; HTML reports render an "Evidence:" line per contextual
  finding. Consumers ignoring unknown keys are unaffected.

### v1.5.10

- 🔧 **SDC-068 fix** — value-first clock uncertainty (`set_clock_uncertainty
  0.08 -hold [get_clocks {CLK_A}]`) is now interpreted per analysis type:
  a `-setup` and a `-hold` uncertainty on the same clock are separate
  constraints, no longer misreported as an override. Same-type
  re-specification is still reported.
- 🔧 **SDC-021 fix** — multicycle setup/hold pairing canonicalizes endpoint
  expressions: `[get_clocks CLK_A]` and `[get_clocks {CLK_A}]` match
  (including bit-select hierarchical names and varied flag order).
  Source/destination scope stays distinct — reversed or different scopes
  never satisfy each other.
- 🧪 **External-feedback regression fixture**
  [`samples/external_feedback_regression.sdc`](samples/external_feedback_regression.sdc)
  with semantic + unit tests capturing real field-reported patterns.
  Trust boundaries unchanged: coverage ≠ correctness, coverage ≠
  completeness, READY ≠ signoff.

### v1.5.9

- 🤖 **MCP server** (`rta/api/mcp_server.py`, console script `rta-mcp`) — use the
  full deterministic Ṛta engine from OpenCode, Claude Desktop/Code, Cursor, or
  any MCP-capable client. 8 tools: `rta_analyze`, `rta_lint`, `rta_convert`,
  `rta_generate`, `rta_snapshot`, `rta_diff`, `rta_corners`, `rta_rules`.
  Pure stdlib (no new runtime dependencies), offline capable, thin adapter
  over the frozen backend — the engine can never fake a PASS. Full guide:
  [MCP Server docs](docs/features/README-16-mcp-server.md) · hands-on
  exercises for every tool:
  [MCP Exercises](docs/features/README-17-mcp-exercises.md).

### v1.5.7

**Engine fixes (found by real-usage verification):**
- **`rst_n` reset trees now detected by SDC-151/152/153.** The pin classifier previously recognized `rst`/`reset`/`rstn` but not `rst_n` — the most common reset naming in real designs — so the reset-tree checks silently never fired for most blocks. `_pin_role` now also matches `rst_n`, `reset_n`, `arst_n`.
- **Semantic diff reports the highest-signal changes.** A clock period *increase* (e.g. 10 → 12 ns) previously produced no finding — only decreases fired. New **`CHG-CK-006`** flags it. IO delay *value* changes were misreported as remove+add pairs; they now match on endpoint+mode and report as **`CHG-IO-001`** modifications.

**New surfaces:**
- 🌐 **Business site** (`rta/business-site/`) — premium marketing pages for every feature, with install commands, a searchable **Rules catalog** (all rules, filters, per-rule detail), and the brand North Star. Live at **https://RAMA-L7.github.io/rta-constraint-intelligence/** (also reachable from the tool header nav).
- 🧪 **Engineer test kit** (`engineer_test_kit/`) — self-contained per-feature fixture sets (SDC + matching netlists) with a README and machine-readable manifest, so you can validate every promised feature exactly as an engineer would. The commands in the [Test Kit](#-engineer-test-kit) section below are copy-paste ready.

### Earlier in v1.5.x — the "advanced rules" batch

| Code | Severity | What it catches |
|---|---|---|
| `SDC-150` | warning | Timing exception (`set_false_path` / `set_multicycle_path` / `set_case_analysis`) with no explanatory comment nearby — an undocumented exception can hide a real violation |
| `SDC-151` | warning | Unconstrained reset tree — a net driving ≥2 flip-flop reset pins with no timing exception |
| `SDC-152` | warning | Blanket wildcard false path covering a reset tree — hides the sync-input vs deassertion distinction |
| `SDC-153` | warning | Reset synchronizer shape — a reset tree that also drives data inputs needs distinct sync-input vs deassertion exceptions |
| `SDC-154` | warning | Scan enable referenced with no `set_case_analysis` mode assignment — STA would blend shift and capture paths |
| `SDC-155` | warning | Fully-blanket false path in a DFT design — cannot distinguish scan-present from non-scan flops |
| `SDC-156` | info | Flat single-number derates on an advanced (≤16nm) flow — consider AOCV/POCV |
| `SDC-157` | info | Flat and sigma/table derates mixed in one file — pick one methodology per corner |

Full details: `rta rules show SDC-150` … `rta rules show SDC-157`.

---

## 🚀 Quick Start

### Install from PyPI (recommended)
```bash
pip install rta-constraint-intelligence
rta --version        # Ṛta v2.0.0
```

### Install from source
```bash
git clone https://github.com/RAMA-L7/rta-constraint-intelligence.git
cd rta-constraint-intelligence
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
pip install -e ".[web]"
streamlit run legacy/streamlit/app.py   # the Ṛta tool UI (product surface)
```

### CLI (from source, use `python cli.py`; after pip install, use `rta`)
```bash
rta check sample.sdc                       # validate
rta generate --design MY_CHIP --clock clk=10.0   # generate
rta --help                                 # see all commands
```

### Verify your setup
```bash
python3 smoke_test.py                # fast engine check, no browser needed
pytest rta/tests -q                   # full test suite
```

### See what changed in each release

```bash
rta whats-new          # release notes for the latest versions
rta whats-new --all    # full changelog from the terminal
```

Works offline after install (the notes ship inside the wheel). If your
installed version is behind, it tells you the exact upgrade command.

> ⚡ **In a hurry?** [**Ṛta in 5 minutes**](docs/features/README-15-five-minute-workflow.md) — from “I have an SDC” to “this regression is blocked in CI”, on a real shipped sample.
>
> 📖 **New to the CLI?** Read the complete [**Ṛta CLI User Guide — Every Feature**](docs/features/README-11-cli-user-guide.md): installation, all 14 commands, exit codes, CI gates, netlist-aware checks, and a tested workflow.

Ṛta ships with <!-- METRICS:start:test_count -->**930 pytest tests**<!-- METRICS:end:test_count --> across the engine, covering deterministic
checks, netlist resolution, interactions, and readiness scoring — backed by
<!-- METRICS:start:golden_runner_count -->**9 golden runners**<!-- METRICS:end:golden_runner_count --> and <!-- METRICS:start:benchmark_suites -->**42 benchmark suites**<!-- METRICS:end:benchmark_suites -->. All counts are recorded in
`RELEASE_EVIDENCE.json` and regenerated via `python rta/evidence/build_evidence.py`.

### Docker
```bash
docker build -t rta .
docker run -it rta check sample.sdc                # CLI
# Web tool UI: streamlit run legacy/streamlit/app.py (see above)
```

---

## 📋 Feature Overview (<!-- METRICS:start:rule_count -->119 Rules<!-- METRICS:end:rule_count --> · 17 Major Features)

| # | Feature | Module | CLI Command | Description |
|---|---------|--------|-------------|-------------|
| 1 | [**Checker / Validator**](docs/features/README-01-checker.md) | `rta/engine/rules/checker.py` | `rta check` | <!-- METRICS:start:rule_count_checks -->119 semantic checks<!-- METRICS:end:rule_count_checks -->: errors, warnings, best practices |
| 2 | [**Generator**](docs/features/README-02-generator.md) | `rta/engine/generate/generator.py` | `rta generate` | Generate a complete signoff-ready SDC from a structured spec |
| 3 | **Netlist-Aware Cross-Checks** | `rta/engine/context/design_context.py`, `design_coverage.py` | `rta check --netlist` | Resolves get_ports/get_pins/get_cells against a real RTL or gate-level Verilog file via structural connectivity — not name-matching |
| 4 | **Constraint Interactions** | `rta/engine/analysis/constraint_interactions.py` | — | Detects exact duplicates, silent overrides, and contradictory constraints |
| 5 | **Constraint Readiness** | `rta/engine/analysis/constraint_readiness.py` | — | Aggregates Checker evidence into a 7-dimension signoff-readiness verdict |
| 6 | [**Linter**](docs/features/README-01-checker.md#sdc-linter) | `rta/engine/lint/linter.py` | `rta lint` | Format & reorganize SDC files with section ordering |
| 7 | [**Converter**](#sdc-convert) | `rta/engine/convert/converter.py` | `rta convert` | Parse SDC to structured JSON/YAML for tool integration |
| 8 | [**Batch Processor**](#sdc-batch) | `rta/engine/batch/batch_runner.py` | `rta batch` | Process all SDCs in a directory — check, lint, report |
| 9 | [**Constraint Change Analyzer**](docs/features/README-03-diff.md) | `rta/engine/diff/constraint_diff.py` | `rta diff` | Semantic diff with TCL variable resolution + wildcard drift |
| 10 | [**Clock Relation Analyzer**](docs/features/README-04-clock-relations.md) | `rta/engine/analysis/clock_relations.py` | `rta analyze clock-relations` | Infer correct clock relationships and detect mismatches |
| 11 | [**Multi-Corner Manager (MMC)**](docs/features/README-05-mmc.md) | `rta/engine/corners/corner_manager.py` + `mmc.py` | `rta corners` | PVT corner presets, per-corner SDC generation, ZIP packaging |
| 12 | [**Constraint Coverage Gap Analysis**](docs/features/README-06-coverage.md) | `rta/engine/analysis/design_coverage.py` | `rta coverage` | Category gap analysis, plus netlist-aware real-port coverage |
| 13 | [**Custom Rules Engine**](docs/features/README-07-custom-rules.md) | `rta/engine/rules/custom_rules.py` | `rta check --custom-rules` | YAML-based project-specific validation policies |
| 14 | [**Rules Registry**](docs/features/README-08-rules-registry.md) | `rta/engine/rules/rules_registry.py` | `rta rules` | Centralized documentation of all <!-- METRICS:start:rule_count_codes -->119 rule codes<!-- METRICS:end:rule_count_codes --> |
| 15 | [**HTML Signoff Reports**](docs/features/README-09-reports.md) | `rta/engine/report/reporter.py` | `rta report` | Self-contained, zero-dependency HTML reports |
| 16 | [**MCP Server**](docs/features/README-16-mcp-server.md) | `rta/api/mcp_server.py`, `rta/sources/` | `rta-mcp` | Use the engine from OpenCode / Claude / Cursor as native AI-assistant tools — **14 tools**: the 8 deterministic engine tools plus 6 **advisory context-source** tools (docs corpus, GitHub issues, SQLite store); see [Multi-Source MCP](docs/features/README-18-mcp-multi-source.md) |
| 17 | [**Hierarchical I/O Budget, MMMC & CDC**](docs/features/README-19-budget.md) | `rta/engine/budget/` | `rta budget` | Block-boundary I/O delays, 4-corner MMMC scenarios, RTL/netlist checks, type-aware CDC validation, STA adapters & governance |

Plus:
- **Advanced constraint-intelligence rules (SDC-150…157)** — rationale linting, reset/CDC structural completeness, DFT/scan-mode coverage, and AOCV/POCV derate methodology (see [What's New](#-whats-new)).
- A preserved legacy [**Streamlit Web UI**](docs/features/README-10-web-ui.md) (`legacy/streamlit/app.py`) with all 12 tools as equal-prominence tabs — Checker, Generator, Linter, Converter, Corner Mgr, MMC SDC, Diff, Clock, Coverage, Interactions, Readiness, Rules (kept in `legacy/` by design).
- A **static workspace UI** with a stdlib API server (`rta/workspace/`) — the active web surface, also deployed to **Hugging Face Spaces**.

---

## 🔍 Check Your SDC

```bash
rta check design.sdc
# Output:
#   Errors:   3    (SDC-001, SDC-005, SDC-006)
#   Warnings: 8    (SDC-024, SDC-030, ...)
#   Info:    12    (best practice suggestions)
#
#   [SDC-001] No create_clock defined — all paths unconstrained.
#   [SDC-024] 4 clocks but no set_clock_groups — CDC un-flagged.
```

### Design-aware checking (SDC + netlist)

Give Ṛta the RTL/gate-level netlist and it resolves every `get_ports` / `get_pins` / `get_cells` structurally — typo'd ports, empty wildcards, and bad hierarchy are caught with proof, and the reset/CDC/scan/coverage rules have real fanout to work with:

```bash
rta check design.sdc --netlist design.v --top top
#   Design context: top (12 ports, 34 instances)
#   ...
#   [SDC-151] Reset tree 'rst_n' drives 2 flip-flop reset pin(s) but has no
#             timing exception — async reset deassertion and CDC paths are unconstrained.
```

With JSON output for CI integration:
```bash
rta check design.sdc --json
rta check design.sdc --junit --output results.xml
```

With custom rules:
```bash
rta check design.sdc --custom-rules my_policy.yaml --custom-rules team_rules.yaml
```

With CSV, Markdown, or SARIF 2.1.0 output (for CI/CD and code scanning):
```bash
rta check design.sdc --format csv > results.csv
rta check design.sdc --format markdown > report.md
rta check design.sdc --format sarif > results.sarif
```

### Netlist Manifests, Safe-Tcl Expansion, SARIF & Waivers

- **Export a netlist manifest from OpenSTA or Yosys** (instead of passing raw Verilog `--netlist`, mutually exclusive with `--netlist`):
  ```bash
  # OpenSTA (inside an OpenSTA session after link_design, or via env RTA_LIBERTY/RTA_VERILOG/RTA_TOP):
  sta -exit scripts/export_manifest_opensta.tcl -args manifest.json

  # Yosys (from `yosys -p "write_json design.json"`):
  python scripts/export_manifest_yosys.py design.json -o manifest.json --top top

  # Validate SDC wildcard/object references against the exported manifest:
  rta check design.sdc --netlist-manifest manifest.json
  ```
- **Safe-Tcl preprocessing**: `preprocess_sdc` automatically evaluates `set`, `[expr ...]`, `foreach`, `if`/`else`, `while`, and `proc` inside a sandboxed `tkinter.Tcl` `-safe` interpreter (removing `open`, `exec`, `socket`, `file`, `load`, `source`) while preserving physical source line numbers. Unsupported or failing Tcl falls back to static preprocessing with a diagnostic and triggers `TCL_EXECUTION_REQUIRED` in scope reporting.
- **SARIF 2.1.0 & Structured Waivers (`--waivers`)**: `--format sarif` emits valid SARIF 2.1.0 JSON (`$schema` OASIS Errata 01, `tool.driver.name = "Rta"`) with deterministic finding IDs in `fingerprints` / `partialFingerprints` on both `rta check` and `rta budget report`:
  ```bash
  rta check design.sdc --format sarif > results.sarif
  rta budget report --manifest io_budget.json --check-cdc --format sarif -o budget.sarif
  ```
  Pass `--waivers waivers.json` (or `.yaml`) to suppress active, non-expired findings from failing `rta check` or `rta budget` while reporting active, expired (still failing), and stale (unmatched) waiver counts. Invalid waiver or manifest files exit with code `2`.

  Example `rta-waivers.json` (YAML with top-level `waivers:` is also supported):
  ```json
  {
    "waivers": [
      {
        "id": "SDC-014:a1b2c3d4e5f60718",
        "rule_id": "SDC-014",
        "reason": "Legacy test clock placeholder verified in signoff STA",
        "author": "alice@example.com",
        "expires_on": "2027-06-30"
      }
    ]
  }
  ```
  (`expires_on` is optional `YYYY-MM-DD`; omit for permanent waivers.)

### Hierarchical SoC I/O-Budget Verification (`rta budget`)

Validate block-to-block and block-to-pad I/O delay contracts against per-block `.sdc` files (exit codes: `0` = closure pass, `1` = missing/drifted/overrun violations, `2` = invalid manifest or missing block SDC):

```bash
rta budget --manifest io_budget.json
rta budget --manifest io_budget.json --format json
rta budget --manifest io_budget.json --format csv > budget.csv
rta budget --manifest io_budget.json --generate-sdcs ./generated_sdcs --per-scenario
rta budget --manifest io_budget.json --require-scenarios standard
rta budget --manifest io_budget.json --save-baseline budget_base.json
rta budget --manifest io_budget.json --baseline budget_base.json --gate STRICT
rta budget report --manifest io_budget.json --format html -o budget_report.html
rta budget report io_budget.json --format html --open -o budget_report.html
rta budget report --manifest benchmarks/croc_budget/croc_io_budget.json --netlist-manifest benchmarks/croc_budget/croc_netlist_manifest.json --format html -o budget_report.html
rta budget report --manifest benchmarks/croc_budget/croc_io_budget.json --rtl-fileset benchmarks/croc_budget/croc_rtl_fileset.json --format html -o budget_rtl_report.html
rta budget report --manifest benchmarks/croc_budget/croc_io_budget.json --rtl-fileset benchmarks/croc_budget/croc_rtl_fileset.json --compare-manifest benchmarks/croc_budget/croc_netlist_manifest.json --format html -o budget_rtl_compare_report.html
rta budget cdc --manifest benchmarks/croc_budget/croc_cdc_budget.json --rtl-fileset benchmarks/croc_budget/croc_rtl_fileset.json --format html -o budget_cdc_report.html
rta budget cross-check-rtl --rtl-fileset benchmarks/croc_budget/croc_rtl_fileset.json --tool surelog --output benchmarks/croc_budget/rtl_crosscheck.json
rta budget cross-check-rtl --rtl-fileset benchmarks/croc_budget/croc_rtl_fileset.json --tool verilator --format html --output benchmarks/croc_budget/rtl_crosscheck.html
rta budget --manifest io_budget.json --netlist rtl/chip_top.v --top chip_top --check-cdc
```
(`--format html` produces a self-contained offline report with inline CSS, mode-corner scenario matrix, per-scenario sections, interface details, violations/missing-budget coverage, optional `--waivers`, `--gate`, structural connectivity checks [`IOB-NET-001`..`IOB-NET-006`] labeled by validation source [`REAL RTL`, `MANIFEST ONLY`, or `REAL RTL + MANIFEST`] with real-RTL vs modeled-manifest diffing [`IOB-CMP-001`..`IOB-CMP-007`], clock-domain & CDC validation [`rta budget cdc` / `--check-cdc`: `IOB-CDC-001`..`IOB-CDC-006` covering clock relations, missing clock groups, async crossings, reset synchronization, scan-mode clocking, and cross-domain consistency], and deterministic output unless `--include-timestamp` is passed. Structural netlist connectivity and CDC checks do not prove timing closure or replace full STA signoff.)

#### External RTL Cross-Check (`cross-check-rtl`) & Supported Verilator Versions

- **Tool preference:** Surelog (`--tool surelog`, preferred) and Verilator (`--tool verilator`) are strictly optional; normal `rta` installation does not require either binary.
- **Supported Verilator versions:**
  - **Verilator `>= 5.046`** (modern): automatically invokes `--json-only --Mdir <tmp>` and parses `.tree.json` + `.meta.json` (`--xml-only` was removed in 5.046).
  - **Verilator `4.0` – `5.045`** (legacy): automatically invokes `--xml-only --xml-output <tmp>/verilator.xml` and parses the XML netlist AST.
  - **Verilator `< 4.0`**: rejected cleanly with exit `2` (`[IOB-XCHK-UNSUP-VER]`).
- Reports record `tool_name`, `external_tool_version`, `invocation_mode`, `output_files`, `parser_limitations`, `match_rate`, classified differences (`CRITICAL` / `WARNING` / `INFO`), and `recommended_action`.

#### MMMC Scenario Matrix & Budget Schema Reference

- **Standard 4-corner MMMC matrix** (`--require-scenarios standard` or comma-separated list, `--scenario <name>` filter):
  - `functional_ss_slow`: `mode="functional"`, `corner="ss_slow"`, `check="setup"`
  - `functional_ff_fast`: `mode="functional"`, `corner="ff_fast"`, `check="hold"`
  - `scan_ss_slow`: `mode="scan"`, `corner="ss_slow"`, `check="setup"`
  - `scan_ff_fast`: `mode="scan"`, `corner="ff_fast"`, `check="hold"`
- **Manifest schema fields**:
  - Top-level: `chip`, `blocks` (`block -> sdc_path`), `scenarios` (`name -> {mode, corner, check, blocks?}`), `interfaces` (list), optional CDC fields (`cdc_validation`, `clocks`, `clock_groups`, `resets`, `scan`).
  - Interface: `name`, `driver_block`, `receiver_block`, `clock`, `period_ns`, `scenarios` (list of scenario contracts), optional CDC metadata (`driver_clock`, `receiver_clock`, `clock_relationship`, `crossing_type`, `protocol`, `stability_assumption`, `data_width`, `gray_coded`, `valid_ready`, `synchronizer_stages`, `owner`, `rationale`).
  - Scenario entry: `scenario`, `mode`, `corner`, `check`, `driver` (`port`, `output_delay_max_ns` / `output_delay_min_ns`, optional `clock`, `period_ns`), `receiver` (`port`, `input_delay_max_ns` / `input_delay_min_ns`, optional `clock`, `period_ns`), `interconnect_delay_ns`, `setup_margin_ns` / `hold_margin_ns`.

Compact `io_budget.json` example (`blocks` + `scenarios` matrix + `interfaces`):
```json
{
  "blocks": {
    "croc_domain": "croc_domain.sdc",
    "user_domain": "user_domain.sdc"
  },
  "interfaces": [
    {
      "name": "croc_to_user",
      "driver_block": "croc_domain",
      "receiver_block": "user_domain",
      "clock": "clk_sys",
      "period_ns": 10.0,
      "scenarios": [
        {
          "scenario": "functional_ss_slow",
          "mode": "functional",
          "check": "setup",
          "driver": { "port": "user_sbr_obi_req_o", "output_delay_max_ns": 3.6 },
          "receiver": { "port": "user_sbr_obi_req_i", "input_delay_max_ns": 4.4 },
          "interconnect_delay_ns": 0.6,
          "setup_margin_ns": 0.5
        }
      ]
    }
  ]
}
```

#### Crossing-Type-Aware CDC Classification (`crossing_type`)

Cross-clock budget interfaces (`driver.clock != receiver.clock` or async/CDC relationships) require an explicit `crossing_type` so validation does not blindly demand a generic 2FF synchronizer everywhere (`IOB-CDC-001`..`IOB-CDC-006`):

| `crossing_type` | Required Contract / Protection |
| --- | --- |
| `control` | `2ff`, `handshake`, `async_fifo`, or approved custom synchronizer (`synchronizer_stages >= 2` when flop-based) |
| `data` | `handshake`, `async_fifo`, `gray_coded` pointer, or qualified `valid_ready` protocol (bit-wise multi-bit transfers without a safe protocol are rejected) |
| `quasi_static` | Explicit `stability_assumption` + `rationale` documentation (no generic synchronizer required) |
| `reset` | Reset synchronizer (`rstgen` / `reset_sync`) + deassertion sequencing (`set_max_delay` / `set_false_path`) |
| `scan` | Scan-mode isolation (`set_case_analysis` on `testmode_i` / `scan_en` or exclusive scan clock groups) |
| `source_synchronous` | Interface-specific timing model (`protocol`, e.g. `source_sync_ddr`); exempt from generic 2FF rule |
| `custom` | Explicit `owner`, `rationale`, and approved validation `protocol` |

Schema fields: `crossing_type`, `protocol`, `stability_assumption`, `data_width`, `gray_coded`, `valid_ready`, `synchronizer_stages`, `owner`, `rationale`. Note: Budget PASS validates contract consistency and crossing classification only; it never substitutes for STA signoff or formal CDC signoff.

#### Closed-Loop STA Feedback & Budget Revisions (`import-sta` / `update-from-sta` / `approve` / `reject`)

1. **Import real PrimeTime, Tempus, or OpenSTA timing reports** (optional — `update-from-sta --feedback` also accepts raw `.rpt` files directly or normalized `sta_feedback.json`):
   ```bash
   # Convert one or more PrimeTime / Tempus / OpenSTA reports into sta_feedback.json:
   rta budget import-sta \
     --manifest benchmarks/croc_budget/croc_io_budget.json \
     --sta-report pt_setup.rpt --sta-report tempus_hold.rpt \
     --strict --output sta_feedback.json
   ```
   - Supported `--sta-tool` options: `auto` (default), `primetime`, `tempus`, `opensta`, `json` (plus optional `--scenario`, `--interface`, `--block`, `--strict`).
   - **Recommended STA report commands** (for highest mapping accuracy on I/O ports):
     - **PrimeTime**: `report_timing -path_type full -delay_type max -max_paths 50 -nosplit` (and `-delay_type min` for hold)
     - **Tempus**: `report_timing -late -max_paths 50` (and `-early` for hold; include `Analysis View:`)
     - **OpenSTA**: `report_checks -path_delay max -format full_clock_expanded -group_count 50` (and `-path_delay min` for hold)
   - **Coverage & strict mode**: `import-sta` emits a `coverage` object (`parsed_reports`, `parsed_paths`, `mapped_paths`, `unmapped_paths`, `warnings`, `unsupported_constructs`); pass `--strict` to exit `2` on any unmapped path or parse warning with exact `file`, `line`, `tool`, `scenario`, `interface`, `port`, and `reason`.
   - **Known limitations**: Summary tables (`-path_type end` / compact Tempus table) omit launch/capture pin detail (`unsupported_constructs`); `unconstrained` paths emit warnings and are skipped; latch time-borrowing/CRPR/AOCV annotations are reported as `unsupported_constructs` without re-evaluating slack. STA feedback revisions never replace full-chip STA signoff.
2. **Generate a revision proposal from STA timing feedback** (never modifies the approved budget):
   ```bash
   rta budget update-from-sta \
     --manifest benchmarks/croc_budget/croc_io_budget.json \
     --feedback benchmarks/croc_budget/sta_feedback.json \
     --output proposed_budget.json
   ```
3. **Inspect the proposal in HTML or JSON**:
   ```bash
   rta budget report \
     --manifest benchmarks/croc_budget/croc_io_budget.json \
     --proposal proposed_budget.json \
     --format html -o budget_proposal_report.html
   ```
4. **Explicitly approve or reject** (and re-synthesize block SDCs once approved; STA feedback revisions complement but never replace full-chip STA signoff):
   ```bash
   # Approve (requires explicit --confirm):
   rta budget approve --proposal proposed_budget.json --confirm --approver alice@example.com
   rta budget --manifest benchmarks/croc_budget/croc_io_budget.json --generate-sdcs ./updated_sdcs --per-scenario

   # Or reject while retaining the original budget unchanged:
   rta budget reject --proposal proposed_budget.json --reason "Fix RTL pipeline stage first"
   ```

#### Budget Governance, Ownership, Revision History & Audit Trail (`owner` / `history` / `export-changes`)

Budget manifests support optional governance fields (legacy manifests without governance fields load cleanly with `LEGACY_UNTRACKED` status):

- Top-level governance schema fields: `owner`, `required_approvers[]`, `revision`, `approval_status` (`draft` / `proposed` / `approved` / `rejected`), `approved_by`, `approved_at`, `change_reason`, `approvals[]`, `revision_history[]`, and SHA-256 `content_hash`.
- Tamper-evident checks & invariants (`IOB-GOV-001` / `IOB-GOV-002`):
  - Every `rta budget owner set` or `rta budget approve` appends an immutable `revision_history` entry with `entry_hash` and `previous_content_hash` chain linking, plus canonical `content_hash` over the manifest payload.
  - `rta budget approve` enforces explicit `--confirm`, authorizes against `required_approvers` when set, forbids approving a proposal twice (`IOB-GOV-DOUBLE-APPROVAL`), rejects modified proposals (`IOB-GOV-TAMPER` via `proposal_hash`), and rejects stale proposals generated before an earlier manifest revision (`IOB-GOV-STALE`).
  - Manual edits to governed manifests or history entries fail `content_hash` verification (`TAMPERED`, `IOB-GOV-001`/`IOB-GOV-002`).

```bash
# 1. Assign budget owner and required approvers (creates revision 1 + content_hash):
rta budget owner set --manifest io_budget.json \
  --owner soc-lead@example.com \
  --required-approvers timing-lead@example.com,arch-lead@example.com \
  --reason "Assign SoC I/O budget ownership"

# 2. Inspect governance status, revision history, and approval audit trail (HTML/JSON/CSV/text):
rta budget history --manifest io_budget.json
rta budget history --manifest io_budget.json --format html -o budget_history.html

# 3. Export an auditable budget-change diff report (from revision history or --against baseline manifest):
rta budget export-changes --manifest io_budget.json --format json -o budget_changes.json
rta budget export-changes --manifest io_budget.json --against rev1_budget.json --format csv -o diff.csv
rta budget export-changes --manifest io_budget.json --format html -o budget_changes.html

# 4. CI governance verification (hash chain, approvals, required_approvers, Git --base-ref diff, Ed25519):
rta budget verify-governance --manifest io_budget.json \
  --require-approvals --fail-on-missing-owner --fail-on-unapproved-change \
  --base-ref origin/main --format json

# 5. Optional Ed25519 asymmetric approval signing (binds proposal_hash + content_hash):
rta budget keygen --output ~/.rta/timing_lead.priv.json \
  --public-out timing_lead.pub.json --approver timing-lead@example.com \
  --update-key-config .rta/governance_keys.json
rta budget approve --proposal proposed_budget.json --confirm \
  --approver timing-lead@example.com --signing-key ~/.rta/timing_lead.priv.json
rta budget verify-governance --manifest io_budget.json --require-approvals --require-signatures
```

- **CI Enforcement, Signing & CODEOWNERS**:
  - **Asymmetric signing (optional)**: When public keys are configured in [`.rta/governance_keys.json`](.rta/governance_keys.json) (or passed via `--public-key` / `--key-config`), `verify-governance` cryptographically verifies Ed25519 approval signatures over `proposal_hash` and `content_hash` (`IOB-GOV-SIG`); when no keys are configured, existing unsigned manifests degrade cleanly (`UNVERIFIED_MISSING_KEY` / `UNSIGNED_NO_KEY_CONFIGURED`).
  - **CODEOWNERS & Org Teams**: Pair [`.github/workflows/budget-governance.yml`](.github/workflows/budget-governance.yml) with branch protection and [`.github/CODEOWNERS`](.github/CODEOWNERS) (currently routed to `@RAMA-L7` for single-owner repositories; follow the `TODO` prompt in `.github/CODEOWNERS` and [`docs/governance/CODEOWNERS.example`](docs/governance/CODEOWNERS.example) to assign `@your-org/...` team slugs and enable `enforce_admins: true` once moved under an organization). Exit codes: `0` valid (or non-governed manifest skipped cleanly), `1` governance/signature violation, `2` schema/input error.

#### One-Command Reproducible Croc Governance Demo

Run the offline, deterministic end-to-end PULP Croc governance lifecycle (`owner set` → OpenSTA `import-sta` → proposal with `content_hash` → tampered proposal rejection → valid proposal approval → revision history & change diff → `verify-governance`) in one command:

```bash
python scripts/demo/governance_demo.py --out-dir benchmarks/croc_budget/governance_demo_out
```

Expected output summary (writes `governance_demo_report.html`, `governance_demo_audit.json`, and `governance_demo_changes.csv`; degrades gracefully when optional Surelog/Verilator binaries or Croc RTL checkouts are absent):

```text
Revision History (2):
  rev 1 | owner_set | DRAFT | by soc-lead@example.com @ 2026-12-10T00:00:00Z | 3 change(s)
  rev 2 | approved | APPROVED | by timing-lead@example.com @ 2026-12-10T00:05:00Z | 3 change(s)
Approval Audit Trail (1):
  rev 2 | approver=timing-lead@example.com @ 2026-12-10T00:05:00Z | ...
Tampered proposal blocked: exit=2 (IOB-GOV-TAMPER)
verify-governance: VERIFIED | revision=2 | content_hash=sha256:...
```

*(Note: Governance approval and budget PASS confirm provenance and contract closure only; they never replace full-chip STA signoff or formal CDC signoff.)*

#### Complete Reproducible PULP Croc End-to-End Demo

Run the entire deterministic closed-loop SoC flow against real PULP Croc RTL (`benchmarks/croc/`) in one command:

```bash
python scripts/demo_croc_e2e.py --out-dir benchmarks/croc_budget/demo_out
```

Stages executed sequentially (all exit `0` cleanly):

1. **RTL → Budget Manifest** (`rta budget init-from-rtl --rtl-fileset ... --seed ... --output 01_croc_budget.json`): parses real SystemVerilog RTL and emits the MMMC I/O-budget contract.
2. **Per-Scenario SDC Generation** (`rta budget --generate-sdcs ... --per-scenario`): synthesizes 4-corner (`functional_ss_slow`, `functional_ff_fast`, `scan_ss_slow`, `scan_ff_fast`) block SDCs with `create_clock`, `set_clock_groups`, per-mode `set_case_analysis`, and async reset exceptions.
3. **Real-RTL Netlist Connectivity Validation** (`rta budget report --rtl-fileset ... --format json`): verifies driver/receiver ports, bus widths, and hierarchical connectivity on `croc_soc`.
4. **CDC & Clock-Domain Validation** (`rta budget cdc --rtl-fileset ... --save-baseline 04_baseline_snapshot.json`): validates clock groups, reset synchronizers, scan clocking, and `crossing_type` contracts while saving a CI baseline snapshot.
5. **STA Feedback → Budget Proposal** (`rta budget update-from-sta --feedback benchmarks/croc_budget/sta_feedback.json`): analyzes OpenSTA path slack and proposes revised delays without modifying the approved manifest.
6. **Explicit Approval & SDC Re-Sync** (`rta budget approve --confirm --approver ...` + `--generate-sdcs --per-scenario`): commits the approved revision and regenerates synchronized block SDCs.
7. **Self-Contained Reports** (`rta budget report --format html|csv|sarif`): exports offline HTML, CSV, and SARIF 2.1.0 (`07_croc_budget_report.sarif`) artifacts.
8. **CI Regression Gate** (`rta budget --baseline 04_baseline_snapshot.json --gate NO_REGRESSIONS`): enforces zero regressions across all budget, connectivity, and CDC checks (`PASS`).

Note: A `PASS` verdict from `rta budget` / `rta budget cdc` confirms contract consistency, RTL structural connectivity, and CDC rule checks only—it never replaces full-chip STA signoff or formal CDC signoff.

- **CI gate exit codes & stale baselines**: Both `rta check --gate` and `rta budget --gate {BLOCKERS_ONLY,NO_REGRESSIONS,STRICT}` return `0` on pass, `1` on regression/violation failure, and `2` on invalid input or stale baseline (`tool_version` or `chip` mismatch — regenerate via `--save-baseline`).

### 🔄 Migrating from v1.x to v2.0.0

1. **Backward-compatible v1 flows**: `rta check`, `generate`, `diff`, `corners`, `analyze`, `rules`, `coverage`, `lint`, `convert`, `batch`, and `report` keep the exact same CLI flags, exit codes, and root shim imports (`checker`, `io_budget`, `sta_feedback`, `waivers`).
2. **Additive JSON outputs**: JSON payloads from `check` and `budget` retain v1 keys while adding optional context, waiver, gate, `netlist_validation`, `cdc_validation`, and SARIF 2.1.0 properties.
3. **Regenerate saved baselines**: Baseline snapshots carry `tool_version`; regenerate existing v1/older snapshots before enforcing `NO_REGRESSIONS` or `STRICT` CI gates (`rta check ... --save-baseline` or `rta budget ... --save-baseline`).
4. **New v2 CDC & MMMC strictness**: Cross-clock interfaces in `rta budget cdc` require an explicit `crossing_type`, and `--require-scenarios standard` enforces the 4-corner MMMC matrix (`functional_ss_slow`, `functional_ff_fast`, `scan_ss_slow`, `scan_ff_fast`).
5. **Optional Governance & Ed25519 Signing**: Unsigned and non-governed manifests remain 100% valid by default; enable cryptographic enforcement only when ready by registering approver public keys in `.rta/governance_keys.json` (`"require_signatures": true` or `--require-signatures`).
6. **macOS CI Advisory Workflow**: `.github/workflows/ci.yml` gates Ubuntu/Windows (`3.10–3.12`), `gate`, and `lint`, while `.github/workflows/ci-macos.yml` runs a single `macos-latest` (`3.11`) slot as non-blocking advisory coverage due to GitHub hosted `arm64` runner queue capacity constraints.

### 🤖 CI Quality Gates

`rta check --gate` is a deterministic **merge gate**: exit code `0` = pass,
`1` = gate failed, `2` = invalid input, `3` = engine failure. Gate merges on
constraint-quality regressions — the same standard for everyone.

```bash
# Save a readiness baseline once (commit it to the repo):
rta check design.sdc --save-baseline baseline.json

# In CI, block merges that regress readiness:
rta check design.sdc --baseline baseline.json --gate STRICT
```

Add it to any pipeline in one step with the shipped GitHub Action
([`.github/actions/rta-gate`](.github/actions/rta-gate/action.yml)):

```yaml
- uses: ./.github/actions/rta-gate
  with:
    sdc: constraints/my_block.sdc
    baseline: baseline.json
    gate: STRICT
```

**CI PASS ≠ timing pass** — the gate checks for disallowed
constraint-readiness regressions under the selected policy, not STA signoff.
See [**docs/features/README-14-ci-gate.md**](docs/features/README-14-ci-gate.md)
for the full exit-code contract, policy matrix (BLOCKERS_ONLY /
NO_READINESS_REGRESSION / STRICT / CUSTOM), and CUSTOM policy schema.

## 📝 Lint & Format SDC

```bash
rta lint design.sdc                    # preview formatted output
rta lint design.sdc --fix              # fix in-place
rta lint design.sdc --check            # exit 1 if not clean
rta lint design.sdc --output clean.sdc # write to file
```

## 🔄 Convert SDC

```bash
rta convert design.sdc --format json
rta convert design.sdc --format yaml --output constraints.yaml
```

## 📦 Batch Process

```bash
rta batch check ./sdc_files/           # check all SDCs in directory
rta batch lint ./sdc_files/ --fix      # lint all files in-place
rta batch report coverage ./sdc_files/ -o ./reports/
```

## ⚙️ Generate SDC

```bash
rta generate \
  --design MY_CHIP \
  --clock clk_core=5.0:sys_clk \
  --clock clk_slow=20.0:slow_clk \
  --uncertainty 0.15 \
  --operating-condition WORST \
  --derate \
  --propagated \
  --output my_chip.sdc
```

## 🔍 Compare SDC Versions

```bash
rta diff old.sdc new.sdc \
  --linked-v1 params_v1.tcl \
  --linked-v2 params_v2.tcl \
  --verbose
# Output:
#   FATAL  [CHG-FP-001]  False path removed — timing now checked on this path
#   INFO   [CHG-CK-001]  Clock period decreased from 5ns to 4ns
#   INFO   [CHG-CK-006]  Clock period increased from 10.0ns to 12.0ns — verify intentional
#   INFO   [CHG-IO-001]  Input delay on data[0] changed 2.0ns -> 2.5ns
#   INFO   [CHG-GEN-001] New constraint added
```

## 🕐 Clock Relation Analysis

```bash
rta analyze clock-relations design.sdc
# Output:
#   Clocks: 4    Pairs: 6    Mismatches: 2
#   [SDC-060] WARNING  CLKA vs CLKB
#     Specified: -asynchronous
#     Expected:  -physically_exclusive
```

## 🔲 Multi-Corner SDC Generation

```bash
rta corners list                            # see presets
rta corners show "Classic 3-corner"        # view details
```

```bash
# Generate per-corner SDCs via the Web UI
rta web
# → MMC Corner Manager tab → load preset → generate
```

## 📊 Constraint Coverage

```bash
rta coverage design.sdc
# Output:
#   Overall Coverage: 56.4% (22/39 items)
#
#   🕐 Clocks: 78%       [#####.....] (7/9)
#   🔌 I/O: 67%          [####......] (4/6)
#   ⚠️ Exceptions: 71%   [#####.....] (5/7)
#   📏 Design Rules: 83% [######....] (5/6)
#   📊 AOCV/Derate: 0%   [..........] (0/5) ← critical gap
#   ⚡ Power/DFT: 33%    [###.......] (2/6)

rta coverage design.sdc --missing-only    # compact view
rta coverage design.sdc --json            # for automation
```

## 📋 Rules Lookup

```bash
rta rules list                             # list all registered rules
rta rules list --severity error             # errors only
rta rules list --search derate              # search by keyword
rta rules show SDC-151                      # single rule details
```

## 📋 Custom Rules YAML

```yaml
# my_policy.yaml
name: My Team Policies
version: "1.0"
rules:
  - id: MY-001
    name: "Clock period ≤ 10ns"
    severity: warning
    command: create_clock
    condition: value_above
    field: period
    threshold: 10.0
    message: "Clock period {value}ns exceeds 10ns limit"

  - id: MY-002
    name: "Propagated clock required"
    severity: error
    command: set_propagated_clock
    condition: present
    message: "No set_propagated_clock — required by policy"
```

## 📋 HTML Signoff Reports

```bash
rta report check design.sdc -o quality_report.html
rta report diff old.sdc new.sdc -o diff_report.html
rta report clock-relations design.sdc -o clock_report.html
rta report coverage design.sdc -o coverage_report.html
```

The CLI prints how to open the report right after writing it:

```
Written to quality_report.html
Open with: start quality_report.html      # Windows
Open with: open quality_report.html       # macOS / Linux
```

On Windows, `start quality_report.html` opens it in your default browser. The `rta analyze all ... -o report.html` full-analysis report prints the same hint.

---

## 🧪 Engineer Test Kit

The repo ships a self-contained **`engineer_test_kit/`** — per-feature fixture sets (SDC + matching netlists) with a `README.md` and machine-readable `manifest.json`, so you (or an engineer on your team) can validate every promised feature on realistic inputs:

| Kit | Feature | What it exercises |
|---|---|---|
| `01_block_full` | Reference good block | A clean APB+UART block (0 errors) — the baseline every other set is compared against |
| `02_check_variants` | Checker edge cases | No I/O delays, I/O exceeding period, missing generated-clock source, duplicate clocks, empty file |
| `03_clock_relations` | Clock relation analysis | Async-vs-exclusive mismatch, missing clock groups, generated-clock chains |
| `04_coverage` | Coverage (netlist-aware) | Partially constrained bus → partial-coverage finding |
| `05_design_context` | Design context | Typo'd port, wildcard with no match, bad hierarchy → SDC-055/056/057 |
| `06_scan_dft` | DFT/scan mode | Unconstrained scan_en → SDC-154; blanket scan cut → SDC-155 |
| `07_reset_cdc` | Reset / CDC | Unconstrained `rst_n` → SDC-151; blanket → SDC-152; sync-stage → SDC-153; covered → clean |
| `08_derate_ocv` | Derate methodology | Flat derate on 16nm corner → SDC-156; mixed flat+sigma → SDC-157 |
| `09_rationale` | Exception comments | No-comment false path → SDC-150; commented → clean |
| `10_generate` – `17_report` | Tool features | generate, lint, convert, diff (incl. TCL), baseline + gate, corners, batch, HTML reports |

Quick tour (from the repo root):

```bash
# Reference block — expect 0 errors
python cli.py check engineer_test_kit/01_block_full/apb_uart.sdc \
  --netlist engineer_test_kit/01_block_full/apb_uart_netlist.v --top apb_uart_top

# Unconstrained reset tree — expect SDC-151
python cli.py check engineer_test_kit/07_reset_cdc/reset_unconstrained.sdc \
  --netlist engineer_test_kit/07_reset_cdc/apb_uart_netlist.v --top apb_uart_top

# Covered reset — expect SDC-151/152/153 absent
python cli.py check engineer_test_kit/07_reset_cdc/reset_covered.sdc \
  --netlist engineer_test_kit/07_reset_cdc/apb_uart_netlist.v --top apb_uart_top

# Flat derate on a 16nm corner — expect SDC-156 (--verbose shows info-level findings)
python cli.py check --verbose engineer_test_kit/08_derate_ocv/flat_on_16nm.sdc

# Full E2E: analyze all → HTML report
python cli.py analyze all engineer_test_kit/01_block_full/apb_uart.sdc \
  --netlist engineer_test_kit/01_block_full/apb_uart_netlist.v --top apb_uart_top -o report.html
```

Every set's expected findings are documented in `engineer_test_kit/README.md` and `engineer_test_kit/manifest.json`.

---

## 📦 Project Structure

```
rta-constraint-intelligence/    (clone dir)
│
├── rta/ ────────────────────────────────── the package (pip-installable)
│   ├── engine/                 # deterministic analysis core
│   │   ├── rules/              # checker, rules_registry (registered codes), custom_rules
│   │   ├── context/            # design_context (netlist resolution)
│   │   ├── analysis/           # interactions, readiness, clock_relations,
│   │   │                       #   design_coverage, async_reset_check,
│   │   │                       #   dft_scan_check, derate_methodology
│   │   ├── diff/               # constraint_diff (semantic diff)
│   │   ├── generate/ lint/ convert/ batch/ corners/ report/
│   ├── cli/cli.py              # command-line interface (14 commands)
│   ├── api/                    # HTTP API server + MCP server (14 tools) + access control
│   ├── sources/                # advisory MCP context sources (corpus, GitHub, store)
│   ├── workspace/              # static web UI (active web surface)
│   ├── branding/               # product identity
│   ├── evidence/               # release evidence, golden runners, benchmarks,
│   │                           #   RELEASE_EVIDENCE.json
│   ├── tools/                  # deploy_hf_space.py, report/, corners/, ...
│   ├── tests/                  # 930 pytest tests (see RELEASE_EVIDENCE.json)
│   ├── examples/ docs/ knowledge/
│   └── business-site/          # 🌐 marketing site (GitHub Pages)
│
├── engineer_test_kit/          # 🧪 per-feature SDC+netlist fixture sets
├── legacy/streamlit/           # preserved legacy Streamlit UI (retired)
├── cli.py                      # root shim: `python cli.py ...` (== `rta`)
├── pyproject.toml              # PyPI package (rta-constraint-intelligence)
├── Dockerfile                  # container image
├── samples/                    # demo SDC files
├── docs/features/              # detailed per-feature documentation
└── CONTRIBUTING.md / CHANGELOG.md / LICENSE
```

---

## 🖥️ CLI Reference

| Command | Purpose | Key Flags |
|---------|---------|-----------|
| `check` | Validate SDC | `--json`, `--junit`, `--custom-rules`, `--netlist`, `--netlist-manifest`, `--waivers`, `--top`, `--verbose`, `--format`, `--baseline`, `--gate` |
| `budget` | Hierarchical I/O budgets, MMMC, CDC & STA | `init-from-rtl`, `report`, `cdc`, `update-from-sta`, `approve`, `reject`, `--manifest`, `--rtl-fileset`, `--generate-sdcs`, `--per-scenario`, `--format`, `--gate`, `--baseline` |
| `generate` | Generate SDC | `--clock`, `--design`, `--derate`, `--operating-condition` |
| `diff` | Semantic diff | `--linked-v1`, `--linked-v2`, `--json`, `--verbose` |
| `corners` | Manage corners | `list`, `show <name>` |
| `analyze` | Deep analysis | `clock-relations`, `all`, `--netlist`, `--top`, `--json` |
| `rules` | Rule lookup | `list`, `show <code>`, `--module`, `--severity`, `--search` |
| `coverage` | Gap analysis | `--json`, `--missing-only`, `--netlist`, `--top` |
| `lint` | Format/reorganize SDC | `--check`, `--fix`, `--output` |
| `convert` | SDC to JSON/YAML | `--format`, `--output` |
| `batch` | Directory-wide processing | `check`, `lint`, `report`, `--fix` |
| `report` | HTML reports | `check`, `diff`, `clock-relations`, `coverage` |
| `whats-new` | Release notes | `--all` (full changelog) |
| `web` | Web UI | retired — prints how to launch the tool UI (exits 1) |
| `rta-mcp` | Start the MCP server (14 AI-assistant tools over stdio) | registered in your client config — see [MCP docs](docs/features/README-16-mcp-server.md) · [Multi-Source MCP](docs/features/README-18-mcp-multi-source.md) |

---

## 🏗️ Design Principles

1. **Deterministic, no LLMs** — the analysis path is pure, provable, and reproducible
2. **Provable findings only** — anything the resolver can't verify stays un-assumed (never silent correctness)
3. **Zero external dependencies** for core validation (stdlib only)
4. **Fail-fast on errors** — CLI exits with code 1 if any errors found
5. **Graceful optional features** — YAML (PyYAML optional), Web (Streamlit optional)
6. **CI-friendly** — JUnit XML, JSON output, exit codes, pre-commit hooks
7. **Self-contained reports** — HTML with inline CSS, no CDN, no JS

---

## 📚 Documentation

**Detailed feature documentation** — each feature has its own README with:
- Why it's needed (problem statement)
- How it was implemented (technical architecture)
- Use cases (when/why to use it)
- Structural view (ASCII diagrams)
- Flow diagrams (step-by-step)
- CLI usage examples
- Python API examples
- Configuration reference

→ **[Feature Documentation Index](docs/features/)**

---

## 🧪 Test Samples

```bash
# Run all available samples through the checker
rta check samples/example.sdc --verbose
rta coverage samples/example.sdc
rta analyze clock-relations samples/clock_relations.sdc
rta diff samples/constraint_diff_v1.sdc samples/constraint_diff_v2.sdc

# New samples with intentional bugs
rta check samples/buggy_no_clocks.sdc
rta check samples/warning_heavy.sdc

# Lint & convert
rta lint samples/example.sdc
rta convert samples/example.sdc --format json

# Run the full test suite
python -m pytest rta/tests/ -q
```

---

## 🤝 Contributing

Contributions welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for the full guide, including the rule-authoring guide for custom rules and the evidence/benchmark discipline. At a glance:

- **Add a new checker rule:** Edit `rta/engine/rules/checker.py` + register it in `rta/engine/rules/rules_registry.py`
- **Add a new custom condition:** Edit `rta/engine/rules/custom_rules.py`
- **Add a new coverage item:** Edit `rta/engine/analysis/design_coverage.py`
- **Add a new report section:** Edit `rta/engine/report/reporter.py`
- **Run the evidence gate:** `python rta/evidence/build_evidence.py` then `pytest rta/tests/test_evidence.py`

---

## 📜 License

**MIT License** — free for commercial and non-commercial use.

---

## 🙏 Acknowledgments

Built with deep respect for:
- [Ausdia](https://www.ausdia.com/) — TimeVision constraint analysis tool and their excellent blog posts on SDC pitfalls
- [Synopsys](https://www.synopsys.com/glossary/what-is-sdc.html) — SDC standard and tool documentation
- [OpenCores](https://opencores.org/) — open-source digital design community

---

*Ṛta is an open-source project by RAMA-L7 — an MIT-licensed constraint-intelligence toolkit for digital design.*
