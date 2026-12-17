# Getting Started with Ṛta

This guide walks through installing Ṛta <!-- METRICS:start:version_v -->v2.0.6<!-- METRICS:end:version_v -->, running your first block-level SDC check, and executing the v2.0 hierarchical SoC I/O-budget and governance workflow.

---

## 1. Install and Verify

Requires Python <!-- METRICS:start:python_requirement -->>=3.10<!-- METRICS:end:python_requirement --> and `pyyaml`.

```bash
pip install rta-constraint-intelligence
# Or from a source checkout:
pip install -e .

rta --version
```

---

## 2. Block-Level SDC Validation (5 Minutes)

Run deterministic rule checks against a single `.sdc` file or pair it with structural Verilog context (`--netlist` + `--top`):

```bash
# SDC-only check (flags syntax, clock, delay, and exception issues)
rta check engineer_test_kit/01_block_full/apb_uart.sdc

# Design-aware check (resolves get_ports/get_pins/get_cells and reset/scan trees)
rta check engineer_test_kit/01_block_full/apb_uart.sdc \
  --netlist engineer_test_kit/01_block_full/apb_uart_netlist.v \
  --top apb_uart_top

# SARIF 2.1.0 report for CI code-scanning dashboards
rta check engineer_test_kit/01_block_full/apb_uart.sdc --format sarif --output rta.sarif
```

See [Feature 15: Five-Minute Workflow](features/README-15-five-minute-workflow.md) and [CI Gate Guide](features/README-14-ci-gate.md) for policy gating (`--save-baseline`, `--baseline`, `--gate STRICT`).

---

## 3. Hierarchical SoC I/O-Budget & Governance (`rta budget`)

Validate block-to-block boundary timing contracts across 4 MMMC scenarios (`functional_ss_slow`, `functional_ff_fast`, `scan_ss_slow`, `scan_ff_fast`), SystemVerilog RTL wiring, CDC crossing types, STA report imports, and SHA-256 / Ed25519 governance:

```bash
# Bundled wheel-included quick example (works anywhere after pip install):
python -c "import rta.examples.budget_demo as d; print(d.__path__[0])"
rta budget --manifest rta/examples/budget_demo/io_budget.json --rtl-fileset rta/examples/budget_demo/rtl_fileset.json --require-scenarios standard --check-cdc

# For flat single-module cores with zero inter-block instances:
# copy rta/examples/budget_demo/flat_seed_template.json for --seed, or pass opt-in --pad-block

# 1. Validate Croc closure, MMMC matrix, and generate standalone HTML + SARIF reports
rta budget report \
  --manifest benchmarks/croc_budget/croc_io_budget.json \
  --require-scenarios standard \
  --format html -o budget_report.html

# 2. Run type-aware CDC validation on cross-clock interfaces
rta budget cdc --manifest benchmarks/croc_budget/croc_io_budget.json --format json

# 3. Import PrimeTime / Tempus / OpenSTA timing report and draft a budget proposal
rta budget import-sta \
  --manifest benchmarks/croc_budget/croc_io_budget.json \
  --feedback tests/fixtures/sta_reports/pt_full_pos.rpt \
  --strict \
  --output sta_feedback.json

rta budget update-from-sta \
  --manifest benchmarks/croc_budget/croc_io_budget.json \
  --feedback sta_feedback.json \
  --output proposed_budget.json

# 4. Run the full offline Croc governance lifecycle demo
python scripts/demo/governance_demo.py --out-dir artifacts/demo_out
```

For real-RTL elaboration (`--rtl-fileset`), optional Surelog/Verilator cross-checking (`cross-check-rtl`), and Ed25519 approval signing (`keygen`, `approve`, `verify-governance`), see [Feature 19: I/O Budget](features/README-19-budget.md).

---

## Next Steps

- Full command and option inventory: [CLI Reference](reference/cli.md)
- Complete rule catalog (<!-- METRICS:start:rule_count -->118 Rules<!-- METRICS:end:rule_count -->): [Rules Reference](reference/rules.md)
- Diagnostic & error recovery: [Troubleshooting](TROUBLESHOOTING.md)
