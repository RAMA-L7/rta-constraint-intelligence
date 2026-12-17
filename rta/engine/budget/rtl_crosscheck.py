"""Optional external SystemVerilog frontend (Surelog / Verilator) cross-check engine.

Compares Ṛta's internal RTL elaboration (``elaborate_rtl_fileset``) against an
optional external SystemVerilog parser/elaborator (Surelog preferred, Verilator
supported as alternative). Neither external tool is required to install or run
Ṛta; when unavailable, the engine emits a deterministic report documenting the
internal elaboration results, unavailability details, and install remediation.

Difference severity taxonomy:
  - CRITICAL: endpoint (port/direction/missing module) or net connectivity mismatch
  - WARNING:  hierarchy, naming, generated instance name, module count, or bus-range mismatch
  - INFO:     unsupported construct or parser limitation
"""

from __future__ import annotations

from dataclasses import dataclass, field
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import xml.etree.ElementTree as ET

try:
    from rta.engine.budget.rtl_netlist import (
        RtlFileset,
        RtlFilesetError,
        elaborate_rtl_fileset,
        load_rtl_fileset,
    )
except ImportError:  # pragma: no cover
    from rtl_netlist import (  # type: ignore
        RtlFileset,
        RtlFilesetError,
        elaborate_rtl_fileset,
        load_rtl_fileset,
    )

try:
    from rules_registry import APP_VERSION
except ImportError:  # pragma: no cover
    from rta.engine.rules.rules_registry import APP_VERSION


VALID_CROSSCHECK_TOOLS = ("auto", "surelog", "verilator")


@dataclass
class ElaborationSummary:
    """Normalized structural summary extracted from internal or external RTL elaboration."""

    source: str
    top_module: str
    tool_version: str = ""
    modules: List[str] = field(default_factory=list)
    instances: Dict[str, str] = field(default_factory=dict)          # inst_path -> module
    module_ports: Dict[str, Dict[str, Dict[str, str]]] = field(default_factory=dict)
    # module -> port_name -> {"direction": ..., "range": "[msb:lsb]" | "scalar"}
    net_connections: Dict[str, List[str]] = field(default_factory=dict)  # net -> sorted pins
    generated_instances: List[str] = field(default_factory=list)
    unsupported_constructs: List[Dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "tool_version": self.tool_version,
            "top_module": self.top_module,
            "module_count": len(self.modules),
            "modules": list(self.modules),
            "instance_count": len(self.instances),
            "instances": dict(sorted(self.instances.items())),
            "port_count": sum(len(pm) for pm in self.module_ports.values()),
            "module_ports": {
                m: dict(sorted(pm.items()))
                for m, pm in sorted(self.module_ports.items())
            },
            "net_count": len(self.net_connections),
            "net_connections": {
                n: list(pins) for n, pins in sorted(self.net_connections.items())
            },
            "generated_instance_count": len(self.generated_instances),
            "generated_instances": list(self.generated_instances),
            "unsupported_construct_count": len(self.unsupported_constructs),
            "unsupported_constructs": list(self.unsupported_constructs),
        }


@dataclass
class CrossCheckDifference:
    """Categorized discrepancy between internal and external RTL elaboration."""

    severity: str       # "CRITICAL" | "WARNING" | "INFO"
    category: str       # module_count | instance_hierarchy | port_direction | bus_range | net_connectivity | generated_instance | unsupported_construct
    object_id: str
    internal_value: str
    external_value: str
    file: str = ""
    module: str = ""
    instance: str = ""
    port: str = ""
    message: str = ""
    recommended_action: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "severity": self.severity,
            "category": self.category,
            "object_id": self.object_id,
            "internal_value": self.internal_value,
            "external_value": self.external_value,
            "file": self.file,
            "module": self.module,
            "instance": self.instance,
            "port": self.port,
            "message": self.message,
            "recommended_action": self.recommended_action,
        }


@dataclass
class CrossCheckReport:
    """Complete result of cross-checking internal RTL elaboration against an external frontend."""

    status: str                  # "PASS" | "WARN" | "FAIL" | "UNAVAILABLE"
    tool_requested: str
    tool_used: str
    tool_available: bool
    tool_binary: str
    tool_version: str
    top_module: str
    rtl_fileset_path: str
    match_rate: Optional[float]  # 0.0..100.0 or None if external tool unavailable
    internal_result: Dict[str, Any]
    external_result: Dict[str, Any]
    differences: List[CrossCheckDifference] = field(default_factory=list)
    unsupported_constructs: List[Dict[str, str]] = field(default_factory=list)
    recommended_action: str = ""
    error_message: str = ""
    invocation_mode: str = ""
    output_files: List[str] = field(default_factory=list)
    parser_limitations: List[str] = field(default_factory=list)
    version_detection: Dict[str, Any] = field(default_factory=dict)

    @property
    def critical_count(self) -> int:
        return sum(1 for d in self.differences if d.severity == "CRITICAL")

    @property
    def warning_count(self) -> int:
        return sum(1 for d in self.differences if d.severity == "WARNING")

    @property
    def info_count(self) -> int:
        return sum(1 for d in self.differences if d.severity == "INFO")

    @property
    def exit_code(self) -> int:
        if not self.tool_available or self.status in ("UNAVAILABLE", "UNSUPPORTED"):
            return 2
        if self.critical_count > 0 or self.status == "FAIL":
            return 1
        return 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": 1,
            "tool_version": APP_VERSION,
            "status": self.status,
            "exit_code": self.exit_code,
            "tool_requested": self.tool_requested,
            "tool_name": self.tool_used,
            "tool_used": self.tool_used,
            "tool_available": self.tool_available,
            "tool_binary": self.tool_binary,
            "external_tool_version": self.tool_version,
            "invocation_mode": self.invocation_mode,
            "output_files": list(self.output_files),
            "parser_limitations": list(self.parser_limitations),
            "version_detection": dict(self.version_detection),
            "top_module": self.top_module,
            "rtl_fileset": self.rtl_fileset_path,
            "match_rate": self.match_rate,
            "summary": {
                "critical": self.critical_count,
                "warning": self.warning_count,
                "info": self.info_count,
                "total_differences": len(self.differences),
                "unsupported_constructs": len(self.unsupported_constructs),
            },
            "internal_result": self.internal_result,
            "external_result": self.external_result,
            "differences": [d.to_dict() for d in self.differences],
            "unsupported_constructs": list(self.unsupported_constructs),
            "recommended_action": self.recommended_action,
            "error_message": self.error_message,
        }


# ── Internal summary + SV construct scanner ─────────────────────────────────

def _scan_unsupported_sv_constructs(fileset: RtlFileset) -> List[Dict[str, str]]:
    """Scan SystemVerilog sources for constructs only partially modeled internally."""
    findings: List[Dict[str, str]] = []
    patterns = [
        ("sv_interface", re.compile(r"^\s*interface\s+([A-Za-z_]\w*)", re.M),
         "SystemVerilog interface declaration (flattened signals only in lightweight elaborator)"),
        ("sv_modport", re.compile(r"\bmodport\s+([A-Za-z_]\w*)", re.M),
         "SystemVerilog modport direction abstraction"),
        ("sv_bind", re.compile(r"^\s*bind\s+([A-Za-z_]\w*)", re.M),
         "SystemVerilog bind statement"),
        ("sv_wildcard_port", re.compile(r"\(\s*\.\*\s*[,)]"),
         "Implicit .* wildcard port connection"),
        ("sv_typedef_struct", re.compile(r"\btypedef\s+struct\s+packed\b"),
         "Packed struct typedef (treated as aggregate bus width)"),
    ]
    seen_keys: Set[Tuple[str, str]] = set()
    for rel, fpath in zip(fileset.source_rel_paths, fileset.source_files):
        try:
            text = fpath.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for kind, rx, desc in patterns:
            m = rx.search(text)
            if not m:
                continue
            key = (kind, rel)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            line_no = text[:m.start()].count("\n") + 1
            findings.append({
                "construct": kind,
                "file": rel,
                "line": str(line_no),
                "detail": desc,
            })
    return sorted(findings, key=lambda item: (item["construct"], item["file"]))


def _bus_range_str(msb: Optional[int], lsb: Optional[int]) -> str:
    if msb is None or lsb is None:
        return "scalar"
    return f"[{msb}:{lsb}]"


def _build_internal_summary(fileset: RtlFileset) -> ElaborationSummary:
    """Elaborate RTL fileset with Ṛta's internal engine and normalize outputs."""
    ctx, info = elaborate_rtl_fileset(fileset)

    instances = {
        ipath: inst.module
        for ipath, inst in sorted(ctx.instances.items())
    }

    module_ports: Dict[str, Dict[str, Dict[str, str]]] = {}
    top_pm: Dict[str, Dict[str, str]] = {}
    for pname, dport in sorted(ctx.ports.items()):
        top_pm[pname] = {
            "direction": dport.direction,
            "range": _bus_range_str(dport.msb, dport.lsb),
        }
    if top_pm:
        module_ports[ctx.top_module] = top_pm

    for mod_name, dir_map in sorted(ctx.module_port_dirs.items()):
        pm = module_ports.setdefault(mod_name, {})
        range_map = info.module_port_ranges.get(mod_name, {})
        for pname, pdir in sorted(dir_map.items()):
            rng = range_map.get(pname)
            rstr = _bus_range_str(rng[0], rng[1]) if rng is not None else "scalar"
            pm.setdefault(pname, {"direction": pdir, "range": rstr})

    net_connections: Dict[str, List[str]] = {}
    for net_name, pins in sorted(ctx.net_pins.items()):
        if not pins:
            continue
        pin_set = set(pins)
        if net_name in ctx.ports:
            pin_set.add(net_name)
        net_connections[net_name] = sorted(pin_set)

    unsupported = _scan_unsupported_sv_constructs(fileset)
    return ElaborationSummary(
        source="internal",
        top_module=ctx.top_module,
        tool_version=APP_VERSION,
        modules=sorted(set(info.modules_seen)),
        instances=instances,
        module_ports=module_ports,
        net_connections=net_connections,
        generated_instances=sorted(info.generated_instances),
        unsupported_constructs=unsupported,
    )


# ── Optional external tool discovery ─────────────────────────────────────────

def discover_sv_tool(
    tool: str = "auto",
    tool_bin: str = "",
) -> Tuple[str, Optional[str]]:
    """Locate requested external SystemVerilog frontend without requiring installation.

    Returns ``(resolved_tool_name, binary_path_or_none)``.
    """
    req = str(tool or "auto").strip().lower()
    if req not in VALID_CROSSCHECK_TOOLS:
        raise RtlFilesetError(
            f"[IOB-XCHK-TOOL] unsupported external RTL tool '{tool}' "
            f"(expected one of {', '.join(VALID_CROSSCHECK_TOOLS)})"
        )

    if tool_bin:
        cand = Path(tool_bin)
        if cand.is_file():
            resolved_name = "verilator" if ("verilator" in cand.name.lower() and req == "auto") else (
                "surelog" if req == "auto" else req
            )
            return resolved_name, str(cand)
        which_custom = shutil.which(tool_bin)
        if which_custom:
            resolved_name = "verilator" if ("verilator" in tool_bin.lower() and req == "auto") else (
                "surelog" if req == "auto" else req
            )
            return resolved_name, which_custom
        return (req if req != "auto" else "surelog"), None

    candidates: List[Tuple[str, Optional[str]]] = []
    if req in ("auto", "surelog"):
        env_sl = os.environ.get("RTA_SURELOG_BIN", "").strip()
        sl_bin = env_sl if (env_sl and Path(env_sl).is_file()) else shutil.which("surelog")
        candidates.append(("surelog", sl_bin))
    if req in ("auto", "verilator"):
        env_vl = os.environ.get("RTA_VERILATOR_BIN", "").strip()
        vl_bin = env_vl if (env_vl and Path(env_vl).is_file()) else shutil.which("verilator")
        candidates.append(("verilator", vl_bin))

    for name, path in candidates:
        if path:
            return name, path
    fallback_name = candidates[0][0] if candidates else "surelog"
    return fallback_name, None


def _probe_tool_version(bin_path: str) -> str:
    try:
        proc = subprocess.run(
            [bin_path, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        for line in out.splitlines():
            line_s = line.strip()
            if line_s:
                return line_s[:120]
    except Exception:
        pass
    return ""


# ── External output parsers (JSON, Verilator XML, Surelog/UHDM text) ─────────

def _parse_json_ast(data: Dict[str, Any], top_module: str, source_name: str, tool_ver: str) -> ElaborationSummary:
    """Parse normalized JSON AST summary emitted by an external frontend wrapper or tool."""
    modules = sorted({str(m) for m in (data.get("modules") or []) if m})
    instances = {
        str(k): str(v) for k, v in (data.get("instances") or {}).items() if k and v
    }
    raw_mp = data.get("module_ports") or {}
    module_ports: Dict[str, Dict[str, Dict[str, str]]] = {}
    for mod, pm in raw_mp.items():
        if not isinstance(pm, dict):
            continue
        module_ports[str(mod)] = {
            str(pname): {
                "direction": str((spec or {}).get("direction", "unknown")).lower(),
                "range": str((spec or {}).get("range", "scalar") or "scalar"),
            }
            for pname, spec in pm.items()
        }
    net_connections = {
        str(net): sorted(str(p) for p in pins)
        for net, pins in (data.get("net_connections") or {}).items()
        if isinstance(pins, list)
    }
    gen_insts = sorted({str(g) for g in (data.get("generated_instances") or []) if g})
    unsup = [dict(u) for u in (data.get("unsupported_constructs") or []) if isinstance(u, dict)]
    return ElaborationSummary(
        source=source_name,
        top_module=str(data.get("top_module") or top_module),
        tool_version=str(data.get("tool_version") or tool_ver),
        modules=modules,
        instances=instances,
        module_ports=module_ports,
        net_connections=net_connections,
        generated_instances=gen_insts,
        unsupported_constructs=unsup,
    )


def _normalize_verilator_inst_name(name: str) -> str:
    """Normalize Verilator __BRA__N__KET__ generate array indices to [N]."""
    return re.sub(r"__BRA__(\d+)__KET__", r"[\1]", name)


def _parse_verilator_xml(xml_text: str, top_module: str, tool_ver: str) -> ElaborationSummary:
    """Parse Verilator ``--xml-only`` AST output into ``ElaborationSummary``."""
    root = ET.fromstring(xml_text)

    # Map dtype_id -> bit range string
    dtype_ranges: Dict[str, str] = {}
    for dt in root.findall(".//typetable/*"):
        did = dt.attrib.get("id", "")
        if not did:
            continue
        rng_el = dt.find("range")
        if rng_el is not None:
            left = rng_el.attrib.get("left")
            right = rng_el.attrib.get("right")
            if left is not None and right is not None:
                dtype_ranges[did] = f"[{left}:{right}]"
                continue
        left = dt.attrib.get("left")
        right = dt.attrib.get("right")
        if left is not None and right is not None:
            dtype_ranges[did] = f"[{left}:{right}]"
        else:
            dtype_ranges[did] = "scalar"

    modules: Set[str] = set()
    module_ports: Dict[str, Dict[str, Dict[str, str]]] = {}
    module_cells: Dict[str, List[Tuple[str, str, List[Tuple[str, str]]]]] = {}
    # module -> [(inst_name, submodname, [(port_name, net_name)])]
    actual_top = top_module

    for mod_el in root.findall(".//netlist/module"):
        mname = mod_el.attrib.get("origName") or mod_el.attrib.get("name") or ""
        if not mname:
            continue
        modules.add(mname)
        if mod_el.attrib.get("topModule") == "1":
            actual_top = mname

        pm = module_ports.setdefault(mname, {})
        for var_el in mod_el.findall("./var"):
            vdir = (var_el.attrib.get("dir") or "").lower()
            if vdir in ("input", "output", "inout"):
                vname = var_el.attrib.get("name") or ""
                if vname:
                    did = var_el.attrib.get("dtype_id", "")
                    pm[vname] = {
                        "direction": vdir,
                        "range": dtype_ranges.get(did, "scalar"),
                    }

        cells: List[Tuple[str, str, List[Tuple[str, str]]]] = []
        for inst_el in mod_el.findall("./instance"):
            cname = _normalize_verilator_inst_name(inst_el.attrib.get("origName") or inst_el.attrib.get("name") or "")
            submod = inst_el.attrib.get("submodname") or inst_el.attrib.get("defName") or ""
            pins: List[Tuple[str, str]] = []
            for pin_el in inst_el.findall("./pin"):
                pport = pin_el.attrib.get("port") or ""
                vref = pin_el.find(".//varref")
                net_nm = vref.attrib.get("name", "") if vref is not None else (pin_el.attrib.get("net") or "")
                if pport and net_nm:
                    pins.append((pport, net_nm))
            if cname and submod:
                cells.append((cname, submod, pins))
        if cells:
            module_cells[mname] = cells

    # Walk hierarchy starting from actual_top
    instances: Dict[str, str] = {}
    net_connections: Dict[str, Set[str]] = {}
    gen_instances: List[str] = []

    def _walk(mod: str, prefix: str, depth: int = 0) -> None:
        if depth > 24:
            return
        for cname, submod, pins in module_cells.get(mod, []):
            full_path = f"{prefix}/{cname}" if prefix else cname
            instances[full_path] = submod
            if "[" in full_path or "gen" in cname.lower() or full_path.count("/") > 0:
                if "[" in cname or re.search(r"\bgen[_a-z0-9]*\b", cname, re.I):
                    gen_instances.append(full_path)
            for pport, net_nm in pins:
                net_key = f"{prefix}/{net_nm}" if prefix else net_nm
                net_connections.setdefault(net_key, set()).add(f"{full_path}/{pport}")
            _walk(submod, full_path, depth + 1)

    _walk(actual_top, "")
    # Include top-level port net connections when connected inside top module
    for pname in module_ports.get(actual_top, {}):
        if pname in net_connections:
            net_connections[pname].add(pname)

    return ElaborationSummary(
        source="verilator",
        top_module=actual_top,
        tool_version=tool_ver,
        modules=sorted(modules),
        instances=dict(sorted(instances.items())),
        module_ports=module_ports,
        net_connections={k: sorted(v) for k, v in sorted(net_connections.items())},
        generated_instances=sorted(set(gen_instances)),
    )


def _extract_diag_lines(text: str, default_file: str = "") -> List[Dict[str, str]]:
    """Extract parser warnings / unsupported construct diagnostics from external tool output."""
    diags: List[Dict[str, str]] = []
    rx = re.compile(
        r"^(?P<sev>%Error|%Warning(?:-[A-Z0-9_]+)?|\[?(?:FATAL|ERROR|WRN|WARNING|UNSUPPORTED)[^\]]*\]?)[:\s]+(?P<rest>.+)$"
    )
    loc_rx = re.compile(r"([A-Za-z0-9_./\\-]+\.(?:sv|v|svh|vh)):(\d+)(?::\d+)?:\s*(.+)$")
    seen: Set[Tuple[str, str, str]] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = rx.match(line)
        loc = loc_rx.search(line)
        if not m and not (loc and ("unsupported" in line.lower() or "syntax" in line.lower() or "error" in line.lower())):
            continue
        file_p = loc.group(1) if loc else default_file
        line_no = loc.group(2) if loc else ""
        msg = loc.group(3) if loc else (m.group("rest") if m else line)
        tag = m.group("sev") if m else "DIAG"
        key = (tag, file_p, msg[:120])
        if key in seen:
            continue
        seen.add(key)
        diags.append({
            "construct": tag.strip("%[]"),
            "file": file_p,
            "line": line_no,
            "detail": msg[:240],
        })
    return diags


def _parse_verilator_version(version_text: str) -> Optional[Tuple[int, int]]:
    """Parse major.minor tuple from ``verilator --version`` output (e.g. ``5.046`` -> ``(5, 46)``)."""
    if not version_text:
        return None
    m = re.search(r"\bVerilator\s+(\d+)\.(\d+)\b", version_text, re.I)
    if not m:
        m = re.search(r"\b(\d+)\.(\d+)\b", version_text)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def _select_verilator_mode(version_text: str) -> Tuple[str, str, Optional[str]]:
    """Choose ``json-only`` (>=5.046) or ``xml-only`` (4.000..5.045) for Verilator.

    Returns ``(mode, parsed_ver_str, unsupported_error_or_none)``.
    """
    ver = _parse_verilator_version(version_text)
    if ver is None:
        return (
            "unsupported_version",
            "unknown",
            f"[IOB-XCHK-UNSUP-VER] could not determine Verilator version from --version output {version_text!r} "
            f"— install Verilator >= 4.0 (legacy --xml-only) or >= 5.046 (modern --json-only).",
        )
    ver_str = f"{ver[0]}.{ver[1]:03d}" if ver[0] >= 5 else f"{ver[0]}.{ver[1]}"
    if ver < (4, 0):
        return (
            "unsupported_version",
            ver_str,
            f"[IOB-XCHK-UNSUP-VER] Verilator {ver_str} is unsupported (missing structured AST flags); "
            f"upgrade to Verilator 4.x..5.045 (--xml-only) or >= 5.046 (--json-only).",
        )
    if ver >= (5, 46):
        return "verilator --json-only", ver_str, None
    return "verilator --xml-only", ver_str, None


def _parse_verilator_dtype_range(spec: Dict[str, Any]) -> str:
    """Extract '[msb:lsb]' or 'scalar' from a Verilator JSON dtype node or string."""
    if not isinstance(spec, dict):
        return "scalar"
    left = spec.get("left")
    right = spec.get("right")
    if left is not None and right is not None:
        return f"[{left}:{right}]"
    rng = spec.get("range")
    if isinstance(rng, str) and rng.strip():
        return rng.strip()
    dname = str(spec.get("name") or spec.get("dtypeName") or "")
    m = re.search(r"\[\s*(-?\d+\s*:\s*-?\d+)\s*\]", dname)
    if m:
        return f"[{m.group(1).replace(' ', '')}]"
    return "scalar"


def _loads_verilator_json(text: str) -> Any:
    """Parse Verilator AST JSON, tolerating unescaped Windows path separators.

    Verilator on Windows can emit ``C:\\work\\top.sv`` inside JSON strings with
    some backslashes unescaped, which is invalid JSON. Walk the text once,
    keeping valid escape pairs intact and doubling only the invalid ones, then
    retry the parse.
    """
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    out = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            nxt = text[i + 1]
            if nxt in '"\\/bfnrt' or (
                    nxt == "u" and re.fullmatch(r"[0-9a-fA-F]{4}", text[i + 2:i + 6] or "")):
                out.append(text[i:i + 2])
                i += 2
                continue
            out.append("\\\\")
            i += 1
            continue
        out.append(ch)
        i += 1
    return json.loads("".join(out))


def _parse_verilator_json_tree(
    tree_data: Dict[str, Any],
    meta_data: Optional[Dict[str, Any]],
    top_module: str,
    tool_ver: str,
) -> ElaborationSummary:
    """Parse modern Verilator ``--json-only`` (``.tree.json`` + ``.meta.json``) into ``ElaborationSummary``."""
    dtype_ranges: Dict[str, str] = {}
    meta = meta_data if isinstance(meta_data, dict) else {}
    raw_meta_types = meta.get("types") or meta.get("pointers") or {}
    if isinstance(raw_meta_types, dict):
        for tid, spec in raw_meta_types.items():
            if isinstance(spec, dict):
                dtype_ranges[str(tid)] = _parse_verilator_dtype_range(spec)

    for tbl_key in ("typeTablep", "typesp", "typetable"):
        tbl = tree_data.get(tbl_key)
        nodes = tbl.get("typesp", []) if isinstance(tbl, dict) else (tbl if isinstance(tbl, list) else [])
        for dt in nodes:
            if isinstance(dt, dict):
                did = str(dt.get("addr") or dt.get("id") or "")
                if did:
                    dtype_ranges[did] = _parse_verilator_dtype_range(dt)

    modules: Set[str] = set()
    module_ports: Dict[str, Dict[str, Dict[str, str]]] = {}
    module_cells: Dict[str, List[Tuple[str, str, List[Tuple[str, str]]]]] = {}
    actual_top = top_module

    raw_mods = tree_data.get("modulesp") or tree_data.get("modules") or []
    if not raw_mods and tree_data.get("type") == "MODULE":
        raw_mods = [tree_data]

    def _collect_vars_and_cells(
        nodes: Any,
        pm: Dict[str, Dict[str, str]],
        cells: List[Tuple[str, str, List[Tuple[str, str]]]],
    ) -> None:
        if not isinstance(nodes, list):
            return
        for node in nodes:
            if not isinstance(node, dict):
                continue
            ntype = str(node.get("type") or "").upper()
            if ntype == "VAR":
                vdir = str(node.get("dir") or node.get("direction") or "").lower()
                if vdir in ("input", "output", "inout"):
                    vname = str(node.get("origName") or node.get("name") or "")
                    if vname:
                        did = str(node.get("dtypep") or node.get("dtype_id") or "")
                        rng = dtype_ranges.get(did) or _parse_verilator_dtype_range(node)
                        pm[vname] = {"direction": vdir, "range": rng}
            elif ntype == "CELL":
                cname = _normalize_verilator_inst_name(
                    str(node.get("origName") or node.get("name") or "")
                )
                submod = str(
                    node.get("submodName")
                    or node.get("submodname")
                    or node.get("defName")
                    or ""
                )
                pins: List[Tuple[str, str]] = []
                for pin in (node.get("pinsp") or node.get("pins") or []):
                    if not isinstance(pin, dict):
                        continue
                    pport = str(pin.get("origName") or pin.get("port") or pin.get("name") or "")
                    net_nm = str(pin.get("net") or "")
                    if not net_nm:
                        expr = pin.get("exprp")
                        if isinstance(expr, dict):
                            net_nm = str(expr.get("origName") or expr.get("name") or "")
                        elif isinstance(expr, list) and expr and isinstance(expr[0], dict):
                            net_nm = str(expr[0].get("origName") or expr[0].get("name") or "")
                    if pport and net_nm:
                        pins.append((pport, net_nm))
                if cname and submod:
                    cells.append((cname, submod, pins))
            # Recurse into child statement/item lists if present
            for child_k in ("stmtsp", "stmtsSp", "blocksp"):
                if child_k in node:
                    _collect_vars_and_cells(node[child_k], pm, cells)

    for mod_el in raw_mods:
        if not isinstance(mod_el, dict):
            continue
        mname = str(mod_el.get("origName") or mod_el.get("name") or "")
        if not mname:
            continue
        modules.add(mname)
        if mod_el.get("topModule") in (1, True, "1") or mod_el.get("isTop") is True or mod_el.get("level") == 1:
            actual_top = mname
        pm = module_ports.setdefault(mname, {})
        cells: List[Tuple[str, str, List[Tuple[str, str]]]] = []
        for list_k in ("stmtsp", "stmtsSp", "vars", "cells"):
            if list_k in mod_el:
                _collect_vars_and_cells(mod_el[list_k], pm, cells)
        if cells:
            module_cells[mname] = cells

    instances: Dict[str, str] = {}
    net_connections: Dict[str, Set[str]] = {}
    gen_instances: List[str] = []

    def _walk(mod: str, prefix: str, depth: int = 0) -> None:
        if depth > 24:
            return
        for cname, submod, pins in module_cells.get(mod, []):
            full_path = f"{prefix}/{cname}" if prefix else cname
            instances[full_path] = submod
            if "[" in cname or re.search(r"\bgen[_a-z0-9]*\b", cname, re.I):
                gen_instances.append(full_path)
            for pport, net_nm in pins:
                net_key = f"{prefix}/{net_nm}" if prefix else net_nm
                net_connections.setdefault(net_key, set()).add(f"{full_path}/{pport}")
            _walk(submod, full_path, depth + 1)

    _walk(actual_top, "")
    for pname in module_ports.get(actual_top, {}):
        if pname in net_connections:
            net_connections[pname].add(pname)

    return ElaborationSummary(
        source="verilator",
        top_module=actual_top,
        tool_version=tool_ver,
        modules=sorted(modules),
        instances=dict(sorted(instances.items())),
        module_ports=module_ports,
        net_connections={k: sorted(v) for k, v in sorted(net_connections.items())},
        generated_instances=sorted(set(gen_instances)),
    )


def _run_external_tool(
    tool_name: str,
    bin_path: str,
    fileset: RtlFileset,
) -> Tuple[Optional[ElaborationSummary], List[Dict[str, str]], Dict[str, Any], str]:
    """Execute Surelog or Verilator on ``fileset`` and parse its structural output."""
    tool_ver = _probe_tool_version(bin_path)
    diags: List[Dict[str, str]] = []
    meta_info: Dict[str, Any] = {
        "tool_name": tool_name,
        "tool_version": tool_ver,
        "parsed_version": "",
        "invocation_mode": "",
        "output_files": [],
        "parser_limitations": [],
    }

    with tempfile.TemporaryDirectory(prefix=f"rta_{tool_name}_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        json_out = tmp_path / f"{tool_name}_ast.json"
        xml_out = tmp_path / "verilator.xml"

        if tool_name == "verilator":
            v_mode, parsed_ver, ver_err = _select_verilator_mode(tool_ver)
            meta_info["parsed_version"] = parsed_ver
            meta_info["invocation_mode"] = v_mode
            if ver_err:
                meta_info["parser_limitations"].append(ver_err)
                return None, diags, meta_info, ver_err

            if v_mode == "verilator --json-only":
                cmd: List[str] = [
                    bin_path,
                    "--json-only",
                    "--bbox-unsup",
                    "-Wno-fatal",
                    "--top-module",
                    fileset.top_module,
                    "--Mdir",
                    str(tmp_path),
                ]
                meta_info["parser_limitations"].append(
                    "Modern Verilator (>=5.046) uses --json-only (.tree.json + .meta.json); --xml-only is disabled"
                )
            else:
                cmd = [
                    bin_path,
                    "--xml-only",
                    "--bbox-unsup",
                    "-Wno-fatal",
                    "--top-module",
                    fileset.top_module,
                    "--xml-output",
                    str(xml_out),
                ]
                meta_info["parser_limitations"].append(
                    "Legacy Verilator (<5.046) uses --xml-only XML AST output"
                )
            for inc in fileset.include_dirs:
                cmd.append(f"-I{inc}")
            for k, v in sorted(fileset.macros.items()):
                cmd.append(f"-D{k}={v}" if v != "" else f"-D{k}")
            for k, v in sorted(fileset.parameters.items()):
                cmd.append(f"-G{k}={v}")
            cmd.extend(str(p) for p in fileset.source_files)
        else:
            meta_info["invocation_mode"] = "surelog -parse -d uhdm"
            # Surelog invocation
            cmd = [
                bin_path,
                "-parse",
                "-nopython",
                "-nobuiltin",
                "-d",
                "uhdm",
                "-top",
                fileset.top_module,
                "-o",
                str(tmp_path),
            ]
            for inc in fileset.include_dirs:
                cmd.append(f"+incdir+{inc}")
            if fileset.macros:
                defs = "+".join(
                    f"{k}={v}" if v != "" else k for k, v in sorted(fileset.macros.items())
                )
                cmd.append(f"+define+{defs}")
            for k, v in sorted(fileset.parameters.items()):
                cmd.append(f"-P{k}={v}")
            cmd.extend(str(p) for p in fileset.source_files)

        env = {**os.environ, "RTA_AST_JSON_OUT": str(json_out), "RTA_TOP_MODULE": fileset.top_module}
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(fileset.root_dir),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return None, diags, meta_info, f"failed to execute {tool_name} ({bin_path}): {exc}"

        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        diags.extend(_extract_diag_lines(combined))

        # 1. Normalized JSON AST (if emitted by wrapper / Surelog-UHDM helper / Verilator shim)
        for candidate_json in (json_out, tmp_path / "slpp_all" / "rta_ast.json"):
            if candidate_json.is_file():
                meta_info["output_files"].append(candidate_json.name)
                try:
                    data = json.loads(candidate_json.read_text(encoding="utf-8-sig"))
                    if isinstance(data, dict):
                        summary = _parse_json_ast(data, fileset.top_module, tool_name, tool_ver)
                        summary.unsupported_constructs.extend(diags)
                        return summary, diags, meta_info, ""
                except (OSError, json.JSONDecodeError) as exc:
                    return None, diags, meta_info, f"malformed JSON AST from {tool_name}: {exc}"

        # 2. Modern Verilator --json-only (.tree.json + .meta.json)
        tree_files = sorted(tmp_path.glob("*.tree.json"))
        meta_files = sorted(tmp_path.glob("*.meta.json"))
        if tree_files:
            meta_info["output_files"].extend([p.name for p in tree_files] + [p.name for p in meta_files])
            try:
                tree_data = _loads_verilator_json(tree_files[0].read_text(encoding="utf-8-sig"))
                meta_data = _loads_verilator_json(meta_files[0].read_text(encoding="utf-8-sig")) if meta_files else None
                summary = _parse_verilator_json_tree(
                    tree_data, meta_data, fileset.top_module, tool_ver
                )
                summary.unsupported_constructs.extend(diags)
                return summary, diags, meta_info, ""
            except (OSError, json.JSONDecodeError) as exc:
                return None, diags, meta_info, f"malformed Verilator .tree.json AST: {exc}"

        # 3. Legacy Verilator --xml-only output
        if xml_out.is_file():
            meta_info["output_files"].append(xml_out.name)
            try:
                summary = _parse_verilator_xml(
                    xml_out.read_text(encoding="utf-8", errors="replace"),
                    fileset.top_module,
                    tool_ver,
                )
                summary.unsupported_constructs.extend(diags)
                return summary, diags, meta_info, ""
            except ET.ParseError as exc:
                return None, diags, meta_info, f"malformed XML AST from verilator: {exc}"

        # 4. Surelog UHDM output via uhdm-dump if available
        uhdm_file = tmp_path / "slpp_all" / "surelog.uhdm"
        if uhdm_file.is_file():
            meta_info["output_files"].append("slpp_all/surelog.uhdm")
            uhdm_dump = shutil.which("uhdm-dump")
            if uhdm_dump:
                try:
                    dp = subprocess.run(
                        [uhdm_dump, str(uhdm_file)],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=60,
                    )
                    summary = _parse_uhdm_dump_text(dp.stdout or "", fileset.top_module, tool_ver)
                    summary.unsupported_constructs.extend(diags)
                    return summary, diags, meta_info, ""
                except Exception as exc:
                    diags.append({"construct": "uhdm-dump", "file": str(uhdm_file), "line": "", "detail": str(exc)})

        if proc.returncode != 0:
            return None, diags, meta_info, (
                f"{tool_name} exited with code {proc.returncode} and produced no readable AST output"
            )
        return None, diags, meta_info, (
            f"{tool_name} finished without generating XML/JSON/UHDM AST output; verify {tool_name} installation or uhdm-dump on PATH"
        )


def _parse_uhdm_dump_text(text: str, top_module: str, tool_ver: str) -> ElaborationSummary:
    """Lightweight parser for ``uhdm-dump`` textual tree output."""
    modules: Set[str] = set()
    instances: Dict[str, str] = {}
    gen_insts: List[str] = []
    cur_def = ""
    cur_full = ""
    for raw in text.splitlines():
        line = raw.strip()
        m_def = re.search(r"vpiDefName:(\S+)", line)
        if m_def:
            cur_def = m_def.group(1)
            modules.add(cur_def.split("::")[-1])
        m_full = re.search(r"vpiFullName:(\S+)", line)
        if m_full:
            cur_full = m_full.group(1)
            if "." in cur_full and cur_def:
                rel = cur_full.split(".", 1)[1].replace(".", "/")
                mod_clean = cur_def.split("::")[-1]
                instances[rel] = mod_clean
                if "[" in rel:
                    gen_insts.append(rel)
    return ElaborationSummary(
        source="surelog",
        top_module=top_module,
        tool_version=tool_ver,
        modules=sorted(modules),
        instances=dict(sorted(instances.items())),
        generated_instances=sorted(set(gen_insts)),
    )


# ── Diff & classification engine ─────────────────────────────────────────────

def _norm_inst_key(path: str) -> str:
    return re.sub(r"\s+", "", path).replace(".", "/")


def _compare_elaborations(
    internal: ElaborationSummary,
    external: ElaborationSummary,
    fileset: RtlFileset,
) -> Tuple[List[CrossCheckDifference], float]:
    """Compare internal vs external elaboration and return categorized differences + match rate."""
    diffs: List[CrossCheckDifference] = []
    checks_total = 0
    checks_matched = 0
    fhint = str(fileset.manifest_path)

    # 1. Module count & missing/extra modules
    int_mods = set(internal.modules)
    ext_mods = set(external.modules)
    all_mods = sorted(int_mods | ext_mods)
    ext_used_mods = set(external.instances.values()) | {external.top_module}
    int_used_mods = set(internal.instances.values()) | {internal.top_module}

    if len(int_mods) != len(ext_mods):
        diffs.append(CrossCheckDifference(
            severity="WARNING",
            category="module_count",
            object_id="module_count",
            internal_value=str(len(int_mods)),
            external_value=str(len(ext_mods)),
            file=fhint,
            module=internal.top_module,
            message=(
                f"Module count differs: internal elaborated {len(int_mods)} module(s), "
                f"{external.source} reported {len(ext_mods)} module(s)"
            ),
            recommended_action="Inspect missing or unreferenced SystemVerilog modules in fileset.",
        ))

    for mod in all_mods:
        checks_total += 1
        in_int = mod in int_mods
        in_ext = mod in ext_mods
        if in_int and in_ext:
            checks_matched += 1
        elif in_ext and not in_int:
            sev = "CRITICAL" if mod in ext_used_mods else "WARNING"
            diffs.append(CrossCheckDifference(
                severity=sev,
                category="module_count",
                object_id=mod,
                internal_value="MISSING",
                external_value=mod,
                file=fhint,
                module=mod,
                message=f"Module '{mod}' elaborated by {external.source} was not found internally.",
                recommended_action=f"Verify '{mod}' declaration syntax and include files in '{fhint}'.",
            ))
        else:
            sev = "CRITICAL" if mod in int_used_mods else "WARNING"
            diffs.append(CrossCheckDifference(
                severity=sev,
                category="module_count",
                object_id=mod,
                internal_value=mod,
                external_value="MISSING",
                file=fhint,
                module=mod,
                message=f"Module '{mod}' found internally was not reported by {external.source}.",
                recommended_action=f"Check whether '{mod}' is unreferenced or trimmed by {external.source}.",
            ))

    # 2. Instance hierarchy & generated instance names
    int_inst_norm = {_norm_inst_key(k): v for k, v in internal.instances.items()}
    ext_inst_norm = {_norm_inst_key(k): v for k, v in external.instances.items()}
    for ipath in sorted(set(int_inst_norm) | set(ext_inst_norm)):
        checks_total += 1
        iv = int_inst_norm.get(ipath)
        ev = ext_inst_norm.get(ipath)
        if iv == ev:
            checks_matched += 1
            continue
        is_gen = "[" in ipath or "gen" in ipath.lower()
        cat = "generated_instance" if is_gen else "instance_hierarchy"
        diffs.append(CrossCheckDifference(
            severity="WARNING",
            category=cat,
            object_id=ipath,
            internal_value=iv or "MISSING",
            external_value=ev or "MISSING",
            file=fhint,
            module=ev or iv or "",
            instance=ipath,
            message=(
                f"Instance hierarchy mismatch at '{ipath}': "
                f"internal={iv or 'MISSING'} vs {external.source}={ev or 'MISSING'}"
            ),
            recommended_action=(
                f"Check generate block unrolling / parameter evaluation or unknown instance '{ipath}'."
            ),
        ))

    # Generated instance naming list comparison
    int_gens = set(internal.generated_instances)
    ext_gens = set(external.generated_instances)
    for g in sorted((int_gens ^ ext_gens) - (set(int_inst_norm) ^ set(ext_inst_norm))):
        diffs.append(CrossCheckDifference(
            severity="WARNING",
            category="generated_instance",
            object_id=g,
            internal_value=g if g in int_gens else "NOT_TAGGED",
            external_value=g if g in ext_gens else "NOT_TAGGED",
            file=fhint,
            instance=g,
            message=f"Generated instance name difference for '{g}'.",
            recommended_action="Verify generate loop/if label conventions.",
        ))

    # 3. Port directions (CRITICAL) and bus ranges (WARNING)
    shared_mods = sorted(int_mods & ext_mods)
    for mod in shared_mods:
        ip_map = internal.module_ports.get(mod, {})
        ep_map = external.module_ports.get(mod, {})
        if not ep_map:
            continue
        for pname in sorted(set(ip_map) | set(ep_map)):
            checks_total += 1
            ispec = ip_map.get(pname)
            espec = ep_map.get(pname)
            if ispec is None or espec is None:
                diffs.append(CrossCheckDifference(
                    severity="CRITICAL",
                    category="port_direction",
                    object_id=f"{mod}.{pname}",
                    internal_value=(ispec or {}).get("direction", "MISSING"),
                    external_value=(espec or {}).get("direction", "MISSING"),
                    file=fhint,
                    module=mod,
                    port=pname,
                    message=(
                        f"Port endpoint mismatch on {mod}.{pname}: "
                        f"internal={'present' if ispec else 'MISSING'}, "
                        f"{external.source}={'present' if espec else 'MISSING'}"
                    ),
                    recommended_action=f"Check preprocessor/macro/port declaration for '{mod}.{pname}'.",
                ))
                continue

            idir = ispec.get("direction", "")
            edir = espec.get("direction", "")
            irng = ispec.get("range", "scalar")
            erng = espec.get("range", "scalar")
            port_ok = True
            if idir != edir and edir != "unknown":
                port_ok = False
                diffs.append(CrossCheckDifference(
                    severity="CRITICAL",
                    category="port_direction",
                    object_id=f"{mod}.{pname}",
                    internal_value=idir,
                    external_value=edir,
                    file=fhint,
                    module=mod,
                    port=pname,
                    message=f"Port direction mismatch on {mod}.{pname}: internal='{idir}' vs {external.source}='{edir}'",
                    recommended_action=f"Fix port direction parsing or macro handling for '{mod}.{pname}'.",
                ))
            if irng != erng:
                port_ok = False
                diffs.append(CrossCheckDifference(
                    severity="WARNING",
                    category="bus_range",
                    object_id=f"{mod}.{pname}",
                    internal_value=irng,
                    external_value=erng,
                    file=fhint,
                    module=mod,
                    port=pname,
                    message=f"Bus range mismatch on {mod}.{pname}: internal='{irng}' vs {external.source}='{erng}'",
                    recommended_action=f"Check parameter/localparam width evaluation for '{mod}.{pname}'.",
                ))
            if port_ok:
                checks_matched += 1

    # 4. Net connectivity (CRITICAL) — compare shared top-level/hierarchical nets when external reports them
    if external.net_connections:
        for net_name in sorted(set(internal.net_connections) | set(external.net_connections)):
            checks_total += 1
            ipins = set(internal.net_connections.get(net_name, []))
            epins = set(external.net_connections.get(net_name, []))
            if ipins == epins:
                checks_matched += 1
                continue
            # Only flag CRITICAL when external has explicit pin list mismatch on top/shared nets
            if epins or any("/" not in p or p.split("/")[0] in external.instances for p in ipins):
                diffs.append(CrossCheckDifference(
                    severity="CRITICAL",
                    category="net_connectivity",
                    object_id=net_name,
                    internal_value=", ".join(sorted(ipins)) or "NONE",
                    external_value=", ".join(sorted(epins)) or "NONE",
                    file=fhint,
                    module=internal.top_module,
                    message=(
                        f"Net connectivity mismatch on '{net_name}': "
                        f"internal={sorted(ipins)} vs {external.source}={sorted(epins)}"
                    ),
                    recommended_action=f"Verify port map expressions and bit-slice bindings on net '{net_name}'.",
                ))
            else:
                checks_matched += 1

    # 5. Unsupported constructs / parser limitations (INFO)
    all_unsup: Dict[Tuple[str, str, str], Dict[str, str]] = {}
    for item in internal.unsupported_constructs + external.unsupported_constructs:
        key = (item.get("construct", ""), item.get("file", ""), item.get("detail", ""))
        all_unsup.setdefault(key, item)
    for _, item in sorted(all_unsup.items()):
        diffs.append(CrossCheckDifference(
            severity="INFO",
            category="unsupported_construct",
            object_id=f"{item.get('construct', '')}@{item.get('file', '')}",
            internal_value=item.get("construct", ""),
            external_value="LIMITATION",
            file=item.get("file", ""),
            message=f"[{item.get('construct', '')}] {item.get('detail', '')} (line {item.get('line', '?')})",
            recommended_action="Verify elaborated connectivity on affected SV interfaces/constructs.",
        ))

    match_rate = round((checks_matched / checks_total) * 100.0, 2) if checks_total > 0 else 100.0
    return diffs, match_rate


# ── Public entrypoint ────────────────────────────────────────────────────────

def cross_check_rtl(
    fileset: RtlFileset,
    *,
    tool: str = "auto",
    tool_bin: str = "",
) -> CrossCheckReport:
    """Cross-check internal RTL elaboration against an optional external SV frontend."""
    internal_summary = _build_internal_summary(fileset)
    internal_dict = internal_summary.to_dict()
    fhint = str(fileset.manifest_path)

    resolved_tool, bin_path = discover_sv_tool(tool=tool, tool_bin=tool_bin)
    if not bin_path:
        unavail_msg = (
            f"[IOB-XCHK-UNAVAIL] external SystemVerilog frontend '{resolved_tool}' is not available on PATH "
            f"(internal elaboration succeeded for top '{fileset.top_module}': "
            f"{internal_dict['module_count']} modules, {internal_dict['instance_count']} instances)."
        )
        rec_action = (
            f"Install {resolved_tool} (or set RTA_{resolved_tool.upper()}_BIN / pass --tool verilator), "
            f"then re-run: rta budget cross-check-rtl --rtl-fileset {fhint} --tool {resolved_tool}"
        )
        info_diffs = [
            CrossCheckDifference(
                severity="INFO",
                category="unsupported_construct",
                object_id=f"{u.get('construct', '')}@{u.get('file', '')}",
                internal_value=u.get("construct", ""),
                external_value="UNCHECKED",
                file=u.get("file", ""),
                message=f"[{u.get('construct', '')}] {u.get('detail', '')} (line {u.get('line', '?')})",
                recommended_action="Run external tool cross-check once Surelog or Verilator is installed.",
            )
            for u in internal_summary.unsupported_constructs
        ]
        unavail_limits = [
            f"{u.get('construct', '')}: {u.get('detail', '')} ({u.get('file', '')}:{u.get('line', '?')})"
            for u in internal_summary.unsupported_constructs
        ]
        unavail_limits.append(f"External frontend '{resolved_tool}' not installed; cross-check skipped.")
        vd_unavail = {
            "tool_name": resolved_tool,
            "tool_version": "",
            "parsed_version": "",
            "selected_invocation_mode": "unavailable",
            "output_files": [],
            "parser_limitations": list(unavail_limits),
        }
        return CrossCheckReport(
            status="UNAVAILABLE",
            tool_requested=tool,
            tool_used=resolved_tool,
            tool_available=False,
            tool_binary="",
            tool_version="",
            top_module=fileset.top_module,
            rtl_fileset_path=fhint,
            match_rate=None,
            internal_result=internal_dict,
            external_result={
                "available": False,
                "tool": resolved_tool,
                "reason": unavail_msg,
            },
            differences=info_diffs,
            unsupported_constructs=list(internal_summary.unsupported_constructs),
            recommended_action=rec_action,
            error_message=unavail_msg,
            invocation_mode="unavailable",
            output_files=[],
            parser_limitations=unavail_limits,
            version_detection=vd_unavail,
        )

    ext_summary, diags, meta_info, run_err = _run_external_tool(resolved_tool, bin_path, fileset)
    inv_mode = str(meta_info.get("invocation_mode", "") or "")
    out_files = list(meta_info.get("output_files", []) or [])
    base_limits = list(meta_info.get("parser_limitations", []) or [])
    if ext_summary is None:
        all_unsup = list(internal_summary.unsupported_constructs) + diags
        for u in all_unsup:
            txt = f"{u.get('construct', '')}: {u.get('detail', '')}"
            if txt not in base_limits:
                base_limits.append(txt)
        is_unsup_ver = inv_mode == "unsupported_version" or "[IOB-XCHK-UNSUP-VER]" in run_err
        rec_action = (
            f"Upgrade Verilator to 4.x..5.045 (--xml-only) or >= 5.046 (--json-only), or pass --tool surelog."
            if is_unsup_ver
            else f"Inspect {resolved_tool} diagnostics or fix include/macro flags in '{fhint}', then re-run cross-check-rtl."
        )
        vd_err = {
            "tool_name": resolved_tool,
            "tool_version": meta_info.get("tool_version", "") or "",
            "parsed_version": meta_info.get("parsed_version", "") or "",
            "selected_invocation_mode": inv_mode,
            "output_files": out_files,
            "parser_limitations": list(base_limits),
        }
        return CrossCheckReport(
            status="UNSUPPORTED" if is_unsup_ver else "FAIL",
            tool_requested=tool,
            tool_used=resolved_tool,
            tool_available=True,
            tool_binary=bin_path,
            tool_version=meta_info.get("tool_version", "") or _probe_tool_version(bin_path),
            top_module=fileset.top_module,
            rtl_fileset_path=fhint,
            match_rate=None if is_unsup_ver else 0.0,
            internal_result=internal_dict,
            external_result={"available": True, "tool": resolved_tool, "error": run_err, "diagnostics": diags},
            differences=[
                CrossCheckDifference(
                    severity="CRITICAL",
                    category="unsupported_construct",
                    object_id=fileset.top_module,
                    internal_value="ELABORATED",
                    external_value="UNSUPPORTED" if is_unsup_ver else "FAILED",
                    file=fhint,
                    module=fileset.top_module,
                    message=run_err,
                    recommended_action=rec_action,
                )
            ],
            unsupported_constructs=all_unsup,
            recommended_action=rec_action,
            error_message=run_err,
            invocation_mode=inv_mode,
            output_files=out_files,
            parser_limitations=base_limits,
            version_detection=vd_err,
        )

    diffs, match_rate = _compare_elaborations(internal_summary, ext_summary, fileset)
    crit = sum(1 for d in diffs if d.severity == "CRITICAL")
    warn = sum(1 for d in diffs if d.severity == "WARNING")
    status = "FAIL" if crit > 0 else ("WARN" if warn > 0 else "PASS")
    if crit > 0:
        rec = (
            f"Resolve {crit} CRITICAL endpoint/connectivity difference(s) between internal elaboration and {resolved_tool} before signoff."
        )
    elif warn > 0:
        rec = (
            f"Review {warn} WARNING hierarchy/naming/bus-range difference(s) against {resolved_tool}."
        )
    else:
        rec = f"Internal RTL elaboration matches {resolved_tool} cleanly ({match_rate}%)."

    combined_unsup = []
    seen_u: Set[Tuple[str, str, str]] = set()
    for u in internal_summary.unsupported_constructs + ext_summary.unsupported_constructs:
        uk = (u.get("construct", ""), u.get("file", ""), u.get("detail", ""))
        if uk not in seen_u:
            seen_u.add(uk)
            combined_unsup.append(u)
            lim_str = f"{u.get('construct', '')}: {u.get('detail', '')} ({u.get('file', '')}:{u.get('line', '?')})"
            if lim_str not in base_limits:
                base_limits.append(lim_str)

    vd_ok = {
        "tool_name": resolved_tool,
        "tool_version": ext_summary.tool_version,
        "parsed_version": meta_info.get("parsed_version", "") or "",
        "selected_invocation_mode": inv_mode,
        "output_files": out_files,
        "parser_limitations": list(base_limits),
    }

    return CrossCheckReport(
        status=status,
        tool_requested=tool,
        tool_used=resolved_tool,
        tool_available=True,
        tool_binary=bin_path,
        tool_version=ext_summary.tool_version,
        top_module=fileset.top_module,
        rtl_fileset_path=fhint,
        match_rate=match_rate,
        internal_result=internal_dict,
        external_result=ext_summary.to_dict(),
        differences=diffs,
        unsupported_constructs=combined_unsup,
        recommended_action=rec,
        invocation_mode=inv_mode,
        output_files=out_files,
        parser_limitations=base_limits,
        version_detection=vd_ok,
    )


# ── Formatting (text, JSON, offline HTML) ────────────────────────────────────

def render_crosscheck_html_section(report: CrossCheckReport | Dict[str, Any]) -> str:
    """Render the self-contained HTML section for RTL cross-check comparison."""
    d = report.to_dict() if isinstance(report, CrossCheckReport) else dict(report)
    st = str(d.get("status", "UNAVAILABLE"))
    pill_cls = {
        "PASS": "pill-pass",
        "WARN": "pill-waived",
        "FAIL": "pill-fail",
        "UNAVAILABLE": "pill-missing",
    }.get(st, "pill-missing")
    pill = f"<span class='pill {pill_cls}'>{html.escape(st)}</span>"

    ir = d.get("internal_result") or {}
    er = d.get("external_result") or {}
    mr = d.get("match_rate")
    mr_disp = f"{mr:.2f}%" if isinstance(mr, (int, float)) else "N/A (tool unavailable)"
    ext_summary = (
        f"{er.get('module_count', 0)} modules &middot; {er.get('instance_count', 0)} instances &middot; "
        f"{er.get('port_count', 0)} ports &middot; {er.get('net_count', 0)} nets"
        if d.get("tool_available") and "module_count" in er
        else html.escape(str(er.get("reason") or er.get("error") or "Unavailable"))
    )

    diffs = d.get("differences") or []
    diff_rows = "".join(
        f"<tr>"
        f"<td><strong>{html.escape(str(item.get('severity', '')))}</strong></td>"
        f"<td><code>{html.escape(str(item.get('category', '')))}</code></td>"
        f"<td><code>{html.escape(str(item.get('object_id', '')))}</code></td>"
        f"<td><code>{html.escape(str(item.get('internal_value', '')))}</code></td>"
        f"<td><code>{html.escape(str(item.get('external_value', '')))}</code></td>"
        f"<td>{html.escape(str(item.get('message', '')))}</td>"
        f"<td>{html.escape(str(item.get('recommended_action', '')))}</td>"
        f"</tr>"
        for item in diffs
    ) or "<tr><td colspan='7'>No differences detected.</td></tr>"

    unsup = d.get("unsupported_constructs") or []
    unsup_rows = "".join(
        f"<tr><td><code>{html.escape(str(u.get('construct', '')))}</code></td>"
        f"<td><code>{html.escape(str(u.get('file', '')))}</code></td>"
        f"<td>{html.escape(str(u.get('line', '')))}</td>"
        f"<td>{html.escape(str(u.get('detail', '')))}</td></tr>"
        for u in unsup[:100]
    ) or "<tr><td colspan='4'>None detected.</td></tr>"

    return (
        f"<div class='section'>"
        f"<div class='section-title'>External RTL Cross-Check ({html.escape(str(d.get('tool_used', '')))}) {pill}</div>"
        f"<p style='font-size:13px;color:#334155;margin-bottom:8px;'>"
        f"Match rate: <strong>{html.escape(mr_disp)}</strong> &middot; "
        f"CRITICAL: <strong>{(d.get('summary') or {}).get('critical', 0)}</strong> &middot; "
        f"WARNING: <strong>{(d.get('summary') or {}).get('warning', 0)}</strong> &middot; "
        f"INFO: <strong>{(d.get('summary') or {}).get('info', 0)}</strong></p>"
        f"<div class='table-wrap' style='margin-bottom:10px;'><table><thead><tr>"
        f"<th>Engine</th><th>Top Module</th><th>Modules / Instances / Ports / Nets</th><th>Version</th>"
        f"</tr></thead><tbody>"
        f"<tr><td>Internal (<code>rtl_netlist</code>)</td><td><code>{html.escape(str(d.get('top_module', '')))}</code></td>"
        f"<td>{ir.get('module_count', 0)} modules &middot; {ir.get('instance_count', 0)} instances &middot; "
        f"{ir.get('port_count', 0)} ports &middot; {ir.get('net_count', 0)} nets</td>"
        f"<td><code>{html.escape(str(ir.get('tool_version', APP_VERSION)))}</code></td></tr>"
        f"<tr><td>External (<code>{html.escape(str(d.get('tool_used', '')))}</code>)</td>"
        f"<td><code>{html.escape(str(er.get('top_module', d.get('top_module', ''))))}</code></td>"
        f"<td>{ext_summary}</td>"
        f"<td><code>{html.escape(str(d.get('external_tool_version', '') or '-'))}</code></td></tr>"
        f"</tbody></table></div>"
        f"<p style='font-size:12px;color:#334155;margin:4px 0 8px 0;'>"
        f"<strong>Invocation Mode:</strong> <code>{html.escape(str(d.get('invocation_mode', '') or '-'))}</code> &middot; "
        f"<strong>Output Files:</strong> <code>{html.escape(', '.join(d.get('output_files') or []) or 'none')}</code></p>"
        f"<p style='font-size:12px;color:#334155;margin:6px 0 10px 0;'>"
        f"<strong>Recommended Action:</strong> {html.escape(str(d.get('recommended_action', '')))}</p>"
        f"<div class='table-wrap' style='margin-bottom:10px;'><table><thead><tr>"
        f"<th>Severity</th><th>Category</th><th>Object</th><th>Internal</th><th>External</th><th>Message</th><th>Action</th>"
        f"</tr></thead><tbody>{diff_rows}</tbody></table></div>"
        f"<details style='font-size:12px;color:#334155;'>"
        f"<summary style='cursor:pointer;font-weight:600;'>Unsupported Constructs &amp; Parser Limitations ({len(unsup)})</summary>"
        f"<div class='table-wrap' style='margin-top:6px;'><table><thead><tr>"
        f"<th>Construct</th><th>File</th><th>Line</th><th>Detail</th>"
        f"</tr></thead><tbody>{unsup_rows}</tbody></table></div></details>"
        f"</div>"
    )


def render_crosscheck_html(report: CrossCheckReport) -> str:
    """Render a standalone self-contained offline HTML report for ``cross-check-rtl``."""
    section = render_crosscheck_html_section(report)
    return (
        "<!DOCTYPE html>\n<html lang='en'>\n<head>\n<meta charset='utf-8'>\n"
        f"<title>Rta RTL Cross-Check Report — {html.escape(report.top_module)}</title>\n"
        "<style>\n"
        "body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;margin:24px;color:#0f172a;background:#f8fafc;}\n"
        ".section{background:#fff;border:1px solid #e2e8f0;border-radius:8px;padding:16px 20px;margin-bottom:16px;}\n"
        ".section-title{font-size:16px;font-weight:700;margin-bottom:10px;display:flex;align-items:center;gap:8px;}\n"
        ".table-wrap{overflow-x:auto;} table{width:100%;border-collapse:collapse;font-size:12px;}\n"
        "th,td{border:1px solid #e2e8f0;padding:6px 8px;text-align:left;vertical-align:top;}\n"
        "th{background:#f1f5f9;font-weight:600;}\n"
        ".pill{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;}\n"
        ".pill-pass{background:#dcfce7;color:#166534;} .pill-fail{background:#fee2e2;color:#991b1b;}\n"
        ".pill-waived{background:#fef3c7;color:#92400e;} .pill-missing{background:#e2e8f0;color:#334155;}\n"
        "code{background:#f1f5f9;padding:1px 4px;border-radius:4px;font-family:ui-monospace,Consolas,monospace;}\n"
        ".footer{font-size:11px;color:#475569;margin-top:12px;}\n"
        "</style>\n</head>\n<body>\n"
        f"<h1>Ṛta External RTL Cross-Check Report</h1>\n{section}\n"
        f"<div class='footer'>Ṛta v{html.escape(APP_VERSION)} &middot; Structural cross-check validates elaboration parity only and does not prove timing closure or STA signoff.</div>\n"
        "</body>\n</html>\n"
    )


def format_crosscheck_text(report: CrossCheckReport) -> str:
    """Format human-readable CLI summary for ``rta budget cross-check-rtl``."""
    ir = report.internal_result
    er = report.external_result
    mr = f"{report.match_rate:.2f}%" if report.match_rate is not None else "N/A (tool unavailable)"
    lines = [
        f"Ṛta RTL Cross-Check ({report.tool_used}) — {report.status}",
        f"  Top module : {report.top_module}",
        f"  Fileset    : {report.rtl_fileset_path}",
        f"  Mode       : {report.invocation_mode or '-'}",
        f"  Outputs    : {', '.join(report.output_files) if report.output_files else 'none'}",
        f"  Match rate : {mr}",
        f"  Internal   : {ir.get('module_count', 0)} modules, {ir.get('instance_count', 0)} instances, "
        f"{ir.get('port_count', 0)} ports, {ir.get('net_count', 0)} nets",
    ]
    if report.tool_available and "module_count" in er:
        lines.append(
            f"  External   : {er.get('module_count', 0)} modules, {er.get('instance_count', 0)} instances, "
            f"{er.get('port_count', 0)} ports, {er.get('net_count', 0)} nets ({report.tool_version})"
        )
    else:
        lines.append(f"  External   : unavailable — {er.get('reason') or er.get('error') or report.error_message}")
    if report.differences:
        lines.append(
            f"  Differences: {report.critical_count} CRITICAL, {report.warning_count} WARNING, {report.info_count} INFO"
        )
        for d in report.differences[:25]:
            lines.append(f"    [{d.severity}] ({d.category}) {d.object_id}: {d.message}")
    lines.append(f"  Unsupported: {len(report.unsupported_constructs)} construct(s)")
    lines.append(f"  Action     : {report.recommended_action}")
    return "\n".join(lines)
