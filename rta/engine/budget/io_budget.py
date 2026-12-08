"""Hierarchical SoC I/O-budget engine for block-to-block and block-to-pad timing contracts.

Validates hierarchical I/O budget manifests against per-block ``.sdc`` files:
  1. Both driver and receiver block ``.sdc`` files declare matching ``set_output_delay`` /
     ``set_input_delay`` constraints on the interface's port pattern and clock.
  2. Setup (or hold) timing budget closure holds across driver budget, interconnect delay,
     receiver budget, and timing margin against ``period_ns``.
  3. Block ``.sdc`` delay values match the manifest's declared delays (SDC-vs-contract drift).
"""

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sdc_preprocess import preprocess_sdc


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


@dataclass(frozen=True)
class BudgetInterface:
    name: str
    driver_block: str
    receiver_block: str
    clock: str
    period_ns: float
    scenarios: Tuple[BudgetScenario, ...]


@dataclass
class BudgetManifest:
    blocks: Dict[str, str]              # block_name -> resolved .sdc path
    interfaces: List[BudgetInterface]
    manifest_dir: str = "."
    raw_blocks: Dict[str, str] = field(default_factory=dict)


@dataclass
class BudgetFinding:
    code: str          # IOB-001..IOB-006
    severity: str      # "error"
    interface: str
    scenario: str
    mode: str
    check: str
    message: str

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "severity": self.severity,
            "interface": self.interface,
            "scenario": self.scenario,
            "mode": self.mode,
            "check": self.check,
            "message": self.message,
        }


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

    def to_dict(self) -> dict:
        return {
            "passed": self.passed,
            "summary": {
                "total_checks": self.total_checks,
                "passed_checks": self.passed_checks,
                "failed_checks": self.failed_checks,
                "violations": len(self.findings),
            },
            "results": [r.to_dict() for r in self.results],
            "findings": [f.to_dict() for f in self.findings],
        }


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
    raw_blocks: Dict[str, str] = {}
    for bname, bpath in data["blocks"].items():
        if not isinstance(bname, str) or not bname.strip():
            raise BudgetManifestError("block names in 'blocks' must be non-empty strings")
        if not isinstance(bpath, str) or not bpath.strip():
            raise BudgetManifestError(f"blocks.{bname} path must be a non-empty string")
        raw_blocks[bname.strip()] = bpath.strip()
        p = Path(bpath.strip())
        resolved = p if p.is_absolute() else (base / p)
        blocks[bname.strip()] = str(resolved)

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

        raw_scenarios = raw_iface.get("scenarios")
        if not isinstance(raw_scenarios, list) or not raw_scenarios:
            raise BudgetManifestError(f"{ictx}.scenarios must be a non-empty list")

        scenarios: List[BudgetScenario] = []
        for s_idx, raw_sc in enumerate(raw_scenarios):
            sctx = f"{ictx}.scenarios[{s_idx}]"
            if not isinstance(raw_sc, dict):
                raise BudgetManifestError(f"{sctx} must be an object")
            sc_name = _require_str(raw_sc, "scenario", sctx)
            mode = _require_str(raw_sc, "mode", sctx)
            check = _require_str(raw_sc, "check", sctx).lower()
            if check not in ("setup", "hold"):
                raise BudgetManifestError(f"{sctx}.check must be 'setup' or 'hold', got {check!r}")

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
            )
        )

    return BudgetManifest(
        blocks=blocks,
        interfaces=interfaces,
        manifest_dir=str(base),
        raw_blocks=raw_blocks,
    )


def load_budget_manifest(path: str, require_sdcs: bool = True) -> BudgetManifest:
    """Read, validate, and optionally verify existence of referenced block SDCs."""
    p = Path(path)
    try:
        raw = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise BudgetManifestError(f"cannot read budget manifest '{path}': {exc}") from exc
    except UnicodeDecodeError as exc:
        raise BudgetManifestError(f"budget manifest '{path}' is not valid UTF-8: {exc}") from exc

    data = _parse_manifest_text(raw, path)
    manifest = validate_budget_data(data, base_dir=str(p.resolve().parent))
    if require_sdcs:
        for bname, bpath in manifest.blocks.items():
            if not Path(bpath).is_file():
                raise BudgetManifestError(
                    f"block '{bname}' SDC file does not exist: '{bpath}'"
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
) -> BudgetValidationReport:
    """Validate all interface scenarios against block SDCs and timing closure equations."""
    block_delays: Dict[str, List[SdcIoDelay]] = {}
    for bname, bpath in manifest.blocks.items():
        if sdc_texts is not None and bname in sdc_texts:
            raw = sdc_texts[bname]
        else:
            try:
                raw = Path(bpath).read_text(encoding="utf-8")
            except OSError as exc:
                raise BudgetManifestError(
                    f"cannot read SDC for block '{bname}' at '{bpath}': {exc}"
                ) from exc
        block_delays[bname] = extract_io_delays(raw)

    results: List[BudgetScenarioResult] = []
    all_findings: List[BudgetFinding] = []

    for iface in manifest.interfaces:
        drv_pool = block_delays[iface.driver_block]
        rcv_pool = block_delays[iface.receiver_block]

        for sc in iface.scenarios:
            clk = sc.clock or iface.clock
            period = sc.period_ns if sc.period_ns is not None else iface.period_ns
            sc_findings: List[BudgetFinding] = []

            drv_hits = _matching_delays(drv_pool, "output", sc.driver_port, clk, sc.check)
            rcv_hits = _matching_delays(rcv_pool, "input", sc.receiver_port, clk, sc.check)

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
                            f"for port '{sc.driver_port}' on clock '{clk}' ({sc.check})"
                        ),
                    )
                )
            elif not any(abs(h.delay_ns - sc.driver_delay_ns) <= 1e-6 for h in drv_hits):
                seen = ", ".join(f"{h.delay_ns:g}ns" for h in drv_hits)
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
                            f"for port '{sc.receiver_port}' on clock '{clk}' ({sc.check})"
                        ),
                    )
                )
            elif not any(abs(h.delay_ns - sc.receiver_delay_ns) <= 1e-6 for h in rcv_hits):
                seen = ", ".join(f"{h.delay_ns:g}ns" for h in rcv_hits)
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
                )
            )
            all_findings.extend(sc_findings)

    passed_checks = sum(1 for r in results if r.passed)
    failed_checks = len(results) - passed_checks
    return BudgetValidationReport(
        passed=(failed_checks == 0),
        total_checks=len(results),
        passed_checks=passed_checks,
        failed_checks=failed_checks,
        results=results,
        findings=all_findings,
    )


def format_budget_report(report: BudgetValidationReport, fmt: str = "text") -> str:
    """Format a ``BudgetValidationReport`` as ``text``, ``json``, or ``csv``."""
    if fmt == "json":
        return json.dumps(report.to_dict(), indent=2)

    if fmt == "csv":
        lines = [
            "interface,scenario,mode,check,clock,period_ns,driver_ns,interconnect_ns,"
            "receiver_ns,margin_ns,used_ns,slack_ns,status"
        ]
        for r in report.results:
            status = "PASS" if r.passed else "FAIL"
            lines.append(
                f"{r.interface},{r.scenario},{r.mode},{r.check},{r.clock},"
                f"{r.period_ns:g},{r.driver_delay_ns:g},{r.interconnect_delay_ns:g},"
                f"{r.receiver_delay_ns:g},{r.margin_ns:g},{r.used_ns:g},{r.slack_ns:g},{status}"
            )
        return "\n".join(lines)

    status_lbl = "PASS" if report.passed else "FAIL"
    lines = [
        f"Ṛta Hierarchical I/O-Budget Report — {status_lbl}",
        f"  Checks: {report.passed_checks}/{report.total_checks} passed, "
        f"{report.failed_checks} failed ({len(report.findings)} violations)",
        "-" * 72,
    ]
    for r in report.results:
        tag = "PASS" if r.passed else "FAIL"
        lines.append(
            f"  [{tag}] {r.interface} ({r.scenario} / {r.mode} / {r.check}): "
            f"drv={r.driver_delay_ns:g} + ic={r.interconnect_delay_ns:g} + "
            f"rcv={r.receiver_delay_ns:g} + margin={r.margin_ns:g} "
            f"(period={r.period_ns:g}ns, slack={r.slack_ns:+.3f}ns)"
        )
        for f in r.findings:
            lines.append(f"         [{f.code}] {f.message}")
    return "\n".join(lines)


def generate_budget_sdcs(manifest: BudgetManifest, out_dir: str) -> Dict[str, str]:
    """Synthesize clean block ``.sdc`` files from ``manifest`` into ``out_dir``."""
    out_path = Path(out_dir)
    try:
        out_path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BudgetManifestError(f"cannot create SDC output directory '{out_dir}': {exc}") from exc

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
