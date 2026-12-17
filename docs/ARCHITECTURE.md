# <!-- METRICS:start:product_name -->Ṛta Constraint Intelligence with I/O Budgeting<!-- METRICS:end:product_name --> — Architecture Overview

<!-- METRICS:start:product_name -->Ṛta Constraint Intelligence with I/O Budgeting<!-- METRICS:end:product_name --> is a unified, deterministic, offline-capable static analyzer for Synopsys Design Constraints (`.sdc`) and hierarchical SoC I/O timing contracts. No LLM calls are ever made inside validation, elaboration, STA import, or governance verification.

---

## 1. Repository & Package Layout

```text
rta/
├── engine/
│   ├── rules/          # 174 unified checks: SDC-*/CHG-* registry + IOB-* engine/diagnostic catalog + core SDC checker
│   ├── analysis/       # Clock relations, coverage, interactions, readiness, reset/DFT/derate
│   ├── context/        # Structural Verilog netlist context & port/pin/cell/hierarchy resolution
│   ├── diff/           # Semantic constraint diff, finding identity & readiness regression diff
│   ├── preprocess/     # Safe Tcl preprocessing & include expansion with construct trust tagging
│   ├── trust/          # Support boundary classification (NETLIST_REQUIRED, TCL_EXECUTION_REQUIRED, UNSUPPORTED)
│   ├── budget/         # v2.0 Hierarchical I/O-budget, MMMC, RTL elaboration, CDC, STA adapters, governance, Ed25519
│   └── meta/           # App version & release metadata
├── tools/              # Generator, linter, converter, batch runner, multi-corner (MMC), HTML/SARIF reporter, policies
├── sources/            # Documentation corpus indexing
├── cli/cli.py          # Unified CLI entrypoint (`rta`) exposing 14 commands + 13 `budget` sub-actions
├── api/
│   ├── mcp_server.py   # MCP server (`rta-mcp`) exposing 14 tools
│   └── api_server.py   # Stdlib HTTP JSON API server
├── evidence/           # Evidence SSOT (`manifest/evidence.py`, `RELEASE_EVIDENCE.json`, runners & benchmark suites)
└── business-site/      # Canonical static site deployed to GitHub Pages
```

Root-level Python modules listed under `[tool.setuptools] py-modules` in [`pyproject.toml`](../pyproject.toml) provide direct import compatibility (`import cli`, `import checker`, `import io_budget`, etc.).

---

## 2. Deterministic Validation Pipeline (`rta check`)

1. **Preprocess & Support Boundary Tagging:** `rta/engine/preprocess/sdc_preprocess.py` expands safe Tcl constructs while `rta/engine/trust/support_boundary.py` classifies unresolved variables (`TCL_EXECUTION_REQUIRED`), netlist-dependent collections (`NETLIST_REQUIRED`), and out-of-scope constructs (`UNSUPPORTED`) rather than silently dropping them.
2. **Design Context Resolution:** `rta/engine/context/design_context.py` parses structural Verilog to validate `get_ports`, `get_pins`, `get_cells`, `get_nets`, and hierarchy paths (`SDC-055..059`).
3. **Rule Evaluation (`rta/engine/rules/`):** Evaluates <!-- METRICS:start:rule_count -->118 Rules<!-- METRICS:end:rule_count --> (`SDC-*` across `rta/engine/` + cross-corner checks in `rta/tools/corners/mmc.py`, and `CHG-*` in `rta/engine/diff/constraint_diff.py`).
4. **Readiness, Regression Diff & Gate:** Computes 7-dimension readiness, compares semantic findings against a baseline snapshot (`--baseline`), applies waivers, and emits deterministic exit codes (`0` PASS, `1` finding/gate fail, `2` invalid input, `3` engine error).

---

## 3. Hierarchical SoC Budget Pipeline (`rta budget`)

1. **Boundary Closure & MMMC (`rta/engine/budget/io_budget.py`):** Validates `output_delay + interconnect + input_delay + margin` against clock period across `functional_ss_slow`, `functional_ff_fast`, `scan_ss_slow`, and `scan_ff_fast` (`IOB-000..007`), and generates clean block SDCs (`--generate-sdcs`).
2. **Real-RTL Connectivity (`rta/engine/budget/rtl_netlist.py`, `netlist_validation.py`, `rtl_crosscheck.py`):** Elaborates SystemVerilog RTL filesets (module hierarchy, parameters, generate loops, buses, directions) and optionally compares against external `surelog` or `verilator` frontends (`--xml-only` `< 5.046`, `--json-only` `>= 5.046`).
3. **Type-Aware CDC (`rta/engine/budget/cdc_validation.py`):** Enforces crossing-type contracts (`control`, `data`, `quasi_static`, `reset`, `scan`, `source_synchronous`, `custom`) under `IOB-CDC-001..006`.
4. **Closed-Loop STA Feedback (`rta/engine/budget/sta_adapters.py`, `sta_feedback.py`):** Parses Synopsys PrimeTime, Cadence Tempus, and OpenSTA timing reports (`IOB-STA-*`) and produces non-destructive budget change proposals.
5. **Tamper-Evident Governance (`rta/engine/budget/governance.py`, `ed25519.py`):** Chains SHA-256 `content_hash` + `revision_history` hashes, optionally signs/verifies approvals with pure-Python RFC 8032 Ed25519, and verifies PR diffs against Git base commits (`verify-governance`).

---

## 4. Single Source of Truth (SSOT) for Documentation & Metrics

- [`rta/evidence/manifest/RELEASE_EVIDENCE.json`](../rta/evidence/manifest/RELEASE_EVIDENCE.json) holds verified version, test count (<!-- METRICS:start:test_count_raw -->942<!-- METRICS:end:test_count_raw --> engine tests in `rta/tests/`, <!-- METRICS:start:repo_test_count_raw -->1876<!-- METRICS:end:repo_test_count_raw --> full repository total), unified check total (<!-- METRICS:start:total_checks_raw -->174<!-- METRICS:end:total_checks_raw -->: <!-- METRICS:start:rule_count_raw -->118<!-- METRICS:end:rule_count_raw --> SDC/CHG rules + <!-- METRICS:start:iob_engine_rule_count_raw -->35<!-- METRICS:end:iob_engine_rule_count_raw --> IOB engine rules + <!-- METRICS:start:iob_diagnostic_code_count_raw -->21<!-- METRICS:end:iob_diagnostic_code_count_raw --> IOB diagnostic codes), <!-- METRICS:start:golden_runner_count_raw -->9<!-- METRICS:end:golden_runner_count_raw --> golden runners, and <!-- METRICS:start:benchmark_suites_raw -->42<!-- METRICS:end:benchmark_suites_raw --> benchmark suites.
- `python rta/evidence/build_evidence.py --check`, `python scripts/docs/sync_metrics.py --check`, `python scripts/docs/gen_cli_reference.py --check`, and `python scripts/docs/gen_rules_reference.py --check` enforce live synchronization in CI.
