# Feature 19: Hierarchical SoC I/O-Budget, CDC, STA Import & Governance (`rta budget`)

> **Modules:** `rta/engine/budget/{io_budget,budget_html,budget_sarif,cdc_validation,netlist_validation,rtl_netlist,rtl_crosscheck,sta_adapters,sta_feedback,governance,ed25519}.py` · **CLI:** `rta budget` · **Status:** General Availability (`v2.0.0`)

---

## Scope within Ṛta Constraint Intelligence with I/O Budgeting

As one unified toolkit, `rta check` validates **block-level SDC files** against <!-- METRICS:start:rule_count_raw -->118<!-- METRICS:end:rule_count_raw --> `SDC-*`/`CHG-*` rules, and `rta budget` verifies **SoC hierarchical block boundaries** across **<!-- METRICS:start:iob_total_count_raw -->56<!-- METRICS:end:iob_total_count_raw --> `IOB-*` checks** (<!-- METRICS:start:iob_engine_rule_count_raw -->35<!-- METRICS:end:iob_engine_rule_count_raw --> engine rules + <!-- METRICS:start:iob_diagnostic_code_count_raw -->21<!-- METRICS:end:iob_diagnostic_code_count_raw --> diagnostic codes) — **<!-- METRICS:start:total_checks -->174 checks<!-- METRICS:end:total_checks --> total**:

- **I/O-Budget Closure (`IOB-000..007`)**: verifies driver `set_output_delay` + interconnect delay + receiver `set_input_delay` + setup/hold margin against the clock period, and flags SDC-vs-manifest drift or missing port constraints.
- **4-Corner MMMC Matrix**: supports `functional_ss_slow` (setup), `functional_ff_fast` (hold), `scan_ss_slow` (setup), and `scan_ff_fast` (hold) via `--require-scenarios standard`, per-scenario SDC generation (`--generate-sdcs <dir> --per-scenario`), baseline snapshots (`--save-baseline` / `--baseline`), and CI gates (`--gate {BLOCKERS_ONLY,NO_REGRESSIONS,STRICT}`).
- **Structural Netlist & Real-RTL Validation (`IOB-RTL-*`, `IOB-NET-*`, `IOB-CMP-*`, `IOB-XCHK-*`)**: elaborates SystemVerilog RTL filesets (`init-from-rtl`, `--rtl-fileset`), diffs modeled manifests (`--compare-manifest`), and cross-checks internal elaboration against optional external `surelog` or `verilator` frontends (`cross-check-rtl`).
- **Type-Aware CDC Validation (`IOB-CDC-001..006`)**: requires explicit `crossing_type` (`control`, `data`, `quasi_static`, `reset`, `scan`, `source_synchronous`, `custom`), `set_clock_groups`, reset synchronizers, and scan clocking (`rta budget cdc`, `--check-cdc`).
- **STA Report Adapters & Closed-Loop Revisions (`IOB-STA-*`)**: parses Synopsys PrimeTime, Cadence Tempus, and OpenSTA timing reports (`import-sta`, `--strict`), computes utilization and remaining slack (`update-from-sta`), and emits reviewable proposals without overwriting approved budgets.
- **Tamper-Evident Governance, Ed25519 Signing & CI Enforcement (`IOB-GOV-*`)**: manages owners (`owner set/show`), immutable SHA-256 `content_hash` + `revision_history` `entry_hash` chains, optional RFC 8032 Ed25519 approval signatures (`keygen`, `approve --signing-key`), rejections (`reject`), diffs/audits (`history`, `export-changes`), and Git-aware PR verification (`verify-governance`).

---

## Core Workflows

### 0. Bundled Self-Contained Example (Included in Wheel)

Every `rta-constraint-intelligence` wheel bundles `rta/examples/budget_demo/` (`io_budget.json`, `rtl_fileset.json` using `"top"`, 2-block SystemVerilog RTL with `rst_sync` + `scan_en`, matching functional/scan SDCs, `flat_seed_template.json`, and `sample_opensta.rpt`) so you can verify `rta budget` without cloning the repository:

```bash
rta budget --manifest rta/examples/budget_demo/io_budget.json --rtl-fileset rta/examples/budget_demo/rtl_fileset.json --require-scenarios standard --check-cdc
rta budget init-from-rtl --rtl-fileset rta/examples/budget_demo/rtl_fileset.json -o draft_budget.json
```

### 1. Validate Budgets, Generate SDCs & Emit Reports

```bash
# Validate manifest against block SDCs across scenarios and emit self-contained HTML
rta budget --manifest croc_io_budget.json --require-scenarios standard --format html -o budget_report.html

# Synthesize clean per-block, per-scenario SDC templates
rta budget --manifest croc_io_budget.json --generate-sdcs out_sdcs/ --per-scenario

# Emit SARIF 2.1.0 and enforce a STRICT CI gate against a saved baseline
rta budget --manifest croc_io_budget.json --format sarif -o budget.sarif
rta budget --manifest croc_io_budget.json --baseline budget_baseline.json --gate STRICT
```

### 2. Real-RTL Netlist, CDC & External Cross-Check

```bash
# Generate initial budget manifest from hierarchical SystemVerilog fileset + real SDC clock periods
# Period precedence: --clock-period > --sdc > --seed > default (conflicts emit warnings)
rta budget init-from-rtl --rtl-fileset croc_rtl_fileset.json --sdc croc_top.sdc --top croc_soc -o proposed_manifest.json
# Note: flat single-module designs with zero discovered interfaces exit 2 ([IOB-SCHEMA]).
# Pass `--seed rta/examples/budget_demo/flat_seed_template.json` or opt-in `--pad-block` for flat blocks.
# Generated manifests default to `"cdc_validation": false` so single-clock / no-scan blocks close cleanly;
# pass `--check-cdc` (or set `"cdc_validation": true`) to enforce strict CDC / DFT checks.

# Validate real RTL connectivity + compare against modeled netlist manifest
rta budget --manifest croc_io_budget.json --rtl-fileset croc_rtl_fileset.json --compare-manifest croc_netlist_manifest.json

# Type-aware CDC validation
rta budget cdc --manifest croc_cdc_budget.json

# Optional Surelog / Verilator AST cross-check (exits 2 cleanly when tool unavailable)
rta budget cross-check-rtl --rtl-fileset croc_rtl_fileset.json --tool auto -o rtl_crosscheck.json
```

### 3. STA Report Import, Proposal, Approval & Ed25519 Signing

```bash
# Import OpenSTA, PrimeTime, or Tempus path reports strictly (--manifest required; outputs {"records": [...]})
rta budget import-sta --manifest croc_io_budget.json --sta-tool opensta --sta-report timing.rpt --strict -o sta_feedback.json

# Propose margin-preserving delay updates without mutating the approved manifest
rta budget update-from-sta --manifest croc_io_budget.json --feedback sta_feedback.json --output proposal.json

# Optional: generate Ed25519 approver keypair (keep private keys strictly outside Git)
rta budget keygen --output approver.key.json --approver sta-lead@example.org --update-key-config .rta/governance_keys.json

# Explicitly approve (or reject) the proposal
rta budget approve --proposal proposal.json --manifest croc_io_budget.json --approver sta-lead@example.org --signing-key approver.key.json --confirm
rta budget reject --proposal proposal.json --reason "Hold margin too tight for corner_ff"
```

### 4. CI Governance Enforcement & Reproducible Demo

```bash
# Verify SHA-256 content hashes, entry_hash chains, required_approvers, Git base-ref diffs, and signatures
rta budget verify-governance --manifest croc_io_budget.json --require-approvals --fail-on-unapproved-change --base-ref origin/main --require-signatures --format json

# Run the offline end-to-end Croc governance lifecycle demo
python scripts/demo/governance_demo.py --out-dir .demo-out
```

See [`.github/workflows/budget-governance.yml`](../../.github/workflows/budget-governance.yml), [`.rta/governance_keys.json`](../../.rta/governance_keys.json), and [`CHANGELOG.md`](../../CHANGELOG.md) for schema examples and CI integration details.

---

> **Non-Signoff Disclaimer:** Budget PASS, CDC PASS, Governance/Signature PASS, and CI PASS verify contract closure, structural intent, and change provenance only — **they never substitute for full-chip Static Timing Analysis (STA) signoff or formal Clock Domain Crossing (CDC) signoff.**
