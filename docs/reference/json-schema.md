# JSON Schema Reference

Structured JSON inputs and outputs produced or validated by Ṛta <!-- METRICS:start:version_v -->v2.0.4<!-- METRICS:end:version_v -->.

> **Scope Note:** All JSON schemas describe constraint hygiene, connectivity checks, STA feedback records, and audit provenance only — passing validation never equates to full-chip STA or CDC signoff.

---

## 1. Checker JSON Output (`rta check FILE --json`)

Emitted by `cmd_check` (`rta/cli/cli.py`):

| Key | Type | Always Present | Description |
|---|---|---|---|
| `version` | `string` | Yes | Engine `APP_VERSION` (`"2.0.0"`) |
| `file` | `string` | Yes | Input SDC file path |
| `errors` | `array<object>` | Yes | Finding objects `{id, code, msg, line, line2, context}` (`id` matches SARIF `rta/findingId/v1`) |
| `warnings` | `array<object>` | Yes | Warning objects `{id, code, msg, line, line2, context}` |
| `info` | `array<object>` | Yes | Advisory items `{id, code, msg, line}` |
| `stats` | `object` | Yes | Parsed SDC object counts (`Clocks`, etc.) |
| `summary` | `object` | Yes | Counts `{errors, warnings, info, clocks, custom_rules_total?, custom_rules_failed?}` |
| `analysis_scope` | `object` | Yes | Scope classification and trust disclosures |
| `constraint_coverage` | `object` | Yes | Category & netlist port coverage breakdown |
| `constraint_interactions` | `object` | Yes | Duplicates, overrides, and conflict records |
| `constraint_readiness` | `object` | Yes | Seven-dimension readiness tiers and overall status |
| `readiness_diff` | `object` | Conditional | Included when `--baseline` is supplied |
| `custom_rules` | `array<object>` | Conditional | `{id, name, severity, passed, message}` when `--custom-rules` is passed |
| `waivers` | `object` | Conditional | Active, expired, and stale waiver summary when `--waivers` is passed |

---

## 2. SARIF 2.1.0 Output (`--format sarif`)

Supported by both `rta check --format sarif` (`rta/cli/sarif.py`) and `rta budget report --format sarif` (`rta/engine/budget/budget_sarif.py`):

- **`$schema`**: OASIS SARIF 2.1.0 Errata 01 URL (`https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json`)
- **`tool.driver.name`**: `"Rta"`
- **Deterministic IDs**: Every `result` records stable finding hashes inside `fingerprints` and `partialFingerprints` so `--waivers` and baseline diffs track findings across line shifts.

---

## 3. Hierarchical I/O-Budget Manifest (`io_budget.json`)

Validated by `load_budget_manifest()` (`rta/engine/budget/io_budget.py`) and governed by `rta/engine/budget/governance.py`.

### Top-Level Fields

| Field | Required | Description |
|---|---|---|
| `chip` | No | Design / chip identifier shown in reports and baselines |
| `blocks` | Yes | Object mapping `block_name` -> `.sdc` file path |
| `scenarios` | No | Scenario definitions (`{mode, corner, check, blocks?}`); standard 4-corner MMMC uses `functional_ss_slow`, `functional_ff_fast`, `scan_ss_slow`, `scan_ff_fast` |
| `interfaces` | Yes | Array of block-to-block or block-to-pad interface contracts |
| `clocks`, `clock_groups`, `resets`, `scan` | No | Optional CDC & clock-domain contract declarations |

### Interface & Scenario Fields

- **Interface:** `name`, `driver_block`, `receiver_block`, `clock`, `period_ns`, `scenarios[]`, plus optional CDC fields: `driver_clock`, `receiver_clock`, `clock_relationship`, `crossing_type` (`control` \| `data` \| `quasi_static` \| `reset` \| `scan` \| `source_synchronous` \| `custom`), `protocol`, `stability_assumption`, `data_width`, `gray_coded`, `valid_ready`, `synchronizer_stages`, `owner`, `rationale`.
- **Scenario Entry:** `scenario`, `mode`, `corner`, `check` (`"setup"` \| `"hold"`), `driver` (`{port, output_delay_max_ns | output_delay_min_ns, clock?, period_ns?}`), `receiver` (`{port, input_delay_max_ns | input_delay_min_ns, clock?, period_ns?}`), `interconnect_delay_ns`, `setup_margin_ns` / `hold_margin_ns`.

### Optional Governance Fields (`approval_status`, `content_hash`)

Legacy manifests without governance fields load cleanly with `LEGACY_UNTRACKED` status. Governed manifests carry:

- `owner`, `required_approvers[]`, `revision`, `approval_status` (`"draft"` \| `"proposed"` \| `"approved"` \| `"rejected"`), `approved_by`, `approved_at`, `change_reason`, `content_hash` (`sha256:...`), `approvals[]` (with optional Ed25519 signature metadata), and `revision_history[]` (with `entry_hash` + `previous_content_hash` chain links).

---

## 4. STA Timing Feedback JSON (`sta_feedback.json`)

Emitted by `rta budget import-sta` (`--manifest <FILE>` required alongside `--sta-report <FILE>`) and consumed by `rta budget update-from-sta`.

The JSON file uses a top-level wrapper object `{"records": [...]}` (a bare JSON array `[...]` is also accepted):

```json
{
  "chip": "demo_soc",
  "tool": "opensta",
  "records": [
    {
      "chip": "demo_soc",
      "scenario": "functional_ss_slow",
      "mode": "functional",
      "corner": "ss_slow",
      "check_type": "setup",
      "interface": "tx_to_rx_data",
      "driver_block": "blk_tx",
      "receiver_block": "blk_rx",
      "clock": "clk_sys",
      "port": "tx_data_o[0]",
      "direction": "output",
      "arrival_ns": 3.6,
      "required_ns": 4.0,
      "slack_ns": 0.4,
      "worst_path": "u_tx/tx_reg -> tx_data_o[0]",
      "source_report": "sample_opensta.rpt"
    }
  ]
}
```

Each element of `records[]` matches `StaFeedbackRecord` (`rta/engine/budget/sta_feedback.py`):

| Field | Type | Description |
|---|---|---|
| `chip` | `string` | Design identifier |
| `scenario`, `mode`, `corner` | `string` | MMMC scenario identifiers |
| `check_type` | `string` | `"setup"` or `"hold"` |
| `interface` | `string` | Interface contract name |
| `driver_block`, `receiver_block` | `string` | Endpoint block names |
| `clock`, `port` | `string` | Constrained clock and boundary port |
| `direction` | `string` | `"input"` or `"output"` |
| `arrival_ns`, `required_ns`, `slack_ns` | `number` | Reported timing values in ns |
| `worst_path` | `string` | Reported worst-path identifier |
| `source_report` | `string` | Source timing report path |

---

## 5. RTL Fileset Manifest (`rtl_fileset.json`)

Validated by `load_rtl_fileset()` (`rta/engine/budget/rtl_netlist.py`) and consumed by `rta budget init-from-rtl`, `rta budget --rtl-fileset`, and `rta budget cross-check-rtl`:

| Field | Required | Description |
|---|---|---|
| `top_module` / `top` | Yes | Design top module name (`top_module` or `top` accepted interchangeably) |
| `source_files` | Yes | Non-empty ordered list of SystemVerilog/Verilog source paths relative to `root_dir` |
| `root_dir` | No | Base directory relative to the manifest location (default `"."`) |
| `include_dirs` | No | List of `include` search directories relative to `root_dir` |
| `macros` | No | Preprocessor macro definitions `{NAME: VALUE}` |
| `parameters` | No | Top-level parameter overrides `{PARAM: VALUE}` |
| `generate_strategy` | No | Optional metadata for generate-block elaboration |
| `schema_version`, `chip`, `flist`, `pad_top_module` | No | Optional metadata (`benchmarks/croc_budget/croc_rtl_fileset.json`, `rta/examples/budget_demo/rtl_fileset.json`) |

---

## 5b. Netlist Inventory Manifest (`--netlist-manifest`)

Validated strictly by `DesignContext.from_inventory()` (`rta/engine/context/design_context.py`) when passed to `rta check --netlist-manifest`, `rta coverage --netlist-manifest`, `rta analyze --netlist-manifest`, or `rta budget --netlist-manifest`. Distinct from `rtl_fileset.json` (which uses `"top"` + `"source_files"`): a `--netlist-manifest` file **must** provide a non-empty `"top_module"` and at least one inventory key (`"ports"`, `"instances"`, `"modules"`, `"nets"`, or `"pins"`).

```json
{
  "top_module": "demo_soc",
  "ports": {
    "clk_sys": { "direction": "input", "msb": null, "lsb": null },
    "ext_data_i": { "direction": "input", "msb": 7, "lsb": 0 }
  },
  "instances": {
    "u_tx": "blk_tx",
    "u_rx": "blk_rx"
  },
  "modules": {
    "blk_tx": ["clk_i", "rst_ni", "data_in_i", "tx_data_o", "tx_valid_o"]
  }
}
```

---

## 6. Single Source of Truth (`RELEASE_EVIDENCE.json`)

Maintained at [`rta/evidence/manifest/RELEASE_EVIDENCE.json`](../../rta/evidence/manifest/RELEASE_EVIDENCE.json) by `python rta/evidence/build_evidence.py` and verified via `--check`:

- `product`, `product_name`, `tagline`, `version`, `release_status`, `license`, `python_requirement`
- `test_count` (<!-- METRICS:start:test_count_raw -->942<!-- METRICS:end:test_count_raw --> engine tests in `rta/tests/`), `test_count_scope`, `test_files` (<!-- METRICS:start:test_files_raw -->30<!-- METRICS:end:test_files_raw -->), `test_files_detail`
- `repo_test_counts` (`engine_rta_tests`, `v2_and_integration_tests`, `evidence_benchmark_tests`, `total` = <!-- METRICS:start:repo_test_count_raw -->1875<!-- METRICS:end:repo_test_count_raw -->)
- `total_checks` (<!-- METRICS:start:total_checks_raw -->174<!-- METRICS:end:total_checks_raw --> = <!-- METRICS:start:rule_count_raw -->118<!-- METRICS:end:rule_count_raw --> `SDC-*`/`CHG-*` + <!-- METRICS:start:iob_engine_rule_count_raw -->35<!-- METRICS:end:iob_engine_rule_count_raw --> `IOB-*` engine rules + <!-- METRICS:start:iob_diagnostic_code_count_raw -->21<!-- METRICS:end:iob_diagnostic_code_count_raw --> `IOB-*` diagnostic codes), `checks_breakdown`, `rule_count`, `iob_engine_rule_count`, `iob_diagnostic_code_count`, `iob_total_count`, `golden_runners[]`, `golden_runner_count` (<!-- METRICS:start:golden_runner_count_raw -->9<!-- METRICS:end:golden_runner_count_raw -->), `benchmark_suites` (<!-- METRICS:start:benchmark_suites_raw -->42<!-- METRICS:end:benchmark_suites_raw -->), `phase_count` (<!-- METRICS:start:phase_count -->15<!-- METRICS:end:phase_count -->), `evidence_updated` (<!-- METRICS:start:evidence_updated -->2026-12-17<!-- METRICS:end:evidence_updated -->).
