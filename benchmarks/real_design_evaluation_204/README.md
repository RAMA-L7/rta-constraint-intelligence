# Real-design evaluation evidence — Ṛta v2.0.4

This folder records what `rta-constraint-intelligence` **2.0.4** actually did when it was
run on four real open-source cores. It is an evidence sample, not a benchmark claim:
the raw transcripts are included so every number below can be re-checked.

- **Tool:** `rta-constraint-intelligence==2.0.4`, installed from PyPI in a fresh venv
- **Engine version:** `Ṛta v2.0.4 — Ṛta Constraint Intelligence with I/O Budgeting (174 checks: 118 SDC/CHG rules + 35 IOB engine rules + 21 IOB diagnostic codes)`
- **Platform:** Windows, Python 3.12
- **Date:** 2026-12-16
- **Nothing in the tool, its source or its docs was modified for this run.**

## Designs

The RTL and SDC files are the upstream OpenROAD-flow-scripts versions, downloaded from
`github.com/The-OpenROAD-Project/OpenROAD-flow-scripts` (`flow/designs/...`), not vendored
here. The reproduce script fetches them again.

| Design | Top module | SDC clock period | RTL files |
|---|---|---:|---|
| `dynamic_node` | `dynamic_node_top_wrap` | 2.0 ns | `dynamic_node.pickle.v` |
| `tpu` | `tpu` | 1.0 ns | `tpu.sv`, `tpu_array.sv`, `tpu_pe.sv` |
| `tinyRocket` | `RocketTile` | 1.2 ns | `AsyncResetReg.v`, `ClockDivider2.v`, `ClockDivider3.v`, `freechips.rocketchip.system.TinyConfig.v`, `plusarg_reader.v` |
| `jpeg` | `jpeg_encoder` | 1.0 ns | 13 files from `src/jpeg` + `include/` |

## Commands

```powershell
rta --version
rta check constraint.sdc
rta check constraint.sdc --json --output c.json
rta check constraint.sdc --netlist <rtl> --top <top>
rta coverage constraint.sdc --netlist <rtl> --top <top>
rta analyze clock-relations constraint.sdc --verbose
rta lint constraint.sdc
rta convert constraint.sdc --json
rta diff constraint.sdc constraint.sdc
rta report check constraint.sdc --output r.html
rta batch check .                      # over the four .sdc inputs

# I/O budget, clock period taken from each design's own SDC
rta budget init-from-rtl --rtl-fileset fileset.json --pad-block --sdc constraint.sdc -o manifest.json
rta budget --manifest manifest.json --generate-sdcs sdcs --per-scenario
rta budget --manifest sdcs\budget_manifest.json --require-scenarios standard
rta budget --manifest sdcs\budget_manifest.json --require-scenarios standard --check-cdc
```

## `rta check` results

| Design | Errors | Warnings | Readiness | Exit |
|---|---:|---:|---|---:|
| `dynamic_node` | 692 | 2 | `BLOCKED` | 1 |
| `tpu` | 0 | 4 | `REVIEW_REQUIRED` | 0 |
| `tinyRocket` | 2 | 1 | `BLOCKED` | 1 |
| `jpeg` | 0 | 4 | `REVIEW_REQUIRED` | 0 |

- `dynamic_node`: 361 × `SDC-008` and 331 × `SDC-009` — the design's SDC sets 2.1 ns
  input/output delays against a 2.0 ns virtual clock, so every constrained port has no
  timing margin. This is a real property of the upstream SDC, reported once per port.
- `tinyRocket`: `SDC-005` / `SDC-006` — the SDC defines a clock but no input/output delays.
  Also a real property of the upstream SDC.
- `tpu` / `jpeg`: no errors; the four warnings on each are `SDC-024` (no clock groups),
  `SDC-028`, `SDC-029` (no hold delays) and `SDC-030` (no propagated clock).

Per-rule counts are in `check_summaries.json`. `batch_summary.txt` shows the same
verdicts when the four files are checked in one batch (2 OK, 2 with errors).

## I/O-budget results (pad-block mode)

| Design | Interfaces | Scenario checks | Result | Exit |
|---|---:|---:|---|---:|
| `dynamic_node` | 16 | 64 | PASS, 0 findings | 0 |
| `tpu` | 2 | 8 | PASS, 0 findings | 0 |
| `tinyRocket` | 624 | 2496 | PASS, 0 findings | 0 |
| `jpeg` | 6 | 24 | PASS, 0 findings | 0 |

- Each manifest's clock period came from the design's own SDC (`2.0`, `1.0`, `1.2`, `1.0` ns)
  via `--sdc`; none was the old 10 ns default.
- Generated manifests set `cdc_validation: false`; CDC is opt-in.
- `--check-cdc` on `jpeg` exits 1 with a real finding:
  `[IOB-CDC-005] scan scenarios present without scan-mode clocking isolation`.
- The full budget transcripts are in `budget/`. The `tinyRocket` transcript is trimmed
  (2496 identical PASS lines); the summary lines are preserved.

## Samples

- `samples/jpeg_check_report.html` — SDC quality report for `jpeg`
- `samples/tpu_budget_report.html` — I/O-budget report for `tpu`

## Limitations of this sample

- The RTL was passed as `--netlist` design context; this is structural parsing, not
  elaboration through a synthesis tool.
- No PrimeTime/Tempus/OpenSTA report was available, so `import-sta` is not covered here
  (it was exercised separately with the packaged sample report).
- Surelog/Verilator are not installed on this machine, so `cross-check-rtl` exits 2
  (documented behaviour).
- These four designs are used as inputs only. Their own constraint errors are reported
  above as results, not as tool defects.

## Reproduce

```powershell
.\reproduce.ps1
```

It downloads the four designs from OpenROAD-flow-scripts into `work/`, installs
`rta-constraint-intelligence==2.0.4` into a local venv if needed, and re-runs the check
and budget commands. Outputs land in `work/out/`.
