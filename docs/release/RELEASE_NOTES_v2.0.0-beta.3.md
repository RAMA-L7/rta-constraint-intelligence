# Ṛta v2.0.0-beta.3

Hardening release cut from `main` following `v2.0.0-beta.2`, adding optional asymmetric Ed25519 approval signatures, active `.github/CODEOWNERS` routing, the reproducible offline Croc governance demo, and Node 24 CI action upgrades.

## New Features

- **Optional Ed25519 Asymmetric Approval Signing (`rta/engine/budget/ed25519.py`)**:
  - Zero-dependency pure-Python RFC 8032 Ed25519 key generation, signing, and verification with zero new package dependencies.
  - Added `rta budget keygen` (`--output`, `--public-out`, `--approver`, `--key-id`, `--update-key-config`) and `.rta/governance_keys.json` repo key configuration template.
  - `rta budget approve --signing-key <privkey>` signs canonical approval payloads binding `proposal_hash` and budget `content_hash`.
  - `rta budget verify-governance` automatically verifies signatures against `.rta/governance_keys.json` or `--public-key` (`IOB-GOV-SIG` on tamper/mismatch) and degrades cleanly (`UNVERIFIED_MISSING_KEY` / `UNSIGNED_NO_KEY_CONFIGURED`) when no public keys are configured unless `--require-signatures` is enabled.
- **Reproducible Croc Governance Lifecycle Demo (`scripts/demo/governance_demo.py`)**:
  - Offline, deterministic one-command lifecycle generating `governance_demo_report.html`, `governance_demo_audit.json`, and `governance_demo_changes.csv` and integrated into `.github/workflows/budget-governance.yml`.

## Improvements

- Updated `.github/CODEOWNERS` to active repository owner handle `@RAMA-L7` with an explicit `TODO` migration guide for organization team slugs (`@your-org/soc-sta-leads`, etc.).
- Upgraded GitHub Actions workflows (`.github/workflows/*.yml`) and composite gate action (`.github/actions/rta-gate/action.yml`) to Node 24 current majors (`actions/checkout@v7`, `actions/setup-python@v7`, `actions/upload-artifact@v7`, `configure-pages@v6`, `upload-pages-artifact@v5`, `deploy-pages@v5`), removing Node 20 deprecation annotations.
- Normalized `proposal_hash` manifest path hashing and Croc RTL skip guards so full-suite CI checks pass across Ubuntu, Windows, and macOS cleanly.

## Known Limitations

- Private repo/personal-repo limitation: `.github/CODEOWNERS` points to `@RAMA-L7` and `enforce_admins` on `main` branch protection remains `false` until at least one organization collaborator/team exists to review PRs without self-approval.
- `.rta/governance_keys.json` ships unpopulated (`"keys": {}`, `"require_signatures": false`) so existing unsigned manifests continue to pass; register approver public keys and set `"require_signatures": true` (or pass `--require-signatures`) to mandate cryptographic approvals in CI.

## Upgrade Notes (`2.0.0b2` → `2.0.0b3`)

- **Backward compatible**: Unsigned manifests and existing governance workflows behave identically.
- **Enabling Ed25519 enforcement**: Generate keys with `rta budget keygen --output <priv.json> --approver <email> --update-key-config .rta/governance_keys.json`, set `"require_signatures": true` in `.rta/governance_keys.json`, keep private keys strictly outside Git, and pass `--signing-key` on `rta budget approve`.

---

> **Disclaimer:** Governance signatures, audit PASS, budget PASS, CDC PASS, and CI PASS validate provenance, cryptographic integrity, and contract closure only; **they never replace full-chip STA signoff or formal CDC signoff.**
