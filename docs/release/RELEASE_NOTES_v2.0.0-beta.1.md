# Ṛta v2.0.0-beta.1 (`2.0.0b1`)

## New features

- **External SystemVerilog RTL Cross-Check (`rta budget cross-check-rtl`)**: Optional Surelog (preferred) and Verilator frontend integration comparing internal RTL elaboration against external ASTs across module count, instance hierarchy, port directions, bus ranges, net connectivity, generated instances, and unsupported constructs, with `CRITICAL` / `WARNING` / `INFO` classification and JSON, HTML, and text reports.
- **Legacy and Modern Verilator Support**: Automatic Verilator version detection using `--json-only` (`.tree.json` + `.meta.json`) for Verilator `>= 5.046`, `--xml-only` for Verilator `4.0..5.045`, and an actionable `[IOB-XCHK-UNSUP-VER]` error for unsupported versions `< 4.0`.
- **Real STA Timing Report Import Adapters (`rta budget import-sta`)**: Deterministic parsers for Synopsys PrimeTime (`report_timing`), Cadence Tempus (`report_timing`), and OpenSTA (`report_checks`) converting raw STA timing reports into validated `sta_feedback.json` or directly feeding `rta budget update-from-sta` and `rta budget report --feedback`.
- **STA-Report Regression Corpus & Strict Enforcement**: Added a multi-tool, multi-style regression corpus (`tests/fixtures/sta_reports/`), adapter coverage summaries (`parsed_reports`, `mapped_paths`, `unmapped_paths`, `warnings`, `unsupported_constructs`), and `--strict` mode (exit `2` on any unmapped path or parse warning).

## Improvements

- Actionable STA parse and path-mapping diagnostics reporting file path, line number, tool, scenario, interface, port, and failure reason rather than silently skipping unmapped paths.
- Multi-scenario PrimeTime report boundary handling and bus/pin-name resolution across `.sdf`/STA path endpoints.
- Parameter-aware internal `module_port_ranges` tracking in `rta/engine/budget/rtl_netlist.py` for external RTL bus-width comparison.
- Self-contained HTML and JSON cross-check report sections recording external tool name, detected version, selected invocation mode, output files, and parser limitations.

## Known limitations

- Surelog and Verilator are optional external dependencies and are not bundled with the Python package; `rta budget cross-check-rtl` exits with code `2` and installation guidance when the requested tool is not installed.
- Summary STA report tables (for example `report_timing -path_type summary`) lack pin-by-pin traces and therefore yield empty `worst_path` details.
- Unconstrained timing paths (`slack (unconstrained)` or missing required/slack values) and advanced STA constructs (latch time borrowing, CRPR/CPPR adjustments, AOCV/POCV derates) are skipped or flagged in `warnings` / `unsupported_constructs`.

## Upgrade notes

- Drop-in upgrade from `v2.0.0-beta` (`2.0.0b0`) to `v2.0.0-beta.1` (`2.0.0b1`); existing budget manifests, block SDCs, and `sta_feedback.json` schemas remain compatible.
- Existing `rta budget import-sta` pipelines retain backward-compatible default behavior; pass `--strict` in CI when unmapped STA paths or parse warnings must fail the build.

> [!IMPORTANT]
> **Signoff Disclaimer:** A budget, CDC, or CI **PASS** in Ṛta validates constraint contract closure, structural connectivity, and crossing classification only. It does **not** replace full-chip Static Timing Analysis (STA) signoff or formal CDC signoff.
