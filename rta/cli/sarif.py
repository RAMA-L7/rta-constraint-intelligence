"""SARIF 2.1.0 formatter for ``rta check --format sarif``."""

from pathlib import Path
from typing import Any, Dict, List, Optional

from rules_registry import APP_VERSION, get_rule
from waivers import WaiverReport, compute_finding_id

SARIF_SCHEMA = (
    "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/master/"
    "Schemata/sarif-schema-2.1.0.json"
)


def _sarif_level(sev: str) -> str:
    s = str(sev or "").lower()
    if s in ("error", "fatal"):
        return "error"
    if s == "warning":
        return "warning"
    return "note"


def _artifact_uri(filename: str) -> str:
    if not filename:
        return "input.sdc"
    return Path(filename).as_posix()


def build_sarif_report(
    result: Any,
    filename: str,
    verbose: bool = False,
    context_mode: str = "SDC_ONLY",
    waiver_report: Optional[WaiverReport] = None,
) -> Dict[str, Any]:
    """Convert a ``CheckResult`` into a valid SARIF 2.1.0 dictionary."""
    logical = getattr(result, "logical", None)
    uri = _artifact_uri(filename)

    items = list(getattr(result, "issues", []))
    if verbose:
        items.extend(getattr(result, "info", []))

    seen_rules: Dict[str, Dict[str, Any]] = {}
    sarif_results: List[Dict[str, Any]] = []

    for item in items:
        code = getattr(item, "code", "SDC-000")
        sev = getattr(item, "sev", "info")
        msg = getattr(item, "msg", "")
        line = int(getattr(item, "line", 0) or 0)
        line2 = int(getattr(item, "line2", 0) or 0)
        fid = compute_finding_id(item, logical=logical, context_mode=context_mode)

        if code not in seen_rules:
            rule_obj = get_rule(code)
            if rule_obj is not None:
                rule_id = getattr(rule_obj, "code", code) or code
                short_name = getattr(rule_obj, "short_name", "") or rule_id
                desc = getattr(rule_obj, "description", "") or short_name
                rule_entry: Dict[str, Any] = {
                    "id": rule_id,
                    "name": short_name,
                    "shortDescription": {"text": short_name},
                    "fullDescription": {"text": desc},
                    "defaultConfiguration": {
                        "level": _sarif_level(getattr(rule_obj, "severity", sev))
                    },
                }
                if getattr(rule_obj, "fix", ""):
                    rule_entry["help"] = {"text": rule_obj.fix}
                if getattr(rule_obj, "reference_url", ""):
                    rule_entry["helpUri"] = rule_obj.reference_url
            else:
                rule_entry = {
                    "id": code,
                    "name": code,
                    "shortDescription": {"text": code},
                    "defaultConfiguration": {"level": _sarif_level(sev)},
                }
            seen_rules[code] = rule_entry

        phys_loc: Dict[str, Any] = {
            "artifactLocation": {"uri": uri},
        }
        if line >= 1:
            phys_loc["region"] = {"startLine": line}

        entry: Dict[str, Any] = {
            "ruleId": code,
            "level": _sarif_level(sev),
            "message": {"text": msg},
            "locations": [{"physicalLocation": phys_loc}],
            "fingerprints": {
                "rta/findingId/v1": fid,
            },
            "partialFingerprints": {
                "rta/findingId/v1": fid,
            },
        }
        if line2 >= 1:
            entry["relatedLocations"] = [
                {
                    "id": 1,
                    "physicalLocation": {
                        "artifactLocation": {"uri": uri},
                        "region": {"startLine": line2},
                    },
                }
            ]
        sarif_results.append(entry)

    run: Dict[str, Any] = {
        "tool": {
            "driver": {
                "name": "Rta",
                "semanticVersion": APP_VERSION,
                "rules": [seen_rules[k] for k in sorted(seen_rules)],
            }
        },
        "results": sarif_results,
    }
    if waiver_report is not None:
        run["properties"] = {"waivers": waiver_report.to_dict()}

    return {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [run],
    }
