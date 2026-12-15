"""Deterministic I/O-budget governance: ownership, approvals, revision history, and tamper detection.

Governance metadata fields in budget manifests are optional so legacy v2.0.0b0/b1
manifests continue loading unchanged. When governance metadata is present or attached via
``rta budget owner set`` / ``rta budget approve``, every revision produces an immutable
history entry and a canonical SHA-256 ``content_hash`` to detect unauthorized manual edits.
"""

from __future__ import annotations

import copy
import csv
import datetime
import hashlib
import html
import io
import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


class GovernanceError(ValueError):
    """Raised when governance metadata, ownership, integrity, or change export fails."""


VALID_APPROVAL_STATUSES = frozenset({"draft", "proposed", "approved", "rejected"})

GOVERNANCE_MANIFEST_KEYS = (
    "owner",
    "required_approvers",
    "revision",
    "approval_status",
    "approved_by",
    "approved_at",
    "change_reason",
    "approvals",
    "revision_history",
    "content_hash",
)

# Content hash covers technical budget content + top-level governance state,
# excluding only content_hash itself and the append-only audit arrays (which
# store content_hash inside each revision/approval entry and are verified via
# chain invariants + entry_hash).
_HASH_EXCLUDED_KEYS = frozenset({"content_hash", "revision_history", "approvals"})


def utc_now_iso(timestamp: str = "") -> str:
    """Return supplied ISO timestamp or current UTC time formatted as YYYY-MM-DDTHH:MM:SSZ."""
    ts = str(timestamp or "").strip()
    if ts:
        return ts
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def compute_budget_content_hash(raw_dict: Dict[str, Any]) -> str:
    """Compute canonical SHA-256 digest of budget manifest payload (tamper-evidence)."""
    core = {k: v for k, v in raw_dict.items() if k not in _HASH_EXCLUDED_KEYS}
    return "sha256:" + hashlib.sha256(_canonical_json_bytes(core)).hexdigest()


def compute_history_entry_hash(entry: Dict[str, Any]) -> str:
    """Compute canonical SHA-256 digest of a single ``revision_history`` entry."""
    core = {k: v for k, v in entry.items() if k != "entry_hash"}
    return "sha256:" + hashlib.sha256(_canonical_json_bytes(core)).hexdigest()


def compute_proposal_hash(proposal: Dict[str, Any]) -> str:
    """Compute canonical SHA-256 digest of immutable proposal content.

    Excludes mutable decision-state envelope fields so the hash remains invariant
    across ``update-from-sta`` -> ``approve`` / ``reject`` transitions, while any
    tampering with proposed delays, scenarios, STA metrics, or manifests invalidates it.
    """
    clean_items: List[Dict[str, Any]] = []
    for item in proposal.get("proposals", []) or []:
        if isinstance(item, dict):
            clean_items.append({k: v for k, v in item.items() if k != "approval_status"})
    src_m = str(proposal.get("source_manifest", "") or "").strip()
    fb_s = str(proposal.get("feedback_source", "") or "").strip()
    fb_norm = ", ".join(Path(x.strip()).name for x in fb_s.split(",") if x.strip()) if fb_s else ""
    payload = {
        "schema_version": proposal.get("schema_version", 1),
        "chip": proposal.get("chip", ""),
        "source_manifest": Path(src_m).name if src_m else "",
        "source_content_hash": proposal.get("source_content_hash", ""),
        "source_revision": proposal.get("source_revision", 0),
        "feedback_source": fb_norm,
        "summary": proposal.get("summary", {}),
        "proposals": clean_items,
        "unmatched_feedback": proposal.get("unmatched_feedback", []),
        "proposed_manifest": proposal.get("proposed_manifest", {}),
    }
    return "sha256:" + hashlib.sha256(_canonical_json_bytes(payload)).hexdigest()


def _parse_manifest_raw(path: str) -> Dict[str, Any]:
    p = Path(path)
    try:
        raw = p.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise GovernanceError(f"[IOB-FILE-MISSING] cannot read budget manifest '{path}': {exc}") from exc
    except UnicodeDecodeError as exc:
        raise GovernanceError(f"[IOB-SCHEMA] budget manifest '{path}' is not valid UTF-8: {exc}") from exc

    stripped = raw.lstrip()
    if not stripped:
        raise GovernanceError(f"[IOB-SCHEMA] budget manifest '{path}' is empty")

    if stripped[0] in ("{", "[") or path.lower().endswith(".json"):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise GovernanceError(f"[IOB-SCHEMA] malformed JSON budget manifest '{path}': {exc}") from exc
    else:
        try:
            import yaml  # type: ignore
            data = yaml.safe_load(raw)
        except ImportError:
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise GovernanceError(f"[IOB-SCHEMA] malformed budget manifest '{path}': {exc}") from exc
        except Exception as exc:
            raise GovernanceError(f"[IOB-SCHEMA] malformed YAML budget manifest '{path}': {exc}") from exc

    if not isinstance(data, dict):
        raise GovernanceError(f"[IOB-SCHEMA] budget manifest '{path}' must be a JSON/YAML object")
    return data


def validate_governance_schema(data: Dict[str, Any]) -> Dict[str, Any]:
    """Validate optional top-level governance fields on a raw budget manifest dict."""
    owner = ""
    if "owner" in data and data["owner"] is not None:
        if not isinstance(data["owner"], str):
            raise GovernanceError("[IOB-GOV-SCHEMA] budget manifest 'owner' must be a string")
        owner = data["owner"].strip()

    required_approvers: List[str] = []
    if "required_approvers" in data and data["required_approvers"] is not None:
        raw_req = data["required_approvers"]
        if not isinstance(raw_req, list) or not all(isinstance(x, str) and x.strip() for x in raw_req):
            raise GovernanceError(
                "[IOB-GOV-SCHEMA] budget manifest 'required_approvers' must be a list of non-empty strings"
            )
        required_approvers = [x.strip() for x in raw_req]

    revision = 0
    if "revision" in data and data["revision"] is not None:
        rev = data["revision"]
        if isinstance(rev, bool) or not isinstance(rev, int) or rev < 0:
            raise GovernanceError(
                f"[IOB-GOV-SCHEMA] budget manifest 'revision' must be a non-negative integer, got {rev!r}"
            )
        revision = int(rev)

    approval_status = ""
    if "approval_status" in data and data["approval_status"] is not None:
        raw_st = data["approval_status"]
        if not isinstance(raw_st, str):
            raise GovernanceError("[IOB-GOV-SCHEMA] budget manifest 'approval_status' must be a string")
        st_clean = raw_st.strip().lower()
        if st_clean and st_clean not in VALID_APPROVAL_STATUSES:
            raise GovernanceError(
                f"[IOB-GOV-SCHEMA] budget manifest 'approval_status' must be one of "
                f"{sorted(VALID_APPROVAL_STATUSES)}, got {raw_st!r}"
            )
        approval_status = st_clean

    approved_by = ""
    if "approved_by" in data and data["approved_by"] is not None:
        if not isinstance(data["approved_by"], str):
            raise GovernanceError("[IOB-GOV-SCHEMA] budget manifest 'approved_by' must be a string")
        approved_by = data["approved_by"].strip()

    approved_at = ""
    if "approved_at" in data and data["approved_at"] is not None:
        if not isinstance(data["approved_at"], str):
            raise GovernanceError("[IOB-GOV-SCHEMA] budget manifest 'approved_at' must be a string")
        approved_at = data["approved_at"].strip()

    change_reason = ""
    if "change_reason" in data and data["change_reason"] is not None:
        if not isinstance(data["change_reason"], str):
            raise GovernanceError("[IOB-GOV-SCHEMA] budget manifest 'change_reason' must be a string")
        change_reason = data["change_reason"].strip()

    content_hash = ""
    if "content_hash" in data and data["content_hash"] is not None:
        if not isinstance(data["content_hash"], str):
            raise GovernanceError("[IOB-GOV-SCHEMA] budget manifest 'content_hash' must be a string")
        content_hash = data["content_hash"].strip()

    approvals: List[Dict[str, Any]] = []
    if "approvals" in data and data["approvals"] is not None:
        raw_app = data["approvals"]
        if not isinstance(raw_app, list):
            raise GovernanceError("[IOB-GOV-SCHEMA] budget manifest 'approvals' must be a list")
        for idx, item in enumerate(raw_app):
            if not isinstance(item, dict):
                raise GovernanceError(f"[IOB-GOV-SCHEMA] approvals[{idx}] must be an object")
            approvals.append(copy.deepcopy(item))

    revision_history: List[Dict[str, Any]] = []
    if "revision_history" in data and data["revision_history"] is not None:
        raw_hist = data["revision_history"]
        if not isinstance(raw_hist, list):
            raise GovernanceError("[IOB-GOV-SCHEMA] budget manifest 'revision_history' must be a list")
        for idx, item in enumerate(raw_hist):
            if not isinstance(item, dict):
                raise GovernanceError(f"[IOB-GOV-SCHEMA] revision_history[{idx}] must be an object")
            revision_history.append(copy.deepcopy(item))

    has_gov = any(
        k in data and data[k] not in (None, "", [], 0)
        for k in GOVERNANCE_MANIFEST_KEYS
    ) or any(k in data for k in GOVERNANCE_MANIFEST_KEYS)

    return {
        "has_governance": has_gov,
        "owner": owner,
        "required_approvers": required_approvers,
        "revision": revision,
        "approval_status": approval_status,
        "approved_by": approved_by,
        "approved_at": approved_at,
        "change_reason": change_reason,
        "approvals": approvals,
        "revision_history": revision_history,
        "content_hash": content_hash,
    }


@dataclass
class GovernanceFinding:
    code: str
    severity: str
    message: str
    field: str = ""
    expected_value: str = ""
    actual_value: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "field": self.field,
            "expected_value": self.expected_value,
            "actual_value": self.actual_value,
        }


@dataclass
class GovernanceReport:
    passed: bool
    has_governance: bool
    owner: str
    required_approvers: List[str]
    revision: int
    approval_status: str
    approved_by: str
    approved_at: str
    change_reason: str
    content_hash: str
    computed_content_hash: str
    integrity_status: str        # "VERIFIED" | "TAMPERED" | "LEGACY_UNTRACKED"
    approvals: List[Dict[str, Any]] = field(default_factory=list)
    revision_history: List[Dict[str, Any]] = field(default_factory=list)
    findings: List[GovernanceFinding] = field(default_factory=list)

    @property
    def integrity_valid(self) -> bool:
        return self.integrity_status != "TAMPERED"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "has_governance": self.has_governance,
            "owner": self.owner,
            "required_approvers": list(self.required_approvers),
            "revision": self.revision,
            "approval_status": self.approval_status or "draft",
            "approved_by": self.approved_by,
            "approved_at": self.approved_at,
            "change_reason": self.change_reason,
            "content_hash": self.content_hash,
            "computed_content_hash": self.computed_content_hash,
            "integrity_status": self.integrity_status,
            "integrity_valid": self.integrity_valid,
            "approvals": list(self.approvals),
            "revision_history": list(self.revision_history),
            "findings": [f.to_dict() for f in self.findings],
        }


def verify_manifest_governance(raw_dict: Dict[str, Any]) -> GovernanceReport:
    """Verify content hash and revision-history chain invariants on a raw manifest dict."""
    gov = validate_governance_schema(raw_dict)
    computed_hash = compute_budget_content_hash(raw_dict)
    recorded_hash = gov["content_hash"]
    findings: List[GovernanceFinding] = []

    if recorded_hash:
        norm_rec = recorded_hash if recorded_hash.startswith("sha256:") else f"sha256:{recorded_hash}"
        if norm_rec != computed_hash:
            findings.append(
                GovernanceFinding(
                    code="IOB-GOV-001",
                    severity="error",
                    field="content_hash",
                    expected_value=computed_hash,
                    actual_value=recorded_hash,
                    message=(
                        f"Budget content_hash mismatch: expected {computed_hash}, found {recorded_hash} "
                        f"— unauthorized manual edit detected"
                    ),
                )
            )

    history = gov["revision_history"]
    has_any_entry_hash = any(bool(e.get("entry_hash")) for e in history)
    prev_rev = -1
    prev_entry_hash = ""
    for idx, entry in enumerate(history):
        er = entry.get("revision")
        if isinstance(er, bool) or not isinstance(er, int) or er <= prev_rev:
            findings.append(
                GovernanceFinding(
                    code="IOB-GOV-002",
                    severity="error",
                    field=f"revision_history[{idx}].revision",
                    expected_value=f"> {prev_rev}",
                    actual_value=str(er),
                    message=f"revision_history[{idx}] revision must strictly increase (got {er!r} after {prev_rev})",
                )
            )
        else:
            prev_rev = er

        if entry.get("entry_hash"):
            expected_eh = compute_history_entry_hash(entry)
            if entry["entry_hash"] != expected_eh:
                findings.append(
                    GovernanceFinding(
                        code="IOB-GOV-002",
                        severity="error",
                        field=f"revision_history[{idx}].entry_hash",
                        expected_value=expected_eh,
                        actual_value=str(entry["entry_hash"]),
                        message=(
                            f"revision_history[{idx}] entry_hash mismatch — immutable revision history entry tampered"
                        ),
                    )
                )
        elif has_any_entry_hash:
            findings.append(
                GovernanceFinding(
                    code="IOB-GOV-002",
                    severity="error",
                    field=f"revision_history[{idx}].entry_hash",
                    expected_value="sha256:...",
                    actual_value="(missing)",
                    message=f"revision_history[{idx}] is missing required entry_hash",
                )
            )

        if idx > 0 and prev_entry_hash and entry.get("previous_content_hash"):
            if entry.get("previous_content_hash") != prev_entry_hash:
                findings.append(
                    GovernanceFinding(
                        code="IOB-GOV-002",
                        severity="error",
                        field=f"revision_history[{idx}].previous_content_hash",
                        expected_value=prev_entry_hash,
                        actual_value=str(entry.get("previous_content_hash")),
                        message=(
                            f"revision_history[{idx}] previous_content_hash chain broken "
                            f"(expected {prev_entry_hash}, got {entry.get('previous_content_hash')})"
                        ),
                    )
                )
        prev_entry_hash = str(entry.get("content_hash", "") or "")

    if history:
        last_entry = history[-1]
        if gov["revision"] and last_entry.get("revision") != gov["revision"]:
            findings.append(
                GovernanceFinding(
                    code="IOB-GOV-002",
                    severity="error",
                    field="revision",
                    expected_value=str(last_entry.get("revision")),
                    actual_value=str(gov["revision"]),
                    message=(
                        f"manifest revision ({gov['revision']}) disagrees with latest revision_history entry "
                        f"({last_entry.get('revision')})"
                    ),
                )
            )
        if recorded_hash and last_entry.get("content_hash"):
            norm_rec = recorded_hash if recorded_hash.startswith("sha256:") else f"sha256:{recorded_hash}"
            if last_entry.get("content_hash") != norm_rec:
                findings.append(
                    GovernanceFinding(
                        code="IOB-GOV-002",
                        severity="error",
                        field="revision_history[-1].content_hash",
                        expected_value=norm_rec,
                        actual_value=str(last_entry.get("content_hash")),
                        message=(
                            "latest revision_history content_hash does not match manifest content_hash"
                        ),
                    )
                )

    if gov["approvals"] and not recorded_hash:
        findings.append(
            GovernanceFinding(
                code="IOB-GOV-001",
                severity="error",
                field="content_hash",
                expected_value=computed_hash,
                actual_value="(missing)",
                message="manifest records approvals[] but is missing tamper-evident content_hash",
            )
        )

    if findings:
        integrity_status = "TAMPERED"
    elif recorded_hash:
        integrity_status = "VERIFIED"
    else:
        integrity_status = "LEGACY_UNTRACKED"

    return GovernanceReport(
        passed=(len(findings) == 0),
        has_governance=gov["has_governance"],
        owner=gov["owner"],
        required_approvers=gov["required_approvers"],
        revision=gov["revision"],
        approval_status=gov["approval_status"],
        approved_by=gov["approved_by"],
        approved_at=gov["approved_at"],
        change_reason=gov["change_reason"],
        content_hash=recorded_hash,
        computed_content_hash=computed_hash,
        integrity_status=integrity_status,
        approvals=gov["approvals"],
        revision_history=gov["revision_history"],
        findings=findings,
    )


def compute_manifest_diff(before_dict: Dict[str, Any], after_dict: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Compute a deterministic list of structured changes between two budget manifest dicts."""
    changes: List[Dict[str, Any]] = []

    for gkey in ("owner", "required_approvers", "approval_status"):
        b_val = before_dict.get(gkey, "" if gkey != "required_approvers" else [])
        a_val = after_dict.get(gkey, "" if gkey != "required_approvers" else [])
        if b_val != a_val:
            changes.append({
                "category": "governance",
                "interface": "-",
                "scenario": "-",
                "field": gkey,
                "before": b_val,
                "after": a_val,
            })

    b_blocks = before_dict.get("blocks") or {}
    a_blocks = after_dict.get("blocks") or {}
    for blk in sorted(set(b_blocks) | set(a_blocks)):
        if b_blocks.get(blk) != a_blocks.get(blk):
            changes.append({
                "category": "block",
                "interface": "-",
                "scenario": "-",
                "field": f"blocks.{blk}",
                "before": b_blocks.get(blk),
                "after": a_blocks.get(blk),
            })

    b_ifaces = {
        i["name"]: i
        for i in (before_dict.get("interfaces") or [])
        if isinstance(i, dict) and i.get("name")
    }
    a_ifaces = {
        i["name"]: i
        for i in (after_dict.get("interfaces") or [])
        if isinstance(i, dict) and i.get("name")
    }

    for iname in sorted(set(b_ifaces) | set(a_ifaces)):
        bi = b_ifaces.get(iname)
        ai = a_ifaces.get(iname)
        if bi is None:
            changes.append({
                "category": "interface",
                "interface": iname,
                "scenario": "*",
                "field": "interface_added",
                "before": None,
                "after": f"{ai.get('driver_block')} -> {ai.get('receiver_block')}",
            })
            continue
        if ai is None:
            changes.append({
                "category": "interface",
                "interface": iname,
                "scenario": "*",
                "field": "interface_removed",
                "before": f"{bi.get('driver_block')} -> {bi.get('receiver_block')}",
                "after": None,
            })
            continue

        for ifield in (
            "driver_block", "receiver_block", "clock", "period_ns",
            "driver_clock", "receiver_clock", "clock_relationship",
            "crossing_type", "protocol", "stability_assumption",
            "synchronizer_stages", "owner", "rationale",
        ):
            if bi.get(ifield) != ai.get(ifield):
                changes.append({
                    "category": "interface",
                    "interface": iname,
                    "scenario": "-",
                    "field": ifield,
                    "before": bi.get(ifield),
                    "after": ai.get(ifield),
                })

        b_scs = {
            s["scenario"]: s
            for s in (bi.get("scenarios") or [])
            if isinstance(s, dict) and s.get("scenario")
        }
        a_scs = {
            s["scenario"]: s
            for s in (ai.get("scenarios") or [])
            if isinstance(s, dict) and s.get("scenario")
        }
        for sname in sorted(set(b_scs) | set(a_scs)):
            bs = b_scs.get(sname)
            as_ = a_scs.get(sname)
            if bs is None:
                changes.append({
                    "category": "scenario",
                    "interface": iname,
                    "scenario": sname,
                    "field": "scenario_added",
                    "before": None,
                    "after": as_.get("check"),
                })
                continue
            if as_ is None:
                changes.append({
                    "category": "scenario",
                    "interface": iname,
                    "scenario": sname,
                    "field": "scenario_removed",
                    "before": bs.get("check"),
                    "after": None,
                })
                continue

            for side in ("driver", "receiver"):
                bd = bs.get(side) or {}
                ad = as_.get(side) or {}
                for k in sorted(set(bd) | set(ad)):
                    if bd.get(k) != ad.get(k):
                        cat = "delay" if "delay" in k else "scenario"
                        changes.append({
                            "category": cat,
                            "interface": iname,
                            "scenario": sname,
                            "field": f"{side}.{k}",
                            "before": bd.get(k),
                            "after": ad.get(k),
                        })

            for sfield in (
                "interconnect_delay_ns", "setup_margin_ns", "hold_margin_ns",
                "clock", "period_ns", "mode", "corner", "check",
                "clock_relationship", "crossing_type", "protocol",
            ):
                if bs.get(sfield) != as_.get(sfield):
                    cat = "delay" if ("delay" in sfield or "margin" in sfield) else "scenario"
                    changes.append({
                        "category": cat,
                        "interface": iname,
                        "scenario": sname,
                        "field": sfield,
                        "before": bs.get(sfield),
                        "after": as_.get(sfield),
                    })

    return changes


def set_budget_ownership(
    manifest_path: str,
    *,
    owner: Optional[str] = None,
    required_approvers: Optional[Sequence[str]] = None,
    reason: str = "",
    author: str = "",
    timestamp: str = "",
    output_path: str = "",
) -> Dict[str, Any]:
    """Assign budget ``owner`` and/or ``required_approvers`` with an immutable revision entry."""
    from io_budget import BudgetManifestError, validate_budget_data

    raw = _parse_manifest_raw(manifest_path)
    try:
        validate_budget_data(raw, base_dir=str(Path(manifest_path).resolve().parent))
    except BudgetManifestError as exc:
        raise GovernanceError(str(exc)) from exc

    gov_check = verify_manifest_governance(raw)
    if not gov_check.integrity_valid:
        f0 = gov_check.findings[0]
        raise GovernanceError(f"[{f0.code}] {f0.message}")

    if owner is None and required_approvers is None:
        raise GovernanceError("specify --owner and/or --required-approvers for 'rta budget owner set'")

    updated = copy.deepcopy(raw)
    prev_hash = gov_check.content_hash or gov_check.computed_content_hash
    prev_rev = int(gov_check.revision)
    new_rev = prev_rev + 1

    if owner is not None:
        clean_owner = owner.strip()
        if not clean_owner:
            raise GovernanceError("--owner must be a non-empty string")
        updated["owner"] = clean_owner

    if required_approvers is not None:
        cleaned_apps = [str(a).strip() for a in required_approvers if str(a).strip()]
        if not cleaned_apps:
            raise GovernanceError("--required-approvers must include at least one non-empty identifier")
        updated["required_approvers"] = cleaned_apps

    ts = utc_now_iso(timestamp)
    actor = (author or "").strip() or updated.get("owner") or "engineer"
    reason_text = (reason or "").strip() or "Updated budget ownership/required approvers"
    st = str(updated.get("approval_status", "") or "").strip() or "draft"

    updated["revision"] = new_rev
    updated["approval_status"] = st
    updated["change_reason"] = reason_text

    new_hash = compute_budget_content_hash(updated)
    diff_items = compute_manifest_diff(raw, updated)

    history = list(gov_check.revision_history)
    entry: Dict[str, Any] = {
        "revision": new_rev,
        "timestamp": ts,
        "author": actor,
        "action": "owner_set",
        "change_reason": reason_text,
        "approval_status": st,
        "previous_content_hash": prev_hash,
        "content_hash": new_hash,
        "proposal_hash": "",
        "changes": diff_items,
    }
    entry["entry_hash"] = compute_history_entry_hash(entry)
    history.append(entry)

    updated["revision_history"] = history
    if "approvals" not in updated or updated["approvals"] is None:
        updated["approvals"] = list(gov_check.approvals)
    updated["content_hash"] = new_hash

    dest = Path(output_path or manifest_path)
    try:
        dest.write_text(json.dumps(updated, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise GovernanceError(f"cannot write updated manifest '{dest}': {exc}") from exc

    return {
        "manifest": str(dest),
        "owner": updated.get("owner", ""),
        "required_approvers": updated.get("required_approvers", []),
        "revision": new_rev,
        "approval_status": st,
        "change_reason": reason_text,
        "content_hash": new_hash,
        "revision_entry": entry,
    }


def build_history_report(manifest_path: str) -> Dict[str, Any]:
    """Load a manifest and return its structured governance status, history, and approvals."""
    from io_budget import BudgetManifestError, validate_budget_data

    raw = _parse_manifest_raw(manifest_path)
    try:
        validate_budget_data(raw, base_dir=str(Path(manifest_path).resolve().parent))
    except BudgetManifestError as exc:
        raise GovernanceError(str(exc)) from exc

    gov = verify_manifest_governance(raw)
    return {
        "schema_version": 1,
        "manifest": manifest_path,
        "chip": str(raw.get("chip", "") or ""),
        **gov.to_dict(),
    }


def build_change_diff_report(
    manifest_path: str,
    *,
    against_path: str = "",
    from_revision: Optional[int] = None,
    to_revision: Optional[int] = None,
) -> Dict[str, Any]:
    """Build an auditable budget-change diff report from revision history or ``against_path``."""
    from io_budget import BudgetManifestError, validate_budget_data

    raw = _parse_manifest_raw(manifest_path)
    try:
        validate_budget_data(raw, base_dir=str(Path(manifest_path).resolve().parent))
    except BudgetManifestError as exc:
        raise GovernanceError(str(exc)) from exc

    gov = verify_manifest_governance(raw)

    if against_path:
        base_raw = _parse_manifest_raw(against_path)
        try:
            validate_budget_data(base_raw, base_dir=str(Path(against_path).resolve().parent))
        except BudgetManifestError as exc:
            raise GovernanceError(str(exc)) from exc
        base_gov = verify_manifest_governance(base_raw)
        diffs = compute_manifest_diff(base_raw, raw)
        revisions_summary = [
            {
                "from_revision": base_gov.revision,
                "to_revision": gov.revision,
                "from_content_hash": base_gov.content_hash or base_gov.computed_content_hash,
                "to_content_hash": gov.content_hash or gov.computed_content_hash,
                "author": gov.approved_by or gov.owner or "-",
                "timestamp": gov.approved_at or "-",
                "action": "manifest_comparison",
                "approval_status": gov.approval_status or "draft",
                "change_reason": gov.change_reason or f"Comparison against {against_path}",
                "changes": diffs,
            }
        ]
        flattened = [
            {
                "revision": f"{base_gov.revision}->{gov.revision}",
                "timestamp": gov.approved_at or "-",
                "author": gov.approved_by or gov.owner or "-",
                "action": "manifest_comparison",
                "approval_status": gov.approval_status or "draft",
                "change_reason": gov.change_reason or f"Comparison against {against_path}",
                **d,
            }
            for d in diffs
        ]
    else:
        revisions_summary = []
        flattened = []
        for entry in gov.revision_history:
            er = entry.get("revision")
            if isinstance(er, int):
                if from_revision is not None and er < from_revision:
                    continue
                if to_revision is not None and er > to_revision:
                    continue
            revisions_summary.append(entry)
            for d in entry.get("changes", []) or []:
                flattened.append({
                    "revision": entry.get("revision"),
                    "timestamp": entry.get("timestamp", ""),
                    "author": entry.get("author", ""),
                    "action": entry.get("action", ""),
                    "approval_status": entry.get("approval_status", ""),
                    "change_reason": entry.get("change_reason", ""),
                    "content_hash": entry.get("content_hash", ""),
                    "proposal_hash": entry.get("proposal_hash", ""),
                    **d,
                })

    return {
        "schema_version": 1,
        "manifest": manifest_path,
        "against": against_path,
        "chip": str(raw.get("chip", "") or ""),
        "owner": gov.owner,
        "required_approvers": list(gov.required_approvers),
        "revision": gov.revision,
        "approval_status": gov.approval_status or "draft",
        "approved_by": gov.approved_by,
        "approved_at": gov.approved_at,
        "content_hash": gov.content_hash or gov.computed_content_hash,
        "integrity_status": gov.integrity_status,
        "integrity_valid": gov.integrity_valid,
        "integrity_findings": [f.to_dict() for f in gov.findings],
        "approvals": list(gov.approvals),
        "revisions": revisions_summary,
        "changes": flattened,
        "total_changes": len(flattened),
    }


def format_history_text(rep: Dict[str, Any]) -> str:
    lines = [
        f"Ṛta I/O-Budget Governance & Revision History — {rep.get('chip') or '(unspecified)'}",
        f"  Manifest: {rep.get('manifest')}",
        f"  Owner: {rep.get('owner') or '(unassigned)'} | "
        f"Required Approvers: {', '.join(rep.get('required_approvers') or []) or '(none)'}",
        f"  Revision: {rep.get('revision', 0)} | "
        f"Approval Status: {str(rep.get('approval_status') or 'draft').upper()} | "
        f"Integrity: {rep.get('integrity_status')}",
        f"  Content Hash: {rep.get('content_hash') or rep.get('computed_content_hash')}",
    ]
    if rep.get("approved_by"):
        lines.append(f"  Approved By: {rep['approved_by']} @ {rep.get('approved_at') or '-'}")
    if rep.get("change_reason"):
        lines.append(f"  Latest Reason: {rep['change_reason']}")
    for f in rep.get("findings", []):
        lines.append(f"  [{f['code']}] {f['message']}")
    lines.append("-" * 72)
    lines.append(f"Revision History ({len(rep.get('revision_history', []))}):")
    if not rep.get("revision_history"):
        lines.append("  (no recorded revisions)")
    for entry in rep.get("revision_history", []):
        lines.append(
            f"  rev {entry.get('revision')} | {entry.get('action')} | "
            f"{str(entry.get('approval_status', '')).upper()} | "
            f"by {entry.get('author')} @ {entry.get('timestamp')} | "
            f"{len(entry.get('changes', []))} change(s)"
        )
        lines.append(f"    reason: {entry.get('change_reason', '')}")
        lines.append(f"    content_hash: {entry.get('content_hash', '')}")
        if entry.get("proposal_hash"):
            lines.append(f"    proposal_hash: {entry.get('proposal_hash')}")
    lines.append("-" * 72)
    lines.append(f"Approval Audit Trail ({len(rep.get('approvals', []))}):")
    if not rep.get("approvals"):
        lines.append("  (no recorded approvals)")
    for app in rep.get("approvals", []):
        lines.append(
            f"  rev {app.get('revision')} | approver={app.get('approver')} @ {app.get('approved_at')} | "
            f"proposal={app.get('proposal_hash')} | content={app.get('content_hash')}"
        )
    return "\n".join(lines)


def format_history_csv(rep: Dict[str, Any]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([
        "revision", "timestamp", "action", "author", "approval_status",
        "owner", "change_reason", "previous_content_hash", "content_hash",
        "proposal_hash", "change_count", "integrity_status",
    ])
    for entry in rep.get("revision_history", []):
        writer.writerow([
            entry.get("revision", 0),
            entry.get("timestamp", ""),
            entry.get("action", ""),
            entry.get("author", ""),
            entry.get("approval_status", ""),
            rep.get("owner", ""),
            entry.get("change_reason", ""),
            entry.get("previous_content_hash", ""),
            entry.get("content_hash", ""),
            entry.get("proposal_hash", ""),
            len(entry.get("changes", []) or []),
            rep.get("integrity_status", ""),
        ])
    return buf.getvalue().rstrip("\n")


def format_change_diff_text(rep: Dict[str, Any]) -> str:
    lines = [
        f"Ṛta I/O-Budget Change Diff Report — {rep.get('chip') or '(unspecified)'}",
        f"  Manifest: {rep.get('manifest')}" + (f" (against {rep['against']})" if rep.get("against") else ""),
        f"  Owner: {rep.get('owner') or '(unassigned)'} | Revision: {rep.get('revision', 0)} | "
        f"Status: {str(rep.get('approval_status') or 'draft').upper()} | Integrity: {rep.get('integrity_status')}",
        f"  Total audited changes: {rep.get('total_changes', 0)}",
        "-" * 72,
    ]
    if not rep.get("changes"):
        lines.append("  (no recorded budget changes)")
    for c in rep.get("changes", []):
        lines.append(
            f"  [rev {c.get('revision')}] ({c.get('category')}) "
            f"{c.get('interface')}/{c.get('scenario')} {c.get('field')}: "
            f"{c.get('before')!r} -> {c.get('after')!r} "
            f"(by {c.get('author') or '-'} @ {c.get('timestamp') or '-'})"
        )
    return "\n".join(lines)


def format_change_diff_csv(rep: Dict[str, Any]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([
        "revision", "timestamp", "author", "action", "approval_status",
        "category", "interface", "scenario", "field", "before", "after",
        "change_reason", "content_hash", "integrity_status",
    ])
    for c in rep.get("changes", []):
        writer.writerow([
            c.get("revision", ""),
            c.get("timestamp", ""),
            c.get("author", ""),
            c.get("action", ""),
            c.get("approval_status", ""),
            c.get("category", ""),
            c.get("interface", ""),
            c.get("scenario", ""),
            c.get("field", ""),
            "" if c.get("before") is None else str(c.get("before")),
            "" if c.get("after") is None else str(c.get("after")),
            c.get("change_reason", ""),
            c.get("content_hash", ""),
            rep.get("integrity_status", ""),
        ])
    return buf.getvalue().rstrip("\n")


def render_governance_html_document(rep: Dict[str, Any], *, title: str = "Budget Governance & Audit Report") -> str:
    """Render a standalone offline HTML report for ``history`` or ``export-changes``."""
    from rta.engine.budget.budget_html import _BUDGET_CSS, render_governance_html_section

    gov_section = render_governance_html_section(rep, change_diff_report=(rep if "changes" in rep else None))
    esc = lambda v: html.escape(str(v), quote=True)
    return (
        f"<!DOCTYPE html>\n<html lang='en'>\n<head>\n<meta charset='UTF-8'>\n"
        f"<meta name='viewport' content='width=device-width,initial-scale=1'>\n"
        f"<title>Ṛta {esc(title)} — {esc(rep.get('chip') or '(unspecified)')}</title>\n"
        f"<style>{_BUDGET_CSS}</style>\n</head>\n<body>\n"
        f"<div class='header-card'><h1>Ṛta {esc(title)}</h1>"
        f"<h2>Manifest: <code>{esc(rep.get('manifest', ''))}</code></h2></div>\n"
        f"{gov_section}\n"
        f"<div class='footer'><div class='disclaimer'>"
        f"Disclaimer: Governance approval and budget PASS validate contract provenance and closure only; "
        f"full-chip STA signoff and formal CDC signoff remain required.</div></div>\n"
        f"</body>\n</html>\n"
    )


def _norm_sha256(val: str) -> str:
    s = str(val or "").strip()
    if not s:
        return ""
    return s if s.startswith("sha256:") else f"sha256:{s}"


def _parse_manifest_text_raw(raw: str, label: str) -> Dict[str, Any]:
    stripped = raw.lstrip()
    if not stripped:
        raise GovernanceError(f"[IOB-SCHEMA] manifest '{label}' is empty")
    if stripped[0] in ("{", "[") or label.lower().endswith(".json"):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise GovernanceError(f"[IOB-SCHEMA] malformed JSON in '{label}': {exc}") from exc
    else:
        try:
            import yaml  # type: ignore
            data = yaml.safe_load(raw)
        except ImportError:
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise GovernanceError(f"[IOB-SCHEMA] malformed manifest '{label}': {exc}") from exc
        except Exception as exc:
            raise GovernanceError(f"[IOB-SCHEMA] malformed YAML in '{label}': {exc}") from exc
    if not isinstance(data, dict):
        raise GovernanceError(f"[IOB-SCHEMA] manifest '{label}' must be an object")
    return data


def _run_git(cmd: List[str], cwd: Path) -> Optional[subprocess.CompletedProcess]:
    try:
        return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, check=False)
    except (FileNotFoundError, OSError):
        return None


def _inspect_git_base(manifest_path: str, base_ref: str) -> Dict[str, Any]:
    """Read manifest content at ``base_ref`` cleanly, degrading gracefully outside Git."""
    if not base_ref:
        return {"enabled": False, "status": "NOT_REQUESTED"}

    mpath = Path(manifest_path).resolve()
    top_proc = _run_git(["git", "rev-parse", "--show-toplevel"], cwd=mpath.parent)
    if top_proc is None:
        return {
            "enabled": True,
            "base_ref": base_ref,
            "status": "UNAVAILABLE",
            "reason": "git executable is not available (Git-aware comparison skipped)",
        }
    if top_proc.returncode != 0 or not top_proc.stdout.strip():
        return {
            "enabled": True,
            "base_ref": base_ref,
            "status": "UNAVAILABLE",
            "reason": "manifest is outside a Git repository (Git-aware comparison skipped)",
        }

    repo_root = Path(top_proc.stdout.strip()).resolve()
    try:
        rel_posix = mpath.relative_to(repo_root).as_posix()
    except ValueError:
        return {
            "enabled": True,
            "base_ref": base_ref,
            "status": "UNAVAILABLE",
            "reason": "manifest is outside repository root (Git-aware comparison skipped)",
        }

    ref_proc = _run_git(["git", "rev-parse", "--verify", f"{base_ref}^{{commit}}"], cwd=repo_root)
    if ref_proc is None or ref_proc.returncode != 0:
        return {
            "enabled": True,
            "base_ref": base_ref,
            "rel_path": rel_posix,
            "status": "UNAVAILABLE",
            "reason": f"base ref '{base_ref}' not resolved in repository (Git-aware comparison skipped)",
        }

    show_proc = _run_git(["git", "show", f"{base_ref}:{rel_posix}"], cwd=repo_root)
    if show_proc is None or show_proc.returncode != 0:
        return {
            "enabled": True,
            "base_ref": base_ref,
            "rel_path": rel_posix,
            "status": "NEW_FILE",
            "changed": True,
            "reason": f"manifest '{rel_posix}' does not exist at '{base_ref}' (new file)",
        }

    base_raw = _parse_manifest_text_raw(show_proc.stdout, f"{base_ref}:{rel_posix}")
    return {
        "enabled": True,
        "base_ref": base_ref,
        "rel_path": rel_posix,
        "status": "COMPARED",
        "base_raw": base_raw,
    }


def _finding_dict(
    *,
    code: str,
    file: str,
    field: str,
    revision: int,
    expected: str,
    actual: str,
    message: str,
) -> Dict[str, Any]:
    return {
        "code": code,
        "severity": "error",
        "file": file,
        "field": field,
        "revision": revision,
        "expected_value": expected,
        "actual_value": actual,
        "message": message,
    }


def verify_budget_governance(
    manifest_path: str,
    *,
    require_approvals: bool = False,
    fail_on_missing_owner: bool = False,
    fail_on_unapproved_change: bool = False,
    base_ref: str = "",
    key_config: str = "",
    public_key: str = "",
    require_signatures: bool = False,
) -> Dict[str, Any]:
    """Verify CI governance invariants for a budget manifest.

    Returns a structured verification dict with ``exit_code``:
      - ``0`` on valid governed manifest OR skipped non-governed manifest
      - ``1`` on any governance violation
    Raises ``GovernanceError`` (exit ``2``) on missing/unreadable/malformed manifest schema.
    """
    from io_budget import BudgetManifestError, validate_budget_data

    raw = _parse_manifest_raw(manifest_path)
    try:
        validate_budget_data(raw, base_dir=str(Path(manifest_path).resolve().parent))
    except BudgetManifestError as exc:
        raise GovernanceError(str(exc)) from exc

    gov = verify_manifest_governance(raw)
    git_info = _inspect_git_base(manifest_path, base_ref)

    base_raw = git_info.pop("base_raw", None)
    base_gov: Optional[GovernanceReport] = None
    if base_raw is not None:
        base_gov = verify_manifest_governance(base_raw)

    findings: List[Dict[str, Any]] = []
    cur_rev = int(gov.revision)
    cur_hash = _norm_sha256(gov.content_hash) or gov.computed_content_hash

    for gf in gov.findings:
        findings.append(
            _finding_dict(
                code=gf.code,
                file=manifest_path,
                field=gf.field,
                revision=cur_rev,
                expected=gf.expected_value,
                actual=gf.actual_value,
                message=gf.message,
            )
        )

    # Check if both current and base are completely non-governed and no strict flag demands governance.
    if (
        not gov.has_governance
        and (base_gov is None or not base_gov.has_governance)
        and not require_approvals
        and not fail_on_missing_owner
        and not require_signatures
    ):
        return {
            "schema_version": 1,
            "manifest": manifest_path,
            "chip": str(raw.get("chip", "") or ""),
            "status": "SKIPPED_NON_GOVERNED",
            "passed": True,
            "exit_code": 0,
            "governed": False,
            "owner": "",
            "required_approvers": [],
            "revision": 0,
            "approval_status": "untracked",
            "integrity_status": gov.integrity_status,
            "content_hash": "",
            "computed_content_hash": gov.computed_content_hash,
            "approvals_count": 0,
            "revision_history_count": 0,
            "git_comparison": git_info,
            "findings": [],
        }

    # 1. Fail on missing owner if requested
    if fail_on_missing_owner and not gov.owner:
        findings.append(
            _finding_dict(
                code="IOB-GOV-007",
                file=manifest_path,
                field="owner",
                revision=cur_rev,
                expected="non-empty owner identifier",
                actual="(missing)",
                message=(
                    f"{manifest_path}: manifest is missing required 'owner' field "
                    f"— assign ownership with 'rta budget owner set --manifest {manifest_path} --owner <user>'"
                ),
            )
        )

    # 2. Governed manifest must carry recorded content_hash
    if gov.has_governance and not gov.content_hash and (gov.revision > 0 or gov.revision_history or gov.approvals):
        findings.append(
            _finding_dict(
                code="IOB-GOV-001",
                file=manifest_path,
                field="content_hash",
                revision=cur_rev,
                expected=gov.computed_content_hash,
                actual="(missing)",
                message=(
                    f"{manifest_path} rev {cur_rev}: governed manifest is missing tamper-evident 'content_hash' "
                    f"(expected {gov.computed_content_hash})"
                ),
            )
        )

    # 3. Verify approvals[] integrity, proposal_hash, content_hash consistency, and required_approvers
    rev_by_num = {
        e.get("revision"): e
        for e in gov.revision_history
        if isinstance(e, dict) and isinstance(e.get("revision"), int)
    }
    matching_current_approvals: List[Dict[str, Any]] = []
    for idx, app in enumerate(gov.approvals):
        app_approver = str(app.get("approver", "") or "").strip()
        app_chash = _norm_sha256(app.get("content_hash", ""))
        app_phash = _norm_sha256(app.get("proposal_hash", ""))
        app_rev = app.get("revision")

        if not app_approver:
            findings.append(
                _finding_dict(
                    code="IOB-GOV-003",
                    file=manifest_path,
                    field=f"approvals[{idx}].approver",
                    revision=app_rev if isinstance(app_rev, int) else cur_rev,
                    expected="non-empty approver",
                    actual="(missing)",
                    message=f"{manifest_path}: approvals[{idx}] is missing 'approver'",
                )
            )
        if not app_phash or len(app_phash) < 16:
            findings.append(
                _finding_dict(
                    code="IOB-GOV-003",
                    file=manifest_path,
                    field=f"approvals[{idx}].proposal_hash",
                    revision=app_rev if isinstance(app_rev, int) else cur_rev,
                    expected="sha256:<digest>",
                    actual=str(app.get("proposal_hash", "") or "(missing)"),
                    message=f"{manifest_path}: approvals[{idx}] is missing valid 'proposal_hash'",
                )
            )
        if not app_chash:
            findings.append(
                _finding_dict(
                    code="IOB-GOV-003",
                    file=manifest_path,
                    field=f"approvals[{idx}].content_hash",
                    revision=app_rev if isinstance(app_rev, int) else cur_rev,
                    expected=cur_hash,
                    actual="(missing)",
                    message=f"{manifest_path}: approvals[{idx}] is missing 'content_hash'",
                )
            )
        if isinstance(app_rev, int) and app_rev in rev_by_num:
            r_entry = rev_by_num[app_rev]
            r_chash = _norm_sha256(r_entry.get("content_hash", ""))
            r_phash = _norm_sha256(r_entry.get("proposal_hash", ""))
            if r_chash and app_chash and app_chash != r_chash:
                findings.append(
                    _finding_dict(
                        code="IOB-GOV-003",
                        file=manifest_path,
                        field=f"approvals[{idx}].content_hash",
                        revision=app_rev,
                        expected=r_chash,
                        actual=app_chash,
                        message=(
                            f"{manifest_path} rev {app_rev}: approvals[{idx}].content_hash ({app_chash}) "
                            f"does not match revision_history content_hash ({r_chash})"
                        ),
                    )
                )
            if r_phash and app_phash and app_phash != r_phash:
                findings.append(
                    _finding_dict(
                        code="IOB-GOV-003",
                        file=manifest_path,
                        field=f"approvals[{idx}].proposal_hash",
                        revision=app_rev,
                        expected=r_phash,
                        actual=app_phash,
                        message=(
                            f"{manifest_path} rev {app_rev}: approvals[{idx}].proposal_hash ({app_phash}) "
                            f"does not match revision_history proposal_hash ({r_phash})"
                        ),
                    )
                )
        if app_chash and app_chash == cur_hash:
            matching_current_approvals.append(app)

    if gov.approvals:
        last_app = gov.approvals[-1]
        last_chash = _norm_sha256(last_app.get("content_hash", ""))
        if gov.approval_status == "approved" and last_chash != cur_hash:
            findings.append(
                _finding_dict(
                    code="IOB-GOV-003",
                    file=manifest_path,
                    field="approvals[-1].content_hash",
                    revision=cur_rev,
                    expected=cur_hash,
                    actual=last_chash or "(missing)",
                    message=(
                        f"{manifest_path} rev {cur_rev}: latest approval content_hash ({last_chash}) "
                        f"does not match budget content_hash ({cur_hash})"
                    ),
                )
            )
        if gov.approval_status == "approved" and gov.approved_by and last_app.get("approver") != gov.approved_by:
            findings.append(
                _finding_dict(
                    code="IOB-GOV-005",
                    file=manifest_path,
                    field="approved_by",
                    revision=cur_rev,
                    expected=str(last_app.get("approver", "")),
                    actual=gov.approved_by,
                    message=(
                        f"{manifest_path} rev {cur_rev}: manifest approved_by '{gov.approved_by}' "
                        f"inconsistent with approvals[-1].approver '{last_app.get('approver', '')}'"
                    ),
                )
            )

    # 4. approval_status consistency and required_approvers check
    app_status = gov.approval_status or ("draft" if gov.has_governance else "")
    if app_status == "approved":
        if not gov.approved_by:
            findings.append(
                _finding_dict(
                    code="IOB-GOV-005",
                    file=manifest_path,
                    field="approved_by",
                    revision=cur_rev,
                    expected="non-empty approver",
                    actual="(missing)",
                    message=f"{manifest_path} rev {cur_rev}: approval_status is 'approved' but 'approved_by' is missing",
                )
            )
        if not matching_current_approvals:
            findings.append(
                _finding_dict(
                    code="IOB-GOV-003",
                    file=manifest_path,
                    field="approvals",
                    revision=cur_rev,
                    expected=f"approval record for {cur_hash}",
                    actual=f"{len(gov.approvals)} record(s), none matching current content_hash",
                    message=(
                        f"{manifest_path} rev {cur_rev}: approval_status is 'approved' but no entry in approvals[] "
                        f"matches content_hash {cur_hash}"
                    ),
                )
            )
        if gov.required_approvers:
            authorized = [
                str(a.get("approver", "")).strip()
                for a in matching_current_approvals
                if str(a.get("approver", "")).strip() in gov.required_approvers
            ]
            if not authorized:
                findings.append(
                    _finding_dict(
                        code="IOB-GOV-004",
                        file=manifest_path,
                        field="required_approvers",
                        revision=cur_rev,
                        expected=f"one of {list(gov.required_approvers)}",
                        actual=gov.approved_by or "(none)",
                        message=(
                            f"{manifest_path} rev {cur_rev}: required_approvers {list(gov.required_approvers)} "
                            f"not satisfied by approvals on current revision (approved_by={gov.approved_by!r})"
                        ),
                    )
                )

    if require_approvals:
        if app_status != "approved":
            findings.append(
                _finding_dict(
                    code="IOB-GOV-005",
                    file=manifest_path,
                    field="approval_status",
                    revision=cur_rev,
                    expected="approved",
                    actual=app_status or "(missing)",
                    message=(
                        f"{manifest_path} rev {cur_rev}: approval_status is '{app_status or 'missing'}' "
                        f"but '--require-approvals' requires 'approved' "
                        f"— submit and confirm via 'rta budget approve --proposal <file> --confirm'"
                    ),
                )
            )
        elif not matching_current_approvals:
            findings.append(
                _finding_dict(
                    code="IOB-GOV-003",
                    file=manifest_path,
                    field="approvals",
                    revision=cur_rev,
                    expected=f"approval matching {cur_hash}",
                    actual="none",
                    message=(
                        f"{manifest_path} rev {cur_rev}: no approval entry matches current content_hash {cur_hash}"
                    ),
                )
            )

    # 5. Git-aware change detection against --base-ref
    if git_info.get("status") == "COMPARED" and base_raw is not None and base_gov is not None:
        base_hash = _norm_sha256(base_gov.content_hash) or base_gov.computed_content_hash
        diffs = compute_manifest_diff(base_raw, raw)
        changed = bool(diffs) or (base_hash != cur_hash)
        git_info["changed"] = changed
        git_info["base_revision"] = base_gov.revision
        git_info["base_content_hash"] = base_hash
        git_info["change_count"] = len(diffs)
        git_info["changes"] = diffs

        if changed:
            if not (gov.revision > base_gov.revision and len(gov.revision_history) > len(base_gov.revision_history)):
                findings.append(
                    _finding_dict(
                        code="IOB-GOV-006",
                        file=manifest_path,
                        field="revision_history",
                        revision=cur_rev,
                        expected=f"revision > {base_gov.revision} with new revision_history entry",
                        actual=f"revision={cur_rev}, history={len(gov.revision_history)} (base={base_gov.revision}, {len(base_gov.revision_history)})",
                        message=(
                            f"{manifest_path}: governed manifest changed vs '{base_ref}' without advancing revision "
                            f"({cur_rev} vs base {base_gov.revision}) and appending an immutable revision_history entry"
                        ),
                    )
                )
            if cur_hash == base_hash or not gov.content_hash:
                findings.append(
                    _finding_dict(
                        code="IOB-GOV-006",
                        file=manifest_path,
                        field="content_hash",
                        revision=cur_rev,
                        expected=f"updated content_hash != {base_hash}",
                        actual=gov.content_hash or "(missing)",
                        message=(
                            f"{manifest_path}: governed manifest changed vs '{base_ref}' without updating content_hash"
                        ),
                    )
                )
            has_new_matching_approval = (
                app_status == "approved"
                and len(gov.approvals) > len(base_gov.approvals)
                and bool(matching_current_approvals)
            )
            if (fail_on_unapproved_change or gov.has_governance or base_gov.has_governance) and not has_new_matching_approval:
                findings.append(
                    _finding_dict(
                        code="IOB-GOV-006",
                        file=manifest_path,
                        field="approvals",
                        revision=cur_rev,
                        expected=f"approved revision with new approvals[] entry matching {cur_hash}",
                        actual=f"approval_status={app_status or 'missing'}, approvals={len(gov.approvals)} (base={len(base_gov.approvals)})",
                        message=(
                            f"{manifest_path}: governed fields changed vs '{base_ref}' without a new matching approval "
                            f"and approved content_hash ({cur_hash}) — approve changes via 'rta budget approve --confirm'"
                        ),
                    )
                )
    elif git_info.get("status") == "NEW_FILE":
        if fail_on_unapproved_change and (gov.has_governance or require_approvals):
            if app_status != "approved" or not matching_current_approvals:
                findings.append(
                    _finding_dict(
                        code="IOB-GOV-006",
                        file=manifest_path,
                        field="approvals",
                        revision=cur_rev,
                        expected=f"approved new manifest with approvals[] matching {cur_hash}",
                        actual=f"approval_status={app_status or 'missing'}, approvals={len(gov.approvals)}",
                        message=(
                            f"{manifest_path}: new governed manifest vs '{base_ref}' lacks approval matching {cur_hash}"
                        ),
                    )
                )

    # 6. Optional Ed25519 asymmetric approval signature verification
    sig_info = _verify_approval_signatures(
        manifest_path,
        gov,
        cur_rev=cur_rev,
        cur_hash=cur_hash,
        matching_current_approvals=matching_current_approvals,
        key_config_path=key_config,
        public_key_spec=public_key,
        require_signatures=require_signatures,
    )
    findings.extend(sig_info["findings"])

    passed = len(findings) == 0
    return {
        "schema_version": 1,
        "manifest": manifest_path,
        "chip": str(raw.get("chip", "") or ""),
        "status": "VERIFIED" if passed else "FAILED",
        "passed": passed,
        "exit_code": 0 if passed else 1,
        "governed": gov.has_governance,
        "owner": gov.owner,
        "required_approvers": list(gov.required_approvers),
        "revision": cur_rev,
        "approval_status": app_status or "draft",
        "approved_by": gov.approved_by,
        "approved_at": gov.approved_at,
        "integrity_status": gov.integrity_status,
        "signature_status": sig_info["status"],
        "signature_details": sig_info["details"],
        "content_hash": gov.content_hash,
        "computed_content_hash": gov.computed_content_hash,
        "approvals_count": len(gov.approvals),
        "revision_history_count": len(gov.revision_history),
        "git_comparison": git_info,
        "findings": findings,
    }


def build_approval_signing_payload(
    *,
    approver: str,
    revision: int,
    approved_at: str,
    proposal_hash: str,
    content_hash: str,
) -> bytes:
    """Build canonical UTF-8 JSON bytes signed by Ed25519 on approval."""
    doc = {
        "schema": "rta-budget-approval-v1",
        "approver": str(approver or "").strip(),
        "revision": int(revision),
        "approved_at": str(approved_at or "").strip(),
        "proposal_hash": _norm_sha256(proposal_hash),
        "content_hash": _norm_sha256(content_hash),
    }
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def sign_approval_entry(
    app_entry: Dict[str, Any],
    *,
    signing_key_path: str,
    key_id: str = "",
) -> Dict[str, Any]:
    """Sign ``app_entry`` (binding proposal_hash + content_hash) with an Ed25519 key."""
    import base64 as _b64
    from rta.engine.budget.ed25519 import (
        Ed25519Error,
        encode_key_string,
        parse_private_key_file,
        sign_message,
    )

    try:
        seed, pub, parsed_id = parse_private_key_file(signing_key_path)
    except Ed25519Error as exc:
        raise GovernanceError(f"[IOB-GOV-KEY] {exc}") from exc

    payload = build_approval_signing_payload(
        approver=str(app_entry.get("approver", "") or ""),
        revision=int(app_entry.get("revision", 0) or 0),
        approved_at=str(app_entry.get("approved_at", "") or ""),
        proposal_hash=str(app_entry.get("proposal_hash", "") or ""),
        content_hash=str(app_entry.get("content_hash", "") or ""),
    )
    sig_bytes = sign_message(seed, payload)
    eff_key_id = (key_id or parsed_id or "").strip()
    return {
        "algorithm": "ed25519",
        "key_id": eff_key_id,
        "public_key": encode_key_string(pub),
        "sig": _b64.b64encode(sig_bytes).decode("ascii"),
        "signed_fields": ["schema", "approver", "revision", "approved_at", "proposal_hash", "content_hash"],
    }


def generate_governance_keypair_files(
    output_path: str,
    *,
    public_out: str = "",
    key_id: str = "",
    approver: str = "",
    update_key_config: str = "",
) -> Dict[str, Any]:
    """Generate an Ed25519 keypair file (and optional public key / repo config update)."""
    import hashlib as _hl
    from rta.engine.budget.ed25519 import encode_key_string, generate_keypair

    seed, pub = generate_keypair()
    pub_str = encode_key_string(pub)
    priv_str = encode_key_string(seed)
    kid = (key_id or "").strip() or ("ed25519-" + _hl.sha256(pub).hexdigest()[:12])

    priv_doc = {
        "schema_version": 1,
        "algorithm": "ed25519",
        "key_id": kid,
        "approver": approver.strip(),
        "public_key": pub_str,
        "private_key": priv_str,
    }
    pub_doc = {
        "schema_version": 1,
        "algorithm": "ed25519",
        "key_id": kid,
        "approver": approver.strip(),
        "public_key": pub_str,
    }

    try:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(priv_doc, indent=2) + "\n", encoding="utf-8")
        if public_out:
            pub_p = Path(public_out)
            pub_p.parent.mkdir(parents=True, exist_ok=True)
            pub_p.write_text(json.dumps(pub_doc, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise GovernanceError(f"cannot write generated key file: {exc}") from exc

    if update_key_config:
        cfg_p = Path(update_key_config)
        if cfg_p.is_file():
            try:
                cfg = json.loads(cfg_p.read_text(encoding="utf-8-sig"))
            except (OSError, json.JSONDecodeError) as exc:
                raise GovernanceError(f"cannot parse key config '{update_key_config}': {exc}") from exc
        else:
            cfg = {"schema_version": 1, "algorithm": "ed25519", "require_signatures": False, "default_key_id": "", "keys": {}}
        keys_map = cfg.setdefault("keys", {})
        entry_key = approver.strip() or kid
        keys_map[entry_key] = {
            "key_id": kid,
            "algorithm": "ed25519",
            "public_key": pub_str,
            "approver": approver.strip(),
        }
        try:
            cfg_p.parent.mkdir(parents=True, exist_ok=True)
            cfg_p.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            raise GovernanceError(f"cannot update key config '{update_key_config}': {exc}") from exc

    return {
        "algorithm": "ed25519",
        "key_id": kid,
        "approver": approver.strip(),
        "public_key": pub_str,
        "private_key_file": output_path,
        "public_key_file": public_out,
        "updated_key_config": update_key_config,
    }


def _find_default_key_config(manifest_path: str) -> Optional[Path]:
    cur = Path(manifest_path).resolve().parent
    for parent in [cur, *cur.parents]:
        cand = parent / ".rta" / "governance_keys.json"
        if cand.is_file():
            return cand
        if (parent / ".git").exists():
            break
    return None


def _resolve_key_config(
    manifest_path: str,
    *,
    key_config_path: str = "",
    public_key_spec: str = "",
) -> Dict[str, Any]:
    from rta.engine.budget.ed25519 import Ed25519Error, parse_public_key_spec

    keys_by_approver: Dict[str, bytes] = {}
    keys_by_id: Dict[str, bytes] = {}
    default_key: Optional[bytes] = None
    explicit_override: Optional[bytes] = None
    require_sigs_cfg = False
    source = ""

    if public_key_spec:
        try:
            pub, kid = parse_public_key_spec(public_key_spec)
        except Ed25519Error as exc:
            raise GovernanceError(f"[IOB-GOV-KEY] {exc}") from exc
        explicit_override = pub
        default_key = pub
        if kid:
            keys_by_id[kid] = pub
        source = f"--public-key ({public_key_spec})"

    cfg_path: Optional[Path] = None
    if key_config_path:
        cfg_path = Path(key_config_path)
        if not cfg_path.is_file():
            raise GovernanceError(f"[IOB-GOV-KEY] key config file not found: '{key_config_path}'")
    else:
        cfg_path = _find_default_key_config(manifest_path)

    if cfg_path is not None and cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise GovernanceError(f"[IOB-GOV-KEY] malformed key config '{cfg_path}': {exc}") from exc
        if not isinstance(cfg, dict):
            raise GovernanceError(f"[IOB-GOV-KEY] key config '{cfg_path}' must be a JSON object")
        require_sigs_cfg = bool(cfg.get("require_signatures", False))
        raw_keys = cfg.get("keys") or {}
        if not isinstance(raw_keys, dict):
            raise GovernanceError(f"[IOB-GOV-KEY] '{cfg_path}' keys field must be an object")
        for kname, entry in raw_keys.items():
            if isinstance(entry, str):
                spec_str, eid, eapp = entry, "", kname
            elif isinstance(entry, dict):
                spec_str = str(entry.get("public_key", "") or "")
                eid = str(entry.get("key_id", "") or "").strip()
                eapp = str(entry.get("approver", "") or kname).strip()
            else:
                raise GovernanceError(f"[IOB-GOV-KEY] invalid key entry '{kname}' in '{cfg_path}'")
            if not spec_str:
                continue
            try:
                pub, parsed_id = parse_public_key_spec(spec_str)
            except Ed25519Error as exc:
                raise GovernanceError(f"[IOB-GOV-KEY] '{cfg_path}' key '{kname}': {exc}") from exc
            if eapp:
                keys_by_approver[eapp] = pub
            eff_id = eid or parsed_id
            if eff_id:
                keys_by_id[eff_id] = pub
            if cfg.get("default_key_id") and eff_id == str(cfg.get("default_key_id")) and default_key is None:
                default_key = pub
        if keys_by_approver and not source:
            source = str(cfg_path)

    configured = bool(explicit_override is not None or keys_by_approver or keys_by_id or default_key is not None)
    return {
        "configured": configured,
        "require_signatures": require_sigs_cfg,
        "keys_by_approver": keys_by_approver,
        "keys_by_id": keys_by_id,
        "default_key": default_key,
        "explicit_override": explicit_override,
        "source": source,
    }


def _verify_approval_signatures(
    manifest_path: str,
    gov: GovernanceReport,
    *,
    cur_rev: int,
    cur_hash: str,
    matching_current_approvals: List[Dict[str, Any]],
    key_config_path: str = "",
    public_key_spec: str = "",
    require_signatures: bool = False,
) -> Dict[str, Any]:
    import base64 as _b64
    from rta.engine.budget.ed25519 import (
        Ed25519Error,
        encode_key_string,
        parse_public_key_spec,
        verify_signature,
    )

    key_info = _resolve_key_config(
        manifest_path,
        key_config_path=key_config_path,
        public_key_spec=public_key_spec,
    )
    must_sign = bool(require_signatures or key_info["require_signatures"])

    # Collect target approvals: all current-revision approvals, plus latest approval when approved.
    targets: List[Tuple[int, Dict[str, Any]]] = []
    seen_ids = set()
    for idx, app in enumerate(gov.approvals):
        app_ch = _norm_sha256(app.get("content_hash", ""))
        if (app_ch and app_ch == cur_hash) or (
            idx == len(gov.approvals) - 1 and (gov.approval_status or "") == "approved"
        ):
            if idx not in seen_ids:
                seen_ids.add(idx)
                targets.append((idx, app))

    if not key_info["configured"]:
        if must_sign:
            return {
                "status": "FAILED",
                "details": {"key_configured": False, "source": key_info["source"]},
                "findings": [
                    _finding_dict(
                        code="IOB-GOV-SIG",
                        file=manifest_path,
                        field="approvals.signature",
                        revision=cur_rev,
                        expected="configured Ed25519 public key",
                        actual="(missing key config)",
                        message=(
                            f"{manifest_path} rev {cur_rev}: signature enforcement requested but no Ed25519 "
                            f"public key is configured in .rta/governance_keys.json or --public-key"
                        ),
                    )
                ],
            }
        has_any_sig = any(isinstance(a.get("signature"), dict) and a.get("signature") for _, a in targets)
        return {
            "status": "UNVERIFIED_MISSING_KEY" if has_any_sig else "UNSIGNED_NO_KEY_CONFIGURED",
            "details": {
                "key_configured": False,
                "signed_approvals": sum(1 for _, a in targets if isinstance(a.get("signature"), dict)),
                "note": "No Ed25519 key configured; signature verification skipped cleanly.",
            },
            "findings": [],
        }

    findings: List[Dict[str, Any]] = []
    verified_count = 0
    for idx, app in targets:
        approver = str(app.get("approver", "") or "").strip()
        sig_obj = app.get("signature")
        trusted_pub: Optional[bytes] = key_info["explicit_override"]
        if trusted_pub is None:
            trusted_pub = key_info["keys_by_approver"].get(approver)
        if trusted_pub is None and isinstance(sig_obj, dict) and sig_obj.get("key_id"):
            trusted_pub = key_info["keys_by_id"].get(str(sig_obj["key_id"]).strip())
        if trusted_pub is None:
            trusted_pub = key_info["default_key"]

        if not isinstance(sig_obj, dict) or not sig_obj.get("sig"):
            if must_sign or trusted_pub is not None:
                findings.append(
                    _finding_dict(
                        code="IOB-GOV-SIG",
                        file=manifest_path,
                        field=f"approvals[{idx}].signature",
                        revision=int(app.get("revision", cur_rev) or cur_rev),
                        expected="valid Ed25519 signature",
                        actual="(unsigned)",
                        message=(
                            f"{manifest_path}: approvals[{idx}] by '{approver}' is missing an Ed25519 signature "
                            f"required by configured key ({key_info['source']})"
                        ),
                    )
                )
            continue

        alg = str(sig_obj.get("algorithm", "") or "").lower()
        if alg != "ed25519":
            findings.append(
                _finding_dict(
                    code="IOB-GOV-SIG",
                    file=manifest_path,
                    field=f"approvals[{idx}].signature.algorithm",
                    revision=int(app.get("revision", cur_rev) or cur_rev),
                    expected="ed25519",
                    actual=alg or "(missing)",
                    message=f"{manifest_path}: unsupported approval signature algorithm '{alg}'",
                )
            )
            continue

        if trusted_pub is None:
            if must_sign:
                findings.append(
                    _finding_dict(
                        code="IOB-GOV-SIG",
                        file=manifest_path,
                        field=f"approvals[{idx}].signature.key_id",
                        revision=int(app.get("revision", cur_rev) or cur_rev),
                        expected="configured public key for approver/key_id",
                        actual=str(sig_obj.get("key_id", "(none)")),
                        message=f"{manifest_path}: no trusted Ed25519 key found for approver '{approver}'",
                    )
                )
            continue

        sig_pub_str = str(sig_obj.get("public_key", "") or "").strip()
        if sig_pub_str:
            try:
                sig_pub, _ = parse_public_key_spec(sig_pub_str)
            except Ed25519Error as exc:
                findings.append(
                    _finding_dict(
                        code="IOB-GOV-SIG",
                        file=manifest_path,
                        field=f"approvals[{idx}].signature.public_key",
                        revision=int(app.get("revision", cur_rev) or cur_rev),
                        expected=encode_key_string(trusted_pub),
                        actual=sig_pub_str,
                        message=f"{manifest_path}: invalid signature public_key: {exc}",
                    )
                )
                continue
            if sig_pub != trusted_pub:
                findings.append(
                    _finding_dict(
                        code="IOB-GOV-SIG",
                        file=manifest_path,
                        field=f"approvals[{idx}].signature.public_key",
                        revision=int(app.get("revision", cur_rev) or cur_rev),
                        expected=encode_key_string(trusted_pub),
                        actual=encode_key_string(sig_pub),
                        message=(
                            f"{manifest_path}: approvals[{idx}] signature public_key does not match trusted "
                            f"repository key for '{approver}'"
                        ),
                    )
                )
                continue

        try:
            sig_bytes = _b64.b64decode(str(sig_obj["sig"]).strip(), validate=True)
        except Exception as exc:
            findings.append(
                _finding_dict(
                    code="IOB-GOV-SIG",
                    file=manifest_path,
                    field=f"approvals[{idx}].signature.sig",
                    revision=int(app.get("revision", cur_rev) or cur_rev),
                    expected="valid 64-byte base64 Ed25519 signature",
                    actual=str(sig_obj.get("sig", "")),
                    message=f"{manifest_path}: malformed base64 signature on approvals[{idx}]: {exc}",
                )
            )
            continue

        payload = build_approval_signing_payload(
            approver=approver,
            revision=int(app.get("revision", cur_rev) or cur_rev),
            approved_at=str(app.get("approved_at", "") or ""),
            proposal_hash=str(app.get("proposal_hash", "") or ""),
            content_hash=str(app.get("content_hash", "") or ""),
        )
        if not verify_signature(trusted_pub, payload, sig_bytes):
            findings.append(
                _finding_dict(
                    code="IOB-GOV-SIG",
                    file=manifest_path,
                    field=f"approvals[{idx}].signature",
                    revision=int(app.get("revision", cur_rev) or cur_rev),
                    expected="valid Ed25519 signature over proposal_hash & content_hash",
                    actual="verification_failed",
                    message=(
                        f"{manifest_path} rev {cur_rev}: Ed25519 signature verification failed on approvals[{idx}] "
                        f"(proposal_hash={app.get('proposal_hash')}, content_hash={app.get('content_hash')})"
                    ),
                )
            )
        else:
            verified_count += 1

    if findings:
        st = "FAILED"
    elif verified_count > 0:
        st = "VERIFIED"
    else:
        st = "UNSIGNED"
    return {
        "status": st,
        "details": {
            "key_configured": True,
            "source": key_info["source"],
            "verified_signatures": verified_count,
        },
        "findings": findings,
    }


def format_verify_governance_text(rep: Dict[str, Any]) -> str:
    """Format ``verify_budget_governance`` result as actionable human-readable text."""
    lines = [
        f"Ṛta CI Budget Governance Verification — {rep.get('status')}",
        f"  Manifest: {rep.get('manifest')} | Chip: {rep.get('chip') or '(unspecified)'}",
        f"  Owner: {rep.get('owner') or '(unassigned)'} | "
        f"Required Approvers: {', '.join(rep.get('required_approvers') or []) or '(none)'}",
        f"  Revision: {rep.get('revision', 0)} | "
        f"Approval Status: {str(rep.get('approval_status', '')).upper()} | "
        f"Integrity: {rep.get('integrity_status')}"
        + (f" | Signature: {rep.get('signature_status')}" if rep.get("signature_status") else ""),
        f"  Content Hash: {rep.get('content_hash') or rep.get('computed_content_hash') or '(none)'}",
    ]
    git_cmp = rep.get("git_comparison") or {}
    if git_cmp.get("enabled"):
        lines.append(
            f"  Git Base ({git_cmp.get('base_ref', '-')}): {git_cmp.get('status')}"
            + (f" — {git_cmp['reason']}" if git_cmp.get("reason") else "")
            + (
                f" (changed={git_cmp.get('changed')}, diffs={git_cmp.get('change_count', 0)})"
                if git_cmp.get("status") == "COMPARED"
                else ""
            )
        )
    if rep.get("status") == "SKIPPED_NON_GOVERNED":
        lines.append("  Note: Non-governed legacy manifest skipped cleanly (exit 0).")
    findings = rep.get("findings") or []
    if findings:
        lines.append("-" * 72)
        lines.append(f"Governance Violations ({len(findings)}):")
        for f in findings:
            lines.append(
                f"  [{f['code']}] file={f['file']} field={f['field']} rev={f['revision']} | "
                f"expected={f['expected_value']} | actual={f['actual_value']}"
            )
            lines.append(f"    {f['message']}")
    return "\n".join(lines)
