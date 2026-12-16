"""SARIF 2.1.0 formatter for ``rta budget --format sarif``."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from rules_registry import APP_VERSION
    from io_budget import compute_budget_finding_id
except ImportError:  # pragma: no cover
    from rta.engine.rules.rules_registry import APP_VERSION
    from rta.engine.budget.io_budget import compute_budget_finding_id


SARIF_SCHEMA = (
    "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/"
    "sarif-schema-2.1.0.json"
)


def _sarif_level(sev: str) -> str:
    s = str(sev or "").lower()
    if s in ("error", "fatal"):
        return "error"
    if s == "warning":
        return "warning"
    return "note"


def _budget_rule_short(code: str) -> str:
    if code.startswith("IOB-NET-"):
        return f"Netlist budget validation ({code})"
    if code.startswith("IOB-CMP-"):
        return f"Modeled manifest vs real RTL mismatch ({code})"
    if code.startswith("IOB-CDC-"):
        return f"Clock-domain & CDC budget validation ({code})"
    return f"Hierarchical I/O-budget check ({code})"


def _budget_fingerprint(finding: Any, manifest_uri: str) -> str:
    raw = "|".join([
        manifest_uri,
        str(getattr(finding, "code", "")),
        str(getattr(finding, "interface", "")),
        str(getattr(finding, "scenario", "")),
        str(getattr(finding, "port", "")),
        str(getattr(finding, "clock", "")),
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def build_budget_sarif_report(
    manifest: Any,
    report: Any,
    *,
    manifest_path: str = "",
    waiver_report: Any = None,
    gate_result: Optional[Dict[str, Any]] = None,
    sta_proposal: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Convert a ``BudgetValidationReport`` into a valid SARIF 2.1.0 dict."""
    manifest_uri = Path(manifest_path).as_posix() if manifest_path else "io_budget.json"
    seen_rules: Dict[str, Dict[str, Any]] = {}
    sarif_results: List[Dict[str, Any]] = []

    for f in getattr(report, "findings", []) or []:
        code = str(getattr(f, "code", "IOB-000") or "IOB-000")
        sev = str(getattr(f, "severity", "error") or "error")
        if getattr(f, "waived", False):
            sev = "note"
        if code not in seen_rules:
            short = _budget_rule_short(code)
            seen_rules[code] = {
                "id": code,
                "name": code,
                "shortDescription": {"text": short},
                "defaultConfiguration": {"level": _sarif_level(sev)},
            }

        fid = compute_budget_finding_id(f)
        props: Dict[str, Any] = {
            "interface": getattr(f, "interface", ""),
            "scenario": getattr(f, "scenario", ""),
            "mode": getattr(f, "mode", ""),
            "check": getattr(f, "check", ""),
            "port": getattr(f, "port", ""),
            "clock": getattr(f, "clock", ""),
            "expected": getattr(f, "expected_value", ""),
            "actual": getattr(f, "actual_value", ""),
            "delta": getattr(f, "delta", ""),
        }
        if getattr(f, "waived", False):
            props["waived"] = True
            props["waiver_reason"] = getattr(f, "waiver_reason", "")

        sarif_results.append(
            {
                "ruleId": code,
                "level": _sarif_level(sev),
                "message": {"text": str(getattr(f, "message", ""))},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": manifest_uri},
                        }
                    }
                ],
                "fingerprints": {"rta/budgetFindingId/v1": fid},
                "partialFingerprints": {"rta/budgetFindingId/v1": fid},
                "properties": props,
            }
        )

    run_props: Dict[str, Any] = {
        "chip": getattr(manifest, "chip", "") or "",
        "passed": bool(getattr(report, "passed", False)),
        "summary": {
            "total_checks": getattr(report, "total_checks", 0),
            "passed_checks": getattr(report, "passed_checks", 0),
            "failed_checks": getattr(report, "failed_checks", 0),
            "violations": len(getattr(report, "findings", []) or []),
        },
        "disclaimer": (
            "Budget/CDC/netlist PASS validates contract closure, structural connectivity, "
            "and crossing classification only; full STA signoff and formal CDC signoff remain required."
        ),
    }
    if getattr(report, "netlist_report", None) is not None:
        nr = report.netlist_report
        run_props["netlist_validation"] = {
            "top_module": nr.top_module,
            "validation_source": getattr(nr, "validation_source", "manifest_only"),
            "passed": nr.passed,
            "rtl_files_count": len(getattr(nr, "rtl_files", []) or []),
            "checks": len(nr.checks),
        }
    if getattr(report, "cdc_report", None) is not None:
        cr = report.cdc_report
        run_props["cdc_validation"] = {
            "passed": cr.passed,
            "strict_mode": cr.strict_mode,
            "clocks": len(cr.clocks_discovered),
            "interface_checks": len(cr.interface_checks),
            "violations": len(cr.findings),
        }
    if waiver_report is not None:
        run_props["waivers"] = waiver_report.to_dict()
    if gate_result is not None:
        run_props["gate"] = gate_result
    if sta_proposal is not None:
        run_props["sta_feedback"] = {
            "approval_status": sta_proposal.get("approval_status", "proposed"),
            "summary": sta_proposal.get("summary", {}),
        }

    return {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "Rta",
                        "semanticVersion": APP_VERSION,
                        "rules": [seen_rules[k] for k in sorted(seen_rules)],
                    }
                },
                "results": sarif_results,
                "properties": run_props,
            }
        ],
    }
