"""Deterministic STA-feedback-driven I/O-budget analysis and revision proposals.

Closed-loop workflow:
  1. Load & strictly validate STA timing feedback JSON (``load_sta_feedback``).
  2. Match feedback records against a validated ``BudgetManifest`` + block SDCs
     (``analyze_sta_feedback``), computing budget utilization, remaining margin,
     worst path, and proposing revised delays only when needed while preserving
     configured setup/hold margins.
  3. Never silently overwrite approved budget manifests: write a separate
     proposal document with ``approval_status = "proposed"``.
  4. Apply revisions only via explicit ``approve_proposal`` (requiring explicit
     confirmation) or record rejection via ``reject_proposal``.
"""

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from io_budget import (
    BudgetManifest,
    BudgetManifestError,
    BudgetValidationReport,
    _ports_match,
    load_budget_manifest,
    serialize_budget_manifest_dict,
    validate_io_budgets,
)
from rta.engine.budget.governance import (
    GovernanceError,
    _parse_manifest_raw,
    compute_budget_content_hash,
    compute_history_entry_hash,
    compute_manifest_diff,
    compute_proposal_hash,
    utc_now_iso,
    verify_manifest_governance,
)


class StaFeedbackError(ValueError):
    """Raised when STA feedback or proposal JSON is unreadable or invalid."""


@dataclass(frozen=True)
class StaFeedbackRecord:
    chip: str
    scenario: str
    mode: str
    corner: str
    check_type: str       # "setup" | "hold"
    interface: str
    driver_block: str
    receiver_block: str
    clock: str
    port: str
    direction: str        # "input" | "output"
    arrival_ns: float
    required_ns: float
    slack_ns: float
    worst_path: str
    source_report: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chip": self.chip,
            "scenario": self.scenario,
            "mode": self.mode,
            "corner": self.corner,
            "check_type": self.check_type,
            "interface": self.interface,
            "driver_block": self.driver_block,
            "receiver_block": self.receiver_block,
            "clock": self.clock,
            "port": self.port,
            "direction": self.direction,
            "arrival_ns": self.arrival_ns,
            "required_ns": self.required_ns,
            "slack_ns": self.slack_ns,
            "worst_path": self.worst_path,
            "source_report": self.source_report,
        }


def _is_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _req_str(obj: dict, key: str, ctx: str, fallback: str = "") -> str:
    if key not in obj or obj[key] is None:
        if fallback:
            return fallback
        raise StaFeedbackError(f"{ctx} missing required field '{key}'")
    val = obj[key]
    if not isinstance(val, str) or not val.strip():
        raise StaFeedbackError(f"{ctx}.{key} must be a non-empty string")
    return val.strip()


def _req_num(obj: dict, key: str, ctx: str) -> float:
    if key not in obj:
        raise StaFeedbackError(f"{ctx} missing required field '{key}'")
    val = obj[key]
    if not _is_num(val):
        raise StaFeedbackError(f"{ctx}.{key} must be a number, got {type(val).__name__}")
    return float(val)


def validate_sta_feedback_data(data: Any) -> List[StaFeedbackRecord]:
    """Validate parsed STA feedback JSON into ``StaFeedbackRecord`` items."""
    top_chip = ""
    if isinstance(data, dict):
        if "chip" in data and data["chip"] is not None:
            if not isinstance(data["chip"], str) or not data["chip"].strip():
                raise StaFeedbackError("top-level 'chip' must be a non-empty string")
            top_chip = data["chip"].strip()
        if "records" in data:
            raw_list = data["records"]
        elif "feedback" in data:
            raw_list = data["feedback"]
        else:
            raise StaFeedbackError("STA feedback object must contain 'records' or 'feedback' list")
    elif isinstance(data, list):
        raw_list = data
    else:
        raise StaFeedbackError("STA feedback document must be a JSON object or list")

    if not isinstance(raw_list, list):
        raise StaFeedbackError("STA feedback records must be a list")

    records: List[StaFeedbackRecord] = []
    for idx, item in enumerate(raw_list):
        ctx = f"records[{idx}]"
        if not isinstance(item, dict):
            raise StaFeedbackError(f"{ctx} must be an object")

        chip = _req_str(item, "chip", ctx, fallback=top_chip)
        scenario = _req_str(item, "scenario", ctx)
        mode = _req_str(item, "mode", ctx)
        corner = _req_str(item, "corner", ctx)
        check_type = _req_str(item, "check_type", ctx).lower()
        if check_type not in ("setup", "hold"):
            raise StaFeedbackError(f"{ctx}.check_type must be 'setup' or 'hold', got {check_type!r}")

        interface = _req_str(item, "interface", ctx)
        driver_block = _req_str(item, "driver_block", ctx)
        receiver_block = _req_str(item, "receiver_block", ctx)
        clock = _req_str(item, "clock", ctx)
        port = _req_str(item, "port", ctx)
        direction = _req_str(item, "direction", ctx).lower()
        if direction not in ("input", "output"):
            raise StaFeedbackError(f"{ctx}.direction must be 'input' or 'output', got {direction!r}")

        arrival_ns = _req_num(item, "arrival_ns", ctx)
        required_ns = _req_num(item, "required_ns", ctx)
        slack_ns = _req_num(item, "slack_ns", ctx)
        worst_path = _req_str(item, "worst_path", ctx)
        source_report = _req_str(item, "source_report", ctx)

        records.append(
            StaFeedbackRecord(
                chip=chip,
                scenario=scenario,
                mode=mode,
                corner=corner,
                check_type=check_type,
                interface=interface,
                driver_block=driver_block,
                receiver_block=receiver_block,
                clock=clock,
                port=port,
                direction=direction,
                arrival_ns=arrival_ns,
                required_ns=required_ns,
                slack_ns=slack_ns,
                worst_path=worst_path,
                source_report=source_report,
            )
        )
    return records


def load_sta_feedback(path: str) -> List[StaFeedbackRecord]:
    """Read and strictly validate STA feedback JSON from ``path``."""
    try:
        raw = Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise StaFeedbackError(f"cannot read STA feedback '{path}': {exc}") from exc
    except UnicodeDecodeError as exc:
        raise StaFeedbackError(f"STA feedback '{path}' is not valid UTF-8: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise StaFeedbackError(f"malformed JSON in STA feedback '{path}': {exc}") from exc
    try:
        return validate_sta_feedback_data(data)
    except StaFeedbackError as exc:
        raise StaFeedbackError(
            f"[IOB-STA-SCHEMA] in '{path}': {exc} "
            f"— verify STA feedback records include chip, scenario, check_type, interface, "
            f"driver_block, receiver_block, clock, port, direction, arrival_ns, required_ns, slack_ns"
        ) from exc


def _check_record_conflicts(
    rec: StaFeedbackRecord,
    manifest: BudgetManifest,
    iface_name: str,
    drv_block: str,
    rcv_block: str,
    sc_mode: str,
    sc_corner: str,
    sc_check: str,
    sc_clock: str,
    drv_port: str,
    rcv_port: str,
) -> Optional[str]:
    if manifest.chip and rec.chip != manifest.chip:
        return f"chip mismatch: manifest='{manifest.chip}', feedback='{rec.chip}'"
    if rec.mode != sc_mode:
        return f"mode mismatch: contract='{sc_mode}', feedback='{rec.mode}'"
    if sc_corner and rec.corner != sc_corner:
        return f"corner mismatch: contract='{sc_corner}', feedback='{rec.corner}'"
    if rec.check_type != sc_check:
        return f"check_type mismatch: contract='{sc_check}', feedback='{rec.check_type}'"
    if rec.driver_block != drv_block:
        return f"driver_block mismatch: contract='{drv_block}', feedback='{rec.driver_block}'"
    if rec.receiver_block != rcv_block:
        return f"receiver_block mismatch: contract='{rcv_block}', feedback='{rec.receiver_block}'"
    if rec.clock != sc_clock:
        return f"clock mismatch: contract='{sc_clock}', feedback='{rec.clock}'"
    if rec.direction == "output" and not _ports_match(drv_port, rec.port):
        return f"output port mismatch on {iface_name}: contract='{drv_port}', feedback='{rec.port}'"
    if rec.direction == "input" and not _ports_match(rcv_port, rec.port):
        return f"input port mismatch on {iface_name}: contract='{rcv_port}', feedback='{rec.port}'"
    return None


def analyze_sta_feedback(
    manifest: BudgetManifest,
    records: Sequence[StaFeedbackRecord],
    *,
    budget_report: Optional[BudgetValidationReport] = None,
    manifest_path: str = "",
    feedback_path: str = "",
) -> Dict[str, Any]:
    """Match STA feedback to budget contracts and produce a non-destructive proposal."""
    if budget_report is None:
        budget_report = validate_io_budgets(manifest)

    # Index feedback by (interface, scenario)
    by_pair: Dict[Tuple[str, str], List[StaFeedbackRecord]] = {}
    known_pairs = {
        (iface.name, sc.scenario)
        for iface in manifest.interfaces
        for sc in iface.scenarios
    }
    unmatched_feedback: List[Dict[str, Any]] = []
    for rec in records:
        key = (rec.interface, rec.scenario)
        if key not in known_pairs:
            unmatched_feedback.append(rec.to_dict())
        else:
            by_pair.setdefault(key, []).append(rec)

    res_by_pair = {(r.interface, r.scenario): r for r in budget_report.results}

    proposals: List[Dict[str, Any]] = []
    # Map (interface, scenario) -> (proposed_drv_delay, proposed_rcv_delay)
    proposed_overrides: Dict[Tuple[str, str], Tuple[float, float]] = {}

    matched_count = 0
    missing_count = 0
    conflict_count = 0
    revisions_proposed = 0

    for iface in manifest.interfaces:
        for sc in iface.scenarios:
            clk = sc.clock or iface.clock
            period = sc.period_ns if sc.period_ns is not None else iface.period_ns
            corner = sc.corner or ""
            res = res_by_pair.get((iface.name, sc.scenario))
            budget_slack = res.slack_ns if res is not None else (
                (period - (sc.driver_delay_ns + sc.interconnect_delay_ns + sc.receiver_delay_ns + sc.margin_ns))
                if sc.check == "setup"
                else ((sc.driver_delay_ns + sc.interconnect_delay_ns + sc.receiver_delay_ns) - sc.margin_ns)
            )
            used_ns = res.used_ns if res is not None else (
                (sc.driver_delay_ns + sc.interconnect_delay_ns + sc.receiver_delay_ns + sc.margin_ns)
                if sc.check == "setup"
                else (sc.driver_delay_ns + sc.interconnect_delay_ns + sc.receiver_delay_ns)
            )

            current_budget = {
                "driver_delay_ns": sc.driver_delay_ns,
                "receiver_delay_ns": sc.receiver_delay_ns,
                "interconnect_delay_ns": sc.interconnect_delay_ns,
                "margin_ns": sc.margin_ns,
            }

            recs = by_pair.get((iface.name, sc.scenario), [])
            if not recs:
                missing_count += 1
                util_pct = (
                    round((used_ns / period) * 100.0, 2)
                    if sc.check == "setup"
                    else round((sc.margin_ns / max(used_ns, 1e-9)) * 100.0, 2)
                )
                proposals.append({
                    "interface": iface.name,
                    "scenario": sc.scenario,
                    "mode": sc.mode,
                    "corner": corner,
                    "check": sc.check,
                    "clock": clk,
                    "period_ns": period,
                    "driver_block": iface.driver_block,
                    "receiver_block": iface.receiver_block,
                    "driver_port": sc.driver_port,
                    "receiver_port": sc.receiver_port,
                    "feedback_status": "missing_feedback",
                    "current_budget": current_budget,
                    "sta_actual": None,
                    "utilization_pct": util_pct,
                    "remaining_margin_ns": round(sc.margin_ns, 6),
                    "worst_path": "",
                    "proposed_budget": dict(current_budget),
                    "revision_needed": False,
                    "change_reason": "No STA feedback record provided for this interface/scenario",
                    "slack_before_ns": round(budget_slack, 6),
                    "slack_after_ns": round(budget_slack, 6),
                    "trend": "missing",
                    "approval_status": "proposed",
                })
                continue

            # Validate consistency of matched records
            conflict_reasons: List[str] = []
            by_dir: Dict[str, List[StaFeedbackRecord]] = {"output": [], "input": []}
            for r in recs:
                msg = _check_record_conflicts(
                    r, manifest, iface.name, iface.driver_block, iface.receiver_block,
                    sc.mode, corner, sc.check, clk, sc.driver_port, sc.receiver_port,
                )
                if msg:
                    conflict_reasons.append(msg)
                else:
                    by_dir[r.direction].append(r)

            for dname in ("output", "input"):
                if len(by_dir[dname]) > 1:
                    vals = {(x.port, x.arrival_ns, x.required_ns, x.slack_ns) for x in by_dir[dname]}
                    if len(vals) > 1:
                        conflict_reasons.append(
                            f"multiple conflicting {dname} feedback records for {iface.name}/{sc.scenario}"
                        )

            if conflict_reasons:
                conflict_count += 1
                worst_rec = min(recs, key=lambda x: x.slack_ns)
                proposals.append({
                    "interface": iface.name,
                    "scenario": sc.scenario,
                    "mode": sc.mode,
                    "corner": corner,
                    "check": sc.check,
                    "clock": clk,
                    "period_ns": period,
                    "driver_block": iface.driver_block,
                    "receiver_block": iface.receiver_block,
                    "driver_port": sc.driver_port,
                    "receiver_port": sc.receiver_port,
                    "feedback_status": "conflict",
                    "current_budget": current_budget,
                    "sta_actual": {
                        "worst_slack_ns": worst_rec.slack_ns,
                        "source_reports": sorted({r.source_report for r in recs}),
                    },
                    "utilization_pct": 0.0,
                    "remaining_margin_ns": round(sc.margin_ns + worst_rec.slack_ns, 6),
                    "worst_path": worst_rec.worst_path,
                    "proposed_budget": dict(current_budget),
                    "revision_needed": False,
                    "change_reason": "STA feedback conflict: " + "; ".join(conflict_reasons),
                    "slack_before_ns": round(worst_rec.slack_ns, 6),
                    "slack_after_ns": round(worst_rec.slack_ns, 6),
                    "trend": "conflict",
                    "approval_status": "proposed",
                })
                continue

            matched_count += 1
            drv_rec = by_dir["output"][0] if by_dir["output"] else None
            rcv_rec = by_dir["input"][0] if by_dir["input"] else None
            valid_recs = [r for r in (drv_rec, rcv_rec) if r is not None]
            worst_rec = min(valid_recs, key=lambda x: x.slack_ns)
            sta_slack = worst_rec.slack_ns
            remaining_margin = round(sc.margin_ns + sta_slack, 6)

            if sc.check == "setup":
                effective_used = used_ns - sta_slack
                utilization_pct = round((effective_used / period) * 100.0, 2)
            else:
                effective_used = max(used_ns + sta_slack, 0.0)
                utilization_pct = round((sc.margin_ns / max(effective_used, 1e-9)) * 100.0, 2)

            if sta_slack > budget_slack + 1e-6:
                trend = "improved"
            elif sta_slack < budget_slack - 1e-6:
                trend = "degraded"
            else:
                trend = "on_target"

            prop_drv = sc.driver_delay_ns
            prop_rcv = sc.receiver_delay_ns
            revision_needed = False
            slack_after = sta_slack

            if sta_slack < -1e-6:
                # STA violation: propose revised delays preserving sc.margin_ns
                revision_needed = True
                if sc.check == "setup":
                    drv_need = max(0.0, -drv_rec.slack_ns) if drv_rec is not None else 0.0
                    rcv_need = max(0.0, -rcv_rec.slack_ns) if rcv_rec is not None else 0.0
                    drv_spare = max(0.0, drv_rec.slack_ns) if drv_rec is not None else 0.0
                    rcv_spare = max(0.0, rcv_rec.slack_ns) if rcv_rec is not None else 0.0

                    if drv_need > 0.0 and rcv_need == 0.0:
                        # Driver needs more budget; reclaim from receiver spare if available
                        shift = min(drv_need, rcv_spare)
                        prop_drv = round(sc.driver_delay_ns + drv_need, 6)
                        prop_rcv = round(max(0.0, sc.receiver_delay_ns - shift), 6)
                    elif rcv_need > 0.0 and drv_need == 0.0:
                        shift = min(rcv_need, drv_spare)
                        prop_rcv = round(sc.receiver_delay_ns + rcv_need, 6)
                        prop_drv = round(max(0.0, sc.driver_delay_ns - shift), 6)
                    else:
                        prop_drv = round(sc.driver_delay_ns + drv_need, 6)
                        prop_rcv = round(sc.receiver_delay_ns + rcv_need, 6)

                    new_used = prop_drv + sc.interconnect_delay_ns + prop_rcv + sc.margin_ns
                    slack_after = round(period - new_used, 6)
                    change_reason = (
                        f"STA setup slack degraded ({sta_slack:+.3f}ns); revised driver/receiver "
                        f"budgets to recover timing while preserving {sc.margin_ns:g}ns setup margin"
                    )
                else:
                    # Hold violation: increase min delays to recover hold slack while preserving hold_margin_ns
                    hold_deficit = -sta_slack
                    if drv_rec is not None and rcv_rec is not None:
                        drv_def = max(0.0, -drv_rec.slack_ns)
                        rcv_def = max(0.0, -rcv_rec.slack_ns)
                        if drv_def > 0.0 or rcv_def > 0.0:
                            prop_drv = round(sc.driver_delay_ns + drv_def, 6)
                            prop_rcv = round(sc.receiver_delay_ns + rcv_def, 6)
                        else:
                            prop_drv = round(sc.driver_delay_ns + hold_deficit, 6)
                    elif drv_rec is not None:
                        prop_drv = round(sc.driver_delay_ns + hold_deficit, 6)
                    else:
                        prop_rcv = round(sc.receiver_delay_ns + hold_deficit, 6)
                    new_hold_used = prop_drv + sc.interconnect_delay_ns + prop_rcv
                    slack_after = round(new_hold_used - sc.margin_ns, 6)
                    change_reason = (
                        f"STA hold slack degraded ({sta_slack:+.3f}ns); increased min delay "
                        f"budget to restore >= {sc.margin_ns:g}ns hold margin"
                    )
            else:
                if trend == "improved":
                    change_reason = (
                        f"STA slack improved ({sta_slack:+.3f}ns vs budget {budget_slack:+.3f}ns) "
                        f"with {sc.margin_ns:g}ns margin intact; no revision needed"
                    )
                else:
                    change_reason = (
                        f"STA slack closes ({sta_slack:+.3f}ns) with {sc.margin_ns:g}ns "
                        f"margin preserved; no revision needed"
                    )

            if revision_needed:
                revisions_proposed += 1
                proposed_overrides[(iface.name, sc.scenario)] = (prop_drv, prop_rcv)

            sta_actual = {
                "driver_arrival_ns": drv_rec.arrival_ns if drv_rec else None,
                "driver_required_ns": drv_rec.required_ns if drv_rec else None,
                "driver_slack_ns": drv_rec.slack_ns if drv_rec else None,
                "receiver_arrival_ns": rcv_rec.arrival_ns if rcv_rec else None,
                "receiver_required_ns": rcv_rec.required_ns if rcv_rec else None,
                "receiver_slack_ns": rcv_rec.slack_ns if rcv_rec else None,
                "worst_slack_ns": sta_slack,
                "source_reports": sorted({r.source_report for r in valid_recs}),
            }

            proposals.append({
                "interface": iface.name,
                "scenario": sc.scenario,
                "mode": sc.mode,
                "corner": corner,
                "check": sc.check,
                "clock": clk,
                "period_ns": period,
                "driver_block": iface.driver_block,
                "receiver_block": iface.receiver_block,
                "driver_port": sc.driver_port,
                "receiver_port": sc.receiver_port,
                "feedback_status": "matched",
                "current_budget": current_budget,
                "sta_actual": sta_actual,
                "utilization_pct": utilization_pct,
                "remaining_margin_ns": remaining_margin,
                "worst_path": worst_rec.worst_path,
                "proposed_budget": {
                    "driver_delay_ns": prop_drv,
                    "receiver_delay_ns": prop_rcv,
                    "interconnect_delay_ns": sc.interconnect_delay_ns,
                    "margin_ns": sc.margin_ns,
                },
                "revision_needed": revision_needed,
                "change_reason": change_reason,
                "slack_before_ns": round(sta_slack, 6),
                "slack_after_ns": round(slack_after, 6),
                "trend": trend,
                "approval_status": "proposed",
            })

    proposed_manifest = _build_proposed_manifest_dict(manifest, proposed_overrides)
    source_raw: Optional[Dict[str, Any]] = None
    if manifest_path and Path(manifest_path).is_file():
        try:
            source_raw = _parse_manifest_raw(manifest_path)
        except GovernanceError:
            source_raw = None
    if source_raw is None:
        source_raw = serialize_budget_manifest_dict(manifest)
    source_content_hash = getattr(manifest, "content_hash", "") or compute_budget_content_hash(source_raw)
    source_revision = int(getattr(manifest, "revision", 0) or 0)

    out_doc = {
        "schema_version": 1,
        "chip": manifest.chip,
        "source_manifest": manifest_path,
        "source_content_hash": source_content_hash,
        "source_revision": source_revision,
        "feedback_source": feedback_path,
        "approval_status": "proposed",
        "approved_by": "",
        "approved_at": "",
        "rejected_by": "",
        "rejected_at": "",
        "decision_reason": "",
        "summary": {
            "total_pairs": len(proposals),
            "matched": matched_count,
            "missing_feedback": missing_count,
            "conflicts": conflict_count,
            "revisions_proposed": revisions_proposed,
            "unmatched_feedback": len(unmatched_feedback),
        },
        "proposals": proposals,
        "unmatched_feedback": unmatched_feedback,
        "proposed_manifest": proposed_manifest,
    }
    out_doc["proposal_hash"] = compute_proposal_hash(out_doc)
    return out_doc


def _build_proposed_manifest_dict(
    manifest: BudgetManifest,
    overrides: Dict[Tuple[str, str], Tuple[float, float]],
) -> Dict[str, Any]:
    return serialize_budget_manifest_dict(manifest, delay_overrides=overrides)


def load_proposal(path: str) -> Dict[str, Any]:
    """Read and validate a proposal JSON document generated by ``update-from-sta``."""
    try:
        raw = Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise StaFeedbackError(f"cannot read proposal '{path}': {exc}") from exc
    except UnicodeDecodeError as exc:
        raise StaFeedbackError(f"proposal '{path}' is not valid UTF-8: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise StaFeedbackError(f"malformed proposal JSON '{path}': {exc}") from exc
    if (
        not isinstance(data, dict)
        or data.get("schema_version") != 1
        or not isinstance(data.get("proposals"), list)
        or not isinstance(data.get("proposed_manifest"), dict)
    ):
        raise StaFeedbackError(f"invalid proposal schema in '{path}'")
    return data


def approve_proposal(
    proposal: Dict[str, Any],
    *,
    confirm: bool = False,
    approver: str = "",
    reason: str = "",
    target_manifest_path: str = "",
    proposal_path: str = "",
    timestamp: str = "",
    signing_key: str = "",
    key_id: str = "",
) -> Dict[str, Any]:
    """Apply an approved proposal to ``target_manifest_path`` ONLY when ``confirm=True``."""
    if not confirm:
        raise StaFeedbackError(
            "explicit confirmation required: pass confirm=True (--confirm) to apply approved budget revisions"
        )
    if proposal.get("approval_status") == "approved":
        raise StaFeedbackError(
            "[IOB-GOV-DOUBLE-APPROVAL] cannot approve a proposal that has already been approved"
        )
    if proposal.get("approval_status") == "rejected":
        raise StaFeedbackError("cannot approve a proposal that has already been rejected")
    if proposal.get("summary", {}).get("conflicts", 0) > 0:
        raise StaFeedbackError(
            "cannot approve a proposal containing unresolved STA feedback conflicts"
        )

    recorded_prop_hash = str(proposal.get("proposal_hash", "") or "").strip()
    if recorded_prop_hash:
        expected_prop_hash = compute_proposal_hash(proposal)
        if recorded_prop_hash != expected_prop_hash:
            raise StaFeedbackError(
                f"[IOB-GOV-TAMPER] proposal content has been modified since generation "
                f"(expected {recorded_prop_hash}, got {expected_prop_hash}) "
                f"— regenerate proposal with 'rta budget update-from-sta'"
            )
    elif proposal.get("source_content_hash"):
        raise StaFeedbackError(
            "[IOB-GOV-TAMPER] proposal is missing required 'proposal_hash' "
            "— regenerate proposal with 'rta budget update-from-sta'"
        )

    dest_manifest = target_manifest_path or proposal.get("source_manifest", "")
    if not dest_manifest:
        raise StaFeedbackError("no target manifest path specified for proposal approval")

    src_manifest_path = str(proposal.get("source_manifest", "") or "")
    ref_path = ""
    if dest_manifest and Path(dest_manifest).is_file():
        ref_path = dest_manifest
    elif src_manifest_path and Path(src_manifest_path).is_file():
        ref_path = src_manifest_path

    if ref_path:
        try:
            base_raw = _parse_manifest_raw(ref_path)
        except GovernanceError as exc:
            raise StaFeedbackError(str(exc)) from exc
        gov_check = verify_manifest_governance(base_raw)
        if not gov_check.integrity_valid:
            raise StaFeedbackError(
                f"[IOB-GOV-001] target manifest '{ref_path}' failed integrity verification: "
                f"{gov_check.findings[0].message}"
            )
        current_base_hash = gov_check.content_hash or gov_check.computed_content_hash
        src_hash = str(proposal.get("source_content_hash", "") or "").strip()
        if src_hash and current_base_hash != src_hash:
            raise StaFeedbackError(
                f"[IOB-GOV-STALE] proposal is stale: budget manifest '{ref_path}' has changed "
                f"since proposal was generated (expected {src_hash}, got {current_base_hash}) "
                f"— regenerate proposal with 'rta budget update-from-sta'"
            )
    else:
        base_raw = json.loads(json.dumps(proposal["proposed_manifest"]))
        gov_check = verify_manifest_governance(base_raw)
        current_base_hash = str(proposal.get("source_content_hash", "") or gov_check.computed_content_hash)

    req_approvers = list(gov_check.required_approvers)
    clean_approver = (approver or "").strip()
    if req_approvers:
        if not clean_approver:
            raise StaFeedbackError(
                f"[IOB-GOV-APPROVER] approval requires --approver matching one of "
                f"required_approvers: {', '.join(req_approvers)}"
            )
        if clean_approver not in req_approvers:
            raise StaFeedbackError(
                f"[IOB-GOV-APPROVER] approver '{clean_approver}' is not authorized "
                f"(required_approvers: {', '.join(req_approvers)})"
            )
    final_approver = clean_approver or "engineer"

    ts = utc_now_iso(timestamp)
    new_rev = int(gov_check.revision) + 1
    rev_reasons = [
        p["change_reason"]
        for p in proposal.get("proposals", [])
        if p.get("revision_needed") and p.get("change_reason")
    ]
    final_reason = (
        reason
        or proposal.get("decision_reason")
        or (rev_reasons[0] if rev_reasons else "")
        or "Approved STA feedback budget proposal"
    ).strip()

    approved_manifest = json.loads(json.dumps(proposal["proposed_manifest"]))
    if gov_check.owner:
        approved_manifest["owner"] = gov_check.owner
    if req_approvers:
        approved_manifest["required_approvers"] = req_approvers
    approved_manifest["revision"] = new_rev
    approved_manifest["approval_status"] = "approved"
    approved_manifest["approved_by"] = final_approver
    approved_manifest["approved_at"] = ts
    approved_manifest["change_reason"] = final_reason

    new_content_hash = compute_budget_content_hash(approved_manifest)
    prop_hash = recorded_prop_hash or compute_proposal_hash(proposal)
    diff_items = compute_manifest_diff(base_raw, approved_manifest)

    rev_entry: Dict[str, Any] = {
        "revision": new_rev,
        "timestamp": ts,
        "author": final_approver,
        "action": "approved",
        "change_reason": final_reason,
        "approval_status": "approved",
        "previous_content_hash": current_base_hash,
        "content_hash": new_content_hash,
        "proposal_hash": prop_hash,
        "changes": diff_items,
    }
    rev_entry["entry_hash"] = compute_history_entry_hash(rev_entry)

    app_entry: Dict[str, Any] = {
        "revision": new_rev,
        "approver": final_approver,
        "approved_at": ts,
        "proposal_hash": prop_hash,
        "content_hash": new_content_hash,
        "reason": final_reason,
        "proposal_file": proposal_path,
    }
    if signing_key:
        from rta.engine.budget.governance import sign_approval_entry
        try:
            app_entry["signature"] = sign_approval_entry(
                app_entry,
                signing_key_path=signing_key,
                key_id=key_id,
            )
        except GovernanceError as exc:
            raise StaFeedbackError(str(exc)) from exc

    approved_manifest["approvals"] = list(gov_check.approvals) + [app_entry]
    approved_manifest["revision_history"] = list(gov_check.revision_history) + [rev_entry]
    approved_manifest["content_hash"] = new_content_hash

    updated = json.loads(json.dumps(proposal))
    updated["approval_status"] = "approved"
    updated["approved_by"] = final_approver
    updated["approved_at"] = ts
    updated["proposal_hash"] = prop_hash
    updated["approved_content_hash"] = new_content_hash
    updated["approved_revision"] = new_rev
    if "signature" in app_entry:
        updated["signature"] = app_entry["signature"]
    updated["proposed_manifest"] = approved_manifest
    if reason:
        updated["decision_reason"] = reason
    for item in updated["proposals"]:
        item["approval_status"] = "approved"

    try:
        Path(dest_manifest).write_text(
            json.dumps(approved_manifest, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        raise StaFeedbackError(f"cannot write approved manifest '{dest_manifest}': {exc}") from exc

    if proposal_path:
        try:
            Path(proposal_path).write_text(json.dumps(updated, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            raise StaFeedbackError(f"cannot update proposal '{proposal_path}': {exc}") from exc

    return updated


def reject_proposal(
    proposal: Dict[str, Any],
    *,
    reason: str,
    reviewer: str = "",
    proposal_path: str = "",
    timestamp: str = "",
) -> Dict[str, Any]:
    """Record rejection reason on ``proposal`` while leaving the original budget untouched."""
    if not isinstance(reason, str) or not reason.strip():
        raise StaFeedbackError("rejection requires a non-empty reason")
    if proposal.get("approval_status") == "approved":
        raise StaFeedbackError("cannot reject a proposal that has already been approved")

    ts = utc_now_iso(timestamp)
    prop_hash = str(proposal.get("proposal_hash", "") or "") or compute_proposal_hash(proposal)

    updated = json.loads(json.dumps(proposal))
    updated["approval_status"] = "rejected"
    updated["rejected_by"] = reviewer or "engineer"
    updated["rejected_at"] = ts
    updated["proposal_hash"] = prop_hash
    updated["decision_reason"] = reason.strip()
    for item in updated["proposals"]:
        item["approval_status"] = "rejected"

    if proposal_path:
        try:
            Path(proposal_path).write_text(json.dumps(updated, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            raise StaFeedbackError(f"cannot write rejected proposal '{proposal_path}': {exc}") from exc

    return updated


def format_proposal_text(proposal: Dict[str, Any]) -> str:
    """Render a concise human-readable summary of a budget proposal."""
    s = proposal.get("summary", {})
    lines = [
        f"Ṛta STA Feedback Proposal — status={str(proposal.get('approval_status', 'proposed')).upper()}",
        f"  Pairs: {s.get('total_pairs', 0)} | Matched: {s.get('matched', 0)} | "
        f"Missing: {s.get('missing_feedback', 0)} | Conflicts: {s.get('conflicts', 0)} | "
        f"Revisions proposed: {s.get('revisions_proposed', 0)}",
        "-" * 72,
    ]
    for p in proposal.get("proposals", []):
        cur = p["current_budget"]
        prop = p["proposed_budget"]
        rev_tag = "REVISE" if p.get("revision_needed") else p.get("feedback_status", "").upper()
        lines.append(
            f"  [{rev_tag}] {p['interface']} ({p['scenario']} / {p['check']}): "
            f"util={p['utilization_pct']:.1f}% rem_margin={p['remaining_margin_ns']:+.3f}ns | "
            f"cur=({cur['driver_delay_ns']:g}/{cur['receiver_delay_ns']:g}) -> "
            f"prop=({prop['driver_delay_ns']:g}/{prop['receiver_delay_ns']:g}) | "
            f"slack {p['slack_before_ns']:+.3f}ns -> {p['slack_after_ns']:+.3f}ns"
        )
        if p.get("worst_path"):
            lines.append(f"         worst_path: {p['worst_path']}")
        lines.append(f"         reason: {p['change_reason']}")
    if proposal.get("decision_reason"):
        lines.append("-" * 72)
        lines.append(f"  Decision reason: {proposal['decision_reason']}")
    return "\n".join(lines)
