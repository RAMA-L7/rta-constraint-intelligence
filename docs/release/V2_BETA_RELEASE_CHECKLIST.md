# Ṛta v2.0.0-beta.3 Release Readiness Checklist

**Target version:** `2.0.0b3` (`v2.0.0-beta.3`, third beta patch following `v2.0.0-beta.2`)  
**Branch:** `main` (via `chore/harden-v2.0.0-beta.3` PR)  
**Status:** Verified for Beta Hardening Release (Deterministic pre-STA & I/O-budget governance layer; **not** a substitute for STA signoff or formal CDC signoff)

---

## 1. Packaging & Installation (`pyproject.toml`)
- [x] `project.version` set to PEP 440 prerelease `2.0.0b0` (aligned with `APP_VERSION`, `RELEASE_NOTES`, and `RELEASE_EVIDENCE.json`).
- [x] `project.requires-python = ">=3.10"`, `project.license = "MIT"`, `license-files = ["LICENSE"]`, `[build-system] setuptools>=77.0.1`.
- [x] `project.scripts` exposes `rta = "cli:main"` and `rta-mcp = "rta.api.mcp_server:serve"`.
- [x] `packages.find` covers `rta*` and `legacy*`; `[tool.setuptools] py-modules` includes all root shims (including `io_budget`, `sta_feedback`, `waivers`).
- [x] `[tool.setuptools.package-data]` ships `*.yaml`, `*.sdc`, `*.tcl`, `.pre-commit-config.yaml`; optional extras `[web]`, `[dev]`, `[all]` declared cleanly.
- [x] Fresh virtual environment `pip install -e .` and non-editable `pip install .` both succeed cleanly and expose `rta --help`, `rta budget --help`, `rta budget init-from-rtl --help`, `rta budget report --help`, `rta budget update-from-sta --help`, `rta budget approve --help`, `rta budget reject --help`, and `rta budget cdc --help`.

## 2. Reproducible PULP Croc End-to-End Demo & Determinism
- [x] `python scripts/demo_croc_e2e.py` completes all 11 stages with exit code `0` (`RTL → budget manifest → per-scenario SDCs → real-RTL netlist validation → CDC validation → STA feedback → proposal → explicit approval → SDC resync → HTML/CSV/SARIF reports → CI gate PASS`).
- [x] Two independent runs into separate directories (`run1` vs `run2`) produce 100% deterministic path-normalized outputs across all 34 generated artifacts (31 files byte-for-byte identical; 3 files differ only in embedded output path strings).
- [x] HTML output defaults to deterministic timestamp omission (`Generation Timestamp: deterministic (omitted)` unless `--include-timestamp` is passed) and contains zero external CDN/JS/CSS references.

## 3. SARIF 2.1.0 Compliance
- [x] `SARIF_SCHEMA` uses live OASIS SARIF 2.1.0 Errata 01 URL (`https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json`).
- [x] Both passing (`07_croc_budget_report.sarif`) and failing SARIF reports validate cleanly against `sarif-schema-2.1.0.json` via `jsonschema.validate`.

## 4. Failure Modes & Exit-Code Contract
- [x] Missing budget manifest -> exit `2` (`[IOB-FILE-MISSING]` + path + fix hint)
- [x] Invalid budget schema -> exit `2` (`[IOB-SCHEMA]` + path + fix hint)
- [x] Missing SDC file -> exit `2` (`[IOB-SDC-MISSING]` + block/path + fix hint)
- [x] Missing RTL file -> exit `2` (`[IOB-RTL-001]` + path + fileset hint)
- [x] Unknown top module -> exit `2` (`[IOB-RTL-002]` + available modules + `--top` hint)
- [x] Budget value mismatch (SDC drift / overrun) -> exit `1` (`IOB-003` / `IOB-004`)
- [x] Missing input/output delay -> exit `1` (`IOB-001` / `IOB-002`)
- [x] Missing scenario -> exit `1` (`IOB-007`)
- [x] Missing clock group -> exit `1` (`IOB-CDC-002`)
- [x] Missing CDC crossing type -> exit `2` (`[IOB-CDC-003]` + valid types + fix hint)
- [x] Invalid STA feedback -> exit `2` (`[IOB-STA-SCHEMA]` + path + schema field list)
- [x] Stale baseline (`tool_version` / `chip` / invalid schema) -> exit `2` (`[IOB-BASELINE]` / regeneration hint)
- [x] Gate failure (`NO_REGRESSIONS` / `STRICT` / `BLOCKERS_ONLY`) -> exit `1`

## 5. Documentation & Evidence Sync
- [x] `README.md` audited and complete: Quick Start, Budget Schema Reference, MMMC 4-corner guide, Crossing-Type CDC guide, Closed-loop STA Feedback guide, CI Quality Gates, SARIF 2.1.0 guide, PULP Croc Demo guide, and v1 → v2 Migration Notes.
- [x] `CHANGELOG.md` updated with `[2.0.0-beta] — 2026-12-09`.
- [x] `RELEASE_EVIDENCE.json` synchronized via `python rta/evidence/build_evidence.py --check`.
- [x] All `check` / `budget` / `cdc` / `gate` docs explicitly state that budget/CDC/CI PASS does **not** equal full-chip STA signoff or formal CDC signoff.

## 6. Test Suite & Beta.1 Cross-Check Hardening Verification
- [x] Full `pytest -q` suite passes cleanly with zero failures.
- [x] `rta budget cross-check-rtl` implemented with optional `surelog` (preferred) and `verilator` (alternative) adapters; zero new install dependencies.
- [x] Differences classified as `CRITICAL` (endpoint/connectivity), `WARNING` (hierarchy/naming/bus range), and `INFO` (unsupported constructs / SV limitations such as `interface`/`modport`/`typedef struct packed` on PULP Croc).
- [x] Synthetic RTL fixture tests pass for hierarchy, `generate-for`, parameterized modules, bus connections, conditional `generate-if`, missing module, unknown instance, and tool-unavailable exit `2`.
- [x] PULP Croc demo reports archived and `RELEASE_EVIDENCE.json` updated cleanly (`2.0.0b1`).

## 7. Budget Governance, Audit Trail & CI Enforcement (v2.0.0-beta.2)
- [x] Optional governance schema (`owner`, `required_approvers[]`, `approvals[]`, `revision`, `revision_history[]`, `change_reason`, `approval_status`, `approved_by`, `approved_at`, `content_hash`) remains 100% backward compatible with legacy manifests.
- [x] CLI governance commands (`budget owner set/show`, `budget approve`, `budget reject`, `budget history`, `budget export-changes`, `budget verify-governance`) enforce explicit confirmation, `required_approvers`, `proposal_hash`/`content_hash` integrity, stale/tampered/double-approval rejection, immutable history entries, and Git `--base-ref` diff verification.
- [x] Governance Status, Revision History, Approval Audit Trail, and Budget-Change Diff outputs verified across HTML, JSON, CSV, and text formats with explicit signoff disclaimer retained.
- [x] `.github/workflows/budget-governance.yml` and `docs/governance/CODEOWNERS.example` enforce approved budget changes on `pull_request` events and upload JSON audit artifacts.
- [x] `RELEASE_EVIDENCE.json` updated cleanly (`2.0.0b2`) via `python rta/evidence/build_evidence.py`.

## 8. Release Hardening, Cryptographic Signing & CI Modernization (v2.0.0-beta.3)
- [x] Zero-dependency RFC 8032 Ed25519 approval signing (`rta budget keygen`, `approve --signing-key`, `.rta/governance_keys.json`, `verify-governance --require-signatures`) verified against RFC 8032 test vectors, valid signatures, tampered payloads, and missing-key degradation.
- [x] `.github/CODEOWNERS` updated to active owner handle `@RAMA-L7` with clear org team slug migration prompt (`TODO`).
- [x] All GitHub Actions workflows and composite action upgraded to Node 24 major versions (`checkout@v7`, `setup-python@v7`, `upload-artifact@v7`, Pages `@v5`/`@v6`) without Node 20 deprecation warnings.
- [x] `RELEASE_EVIDENCE.json` updated cleanly (`2.0.0b3`) and `v2.0.0-beta.3` tagged from `main`.
