# Configuration Reference

Configuration formats, policy files, waivers, key configs, and optional external tool settings used by Ṛta <!-- METRICS:start:version_v -->v2.0.3<!-- METRICS:end:version_v -->.

---

## 1. Custom Rules Policy (`--custom-rules <YAML>`)

Evaluated by `rta/engine/rules/custom_rules.py` when passed via `rta check FILE --custom-rules policy.yaml`. Unloadable or malformed policy files fail fast with exit code `2`; violated `severity: error` custom rules count toward `errors` and fail `--gate`.

```yaml
name: Team SDC Policies
version: "1.0"
rules:
  - id: MY-001
    name: "Clock period <= 10ns"
    severity: warning            # error | warning | info
    command: create_clock
    condition: value_above
    field: period
    threshold: 10.0
    message: "Clock period {value}ns exceeds 10ns limit"

  - id: MY-002
    name: "Propagated clock required"
    severity: error
    command: set_propagated_clock
    condition: present
    message: "No set_propagated_clock — required by policy"
```

See [`docs/features/README-07-custom-rules.md`](../features/README-07-custom-rules.md) and [`docs/features/README-12-rule-authoring.md`](../features/README-12-rule-authoring.md).

---

## 2. Structured Waivers (`--waivers <FILE>`)

Supported by both `rta check --waivers` and `rta budget --waivers` (`rta/engine/diff/waivers.py`, JSON or YAML). Active, non-expired waivers suppress matched findings by deterministic finding `id`; expired or invalid waiver entries still cause exit `1` or exit `2`.

| Field | Required | Format / Meaning |
|---|---|---|
| `id` | Yes | Deterministic finding identifier (`<CODE>:<16-hex-digest>`, e.g. `SDC-014:a1b2c3d4e5f60718`) |
| `rule_id` | Yes | Rule code prefix matching the finding (`SDC-014`, `IOB-003`, etc.) |
| `reason` | Yes | Audit explanation for the waiver |
| `author` | Yes | Owner email or handle |
| `expires_on` | No | Optional `YYYY-MM-DD` date; omit for permanent waivers |

---

## 3. Governance Key Config & Signing (`.rta/governance_keys.json`)

Used by `rta budget keygen`, `approve --signing-key`, and `verify-governance` (`rta/engine/budget/ed25519.py`, `governance.py`). When `"keys"` is empty and `"require_signatures": false` (default), unsigned SHA-256 governed manifests remain backward-compatible.

| Key | Type | Default | Description |
|---|---|---|---|
| `schema_version` | `int` | `1` | Key configuration format version |
| `algorithm` | `str` | `"ed25519"` | Signature algorithm (RFC 8032 Ed25519) |
| `require_signatures` | `bool` | `false` | Require verified Ed25519 approval signatures during `verify-governance` |
| `default_key_id` | `str` | `""` | Default key ID used when `--key-id` is omitted |
| `keys` | `object` | `{}` | Map of `key_id` -> public key record (`approver`, `public_key` / `public_key_hex`) |

> **Security:** Keep generated private key files strictly outside Git; commit only public keys and `.rta/governance_keys.json`. See [`docs/features/README-19-budget.md`](../features/README-19-budget.md).

---

## 4. CI Quality Gates (`--gate` & `--gate-policy`)

- **`rta check --baseline base.json --gate <POLICY>`**: `BLOCKERS_ONLY`, `NO_READINESS_REGRESSION`, `STRICT`, or `CUSTOM` (requires `--gate-policy <JSON/YAML>`). See [`docs/features/README-14-ci-gate.md`](../features/README-14-ci-gate.md) and [`.github/actions/rta-gate/action.yml`](../../.github/actions/rta-gate/action.yml).
- **`rta budget --baseline base.json --gate <POLICY>`**: `BLOCKERS_ONLY`, `NO_REGRESSIONS`, or `STRICT`.
- **Exit code contract:** `0` = clean or warnings-only (without a failing `--gate`), `1` = blocker errors / gate violation / budget or governance failure, `2` = invalid input / schema / stale baseline, `3` = internal engine error.

---

## 5. Optional External Tool & Exporter Configuration

| Integration | Env / CLI Controls | Notes |
|---|---|---|
| OpenSTA Netlist Exporter | `RTA_LIBERTY`, `RTA_VERILOG`, `RTA_TOP`, `sta -exit scripts/export_manifest_opensta.tcl -args out.json` | Mutually exclusive with `--netlist` |
| Yosys Netlist Exporter | `python scripts/export_manifest_yosys.py design.json -o out.json --top TOP` | Converts `yosys -p "write_json"` netlists |
| External RTL Cross-Check | `rta budget cross-check-rtl --rtl-fileset FILE --tool {auto,surelog,verilator} --tool-bin PATH` | Optional (`Verilator >= 5.046` uses `--json-only`; `4.0–5.045` uses `--xml-only`; `< 4.0` exits `2`) |
| Safe-Tcl Preprocessing | Automatic sandboxed `tkinter.Tcl` `-safe` interpreter (`open`, `exec`, `socket`, `file`, `load`, `source` removed) | Unsupported/failing Tcl emits fallback diagnostics (`TCL_EXECUTION_REQUIRED`) |
| MCP Server Role & Mutations | `RTA_MCP_ALLOW_MUTATIONS=1` | Deny-by-default (`reader` -> `engineer` -> `maintainer`); see [`docs/features/README-18-mcp-multi-source.md`](../features/README-18-mcp-multi-source.md) |

---

## 6. Documentation Metric Sync (`RELEASE_EVIDENCE.json`)

Live metrics across synced docs are stored in [`rta/evidence/manifest/RELEASE_EVIDENCE.json`](../../rta/evidence/manifest/RELEASE_EVIDENCE.json) and enforced in CI via `python scripts/docs/sync_metrics.py --check`. See [`docs/AUDIT.md`](../AUDIT.md).
