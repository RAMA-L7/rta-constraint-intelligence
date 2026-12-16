"""Hierarchical netlist structural & cross-block connectivity verification for I/O budgets.

Validates a ``BudgetManifest`` against a ``DesignContext`` (from Verilog or
``--netlist-manifest`` JSON):
  - IOB-NET-001: Budget block cannot be resolved to top module or hierarchy instance
  - IOB-NET-002: Top-level port or wildcard/bus does not resolve on top module
  - IOB-NET-003: Sub-block port/pin/bus/wildcard does not resolve (or bit out of range)
  - IOB-NET-004: Port/pin direction incompatible with driver/receiver role
  - IOB-NET-005: Cross-block connectivity mismatch (driver & receiver share no net)
  - IOB-NET-006: Floating/unconnected driver or receiver pin
"""

from dataclasses import dataclass, field
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from design_context import DesignContext, DesignInstance
from io_budget import BudgetFinding, BudgetManifest, _ports_match

try:
    from rtl_netlist import RtlContextInfo
except ImportError:  # pragma: no cover
    from rta.engine.budget.rtl_netlist import RtlContextInfo


@dataclass
class ManifestDiffItem:
    category: str       # top_module | module_name | instance_path | port | direction | bus_range | connectivity
    object_id: str
    manifest_value: str
    rtl_value: str
    severity: str = "error"
    message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "category": self.category,
            "object_id": self.object_id,
            "manifest_value": self.manifest_value,
            "rtl_value": self.rtl_value,
            "severity": self.severity,
            "message": self.message,
        }


@dataclass
class ManifestComparisonReport:
    matched: bool
    summary: Dict[str, int] = field(default_factory=dict)
    differences: List[ManifestDiffItem] = field(default_factory=list)
    findings: List[BudgetFinding] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "matched": self.matched,
            "summary": dict(self.summary),
            "differences": [d.to_dict() for d in self.differences],
            "findings": [f.to_dict() for f in self.findings],
        }


@dataclass
class ResolvedBlock:
    block_name: str
    is_top: bool
    module: str
    instance_paths: Tuple[str, ...] = ()


@dataclass
class ResolvedEndpoint:
    block_name: str
    port_pattern: str
    role: str                    # "driver" | "receiver"
    matched_objects: Tuple[str, ...] = ()
    connected_nets: Tuple[str, ...] = ()
    resolved: bool = False


@dataclass
class CrossBlockCheckResult:
    interface: str
    driver_block: str
    receiver_block: str
    driver: ResolvedEndpoint
    receiver: ResolvedEndpoint
    shared_nets: Tuple[str, ...] = ()
    connected: bool = False
    findings: List[BudgetFinding] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "interface": self.interface,
            "driver_block": self.driver_block,
            "receiver_block": self.receiver_block,
            "driver_objects": list(self.driver.matched_objects),
            "driver_nets": list(self.driver.connected_nets),
            "receiver_objects": list(self.receiver.matched_objects),
            "receiver_nets": list(self.receiver.connected_nets),
            "shared_nets": list(self.shared_nets),
            "connected": self.connected,
            "findings": [f.to_dict() for f in self.findings],
        }


@dataclass
class NetlistBudgetValidationReport:
    top_module: str
    passed: bool
    validation_source: str = "manifest_only"   # manifest_only | real_rtl | both
    rtl_files: List[str] = field(default_factory=list)
    generated_instances: List[str] = field(default_factory=list)
    resolved_blocks: Dict[str, ResolvedBlock] = field(default_factory=dict)
    checks: List[CrossBlockCheckResult] = field(default_factory=list)
    manifest_comparison: Optional[ManifestComparisonReport] = None
    findings: List[BudgetFinding] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "top_module": self.top_module,
            "passed": self.passed,
            "validation_source": self.validation_source,
            "rtl_files": list(self.rtl_files),
            "generated_instances": list(self.generated_instances),
            "resolved_blocks": {
                k: {
                    "is_top": v.is_top,
                    "module": v.module,
                    "instance_paths": list(v.instance_paths),
                }
                for k, v in sorted(self.resolved_blocks.items())
            },
            "checks": [c.to_dict() for c in self.checks],
            "findings": [f.to_dict() for f in self.findings],
        }
        if self.manifest_comparison is not None:
            out["manifest_comparison"] = self.manifest_comparison.to_dict()
        return out


_BIT_RE = re.compile(r"^(.*?)\[([^\]]+)\]$")


def _split_bus_expr(name: str) -> Tuple[str, Optional[Any]]:
    m = _BIT_RE.match(name.strip())
    if not m:
        return name.strip(), None
    base, inner = m.group(1), m.group(2).strip()
    if inner == "*":
        return base, "*"
    rm = re.match(r"^(\d+)\s*:\s*(\d+)$", inner)
    if rm:
        a, b = int(rm.group(1)), int(rm.group(2))
        return base, (min(a, b), max(a, b))
    if inner.isdigit():
        return base, int(inner)
    return base, inner


def _net_base(net_name: str) -> str:
    return _BIT_RE.sub(r"\1", net_name.strip())


def _bit_in_range(spec: Any, msb: Optional[int], lsb: Optional[int]) -> bool:
    if spec is None or spec == "*" or msb is None or lsb is None:
        return True
    lo, hi = min(lsb, msb), max(lsb, msb)
    if isinstance(spec, int):
        return lo <= spec <= hi
    if isinstance(spec, tuple):
        return not (spec[1] < lo or spec[0] > hi)
    return True


def _endpoint_name_matches(
    port_pattern: str,
    base_pat: str,
    bit_spec: Any,
    target: str,
) -> bool:
    """Match a budget port/pin pattern (including bus wildcards like ``gpio_o[*]`` or slices)
    against either a collapsed bus port name (``gpio_o``) or a bit-blasted pin name (``gpio_o[0]``).
    """
    if _ports_match(port_pattern, target):
        return True
    if bit_spec is None:
        return False
    t_base, t_spec = _split_bus_expr(target)
    if t_spec is None and _ports_match(base_pat, target):
        return True
    if t_spec is not None and _ports_match(base_pat, t_base):
        if bit_spec == "*" or t_spec == "*":
            return True
        if isinstance(bit_spec, int) and isinstance(t_spec, int):
            return bit_spec == t_spec
        if isinstance(bit_spec, tuple) and isinstance(t_spec, int):
            return bit_spec[0] <= t_spec <= bit_spec[1]
        if isinstance(bit_spec, tuple) and isinstance(t_spec, tuple):
            return not (bit_spec[1] < t_spec[0] or bit_spec[0] > t_spec[1])
    return False


def resolve_budget_block(
    block_name: str,
    ctx: DesignContext,
    *,
    explicit_instance: str = "",
    explicit_module: str = "",
) -> Optional[ResolvedBlock]:
    """Resolve a budget block name to top-level module or hierarchical instances in ``ctx``."""
    if explicit_instance:
        inst = ctx.instances.get(explicit_instance)
        if inst:
            return ResolvedBlock(
                block_name=block_name,
                is_top=False,
                module=explicit_module or inst.module,
                instance_paths=(inst.path,),
            )
        return None

    # Top-level match (including explicit opt-in 'pad_ring' chip I/O pseudo-block)
    if block_name in (ctx.top_module, "top", "pad_ring") or (
        block_name.endswith("_top")
        and ctx.top_module
        and block_name[:-4] in ctx.top_module
    ):
        return ResolvedBlock(
            block_name=block_name,
            is_top=True,
            module=ctx.top_module,
            instance_paths=(),
        )

    # Exact instance path or leaf name
    if block_name in ctx.instances:
        inst = ctx.instances[block_name]
        return ResolvedBlock(
            block_name=block_name,
            is_top=False,
            module=inst.module,
            instance_paths=(inst.path,),
        )

    exact_leaf = [i for i in ctx.instances.values() if i.name == block_name]
    if exact_leaf:
        return ResolvedBlock(
            block_name=block_name,
            is_top=False,
            module=exact_leaf[0].module,
            instance_paths=tuple(sorted(i.path for i in exact_leaf)),
        )

    # Module-type match (e.g., croc_domain -> i_croc, user_domain -> i_user)
    by_mod = [i for i in ctx.instances.values() if i.module == block_name]
    if by_mod:
        return ResolvedBlock(
            block_name=block_name,
            is_top=False,
            module=block_name,
            instance_paths=tuple(sorted(i.path for i in by_mod)),
        )

    # Hierarchical suffix/name heuristic (e.g., uart -> i_uart/obi_uart, sram -> i_sram_shim/i_sram)
    blk_low = block_name.lower()
    # Prefer shim/wrapper when block port is OBI (or all matching instances sorted)
    suffix_hits = [
        i for i in ctx.instances.values()
        if i.name.lower() == f"i_{blk_low}"
        or i.name.lower().startswith(f"i_{blk_low}_")
        or i.module.lower() == blk_low
        or i.module.lower().endswith(f"_{blk_low}")
        or f"_{blk_low}_" in i.name.lower()
    ]
    if suffix_hits:
        # Exclude nested descendants of an already-matched block instance
        # (e.g., i_uart/i_uart_tx inside i_uart, or i_sram/gen_blackbox inside i_sram).
        hit_paths = {i.path for i in suffix_hits}
        top_hits = [
            i for i in suffix_hits
            if not any(other != i.path and i.path.startswith(other + "/") for other in hit_paths)
        ]
        mods = sorted({i.module for i in top_hits})
        return ResolvedBlock(
            block_name=block_name,
            is_top=False,
            module=mods[0] if len(mods) == 1 else ", ".join(mods),
            instance_paths=tuple(sorted(i.path for i in top_hits)),
        )

    return None


def _resolve_endpoint(
    blk: ResolvedBlock,
    port_pattern: str,
    role: str,
    interface: str,
    scenario: str,
    mode: str,
    check: str,
    clock: str,
    ctx: DesignContext,
    rtl_info: Optional[RtlContextInfo] = None,
) -> Tuple[ResolvedEndpoint, List[BudgetFinding]]:
    findings: List[BudgetFinding] = []
    base_pat, bit_spec = _split_bus_expr(port_pattern)

    if blk.is_top:
        matched_ports: List[str] = []
        matched_nets: Set[str] = set()
        want_top_dirs = ("input", "inout") if role == "driver" else ("output", "inout")
        bad_top_dirs: List[Tuple[str, str]] = []
        for pname, dp in sorted(ctx.ports.items()):
            if _endpoint_name_matches(port_pattern, base_pat, bit_spec, pname):
                if not _bit_in_range(bit_spec, dp.msb, dp.lsb):
                    findings.append(
                        BudgetFinding(
                            code="IOB-NET-002",
                            severity="error",
                            interface=interface,
                            scenario=scenario,
                            mode=mode,
                            check=check,
                            message=(
                                f"bus bit/slice '{port_pattern}' is out of range for top port "
                                f"'{pname}' [{dp.msb}:{dp.lsb}] in '{ctx.top_module}'"
                            ),
                            port=port_pattern,
                            clock=clock,
                            expected_value=f"[{dp.msb}:{dp.lsb}]",
                            actual_value=port_pattern,
                            delta="out of range",
                        )
                    )
                    return ResolvedEndpoint(blk.block_name, port_pattern, role), findings
                if dp.direction and dp.direction not in want_top_dirs:
                    bad_top_dirs.append((pname, dp.direction))
                matched_ports.append(pname)
                matched_nets.add(pname)
                for pin_p in ctx.net_pins.get(pname, set()):
                    for n in ctx.pin_nets.get(pin_p, set()):
                        matched_nets.add(n)

        if bad_top_dirs:
            for pname, pdir in bad_top_dirs:
                findings.append(
                    BudgetFinding(
                        code="IOB-NET-004",
                        severity="error",
                        interface=interface,
                        scenario=scenario,
                        mode=mode,
                        check=check,
                        message=(
                            f"direction mismatch on top port {role} '{pname}': RTL declares '{pdir}', "
                            f"expected one of {want_top_dirs}"
                        ),
                        port=pname,
                        clock=clock,
                        expected_value="/".join(want_top_dirs),
                        actual_value=pdir,
                        delta="direction mismatch",
                    )
                )

        if not matched_ports:
            findings.append(
                BudgetFinding(
                    code="IOB-NET-002",
                    severity="error",
                    interface=interface,
                    scenario=scenario,
                    mode=mode,
                    check=check,
                    message=(
                        f"unresolved {role} port/wildcard '{port_pattern}' on top module "
                        f"'{ctx.top_module}' (block '{blk.block_name}')"
                    ),
                    port=port_pattern,
                    clock=clock,
                    expected_value="existing top port",
                    actual_value="not found",
                    delta="unresolved",
                )
            )
            return ResolvedEndpoint(blk.block_name, port_pattern, role), findings

        return ResolvedEndpoint(
            block_name=blk.block_name,
            port_pattern=port_pattern,
            role=role,
            matched_objects=tuple(sorted(set(matched_ports))),
            connected_nets=tuple(sorted(matched_nets)),
            resolved=True,
        ), findings

    # Sub-block instances: prefer direct instance pins, then child sub-instance pins,
    # then module_port_dirs fallback.
    matched_pins: List[str] = []
    matched_nets: Set[str] = set()
    bad_dirs: List[Tuple[str, str]] = []
    want_dirs = ("output", "inout") if role == "driver" else ("input", "inout")

    for ipath in blk.instance_paths:
        inst = ctx.instances.get(ipath)
        if not inst:
            continue
        mod_dirs = ctx.module_port_dirs.get(inst.module, {})
        prefix = ipath + "/"

        direct_hits: List[str] = []
        child_hits: List[str] = []
        for pin_path in sorted(ctx.pins):
            if not pin_path.startswith(prefix):
                continue
            rel = pin_path[len(prefix):]
            leaf = rel.rsplit("/", 1)[-1]
            if _endpoint_name_matches(port_pattern, base_pat, bit_spec, rel) or _endpoint_name_matches(
                port_pattern, base_pat, bit_spec, leaf
            ):
                if "/" not in rel:
                    direct_hits.append(pin_path)
                else:
                    child_hits.append(pin_path)

        chosen_hits = direct_hits if direct_hits else child_hits
        scoped_net_bounds = rtl_info.scoped_nets.get(ipath, {}) if rtl_info is not None else {}
        for pin_path in chosen_hits:
            rel = pin_path[len(prefix):]
            leaf = rel.rsplit("/", 1)[-1]
            pbase, _pspec = _split_bus_expr(leaf)
            net_bounds = scoped_net_bounds.get(pbase) or ctx.nets.get(pbase) or ctx.nets.get(leaf)
            if net_bounds and not _bit_in_range(bit_spec, net_bounds[0], net_bounds[1]):
                findings.append(
                    BudgetFinding(
                        code="IOB-NET-003",
                        severity="error",
                        interface=interface,
                        scenario=scenario,
                        mode=mode,
                        check=check,
                        message=(
                            f"bus bit/slice '{port_pattern}' out of range for '{pin_path}' "
                            f"[{net_bounds[0]}:{net_bounds[1]}]"
                        ),
                        port=port_pattern,
                        clock=clock,
                        expected_value=f"[{net_bounds[0]}:{net_bounds[1]}]",
                        actual_value=port_pattern,
                        delta="out of range",
                    )
                )
                return ResolvedEndpoint(blk.block_name, port_pattern, role), findings

            sub_inst_path, _, sub_pin_leaf = pin_path.rpartition("/")
            sub_inst = ctx.instances.get(sub_inst_path)
            pdir = ""
            if sub_inst:
                pdir = ctx.module_port_dirs.get(sub_inst.module, {}).get(_split_bus_expr(sub_pin_leaf)[0], "")
                if not pdir:
                    pdir = ctx.module_port_dirs.get(sub_inst.module, {}).get(sub_pin_leaf, "")
            if "/" in rel and pdir and pdir not in want_dirs:
                # For internal hierarchical search, skip pins of the opposite direction
                continue
            if "/" not in rel and pdir and pdir not in want_dirs:
                bad_dirs.append((pin_path, pdir))
            matched_pins.append(pin_path)
            for n in ctx.pin_nets.get(pin_path, set()):
                matched_nets.add(n)

        # Fallback 1: module_port_dirs declared without explicit pins
        if not matched_pins:
            for mport, mdir in sorted(mod_dirs.items()):
                if _endpoint_name_matches(port_pattern, base_pat, bit_spec, mport):
                    cand = prefix + mport
                    if mdir not in want_dirs:
                        bad_dirs.append((cand, mdir))
                    matched_pins.append(cand)
                    for n in ctx.pin_nets.get(cand, set()):
                        matched_nets.add(n)

        # Fallback 2: internal block-scoped signals/nets (e.g. croc_domain.xbar_mem_bank_obi_req[*], uart_obi_req)
        if not matched_pins and rtl_info is not None:
            sc_map = rtl_info.scoped_net_map.get(ipath, {})
            for sig_name, bounds in sorted(scoped_net_bounds.items()):
                if not _endpoint_name_matches(port_pattern, base_pat, bit_spec, sig_name):
                    continue
                if bounds and not _bit_in_range(bit_spec, bounds[0], bounds[1]):
                    findings.append(
                        BudgetFinding(
                            code="IOB-NET-003",
                            severity="error",
                            interface=interface,
                            scenario=scenario,
                            mode=mode,
                            check=check,
                            message=(
                                f"bus bit/slice '{port_pattern}' out of range for internal net "
                                f"'{ipath}/{sig_name}' [{bounds[0]}:{bounds[1]}]"
                            ),
                            port=port_pattern,
                            clock=clock,
                            expected_value=f"[{bounds[0]}:{bounds[1]}]",
                            actual_value=port_pattern,
                            delta="out of range",
                        )
                    )
                    return ResolvedEndpoint(blk.block_name, port_pattern, role), findings

                msb, lsb = bounds if bounds else (None, None)
                if msb is not None and lsb is not None and bit_spec is not None:
                    lo, hi = min(lsb, msb), max(lsb, msb)
                    if bit_spec == "*":
                        indices = list(range(lo, hi + 1))
                    elif isinstance(bit_spec, int):
                        indices = [bit_spec]
                    elif isinstance(bit_spec, tuple):
                        indices = list(range(max(lo, bit_spec[0]), min(hi, bit_spec[1]) + 1))
                    else:
                        indices = []
                    for bi in indices:
                        obj = f"{prefix}{sig_name}[{bi}]"
                        matched_pins.append(obj)
                        net_id = sc_map.get(f"{sig_name}[{bi}]") or sc_map.get(sig_name)
                        if net_id:
                            matched_nets.add(net_id)
                else:
                    obj = f"{prefix}{sig_name}"
                    matched_pins.append(obj)
                    net_id = sc_map.get(sig_name)
                    if net_id:
                        matched_nets.add(net_id)

    if not matched_pins:
        findings.append(
            BudgetFinding(
                code="IOB-NET-003",
                severity="error",
                interface=interface,
                scenario=scenario,
                mode=mode,
                check=check,
                message=(
                    f"unresolved {role} port/pin '{port_pattern}' in block '{blk.block_name}' "
                    f"(instances: {', '.join(blk.instance_paths)})"
                ),
                port=port_pattern,
                clock=clock,
                expected_value="matching netlist pin/port",
                actual_value="not found",
                delta="unresolved",
            )
        )
        return ResolvedEndpoint(blk.block_name, port_pattern, role), findings

    if bad_dirs:
        for pin_p, pdir in bad_dirs:
            findings.append(
                BudgetFinding(
                    code="IOB-NET-004",
                    severity="error",
                    interface=interface,
                    scenario=scenario,
                    mode=mode,
                    check=check,
                    message=(
                        f"direction mismatch on {role} '{pin_p}': netlist declares '{pdir}', "
                        f"expected one of {want_dirs}"
                    ),
                    port=pin_p,
                    clock=clock,
                    expected_value="/".join(want_dirs),
                    actual_value=pdir,
                    delta="direction mismatch",
                )
            )

    return ResolvedEndpoint(
        block_name=blk.block_name,
        port_pattern=port_pattern,
        role=role,
        matched_objects=tuple(sorted(set(matched_pins))),
        connected_nets=tuple(sorted(matched_nets)),
        resolved=True,
    ), findings


def _nets_connect(drv_nets: Sequence[str], rcv_nets: Sequence[str], ctx: DesignContext) -> Tuple[bool, Tuple[str, ...]]:
    """Return (connected, shared_nets) supporting exact & bus-base matching."""
    drv_set = set(drv_nets)
    rcv_set = set(rcv_nets)
    direct = sorted(drv_set & rcv_set)
    if direct:
        return True, tuple(direct)

    drv_bases = {_net_base(n): n for n in drv_set}
    rcv_bases = {_net_base(n): n for n in rcv_set}
    shared_bases = sorted(set(drv_bases) & set(rcv_bases))
    if shared_bases:
        return True, tuple(shared_bases)
    return False, ()


def _fmt_range(msb: Optional[int], lsb: Optional[int]) -> str:
    if msb is None or lsb is None:
        return "scalar"
    return f"[{msb}:{lsb}]"


def compare_manifest_to_rtl(
    manifest: BudgetManifest,
    rtl_ctx: DesignContext,
    manifest_ctx: DesignContext,
    rtl_report: NetlistBudgetValidationReport,
    manifest_report: Optional[NetlistBudgetValidationReport] = None,
) -> ManifestComparisonReport:
    """Compare a modeled netlist manifest against real elaborated RTL.

    Reports mismatches across top_module, module_names, instance_paths, ports,
    directions, bus_ranges, and interface connectivity without silently accepting
    inconsistencies.
    """
    diffs: List[ManifestDiffItem] = []
    findings: List[BudgetFinding] = []

    def _add(
        code: str,
        category: str,
        obj: str,
        m_val: str,
        r_val: str,
        msg: str,
        *,
        interface: str = "*",
        port: str = "",
    ) -> None:
        diffs.append(
            ManifestDiffItem(
                category=category,
                object_id=obj,
                manifest_value=m_val,
                rtl_value=r_val,
                severity="error",
                message=msg,
            )
        )
        findings.append(
            BudgetFinding(
                code=code,
                severity="error",
                interface=interface,
                scenario="*",
                mode="*",
                check="*",
                message=msg,
                port=port or obj,
                clock="*",
                expected_value=r_val,
                actual_value=m_val,
                delta="manifest_vs_rtl_mismatch",
            )
        )

    # 1. Top module check
    if manifest_ctx.top_module != rtl_ctx.top_module:
        _add(
            "IOB-CMP-001",
            "top_module",
            "top_module",
            manifest_ctx.top_module or "(none)",
            rtl_ctx.top_module or "(none)",
            f"modeled manifest top_module '{manifest_ctx.top_module}' disagrees with real RTL top '{rtl_ctx.top_module}'",
        )

    # 2. Instance paths and module names
    for ipath, minst in sorted(manifest_ctx.instances.items()):
        rinst = rtl_ctx.instances.get(ipath)
        if rinst is None:
            _add(
                "IOB-CMP-003",
                "instance_path",
                ipath,
                f"{minst.module} ({ipath})",
                "missing in real RTL",
                f"manifest instance '{ipath}' (module '{minst.module}') does not exist at that path in real RTL",
            )
        elif minst.module != rinst.module:
            _add(
                "IOB-CMP-002",
                "module_name",
                ipath,
                minst.module,
                rinst.module,
                f"module mismatch on instance '{ipath}': manifest declares '{minst.module}', real RTL instantiates '{rinst.module}'",
            )

    # 3. Top ports: presence, direction, bus range
    for pname, mdp in sorted(manifest_ctx.ports.items()):
        rdp = rtl_ctx.ports.get(pname)
        if rdp is None:
            _add(
                "IOB-CMP-004",
                "port",
                f"{rtl_ctx.top_module}.{pname}",
                f"{mdp.direction} {_fmt_range(mdp.msb, mdp.lsb)}",
                "missing in real RTL",
                f"manifest top port '{pname}' does not exist on real RTL module '{rtl_ctx.top_module}'",
                port=pname,
            )
            continue
        if mdp.direction != rdp.direction:
            _add(
                "IOB-CMP-005",
                "direction",
                f"{rtl_ctx.top_module}.{pname}",
                mdp.direction,
                rdp.direction,
                f"top port '{pname}' direction mismatch: manifest declares '{mdp.direction}', real RTL declares '{rdp.direction}'",
                port=pname,
            )
        if (mdp.msb, mdp.lsb) != (rdp.msb, rdp.lsb):
            _add(
                "IOB-CMP-006",
                "bus_range",
                f"{rtl_ctx.top_module}.{pname}",
                _fmt_range(mdp.msb, mdp.lsb),
                _fmt_range(rdp.msb, rdp.lsb),
                f"top port '{pname}' bus range mismatch: manifest declares {_fmt_range(mdp.msb, mdp.lsb)}, real RTL has {_fmt_range(rdp.msb, rdp.lsb)}",
                port=pname,
            )

    # 4. Module port directories: missing ports & direction mismatches
    for mname, mdirs in sorted(manifest_ctx.module_port_dirs.items()):
        if mname not in rtl_ctx.module_port_dirs:
            _add(
                "IOB-CMP-002",
                "module_name",
                mname,
                mname,
                "missing in real RTL",
                f"manifest module '{mname}' in module_port_dirs not found in real RTL",
            )
            continue
        rdirs = rtl_ctx.module_port_dirs[mname]
        for port_k, mdir in sorted(mdirs.items()):
            pbase, _ = _split_bus_expr(port_k)
            if port_k in rdirs:
                rdir = rdirs[port_k]
            elif pbase in rdirs:
                rdir = rdirs[pbase]
            else:
                _add(
                    "IOB-CMP-004",
                    "port",
                    f"{mname}.{port_k}",
                    f"{mdir} {port_k}",
                    f"not a port of {mname}",
                    f"manifest declares port '{port_k}' on module '{mname}', which is not a port in real RTL",
                    port=port_k,
                )
                continue
            if mdir != rdir:
                _add(
                    "IOB-CMP-005",
                    "direction",
                    f"{mname}.{port_k}",
                    mdir,
                    rdir,
                    f"port direction mismatch on '{mname}.{port_k}': manifest '{mdir}', real RTL '{rdir}'",
                    port=port_k,
                )

    # 5. Explicit pins in manifest vs real RTL pins
    already_flagged_ports = {d.object_id for d in diffs}
    for mpin in sorted(manifest_ctx.pins):
        if "/" not in mpin or mpin in rtl_ctx.pins:
            continue
        inst_p, _, leaf = mpin.rpartition("/")
        rinst = rtl_ctx.instances.get(inst_p)
        if rinst is None:
            continue  # instance path mismatch already recorded above
        pbase, _ = _split_bus_expr(leaf)
        rdirs = rtl_ctx.module_port_dirs.get(rinst.module, {})
        if leaf not in rdirs and pbase not in rdirs:
            obj_key = f"{rinst.module}.{leaf}"
            if obj_key not in already_flagged_ports and f"{rinst.module}.{pbase}" not in already_flagged_ports:
                _add(
                    "IOB-CMP-004",
                    "port",
                    mpin,
                    mpin,
                    f"absent on {rinst.module} (has: {', '.join(sorted(rdirs)[:6])})",
                    f"manifest pin '{mpin}' does not exist as a port on real RTL module '{rinst.module}'",
                    port=mpin,
                )

    # 6. Interface resolution & connectivity comparison
    if manifest_report is not None:
        rtl_by_if = {c.interface: c for c in rtl_report.checks}
        man_by_if = {c.interface: c for c in manifest_report.checks}
        for if_name, rchk in sorted(rtl_by_if.items()):
            mchk = man_by_if.get(if_name)
            if mchk is None:
                continue
            if mchk.connected != rchk.connected:
                _add(
                    "IOB-CMP-007",
                    "connectivity",
                    if_name,
                    f"connected={mchk.connected}",
                    f"connected={rchk.connected}",
                    f"interface '{if_name}' connectivity disagrees: manifest={mchk.connected}, real RTL={rchk.connected}",
                    interface=if_name,
                )
            elif (
                mchk.driver.matched_objects != rchk.driver.matched_objects
                or mchk.receiver.matched_objects != rchk.receiver.matched_objects
            ):
                _add(
                    "IOB-CMP-007",
                    "connectivity",
                    if_name,
                    f"drv={list(mchk.driver.matched_objects)}, rcv={list(mchk.receiver.matched_objects)}",
                    f"drv={list(rchk.driver.matched_objects)}, rcv={list(rchk.receiver.matched_objects)}",
                    f"interface '{if_name}' endpoint mapping differs between modeled manifest and real RTL",
                    interface=if_name,
                )

    summary_counts: Dict[str, int] = {"total_differences": len(diffs)}
    for d in diffs:
        summary_counts[d.category] = summary_counts.get(d.category, 0) + 1

    return ManifestComparisonReport(
        matched=(len(diffs) == 0),
        summary=summary_counts,
        differences=diffs,
        findings=findings,
    )


def validate_budget_against_netlist(
    manifest: BudgetManifest,
    ctx: DesignContext,
    *,
    block_instances: Optional[Dict[str, str]] = None,
    rtl_info: Optional[RtlContextInfo] = None,
    validation_source: str = "manifest_only",
    compare_manifest_ctx: Optional[DesignContext] = None,
) -> NetlistBudgetValidationReport:
    """Validate all budget blocks, ports/pins, wildcards, and cross-block connectivity."""
    block_instances = block_instances or {}
    resolved_blocks: Dict[str, ResolvedBlock] = {}
    all_findings: List[BudgetFinding] = []
    checks: List[CrossBlockCheckResult] = []

    for bname in sorted(manifest.blocks):
        rb = resolve_budget_block(
            bname,
            ctx,
            explicit_instance=block_instances.get(bname, ""),
        )
        if rb is not None:
            resolved_blocks[bname] = rb

    has_connectivity_info = bool(ctx.pin_nets or ctx.net_pins or (rtl_info and rtl_info.scoped_net_map))

    # Deduplicate interface checks by (interface, drv_port, rcv_port, clock) while
    # preserving scenario context on findings
    seen_ifaces: Set[Tuple[str, str, str, str]] = set()
    for iface in manifest.interfaces:
        for sc in iface.scenarios:
            clk = sc.clock or iface.clock
            sig = (iface.name, sc.driver_port, sc.receiver_port, clk)
            if sig in seen_ifaces:
                continue
            seen_ifaces.add(sig)

            sc_findings: List[BudgetFinding] = []
            drv_blk = resolved_blocks.get(iface.driver_block)
            rcv_blk = resolved_blocks.get(iface.receiver_block)

            if drv_blk is None:
                sc_findings.append(
                    BudgetFinding(
                        code="IOB-NET-001",
                        severity="error",
                        interface=iface.name,
                        scenario=sc.scenario,
                        mode=sc.mode,
                        check=sc.check,
                        message=(
                            f"driver block '{iface.driver_block}' could not be resolved to any "
                            f"module or instance in design '{ctx.top_module}'"
                        ),
                        port=sc.driver_port,
                        clock=clk,
                        expected_value="existing module/instance",
                        actual_value="not found",
                        delta="unresolved",
                    )
                )
            if rcv_blk is None:
                sc_findings.append(
                    BudgetFinding(
                        code="IOB-NET-001",
                        severity="error",
                        interface=iface.name,
                        scenario=sc.scenario,
                        mode=sc.mode,
                        check=sc.check,
                        message=(
                            f"receiver block '{iface.receiver_block}' could not be resolved to any "
                            f"module or instance in design '{ctx.top_module}'"
                        ),
                        port=sc.receiver_port,
                        clock=clk,
                        expected_value="existing module/instance",
                        actual_value="not found",
                        delta="unresolved",
                    )
                )

            drv_ep = ResolvedEndpoint(iface.driver_block, sc.driver_port, "driver")
            rcv_ep = ResolvedEndpoint(iface.receiver_block, sc.receiver_port, "receiver")

            if drv_blk is not None:
                drv_ep, drv_f = _resolve_endpoint(
                    drv_blk, sc.driver_port, "driver", iface.name, sc.scenario, sc.mode, sc.check, clk, ctx, rtl_info=rtl_info
                )
                sc_findings.extend(drv_f)
            if rcv_blk is not None:
                rcv_ep, rcv_f = _resolve_endpoint(
                    rcv_blk, sc.receiver_port, "receiver", iface.name, sc.scenario, sc.mode, sc.check, clk, ctx, rtl_info=rtl_info
                )
                sc_findings.extend(rcv_f)

            connected = False
            shared_nets: Tuple[str, ...] = ()
            if drv_ep.resolved and rcv_ep.resolved and has_connectivity_info:
                if not drv_ep.connected_nets:
                    sc_findings.append(
                        BudgetFinding(
                            code="IOB-NET-006",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"floating driver endpoint '{iface.driver_block}.{sc.driver_port}' "
                                f"has no connected net in '{ctx.top_module}'"
                            ),
                            port=sc.driver_port,
                            clock=clk,
                            expected_value="connected net",
                            actual_value="unconnected",
                            delta="floating",
                        )
                    )
                if not rcv_ep.connected_nets:
                    sc_findings.append(
                        BudgetFinding(
                            code="IOB-NET-006",
                            severity="error",
                            interface=iface.name,
                            scenario=sc.scenario,
                            mode=sc.mode,
                            check=sc.check,
                            message=(
                                f"floating receiver endpoint '{iface.receiver_block}.{sc.receiver_port}' "
                                f"has no connected net in '{ctx.top_module}'"
                            ),
                            port=sc.receiver_port,
                            clock=clk,
                            expected_value="connected net",
                            actual_value="unconnected",
                            delta="floating",
                        )
                    )
                if drv_ep.connected_nets and rcv_ep.connected_nets:
                    connected, shared_nets = _nets_connect(drv_ep.connected_nets, rcv_ep.connected_nets, ctx)
                    if not connected:
                        sc_findings.append(
                            BudgetFinding(
                                code="IOB-NET-005",
                                severity="error",
                                interface=iface.name,
                                scenario=sc.scenario,
                                mode=sc.mode,
                                check=sc.check,
                                message=(
                                    f"cross-block connectivity failure on '{iface.name}': "
                                    f"driver '{iface.driver_block}.{sc.driver_port}' "
                                    f"(nets={list(drv_ep.connected_nets)}) does not connect to "
                                    f"receiver '{iface.receiver_block}.{sc.receiver_port}' "
                                    f"(nets={list(rcv_ep.connected_nets)})"
                                ),
                                port=f"{sc.driver_port} -> {sc.receiver_port}",
                                clock=clk,
                                expected_value=", ".join(drv_ep.connected_nets),
                                actual_value=", ".join(rcv_ep.connected_nets),
                                delta="disconnected",
                            )
                        )
            elif drv_ep.resolved and rcv_ep.resolved:
                connected = True

            checks.append(
                CrossBlockCheckResult(
                    interface=iface.name,
                    driver_block=iface.driver_block,
                    receiver_block=iface.receiver_block,
                    driver=drv_ep,
                    receiver=rcv_ep,
                    shared_nets=shared_nets,
                    connected=connected and not sc_findings,
                    findings=sc_findings,
                )
            )
            all_findings.extend(sc_findings)

    rtl_files = list(rtl_info.source_files) if rtl_info is not None else []
    gen_insts = list(rtl_info.generated_instances) if rtl_info is not None else []
    eff_source = validation_source
    if compare_manifest_ctx is not None:
        eff_source = "both"

    report = NetlistBudgetValidationReport(
        top_module=ctx.top_module,
        passed=(len(all_findings) == 0),
        validation_source=eff_source,
        rtl_files=rtl_files,
        generated_instances=gen_insts,
        resolved_blocks=resolved_blocks,
        checks=checks,
        findings=all_findings,
    )

    if compare_manifest_ctx is not None:
        man_report = validate_budget_against_netlist(
            manifest,
            compare_manifest_ctx,
            block_instances=block_instances,
            validation_source="manifest_only",
        )
        cmp_report = compare_manifest_to_rtl(
            manifest,
            ctx,
            compare_manifest_ctx,
            report,
            manifest_report=man_report,
        )
        report.manifest_comparison = cmp_report
        report.findings.extend(cmp_report.findings)
        report.passed = len(report.findings) == 0

    return report
