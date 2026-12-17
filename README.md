# <!-- METRICS:start:product_name -->Ṛta Constraint Intelligence with I/O Budgeting<!-- METRICS:end:product_name -->

> **Ṛta brings order to timing intent, transforming constraints into trusted engineering knowledge through deterministic precision.**

<p align="center">
<!-- METRICS:start:version_badge -->
  <img src="https://img.shields.io/badge/Version-2.0.4-blue" alt="Version">
<!-- METRICS:end:version_badge -->
  <img src="https://img.shields.io/badge/Python-3.10+-yellow" alt="Python">
  <img src="https://img.shields.io/badge/License-MIT-green" alt="License">
  <img src="https://img.shields.io/badge/Platform-Linux%20%7C%20macOS%20%7C%20Windows-gray" alt="Platform">
  <img src="https://img.shields.io/github/actions/workflow/status/RAMA-L7/rta-constraint-intelligence/ci.yml?branch=main" alt="CI">
  <img src="https://img.shields.io/pypi/v/rta-constraint-intelligence" alt="PyPI version">
</p>

<p align="center">
  <a href="https://rama-l7.github.io/rta-constraint-intelligence/">🌐 Website</a> ·
  <a href="https://pypi.org/project/rta-constraint-intelligence/">📦 PyPI</a> ·
  <a href="https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/reference/cli.md">📖 CLI Reference</a> ·
  <a href="https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/reference/rules.md">📏 Rules Catalog</a> ·
  <a href="https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/rta/evidence/manifest/RELEASE_EVIDENCE.json">🧾 Release Evidence</a>
</p>

---

**<!-- METRICS:start:product_name -->Ṛta Constraint Intelligence with I/O Budgeting<!-- METRICS:end:product_name -->** is one unified, zero-LLM, deterministic pre-STA constraint intelligence engine combining block-level **SDC** validation (`rta check`) with hierarchical SoC I/O-budget, 4-corner MMMC, real-RTL/CDC, STA feedback, and governance verification (`rta budget`).

> **Scope & Honesty:** **READY ≠ STA signoff. Coverage ≠ correctness. Budget, CDC, Governance, and CI PASS ≠ timing closure or formal CDC signoff.** Ṛta validates SDC file intent, hierarchical boundary contracts, structural references, and change provenance before PrimeTime/Tempus/OpenSTA — never instead of them.

Backed by <!-- METRICS:start:test_count -->**942 pytest tests**<!-- METRICS:end:test_count --> in the core engine (`rta/tests/`, <!-- METRICS:start:repo_test_count_raw -->1875<!-- METRICS:end:repo_test_count_raw --> collected repository-wide), **<!-- METRICS:start:total_checks_raw -->174<!-- METRICS:end:total_checks_raw --> total checks** (<!-- METRICS:start:rule_count -->118 Rules<!-- METRICS:end:rule_count --> `SDC-*`/`CHG-*` + <!-- METRICS:start:iob_engine_rule_count_raw -->35<!-- METRICS:end:iob_engine_rule_count_raw --> IOB engine rules + <!-- METRICS:start:iob_diagnostic_code_count_raw -->21<!-- METRICS:end:iob_diagnostic_code_count_raw --> IOB diagnostic codes), <!-- METRICS:start:golden_runner_count -->**9 golden runners**<!-- METRICS:end:golden_runner_count -->, and <!-- METRICS:start:benchmark_suites -->**42 benchmark suites**<!-- METRICS:end:benchmark_suites --> — synced from [`RELEASE_EVIDENCE.json`](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/rta/evidence/manifest/RELEASE_EVIDENCE.json).

---

## Install & 5-Minute Quickstart

```bash
pip install rta-constraint-intelligence
rta --version
```

Validate a standalone SDC file, inspect the bundled RTL+SDC budget demo shipped inside the wheel, or run full Croc demos:

```bash
# Block-level SDC validation (exits 0 on clean/warnings-only, 1 on errors or --gate failure, 2 invalid input, 3 engine error)
rta check design.sdc
rta check design.sdc --netlist design.v --top top --format sarif > results.sarif

# Try the self-contained budget + RTL demo shipped in the installed wheel (rta/examples/budget_demo/)
rta budget --manifest rta/examples/budget_demo/io_budget.json --rtl-fileset rta/examples/budget_demo/rtl_fileset.json --require-scenarios standard

# Or from any directory after pip install: generate a self-contained HTML report
rta budget --manifest io_budget.json --require-scenarios standard --format html -o budget_report.html

# Reproduce the offline PULP Croc governance & E2E lifecycle demos (from repo checkout)
python scripts/demo/governance_demo.py --out-dir .demo-out
python scripts/demo_croc_e2e.py --out-dir .croc-out
```

See [**Ṛta in 5 Minutes**](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-15-five-minute-workflow.md), the [**Hierarchical Budget Guide**](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-19-budget.md), or the [**CLI User Guide**](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-11-cli-user-guide.md) for full walkthroughs.

---

## Feature Summary

| # | Capability | CLI / Surface | Guide |
|---:|---|---|---|
| 1 | **Checker & Safe-Tcl Preprocess** | `rta check` | [README-01-checker](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-01-checker.md) |
| 2 | **SDC Generator** | `rta generate` | [README-02-generator](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-02-generator.md) |
| 3 | **Semantic Constraint Diff** | `rta diff` | [README-03-diff](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-03-diff.md) |
| 4 | **Clock Relation Analyzer** | `rta analyze clock-relations` | [README-04-clock-relations](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-04-clock-relations.md) |
| 5 | **Multi-Corner Manager (MMC)** | `rta corners` | [README-05-mmc](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-05-mmc.md) |
| 6 | **Constraint Coverage & Netlist Context** | `rta coverage`, `--netlist` | [README-06-coverage](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-06-coverage.md) |
| 7 | **Custom Rules Policy Engine** | `rta check --custom-rules` | [README-07-custom-rules](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-07-custom-rules.md) |
| 8 | **Unified Rules & Checks Catalog** (<!-- METRICS:start:total_checks_raw -->174<!-- METRICS:end:total_checks_raw -->: <!-- METRICS:start:rule_count_raw -->118<!-- METRICS:end:rule_count_raw --> `SDC-*`/`CHG-*` + <!-- METRICS:start:iob_total_count_raw -->56<!-- METRICS:end:iob_total_count_raw --> `IOB-*`) | `rta rules` | [README-08-rules-registry](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-08-rules-registry.md) |
| 9 | **Self-Contained HTML Signoff Reports** | `rta report` | [README-09-reports](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-09-reports.md) |
| 10 | **Retired Web UI Notice** *(CLI & HTML reports are active)* | `rta web` *(retired)* | [README-10-web-ui](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-10-web-ui.md) |
| 11 | **Linter, Converter & Batch Runner** | `rta lint`, `convert`, `batch` | [README-11-cli-user-guide](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-11-cli-user-guide.md) |
| 12 | **CI Quality Gates & Structured Waivers** | `--baseline --gate`, `--waivers` | [README-14-ci-gate](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-14-ci-gate.md) |
| 13 | **MCP Server & Multi-Source Context (14 tools)** | `rta-mcp` | [README-16](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-16-mcp-server.md) · [README-18](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-18-mcp-multi-source.md) |
| 14 | **Hierarchical I/O Budget, MMMC, CDC, STA & Governance** | `rta budget` | [README-19-budget](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-19-budget.md) |

---

## Documentation Index

| Area | Resources |
|---|---|
| **Docs Hub & Onboarding** | [`docs/README.md`](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/README.md) · [Getting Started](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/GETTING_STARTED.md) · [Troubleshooting](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/TROUBLESHOOTING.md) · [`docs/features/`](https://github.com/RAMA-L7/rta-constraint-intelligence/tree/main/docs/features) (`README-01`..`19`) · [CLI Guide](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/features/README-11-cli-user-guide.md) |
| **Reference (Auto-Generated & Schemas)** | [`docs/reference/cli.md`](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/reference/cli.md) · [`docs/reference/rules.md`](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/reference/rules.md) · [`docs/reference/configuration.md`](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/reference/configuration.md) · [`docs/reference/json-schema.md`](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/reference/json-schema.md) |
| **Release, Evidence & Archive** | [`CHANGELOG.md`](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/CHANGELOG.md) · [v2.0.0 Release Notes](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/release/RELEASE_NOTES_v2.0.0.md) · [Release Checklist](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/release/V2_BETA_RELEASE_CHECKLIST.md) · [`RELEASE_EVIDENCE.json`](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/rta/evidence/manifest/RELEASE_EVIDENCE.json) · [Docs Audit](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/AUDIT.md) · [Historical Archive](https://github.com/RAMA-L7/rta-constraint-intelligence/tree/main/docs/archive) |
| **Architecture & Contributing** | [Architecture](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/ARCHITECTURE.md) · [Trust Model (Archived)](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/archive/rta_docs/rta/TRUST_MODEL.md) · [Operating System](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/rta/docs/company/OPERATING_SYSTEM.md) · [Benchmark Map (Archived)](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/docs/archive/rta_docs/rta/BENCHMARK_EVIDENCE_MAP.md) · [`CONTRIBUTING.md`](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/CONTRIBUTING.md) |

---

## License & Attribution

MIT License ([`LICENSE`](https://github.com/RAMA-L7/rta-constraint-intelligence/blob/main/LICENSE)).  
*Built by RAMA-L7 — deterministic constraint intelligence for digital design.*
