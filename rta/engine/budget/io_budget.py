"""Hierarchical SoC I/O-budget engine for block-to-block and block-to-pad timing contracts.

Validates hierarchical I/O budget manifests against per-block ``.sdc`` files:
  1. Both driver and receiver block ``.sdc`` files declare matching ``set_output_delay`` /
     ``set_input_delay`` constraints on the interface's port pattern and clock.
  2. Setup (or hold) timing budget closure holds across driver budget, interconnect delay,
     receiver budget, and timing margin against ``period_ns``.
  3. Block ``.sdc`` delay values match the manifest's declared delays (SDC-vs-contract drift).
"""

import csv
import datetime
import hashlib
from dataclasses import dataclass, field
import io
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sdc_preprocess import preprocess_sdc

try:
    from rta.engine.preprocess.text_io import InputEncodingError, read_text_auto
except ImportError:  # pragma: no cover
    from text_io import InputEncodingError, read_text_auto


def _budget_tool_version() -> str:
    try:
        from rules_registry import APP_VERSION
        return str(APP_VERSION)
    except ImportError:  # pragma: no cover
        from rta.engine.rules.rules_registry import APP_VERSION
        return str(APP_VERSION)


class BudgetManifestError(ValueError):
    """Raised when an I/O budget manifest or referenced block SDC is invalid or missing."""


@dataclass(frozen=True)
class SdcIoDelay:
    kind: str          # "input" | "output"
    clock: str
    min_max: str       # "max" | "min" | "both"
    delay_ns: float
    ports: Tuple[str, ...]
    line: int = 0


STANDARD_SCENARIO_MATRIX: Dict[str, Tuple[str, str, str]] = {
    "functional_ss_slow": ("functional", "ss_slow", "setup"),
    "functional_ff_fast": ("functional", "ff_fast", "hold"),
    "scan_ss_slow": ("scan", "ss_slow", "setup"),
    "scan_ff_fast": ("scan", "ff_fast", "hold"),
}

VALID_CROSSING_TYPES = frozenset({
    "control",
    "data",
    "quasi_static",
    "reset",
    "scan",
    "source_synchronous",
    "custom",
})


def _optional_int_ge1(obj: dict, key: str, ctx: str) -> Optional[int]:
    if key not in obj or obj[key] is None:
        return None
    val = obj[key]
    if isinstance(val, bool) or not isinstance(val, int) or val < 1:
        raise BudgetManifestError(f"{ctx}.{key} must be an integer >= 1, got {val!r}")
    return int(val)


def _optional_bool(obj: dict, key: str, ctx: str) -> Optional[bool]:
    if key not in obj or obj[key] is None:
        return None
    val = obj[key]
    if not isinstance(val, bool):
        raise BudgetManifestError(f"{ctx}.{key} must be a boolean, got {type(val).__name__}")
    return bool(val)


def _optional_str(obj: dict, key: str, ctx: str) -> str:
    if key not in obj or obj[key] is None:
        return ""
    val = obj[key]
    if not isinstance(val, str):
        raise BudgetManifestError(f"{ctx}.{key} must be a string, got {type(val).__name__}")
    return val.strip()


def _parse_crossing_type(obj: dict, ctx: str) -> str:
    raw = _optional_str(obj, "crossing_type", ctx).lower()
    if raw and raw not in VALID_CROSSING_TYPES:
        raise BudgetManifestError(
            f"{ctx}.crossing_type must be one of {sorted(VALID_CROSSING_TYPES)}, got {raw!r}"
        )
    return raw


def _infer_corner(scenario_name: str, mode: str) -> str:
    if scenario_name in STANDARD_SCENARIO_MATRIX:
        return STANDARD_SCENARIO_MATRIX[scenario_name][1]
    prefix = f"{mode}_"
    if mode and scenario_name.startswith(prefix) and len(scenario_name) > len(prefix):
        return scenario_name[len(prefix):]
    return ""


@dataclass(frozen=True)
class ScenarioDefinition:
    name: str
    mode: str
    corner: str
    check: str         # "setup" | "hold"


@dataclass(frozen=True)
class BudgetScenario:
    scenario: str
    mode: str
    check: str         # "setup" | "hold"
    driver_port: str
    driver_delay_ns: float
    receiver_port: str
    receiver_delay_ns: float
    interconnect_delay_ns: float = 0.0
    margin_ns: float = 0.0
    clock: str = ""
    period_ns: Optional[float] = None
    corner: str = ""
    driver_clock: str = ""
    receiver_clock: str = ""
    driver_period_ns: Optional[float] = None
    receiver_period_ns: Optional[float] = None
    clock_relationship: str = ""   # "" | "synchronous" | "asynchronous" | "exclusive" | "cdc"
    cdc_synchronizer: str = ""
    max_cdc_delay_ns: Optional[float] = None
    crossing_type: str = ""
    protocol: str = ""
    stability_assumption: str = ""
    data_width: Optional[int] = None
    gray_coded: Optional[bool] = None
    valid_ready: Optional[bool] = None
    synchronizer_stages: Optional[int] = None
    owner: str = ""
    rationale: str = ""


@dataclass(frozen=True)
class BudgetInterface:
    name: str
    driver_block: str
    receiver_block: str
    clock: str
    period_ns: float
    scenarios: Tuple[BudgetScenario, ...]
    driver_clock: str = ""
    receiver_clock: str = ""
    clock_relationship: str = ""
    cdc_synchronizer: str = ""
    max_cdc_delay_ns: Optional[float] = None
    crossing_type: str = ""
    protocol: str = ""
    stability_assumption: str = ""
    data_width: Optional[int] = None
    gray_coded: Optional[bool] = None
    valid_ready: Optional[bool] = None
    synchronizer_stages: Optional[int] = None
    owner: str = ""
    rationale: str = ""


@dataclass
class BudgetManifest:
    blocks: Dict[str, str]              # block_name -> default resolved .sdc path
    interfaces: List[BudgetInterface]
    manifest_dir: str = "."
    raw_blocks: Dict[str, Any] = field(default_factory=dict)
    chip: str = ""
    scenarios: Dict[str, ScenarioDefinition] = field(default_factory=dict)
    scenario_blocks: Dict[Tuple[str, str], str] = field(default_factory=dict)
    clock_domains: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    clock_groups: List[Dict[str, Any]] = field(default_factory=list)
    resets: List[Dict[str, Any]] = field(default_factory=list)
    scan_config: Dict[str, Any] = field(default_factory=dict)
    cdc_validation: Optional[bool] = None
    owner: str = ""
    required_approvers: Tuple[str, ...] = ()
    approvals: List[Dict[str, Any]] = field(default_factory=list)
    revision: int = 0
    revision_history: List[Dict[str, Any]] = field(default_factory=list)
    change_reason: str = ""
    approval_status: str = ""
    approved_by: str = ""
    approved_at: str = ""
    content_hash: str = ""
    governance_report: Any = None

    def resolve_block_sdc(self, block_name: str, scenario_name: str = "") -> str:
        if scenario_name and (block_name, scenario_name) in self.scenario_blocks:
            return self.scenario_blocks[(block_name, scenario_name)]
        return self.blocks.get(block_name, "")


@dataclass
class BudgetFinding:
    code: str          # IOB-001..IOB-006
    severity: str      # "error"
    interface: str
    scenario: str
    mode: str
    check: str
    message: str
    port: str = ""
    clock: str = ""
    expected_value: str = ""
    actual_value: str = ""
    delta: str = ""
    waived: bool = False
    waiver_reason: str = ""

    @property
    def is_missing(self) -> bool:
        return self.code in ("IOB-001", "IOB-002", "IOB-007")

    def to_dict(self) -> dict:
        d: Dict[str, Any] = {
            "id": compute_budget_finding_id(self),
            "code": self.code,
            "severity": self.severity,
            "interface": self.interface,
            "scenario": self.scenario,
            "mode": self.mode,
            "check": self.check,
            "message": self.message,
        }
        if self.waived:
            d["waived"] = True
            if self.waiver_reason:
                d["waiver_reason"] = self.waiver_reason
        return d


@dataclass
class BudgetScenarioResult:
    interface: str
    scenario: str
    mode: str
    check: str
    driver_block: str
    receiver_block: str
    driver_port: str
    receiver_port: str
    clock: str
    period_ns: float
    driver_delay_ns: float
    interconnect_delay_ns: float
    receiver_delay_ns: float
    margin_ns: float
    used_ns: float
    slack_ns: float
    passed: bool
    findings: List[BudgetFinding] = field(default_factory=list)
    driver_sdc_values: Tuple[float, ...] = ()
    receiver_sdc_values: Tuple[float, ...] = ()
    corner: str = ""

    @property
    def effective_status(self) -> str:
        """Return PASS, FAIL, MISSING, or WAIVED for HTML/matrix rendering."""
        if not self.findings:
            return "PASS"
        active = [f for f in self.findings if not f.waived]
        if not active:
            return "WAIVED"
        if all(f.is_missing for f in active):
            return "MISSING"
        return "FAIL"

    def to_dict(self) -> dict:
        return {
            "interface": self.interface,
            "scenario": self.scenario,
            "mode": self.mode,
            "check": self.check,
            "driver_block": self.driver_block,
            "receiver_block": self.receiver_block,
            "driver_port": self.driver_port,
            "receiver_port": self.receiver_port,
            "clock": self.clock,
            "period_ns": self.period_ns,
            "driver_delay_ns": self.driver_delay_ns,
            "interconnect_delay_ns": self.interconnect_delay_ns,
            "receiver_delay_ns": self.receiver_delay_ns,
            "margin_ns": self.margin_ns,
            "used_ns": round(self.used_ns, 6),
            "slack_ns": round(self.slack_ns, 6),
            "passed": self.passed,
            "findings": [f.to_dict() for f in self.findings],
        }


@dataclass
class BudgetValidationReport:
    passed: bool
    total_checks: int
    passed_checks: int
    failed_checks: int
    results: List[BudgetScenarioResult] = field(default_factory=list)
    findings: List[BudgetFinding] = field(default_factory=list)
    netlist_report: Any = None
    cdc_report: Any = None
    governance_report: Any = None

    def to_dict(self) -> dict:
        active_errors = sum(
            1
            for f in self.findings
            if not getattr(f, "waived", False)
            and str(getattr(f, "severity", "error")).lower() in ("error", "fatal")
        )
        warnings_count = sum(
            1
            for f in self.findings
            if not getattr(f, "waived", False)
            and str(getattr(f, "severity", "")).lower() == "warning"
        )
        waived_count = sum(1 for f in self.findings if getattr(f, "waived", False))
        out = {
            "passed": self.passed,
            "summary": {
                "total_checks": self.total_checks,
                "passed_checks": self.passed_checks,
                "failed_checks": self.failed_checks,
                "scenario_checks": self.total_checks,
                "active_errors": active_errors,
                "warnings": warnings_count,
                "waived": waived_count,
                "violations": active_errors + warnings_count,
                "total_findings": len(self.findings),
            },
            "results": [r.to_dict() for r in self.results],
            "findings": [f.to_dict() for f in self.findings],
        }
        if self.governance_report is not None:
            out["governance"] = self.governance_report.to_dict()
        return out


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _require_str(obj: dict, key: str, ctx: str) -> str:
    if key not in obj:
        raise BudgetManifestError(f"{ctx} missing required field '{key}'")
    val = obj[key]
    if not isinstance(val, str) or not val.strip():
        raise BudgetManifestError(f"{ctx}.{key} must be a non-empty string")
    return val.strip()


def _require_num(obj: dict, key: str, ctx: str) -> float:
    if key not in obj:
        raise BudgetManifestError(f"{ctx} missing required field '{key}'")
    val = obj[key]
    if not _is_number(val):
        raise BudgetManifestError(f"{ctx}.{key} must be a number, got {type(val).__name__}")
    return float(val)


def _optional_num(obj: dict, key: str, default: float, ctx: str) -> float:
    if key not in obj or obj[key] is None:
        return default
    val = obj[key]
    if not _is_number(val):
        raise BudgetManifestError(f"{ctx}.{key} must be a number, got {type(val).__name__}")
    return float(val)


def _parse_manifest_text(raw: str, path: str) -> Any:
    stripped = raw.lstrip()
    if not stripped:
        raise BudgetManifestError(f"budget manifest '{path}' is empty")
    if stripped[0] in ("{", "[") or path.lower().endswith(".json"):
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise BudgetManifestError(f"malformed JSON budget manifest '{path}': {exc}") from exc
    try:
        import yaml  # type: ignore
        return yaml.safe_load(raw)
    except ImportError:
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise BudgetManifestError(
                f"budget manifest '{path}' must be JSON (PyYAML is not installed): {exc}"
            ) from exc
    except Exception as exc:
        raise BudgetManifestError(f"malformed YAML budget manifest '{path}': {exc}") from exc


def validate_budget_data(data: Any, base_dir: str = ".") -> BudgetManifest:
    """Validate an in-memory budget manifest dict and resolve block SDC paths."""
    if not isinstance(data, dict):
        raise BudgetManifestError("budget manifest must be a JSON/YAML object")
    if "blocks" not in data or not isinstance(data["blocks"], dict) or not data["blocks"]:
        raise BudgetManifestError("budget manifest must define a non-empty 'blocks' mapping")
    if "interfaces" not in data or not isinstance(data["interfaces"], list) or not data["interfaces"]:
        raise BudgetManifestError("budget manifest must define a non-empty 'interfaces' list")

    base = Path(base_dir)
    blocks: Dict[str, str] = {}
    raw_blocks: Dict[str, Any] = {}
    scenario_blocks: Dict[Tuple[str, str], str] = {}

    def _resolve_path(raw_p: str) -> str:
        p = Path(raw_p)
        return str(p if p.is_absolute() else (base / p))

    for bname, bspec in data["blocks"].items():
        if not isinstance(bname, str) or not bname.strip():
            raise BudgetManifestError("block names in 'blocks' must be non-empty strings")
        bkey = bname.strip()
        if isinstance(bspec, str):
            if not bspec.strip():
                raise BudgetManifestError(f"blocks.{bkey} path must be a non-empty string")
            raw_blocks[bkey] = bspec.strip()
            blocks[bkey] = _resolve_path(bspec.strip())
        elif isinstance(bspec, dict) and bspec:
            cleaned_map: Dict[str, str] = {}
            for sc_key, sc_path in bspec.items():
                if not isinstance(sc_key, str) or not sc_key.strip():
                    raise BudgetManifestError(f"blocks.{bkey} scenario keys must be non-empty strings")
                if not isinstance(sc_path, str) or not sc_path.strip():
                    raise BudgetManifestError(f"blocks.{bkey}.{sc_key} path must be a non-empty string")
                cleaned_map[sc_key.strip()] = sc_path.strip()
                if sc_key.strip() != "default":
                    scenario_blocks[(bkey, sc_key.strip())] = _resolve_path(sc_path.strip())
            raw_blocks[bkey] = cleaned_map
            default_path = cleaned_map.get("default") or next(iter(cleaned_map.values()))
            blocks[bkey] = _resolve_path(default_path)
        else:
            raise BudgetManifestError(
                f"blocks.{bkey} must be a non-empty path string or a non-empty scenario-to-path mapping"
            )

    # Optional top-level mode/corner/scenario matrix catalog
    scenario_defs: Dict[str, ScenarioDefinition] = {}
    raw_top_scenarios = data.get("scenarios")
    if raw_top_scenarios is not None:
        if isinstance(raw_top_scenarios, dict):
            if not raw_top_scenarios:
                raise BudgetManifestError("'scenarios' mapping cannot be empty when specified")
            iter_sc = list(raw_top_scenarios.items())
        elif isinstance(raw_top_scenarios, list):
            if not raw_top_scenarios:
                raise BudgetManifestError("'scenarios' list cannot be empty when specified")
            iter_sc = []
            for idx, item in enumerate(raw_top_scenarios):
                if not isinstance(item, dict):
                    raise BudgetManifestError(f"scenarios[{idx}] must be an object")
                sname = _require_str(item, "scenario", f"scenarios[{idx}]")
                iter_sc.append((sname, item))
        else:
            raise BudgetManifestError("'scenarios' must be an object or list")

        for sc_key, sc_obj in iter_sc:
            if not isinstance(sc_key, str) or not sc_key.strip():
                raise BudgetManifestError("scenario names in 'scenarios' must be non-empty strings")
            if not isinstance(sc_obj, dict):
                raise BudgetManifestError(f"scenarios.{sc_key} must be an object")
            sctx = f"scenarios.{sc_key}"
            s_mode = _require_str(sc_obj, "mode", sctx)
            s_corner = _require_str(sc_obj, "corner", sctx)
            s_check = _require_str(sc_obj, "check", sctx).lower()
            if s_check not in ("setup", "hold"):
                raise BudgetManifestError(f"{sctx}.check must be 'setup' or 'hold', got {s_check!r}")
            if "blocks" in sc_obj and sc_obj["blocks"] is not None:
                if not isinstance(sc_obj["blocks"], dict):
                    raise BudgetManifestError(f"{sctx}.blocks must be an object")
                for b_ref, b_path in sc_obj["blocks"].items():
                    if b_ref not in blocks:
                        raise BudgetManifestError(f"{sctx}.blocks.{b_ref} is not in top-level 'blocks'")
                    if not isinstance(b_path, str) or not b_path.strip():
                        raise BudgetManifestError(f"{sctx}.blocks.{b_ref} must be a non-empty string")
                    scenario_blocks[(b_ref, sc_key.strip())] = _resolve_path(b_path.strip())
            scenario_defs[sc_key.strip()] = ScenarioDefinition(
                name=sc_key.strip(),
                mode=s_mode,
                corner=s_corner,
                check=s_check,
            )

    interfaces: List[BudgetInterface] = []
    for i_idx, raw_iface in enumerate(data["interfaces"]):
        ictx = f"interfaces[{i_idx}]"
        if not isinstance(raw_iface, dict):
            raise BudgetManifestError(f"{ictx} must be an object")
        name = _require_str(raw_iface, "name", ictx)
        driver_block = _require_str(raw_iface, "driver_block", ictx)
        receiver_block = _require_str(raw_iface, "receiver_block", ictx)
        if driver_block not in blocks:
            raise BudgetManifestError(f"{ictx}.driver_block '{driver_block}' is not in 'blocks'")
        if receiver_block not in blocks:
            raise BudgetManifestError(f"{ictx}.receiver_block '{receiver_block}' is not in 'blocks'")
        clock = _require_str(raw_iface, "clock", ictx)
        period_ns = _require_num(raw_iface, "period_ns", ictx)
        if period_ns <= 0:
            raise BudgetManifestError(f"{ictx}.period_ns must be > 0")

        iface_drv_clk = str(raw_iface.get("driver_clock", "") or "").strip()
        iface_rcv_clk = str(raw_iface.get("receiver_clock", "") or "").strip()
        iface_clk_rel = str(raw_iface.get("clock_relationship", "") or "").strip().lower()
        iface_cdc_sync = str(raw_iface.get("cdc_synchronizer", "") or "").strip()
        iface_max_cdc = None
        if raw_iface.get("max_cdc_delay_ns") is not None:
            iface_max_cdc = _require_num(raw_iface, "max_cdc_delay_ns", ictx)
        iface_crossing_type = _parse_crossing_type(raw_iface, ictx)
        iface_protocol = _optional_str(raw_iface, "protocol", ictx)
        iface_stability = _optional_str(raw_iface, "stability_assumption", ictx)
        iface_data_width = _optional_int_ge1(raw_iface, "data_width", ictx)
        iface_gray_coded = _optional_bool(raw_iface, "gray_coded", ictx)
        iface_valid_ready = _optional_bool(raw_iface, "valid_ready", ictx)
        iface_sync_stages = _optional_int_ge1(raw_iface, "synchronizer_stages", ictx)
        iface_owner = _optional_str(raw_iface, "owner", ictx)
        iface_rationale = _optional_str(raw_iface, "rationale", ictx)

        raw_scenarios = raw_iface.get("scenarios")
        if not isinstance(raw_scenarios, list) or not raw_scenarios:
            raise BudgetManifestError(f"{ictx}.scenarios must be a non-empty list")

        scenarios: List[BudgetScenario] = []
        seen_iface_sc = set()
        for s_idx, raw_sc in enumerate(raw_scenarios):
            sctx = f"{ictx}.scenarios[{s_idx}]"
            if not isinstance(raw_sc, dict):
                raise BudgetManifestError(f"{sctx} must be an object")
            sc_name = _require_str(raw_sc, "scenario", sctx)
            if sc_name in seen_iface_sc:
                raise BudgetManifestError(f"{ictx} has duplicate scenario '{sc_name}'")
            seen_iface_sc.add(sc_name)

            top_def = scenario_defs.get(sc_name)
            if "mode" in raw_sc and raw_sc["mode"] is not None:
                mode = _require_str(raw_sc, "mode", sctx)
            elif top_def is not None:
                mode = top_def.mode
            else:
                raise BudgetManifestError(f"{sctx} missing required field 'mode'")

            if "check" in raw_sc and raw_sc["check"] is not None:
                check = _require_str(raw_sc, "check", sctx).lower()
            elif top_def is not None:
                check = top_def.check
            else:
                raise BudgetManifestError(f"{sctx} missing required field 'check'")
            if check not in ("setup", "hold"):
                raise BudgetManifestError(f"{sctx}.check must be 'setup' or 'hold', got {check!r}")

            if "corner" in raw_sc and raw_sc["corner"] is not None:
                corner = _require_str(raw_sc, "corner", sctx)
            elif top_def is not None:
                corner = top_def.corner
            else:
                corner = _infer_corner(sc_name, mode)

            if top_def is not None:
                if mode != top_def.mode:
                    raise BudgetManifestError(
                        f"{sctx}.mode '{mode}' conflicts with scenarios.{sc_name}.mode '{top_def.mode}'"
                    )
                if check != top_def.check:
                    raise BudgetManifestError(
                        f"{sctx}.check '{check}' conflicts with scenarios.{sc_name}.check '{top_def.check}'"
                    )
                if corner and corner != top_def.corner:
                    raise BudgetManifestError(
                        f"{sctx}.corner '{corner}' conflicts with scenarios.{sc_name}.corner '{top_def.corner}'"
                    )

            drv = raw_sc.get("driver")
            rcv = raw_sc.get("receiver")
            if not isinstance(drv, dict):
                raise BudgetManifestError(f"{sctx}.driver must be an object")
            if not isinstance(rcv, dict):
                raise BudgetManifestError(f"{sctx}.receiver must be an object")

            drv_port = _require_str(drv, "port", f"{sctx}.driver")
            rcv_port = _require_str(rcv, "port", f"{sctx}.receiver")

            if check == "setup":
                drv_delay = _require_num(drv, "output_delay_max_ns", f"{sctx}.driver")
                rcv_delay = _require_num(rcv, "input_delay_max_ns", f"{sctx}.receiver")
                margin = _optional_num(raw_sc, "setup_margin_ns", 0.0, sctx)
            else:
                drv_delay = _require_num(drv, "output_delay_min_ns", f"{sctx}.driver")
                rcv_delay = _require_num(rcv, "input_delay_min_ns", f"{sctx}.receiver")
                margin = _optional_num(raw_sc, "hold_margin_ns", 0.0, sctx)

            interconnect = _optional_num(raw_sc, "interconnect_delay_ns", 0.0, sctx)
            sc_clock = ""
            if "clock" in raw_sc and raw_sc["clock"] is not None:
                sc_clock = _require_str(raw_sc, "clock", sctx)
            sc_period = None
            if "period_ns" in raw_sc and raw_sc["period_ns"] is not None:
                sc_period = _require_num(raw_sc, "period_ns", sctx)
                if sc_period <= 0:
                    raise BudgetManifestError(f"{sctx}.period_ns must be > 0")

            drv_clk = str(drv.get("clock", "") or raw_sc.get("driver_clock", "") or "").strip()
            rcv_clk = str(rcv.get("clock", "") or raw_sc.get("receiver_clock", "") or "").strip()
            drv_per = None
            if drv.get("period_ns") is not None:
                drv_per = _require_num(drv, "period_ns", f"{sctx}.driver")
                if drv_per <= 0:
                    raise BudgetManifestError(f"{sctx}.driver.period_ns must be > 0")
            rcv_per = None
            if rcv.get("period_ns") is not None:
                rcv_per = _require_num(rcv, "period_ns", f"{sctx}.receiver")
                if rcv_per <= 0:
                    raise BudgetManifestError(f"{sctx}.receiver.period_ns must be > 0")
            clk_rel = str(raw_sc.get("clock_relationship", "") or "").strip().lower()
            cdc_sync = str(raw_sc.get("cdc_synchronizer", "") or "").strip()
            max_cdc = None
            if raw_sc.get("max_cdc_delay_ns") is not None:
                max_cdc = _require_num(raw_sc, "max_cdc_delay_ns", sctx)
            sc_crossing_type = _parse_crossing_type(raw_sc, sctx)
            sc_protocol = _optional_str(raw_sc, "protocol", sctx)
            sc_stability = _optional_str(raw_sc, "stability_assumption", sctx)
            sc_data_width = _optional_int_ge1(raw_sc, "data_width", sctx)
            sc_gray_coded = _optional_bool(raw_sc, "gray_coded", sctx)
            sc_valid_ready = _optional_bool(raw_sc, "valid_ready", sctx)
            sc_sync_stages = _optional_int_ge1(raw_sc, "synchronizer_stages", sctx)
            sc_owner = _optional_str(raw_sc, "owner", sctx)
            sc_rationale = _optional_str(raw_sc, "rationale", sctx)

            eff_base_clk = sc_clock or clock
            eff_drv_clk = drv_clk or iface_drv_clk or eff_base_clk
            eff_rcv_clk = rcv_clk or iface_rcv_clk or eff_base_clk
            eff_clk_rel = clk_rel or iface_clk_rel
            eff_ctype = sc_crossing_type or iface_crossing_type
            if (eff_drv_clk != eff_rcv_clk or eff_clk_rel in ("asynchronous", "cdc")) and not eff_ctype:
                raise BudgetManifestError(
                    f"[IOB-CDC-003] {sctx} cross-clock interface '{name}' ({eff_drv_clk} -> {eff_rcv_clk}) "
                    f"requires explicit 'crossing_type' ({', '.join(sorted(VALID_CROSSING_TYPES))}) "
                    f"— add crossing_type (and protocol/rationale) to the interface or scenario definition"
                )

            scenarios.append(
                BudgetScenario(
                    scenario=sc_name,
                    mode=mode,
                    check=check,
                    driver_port=drv_port,
                    driver_delay_ns=drv_delay,
                    receiver_port=rcv_port,
                    receiver_delay_ns=rcv_delay,
                    interconnect_delay_ns=interconnect,
                    margin_ns=margin,
                    clock=sc_clock,
                    period_ns=sc_period,
                    corner=corner,
                    driver_clock=drv_clk,
                    receiver_clock=rcv_clk,
                    driver_period_ns=drv_per,
                    receiver_period_ns=rcv_per,
                    clock_relationship=clk_rel,
                    cdc_synchronizer=cdc_sync,
                    max_cdc_delay_ns=max_cdc,
                    crossing_type=sc_crossing_type,
                    protocol=sc_protocol,
                    stability_assumption=sc_stability,
                    data_width=sc_data_width,
                    gray_coded=sc_gray_coded,
                    valid_ready=sc_valid_ready,
                    synchronizer_stages=sc_sync_stages,
                    owner=sc_owner,
                    rationale=sc_rationale,
                )
            )

        interfaces.append(
            BudgetInterface(
                name=name,
                driver_block=driver_block,
                receiver_block=receiver_block,
                clock=clock,
                period_ns=period_ns,
                scenarios=tuple(scenarios),
                driver_clock=iface_drv_clk,
                receiver_clock=iface_rcv_clk,
                clock_relationship=iface_clk_rel,
                cdc_synchronizer=iface_cdc_sync,
                max_cdc_delay_ns=iface_max_cdc,
                crossing_type=iface_crossing_type,
                protocol=iface_protocol,
                stability_assumption=iface_stability,
                data_width=iface_data_width,
                gray_coded=iface_gray_coded,
                valid_ready=iface_valid_ready,
                synchronizer_stages=iface_sync_stages,
                owner=iface_owner,
                rationale=iface_rationale,
            )
        )

    chip_name = ""
    if "chip" in data and data["chip"] is not None:
        if not isinstance(data["chip"], str):
            raise BudgetManifestError("budget manifest 'chip' must be a string")
        chip_name = data["chip"].strip()

    clock_domains = data.get("clocks") if isinstance(data.get("clocks"), dict) else {}
    clock_groups = data.get("clock_groups") if isinstance(data.get("clock_groups"), list) else []
    resets = data.get("resets") if isinstance(data.get("resets"), list) else []
    scan_config = data.get("scan") if isinstance(data.get("scan"), dict) else {}
    if "cdc_validation" in data and data["cdc_validation"] is not None:
        cdc_val: Optional[bool] = bool(data["cdc_validation"])
    else:
        cdc_val = None

    from rta.engine.budget.governance import GovernanceError, verify_manifest_governance

    try:
        gov_rep = verify_manifest_governance(data)
    except GovernanceError as exc:
        raise BudgetManifestError(str(exc)) from exc

    return BudgetManifest(
        blocks=blocks,
        interfaces=interfaces,
        manifest_dir=str(base),
        raw_blocks=raw_blocks,
        chip=chip_name,
        scenarios=scenario_defs,
        scenario_blocks=scenario_blocks,
        clock_domains=dict(clock_domains),
        clock_groups=list(clock_groups),
        resets=list(resets),
        scan_config=dict(scan_config),
        cdc_validation=cdc_val,
        owner=gov_rep.owner,
        required_approvers=tuple(gov_rep.required_approvers),
        approvals=list(gov_rep.approvals),
        revision=gov_rep.revision,
        revision_history=list(gov_rep.revision_history),
        change_reason=gov_rep.change_reason,
        approval_status=gov_rep.approval_status,
        approved_by=gov_rep.approved_by,
        approved_at=gov_rep.approved_at,
        content_hash=gov_rep.content_hash,
        governance_report=gov_rep,
    )


def load_budget_manifest(
    path: str,
    require_sdcs: bool = True,
    encoding: str = "auto",
) -> BudgetManifest:
    """Read, validate, and optionally verify existence of referenced block SDCs."""
    p = Path(path)
    try:
        raw = read_text_auto(p, encoding=encoding)
    except OSError as exc:
        raise BudgetManifestError(
            f"[IOB-FILE-MISSING] cannot read budget manifest '{path}': {exc} "
            f"— verify --manifest path or generate one with 'rta budget init-from-rtl'"
        ) from exc
    except InputEncodingError as exc:
        raise BudgetManifestError(
            f"[IOB-SCHEMA] budget manifest '{path}': {exc}"
        ) from exc

    data = _parse_manifest_text(raw, path)
    try:
        manifest = validate_budget_data(data, base_dir=str(p.resolve().parent))
    except BudgetManifestError as exc:
        msg = str(exc)
        if str(path) in msg or msg.startswith("[IOB-"):
            raise
        raise BudgetManifestError(
            f"[IOB-SCHEMA] in '{path}': {msg} "
            f"— fix the manifest schema (see README Budget Schema Reference)"
        ) from exc
    if require_sdcs:
        for bname, bpath in manifest.blocks.items():
            if not Path(bpath).is_file():
                raise BudgetManifestError(
                    f"[IOB-SDC-MISSING] in '{path}': block '{bname}' SDC file does not exist: '{bpath}' "
                    f"— create the SDC or run 'rta budget --manifest {path} --generate-sdcs <dir>'"
                )
        for (bname, sc_name), spath in manifest.scenario_blocks.items():
            if not Path(spath).is_file():
                raise BudgetManifestError(
                    f"[IOB-SDC-MISSING] in '{path}': block '{bname}' scenario '{sc_name}' SDC file does not exist: '{spath}' "
                    f"— run 'rta budget --manifest {path} --generate-sdcs <dir> --per-scenario'"
                )
    return manifest


def _tokenize_tcl_cmd(text: str) -> List[str]:
    """Split a LogicalCommand string into top-level Tcl words (respecting {}, [], \"\")."""
    tokens: List[str] = []
    i, n = 0, len(text)
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        start = i
        b_depth = 0
        k_depth = 0
        in_q = False
        while i < n:
            ch = text[i]
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"' and b_depth == 0 and k_depth == 0:
                in_q = not in_q
                i += 1
                continue
            if not in_q:
                if ch == "{":
                    b_depth += 1
                elif ch == "}":
                    b_depth = max(0, b_depth - 1)
                elif ch == "[":
                    k_depth += 1
                elif ch == "]":
                    k_depth = max(0, k_depth - 1)
                elif ch.isspace() and b_depth == 0 and k_depth == 0:
                    break
            i += 1
        tokens.append(text[start:i])
    return tokens


_FLAGS_WITH_ARG = {"-clock", "-reference_pin", "-source_latency_included"}


def _extract_collection_items(tok: str) -> Tuple[str, ...]:
    """Extract target names from a Tcl collection token while preserving ``[*]`` / ``[0]``."""
    inner = tok.strip()
    if inner.startswith("[") and inner.endswith("]"):
        body = inner[1:-1].strip()
        parts = body.split(None, 1)
        if parts and parts[0].lower() in (
            "get_ports", "get_clocks", "get_pins", "get_cells", "get_nets",
            "all_inputs", "all_outputs", "all_clocks", "all_ports",
        ):
            inner = parts[1].strip() if len(parts) > 1 else ""
        else:
            inner = body
    if inner.startswith("{") and inner.endswith("}"):
        inner = inner[1:-1].strip()
    return tuple(t for t in inner.split() if t)


def extract_io_delays(sdc_text: str) -> List[SdcIoDelay]:
    """Parse ``set_input_delay`` / ``set_output_delay`` constraints from block SDC text."""
    delays: List[SdcIoDelay] = []
    for cmd in preprocess_sdc(sdc_text):
        tokens = _tokenize_tcl_cmd(cmd.text)
        if not tokens:
            continue
        verb = tokens[0].lower()
        if verb not in ("set_input_delay", "set_output_delay"):
            continue
        kind = "input" if verb == "set_input_delay" else "output"
        clock = ""
        has_max = False
        has_min = False
        positional: List[str] = []
        idx = 1
        while idx < len(tokens):
            tok = tokens[idx]
            if tok == "-clock" and idx + 1 < len(tokens):
                clk_tok = tokens[idx + 1]
                clk_names = _extract_collection_items(clk_tok)
                clock = clk_names[0] if clk_names else clk_tok.strip("{}")
                idx += 2
                continue
            if tok == "-reference_pin" and idx + 1 < len(tokens):
                idx += 2
                continue
            if tok == "-max":
                has_max = True
                idx += 1
                continue
            if tok == "-min":
                has_min = True
                idx += 1
                continue
            if tok.startswith("-") and not re.fullmatch(r"-[0-9.]+", tok):
                idx += 1
                continue
            positional.append(tok)
            idx += 1

        delay_val: Optional[float] = None
        port_tok = ""
        for p in positional:
            if delay_val is None:
                try:
                    delay_val = float(p.strip("{}"))
                    continue
                except ValueError:
                    pass
            port_tok = p

        if delay_val is None or not port_tok:
            continue

        ports = _extract_collection_items(port_tok)
        if not ports:
            continue

        if has_max and not has_min:
            min_max = "max"
        elif has_min and not has_max:
            min_max = "min"
        else:
            min_max = "both"

        delays.append(
            SdcIoDelay(
                kind=kind,
                clock=clock,
                min_max=min_max,
                delay_ns=delay_val,
                ports=ports,
                line=cmd.start_line,
            )
        )
    return delays


def _sdc_pattern_to_regex(pat: str) -> re.Pattern:
    """Compile an SDC port/bus pattern (supporting ``[*]``, ``*``, ``?``) to regex."""
    token_marker = "__RTA_BUS_STAR__"
    work = pat.replace("[*]", token_marker)
    escaped = re.escape(work)
    escaped = escaped.replace(token_marker, r"(?:\[\*\]|\[[^\]]+\])")
    escaped = escaped.replace(r"\*", ".*").replace(r"\?", ".")
    return re.compile("^" + escaped + "$")


def _ports_match(contract_port: str, sdc_port: str) -> bool:
    if contract_port == sdc_port:
        return True
    return bool(
        _sdc_pattern_to_regex(sdc_port).match(contract_port)
        or _sdc_pattern_to_regex(contract_port).match(sdc_port)
    )


def _matching_delays(
    delays: Sequence[SdcIoDelay],
    kind: str,
    port_pattern: str,
    clock: str,
    check: str,
) -> List[SdcIoDelay]:
    want_mm = "max" if check == "setup" else "min"
    out: List[SdcIoDelay] = []
    for d in delays:
        if d.kind != kind:
            continue
        if d.clock != clock:
            continue
        if d.min_max not in (want_mm, "both"):
            continue
        if any(_ports_match(port_pattern, sp) for sp in d.ports):
            out.append(d)
    return out


def validate_io_budgets(
    manifest: BudgetManifest,
    sdc_texts: Optional[Dict[str, str]] = None,
    *,
    required_scenarios: Optional[Sequence[str]] = None,
    scenario_filter: Optional[str] = None,
    context: Any = None,
    block_instances: Optional[Dict[str, str]] = None,
    rtl_info: Any = None,
    validation_source: str = "manifest_only",
    compare_manifest_ctx: Any = None,
    check_cdc: bool = False,
) -> BudgetValidationReport:
    """Validate all interface scenarios against per-scenario block SDCs and timing closure."""
    sdc_cache: Dict[str, List[SdcIoDelay]] = {}

    def _get_block_delays(bname: str, scenario_name: str) -> List[SdcIoDelay]:
        if sdc_texts is not None:
            sc_key = f"{bname}@{scenario_name}"
            if sc_key in sdc_texts:
                if sc_key not in sdc_cache:
                    sdc_cache[sc_key] = extract_io_delays(sdc_texts[sc_key])
                return sdc_cache[sc_key]
            if bname in sdc_texts:
                if bname not in sdc_cache:
                    sdc_cache[bname] = extract_io_delays(sdc_texts[bname])
                return sdc_cache[bname]

        resolved_path = manifest.resolve_block_sdc(bname, scenario_name)
        if resolved_path not in sdc_cache:
            try:
                raw = read_text_auto(resolved_path)
            except (OSError, InputEncodingError) as exc:
                raise BudgetManifestError(
                    f"cannot read SDC for block '{bname}' (scenario '{scenario_name}') "
                    f"at '{resolved_path}': {exc}"
                ) from exc
            sdc_cache[resolved_path] = extract_io_delays(raw)
        return sdc_cache[resolved_path]

    effective_required: List[str] = []
    if required_scenarios is not None:
        effective_required = [s for s in required_scenarios if not scenario_filter or s == scenario_filter]
    elif manifest.scenarios:
        effective_required = [s for s in manifest.scenarios if not scenario_filter or s == scenario_filter]

    results: List[BudgetScenarioResult] = []
    all_findings: List[BudgetFinding] = []

    for iface in manifest.interfaces:
        defined_sc_names = set()
        for sc in iface.scenarios:
            defined_sc_names.add(sc.scenario)
            if scenario_filter and sc.scenario != scenario_filter:
                continue

            drv_pool = _get_block_delays(iface.driver_block, sc.scenario)
            rcv_pool = _get_block_delays(iface.receiver_block, sc.scenario)

            clk = sc.clock or iface.clock
            drv_clk = sc.driver_clock or iface.driver_clock or clk
            rcv_clk = sc.receiver_clock or iface.receiver_clock or clk
            period = sc.period_ns if sc.period_ns is not None else iface.period_ns
            corner = sc.corner or _infer_corner(sc.scenario, sc.mode)
            sc_findings: List[BudgetFinding] = []

            drv_hits = _matching_delays(drv_pool, "output", sc.driver_port, drv_clk, sc.check)
            rcv_hits = _matching_delays(rcv_pool, "input", sc.receiver_port, rcv_clk, sc.check)
            drv_vals = tuple(h.delay_ns for h in drv_hits)
            rcv_vals = tuple(h.delay_ns for h in rcv_hits)

            if not drv_hits:
                sc_findings.append(
                    BudgetFinding(
                        code="IOB-001",
                        severity="error",
                        interface=iface.name,
                        scenario=sc.scenario,
                        mode=sc.mode,
                        check=sc.check,
                        message=(
                            f"missing driver set_output_delay in '{iface.driver_block}' "
                            f"for port '{sc.driver_port}' on clock '{drv_clk}' ({sc.check})"
                        ),
                        port=sc.driver_port,
                        clock=drv_clk,
                        expected_value=f"{sc.driver_delay_ns:g}ns",
                        actual_value="missing",
                        delta="N/A",
                    )
                )
            elif not any(abs(h.delay_ns - sc.driver_delay_ns) <= 1e-6 for h in drv_hits):
                seen = ", ".join(f"{h.delay_ns:g}ns" for h in drv_hits)
                best_drv = min(drv_hits, key=lambda h: abs(h.delay_ns - sc.driver_delay_ns))
                delta_drv = best_drv.delay_ns - sc.driver_delay_ns
                sc_findings.append(
                    BudgetFinding(
                        code="IOB-003",
                        severity="error",
                        interface=iface.name,
                        scenario=sc.scenario,
                        mode=sc.mode,
                        check=sc.check,
                        message=(
                            f"driver SDC drift in '{iface.driver_block}' on '{sc.driver_port}': "
                            f"manifest expects {sc.driver_delay_ns:g}ns, SDC declares {seen}"
                        ),
                        port=sc.driver_port,
                        clock=clk,
                        expected_value=f"{sc.driver_delay_ns:g}ns",
                        actual_value=seen,
                        delta=f"{delta_drv:+g}ns",
                    )
                )

            if not rcv_hits:
                sc_findings.append(
                    BudgetFinding(
                        code="IOB-002",
                        severity="error",
                        interface=iface.name,
                        scenario=sc.scenario,
                        mode=sc.mode,
                        check=sc.check,
                        message=(
                            f"missing receiver set_input_delay in '{iface.receiver_block}' "
                            f"for port '{sc.receiver_port}' on clock '{rcv_clk}' ({sc.check})"
                        ),
                        port=sc.receiver_port,
                        clock=rcv_clk,
                        expected_value=f"{sc.receiver_delay_ns:g}ns",
                        actual_value="missing",
                        delta="N/A",
                    )
                )
            elif not any(abs(h.delay_ns - sc.receiver_delay_ns) <= 1e-6 for h in rcv_hits):
                seen = ", ".join(f"{h.delay_ns:g}ns" for h in rcv_hits)
                best_rcv = min(rcv_hits, key=lambda h: abs(h.delay_ns - sc.receiver_delay_ns))
                delta_rcv = best_rcv.delay_ns - sc.receiver_delay_ns
                sc_findings.append(
                    BudgetFinding(
                        code="IOB-004",
                        severity="error",
                        interface=iface.name,
                        scenario=sc.scenario,
                        mode=sc.mode,
                        check=sc.check,
                        message=(
                            f"receiver SDC drift in '{iface.receiver_block}' on '{sc.receiver_port}': "
                            f"manifest expects {sc.receiver_delay_ns:g}ns, SDC declares {seen}"
                        ),
                        port=sc.receiver_port,
                        clock=clk,
                        expected_value=f"{sc.receiver_delay_ns:g}ns",
                        actual_value=seen,
                        delta=f"{delta_rcv:+g}ns",
                    )
                )

            if sc.check == "setup":
                used_ns = (
                    sc.driver_delay_ns
                    + sc.interconnect_delay_ns
                    + sc.receiver_delay_ns
                    + sc.margin_ns
                )
                slack_ns = period - used_ns
                if used_ns > period + 1e-9:
                    sc_findings.append(
                        BudgetFinding(
                            code="IOB-005",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"setup budget overrun: {sc.driver_delay_ns:g} + "
                                f"{sc.interconnect_delay_ns:g} + {sc.receiver_delay_ns:g} + "
                                f"{sc.margin_ns:g} = {used_ns:g}ns > period {period:g}ns "
                                f"(slack={slack_ns:g}ns)"
                            ),
                            port=f"{sc.driver_port} -> {sc.receiver_port}",
                            clock=clk,
                            expected_value=f"<= {period:g}ns",
                            actual_value=f"{used_ns:g}ns",
                            delta=f"{used_ns - period:+g}ns",
                        )
                    )
            else:
                used_ns = sc.driver_delay_ns + sc.interconnect_delay_ns + sc.receiver_delay_ns
                slack_ns = used_ns - sc.margin_ns
                if used_ns < sc.margin_ns - 1e-9:
                    sc_findings.append(
                        BudgetFinding(
                            code="IOB-006",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"hold budget violation: {sc.driver_delay_ns:g} + "
                                f"{sc.interconnect_delay_ns:g} + {sc.receiver_delay_ns:g} = "
                                f"{used_ns:g}ns < hold_margin {sc.margin_ns:g}ns "
                                f"(slack={slack_ns:g}ns)"
                            ),
                            port=f"{sc.driver_port} -> {sc.receiver_port}",
                            clock=clk,
                            expected_value=f">= {sc.margin_ns:g}ns",
                            actual_value=f"{used_ns:g}ns",
                            delta=f"{used_ns - sc.margin_ns:+g}ns",
                        )
                    )

            passed = len(sc_findings) == 0
            results.append(
                BudgetScenarioResult(
                    interface=iface.name,
                    scenario=sc.scenario,
                    mode=sc.mode,
                    check=sc.check,
                    driver_block=iface.driver_block,
                    receiver_block=iface.receiver_block,
                    driver_port=sc.driver_port,
                    receiver_port=sc.receiver_port,
                    clock=clk,
                    period_ns=period,
                    driver_delay_ns=sc.driver_delay_ns,
                    interconnect_delay_ns=sc.interconnect_delay_ns,
                    receiver_delay_ns=sc.receiver_delay_ns,
                    margin_ns=sc.margin_ns,
                    used_ns=used_ns,
                    slack_ns=slack_ns,
                    passed=passed,
                    findings=sc_findings,
                    driver_sdc_values=drv_vals,
                    receiver_sdc_values=rcv_vals,
                    corner=corner,
                )
            )
            all_findings.extend(sc_findings)

        # Missing-scenario detection (IOB-007)
        for req_sc in effective_required:
            if req_sc in defined_sc_names:
                continue
            sc_def = manifest.scenarios.get(req_sc)
            if sc_def is not None:
                req_mode, req_corner, req_check = sc_def.mode, sc_def.corner, sc_def.check
            elif req_sc in STANDARD_SCENARIO_MATRIX:
                req_mode, req_corner, req_check = STANDARD_SCENARIO_MATRIX[req_sc]
            else:
                req_mode, req_corner, req_check = "unknown", "", "setup"
            miss_finding = BudgetFinding(
                code="IOB-007",
                severity="error",
                interface=iface.name,
                scenario=req_sc,
                mode=req_mode,
                check=req_check,
                message=(
                    f"missing scenario '{req_sc}' (mode={req_mode}, "
                    f"corner={req_corner or 'unspecified'}, check={req_check}) "
                    f"for interface '{iface.name}'"
                ),
                port="-",
                clock=iface.clock,
                expected_value=f"{req_mode}/{req_corner or '-'}/{req_check}",
                actual_value="missing",
                delta="N/A",
            )
            results.append(
                BudgetScenarioResult(
                    interface=iface.name,
                    scenario=req_sc,
                    mode=req_mode,
                    check=req_check,
                    driver_block=iface.driver_block,
                    receiver_block=iface.receiver_block,
                    driver_port="-",
                    receiver_port="-",
                    clock=iface.clock,
                    period_ns=iface.period_ns,
                    driver_delay_ns=0.0,
                    interconnect_delay_ns=0.0,
                    receiver_delay_ns=0.0,
                    margin_ns=0.0,
                    used_ns=0.0,
                    slack_ns=0.0,
                    passed=False,
                    findings=[miss_finding],
                    corner=req_corner,
                )
            )
            all_findings.append(miss_finding)

    passed_checks = sum(1 for r in results if r.passed)
    failed_checks = len(results) - passed_checks
    net_rep = None
    if context is not None:
        from rta.engine.budget.netlist_validation import validate_budget_against_netlist
        net_rep = validate_budget_against_netlist(
            manifest,
            context,
            block_instances=block_instances,
            rtl_info=rtl_info,
            validation_source=validation_source,
            compare_manifest_ctx=compare_manifest_ctx,
        )
        all_findings.extend(net_rep.findings)

    from rta.engine.budget.cdc_validation import validate_budget_cdc
    cdc_rep = validate_budget_cdc(
        manifest,
        sdc_texts=sdc_texts,
        scenario_filter=scenario_filter,
        context=context,
        rtl_info=rtl_info,
        strict=check_cdc,
    )
    all_findings.extend(cdc_rep.findings)

    gov_rep = getattr(manifest, "governance_report", None)
    if gov_rep is not None:
        for gf in gov_rep.findings:
            all_findings.append(
                BudgetFinding(
                    code=gf.code,
                    severity=gf.severity,
                    interface="-",
                    scenario="-",
                    mode="governance",
                    check="integrity",
                    message=gf.message,
                    port=gf.field,
                    clock="-",
                    expected_value=gf.expected_value,
                    actual_value=gf.actual_value,
                    delta="TAMPERED" if gf.code in ("IOB-GOV-001", "IOB-GOV-002") else "",
                )
            )

    return BudgetValidationReport(
        passed=(
            failed_checks == 0
            and (net_rep is None or net_rep.passed)
            and cdc_rep.passed
            and (gov_rep is None or gov_rep.passed)
        ),
        total_checks=len(results),
        passed_checks=passed_checks,
        failed_checks=failed_checks,
        results=results,
        findings=all_findings,
        netlist_report=net_rep,
        cdc_report=cdc_rep,
        governance_report=gov_rep,
    )


def format_budget_report(report: BudgetValidationReport, fmt: str = "text") -> str:
    """Format a ``BudgetValidationReport`` as ``text``, ``json``, or ``csv``."""
    if fmt == "json":
        return json.dumps(report.to_dict(), indent=2)

    gov_rep = getattr(report, "governance_report", None)
    gov_active = bool(gov_rep is not None and (gov_rep.has_governance or not gov_rep.passed))

    if fmt == "csv":
        cdc_lookup: Dict[Tuple[str, str], Any] = {}
        if getattr(report, "cdc_report", None) is not None:
            for ic in report.cdc_report.interface_checks:
                cdc_lookup[(ic.interface, ic.scenario)] = ic
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        headers = [
            "interface", "scenario", "mode", "check", "clock", "period_ns",
            "driver_ns", "interconnect_ns", "receiver_ns", "margin_ns", "used_ns",
            "slack_ns", "crossing_type", "protocol", "synchronizer_stages",
            "stability_assumption", "owner", "rationale", "cdc_reason",
        ]
        if gov_active:
            headers.extend(["budget_owner", "revision", "approval_status", "integrity_status"])
        headers.extend(["finding_ids", "status"])
        writer.writerow(headers)
        for r in report.results:
            ic = cdc_lookup.get((r.interface, r.scenario))
            ctype = ic.crossing_type if ic else ""
            proto = ic.protocol if ic else ""
            stages = str(ic.synchronizer_stages) if (ic and ic.synchronizer_stages is not None) else ""
            stab = ic.stability_assumption if ic else ""
            owner = ic.owner if ic else ""
            rat = ic.rationale if ic else ""
            cdc_reason = ic.cdc_reason if ic else ""
            status = "PASS" if r.passed else "FAIL"
            fids = ";".join(compute_budget_finding_id(f) for f in r.findings)
            row = [
                r.interface, r.scenario, r.mode, r.check, r.clock,
                f"{r.period_ns:g}", f"{r.driver_delay_ns:g}", f"{r.interconnect_delay_ns:g}",
                f"{r.receiver_delay_ns:g}", f"{r.margin_ns:g}", f"{r.used_ns:g}",
                f"{r.slack_ns:g}", ctype, proto, stages, stab, owner, rat, cdc_reason,
            ]
            if gov_active and gov_rep is not None:
                row.extend([
                    gov_rep.owner or "",
                    str(gov_rep.revision),
                    gov_rep.approval_status or "draft",
                    gov_rep.integrity_status,
                ])
            row.extend([fids, status])
            writer.writerow(row)
        return buf.getvalue().rstrip("\n")

    status_lbl = "PASS" if report.passed else "FAIL"
    active_errors = sum(
        1
        for f in report.findings
        if not getattr(f, "waived", False)
        and str(getattr(f, "severity", "error")).lower() in ("error", "fatal")
    )
    active_warnings = sum(
        1
        for f in report.findings
        if not getattr(f, "waived", False)
        and str(getattr(f, "severity", "")).lower() == "warning"
    )
    waived_count = sum(1 for f in report.findings if getattr(f, "waived", False))
    net_err = (
        sum(1 for f in report.netlist_report.findings if not getattr(f, "waived", False))
        if (report.netlist_report is not None and not report.netlist_report.passed)
        else 0
    )
    cdc_err = (
        sum(
            1
            for f in report.cdc_report.findings
            if not getattr(f, "waived", False)
            and str(getattr(f, "severity", "")).lower() in ("error", "fatal")
        )
        if (report.cdc_report is not None and not report.cdc_report.passed)
        else 0
    )
    gov_err = (
        sum(1 for f in report.governance_report.findings if not getattr(f, "waived", False))
        if (report.governance_report is not None and not report.governance_report.passed)
        else 0
    )
    stage_notes = []
    if net_err:
        stage_notes.append(f"netlist={net_err}")
    if cdc_err:
        stage_notes.append(f"cdc={cdc_err}")
    if gov_err:
        stage_notes.append(f"governance={gov_err}")
    stage_suffix = f" [non-timing failures: {', '.join(stage_notes)}]" if stage_notes else ""
    waived_part = f", {waived_count} waived" if waived_count else ""
    lines = [
        f"Ṛta Hierarchical I/O-Budget Report — {status_lbl}",
        f"  Timing Scenarios: {report.passed_checks}/{report.total_checks} passed, "
        f"{report.failed_checks} failed",
        f"  Findings: {active_errors} error(s), {active_warnings} warning(s){waived_part} "
        f"({len(report.findings)} total){stage_suffix}",
        "-" * 72,
    ]

    def _fmt_finding(prefix: str, f: BudgetFinding) -> str:
        fid = compute_budget_finding_id(f)
        if getattr(f, "waived", False):
            rsn = getattr(f, "waiver_reason", "") or "waived"
            return f"{prefix}[WAIVED] [{f.code}] (id={fid}) {f.message} (waived: {rsn})"
        return f"{prefix}[{f.code}] (id={fid}) {f.message}"

    # Large budgets (hundreds of interfaces x 4 corners) produced thousands of
    # near-identical PASS lines. Aggregate successful scenario checks per
    # interface once the report is big; failures always keep full detail and
    # --format json still carries every scenario.
    _aggregate = len(report.results) > 24
    _pass_groups: Dict[str, list] = {}
    _pass_order: list = []
    for r in report.results:
        tag = (
            "WAIVED"
            if (r.passed and r.findings and all(getattr(f, "waived", False) for f in r.findings))
            else ("PASS" if r.passed else "FAIL")
        )
        if _aggregate and tag == "PASS" and not r.findings:
            if r.interface not in _pass_groups:
                _pass_groups[r.interface] = []
                _pass_order.append(r.interface)
            _pass_groups[r.interface].append(r)
            continue
        lines.append(
            f"  [{tag}] {r.interface} ({r.scenario} / {r.mode} / {r.check}): "
            f"drv={r.driver_delay_ns:g} + ic={r.interconnect_delay_ns:g} + "
            f"rcv={r.receiver_delay_ns:g} + margin={r.margin_ns:g} "
            f"(period={r.period_ns:g}ns, slack={r.slack_ns:+.3f}ns)"
        )
        for f in r.findings:
            lines.append(_fmt_finding("         ", f))
    for _iface in _pass_order:
        _rows = _pass_groups[_iface]
        _worst = min(_rows, key=lambda x: x.slack_ns)
        lines.append(
            f"  [PASS] {_iface}: {len(_rows)} scenario check(s) passed, "
            f"worst slack={_worst.slack_ns:+.3f}ns ({_worst.scenario}), "
            f"period={_worst.period_ns:g}ns"
        )
    if report.netlist_report is not None:
        nr = report.netlist_report
        n_tag = "PASS" if nr.passed else "FAIL"
        lines.append("-" * 72)
        src_lbl = {
            "real_rtl": "Real RTL",
            "manifest_only": "Modeled Manifest Only",
            "both": "Real RTL + Modeled Manifest Comparison",
        }.get(getattr(nr, "validation_source", "manifest_only"), "Manifest")
        lines.append(
            f"  Netlist Structural & Connectivity ({nr.top_module} | {src_lbl}) — {n_tag} "
            f"({len(nr.checks)} interfaces, {len(nr.findings)} errors)"
        )
        if getattr(nr, "rtl_files", None):
            lines.append(f"    RTL sources analyzed: {len(nr.rtl_files)} files")
        for chk in nr.checks:
            ctag = "OK" if chk.connected else "FAIL"
            nets = ", ".join(chk.shared_nets) or "none"
            lines.append(
                f"    [{ctag}] {chk.interface}: "
                f"{', '.join(chk.driver.matched_objects) or 'UNRESOLVED'} -> "
                f"{', '.join(chk.receiver.matched_objects) or 'UNRESOLVED'} (nets: {nets})"
            )
        mc = getattr(nr, "manifest_comparison", None)
        if mc is not None:
            mc_tag = "MATCH" if mc.matched else f"MISMATCH ({len(mc.differences)} differences)"
            lines.append(f"    Manifest vs Real RTL: {mc_tag}")
        for f in nr.findings:
            lines.append(_fmt_finding("    ", f))
    cdc_rep = getattr(report, "cdc_report", None)
    if cdc_rep is not None and (
        cdc_rep.strict_mode
        or cdc_rep.findings
        or any(ic.driver_clock != ic.receiver_clock for ic in cdc_rep.interface_checks)
    ):
        c_tag = "PASS" if cdc_rep.passed else "FAIL"
        lines.append("-" * 72)
        lines.append(
            f"  Clock-Domain & CDC Validation — {c_tag} "
            f"(clocks={len(cdc_rep.clocks_discovered)}, groups={len(cdc_rep.declared_clock_groups)}, "
            f"missing_groups={len(cdc_rep.missing_clock_groups)}, violations={len(cdc_rep.findings)})"
        )
        for ic in cdc_rep.interface_checks:
            itag = "OK" if ic.passed else "FAIL"
            meta_parts: List[str] = [ic.relationship]
            if ic.crossing_type:
                meta_parts.append(f"type={ic.crossing_type}")
            if ic.protocol:
                meta_parts.append(f"protocol={ic.protocol}")
            if ic.synchronizer_stages is not None:
                meta_parts.append(f"stages={ic.synchronizer_stages}")
            if ic.stability_assumption:
                meta_parts.append(f"stability={ic.stability_assumption}")
            if ic.owner:
                meta_parts.append(f"owner={ic.owner}")
            if ic.rationale:
                meta_parts.append(f"rationale={ic.rationale}")
            meta_parts.append(f"group={'yes' if ic.clock_group_covered else 'no'}")
            meta_parts.append(f"eff={ic.effective_period_ns:g}ns")
            lines.append(
                f"    [{itag}] {ic.interface} ({ic.scenario}): {ic.driver_clock} -> {ic.receiver_clock} "
                f"[{', '.join(meta_parts)}]"
            )
            if ic.cdc_reason:
                lines.append(f"         reason: {ic.cdc_reason}")
        for rc in cdc_rep.reset_checks:
            lines.append(
                f"    [RST:{rc.get('status', '?')}] {rc.get('reset')}: "
                f"sync={rc.get('synchronizer')} sdc={rc.get('sdc_constrained')}"
            )
        for sc_c in cdc_rep.scan_checks:
            lines.append(
                f"    [SCAN:{sc_c.get('status', '?')}] signal={sc_c.get('scan_signal')} "
                f"clock={sc_c.get('scan_clock')}"
            )
        for f in cdc_rep.findings:
            lines.append(_fmt_finding("    ", f))
    if gov_active and gov_rep is not None:
        g_tag = "VERIFIED" if gov_rep.integrity_valid else "TAMPERED"
        lines.append("-" * 72)
        lines.append(
            f"  Budget Governance — {g_tag} | Owner: {gov_rep.owner or '(unassigned)'} | "
            f"Rev: {gov_rep.revision} | Status: {str(gov_rep.approval_status or 'draft').upper()}"
        )
        if gov_rep.required_approvers:
            lines.append(f"    Required Approvers: {', '.join(gov_rep.required_approvers)}")
        if gov_rep.approved_by:
            lines.append(f"    Approved By: {gov_rep.approved_by} @ {gov_rep.approved_at or '-'}")
        if gov_rep.content_hash:
            lines.append(f"    Content Hash: {gov_rep.content_hash}")
        for gf in gov_rep.findings:
            lines.append(f"    [{gf.code}] (id={compute_budget_finding_id(gf)}) {gf.message}")
    return "\n".join(lines)


def generate_budget_sdcs(
    manifest: BudgetManifest,
    out_dir: str,
    *,
    per_scenario: bool = False,
) -> Dict[str, str]:
    """Synthesize clean block ``.sdc`` files from ``manifest`` into ``out_dir``.

    When ``per_scenario=False`` (default), writes one ``<block>.sdc`` per block.
    When ``per_scenario=True``, writes ``<out_dir>/<scenario>/<block>.sdc`` for
    every scenario plus ``<out_dir>/budget_manifest.json`` referencing those files.
    """
    out_path = Path(out_dir)
    try:
        out_path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BudgetManifestError(f"cannot create SDC output directory '{out_dir}': {exc}") from exc

    if per_scenario:
        return _generate_per_scenario_sdcs(manifest, out_path)

    block_clocks: Dict[str, Dict[str, float]] = {b: {} for b in manifest.blocks}
    block_io_lines: Dict[str, List[str]] = {b: [] for b in manifest.blocks}
    seen_io: Dict[str, set] = {b: set() for b in manifest.blocks}
    seen_port_clk_mm: Dict[str, set] = {b: set() for b in manifest.blocks}

    for iface in manifest.interfaces:
        for sc in iface.scenarios:
            clk = sc.clock or iface.clock
            period = sc.period_ns if sc.period_ns is not None else iface.period_ns
            mm_flag = "-max" if sc.check == "setup" else "-min"

            block_clocks[iface.driver_block].setdefault(clk, period)
            block_clocks[iface.receiver_block].setdefault(clk, period)

            drv_sig = ("output", sc.driver_port, clk, mm_flag, sc.driver_delay_ns)
            if drv_sig not in seen_io[iface.driver_block]:
                seen_io[iface.driver_block].add(drv_sig)
                pcm = ("output", sc.driver_port, clk, mm_flag)
                add_flag = " -add_delay" if pcm in seen_port_clk_mm[iface.driver_block] else ""
                seen_port_clk_mm[iface.driver_block].add(pcm)
                block_io_lines[iface.driver_block].append(
                    f"set_output_delay {mm_flag}{add_flag} -clock {clk} "
                    f"{sc.driver_delay_ns:g} [get_ports {{{sc.driver_port}}}]"
                )

            rcv_sig = ("input", sc.receiver_port, clk, mm_flag, sc.receiver_delay_ns)
            if rcv_sig not in seen_io[iface.receiver_block]:
                seen_io[iface.receiver_block].add(rcv_sig)
                pcm = ("input", sc.receiver_port, clk, mm_flag)
                add_flag = " -add_delay" if pcm in seen_port_clk_mm[iface.receiver_block] else ""
                seen_port_clk_mm[iface.receiver_block].add(pcm)
                block_io_lines[iface.receiver_block].append(
                    f"set_input_delay {mm_flag}{add_flag} -clock {clk} "
                    f"{sc.receiver_delay_ns:g} [get_ports {{{sc.receiver_port}}}]"
                )

    written: Dict[str, str] = {}
    for bname, orig_path in manifest.blocks.items():
        fname = os.path.basename(orig_path) or f"{bname}.sdc"
        dest = out_path / fname
        lines = [
            f"# Generated by Rta I/O-Budget Engine for block '{bname}'",
            "# NOTE: Partial boundary SDC scaffold synthesized by Rta I/O-Budget Engine (only budgeted interface ports constrained)",
            "set sdc_version 2.2",
            "",
        ]
        for clk, period in sorted(block_clocks[bname].items()):
            lines.append(f"create_clock -name {clk} -period {period:g} [get_ports {clk}]")
        if block_io_lines[bname]:
            lines.append("")
            lines.extend(block_io_lines[bname])
        lines.append("")
        try:
            dest.write_text("\n".join(lines), encoding="utf-8")
        except OSError as exc:
            raise BudgetManifestError(f"cannot write generated SDC '{dest}': {exc}") from exc
        written[bname] = str(dest)

    return written


def serialize_budget_manifest_dict(
    manifest: BudgetManifest,
    *,
    blocks_override: Optional[Dict[str, Any]] = None,
    scenarios_override: Optional[Dict[str, Any]] = None,
    delay_overrides: Optional[Dict[Tuple[str, str], Tuple[float, float]]] = None,
) -> Dict[str, Any]:
    """Serialize a ``BudgetManifest`` back to JSON dict preserving all CDC/clock/reset/scan metadata."""
    overrides = delay_overrides or {}
    out_ifaces: List[Dict[str, Any]] = []
    for iface in manifest.interfaces:
        out_scs: List[Dict[str, Any]] = []
        for sc in iface.scenarios:
            drv_d, rcv_d = overrides.get(
                (iface.name, sc.scenario),
                (sc.driver_delay_ns, sc.receiver_delay_ns),
            )
            d_key = "output_delay_max_ns" if sc.check == "setup" else "output_delay_min_ns"
            r_key = "input_delay_max_ns" if sc.check == "setup" else "input_delay_min_ns"
            m_key = "setup_margin_ns" if sc.check == "setup" else "hold_margin_ns"
            drv_obj: Dict[str, Any] = {"port": sc.driver_port, d_key: drv_d}
            if sc.driver_clock:
                drv_obj["clock"] = sc.driver_clock
            if sc.driver_period_ns is not None:
                drv_obj["period_ns"] = sc.driver_period_ns
            rcv_obj: Dict[str, Any] = {"port": sc.receiver_port, r_key: rcv_d}
            if sc.receiver_clock:
                rcv_obj["clock"] = sc.receiver_clock
            if sc.receiver_period_ns is not None:
                rcv_obj["period_ns"] = sc.receiver_period_ns
            sc_dict: Dict[str, Any] = {
                "scenario": sc.scenario,
                "mode": sc.mode,
                "corner": sc.corner or _infer_corner(sc.scenario, sc.mode),
                "check": sc.check,
                "driver": drv_obj,
                "receiver": rcv_obj,
                "interconnect_delay_ns": sc.interconnect_delay_ns,
                m_key: sc.margin_ns,
            }
            if sc.clock:
                sc_dict["clock"] = sc.clock
            if sc.period_ns is not None:
                sc_dict["period_ns"] = sc.period_ns
            if sc.clock_relationship:
                sc_dict["clock_relationship"] = sc.clock_relationship
            if sc.cdc_synchronizer:
                sc_dict["cdc_synchronizer"] = sc.cdc_synchronizer
            if sc.max_cdc_delay_ns is not None:
                sc_dict["max_cdc_delay_ns"] = sc.max_cdc_delay_ns
            if sc.crossing_type:
                sc_dict["crossing_type"] = sc.crossing_type
            if sc.protocol:
                sc_dict["protocol"] = sc.protocol
            if sc.stability_assumption:
                sc_dict["stability_assumption"] = sc.stability_assumption
            if sc.data_width is not None:
                sc_dict["data_width"] = sc.data_width
            if sc.gray_coded is not None:
                sc_dict["gray_coded"] = sc.gray_coded
            if sc.valid_ready is not None:
                sc_dict["valid_ready"] = sc.valid_ready
            if sc.synchronizer_stages is not None:
                sc_dict["synchronizer_stages"] = sc.synchronizer_stages
            if sc.owner:
                sc_dict["owner"] = sc.owner
            if sc.rationale:
                sc_dict["rationale"] = sc.rationale
            out_scs.append(sc_dict)

        if_dict: Dict[str, Any] = {
            "name": iface.name,
            "driver_block": iface.driver_block,
            "receiver_block": iface.receiver_block,
            "clock": iface.clock,
            "period_ns": iface.period_ns,
            "scenarios": out_scs,
        }
        if iface.driver_clock:
            if_dict["driver_clock"] = iface.driver_clock
        if iface.receiver_clock:
            if_dict["receiver_clock"] = iface.receiver_clock
        if iface.clock_relationship:
            if_dict["clock_relationship"] = iface.clock_relationship
        if iface.cdc_synchronizer:
            if_dict["cdc_synchronizer"] = iface.cdc_synchronizer
        if iface.max_cdc_delay_ns is not None:
            if_dict["max_cdc_delay_ns"] = iface.max_cdc_delay_ns
        if iface.crossing_type:
            if_dict["crossing_type"] = iface.crossing_type
        if iface.protocol:
            if_dict["protocol"] = iface.protocol
        if iface.stability_assumption:
            if_dict["stability_assumption"] = iface.stability_assumption
        if iface.data_width is not None:
            if_dict["data_width"] = iface.data_width
        if iface.gray_coded is not None:
            if_dict["gray_coded"] = iface.gray_coded
        if iface.valid_ready is not None:
            if_dict["valid_ready"] = iface.valid_ready
        if iface.synchronizer_stages is not None:
            if_dict["synchronizer_stages"] = iface.synchronizer_stages
        if iface.owner:
            if_dict["owner"] = iface.owner
        if iface.rationale:
            if_dict["rationale"] = iface.rationale
        out_ifaces.append(if_dict)

    payload: Dict[str, Any] = {}
    if manifest.chip:
        payload["chip"] = manifest.chip
    if manifest.owner:
        payload["owner"] = manifest.owner
    if manifest.required_approvers:
        payload["required_approvers"] = list(manifest.required_approvers)
    if manifest.revision or manifest.revision_history or manifest.approval_status or manifest.content_hash:
        payload["revision"] = manifest.revision
    if manifest.approval_status:
        payload["approval_status"] = manifest.approval_status
    if manifest.approved_by:
        payload["approved_by"] = manifest.approved_by
    if manifest.approved_at:
        payload["approved_at"] = manifest.approved_at
    if manifest.change_reason:
        payload["change_reason"] = manifest.change_reason
    if manifest.cdc_validation is not None:
        payload["cdc_validation"] = manifest.cdc_validation
    if manifest.clock_domains:
        payload["clocks"] = dict(manifest.clock_domains)
    if manifest.clock_groups:
        payload["clock_groups"] = list(manifest.clock_groups)
    if manifest.resets:
        payload["resets"] = list(manifest.resets)
    if manifest.scan_config:
        payload["scan"] = dict(manifest.scan_config)
    payload["blocks"] = blocks_override if blocks_override is not None else (manifest.raw_blocks or manifest.blocks)
    if scenarios_override is not None:
        payload["scenarios"] = scenarios_override
    elif manifest.scenarios:
        sc_map: Dict[str, Any] = {}
        for k, v in manifest.scenarios.items():
            entry: Dict[str, Any] = {"mode": v.mode, "corner": v.corner, "check": v.check}
            b_ovr: Dict[str, str] = {}
            for (b_ref, sc_ref), spath in manifest.scenario_blocks.items():
                if sc_ref == k:
                    raw_b = manifest.raw_blocks.get(b_ref)
                    if isinstance(raw_b, dict) and sc_ref in raw_b:
                        continue
                    b_ovr[b_ref] = spath
            if b_ovr:
                entry["blocks"] = b_ovr
            sc_map[k] = entry
        payload["scenarios"] = sc_map
    payload["interfaces"] = out_ifaces
    if manifest.approvals:
        payload["approvals"] = list(manifest.approvals)
    if manifest.revision_history:
        payload["revision_history"] = list(manifest.revision_history)
    if manifest.content_hash:
        payload["content_hash"] = manifest.content_hash
    return payload


def _generate_per_scenario_sdcs(manifest: BudgetManifest, out_path: Path) -> Dict[str, str]:
    """Generate ``<out_path>/<scenario>/<block>.sdc`` + ``budget_manifest.json``."""
    scenario_order: List[str] = list(manifest.scenarios.keys())
    for iface in manifest.interfaces:
        for sc in iface.scenarios:
            if sc.scenario not in scenario_order:
                scenario_order.append(sc.scenario)

    written: Dict[str, str] = {}
    blocks_manifest: Dict[str, Dict[str, str]] = {b: {} for b in manifest.blocks}
    scenarios_manifest: Dict[str, Dict[str, str]] = {}

    top_blocks = [b for b in manifest.blocks if b == "top" or b.endswith("_top")]
    primary_top_blk = top_blocks[0] if top_blocks else (sorted(manifest.blocks)[0] if manifest.blocks else "")

    for sc_name in scenario_order:
        sc_dir = out_path / sc_name
        sc_dir.mkdir(parents=True, exist_ok=True)
        sc_def = manifest.scenarios.get(sc_name)

        blk_clocks: Dict[str, Dict[str, Tuple[float, str]]] = {b: {} for b in manifest.blocks}
        blk_lines: Dict[str, List[str]] = {b: [] for b in manifest.blocks}
        seen_io: Dict[str, set] = {b: set() for b in manifest.blocks}
        sc_mode = sc_def.mode if sc_def else ""
        sc_corner = sc_def.corner if sc_def else ""
        sc_check = sc_def.check if sc_def else ""

        for iface in manifest.interfaces:
            for sc in iface.scenarios:
                if sc.scenario != sc_name:
                    continue
                sc_mode = sc_mode or sc.mode
                sc_corner = sc_corner or sc.corner or _infer_corner(sc_name, sc.mode)
                sc_check = sc_check or sc.check
                clk = sc.clock or iface.clock
                drv_clk = sc.driver_clock or iface.driver_clock or clk
                rcv_clk = sc.receiver_clock or iface.receiver_clock or clk
                period = sc.period_ns if sc.period_ns is not None else iface.period_ns
                drv_period = sc.driver_period_ns if sc.driver_period_ns is not None else period
                rcv_period = sc.receiver_period_ns if sc.receiver_period_ns is not None else period
                mm_flag = "-max" if sc.check == "setup" else "-min"

                drv_cport = str((manifest.clock_domains.get(drv_clk) or {}).get("port", "") or drv_clk)
                rcv_cport = str((manifest.clock_domains.get(rcv_clk) or {}).get("port", "") or rcv_clk)
                blk_clocks[iface.driver_block].setdefault(drv_clk, (drv_period, drv_cport))
                blk_clocks[iface.receiver_block].setdefault(rcv_clk, (rcv_period, rcv_cport))

                drv_sig = ("output", sc.driver_port, drv_clk, mm_flag, sc.driver_delay_ns)
                if drv_sig not in seen_io[iface.driver_block]:
                    seen_io[iface.driver_block].add(drv_sig)
                    blk_lines[iface.driver_block].append(
                        f"set_output_delay {mm_flag} -clock {drv_clk} "
                        f"{sc.driver_delay_ns:g} [get_ports {{{sc.driver_port}}}]"
                    )
                rcv_sig = ("input", sc.receiver_port, rcv_clk, mm_flag, sc.receiver_delay_ns)
                if rcv_sig not in seen_io[iface.receiver_block]:
                    seen_io[iface.receiver_block].add(rcv_sig)
                    blk_lines[iface.receiver_block].append(
                        f"set_input_delay {mm_flag} -clock {rcv_clk} "
                        f"{sc.receiver_delay_ns:g} [get_ports {{{sc.receiver_port}}}]"
                    )

        if sc_mode and sc_check:
            scenarios_manifest[sc_name] = {
                "mode": sc_mode,
                "corner": sc_corner or _infer_corner(sc_name, sc_mode),
                "check": sc_check,
            }

        for bname, orig_path in manifest.blocks.items():
            fname = os.path.basename(orig_path) or f"{bname}.sdc"
            dest = sc_dir / fname
            if bname == primary_top_blk:
                for cname, cfg in manifest.clock_domains.items():
                    if isinstance(cfg, dict) and isinstance(cfg.get("period_ns"), (int, float)):
                        cport = str(cfg.get("port", "") or cname)
                        blk_clocks[bname].setdefault(cname, (float(cfg["period_ns"]), cport))

            lines = [
                f"# Generated by Rta I/O-Budget Engine for block '{bname}' - scenario '{sc_name}'",
                "# NOTE: Partial boundary SDC scaffold synthesized by Rta I/O-Budget Engine (only budgeted interface ports constrained)",
                f"# mode={sc_mode or '-'} corner={sc_corner or '-'} check={sc_check or '-'}",
                "set sdc_version 2.2",
                "",
            ]
            for clk, (period, cport) in sorted(blk_clocks[bname].items()):
                lines.append(f"create_clock -name {clk} -period {period:g} [get_ports {cport}]")
            if bname == primary_top_blk:
                for mg in manifest.clock_groups:
                    if isinstance(mg, dict) and len(mg.get("groups", []) or []) >= 2:
                        gtype = str(mg.get("type", "asynchronous")).lstrip("-")
                        g_args = " ".join(f"-group {{{' '.join(str(x) for x in g)}}}" for g in mg["groups"])
                        lines.append(f"set_clock_groups -{gtype} {g_args}")
                scan_sig = str(manifest.scan_config.get("enable_signal", "") or "").strip()
                if scan_sig:
                    s_val = str(
                        manifest.scan_config.get("scan_value", "1")
                        if sc_mode.lower() == "scan"
                        else manifest.scan_config.get("functional_value", "0")
                    )
                    lines.append(f"set_case_analysis {s_val} [get_ports {scan_sig}]")
                for rc in manifest.resets:
                    rname = str(rc.get("name", "") or "").strip()
                    if rname:
                        lines.append(f"set_max_delay 10.0 -from [get_ports {rname}]")
                        lines.append(f"set_false_path -hold -from [get_ports {rname}]")
            if blk_lines[bname]:
                lines.append("")
                lines.extend(blk_lines[bname])
            lines.append("")
            try:
                dest.write_text("\n".join(lines), encoding="utf-8")
            except OSError as exc:
                raise BudgetManifestError(f"cannot write generated SDC '{dest}': {exc}") from exc
            rel_path = f"{sc_name}/{fname}"
            blocks_manifest[bname][sc_name] = rel_path
            written[f"{sc_name}/{bname}"] = str(dest)

    manifest_payload = serialize_budget_manifest_dict(
        manifest,
        blocks_override=blocks_manifest,
        scenarios_override=scenarios_manifest,
    )
    if manifest.content_hash and getattr(manifest, "governance_report", None) is not None and manifest.governance_report.integrity_valid:
        from rta.engine.budget.governance import compute_budget_content_hash
        new_h = compute_budget_content_hash(manifest_payload)
        if new_h != manifest.content_hash:
            manifest_payload["content_hash"] = new_h
            hist = list(manifest_payload.get("revision_history") or [])
            if hist and isinstance(hist[-1], dict):
                hist[-1] = {**hist[-1], "content_hash": new_h}
                manifest_payload["revision_history"] = hist
            apps = list(manifest_payload.get("approvals") or [])
            if apps and isinstance(apps[-1], dict):
                apps[-1] = {**apps[-1], "content_hash": new_h}
                manifest_payload["approvals"] = apps
    manifest_dest = out_path / "budget_manifest.json"
    try:
        manifest_dest.write_text(json.dumps(manifest_payload, indent=2), encoding="utf-8")
    except OSError as exc:
        raise BudgetManifestError(f"cannot write generated manifest '{manifest_dest}': {exc}") from exc
    written["manifest"] = str(manifest_dest)
    return written


def compute_budget_finding_id(finding: BudgetFinding) -> str:
    """Compute a deterministic finding ID for a ``BudgetFinding``."""
    parts = [
        finding.code,
        finding.interface,
        finding.scenario,
        finding.mode,
        finding.check,
        finding.port,
        finding.clock,
    ]
    payload = json.dumps(parts, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()[:16]
    return f"{finding.code}:{digest}"


def apply_budget_waivers(
    report: BudgetValidationReport,
    waivers: Sequence[Any],
    today: Optional[datetime.date] = None,
) -> Any:
    """Apply ``WaiverEntry`` items to ``report`` findings and update pass/fail counts."""
    from waivers import WaiverReport

    ref_day = today if today is not None else datetime.date.today()
    by_id: Dict[Tuple[str, str], Any] = {(w.id, w.rule_id): w for w in waivers}
    matched_ids = set()
    w_report = WaiverReport()

    seen_result_findings = set()
    for res in report.results:
        for f in res.findings:
            seen_result_findings.add(id(f))
            hash_id = compute_budget_finding_id(f)
            slug_id = f"{f.code}:{f.interface}:{f.scenario}"
            w = by_id.get((hash_id, f.code)) or by_id.get((slug_id, f.code))
            if w is None:
                continue
            matched_ids.add(w.id)
            if w.is_expired(ref_day):
                continue
            f.waived = True
            f.waiver_reason = w.reason
            w_report.waived.append({
                "id": w.id,
                "rule_id": w.rule_id,
                "interface": f.interface,
                "scenario": f.scenario,
                "author": w.author,
                "reason": w.reason,
            })
        res.passed = all(f.waived for f in res.findings)

    for f in report.findings:
        if id(f) in seen_result_findings:
            continue
        hash_id = compute_budget_finding_id(f)
        slug_id = f"{f.code}:{f.interface}:{f.scenario}"
        w = by_id.get((hash_id, f.code)) or by_id.get((slug_id, f.code))
        if w is None:
            continue
        matched_ids.add(w.id)
        if w.is_expired(ref_day):
            continue
        f.waived = True
        f.waiver_reason = w.reason
        w_report.waived.append({
            "id": w.id,
            "rule_id": w.rule_id,
            "interface": f.interface,
            "scenario": f.scenario,
            "author": w.author,
            "reason": w.reason,
        })

    for w in waivers:
        if w.is_expired(ref_day):
            d = w.to_dict()
            d["matched"] = w.id in matched_ids
            w_report.expired.append(d)
        if w.id not in matched_ids:
            d = w.to_dict()
            d["expired"] = w.is_expired(ref_day)
            w_report.stale.append(d)

    w_report.active_count = len(w_report.waived)
    w_report.expired_count = len(w_report.expired)
    w_report.stale_count = len(w_report.stale)

    report.passed_checks = sum(1 for r in report.results if r.passed)
    report.failed_checks = len(report.results) - report.passed_checks
    active_extra_errors = any(
        (id(f) not in seen_result_findings)
        and (not getattr(f, "waived", False))
        and str(getattr(f, "severity", "error")).lower() in ("error", "fatal")
        for f in report.findings
    )
    report.passed = (report.failed_checks == 0) and (not active_extra_errors)
    return w_report


def build_budget_snapshot(
    manifest: BudgetManifest,
    report: BudgetValidationReport,
    source_name: str = "",
) -> Dict[str, Any]:
    """Build a deterministic JSON-serializable baseline snapshot for budget CI gating."""
    results_map: Dict[str, Dict[str, Any]] = {}
    findings_map: Dict[str, Dict[str, Any]] = {}

    for res in report.results:
        key = f"{res.interface}::{res.scenario}"
        results_map[key] = {
            "interface": res.interface,
            "scenario": res.scenario,
            "mode": res.mode,
            "corner": res.corner or _infer_corner(res.scenario, res.mode),
            "check": res.check,
            "status": res.effective_status,
            "passed": res.passed,
            "used_ns": round(res.used_ns, 6),
            "slack_ns": round(res.slack_ns, 6),
        }
        for f in res.findings:
            if not f.waived:
                findings_map[compute_budget_finding_id(f)] = f.to_dict()
    for f in report.findings:
        if not f.waived:
            fid = compute_budget_finding_id(f)
            if fid not in findings_map:
                findings_map[fid] = f.to_dict()

    return {
        "schema_version": 1,
        "tool_version": _budget_tool_version(),
        "chip": manifest.chip,
        "source": source_name,
        "summary": {
            "passed": report.passed,
            "total_checks": report.total_checks,
            "passed_checks": report.passed_checks,
            "failed_checks": report.failed_checks,
            "active_violations": len(findings_map),
        },
        "results": results_map,
        "findings": findings_map,
    }


def load_budget_snapshot(path: str) -> Dict[str, Any]:
    """Load and validate a saved budget baseline snapshot JSON file."""
    try:
        raw = Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise BudgetManifestError(
            f"[IOB-BASELINE] cannot read budget baseline '{path}': {exc} "
            f"— verify --baseline path or generate one with '--save-baseline {path}'"
        ) from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BudgetManifestError(
            f"[IOB-BASELINE] malformed budget baseline JSON '{path}': {exc} "
            f"— regenerate with 'rta budget --manifest <file> --save-baseline {path}'"
        ) from exc
    if (
        not isinstance(data, dict)
        or data.get("schema_version") != 1
        or not isinstance(data.get("results"), dict)
        or not isinstance(data.get("findings"), dict)
    ):
        raise BudgetManifestError(
            f"[IOB-BASELINE] invalid budget baseline schema in '{path}' (expected schema_version=1) "
            f"— regenerate with 'rta budget --manifest <file> --save-baseline {path}'"
        )
    return data


def diff_budget_snapshots(
    baseline_snap: Dict[str, Any],
    current_snap: Dict[str, Any],
) -> Dict[str, Any]:
    """Compare baseline and current budget snapshots to detect regressions."""
    base_findings = baseline_snap.get("findings", {})
    cur_findings = current_snap.get("findings", {})
    base_results = baseline_snap.get("results", {})
    cur_results = current_snap.get("results", {})

    new_violations = [
        {"id": fid, **cur_findings[fid]}
        for fid in sorted(set(cur_findings) - set(base_findings))
    ]
    resolved_violations = [
        {"id": fid, **base_findings[fid]}
        for fid in sorted(set(base_findings) - set(cur_findings))
    ]

    new_failures: List[Dict[str, Any]] = []
    new_missing_scenarios: List[Dict[str, Any]] = []
    slack_regressions: List[Dict[str, Any]] = []
    slack_improvements: List[Dict[str, Any]] = []

    for key in sorted(set(base_results) | set(cur_results)):
        b = base_results.get(key)
        c = cur_results.get(key)
        if c is None:
            new_missing_scenarios.append({
                "key": key,
                "interface": b["interface"],
                "scenario": b["scenario"],
                "reason": "scenario removed since baseline",
            })
            continue
        if c.get("status") == "MISSING" and (b is None or b.get("status") != "MISSING"):
            new_missing_scenarios.append({
                "key": key,
                "interface": c["interface"],
                "scenario": c["scenario"],
                "reason": "scenario became MISSING",
            })
        if b is None:
            if not c.get("passed", False):
                new_failures.append({"key": key, "baseline_status": "ABSENT", "current_status": c.get("status")})
            continue
        if b.get("passed", False) and not c.get("passed", False):
            new_failures.append({
                "key": key,
                "baseline_status": b.get("status"),
                "current_status": c.get("status"),
            })
        b_slack = float(b.get("slack_ns", 0.0))
        c_slack = float(c.get("slack_ns", 0.0))
        if c.get("status") not in ("MISSING",) and b.get("status") not in ("MISSING",):
            delta = round(c_slack - b_slack, 6)
            if delta < -1e-6:
                slack_regressions.append({
                    "key": key,
                    "interface": c["interface"],
                    "scenario": c["scenario"],
                    "baseline_slack_ns": b_slack,
                    "current_slack_ns": c_slack,
                    "delta_ns": delta,
                })
            elif delta > 1e-6:
                slack_improvements.append({
                    "key": key,
                    "interface": c["interface"],
                    "scenario": c["scenario"],
                    "baseline_slack_ns": b_slack,
                    "current_slack_ns": c_slack,
                    "delta_ns": delta,
                })

    return {
        "new_violations": new_violations,
        "resolved_violations": resolved_violations,
        "new_failures": new_failures,
        "new_missing_scenarios": new_missing_scenarios,
        "slack_regressions": slack_regressions,
        "slack_improvements": slack_improvements,
    }


BUDGET_GATE_POLICIES = ("BLOCKERS_ONLY", "NO_REGRESSIONS", "STRICT")


def evaluate_budget_gate(
    policy: str,
    baseline_snap: Optional[Dict[str, Any]],
    current_snap: Dict[str, Any],
    diff: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate a deterministic CI gate over budget validation and baseline diff."""
    pol = str(policy or "").upper()
    if pol not in BUDGET_GATE_POLICIES:
        raise BudgetManifestError(
            f"unknown budget gate policy '{policy}' (expected one of {', '.join(BUDGET_GATE_POLICIES)})"
        )
    if pol in ("NO_REGRESSIONS", "STRICT") and baseline_snap is None:
        raise BudgetManifestError(f"--gate {pol} requires --baseline FILE")

    if baseline_snap is not None and pol in ("NO_REGRESSIONS", "STRICT"):
        base_ver = str(baseline_snap.get("tool_version", "") or "").strip()
        cur_ver = str(current_snap.get("tool_version", "") or "").strip()
        if base_ver and cur_ver and base_ver != cur_ver:
            return {
                "policy": pol,
                "result": "FAIL",
                "exit_code": 2,
                "reasons": [
                    f"[IOB-BASELINE] stale budget baseline (generated by v{base_ver}, current tool is v{cur_ver}) "
                    f"— regenerate baseline with 'rta budget --manifest <file> --save-baseline <path>'"
                ],
            }
        base_chip = str(baseline_snap.get("chip", "") or "").strip()
        cur_chip = str(current_snap.get("chip", "") or "").strip()
        if base_chip and cur_chip and base_chip != cur_chip:
            return {
                "policy": pol,
                "result": "FAIL",
                "exit_code": 2,
                "reasons": [
                    f"[IOB-BASELINE] baseline chip '{base_chip}' does not match current manifest chip '{cur_chip}' "
                    f"— pass the matching baseline or regenerate via --save-baseline"
                ],
            }

    if diff is None and baseline_snap is not None:
        diff = diff_budget_snapshots(baseline_snap, current_snap)
    diff = diff or {}

    reasons: List[str] = []
    cur_summary = current_snap.get("summary", {})
    cur_failed = int(cur_summary.get("failed_checks", 0))

    if pol == "BLOCKERS_ONLY":
        if cur_failed > 0:
            reasons.append(f"{cur_failed} failing budget check(s) in current run")
    elif pol == "NO_REGRESSIONS":
        if diff.get("new_violations"):
            reasons.append(f"{len(diff['new_violations'])} new budget violation(s) vs baseline")
        if diff.get("new_failures"):
            reasons.append(f"{len(diff['new_failures'])} pass->fail scenario regression(s)")
        if diff.get("new_missing_scenarios"):
            reasons.append(f"{len(diff['new_missing_scenarios'])} newly missing scenario(s)")
    elif pol == "STRICT":
        if cur_failed > 0:
            reasons.append(f"{cur_failed} failing budget check(s) in current run")
        if diff.get("new_violations"):
            reasons.append(f"{len(diff['new_violations'])} new budget violation(s) vs baseline")
        if diff.get("new_failures"):
            reasons.append(f"{len(diff['new_failures'])} pass->fail scenario regression(s)")
        if diff.get("new_missing_scenarios"):
            reasons.append(f"{len(diff['new_missing_scenarios'])} newly missing scenario(s)")
        if diff.get("slack_regressions"):
            reasons.append(f"{len(diff['slack_regressions'])} scenario slack regression(s)")

    passed = len(reasons) == 0
    return {
        "policy": pol,
        "result": "PASS" if passed else "FAIL",
        "exit_code": 0 if passed else 1,
        "reasons": reasons,
    }


def render_budget_html(
    manifest: BudgetManifest,
    report: BudgetValidationReport,
    *,
    manifest_path: str = "",
    chip: str = "",
    timestamp: str = "",
    include_timestamp: bool = False,
    waiver_report: Any = None,
    gate_result: Optional[Dict[str, Any]] = None,
    sta_proposal: Optional[Dict[str, Any]] = None,
    crosscheck_report: Any = None,
) -> str:
    """Render a self-contained offline HTML report for a budget validation run."""
    from rta.engine.budget.budget_html import render_budget_html as _render

    return _render(
        manifest,
        report,
        manifest_path=manifest_path,
        chip=chip,
        timestamp=timestamp,
        include_timestamp=include_timestamp,
        waiver_report=waiver_report,
        gate_result=gate_result,
        sta_proposal=sta_proposal,
        crosscheck_report=crosscheck_report,
    )


def validate_budget_against_netlist(
    manifest: BudgetManifest,
    ctx: Any,
    *,
    block_instances: Optional[Dict[str, str]] = None,
    rtl_info: Any = None,
    validation_source: str = "manifest_only",
    compare_manifest_ctx: Any = None,
):
    """Validate budget blocks, ports/pins, wildcards, and cross-block connectivity."""
    from rta.engine.budget.netlist_validation import validate_budget_against_netlist as _val

    return _val(
        manifest,
        ctx,
        block_instances=block_instances,
        rtl_info=rtl_info,
        validation_source=validation_source,
        compare_manifest_ctx=compare_manifest_ctx,
    )
