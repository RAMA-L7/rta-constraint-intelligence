# Ṛta Documentation Index

> **Release:** <!-- METRICS:start:version_v -->v2.0.0<!-- METRICS:end:version_v --> · **Rules:** <!-- METRICS:start:rule_count -->118 Rules<!-- METRICS:end:rule_count --> + `60` `IOB-*` budget/CDC/governance diagnostics · **SSOT:** [`rta/evidence/manifest/RELEASE_EVIDENCE.json`](../rta/evidence/manifest/RELEASE_EVIDENCE.json)

---

## Core Entry Points

| Guide | Audience | Purpose |
|---|---|---|
| [Getting Started](GETTING_STARTED.md) | New users & RTL/STA engineers | Install `rta`, validate a block SDC, and run the v2.0 Croc I/O-budget workflow |
| [Architecture](ARCHITECTURE.md) | Maintainers & integrators | Module layout, root compatibility shims, trust boundaries, and SSOT metric sync |
| [Troubleshooting](TROUBLESHOOTING.md) | CI & design engineers | Exit codes (`0`/`1`/`2`/`3`), `[SDC-*]`/`[IOB-*]` diagnostics, and tool fallbacks |
| [Documentation Audit](AUDIT.md) | Docs maintainers | SSOT audit ledger and post-repair tracking |

---

## Reference Documentation

| Document | Contents |
|---|---|
| [CLI Reference](reference/cli.md) | Auto-generated `--help` specification for all 14 top-level commands and `rta budget` actions |
| [Rules Reference](reference/rules.md) | Auto-generated catalog of <!-- METRICS:start:rule_count_codes -->118 rule codes<!-- METRICS:end:rule_count_codes --> (`SDC-*` / `CHG-*`) |
| [Configuration Reference](reference/configuration.md) | Waivers, baseline policies, netlist contexts, MMMC corners, and governance keys |
| [JSON & Report Schemas](reference/json-schema.md) | Machine-readable output schemas (`check`, `sarif`, `budget`, `import-sta`, `RELEASE_EVIDENCE.json`) |

---

## Feature Guides

| Area | Guide |
|---|---|
| Block Validation, Generation & Diff | [Checker](features/README-01-checker.md) · [Generator](features/README-02-generator.md) · [Diff](features/README-03-diff.md) · [Linter](features/README-01-checker.md) · [Five-Minute Workflow](features/README-15-five-minute-workflow.md) |
| Clocks, MMC, Coverage & Rules | [Clock Relations](features/README-04-clock-relations.md) · [MMC / Corners](features/README-05-mmc.md) · [Coverage](features/README-06-coverage.md) · [Custom Rules](features/README-07-custom-rules.md) · [Rules Registry](features/README-08-rules-registry.md) · [Rule Authoring](features/README-12-rule-authoring.md) |
| Reporting, CI & Examples | [Reports](features/README-09-reports.md) · [Web UI (Retired Notice)](features/README-10-web-ui.md) · [CLI User Guide](features/README-11-cli-user-guide.md) · [Example Library](features/README-13-example-library.md) · [CI Gate](features/README-14-ci-gate.md) |
| MCP Integration | [MCP Server](features/README-16-mcp-server.md) · [MCP Exercises](features/README-17-mcp-exercises.md) · [Multi-Source MCP](features/README-18-mcp-multi-source.md) |
| v2.0 Hierarchical SoC I/O Budget | [I/O Budget, MMMC, RTL/CDC, STA & Governance](features/README-19-budget.md) |

---

## Release, Governance & Archive

- **Release:** [v2.0.0 GA Release Notes](release/RELEASE_NOTES_v2.0.0.md) · [v2.0 Beta Checklist](release/V2_BETA_RELEASE_CHECKLIST.md) · [CHANGELOG](../CHANGELOG.md)
- **Governance Template:** [CODEOWNERS Example](governance/CODEOWNERS.example)
- **Historical Archive:** [`docs/archive/`](archive) (archived `v1.3`–`v1.5` product specs, migration audits, internal architecture plans, and phase evidence reports)

> **Scope & Signoff Boundary:** Ṛta performs deterministic structural/semantic constraint checking, I/O-budget contract verification, type-aware CDC hygiene checks, and governance auditing. A `PASS` verdict never replaces vendor STA or CDC signoff.
