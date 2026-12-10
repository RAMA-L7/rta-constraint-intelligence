# Ṛta v2.0.0-beta.2

Second beta patch release following `v2.0.0-beta.1`, adding tamper-evident I/O-budget governance, immutable revision/approval audit trails, and CI pull-request governance enforcement.

## New Features

- **Budget Governance Engine (`rta/engine/budget/governance.py`)**:
  - Extended the budget manifest schema with optional top-level governance fields: `owner`, `required_approvers[]`, `approvals[]`, `revision`, `revision_history[]`, `change_reason`, `approval_status` (`draft`/`proposed`/`approved`/`rejected`), `approved_by`, `approved_at`, and canonical SHA-256 `content_hash`.
  - Appends an immutable `revision_history` entry with `entry_hash` and `previous_content_hash` chain linking on every revision.
- **Governance CLI Subcommands**:
  - `rta budget owner set` / `show` — assign primary owners and required signoff approvers.
  - Hardened `rta budget approve` / `reject` — enforces `--confirm`, authorizes against `required_approvers`, records approver/timestamp/`proposal_hash`/`content_hash`, rejects double approvals (`IOB-GOV-DOUBLE-APPROVAL`), tampered proposals (`IOB-GOV-TAMPER`), and stale proposals (`IOB-GOV-STALE`), and leaves original budgets untouched on rejection.
  - `rta budget history` & `rta budget export-changes` — auditable history, approval trail, and field-level budget-change diff reports (`text`, `json`, `csv`, offline `html`).
  - `rta budget verify-governance` — deterministic CI verifier (`--require-approvals`, `--fail-on-missing-owner`, `--fail-on-unapproved-change`, `--base-ref <git-ref>`, `--format {text,json}`) exiting `0` (valid or non-governed skip), `1` (governance violation with file/field/revision/hash details), or `2` (schema/input error).
- **CI Workflow & Ownership Policy**:
  - Added `.github/workflows/budget-governance.yml` to verify changed budget manifests on `pull_request` events against base commits and upload JSON verification artifacts.
  - Added `docs/governance/CODEOWNERS.example` documenting Git branch-protection and Code Owner review pairing for interface/STA owners.
- **Governance Reporting**: Added Governance Status, Revision History table, Approval Audit Trail, and Budget-Change Diff tables to HTML/JSON/CSV/text reports.

## Improvements

- Existing non-governed manifests without governance fields load cleanly (`LEGACY_UNTRACKED`) and skip strict governance checks unless strict enforcement flags are requested.
- Git base-ref comparison degrades cleanly outside Git repositories (`UNAVAILABLE`) instead of failing offline or non-Git runs.
- Preserved fixed-timestamp/canonical hashing semantics so deterministic E2E reports remain reproducible.

## Known Limitations

- **SHA-256 tamper evidence relies on Git repository protections**: Because hashes are computed without an external HSM/KMS private key, anyone with filesystem write access can recompute matching hashes locally; production CI trust requires pairing `.github/workflows/budget-governance.yml` with GitHub Branch Protection and `.github/CODEOWNERS` enforcement (`docs/governance/CODEOWNERS.example`).
- Legacy CSV row formats omit governance columns unless the manifest has active governance fields or tampering alerts.

## Upgrade Notes (`2.0.0b1` → `2.0.0b2`)

- **Drop-in compatible**: No breaking changes to existing manifests, STA feedback workflows, or CLI commands.
- **Adopting governance**: Run `rta budget owner set --manifest <file> --owner <user> --required-approvers <list>`, copy `docs/governance/CODEOWNERS.example` into `.github/CODEOWNERS`, and require the `Budget Governance Verification` pull-request check on protected branches.

---

> **Disclaimer:** Budget governance approval, audit PASS, budget PASS, and CDC PASS validate provenance, contract consistency, structural connectivity, and arithmetic closure only; **they do not replace full-chip STA signoff or formal CDC signoff.**
