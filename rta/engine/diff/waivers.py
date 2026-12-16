"""Structured waiver loading, validation, matching, and stale/expiry reporting.

Waiver files are JSON or YAML documents with top-level key ``waivers``:

    {
      "waivers": [
        {
          "id": "SDC-013:0123456789abcdef",
          "rule_id": "SDC-013",
          "reason": "Legacy async reset bridge verified in STA",
          "author": "alice@example.com",
          "expires_on": "2027-06-30"
        }
      ]
    }
"""

from dataclasses import dataclass, field
import datetime
import hashlib
import json
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from rta.engine.preprocess.text_io import InputEncodingError, read_text_auto
except ImportError:  # pragma: no cover
    from text_io import InputEncodingError, read_text_auto


class WaiverError(ValueError):
    """Raised when a waiver file is unreadable, malformed, or fails schema validation."""


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class WaiverEntry:
    id: str
    rule_id: str
    reason: str
    author: str
    expires_on: Optional[datetime.date] = None
    expires_on_raw: str = ""

    def is_expired(self, today: Optional[datetime.date] = None) -> bool:
        if self.expires_on is None:
            return False
        ref = today if today is not None else datetime.date.today()
        return ref > self.expires_on

    def to_dict(self) -> dict:
        d = {
            "id": self.id,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "author": self.author,
        }
        if self.expires_on_raw:
            d["expires_on"] = self.expires_on_raw
        return d


@dataclass
class WaiverReport:
    active_count: int = 0
    expired_count: int = 0
    stale_count: int = 0
    waived: List[Dict[str, Any]] = field(default_factory=list)
    expired: List[Dict[str, Any]] = field(default_factory=list)
    stale: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "active_count": self.active_count,
            "expired_count": self.expired_count,
            "stale_count": self.stale_count,
            "waived": self.waived,
            "expired": self.expired,
            "stale": self.stale,
        }


def _strip_yaml_scalar(val: str) -> str:
    val = val.strip()
    if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
        return val[1:-1]
    return val


def _parse_minimal_yaml_waivers(raw: str) -> Any:
    """Parse a clean YAML subset for ``waivers:`` lists when PyYAML is absent."""
    lines = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append((len(line) - len(line.lstrip(" ")), stripped))
    if not lines:
        raise WaiverError("waiver file is empty")

    if lines[0][1] != "waivers:":
        if lines[0][1] == "waivers: []":
            return {"waivers": []}
        raise WaiverError("YAML waiver file must start with top-level 'waivers:' key")

    entries: List[Dict[str, str]] = []
    cur: Optional[Dict[str, str]] = None
    for _indent, text in lines[1:]:
        if text.startswith("- "):
            if cur is not None:
                entries.append(cur)
            cur = {}
            rest = text[2:].strip()
            if rest:
                if ":" not in rest:
                    raise WaiverError(f"invalid YAML waiver item: {text!r}")
                k, v = rest.split(":", 1)
                cur[k.strip()] = _strip_yaml_scalar(v)
        else:
            if cur is None or ":" not in text:
                raise WaiverError(f"invalid YAML waiver line: {text!r}")
            k, v = text.split(":", 1)
            cur[k.strip()] = _strip_yaml_scalar(v)
    if cur is not None:
        entries.append(cur)
    return {"waivers": entries}


def _parse_waiver_document(raw: str, path: str = "") -> Any:
    stripped = raw.lstrip()
    if not stripped:
        raise WaiverError("waiver file is empty")
    if stripped[0] in ("{", "["):
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise WaiverError(f"malformed JSON waiver file: {exc}") from exc
    if path.lower().endswith(".json"):
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise WaiverError(f"malformed JSON waiver file: {exc}") from exc
    try:
        import yaml  # type: ignore
        return yaml.safe_load(raw)
    except ImportError:
        return _parse_minimal_yaml_waivers(raw)
    except Exception as exc:
        raise WaiverError(f"malformed YAML waiver file: {exc}") from exc


def _require_nonempty_str(entry: dict, key: str, idx: int) -> str:
    if key not in entry:
        raise WaiverError(f"waivers[{idx}] missing required field '{key}'")
    val = entry[key]
    if not isinstance(val, str) or not val.strip():
        raise WaiverError(f"waivers[{idx}].{key} must be a non-empty string")
    return val.strip()


def validate_waiver_data(data: Any) -> List[WaiverEntry]:
    """Validate parsed waiver JSON/YAML object and return normalized WaiverEntry items."""
    if not isinstance(data, dict):
        raise WaiverError("waiver document must be an object with top-level 'waivers' list")
    if "waivers" not in data:
        raise WaiverError("waiver document missing required top-level 'waivers' key")
    raw_list = data["waivers"]
    if not isinstance(raw_list, list):
        raise WaiverError("'waivers' must be a list of waiver entries")

    seen_ids = set()
    entries: List[WaiverEntry] = []
    for idx, item in enumerate(raw_list):
        if not isinstance(item, dict):
            raise WaiverError(f"waivers[{idx}] must be an object")
        wid = _require_nonempty_str(item, "id", idx)
        if wid in seen_ids:
            raise WaiverError(f"duplicate waiver id '{wid}' at waivers[{idx}]")
        seen_ids.add(wid)
        rule_id = _require_nonempty_str(item, "rule_id", idx)
        prefix_m = re.match(r"^((?:SDC|CHG|IOB)-[A-Z0-9-]+):", wid)
        if prefix_m and prefix_m.group(1) != rule_id:
            raise WaiverError(
                f"waivers[{idx}].rule_id '{rule_id}' does not match finding id rule prefix "
                f"'{prefix_m.group(1)}' in id '{wid}'"
            )
        reason = _require_nonempty_str(item, "reason", idx)
        author = _require_nonempty_str(item, "author", idx)

        exp_date: Optional[datetime.date] = None
        exp_raw = ""
        if "expires_on" in item and item["expires_on"] is not None:
            raw_exp = item["expires_on"]
            if not isinstance(raw_exp, str) or not _DATE_RE.fullmatch(raw_exp.strip()):
                raise WaiverError(
                    f"waivers[{idx}].expires_on must be a YYYY-MM-DD string, got {raw_exp!r}"
                )
            exp_raw = raw_exp.strip()
            try:
                exp_date = datetime.date.fromisoformat(exp_raw)
            except ValueError as exc:
                raise WaiverError(
                    f"waivers[{idx}].expires_on is not a valid calendar date: {exp_raw!r}"
                ) from exc

        entries.append(
            WaiverEntry(
                id=wid,
                rule_id=rule_id,
                reason=reason,
                author=author,
                expires_on=exp_date,
                expires_on_raw=exp_raw,
            )
        )
    return entries


def load_waivers(path: str, encoding: str = "auto") -> List[WaiverEntry]:
    """Read and strictly validate a JSON/YAML waiver file from ``path``."""
    try:
        raw = read_text_auto(path, encoding=encoding)
    except OSError as exc:
        raise WaiverError(f"cannot read waiver file '{path}': {exc}") from exc
    except InputEncodingError as exc:
        raise WaiverError(f"waiver file '{path}': {exc}") from exc
    data = _parse_waiver_document(raw, path=path)
    return validate_waiver_data(data)


def _cmd_at(logical: Optional[Sequence], line: int) -> str:
    if not logical or not line:
        return ""
    for c in logical:
        if c.start_line <= line <= c.end_line:
            return c.text
    return ""


def compute_finding_id(
    issue: Any,
    logical: Optional[Sequence] = None,
    context_mode: str = "SDC_ONLY",
) -> str:
    """Compute a deterministic, human-readable finding ID from FindingIdentity."""
    from finding_identity import FindingIdentity, make_identity_key

    ident = getattr(issue, "identity", None)
    if isinstance(ident, FindingIdentity):
        full_key = list(ident.full_key())
    elif isinstance(ident, dict) and "rule_id" in ident:
        full_key = [
            str(ident.get("identity_version", "1.0")),
            str(ident.get("rule_id", "")),
            str(ident.get("finding_type", "")),
            str(ident.get("command", "")),
            str(ident.get("primary_object", "")),
            str(ident.get("secondary_object", "")),
            str(ident.get("clock", "")),
            str(ident.get("value", "")),
            str(ident.get("mode", "")),
            str(ident.get("edge", "")),
            str(ident.get("setup_hold", "")),
            str(ident.get("interaction_type", "")),
            str(ident.get("endpoint_signature", "")),
        ]
    else:
        line = int(getattr(issue, "line", 0) or 0)
        line2 = int(getattr(issue, "line2", 0) or 0)
        full_key, _base, _strength, _d = make_identity_key(
            code=getattr(issue, "code", ""),
            severity=getattr(issue, "sev", "warning"),
            msg=getattr(issue, "msg", ""),
            cmd_text=_cmd_at(logical, line),
            cmd_text_b=_cmd_at(logical, line2),
            context=context_mode,
        )

    payload = json.dumps(full_key, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()[:16]
    return f"{getattr(issue, 'code', 'SDC')}:{digest}"


def apply_waivers(
    result: Any,
    waivers: Sequence[WaiverEntry],
    context_mode: str = "SDC_ONLY",
    today: Optional[datetime.date] = None,
) -> Tuple[List[Any], WaiverReport]:
    """Apply ``waivers`` against ``result.issues`` and return ``(active_issues, report)``.

    Active, non-expired waivers remove matched findings from ``result.issues``
    so they do not fail exit codes. Expired waivers leave matched findings
    active/unwaived and are recorded in ``report.expired``. Waivers whose ID
    matches no current finding are recorded in ``report.stale``.
    """
    ref_day = today if today is not None else datetime.date.today()
    logical = getattr(result, "logical", None)
    by_key: Dict[Tuple[str, str], WaiverEntry] = {
        (w.id, w.rule_id): w for w in waivers
    }
    matched_ids = set()
    active_issues: List[Any] = []
    report = WaiverReport()

    for issue in list(getattr(result, "issues", [])):
        fid = compute_finding_id(issue, logical=logical, context_mode=context_mode)
        w = by_key.get((fid, getattr(issue, "code", "")))
        if w is None:
            active_issues.append(issue)
            continue
        matched_ids.add(w.id)
        if w.is_expired(ref_day):
            # Expired waiver: finding stays active/unwaived.
            active_issues.append(issue)
            continue
        report.waived.append({
            "id": fid,
            "rule_id": w.rule_id,
            "severity": getattr(issue, "sev", ""),
            "line": getattr(issue, "line", 0),
            "author": w.author,
            "reason": w.reason,
        })

    for w in waivers:
        if w.is_expired(ref_day):
            d = w.to_dict()
            d["matched"] = w.id in matched_ids
            report.expired.append(d)
        if w.id not in matched_ids:
            d = w.to_dict()
            d["expired"] = w.is_expired(ref_day)
            report.stale.append(d)

    report.active_count = len(report.waived)
    report.expired_count = len(report.expired)
    report.stale_count = len(report.stale)
    result.issues = active_issues
    return active_issues, report
