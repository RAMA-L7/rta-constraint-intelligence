"""Clock-domain and CDC-aware validation for the hierarchical I/O-budget engine.

Validates across per-block SDCs, the I/O-budget manifest contract, and optional
``DesignContext`` / real RTL metadata:
  - IOB-CDC-001: Driver and receiver clock relationship conflicts or undefined clocks
  - IOB-CDC-002: Missing ``set_clock_groups`` exclusions for async/exclusive clocks
  - IOB-CDC-003: Unprotected or over-budget asynchronous CDC crossings
  - IOB-CDC-004: Reset synchronization / async-reset exception completeness
  - IOB-CDC-005: Scan-mode clocking, clock-group isolation, and case-analysis checks
  - IOB-CDC-006: Cross-domain period & arithmetic budget consistency
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from sdc_preprocess import preprocess_sdc

try:
    from rta.engine.preprocess.text_io import read_text_auto
except ImportError:  # pragma: no cover
    from text_io import read_text_auto

try:
    from async_reset_check import reset_findings
    from clock_relations import (
        ClockDefCK,
        _parse_existing_groups,
        analyze_clock_relations,
        infer_relation,
        parse_clocks_from_sdc,
    )
    from dft_scan_check import _DFT_TOKEN_RE, _SCAN_EN_RE, _TEST_EN_RE, dft_findings
except ImportError:  # pragma: no cover
    from rta.engine.analysis.async_reset_check import reset_findings
    from rta.engine.analysis.clock_relations import (
        ClockDefCK,
        _parse_existing_groups,
        analyze_clock_relations,
        infer_relation,
        parse_clocks_from_sdc,
    )
    from rta.engine.analysis.dft_scan_check import (
        _DFT_TOKEN_RE,
        _SCAN_EN_RE,
        _TEST_EN_RE,
        dft_findings,
    )

try:
    from io_budget import (
    VALID_CROSSING_TYPES,
    BudgetFinding,
    BudgetManifest,
    _extract_collection_items,
    _tokenize_tcl_cmd,
)
except ImportError:  # pragma: no cover
    from rta.engine.budget.io_budget import (
        VALID_CROSSING_TYPES,
        BudgetFinding,
        BudgetManifest,
        _extract_collection_items,
        _tokenize_tcl_cmd,
    )


_VALID_SYNC_TYPES = frozenset({
    "2ff", "2-ff", "double_flop", "3ff", "handshake", "req_ack", "async_fifo", "fifo",
    "cdc_2phase", "cdc_4phase", "cdc_fifo", "mux_sync", "dmux", "pulse_sync",
    "gray", "gray_coded", "gray_fifo", "valid_ready", "synchronizer", "yes", "true",
})
_CONTROL_SYNC_PROTOCOLS = frozenset({
    "2ff", "2-ff", "double_flop", "3ff", "handshake", "req_ack",
    "async_fifo", "fifo", "cdc_2phase", "cdc_4phase", "cdc_fifo",
    "pulse_sync", "mux_sync", "dmux", "synchronizer", "yes", "true",
})
_DATA_SAFE_PROTOCOLS = frozenset({
    "handshake", "req_ack", "async_fifo", "fifo", "cdc_fifo",
    "cdc_2phase", "cdc_4phase", "gray_coded", "gray", "gray_fifo",
    "valid_ready", "mux_sync", "dmux",
})
_DATA_UNSAFE_BITWISE_PROTOCOLS = frozenset({
    "2ff", "2-ff", "double_flop", "3ff", "bit_wise", "bitwise",
    "independent", "unsynchronized", "none", "raw",
})
_RESET_SYNC_PROTOCOLS = frozenset({
    "reset_sync", "rst_sync", "rstgen", "async_assert_sync_deassert",
})
_SOURCE_SYNC_PROTOCOLS = frozenset({
    "source_sync_sdr", "source_sync_ddr", "forwarded_clock",
    "edge_aligned", "center_aligned", "strobe", "source_synchronous",
    "jtag_tck_tdo",
})
_SYNC_RTL_MODULE_HINTS = (
    "cdc_2phase", "cdc_4phase", "cdc_fifo", "cdc_reset", "sync", "rstgen",
)
_RESET_TOKEN_RE = re.compile(r"(?:^|_)(?:rst|reset|arst|trst)(?:_?n)?(?:_i|_o|_ni|_no|_n)?$", re.I)


def _infer_bus_width(port_expr: str) -> Optional[int]:
    m = re.search(r"\[(\d+)\s*:\s*(\d+)\]$", port_expr.strip())
    if m:
        return abs(int(m.group(1)) - int(m.group(2))) + 1
    if "[*]" in port_expr:
        return 2  # generic bus wildcard implies >1 bit unless overridden by data_width
    return None


@dataclass
class InterfaceClockCheck:
    interface: str
    scenario: str
    mode: str
    check: str
    driver_clock: str
    receiver_clock: str
    driver_period_ns: Optional[float]
    receiver_period_ns: Optional[float]
    relationship: str        # synchronous | asynchronous | physically_exclusive | logically_exclusive | cdc
    clock_group_covered: bool
    synchronizer: str = ""
    effective_period_ns: float = 0.0
    crossing_type: str = ""
    protocol: str = ""
    synchronizer_stages: Optional[int] = None
    stability_assumption: str = ""
    data_width: Optional[int] = None
    gray_coded: Optional[bool] = None
    valid_ready: Optional[bool] = None
    owner: str = ""
    rationale: str = ""
    cdc_reason: str = ""
    passed: bool = True
    findings: List[BudgetFinding] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "interface": self.interface,
            "scenario": self.scenario,
            "mode": self.mode,
            "check": self.check,
            "driver_clock": self.driver_clock,
            "receiver_clock": self.receiver_clock,
            "driver_period_ns": self.driver_period_ns,
            "receiver_period_ns": self.receiver_period_ns,
            "relationship": self.relationship,
            "clock_group_covered": self.clock_group_covered,
            "synchronizer": self.synchronizer,
            "effective_period_ns": self.effective_period_ns,
            "crossing_type": self.crossing_type,
            "protocol": self.protocol,
            "synchronizer_stages": self.synchronizer_stages,
            "stability_assumption": self.stability_assumption,
            "data_width": self.data_width,
            "gray_coded": self.gray_coded,
            "valid_ready": self.valid_ready,
            "owner": self.owner,
            "rationale": self.rationale,
            "cdc_reason": self.cdc_reason,
            "passed": self.passed,
            "findings": [f.to_dict() for f in self.findings],
        }


@dataclass
class CdcValidationReport:
    passed: bool
    strict_mode: bool
    clocks_discovered: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    declared_clock_groups: List[Dict[str, Any]] = field(default_factory=list)
    missing_clock_groups: List[Dict[str, Any]] = field(default_factory=list)
    reset_checks: List[Dict[str, Any]] = field(default_factory=list)
    scan_checks: List[Dict[str, Any]] = field(default_factory=list)
    interface_checks: List[InterfaceClockCheck] = field(default_factory=list)
    findings: List[BudgetFinding] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "strict_mode": self.strict_mode,
            "summary": {
                "clocks": len(self.clocks_discovered),
                "clock_groups": len(self.declared_clock_groups),
                "missing_clock_groups": len(self.missing_clock_groups),
                "interface_checks": len(self.interface_checks),
                "reset_checks": len(self.reset_checks),
                "scan_checks": len(self.scan_checks),
                "violations": len(self.findings),
            },
            "clocks_discovered": self.clocks_discovered,
            "declared_clock_groups": self.declared_clock_groups,
            "missing_clock_groups": self.missing_clock_groups,
            "reset_checks": self.reset_checks,
            "scan_checks": self.scan_checks,
            "interface_checks": [ic.to_dict() for ic in self.interface_checks],
            "findings": [f.to_dict() for f in self.findings],
        }


@dataclass
class _ParsedBlockClockInfo:
    block_name: str
    scenario_name: str
    expanded_text: str
    clocks: Dict[str, ClockDefCK] = field(default_factory=dict)
    group_pairs: Dict[Tuple[str, str], str] = field(default_factory=dict)
    existing_groups: List[Dict[str, Any]] = field(default_factory=list)
    case_analyses: Dict[str, Set[str]] = field(default_factory=dict)
    max_delays: List[Dict[str, Any]] = field(default_factory=list)
    false_paths: List[Dict[str, Any]] = field(default_factory=list)
    reset_refs: Set[str] = field(default_factory=set)
    dft_refs: Set[str] = field(default_factory=set)


def _is_dft_signal(name: str) -> bool:
    return bool(_SCAN_EN_RE.search(name) or _TEST_EN_RE.search(name))


def _is_reset_signal(name: str) -> bool:
    return bool(_RESET_TOKEN_RE.search(name))


def _parse_block_clock_info(block_name: str, scenario_name: str, raw_sdc: str) -> _ParsedBlockClockInfo:
    logical = preprocess_sdc(raw_sdc)
    expanded = "\n".join(c.text for c in logical)
    clks = {c.name: c for c in parse_clocks_from_sdc(expanded) if c.name}
    groups = _parse_existing_groups(expanded)
    grp_pairs: Dict[Tuple[str, str], str] = {}
    for g in groups:
        for pk, gtype in g.get("pairs", set()):
            grp_pairs[pk] = gtype

    case_analyses: Dict[str, Set[str]] = {}
    max_delays: List[Dict[str, Any]] = []
    false_paths: List[Dict[str, Any]] = []
    reset_refs: Set[str] = set()
    dft_refs: Set[str] = set()

    for cmd in logical:
        toks = _tokenize_tcl_cmd(cmd.text)
        if not toks:
            continue
        verb = toks[0].lower()

        # Scan for DFT and reset port/net references
        for m in re.finditer(r"\[(?:get_ports|get_nets|get_pins)\s+((?:[^\[\]]|\[[^\[\]]*\])*)\]", cmd.text, re.I):
            for nm in _extract_collection_items("[" + m.group(0)[1:-1] + "]"):
                leaf = nm.rsplit("/", 1)[-1]
                if _is_reset_signal(leaf):
                    reset_refs.add(nm)
                if _is_dft_signal(leaf) or _DFT_TOKEN_RE.search(leaf):
                    dft_refs.add(nm)

        if verb == "set_case_analysis" and len(toks) >= 3:
            val = toks[1].strip()
            targets = _extract_collection_items(" ".join(toks[2:]))
            for t in targets:
                case_analyses.setdefault(t, set()).add(val)

        elif verb == "set_max_delay" and len(toks) >= 2:
            val_num: Optional[float] = None
            from_objs: List[str] = []
            to_objs: List[str] = []
            i = 1
            while i < len(toks):
                t = toks[i]
                if t == "-from" and i + 1 < len(toks):
                    from_objs.extend(_extract_collection_items(toks[i + 1]))
                    i += 2
                elif t == "-to" and i + 1 < len(toks):
                    to_objs.extend(_extract_collection_items(toks[i + 1]))
                    i += 2
                elif t in ("-through", "-rise_from", "-fall_from", "-rise_to", "-fall_to") and i + 1 < len(toks):
                    i += 2
                elif t.startswith("-"):
                    i += 1
                else:
                    try:
                        val_num = float(t)
                    except ValueError:
                        pass
                    i += 1
            if val_num is not None:
                max_delays.append({
                    "value": val_num,
                    "from": from_objs,
                    "to": to_objs,
                    "raw": cmd.text,
                })

        elif verb == "set_false_path":
            from_objs = []
            to_objs = []
            hold_only = "-hold" in toks
            setup_only = "-setup" in toks
            i = 1
            while i < len(toks):
                t = toks[i]
                if t == "-from" and i + 1 < len(toks):
                    from_objs.extend(_extract_collection_items(toks[i + 1]))
                    i += 2
                elif t == "-to" and i + 1 < len(toks):
                    to_objs.extend(_extract_collection_items(toks[i + 1]))
                    i += 2
                elif t in ("-through", "-rise_from", "-fall_from", "-rise_to", "-fall_to") and i + 1 < len(toks):
                    i += 2
                else:
                    i += 1
            false_paths.append({
                "from": from_objs,
                "to": to_objs,
                "hold_only": hold_only,
                "setup_only": setup_only,
                "raw": cmd.text,
            })

    return _ParsedBlockClockInfo(
        block_name=block_name,
        scenario_name=scenario_name,
        expanded_text=expanded,
        clocks=clks,
        group_pairs=grp_pairs,
        existing_groups=groups,
        case_analyses=case_analyses,
        max_delays=max_delays,
        false_paths=false_paths,
        reset_refs=reset_refs,
        dft_refs=dft_refs,
    )


def _load_block_sdc_text(
    manifest: BudgetManifest,
    block_name: str,
    scenario_name: str,
    sdc_texts: Optional[Dict[str, str]],
    cache: Dict[str, str],
) -> str:
    if sdc_texts is not None:
        sc_key = f"{block_name}@{scenario_name}"
        if sc_key in sdc_texts:
            return sdc_texts[sc_key]
        if block_name in sdc_texts:
            return sdc_texts[block_name]
        return ""
    path = manifest.resolve_block_sdc(block_name, scenario_name)
    if not path:
        return ""
    if path not in cache:
        p = Path(path)
        cache[path] = read_text_auto(p) if p.is_file() else ""
    return cache[path]


def validate_budget_cdc(
    manifest: BudgetManifest,
    *,
    sdc_texts: Optional[Dict[str, str]] = None,
    scenario_filter: Optional[str] = None,
    context: Any = None,
    rtl_info: Any = None,
    strict: bool = False,
) -> CdcValidationReport:
    """Run clock-domain and CDC-aware validation across manifest, block SDCs, and RTL/netlist."""
    # Auto-enable strict CDC validation when manifest explicitly configures CDC sections,
    # unless the manifest explicitly marks cdc_validation=false (e.g. init-from-rtl default opt-in mode)
    # and the caller did not pass --check-cdc.
    if manifest.cdc_validation is False and not strict:
        eff_strict = False
    else:
        has_explicit_cdc_cfg = bool(
            manifest.cdc_validation
            or len(manifest.clock_domains) >= 2
            or manifest.clock_groups
            or manifest.resets
            or manifest.scan_config
        )
        eff_strict = bool(strict or has_explicit_cdc_cfg)

    raw_cache: Dict[str, str] = {}
    parsed_cache: Dict[Tuple[str, str], _ParsedBlockClockInfo] = {}

    def _get_blk(bname: str, sc_name: str) -> _ParsedBlockClockInfo:
        key = (bname, sc_name)
        if key not in parsed_cache:
            txt = _load_block_sdc_text(manifest, bname, sc_name, sdc_texts, raw_cache)
            parsed_cache[key] = _parse_block_clock_info(bname, sc_name, txt)
        return parsed_cache[key]

    # Pre-scan default blocks and active scenario blocks
    sc_names_to_scan: Set[str] = {""}
    for iface in manifest.interfaces:
        for sc in iface.scenarios:
            if not scenario_filter or sc.scenario == scenario_filter:
                sc_names_to_scan.add(sc.scenario)

    for bname in sorted(manifest.blocks):
        _get_blk(bname, "")
        for sc_n in sorted(sc_names_to_scan):
            if sc_n and (bname, sc_n) in manifest.scenario_blocks:
                _get_blk(bname, sc_n)

    # Aggregate global clock registry & clock-group pairs across SDCs and manifest
    all_clocks: Dict[str, ClockDefCK] = {}
    clocks_discovered: Dict[str, Dict[str, Any]] = {}
    global_group_pairs: Dict[Tuple[str, str], str] = {}
    declared_groups: List[Dict[str, Any]] = []

    for cname, cfg in manifest.clock_domains.items():
        if isinstance(cfg, dict):
            per = cfg.get("period_ns")
            port = str(cfg.get("port", "") or "")
            p_f = float(per) if isinstance(per, (int, float)) else 10.0
            ck = ClockDefCK(name=cname, period=p_f, source_port=port or cname, source_node=port or cname, gen_node=port or cname)
            all_clocks[cname] = ck
            clocks_discovered[cname] = {
                "period_ns": p_f,
                "source_port": port,
                "source": "manifest",
            }

    for (bname, sc_n), binfo in sorted(parsed_cache.items()):
        for cname, ck in binfo.clocks.items():
            if cname in manifest.clock_domains and isinstance(manifest.clock_domains[cname], dict):
                cfg_per = manifest.clock_domains[cname].get("period_ns")
                if isinstance(cfg_per, (int, float)) and abs(float(cfg_per) - ck.period) > 1e-6:
                    findings.append(
                        BudgetFinding(
                            code="IOB-CDC-006",
                            severity="error",
                            interface="*",
                            scenario=sc_n or "*",
                            mode="*",
                            check="*",
                            message=(
                                f"manifest clock '{cname}' period ({float(cfg_per):g}ns) disagrees with "
                                f"block '{bname}' SDC period ({ck.period:g}ns)"
                            ),
                            port=ck.source_port or "*",
                            clock=cname,
                            expected_value=f"{float(cfg_per):g}ns",
                            actual_value=f"{ck.period:g}ns",
                            delta=f"{ck.period - float(cfg_per):+g}ns",
                        )
                    )
            all_clocks.setdefault(cname, ck)
            entry = clocks_discovered.setdefault(cname, {
                "period_ns": ck.period,
                "source_port": ck.source_port,
                "is_generated": ck.is_generated,
                "master_clock": ck.master_clock,
                "blocks": [],
            })
            if isinstance(entry.get("blocks"), list) and bname not in entry["blocks"]:
                entry["blocks"].append(bname)
        for pk, gt in binfo.group_pairs.items():
            global_group_pairs[pk] = gt
        for g in binfo.existing_groups:
            declared_groups.append({
                "source": f"{bname}{'@' + sc_n if sc_n else ''}",
                "type": g["type"],
                "groups": g["clock_groups"],
            })

    # Manifest-level declared clock_groups
    for mg in manifest.clock_groups:
        if not isinstance(mg, dict):
            continue
        gtype = str(mg.get("type", "asynchronous") or "asynchronous").lstrip("-")
        grps = mg.get("groups", [])
        if isinstance(grps, list) and len(grps) >= 2:
            declared_groups.append({"source": "manifest", "type": gtype, "groups": grps})
            for gi, gj in combinations(range(len(grps)), 2):
                for ca in grps[gi]:
                    for cb in grps[gj]:
                        global_group_pairs[tuple(sorted([str(ca), str(cb)]))] = gtype

    findings: List[BudgetFinding] = []
    missing_groups: List[Dict[str, Any]] = []
    seen_missing_pairs: Set[Tuple[str, str, str]] = set()

    source_sync_pairs: Set[Tuple[str, str]] = set()
    for _iface in manifest.interfaces:
        for _sc in _iface.scenarios:
            _ct = (_sc.crossing_type or _iface.crossing_type or "").strip().lower()
            if _ct == "source_synchronous":
                _bclk = _sc.clock or _iface.clock
                _dc = _sc.driver_clock or _iface.driver_clock or _bclk
                _rc = _sc.receiver_clock or _iface.receiver_clock or _bclk
                if _dc and _rc and _dc != _rc:
                    source_sync_pairs.add(tuple(sorted([_dc, _rc])))

    # ── 1 & 2. Per-block clock relation & missing clock group checks ─────────
    for (bname, sc_n), binfo in sorted(parsed_cache.items()):
        if not binfo.expanded_text.strip() or len(binfo.clocks) < 2:
            continue
        rel_res = analyze_clock_relations(binfo.expanded_text)
        # Check relation mismatches (e.g. SDC-060/SDC-061)
        for mm in rel_res.mismatches:
            sev = "error" if mm.code == "SDC-061" or eff_strict else "warning"
            findings.append(
                BudgetFinding(
                    code="IOB-CDC-001",
                    severity=sev,
                    interface="*",
                    scenario=sc_n or "*",
                    mode="*",
                    check="*",
                    message=(
                        f"clock relationship conflict in block '{bname}': "
                        f"'{mm.clock_a}'/'{mm.clock_b}' specified '{mm.specified}', "
                        f"expected '{mm.expected}' ({mm.msg})"
                    ),
                    port="*",
                    clock=f"{mm.clock_a}/{mm.clock_b}",
                    expected_value=mm.expected,
                    actual_value=mm.specified,
                    delta="clock_relation_conflict",
                )
            )

        # Missing set_clock_groups on multi-clock block SDC
        for mc in rel_res.missing_constraints:
            pair_k = tuple(sorted([mc.clock_a, mc.clock_b]))
            # Skip if covered by manifest clock_groups or explicitly timed source_synchronous pair
            if pair_k in global_group_pairs or pair_k in source_sync_pairs:
                continue
            mkey = (bname, pair_k[0], pair_k[1])
            if mkey in seen_missing_pairs:
                continue
            seen_missing_pairs.add(mkey)
            missing_groups.append({
                "block": bname,
                "scenario": sc_n or "default",
                "clock_a": pair_k[0],
                "clock_b": pair_k[1],
                "expected": mc.expected,
                "reason": mc.msg,
            })
            if eff_strict:
                findings.append(
                    BudgetFinding(
                        code="IOB-CDC-002",
                        severity="error",
                        interface="*",
                        scenario=sc_n or "*",
                        mode="*",
                        check="*",
                        message=(
                            f"missing set_clock_groups in '{bname}' between '{pair_k[0]}' and '{pair_k[1]}': "
                            f"{mc.expected} relationship inferred ({mc.msg})"
                        ),
                        port="*",
                        clock=f"{pair_k[0]}/{pair_k[1]}",
                        expected_value=f"set_clock_groups {mc.expected}",
                        actual_value="none",
                        delta="missing_clock_group",
                    )
                )

    # Check manifest-level clock_domains pairs for missing clock_groups when strict
    if eff_strict and len(all_clocks) >= 2:
        clk_list = [all_clocks[k] for k in sorted(all_clocks)]
        for ca, cb in combinations(clk_list, 2):
            pair_k = tuple(sorted([ca.name, cb.name]))
            if pair_k in global_group_pairs or pair_k in source_sync_pairs:
                continue
            inferred = infer_relation(ca, cb, clk_list)
            if inferred.inferred_relation in ("asynchronous", "physically_exclusive"):
                if not any(m["clock_a"] == pair_k[0] and m["clock_b"] == pair_k[1] for m in missing_groups):
                    missing_groups.append({
                        "block": "top/global",
                        "scenario": "*",
                        "clock_a": pair_k[0],
                        "clock_b": pair_k[1],
                        "expected": f"-{inferred.inferred_relation}",
                        "reason": inferred.reason,
                    })
                    findings.append(
                        BudgetFinding(
                            code="IOB-CDC-002",
                            severity="error",
                            interface="*",
                            scenario="*",
                            mode="*",
                            check="*",
                            message=(
                                f"missing clock group between async/exclusive clocks '{pair_k[0]}' and '{pair_k[1]}': "
                                f"{inferred.reason}"
                            ),
                            port="*",
                            clock=f"{pair_k[0]}/{pair_k[1]}",
                            expected_value=f"set_clock_groups -{inferred.inferred_relation}",
                            actual_value="missing",
                            delta="missing_clock_group",
                        )
                    )

    # ── 3 & 6. Per-interface clock relation, async CDC, and budget consistency
    interface_checks: List[InterfaceClockCheck] = []
    all_blk_infos = list(parsed_cache.values())

    for iface in manifest.interfaces:
        for sc in iface.scenarios:
            if scenario_filter and sc.scenario != scenario_filter:
                continue

            base_clk = sc.clock or iface.clock
            drv_clk = sc.driver_clock or iface.driver_clock or base_clk
            rcv_clk = sc.receiver_clock or iface.receiver_clock or base_clk
            rel_hint = sc.clock_relationship or iface.clock_relationship
            sync_hint = sc.cdc_synchronizer or iface.cdc_synchronizer
            max_cdc_bound = sc.max_cdc_delay_ns if sc.max_cdc_delay_ns is not None else iface.max_cdc_delay_ns

            crossing_type = (sc.crossing_type or iface.crossing_type or "").strip().lower()
            protocol = (sc.protocol or iface.protocol or sync_hint or "").strip()
            protocol_low = protocol.lower()
            stability_assumption = (sc.stability_assumption or iface.stability_assumption or "").strip()
            data_width = sc.data_width if sc.data_width is not None else iface.data_width
            if data_width is None:
                data_width = _infer_bus_width(sc.driver_port) or _infer_bus_width(sc.receiver_port)
            gray_coded = sc.gray_coded if sc.gray_coded is not None else iface.gray_coded
            valid_ready = sc.valid_ready if sc.valid_ready is not None else iface.valid_ready
            sync_stages = sc.synchronizer_stages if sc.synchronizer_stages is not None else iface.synchronizer_stages
            owner = (sc.owner or iface.owner or "").strip()
            rationale = (sc.rationale or iface.rationale or "").strip()

            drv_info = _get_blk(iface.driver_block, sc.scenario)
            rcv_info = _get_blk(iface.receiver_block, sc.scenario)

            drv_ck = drv_info.clocks.get(drv_clk) or all_clocks.get(drv_clk)
            rcv_ck = rcv_info.clocks.get(rcv_clk) or all_clocks.get(rcv_clk)

            drv_period = (
                sc.driver_period_ns
                or (drv_ck.period if drv_ck is not None else None)
                or sc.period_ns
                or iface.period_ns
            )
            rcv_period = (
                sc.receiver_period_ns
                or (rcv_ck.period if rcv_ck is not None else None)
                or sc.period_ns
                or iface.period_ns
            )

            ic_findings: List[BudgetFinding] = []
            pair_k = tuple(sorted([drv_clk, rcv_clk]))
            grp_type = (
                drv_info.group_pairs.get(pair_k)
                or rcv_info.group_pairs.get(pair_k)
                or global_group_pairs.get(pair_k, "")
            )
            grp_covered = (drv_clk == rcv_clk) or bool(grp_type)

            # Determine inferred clock relationship
            if drv_clk == rcv_clk:
                inferred_rel = "synchronous"
                rel_reason = f"same clock '{drv_clk}'"
            elif drv_ck is not None and rcv_ck is not None:
                p_res = infer_relation(drv_ck, rcv_ck, list(all_clocks.values()))
                inferred_rel = p_res.inferred_relation
                rel_reason = p_res.reason
            elif rel_hint in ("asynchronous", "cdc"):
                inferred_rel = "asynchronous"
                rel_reason = f"manifest declares '{rel_hint}'"
            else:
                inferred_rel = "asynchronous"
                rel_reason = f"distinct clocks '{drv_clk}' and '{rcv_clk}' without common master"

            if grp_type in ("physically_exclusive", "logically_exclusive"):
                eff_rel = grp_type
            elif (sc.crossing_type or iface.crossing_type or "").strip().lower() == "source_synchronous" and not grp_type:
                eff_rel = "source_synchronous"
            elif grp_type == "asynchronous" or inferred_rel == "asynchronous":
                eff_rel = "asynchronous"
            else:
                eff_rel = inferred_rel

            # Check 1: Driver/Receiver clock relationship conflict
            if rel_hint == "synchronous" and eff_rel in ("asynchronous", "physically_exclusive", "logically_exclusive"):
                ic_findings.append(
                    BudgetFinding(
                        code="IOB-CDC-001",
                        severity="error",
                        interface=iface.name,
                        scenario=sc.scenario,
                        mode=sc.mode,
                        check=sc.check,
                        message=(
                            f"clock relationship mismatch on '{iface.name}': manifest expects 'synchronous' "
                            f"but '{drv_clk}' and '{rcv_clk}' are {eff_rel} ({rel_reason})"
                        ),
                        port=f"{sc.driver_port} -> {sc.receiver_port}",
                        clock=f"{drv_clk} -> {rcv_clk}",
                        expected_value="synchronous",
                        actual_value=eff_rel,
                        delta="clock_relation_conflict",
                    )
                )
            elif rel_hint in ("asynchronous", "cdc") and drv_clk == rcv_clk:
                ic_findings.append(
                    BudgetFinding(
                        code="IOB-CDC-001",
                        severity="error",
                        interface=iface.name,
                        scenario=sc.scenario,
                        mode=sc.mode,
                        check=sc.check,
                        message=(
                            f"interface '{iface.name}' declares '{rel_hint}' CDC but driver and receiver "
                            f"use the same clock '{drv_clk}'"
                        ),
                        port=f"{sc.driver_port} -> {sc.receiver_port}",
                        clock=drv_clk,
                        expected_value="distinct CDC clocks",
                        actual_value=drv_clk,
                        delta="same_clock_cdc",
                    )
                )

            # Check: Active cross-clock interface missing clock group
            # (exempt source_synchronous interfaces that have a deterministic forwarded-clock timing relationship)
            if (
                drv_clk != rcv_clk
                and eff_rel == "asynchronous"
                and not grp_covered
                and crossing_type != "source_synchronous"
            ):
                ic_findings.append(
                    BudgetFinding(
                        code="IOB-CDC-002",
                        severity="error",
                        interface=iface.name,
                        scenario=sc.scenario,
                        mode=sc.mode,
                        check=sc.check,
                        message=(
                            f"cross-clock interface '{iface.name}' ({drv_clk} -> {rcv_clk}) "
                            f"lacks a set_clock_groups -asynchronous exclusion"
                        ),
                        port=f"{sc.driver_port} -> {sc.receiver_port}",
                        clock=f"{drv_clk} -> {rcv_clk}",
                        expected_value=f"set_clock_groups -asynchronous ({drv_clk}, {rcv_clk})",
                        actual_value="none",
                        delta="missing_clock_group",
                    )
                )

            if crossing_type == "source_synchronous" and grp_type == "asynchronous":
                ic_findings.append(
                    BudgetFinding(
                        code="IOB-CDC-001",
                        severity="error",
                        interface=iface.name,
                        scenario=sc.scenario,
                        mode=sc.mode,
                        check=sc.check,
                        message=(
                            f"source_synchronous interface '{iface.name}' ({drv_clk} -> {rcv_clk}) "
                            f"is erroneously excluded by set_clock_groups -asynchronous"
                        ),
                        port=f"{sc.driver_port} -> {sc.receiver_port}",
                        clock=f"{drv_clk} -> {rcv_clk}",
                        expected_value="timed source-synchronous relationship",
                        actual_value="-asynchronous",
                        delta="source_sync_excluded",
                    )
                )

            # Check 3: Crossing-type-aware CDC validation
            is_cross_clock = (drv_clk != rcv_clk) or (rel_hint in ("asynchronous", "cdc"))
            if is_cross_clock and not crossing_type:
                ic_findings.append(
                    BudgetFinding(
                        code="IOB-CDC-003",
                        severity="error",
                        interface=iface.name,
                        scenario=sc.scenario,
                        mode=sc.mode,
                        check=sc.check,
                        message=(
                            f"cross-clock interface '{iface.name}' ({drv_clk} -> {rcv_clk}) "
                            f"is missing required 'crossing_type' ({', '.join(sorted(VALID_CROSSING_TYPES))})"
                        ),
                        port=f"{sc.driver_port} -> {sc.receiver_port}",
                        clock=f"{drv_clk} -> {rcv_clk}",
                        expected_value="|".join(sorted(VALID_CROSSING_TYPES)),
                        actual_value="missing",
                        delta="missing_crossing_type",
                    )
                )
            elif crossing_type and crossing_type not in VALID_CROSSING_TYPES:
                ic_findings.append(
                    BudgetFinding(
                        code="IOB-CDC-003",
                        severity="error",
                        interface=iface.name,
                        scenario=sc.scenario,
                        mode=sc.mode,
                        check=sc.check,
                        message=(
                            f"interface '{iface.name}' specifies unknown crossing_type '{crossing_type}'"
                        ),
                        port=f"{sc.driver_port} -> {sc.receiver_port}",
                        clock=f"{drv_clk} -> {rcv_clk}",
                        expected_value="|".join(sorted(VALID_CROSSING_TYPES)),
                        actual_value=crossing_type,
                        delta="unknown_crossing_type",
                    )
                )

            has_rtl_sync = False
            rtl_sync_names: List[str] = []
            if context is not None:
                for inst in getattr(context, "instances", {}).values():
                    mod_l = inst.module.lower()
                    if any(h in mod_l for h in _SYNC_RTL_MODULE_HINTS) and (
                        iface.driver_block.lower() in inst.path.lower()
                        or iface.receiver_block.lower() in inst.path.lower()
                        or "cdc" in mod_l
                        or "rstgen" in mod_l
                    ):
                        has_rtl_sync = True
                        rtl_sync_names.append(inst.path)

            matching_md = [
                md for b in all_blk_infos for md in b.max_delays
                if (
                    any(sc.driver_port in f or f in sc.driver_port for f in md["from"])
                    or any(sc.receiver_port in t or t in sc.receiver_port for t in md["to"])
                    or (not md["from"] and not md["to"])
                )
            ]

            def _check_cdc_delay_bound() -> None:
                cdc_limit = max_cdc_bound if max_cdc_bound is not None else min(
                    x for x in (drv_period, rcv_period) if x is not None
                )
                total_path_delay = sc.driver_delay_ns + sc.interconnect_delay_ns + sc.receiver_delay_ns
                if sc.check == "setup" and total_path_delay > cdc_limit + 1e-6:
                    ic_findings.append(
                        BudgetFinding(
                            code="IOB-CDC-003",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"asynchronous CDC delay overrun on '{iface.name}' ({drv_clk} -> {rcv_clk}): "
                                f"path delay {total_path_delay:g}ns exceeds CDC metastability bound "
                                f"{cdc_limit:g}ns (min launch/capture period)"
                            ),
                            port=f"{sc.driver_port} -> {sc.receiver_port}",
                            clock=f"{drv_clk} -> {rcv_clk}",
                            expected_value=f"<= {cdc_limit:g}ns",
                            actual_value=f"{total_path_delay:g}ns",
                            delta=f"{total_path_delay - cdc_limit:+g}ns",
                        )
                    )
                for md in matching_md:
                    if md["value"] > cdc_limit + 1e-6:
                        ic_findings.append(
                            BudgetFinding(
                                code="IOB-CDC-003",
                                severity="error",
                                interface=iface.name,
                                scenario=sc.scenario,
                                mode=sc.mode,
                                check=sc.check,
                                message=(
                                    f"CDC set_max_delay ({md['value']:g}ns) on '{iface.name}' exceeds "
                                    f"min({drv_clk}={drv_period:g}ns, {rcv_clk}={rcv_period:g}ns) = {cdc_limit:g}ns"
                                ),
                                port=f"{sc.driver_port} -> {sc.receiver_port}",
                                clock=f"{drv_clk} -> {rcv_clk}",
                                expected_value=f"<= {cdc_limit:g}ns",
                                actual_value=f"{md['value']:g}ns",
                                delta=f"{md['value'] - cdc_limit:+g}ns",
                            )
                        )

            if crossing_type == "control" and is_cross_clock:
                approved_custom = protocol_low == "custom" and bool(owner and rationale)
                valid_ctrl = (
                    (protocol_low in _CONTROL_SYNC_PROTOCOLS)
                    or approved_custom
                    or (has_rtl_sync and protocol_low not in ("none", "unsynchronized"))
                )
                if not valid_ctrl:
                    ic_findings.append(
                        BudgetFinding(
                            code="IOB-CDC-003",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"control crossing '{iface.name}' ({drv_clk} -> {rcv_clk}) requires "
                                f"2ff, handshake, async_fifo, or approved custom synchronizer "
                                f"(got protocol={protocol or 'none'})"
                            ),
                            port=f"{sc.driver_port} -> {sc.receiver_port}",
                            clock=f"{drv_clk} -> {rcv_clk}",
                            expected_value="2ff | handshake | async_fifo | approved custom",
                            actual_value=protocol or "missing",
                            delta="missing_control_sync",
                        )
                    )
                if sync_stages is not None and sync_stages < 2 and protocol_low in ("2ff", "2-ff", "double_flop", "synchronizer", ""):
                    ic_findings.append(
                        BudgetFinding(
                            code="IOB-CDC-003",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"control crossing '{iface.name}' specifies synchronizer_stages={sync_stages} "
                                f"(< 2 stages is unsafe for metastability resolution)"
                            ),
                            port=f"{sc.driver_port} -> {sc.receiver_port}",
                            clock=f"{drv_clk} -> {rcv_clk}",
                            expected_value=">= 2 stages",
                            actual_value=str(sync_stages),
                            delta="insufficient_sync_stages",
                        )
                    )
                _check_cdc_delay_bound()

            elif crossing_type == "data" and is_cross_clock:
                has_safe_data_proto = (
                    (protocol_low in _DATA_SAFE_PROTOCOLS)
                    or bool(gray_coded)
                    or (bool(valid_ready) and protocol_low not in _DATA_UNSAFE_BITWISE_PROTOCOLS)
                )
                is_multibit = (data_width is None or data_width > 1)
                if not has_safe_data_proto:
                    if is_multibit and protocol_low in _DATA_UNSAFE_BITWISE_PROTOCOLS:
                        msg = (
                            f"multi-bit data crossing '{iface.name}' ({drv_clk} -> {rcv_clk}, "
                            f"width={data_width or 'bus'}) uses unsafe bit-wise '{protocol}' without "
                            f"handshake, async_fifo, gray_coded pointer, or qualified valid/ready protocol"
                        )
                    else:
                        msg = (
                            f"data crossing '{iface.name}' ({drv_clk} -> {rcv_clk}) requires "
                            f"handshake, async_fifo, gray-coded pointer, or valid/ready protocol "
                            f"(got protocol={protocol or 'none'})"
                        )
                    ic_findings.append(
                        BudgetFinding(
                            code="IOB-CDC-003",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=msg,
                            port=f"{sc.driver_port} -> {sc.receiver_port}",
                            clock=f"{drv_clk} -> {rcv_clk}",
                            expected_value="handshake | async_fifo | gray_coded | valid_ready",
                            actual_value=protocol or "missing",
                            delta="unsafe_data_crossing",
                        )
                    )
                _check_cdc_delay_bound()

            elif crossing_type == "quasi_static":
                # Do not require a generic synchronizer; require explicit stability assumption + rationale
                missing_qs: List[str] = []
                if not stability_assumption:
                    missing_qs.append("stability_assumption")
                if not rationale:
                    missing_qs.append("rationale")
                if missing_qs:
                    ic_findings.append(
                        BudgetFinding(
                            code="IOB-CDC-003",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"quasi_static crossing '{iface.name}' requires explicit stability_assumption "
                                f"and documentation (rationale); missing: {', '.join(missing_qs)}"
                            ),
                            port=f"{sc.driver_port} -> {sc.receiver_port}",
                            clock=f"{drv_clk} -> {rcv_clk}",
                            expected_value="stability_assumption + rationale",
                            actual_value="missing " + ", ".join(missing_qs),
                            delta="missing_quasi_static_doc",
                        )
                    )

            elif crossing_type == "reset":
                # Require reset synchronizer and deassertion sequencing
                has_reset_sync = (
                    protocol_low in _RESET_SYNC_PROTOCOLS
                    or (sync_stages is not None and sync_stages >= 2 and "sync" in protocol_low)
                    or any("rst" in n.lower() for n in rtl_sync_names)
                )
                if not has_reset_sync:
                    ic_findings.append(
                        BudgetFinding(
                            code="IOB-CDC-004",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"reset crossing '{iface.name}' ({drv_clk} -> {rcv_clk}) requires a reset "
                                f"synchronizer (e.g. protocol='reset_sync'/'rstgen' or RTL rstgen cell)"
                            ),
                            port=f"{sc.driver_port} -> {sc.receiver_port}",
                            clock=f"{drv_clk} -> {rcv_clk}",
                            expected_value="reset synchronizer + deassertion sequencing",
                            actual_value=protocol or "missing",
                            delta="missing_reset_sync",
                        )
                    )
                # Check reset exception in block SDCs or >=2-stage sync sequencing protocol
                has_rst_sdc = any(
                    (sc.driver_port in p or p in sc.driver_port or sc.receiver_port in p or p in sc.receiver_port)
                    for b in all_blk_infos
                    for exc_obj in (b.false_paths + b.max_delays)
                    for p in exc_obj["from"]
                )
                if not has_rst_sdc and protocol_low not in ("async_assert_sync_deassert",):
                    ic_findings.append(
                        BudgetFinding(
                            code="IOB-CDC-004",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"reset crossing '{iface.name}' lacks deassertion sequencing constraints "
                                f"(set_max_delay / set_false_path -from reset port or async_assert_sync_deassert protocol)"
                            ),
                            port=f"{sc.driver_port} -> {sc.receiver_port}",
                            clock=f"{drv_clk} -> {rcv_clk}",
                            expected_value="reset SDC exception or async_assert_sync_deassert",
                            actual_value="unconstrained_deassertion",
                            delta="missing_deassertion_seq",
                        )
                    )

            elif crossing_type == "scan":
                # Require scan-mode isolation and mode-specific constraints
                drv_has_iso = any(_is_dft_signal(sig) for sig in drv_info.case_analyses) or any(
                    _is_dft_signal(sig) for b in all_blk_infos for sig in b.case_analyses
                )
                scan_clk_isolated = bool(drv_has_iso) or (
                    grp_type in ("physically_exclusive", "logically_exclusive")
                )
                if not scan_clk_isolated:
                    ic_findings.append(
                        BudgetFinding(
                            code="IOB-CDC-005",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"scan crossing '{iface.name}' requires scan-mode isolation "
                                f"(set_case_analysis on scan_en/testmode or exclusive scan clock groups)"
                            ),
                            port=f"{sc.driver_port} -> {sc.receiver_port}",
                            clock=f"{drv_clk} -> {rcv_clk}",
                            expected_value="set_case_analysis or exclusive scan clock groups",
                            actual_value="unisolated_scan_crossing",
                            delta="missing_scan_isolation",
                        )
                    )

            elif crossing_type == "source_synchronous":
                # Do NOT apply a generic 2FF rule; require an interface-specific timing model (protocol)
                if not protocol_low or protocol_low in _DATA_UNSAFE_BITWISE_PROTOCOLS or protocol_low in ("2ff", "2-ff", "double_flop"):
                    ic_findings.append(
                        BudgetFinding(
                            code="IOB-CDC-003",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"source_synchronous interface '{iface.name}' requires an interface-specific "
                                f"timing model ('protocol', e.g. source_sync_sdr/source_sync_ddr/forwarded_clock), "
                                f"not generic '{protocol or 'none'}'"
                            ),
                            port=f"{sc.driver_port} -> {sc.receiver_port}",
                            clock=f"{drv_clk} -> {rcv_clk}",
                            expected_value="source_sync_sdr | source_sync_ddr | forwarded_clock",
                            actual_value=protocol or "missing",
                            delta="missing_source_sync_model",
                        )
                    )

            elif crossing_type == "custom":
                missing_cust: List[str] = []
                if not owner:
                    missing_cust.append("owner")
                if not rationale:
                    missing_cust.append("rationale")
                if not protocol_low or protocol_low == "none":
                    missing_cust.append("protocol (approved validation method)")
                if missing_cust:
                    ic_findings.append(
                        BudgetFinding(
                            code="IOB-CDC-003",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"custom CDC crossing '{iface.name}' missing required approval metadata: "
                                f"{', '.join(missing_cust)}"
                            ),
                            port=f"{sc.driver_port} -> {sc.receiver_port}",
                            clock=f"{drv_clk} -> {rcv_clk}",
                            expected_value="owner + rationale + approved protocol",
                            actual_value="missing " + ", ".join(missing_cust),
                            delta="missing_custom_cdc_approval",
                        )
                    )

            # Check 6: Cross-domain budget & clock period consistency
            contract_period = sc.period_ns if sc.period_ns is not None else iface.period_ns
            if drv_ck is not None and rcv_ck is not None and drv_clk == rcv_clk:
                if abs(drv_ck.period - rcv_ck.period) > 1e-6:
                    ic_findings.append(
                        BudgetFinding(
                            code="IOB-CDC-006",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"cross-block period mismatch for clock '{drv_clk}' on '{iface.name}': "
                                f"'{iface.driver_block}' declares {drv_ck.period:g}ns while "
                                f"'{iface.receiver_block}' declares {rcv_ck.period:g}ns"
                            ),
                            port=f"{sc.driver_port} -> {sc.receiver_port}",
                            clock=drv_clk,
                            expected_value=f"{drv_ck.period:g}ns",
                            actual_value=f"{rcv_ck.period:g}ns",
                            delta=f"{rcv_ck.period - drv_ck.period:+g}ns",
                        )
                    )

            for lbl, ck_obj in (("driver", drv_ck), ("receiver", rcv_ck)):
                if ck_obj is not None and drv_clk == rcv_clk and abs(ck_obj.period - contract_period) > 1e-6:
                    ic_findings.append(
                        BudgetFinding(
                            code="IOB-CDC-006",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"budget period inconsistency on '{iface.name}': manifest specifies "
                                f"{contract_period:g}ns while {lbl} block SDC defines '{ck_obj.name}' "
                                f"at {ck_obj.period:g}ns"
                            ),
                            port=sc.driver_port if lbl == "driver" else sc.receiver_port,
                            clock=ck_obj.name,
                            expected_value=f"{contract_period:g}ns",
                            actual_value=f"{ck_obj.period:g}ns",
                            delta=f"{ck_obj.period - contract_period:+g}ns",
                        )
                    )

            eff_period = min(x for x in (drv_period, rcv_period, contract_period) if x is not None)
            if (eff_rel == "synchronous" or crossing_type == "source_synchronous") and drv_clk != rcv_clk and sc.check == "setup":
                # Synchronous / source-synchronous crossing: launch-to-capture budget must close within tightest domain window
                used = sc.driver_delay_ns + sc.interconnect_delay_ns + sc.receiver_delay_ns + sc.margin_ns
                if used > eff_period + 1e-6:
                    ic_findings.append(
                        BudgetFinding(
                            code="IOB-CDC-006",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"cross-domain synchronous setup overrun on '{iface.name}' ({drv_clk}={drv_period:g}ns -> "
                                f"{rcv_clk}={rcv_period:g}ns): budget {used:g}ns exceeds tightest domain window {eff_period:g}ns"
                            ),
                            port=f"{sc.driver_port} -> {sc.receiver_port}",
                            clock=f"{drv_clk} -> {rcv_clk}",
                            expected_value=f"<= {eff_period:g}ns",
                            actual_value=f"{used:g}ns",
                            delta=f"{used - eff_period:+g}ns",
                        )
                    )

            cdc_reason = "; ".join(f"[{f.code}] {f.message}" for f in ic_findings)
            interface_checks.append(
                InterfaceClockCheck(
                    interface=iface.name,
                    scenario=sc.scenario,
                    mode=sc.mode,
                    check=sc.check,
                    driver_clock=drv_clk,
                    receiver_clock=rcv_clk,
                    driver_period_ns=drv_period,
                    receiver_period_ns=rcv_period,
                    relationship=eff_rel,
                    clock_group_covered=grp_covered,
                    synchronizer=protocol or sync_hint,
                    effective_period_ns=eff_period,
                    crossing_type=crossing_type,
                    protocol=protocol,
                    synchronizer_stages=sync_stages,
                    stability_assumption=stability_assumption,
                    data_width=data_width,
                    gray_coded=gray_coded,
                    valid_ready=valid_ready,
                    owner=owner,
                    rationale=rationale,
                    cdc_reason=cdc_reason,
                    passed=(len(ic_findings) == 0),
                    findings=ic_findings,
                )
            )
            findings.extend(ic_findings)

    # ── 4. Reset synchronization checks ─────────────────────────────────────
    reset_checks: List[Dict[str, Any]] = []
    # Collect all false_path / max_delay reset-targeting rules across block SDCs
    all_false_froms: Set[str] = set()
    all_max_froms: Set[str] = set()
    for binfo in all_blk_infos:
        for fp in binfo.false_paths:
            all_false_froms.update(fp["from"])
        for md in binfo.max_delays:
            all_max_froms.update(md["from"])

    def _has_reset_sdc_coverage(rname: str) -> bool:
        for pat in all_false_froms | all_max_froms:
            if pat == rname or pat in rname or rname in pat or "*" in pat:
                return True
        return False

    # 4a. Manifest-declared resets
    for rcfg in manifest.resets:
        if not isinstance(rcfg, dict):
            continue
        rname = str(rcfg.get("name", "") or "").strip()
        sync_inst = str(rcfg.get("synchronizer", "") or "").strip()
        if not rname:
            continue
        sync_ok = True
        if context is not None and sync_inst:
            sync_ok = (sync_inst in context.instances) or any(
                sync_inst == i.name or sync_inst in i.path or sync_inst == i.module
                for i in context.instances.values()
            )
        sdc_ok = _has_reset_sdc_coverage(rname)
        reset_checks.append({
            "reset": rname,
            "synchronizer": sync_inst or "(unspecified)",
            "synchronizer_resolved": sync_ok,
            "sdc_constrained": sdc_ok,
            "status": "PASS" if (sync_ok and sdc_ok) else "FAIL",
        })
        if not sync_ok:
            findings.append(
                BudgetFinding(
                    code="IOB-CDC-004",
                    severity="error",
                    interface="*",
                    scenario="*",
                    mode="*",
                    check="*",
                    message=(
                        f"reset synchronizer '{sync_inst}' for reset '{rname}' could not be resolved in design context"
                    ),
                    port=rname,
                    clock="*",
                    expected_value=sync_inst,
                    actual_value="missing",
                    delta="unresolved_reset_sync",
                )
            )
        if eff_strict and not sdc_ok:
            findings.append(
                BudgetFinding(
                    code="IOB-CDC-004",
                    severity="error",
                    interface="*",
                    scenario="*",
                    mode="*",
                    check="*",
                    message=(
                        f"reset '{rname}' lacks async-reset timing exception (set_false_path / set_max_delay) in block SDCs"
                    ),
                    port=rname,
                    clock="*",
                    expected_value=f"set_false_path / set_max_delay -from [get_ports {rname}]",
                    actual_value="unconstrained",
                    delta="unconstrained_reset",
                )
            )

    # 4b. DesignContext async reset tree completeness (SDC-151/152/153 reuse)
    if eff_strict and context is not None:
        combined_sdc = "\n".join(b.expanded_text for b in all_blk_infos if b.expanded_text.strip())
        # Detect top-level reset ports on DesignContext (e.g. rst_ni, jtag_trst_ni)
        top_resets = sorted(pname for pname in getattr(context, "ports", {}) if _is_reset_signal(pname))
        sync_insts = [
            i.path for i in getattr(context, "instances", {}).values()
            if "rstgen" in i.module.lower() or "rst_sync" in i.module.lower()
        ]
        # Structural async-reset findings from async_reset_check
        ar_findings = reset_findings(combined_sdc, context)
        for af in ar_findings:
            reset_checks.append({
                "reset": af.code,
                "synchronizer": ", ".join(sync_insts) or "(none)",
                "synchronizer_resolved": bool(sync_insts),
                "sdc_constrained": False,
                "status": "FAIL",
                "detail": af.msg,
            })
            findings.append(
                BudgetFinding(
                    code="IOB-CDC-004",
                    severity="error",
                    interface="*",
                    scenario="*",
                    mode="*",
                    check="*",
                    message=f"reset synchronization check ({af.code}): {af.msg}",
                    port="*",
                    clock="*",
                    expected_value="synchronized + targeted reset exception",
                    actual_value=af.code,
                    delta="reset_sync_gap",
                )
            )
        # Also verify top-level reset ports (like rst_ni) have SDC coverage
        already_checked_r = {rc["reset"] for rc in reset_checks}
        for rp in top_resets:
            if rp in already_checked_r:
                continue
            covered = _has_reset_sdc_coverage(rp)
            reset_checks.append({
                "reset": rp,
                "synchronizer": ", ".join(sync_insts) or "(unverified)",
                "synchronizer_resolved": bool(sync_insts) or ("trst" in rp.lower()),
                "sdc_constrained": covered,
                "status": "PASS" if covered else "FAIL",
            })
            if not covered:
                findings.append(
                    BudgetFinding(
                        code="IOB-CDC-004",
                        severity="error",
                        interface="*",
                        scenario="*",
                        mode="*",
                        check="*",
                        message=(
                            f"top-level reset port '{rp}' has no reset timing exception "
                            f"(set_max_delay / set_false_path) in block SDCs"
                        ),
                        port=rp,
                        clock="*",
                        expected_value=f"set_max_delay / set_false_path -from [get_ports {rp}]",
                        actual_value="unconstrained",
                        delta="unconstrained_reset",
                    )
                )

    # ── 5. Scan-mode clocking & DFT case analysis checks ─────────────────────
    scan_checks: List[Dict[str, Any]] = []
    scan_scenarios_present = any(
        sc.mode.lower() == "scan"
        for iface in manifest.interfaces
        for sc in iface.scenarios
        if not scenario_filter or sc.scenario == scenario_filter
    )

    if scan_scenarios_present or manifest.scan_config:
        scan_sig = str(manifest.scan_config.get("enable_signal", "") or "").strip()
        scan_val_expected = str(manifest.scan_config.get("scan_value", "1") or "1")
        func_val_expected = str(manifest.scan_config.get("functional_value", "0") or "0")
        scan_clk_expected = str(manifest.scan_config.get("scan_clock", "") or "").strip()

        # Check always-on mode-value inversion on set_case_analysis across scenarios
        for (bname, sc_n), binfo in sorted(parsed_cache.items()):
            sc_mode = ""
            if sc_n and sc_n in manifest.scenarios:
                sc_mode = manifest.scenarios[sc_n].mode.lower()
            elif sc_n:
                sc_mode = "scan" if "scan" in sc_n.lower() else "functional"
            for sig, vals in sorted(binfo.case_analyses.items()):
                if not (_is_dft_signal(sig) or (scan_sig and sig == scan_sig)):
                    continue
                if sc_mode == "scan" and func_val_expected in vals and scan_val_expected not in vals:
                    findings.append(
                        BudgetFinding(
                            code="IOB-CDC-005",
                            severity="error",
                            interface="*",
                            scenario=sc_n,
                            mode="scan",
                            check="*",
                            message=(
                                f"scan-mode case-analysis inversion in '{bname}' ({sc_n}): "
                                f"'{sig}' set to functional value '{func_val_expected}' during scan mode (expected '{scan_val_expected}')"
                            ),
                            port=sig,
                            clock="*",
                            expected_value=scan_val_expected,
                            actual_value=",".join(sorted(vals)),
                            delta="scan_mode_inversion",
                        )
                    )
                elif sc_mode == "functional" and scan_val_expected in vals and func_val_expected not in vals:
                    findings.append(
                        BudgetFinding(
                            code="IOB-CDC-005",
                            severity="error",
                            interface="*",
                            scenario=sc_n,
                            mode="functional",
                            check="*",
                            message=(
                                f"functional-mode case-analysis inversion in '{bname}' ({sc_n}): "
                                f"'{sig}' set to scan value '{scan_val_expected}' during functional mode (expected '{func_val_expected}')"
                            ),
                            port=sig,
                            clock="*",
                            expected_value=func_val_expected,
                            actual_value=",".join(sorted(vals)),
                            delta="func_mode_inversion",
                        )
                    )

            # Reuse SDC-154/155 DFT findings when DFT signals are referenced in SDC
            if binfo.expanded_text.strip():
                for df in dft_findings(binfo.expanded_text, ctx=context):
                    findings.append(
                        BudgetFinding(
                            code="IOB-CDC-005",
                            severity="error" if eff_strict else "warning",
                            interface="*",
                            scenario=sc_n or "*",
                            mode="scan",
                            check="*",
                            message=f"DFT/scan constraint gap in '{bname}' ({df.code}): {df.msg}",
                            port=scan_sig or "*",
                            clock="*",
                            expected_value="set_case_analysis on scan/test mode signal",
                            actual_value=df.code,
                            delta="scan_constraint_gap",
                        )
                    )

        # Strict scan-mode clocking check when --check-cdc or manifest.scan_config is set
        if eff_strict:
            # Verify scan clock / case_analysis coverage exists
            all_case_sigs: Dict[str, Set[str]] = {}
            for binfo in all_blk_infos:
                for sig, vals in binfo.case_analyses.items():
                    if _is_dft_signal(sig) or (scan_sig and sig == scan_sig):
                        all_case_sigs.setdefault(sig, set()).update(vals)

            has_scan_clk = (scan_clk_expected in all_clocks) if scan_clk_expected else any(
                "scan" in cname.lower() or "dft" in cname.lower() for cname in all_clocks
            )
            if scan_clk_expected and scan_clk_expected not in all_clocks:
                findings.append(
                    BudgetFinding(
                        code="IOB-CDC-005",
                        severity="error",
                        interface="*",
                        scenario="scan",
                        mode="scan",
                        check="*",
                        message=(
                            f"declared scan clock '{scan_clk_expected}' is missing from block SDC create_clock definitions"
                        ),
                        port="*",
                        clock=scan_clk_expected,
                        expected_value=f"create_clock -name {scan_clk_expected}",
                        actual_value="missing",
                        delta="missing_scan_clock",
                    )
                )

            if context is not None and scan_sig and scan_sig not in getattr(context, "ports", {}):
                findings.append(
                    BudgetFinding(
                        code="IOB-CDC-005",
                        severity="error",
                        interface="*",
                        scenario="scan",
                        mode="scan",
                        check="*",
                        message=f"declared scan enable/testmode signal '{scan_sig}' not found on '{context.top_module}'",
                        port=scan_sig,
                        clock="*",
                        expected_value="existing top DFT port",
                        actual_value="not found",
                        delta="missing_scan_port",
                    )
                )

            if not all_case_sigs and not has_scan_clk:
                findings.append(
                    BudgetFinding(
                        code="IOB-CDC-005",
                        severity="error",
                        interface="*",
                        scenario="scan",
                        mode="scan",
                        check="*",
                        message=(
                            "scan scenarios present without scan-mode clocking isolation: no DFT set_case_analysis "
                            "(e.g. testmode_i / scan_en) or dedicated scan clock found in block SDCs"
                        ),
                        port=scan_sig or "testmode_i/scan_en",
                        clock="*",
                        expected_value="set_case_analysis 1 or scan create_clock",
                        actual_value="missing",
                        delta="missing_scan_clocking",
                    )
                )

            scan_checks.append({
                "scan_signal": scan_sig or "(auto-detected)",
                "case_analysis_signals": {k: sorted(v) for k, v in sorted(all_case_sigs.items())},
                "scan_clock": scan_clk_expected or ("(present)" if has_scan_clk else "(shared functional clock)"),
                "status": "PASS" if not any(f.code == "IOB-CDC-005" for f in findings) else "FAIL",
            })

    return CdcValidationReport(
        passed=(not any(f.severity == "error" for f in findings)),
        strict_mode=eff_strict,
        clocks_discovered=clocks_discovered,
        declared_clock_groups=declared_groups,
        missing_clock_groups=missing_groups,
        reset_checks=reset_checks,
        scan_checks=scan_checks,
        interface_checks=interface_checks,
        findings=findings,
    )
