# Ṛta Self-Contained Hierarchical I/O-Budget Example

This directory ships inside the `rta-constraint-intelligence` Python wheel so any installed user can run end-to-end hierarchical budgeting, RTL netlist checks, and MMMC scenario generation offline with zero external repository checkout.

## Contents

- `rtl_fileset.json` — minimal SystemVerilog fileset using `"top": "top_soc"` (also accepts `"top_module"`)
- `rtl/top_soc.sv`, `rtl/blk_tx.sv`, `rtl/blk_rx.sv` — 2-block RTL SoC (`u_tx` -> `u_rx` over `tx_data_w[7:0]`) with `u_rst_sync` reset synchronizer and `scan_en`
- `sdcs/blk_tx.sdc`, `sdcs/blk_rx.sdc`, `sdcs/scan/*.sdc` — functional and scan block SDCs matching contract delays
- `io_budget.json` — 4-scenario MMMC + CDC-ready contract (`functional_ss_slow`, `functional_ff_fast`, `scan_ss_slow`, `scan_ff_fast`)
- `flat_seed_template.json` — starter `--seed` manifest template for flat single-module cores
- `sample_opensta.rpt` — sample OpenSTA timing report matching `io_budget.json` for `import-sta` -> `update-from-sta`

## Commands

Run from any shell where `rta` is installed (locate the installed directory with Python `import rta.examples.budget_demo as d; print(d.__path__[0])`):

```bash
# 1. Validate hierarchical I/O budget against block SDCs, real RTL connectivity, and CDC rules
rta budget --manifest io_budget.json --rtl-fileset rtl_fileset.json --require-scenarios standard --check-cdc

# 2. Scaffold a draft budget manifest directly from RTL
rta budget init-from-rtl --rtl-fileset rtl_fileset.json -o draft_budget.json

# 3. Render a self-contained HTML I/O-budget report
rta budget report --manifest io_budget.json --rtl-fileset rtl_fileset.json --format html -o budget_report.html

# 4. Generate per-scenario block SDC scaffolds
rta budget --manifest io_budget.json --generate-sdcs out_sdcs

# 5. Import sample OpenSTA timing report and propose budget adjustments
rta budget import-sta --manifest io_budget.json --sta-report sample_opensta.rpt --strict -o sta_feedback.json
rta budget update-from-sta --manifest io_budget.json --feedback sta_feedback.json -o proposed.json
```
