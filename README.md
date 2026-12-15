# <!-- METRICS:start:product_name -->Ṛta Constraint Intelligence with I/O Budgeting<!-- METRICS:end:product_name -->

> **Ṛta brings order to timing intent, transforming constraints into trusted engineering knowledge through deterministic precision.**

<p align="center">
<!-- METRICS:start:version_badge -->
  <img src="https://img.shields.io/badge/Version-2.0.0-blue" alt="Version">
<!-- METRICS:end:version_badge -->
  <img src="https://img.shields.io/badge/Python-3.10+-yellow" alt="Python">
  <img src="https://img.shields.io/badge/License-MIT-green" alt="License">
  <img src="https://img.shields.io/badge/Platform-Linux%20%7C%20macOS%20%7C%20Windows-gray" alt="Platform">
  <img src="https://img.shields.io/github/actions/workflow/status/RAMA-L7/rta-constraint-intelligence/ci.yml?branch=main" alt="CI">
  <img src="https://img.shields.io/pypi/v/rta-constraint-intelligence" alt="PyPI version">
</p>

<p align="center">
  <a href="https://RAMA-L7.github.io/rta-constraint-intelligence/">🌐 Website</a> ·
  <a href="https://pypi.org/project/rta-constraint-intelligence/">📦 PyPI</a> ·
  <a href="docs/reference/cli.md">📖 CLI Reference</a> ·
  <a href="docs/reference/rules.md">📏 Rules Catalog</a> ·
  <a href="rta/evidence/manifest/RELEASE_EVIDENCE.json">🧾 Release Evidence</a>
</p>

---

**<!-- METRICS:start:product_name -->Ṛta Constraint Intelligence with I/O Budgeting<!-- METRICS:end:product_name -->** is one unified, zero-LLM, deterministic pre-STA constraint intelligence engine combining block-level **SDC** validation (`rta check`) with hierarchical SoC I/O-budget, 4-corner MMMC, real-RTL/CDC, STA feedback, and governance verification (`rta budget`).

> **Scope & Honesty:** **READY ≠ STA signoff. Coverage ≠ correctness. Budget, CDC, Governance, and CI PASS ≠ timing closure or formal CDC signoff.** Ṛta validates SDC file intent, hierarchical boundary contracts, structural references, and change provenance before PrimeTime/Tempus/OpenSTA — never instead of them.

Backed by <!-- METRICS:start:test_count -->**941 pytest tests**<!-- METRICS:end:test_count --> in the core engine (`rta/tests/`, <!-- METRICS:start:repo_test_count_raw -->1791<!-- METRICS:end:repo_test_count_raw --> collected repository-wide), **<!-- METRICS:start:total_checks_raw -->174<!-- METRICS:end:total_checks_raw --> total checks** (<!-- METRICS:start:rule_count -->118 Rules<!-- METRICS:end:rule_count --> `SDC-*`/`CHG-*` + <!-- METRICS:start:iob_engine_rule_count_raw -->35<!-- METRICS:end:iob_engine_rule_count_raw --> IOB engine rules + <!-- METRICS:start:iob_diagnostic_code_count_raw -->21<!-- METRICS:end:iob_diagnostic_code_count_raw --> IOB diagnostic codes), <!-- METRICS:start:golden_runner_count -->**9 golden runners**<!-- METRICS:end:golden_runner_count -->, and <!-- METRICS:start:benchmark_suites -->**42 benchmark suites**<!-- METRICS:end:benchmark_suites --> — synced from [`RELEASE_EVIDENCE.json`](rta/evidence/manifest/RELEASE_EVIDENCE.json).

---

## Install & 5-Minute Quickstart

```bash
pip install rta-constraint-intelligence
rta --version
```

Validate a standalone SDC file, run structural Verilog netlist checks, or verify hierarchical SoC I/O budgets:

```bash
# Block-level SDC validation (text / JSON / SARIF 2.1.0 / CI gate)
rta check design.sdc
rta check design.sdc --netlist design.v --top top --format sarif > results.sarif

# Hierarchical SoC I/O-budget, 4-corner MMMC & type-aware CDC verification
rta budget --manifest io_budget.json --require-scenarios standard --format html -o budget_report.html

# Reproduce the offline PULP Croc governance & E2E lifecycle demos
python scripts/demo/governance_demo.py --out-dir .demo-out
python scripts/demo_croc_e2e.py --out-dir .croc-out
```

See [**Ṛta in 5 Minutes**](docs/features/README-15-five-minute-workflow.md) or the [**CLI User Guide**](docs/features/README-11-cli-user-guide.md) for full walkthroughs and Docker setup.

---

## Feature Summary

| # | Capability | CLI / Surface | Guide |
|---:|---|---|---|
| 1 | **Checker & Safe-Tcl Preprocess** | `rta check` | [README-01-checker](docs/features/README-01-checker.md) |
| 2 | **SDC Generator** | `rta generate` | [README-02-generator](docs/features/README-02-generator.md) |
| 3 | **Semantic Constraint Diff** | `rta diff` | [README-03-diff](docs/features/README-03-diff.md) |
| 4 | **Clock Relation Analyzer** | `rta analyze clock-relations` | [README-04-clock-relations](docs/features/README-04-clock-relations.md) |
| 5 | **Multi-Corner Manager (MMC)** | `rta corners` | [README-05-mmc](docs/features/README-05-mmc.md) |
| 6 | **Constraint Coverage & Netlist Context** | `rta coverage`, `--netlist` | [README-06-coverage](docs/features/README-06-coverage.md) |
| 7 | **Custom Rules Policy Engine** | `rta check --custom-rules` | [README-07-custom-rules](docs/features/README-07-custom-rules.md) |
| 8 | **Unified Rules & Checks Catalog** (<!-- METRICS:start:total_checks_raw -->174<!-- METRICS:end:total_checks_raw -->: <!-- METRICS:start:rule_count_raw -->118<!-- METRICS:end:rule_count_raw --> `SDC-*`/`CHG-*` + <!-- METRICS:start:iob_total_count_raw -->56<!-- METRICS:end:iob_total_count_raw --> `IOB-*`) | `rta rules` | [README-08-rules-registry](docs/features/README-08-rules-registry.md) |
| 9 | **Self-Contained HTML Signoff Reports** | `rta report` | [README-09-reports](docs/features/README-09-reports.md) |
| 10 | **Workspace & Retired Streamlit UI** | `rta/workspace/`, `rta web` | [README-10-web-ui](docs/features/README-10-web-ui.md) |
| 11 | **Linter, Converter & Batch Runner** | `rta lint`, `convert`, `batch` | [README-11-cli-user-guide](docs/features/README-11-cli-user-guide.md) |
| 12 | **CI Quality Gates & Structured Waivers** | `--baseline --gate`, `--waivers` | [README-14-ci-gate](docs/features/README-14-ci-gate.md) |
| 13 | **MCP Server & Multi-Source Context (14 tools)** | `rta-mcp` | [README-16](docs/features/README-16-mcp-server.md) · [README-18](docs/features/README-18-mcp-multi-source.md) |
| 14 | **Hierarchical I/O Budget, MMMC, CDC, STA & Governance** | `rta budget` | [README-19-budget](docs/features/README-19-budget.md) |

---

## Documentation Index

| Area | Resources |
|---|---|
| **Docs Hub & Onboarding** | [`docs/README.md`](docs/README.md) · [Getting Started](docs/GETTING_STARTED.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [`docs/features/`](docs/features/) (`README-01`..`19`) · [CLI Guide](docs/features/README-11-cli-user-guide.md) |
| **Reference (Auto-Generated & Schemas)** | [`docs/reference/cli.md`](docs/reference/cli.md) · [`docs/reference/rules.md`](docs/reference/rules.md) · [`docs/reference/configuration.md`](docs/reference/configuration.md) · [`docs/reference/json-schema.md`](docs/reference/json-schema.md) |
| **Release, Evidence & Archive** | [`CHANGELOG.md`](CHANGELOG.md) · [v2.0.0 Release Notes](docs/release/RELEASE_NOTES_v2.0.0.md) · [Release Checklist](docs/release/V2_BETA_RELEASE_CHECKLIST.md) · [`RELEASE_EVIDENCE.json`](rta/evidence/manifest/RELEASE_EVIDENCE.json) · [Docs Audit](docs/AUDIT.md) · [Historical Archive](docs/archive/) |
| **Architecture & Contributing** | [Architecture](docs/ARCHITECTURE.md) · [Trust Model (Archived)](docs/archive/rta_docs/rta/TRUST_MODEL.md) · [Operating System](rta/docs/company/OPERATING_SYSTEM.md) · [Benchmark Map (Archived)](docs/archive/rta_docs/rta/BENCHMARK_EVIDENCE_MAP.md) · [`CONTRIBUTING.md`](CONTRIBUTING.md) |

---

## License & Attribution

MIT License ([`LICENSE`](LICENSE)).  
*Built by RAMA-L7 — deterministic constraint intelligence for digital design.*
