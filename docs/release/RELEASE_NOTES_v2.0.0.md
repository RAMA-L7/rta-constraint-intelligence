# Ṛta v2.0.0 (General Availability)

`v2.0.0` promotes Ṛta's deterministic v2 pre-STA constraint-intelligence, hierarchical SoC I/O-budget, RTL/CDC validation, STA report import, and tamper-evident budget governance platform to General Availability on `main` following the `v2.0.0-beta.0` → `beta.3` hardening series.

## Features

- **Hierarchical SoC I/O-Budget Engine (`rta budget`)**: deterministic contract validation (`IOB-001`..`IOB-007`), SDC-vs-contract drift detection, clean block `.sdc` generation (`--generate-sdcs`, `--per-scenario`), baseline snapshots, and `--gate` CI checks across text, JSON, CSV, SARIF 2.1.0, and zero-network self-contained HTML reports.
- **4-Corner MMMC Scenario Matrix**: standard setup/hold validation across `functional_ss_slow`, `functional_ff_fast`, `scan_ss_slow`, and `scan_ff_fast` with `--require-scenarios` coverage checks.
- **Real-RTL & Modeled-Netlist Connectivity**: SystemVerilog fileset elaboration (`--rtl-fileset`, `rta budget init-from-rtl`), modeled-manifest diffing (`--compare-manifest`, `IOB-CMP-001`..`007`), cross-block pin/bus resolution (`IOB-NET-001`..`006`), plus optional external RTL cross-checking against Surelog or Verilator (`rta budget cross-check-rtl`).
- **Crossing-Type-Aware CDC Validation (`rta budget cdc`)**: validates clock relationships, `set_clock_groups`, crossing types (`control`, `data`, `quasi_static`, `reset`, `scan`, `source_synchronous`, `custom`), reset synchronizers, and scan clocking (`IOB-CDC-001`..`006`).
- **Real STA Report Adapters & Closed-Loop Revisions**: deterministic PrimeTime, Tempus, and OpenSTA parsers (`rta budget import-sta`, `--strict` unmapped-path enforcement) feeding `rta budget update-from-sta`, `approve`, and `reject` without ever overwriting budgets without explicit confirmation.
- **Tamper-Evident Governance & Optional Ed25519 Signing**: canonical SHA-256 `content_hash` and `revision_history` `entry_hash` chains (`rta budget owner`, `history`, `export-changes`, `verify-governance`), optional zero-dependency RFC 8032 Ed25519 approval signatures (`rta budget keygen`, `--signing-key`, `--require-signatures`), Git `--base-ref` PR verification, and the offline one-command Croc lifecycle demo (`scripts/demo/governance_demo.py`).
- **Block-Level SDC Engine (`rta check` / `rta` MCP server)**: 119 deterministic rules (`SDC-001`..`SDC-157`), safe sandboxed Tcl preprocessing, OpenSTA/Yosys manifest exporters, structured waivers (`--waivers`), SARIF 2.1.0 output, and MCP multi-source context support.

## Improvements in `v2.0.0`

- **Feature Freeze & Version Promotion**: frozen `v2.0.0-beta.3` runtime surface promoted cleanly to `2.0.0` (`Development Status :: 5 - Production/Stable`) across packaging, rules registry, embedded release notes (`rta whats-new`), and `RELEASE_EVIDENCE.json`.
- **macOS CI Flakiness Isolation**: moved the single `macos-latest` (`Python 3.11`) matrix entry into a dedicated non-blocking advisory workflow (`.github/workflows/ci-macos.yml`, `continue-on-error: true`), keeping `.github/workflows/ci.yml` (`ubuntu-latest` / `windows-latest` `3.10–3.12`, `gate`, `lint`) deterministic while documenting GitHub hosted `macos-arm64` runner queue constraints.
- **Zero Node 20 CI Deprecations**: all workflows and `.github/actions/rta-gate` run on current Node 24 majors (`@v7`/`@v6`/`@v5`).

## Known Limitations

- **GitHub Hosted macOS Runner Capacity**: `macos-latest` (`arm64`) runners on GitHub Actions suffer intermittent 10–15+ minute queue waits (`The job was not acquired by Runner of type hosted even after multiple attempts`); `.github/workflows/ci-macos.yml` therefore runs as a single advisory slot rather than blocking `main` merges.
- **Solo Maintainer Branch Protection**: `.github/CODEOWNERS` currently routes ownership to `@RAMA-L7` and `enforce_admins` remains `false` on `main` (requiring `--admin` squash merges by the repo owner) until an organization with team reviewers (`@your-org/soc-sta-leads`, etc.) is configured.
- **Optional Cryptographic Key Config**: `.rta/governance_keys.json` ships unpopulated (`"keys": {}`, `"require_signatures": false`) so unsigned manifests stay backward-compatible until teams register approver Ed25519 public keys.
- **External EDA Frontends**: `surelog` and `verilator` remain optional; internal SystemVerilog elaboration skips unsupported SV constructs (`interface`, `modport`, `typedef struct packed`) with explicit diagnostics (`INFO` / parser-gap counts).

## Upgrade Notes

- **From `v2.0.0-beta.*` to `v2.0.0`**: Drop-in upgrade. All CLI flags, manifest schemas, HTML/JSON/CSV/SARIF outputs, and unsigned/non-governed manifests remain 100% compatible.
- **From `v1.x` to `v2.0.0`**: Regenerate saved `--baseline` JSON snapshots (`--save-baseline`) so `tool_version` matches `2.0.0`; all v1 block-level commands (`check`, `generate`, `diff`, `corners`, `analyze`, `rules`, `coverage`, `lint`, `convert`, `batch`, `report`) keep identical CLI interfaces.
- **Enabling Ed25519 Signatures (Optional)**: Run `rta budget keygen --output <priv.json> --approver <email> --update-key-config .rta/governance_keys.json`, keep private keys outside Git, set `"require_signatures": true`, and pass `--signing-key <priv.json>` on `rta budget approve`.

---

> **Important Disclaimer:** Ṛta is a deterministic pre-STA constraint-quality, I/O-budget, and governance verification toolkit. **Lint PASS, Budget PASS, CDC PASS, Governance/Signature PASS, and CI PASS verify constraint and contract hygiene only — they never replace full-chip Static Timing Analysis (STA) signoff or formal Clock Domain Crossing (CDC) signoff.**
