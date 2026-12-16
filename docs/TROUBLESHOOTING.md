# Troubleshooting Guide

---

## 1. CLI Exit Codes

| Exit Code | Meaning | Typical Cause |
|---:|---|---|
| `0` | Clean / Gate Passed / Warnings-Only | Zero blocking errors on `rta check` (warnings/info alone exit `0` unless `--gate` rejects them), or policy gate succeeded |
| `1` | Blocker Errors / Gate Failed / Discontinued Surface | Error-severity SDC findings (`ERROR`), `rta lint --check` failure, budget/governance violation (`rta budget`, `verify-governance`), CI `--gate` failure, or retired command (`rta web`) |
| `2` | Invalid Input / Schema / Missing Tool / Strict Unmapped | Bad SDC syntax on fail-closed command (`rta diff` without `--linked-v1`), missing file (`IOB-FILE-MISSING`, `IOB-SDC-MISSING`, `IOB-RTL-001`), empty auto-discovered interfaces on flat `init-from-rtl` (`IOB-SCHEMA`), undecodable/binary file encoding, `--strict` STA failure (`IOB-STA-STRICT`), or missing external tool (`IOB-XCHK-UNAVAIL`) |
| `3` | Internal Engine Failure | Unhandled runtime error (never silently masked as `PASS`) |

---

## 2. Common Diagnostics & Resolutions

### `[SDC-000]` Fail-Closed Diff Errors (`rta diff`)
- **Symptom:** `rta diff v1.sdc v2.sdc` exits `2` with `[SDC-000]`.
- **Cause:** `v1.sdc` contains unresolved `$VAR` references (`source defs_v1.tcl` or external Tcl variables).
- **Fix:** Supply linked variable files cleanly via `--linked-v1 path=file.tcl --linked-v2 path=file2.tcl`.

### `SDC-055..059` or `NETLIST_REQUIRED` Support-Boundary Warnings
- **Symptom:** Constraints using `[get_ports ...]`, `[get_pins ...]`, or buses report `NETLIST_REQUIRED` instead of full resolution.
- **Cause:** SDC-only runs cannot prove netlist object existence without RTL/gate netlist context.
- **Fix:** Pass `--netlist top.v --top <top_module>` (or export a netlist manifest with `scripts/export_manifest_opensta.tcl` / `scripts/export_manifest_yosys.py` and pass `--netlist-manifest`).

### `[IOB-STA-STRICT]` on Multi-Interface STA Reports
- **Symptom:** `rta budget import-sta --manifest croc_io_budget.json --feedback pt.rpt --interface <iface> --strict` exits `2` reporting unmapped paths from other interfaces present in the report.
- **Cause:** Filtering by `--interface` excludes paths belonging to other interfaces, which `--strict` then flags as unmapped lines.
- **Fix:** Run `import-sta --manifest <manifest> --feedback <report> --strict` against the SoC manifest without narrowing `--interface` when importing multi-interface reports, or omit `--strict` if inspecting a single interface slice intentionally.

### `[IOB-XCHK-UNAVAIL]` or `[IOB-XCHK-UNSUP-VER]` (`cross-check-rtl`)
- **Symptom:** `rta budget cross-check-rtl --tool surelog` or `--tool verilator` exits `2`.
- **Cause:** External frontends are optional and not installed on `PATH` (or Verilator is older than supported `--xml-only` / `--json-only` AST output modes).
- **Fix:** Install Surelog or Verilator (`< 5.046` for `--xml-only`, `>= 5.046` for `--json-only`), or omit `cross-check-rtl` when relying on Ṛta's built-in offline SystemVerilog elaborator.

### `[IOB-GOV-*]` Governance & Signature Verification Failures
- **Symptom:** `rta budget verify-governance` exits `1`.
- **Checks & Fixes:**
  - `IOB-GOV-001` / `IOB-GOV-TAMPER`: Manual edits invalidated `content_hash` — revert manual edits and regenerate/approve a formal proposal via `update-from-sta` + `approve`.
  - `IOB-GOV-002`: `revision_history` `entry_hash` chain mismatch — restore valid chain from Git base commit.
  - `IOB-GOV-STALE`: Proposal hash no longer matches current manifest — regenerate proposal from latest approved manifest before approving.
  - `IOB-GOV-SIG` / `IOB-GOV-KEY`: Missing or mismatched Ed25519 signature — confirm `--key-config` public key matches signing key from `rta budget keygen` (unsigned legacy manifests without `approvals[]`/keys pass cleanly unless keys are configured).

### `IOB-CDC-004` / `IOB-CDC-005` on Generated Manifests
- **Symptom:** Running `rta budget --check-cdc` (or a manifest with `"cdc_validation": true`) on a block without DFT scan ports or explicit async-reset exceptions reports `IOB-CDC-004` or `IOB-CDC-005`.
- **Behavior:** Manifests created by `rta budget init-from-rtl` default to `"cdc_validation": false` so default budget closure runs (`rta budget --manifest ...`) exit `0` without spurious scan/CDC failures, while passing `--check-cdc` (or enabling `"cdc_validation": true`) strictly audits reset sync, clock groups, and scan-mode `set_case_analysis`.
- **Fix:** Add DFT `set_case_analysis` (`functional` vs `scan` scenario blocks) and reset exceptions when targeting CDC signoff prep, or keep CDC checks opt-in via `--check-cdc` during initial block budgeting.

---

## 3. Environment Notes (Windows & Sandboxed Shells)

- **UTF-8 Console Output:** On Windows PowerShell, set `$env:PYTHONIOENCODING = 'utf-8'` so `Ṛta` renders without `charmap` errors.
- **HTTP API Socket Tests:** `rta/tests/test_p1_corrections.py` binds local ephemeral TCP ports (`urllib` + local HTTP server). Restricted sandboxes that block loopback socket binding report `[WinError 10013]`; run `pytest` in a standard local/CI shell with loopback permitted.
