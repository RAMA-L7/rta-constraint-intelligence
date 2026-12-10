# Ṛta v2.0.0-beta (`2.0.0b0`) Release Notes

**Tag:** `v2.0.0-beta` (`2.0.0b0` PEP 440)  
**Branch:** `feat/mcp-multi-source`

> **Trust Boundary Notice:** Deterministic `PASS` verdicts from `rta check`, `rta budget`, `rta budget cdc`, and `rta budget --gate` validate constraint hygiene, structural RTL connectivity, CDC classification rules, and I/O timing contract arithmetic only. They **never** substitute for full-chip STA signoff or formal CDC signoff.

---

## Highlights in `v2.0.0-beta`

### 1. Hierarchical SoC I/O-Budget Engine (`rta budget`)
- Validates driver `set_output_delay` and receiver `set_input_delay` contracts across block boundaries (`IOB-001`..`IOB-007`), catching missing delays, timing overruns, and SDC-vs-contract drift.
- Synthesizes clean per-block `.sdc` templates via `--generate-sdcs <dir>`.

### 2. 4-Scenario MMMC Matrix
- Supports standard setup/hold corners (`functional_ss_slow`, `functional_ff_fast`, `scan_ss_slow`, `scan_ff_fast`), missing-scenario enforcement (`--require-scenarios standard`), per-scenario SDC emission (`--per-scenario`), deterministic baseline snapshots (`--save-baseline`), and CI gates (`--gate {BLOCKERS_ONLY,NO_REGRESSIONS,STRICT}`).

### 3. Real-RTL Elaboration & Netlist Connectivity (`IOB-NET-001`..`006`, `IOB-CMP-001`..`007`)
- Elaborates real SystemVerilog RTL filesets (`--rtl-fileset`, `rta budget init-from-rtl`) including packages, parameters, macros, and static `generate` blocks.
- Resolves top ports, submodule pins, bus ranges, and cross-block connectivity, and diffs modeled netlist manifests against elaborated RTL (`--compare-manifest`).

### 4. Crossing-Type-Aware CDC Validation (`rta budget cdc` / `--check-cdc`)
- Enforces `IOB-CDC-001`..`006`: clock relationships, `set_clock_groups`, explicit `crossing_type` contracts (`control`, `data`, `quasi_static`, `reset`, `scan`, `source_synchronous`, `custom`), reset synchronizers, scan-mode clocking (`set_case_analysis`), and cross-domain timing consistency.

### 5. Closed-Loop STA Feedback (`update-from-sta` / `approve` / `reject`)
- Analyzes OpenSTA path slack and proposes revised delays preserving configured setup/hold margins without silently mutating approved manifests (`--confirm` required).

### 6. Reports, Exporters, Waivers & Safe-Tcl
- **SARIF 2.1.0**: `--format sarif` on both `rta check` and `rta budget report`, validated against OASIS `sarif-schema-2.1.0.json` Errata 01.
- **Offline HTML & CSV**: self-contained inline-CSS HTML reports (`--format html`, `--open`, `--include-timestamp`) and CSV exports.
- **Exporters & Waivers**: OpenSTA (`scripts/export_manifest_opensta.tcl`) and Yosys (`scripts/export_manifest_yosys.py`) netlist manifest exporters, `--waivers`, and sandboxed safe-Tcl evaluation in `preprocess_sdc`.
- **Advisory Multi-Source MCP (`rta-mcp`)**: 14 tools (`rta/sources/`, `rta/api/access.py`) behind deny-by-default role controls (`RTA_MCP_ROLE`).

### 7. Reproducible PULP Croc End-to-End Demo
Run the complete 11-stage flow against real PULP Croc RTL:
```bash
git clone --depth 1 https://github.com/pulp-platform/croc.git benchmarks/croc
python scripts/demo_croc_e2e.py --out-dir benchmarks/croc_budget/demo_out
```

---

## Verification Evidence
- **Full pytest suite:** `1728 passed, 2 warnings`
- **Evidence manifest (`rta/evidence/build_evidence.py --check`):** `930` engine tests, `119` rules, `42` benchmark suites, `v2.0.0b0`
- **Fresh venv install (`pip install -e .`):** `rta --version` → `Ṛta v2.0.0b0`; all `rta budget` CLI subcommands verified
- **Determinism:** two independent PULP Croc E2E runs (`34` artifacts each) verified path-normalized identical (`normalized diffs: []`)
- **SARIF 2.1.0:** passing and failing SARIF reports validated via `jsonschema` against OASIS `sarif-schema-2.1.0.json`

See [`docs/release/V2_BETA_RELEASE_CHECKLIST.md`](docs/release/V2_BETA_RELEASE_CHECKLIST.md) and [`CHANGELOG.md`](CHANGELOG.md) for full details.
