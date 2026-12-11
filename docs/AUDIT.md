# Ṛta Documentation Overhaul — Phase 0 Audit & Post-Repair Status

**Status:** Post-Repair (`Phases 0–3` complete; ready for PR merge once unsandboxed full-suite socket tests pass cleanly in CI / host shell).  
**Single Source of Truth (SSOT):** [`rta/evidence/manifest/RELEASE_EVIDENCE.json`](../rta/evidence/manifest/RELEASE_EVIDENCE.json) (`v2.0.0`, generated via `python rta/evidence/build_evidence.py` and verified via `--check`).  
**Audit Scope:** All tracked documentation, website, governance, release, and sample HTML/Markdown/text files (`195+` surfaces) inspected at `main` (`v2.0.0`).  
**Policy:** Live metrics live strictly in `rta/evidence/manifest/RELEASE_EVIDENCE.json` and synced `<!-- METRICS:... -->` / `/* METRICS:... */` markers enforced by `scripts/docs/sync_metrics.py --check`.

---

## 1. Documentation Surface Inventory (`195` tracked files)

| Surface Group | Path Pattern | Count | Canonical Role | Status in Audit |
|---|---|---:|---|---|
| Root Entry Docs | `README.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, `CLAUDE.md`, `llms.txt`, `rta/README.md`, `index.html` | 7 | Primary project landing & contributor docs | Active; `README.md` synced via `METRICS` markers in Phase 1; several mismatches queued for Phase 2 |
| Canonical Feature Guides | `docs/features/README-01..18.md` | 18 | Per-feature user & CLI guides (`01` checker … `18` multi-source MCP) | Partial drift (`README-08..13` cite `v1.2.0`/`v1.5.6`, `823 tests`, missing `rta budget` feature guide) |
| Mirrored Feature Copies | `rta/docs/features/README-01..10.md` | 10 | Older package-local feature docs | **Diverged** from `docs/features/README-01..10.md` (all 10 differ; consolidate or remove in Phase 2) |
| Release & Governance | `docs/release/*.md`, `docs/governance/CODEOWNERS.example` | 7 | Release notes (`v2.0.0-beta`..`v2.0.0`), checklist, CODEOWNERS | Active; `2` broken links in `RELEASE_NOTES_v2.0.0-beta.md` |
| Static Website (`rta/website/`) | `rta/website/*.html`, `capabilities/*.html`, `assets/js/site.js` | 16 | RC/release microsite checked by `test_evidence.py` | **Stale versions** (`v1.3.0`, `v1.5.8`) across `index.html`, `docs.html`, `release.html`, `benchmarks.html`, `site.js` |
| Business Site (`rta/business-site/`) | `rta/business-site/index.html`, `features/*.html` | 17 | GitHub Pages marketing site | **Stale version** (`v1.5.12`) in `rta/business-site/index.html`; metrics otherwise match `119 rules` |
| Evidence & Phase Reports | `rta/evidence/*.md`, `support_matrix.md`, `production_hardening/README.md` | 28 | Historical phase/sprint benchmark reports (`PHASE3`..`PHASE16`) | Historical reports preserved; `rta/evidence/README.md` and `RELEASE_MANIFEST.md` carry stale `v1.3.0` / `13 suites` headers |
| Internal Architecture, Company & Strategy | `rta/docs/{architecture,company,product,rta}/*.md`, `docs/product/*.md`, `docs/migration/*.md` | 65 | Internal planning, brand, architecture, and historical phase specs | Historical except `BENCHMARK_EVIDENCE_MAP.md` & `rta/docs/product/*` (`930` / `42` tested by `test_evidence.py`); `1` broken link in `OPERATING_SYSTEM.md` |
| Tooling & Fixtures | `.claude/{agents,skills}/*.md`, `legacy/LEGACY_README.md`, `engineer_test_kit/README.md`, HTML fixtures | 27 | Agent prompts, legacy Streamlit notice, fixture samples | Healthy (fixture HTMLs excluded from prose link rewrites) |

---

## 2. Live Code Truth vs. Manifest SSOT (`RELEASE_EVIDENCE.json`)

| Metric / Fact | Manifest SSOT Value | Live Codebase Verification | Notes / Clarification Needed in Docs |
|---|---:|---:|---|
| Product Version | `2.0.0` | `APP_VERSION = "2.0.0"` (`rta/engine/rules/rules_registry.py`), `version = "2.0.0"` (`pyproject.toml`) | Exact match (`2.0.0`). |
| Engine Tests (`rta/tests/`) | `930` tests across `30` files | `pytest rta/tests/ --collect-only -q` → `930 collected` | Exact match; scope is `rta/tests/` only (not v2 tests in `tests/`). |
| Full Repository Tests | `repo_test_counts.total` = `1763` (`930` + `803` + `30`) | `pytest . --collect-only -q` → `1,763 collected` (`930` `rta/tests/` + `803` `tests/` + `30` `rta/evidence/`) | Reconciled in `RELEASE_EVIDENCE.json` and documented in `CONTRIBUTING.md`. |
| Registered SDC Rules | `119` rules | `len(rules_registry.get_all_rules())` → `119` (`SDC-001`..`SDC-157`) | Canonical `rta rules` block-level SDC catalog (decision below). |
| v2 Budget/RTL/CDC/Gov Codes | *(intentionally excluded from `rules_registry.py`)* | `60` distinct `IOB-*` codes in `rta/engine/budget/*.py` | Documented in [`docs/features/README-19-budget.md`](features/README-19-budget.md); see architectural decision §6. |
| Golden Runners | `9` | `rta/evidence/manifest/evidence.py` `GOLDEN_RUNNERS` → `9` files | Exact match. |
| Benchmark Suites | `42` | `rta/evidence/test_*.py` glob → `42` files | Exact match. |
| Phase Reports | `15` | `rta/evidence/PHASE*.md` glob → `15` files | Exact match. |
| Top-Level CLI Commands | *(not in manifest)* | `14` `sub.add_parser(...)` commands in `rta/cli/cli.py` + `rta-mcp` entrypoint | `check`, `generate`, `diff`, `corners`, `budget`, `analyze`, `rules`, `whats-new`, `web`, `coverage`, `report` (`4` subcommands), `lint`, `convert`, `batch` (`3` subcommands). |
| MCP Tools | *(not in manifest)* | `14` tools in `rta/api/mcp_server.py` | `8` deterministic engine tools + `6` advisory context-source tools; matches `README.md`. |

---

## 3. Metric Mismatches, Stale Claims & Stale Version References

### A. Root Documentation
1. **`README.md:92`** — Heading reads `### v1.5.12 (latest)` even though `### v2.0.0 (General Availability)` (`L46`), `### v2.0.0-beta.1` (`L52`), and `### v2.0.0-beta` (`L56`) sit above it. *(Queued for Phase 2 prose cleanup.)*
2. **`README.md:66`** — Subheading says `(committed on feat/mcp-multi-source)`; that branch was merged into `main` for `v2.0.0`.
3. **`README.md:203` & `README.md:795`** — Claims `all 12 commands` and `# command-line interface (12 commands)`; live `rta/cli/cli.py` defines **14** top-level CLI commands (excluding `report`/`batch`/`budget` sub-actions and `rta-mcp`). Even the table at `README.md:813-829` lists 14 CLI commands + `rta-mcp`.
4. **`README.md:219`** — Heading says `(119 Rules · 16 Major Features)` and the Feature Overview table (`L221-238`) omits `rta budget` (I/O-Budget, MMMC, RTL/Netlist connectivity, CDC, STA adapters, and Governance) and its `60` `IOB-*` rule codes.
5. **`README.md:165, 686, 788, 795, 796, 803`** — Fenced code blocks embed numeric examples (`# all 119 rules`, `rules_registry (119 codes)`, `# 930 pytest tests`, `(12 commands)`). Prose occurrences (`L6`, `L205-207`, `L219`, `L223`, `L236`) are now wrapped in `<!-- METRICS:... -->` markers in Phase 1; code-block examples require Phase 2 cleanup.
6. **`CONTRIBUTING.md:67, 171`** — States `930 pytest tests across 30 test files` (accurate for `rta/tests/`, required by `test_contributing_counts_updated`, but omits the additional `803` tests in `tests/` and `30` in `rta/evidence/`).

### B. Feature Documentation (`docs/features/` & `rta/docs/features/`)
1. **Duplicate / Diverged Tree (`rta/docs/features/README-01..10.md`)** — All 10 files under `rta/docs/features/` have diverged from their counterparts in `docs/features/`.
2. **`docs/features/README-08-rules-registry.md`** (`L31, 47-49, 70, 86, 131, 141`) — Cites stale `1.0.0`/`1.1.0`/`1.2.0` versions.
3. **`docs/features/README-09-reports.md:146`** & **`README-10-web-ui.md:78`** — Cite stale `v1.2.0`.
4. **`docs/features/README-11-cli-user-guide.md:3, 5, 18`** — Cites stale `1.5.6` / `v1.5.6` and omits `budget` CLI workflows added in `v2.0.0`.
5. **`docs/features/README-12-rule-authoring.md:32, 74, 80, 104`** — Cites `1.5.0`–`1.5.6`.
6. **`docs/features/README-13-example-library.md:15, 95`** — Cites `v1.5.6` and `823 tests` (actual live collection is `930` engine tests / `1,763` total repo tests).
7. **Missing `docs/features/` entry for `rta budget`** — v2's largest surface (`io_budget`, MMMC, RTL/CDC, STA import, governance) currently lives only in `README.md` instead of a dedicated `docs/features/README-19-budget.md`.

### C. Website, Business Site & Evidence Docs
1. **`rta/website/index.html:23, 237`** — Header & evidence eyebrow still display `v1.3.0`.
2. **`rta/website/release.html:6, 7, 22, 32, 145, 167`** — Page title and copy still advertise `Release v1.3.0` / `v1.3.0 — release candidate`.
3. **`rta/website/docs.html:137`** — Button links to `Release v1.3.0`.
4. **`rta/website/benchmarks.html:7, 21, 61, 68, 75`** — Claims `v1.5.8 · verified 2026-08-12` alongside `v1.3.0` badges.
5. **`rta/website/assets/js/site.js`** — References `v1.3.0` and `v1.5.8`.
6. **`rta/business-site/index.html:2, 369`** — Comment banner and CLI terminal preview show `v1.5.12` instead of `v2.0.0`.
7. **`rta/evidence/README.md`** & **`rta/evidence/RELEASE_MANIFEST.md`** — Cite `v1.3.0` and `13 suites` (vs `42` `benchmark_suites` and `2.0.0` in `RELEASE_EVIDENCE.json`).

---

## 4. Broken Links (`3` strict relative-path failures)

Checked across all `195` tracked `.md` and `.html` files (excluding inline code spans, external `http(s)://` URLs, and site-root `/` links):

| File | Line | Target Written | Failure Reason | Recommended Fix (Phase 2) |
|---|---:|---|---|---|
| `docs/release/RELEASE_NOTES_v2.0.0-beta.md` | 51 | `docs/release/V2_BETA_RELEASE_CHECKLIST.md` | Repo-root path used from inside `docs/release/`, resolving to `docs/release/docs/release/...` | Change link target to `V2_BETA_RELEASE_CHECKLIST.md` |
| `docs/release/RELEASE_NOTES_v2.0.0-beta.md` | 51 | `CHANGELOG.md` | Missing relative parent prefix (`../../`) | Change link target to `../../CHANGELOG.md` |
| `rta/docs/company/OPERATING_SYSTEM.md` | 752 | `../../CONTRIBUTING.md` | Resolves to `rta/CONTRIBUTING.md` instead of repo root | Change link target to `../../../CONTRIBUTING.md` |

---

## 5. Phase 1 Sync Architecture & Next Phases

- **Implemented Across Phases 1–3:**
  - **Phase 1 (SSOT & CI Sync):** `scripts/docs/sync_metrics.py` + `tests/test_docs_sync.py` + `.github/workflows/ci.yml` (`lint` job executes `build_evidence.py --check` and `sync_metrics.py --check`).
  - **Phase 2 (Content & Link Repair):**
    - Repaired all `3` broken strict relative links (`docs/release/RELEASE_NOTES_v2.0.0-beta.md:51` x2 and `rta/docs/company/OPERATING_SYSTEM.md:752`) → `0` broken links remaining.
    - Fixed `README.md` mismatches (`v1.5.12 (latest)` heading cleared, `12 commands` → `14`, removed stale `feat/mcp-multi-source` status, added Feature #17 `rta budget` row, aligned code-fence examples).
    - Consolidated `docs/features/README-01..18.md` as canonical (fixed stale versions/counts in `README-08..13` and stubbed all 10 `rta/docs/features/README-01..10.md` files).
    - Replaced stale `v1.3.0`/`v1.5.8`/`v1.5.12` references across `rta/website/*`, `rta/business-site/index.html`, and `rta/evidence/{README,RELEASE_MANIFEST}.md` with manifest-driven `METRICS` markers.
  - **Phase 3 (Reconciliation & Extended Sync):**
    - Extended `scripts/docs/sync_metrics.py` (HTML `<!-- METRICS:... -->` + JS `/* METRICS:... */`) across `CONTRIBUTING.md`, `rta/business-site/assets/js/business.js`, `rta/business-site/features/{advanced-rules,rules,validation}.html`, and `docs/features/README-19-budget.md`.
    - Added [`docs/features/README-19-budget.md`](features/README-19-budget.md) documenting `rta budget` (I/O budget, MMMC, RTL/netlist, CDC, STA adapters, SHA-256 governance, optional Ed25519 signing, and CI enforcement).
    - Reconciled test scope in `build_evidence.py`, `RELEASE_EVIDENCE.json` (`test_count` = `930` `rta/tests/` engine suite vs `repo_test_counts.total` = `1763` across `rta/tests/` + `tests/` + `rta/evidence/`), and `CONTRIBUTING.md`.

---

## 6. Architectural Decision: `60` `IOB-*` Codes vs. `119` `SDC-*` Registry Rules

**Decision:** Keep the `60` `IOB-*` codes in `rta/engine/budget/*.py` **separate** from `rta/engine/rules/rules_registry.py` (`119` rules) and `RELEASE_EVIDENCE.json["rule_count"]`.

**Rationale:**
1. **Distinct Domain Boundary:** `rules_registry.py` documents the `119` block-level SDC constraint quality and semantic-diff rules (`SDC-001..157`, `CHG-*`) queried via `rta rules list/show` and mirrored in `rta/business-site/assets/data/rules.json`. The `60` `IOB-*` codes cover hierarchical SoC I/O budgets, 4-corner MMMC closure, SystemVerilog elaboration, optional Surelog/Verilator cross-checking, STA report parsing, and SHA-256/Ed25519 governance diagnostics (`rta budget`). Many `IOB-*` codes (e.g., `IOB-FILE-MISSING`, `IOB-XCHK-UNAVAIL`, `IOB-STA-PARSE`, `IOB-GOV-SIG`) are CLI/schema/audit exit codes rather than SDC constraint rules.
2. **Feature Freeze & Behavior Preservation:** Post-`v2.0.0` GA documentation overhaul prohibits runtime feature changes or altering `rta rules` behavior/counts tested by `rta/tests/test_rules_registry.py` and `rta/tests/test_evidence.py`.
3. **Documentation Coverage:** All `rta budget` workflows and `IOB-*` families are now explicitly documented in [`docs/features/README-19-budget.md`](features/README-19-budget.md) without conflating `rule_count` (`119` SDC/CHG rules) with budget/governance diagnostic codes.
