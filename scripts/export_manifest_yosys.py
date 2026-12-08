#!/usr/bin/env python3
"""Convert a Yosys ``write_json`` netlist JSON into an Ṛta netlist manifest.

Usage:
    python scripts/export_manifest_yosys.py design.json -o manifest.json [--top TOP]

Also importable as a library helper:
    from scripts.export_manifest_yosys import yosys_json_to_manifest
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

_VALID_DIRS = frozenset({"input", "output", "inout"})


def _is_truthy_attr(val: Any) -> bool:
    """Interpret Yosys attribute/flag values (int, bool, or bit-string)."""
    if isinstance(val, bool):
        return val
    if isinstance(val, int):
        return val != 0
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return False
        if set(s) <= {"0", "1"}:
            return "1" in s
        return s.lower() not in ("0", "false", "no")
    return False


def _norm_dir(raw: Any) -> str:
    """Normalize a Yosys port direction to input | output | inout."""
    if not isinstance(raw, str):
        return ""
    d = raw.strip().lower()
    if d in ("in", "input"):
        return "input"
    if d in ("out", "output"):
        return "output"
    if d in ("inout", "bidir", "bidirect", "bidirectional"):
        return "inout"
    return ""


def _is_signal_bit(bit: Any) -> bool:
    """True if a Yosys bit entry is a signal net ID (int, not bool/constant)."""
    return isinstance(bit, int) and not isinstance(bit, bool)


def _extract_bus_range(entry: dict) -> Tuple[Optional[int], Optional[int]]:
    """Compute (msb, lsb) for a Yosys port or netname entry."""
    bits = entry.get("bits", [])
    if not isinstance(bits, list) or len(bits) == 0:
        return None, None

    has_offset = "offset" in entry and entry["offset"] is not None
    has_upto = "upto" in entry and entry["upto"] is not None
    if len(bits) == 1 and not has_offset and not has_upto:
        return None, None

    raw_offset = entry.get("offset", 0)
    if isinstance(raw_offset, bool) or not isinstance(raw_offset, int):
        offset = 0
    else:
        offset = raw_offset

    if _is_truthy_attr(entry.get("upto", 0)):
        msb = offset
        lsb = offset + len(bits) - 1
    else:
        msb = offset + len(bits) - 1
        lsb = offset
    return msb, lsb


def _resolve_top_module(modules: Dict[str, dict], top: str) -> str:
    """Select the top module from explicit --top, attributes.top, or hierarchy."""
    if top:
        if top not in modules:
            raise ValueError(
                f"requested top module '{top}' not found in Yosys JSON "
                f"(available: {', '.join(sorted(modules)) or 'none'})"
            )
        return top

    attr_tops = [
        name for name, mdata in modules.items()
        if isinstance(mdata, dict)
        and _is_truthy_attr((mdata.get("attributes") or {}).get("top", 0))
    ]
    if len(attr_tops) == 1:
        return attr_tops[0]

    instantiated: Set[str] = set()
    for mdata in modules.values():
        if not isinstance(mdata, dict):
            continue
        cells = mdata.get("cells") or {}
        if isinstance(cells, dict):
            for cdata in cells.values():
                if isinstance(cdata, dict) and cdata.get("type"):
                    instantiated.add(str(cdata["type"]))

    candidates = [name for name in modules if name not in instantiated]
    if len(candidates) == 1:
        return candidates[0]
    if len(modules) == 1:
        return next(iter(modules))
    if len(candidates) > 1:
        raise ValueError(
            f"multiple candidate top modules ({', '.join(sorted(candidates))}) — "
            "specify --top explicitly"
        )
    raise ValueError(
        "could not determine top module (cyclic or empty hierarchy) — "
        "specify --top explicitly"
    )


def yosys_json_to_manifest(yosys_data: dict, top: str = "") -> dict:
    """Convert a parsed Yosys ``write_json`` dict into an Ṛta manifest dict."""
    if not isinstance(yosys_data, dict):
        raise ValueError(f"Yosys JSON root must be an object, got {type(yosys_data).__name__}")
    modules = yosys_data.get("modules")
    if not isinstance(modules, dict) or not modules:
        raise ValueError("Yosys JSON must contain a non-empty 'modules' object")

    top_module = _resolve_top_module(modules, top)

    modules_seen: Set[str] = {str(m) for m in modules.keys()}
    top_mod_data = modules[top_module]
    if not isinstance(top_mod_data, dict):
        raise ValueError(f"module '{top_module}' entry must be an object")

    # 1. Top-level ports
    ports_out: List[dict] = []
    module_port_dirs: Dict[str, Dict[str, str]] = {}
    for mod_name, mdata in modules.items():
        if not isinstance(mdata, dict):
            continue
        mports = mdata.get("ports") or {}
        if isinstance(mports, dict):
            dirs: Dict[str, str] = {}
            for pname, pdata in sorted(mports.items()):
                if not isinstance(pdata, dict):
                    continue
                pdir = _norm_dir(pdata.get("direction", "input")) or "input"
                dirs[str(pname)] = pdir
            if dirs:
                module_port_dirs[str(mod_name)] = dirs

    top_ports_raw = top_mod_data.get("ports") or {}
    if isinstance(top_ports_raw, dict):
        for pname, pdata in sorted(top_ports_raw.items()):
            if not isinstance(pdata, dict):
                continue
            pdir = _norm_dir(pdata.get("direction", "input")) or "input"
            msb, lsb = _extract_bus_range(pdata)
            ports_out.append({
                "name": str(pname),
                "direction": pdir,
                "msb": msb,
                "lsb": lsb,
            })

    # 2. Flattened instances, nets, pins, and connectivity
    instances_out: List[dict] = []
    nets_map: Dict[str, Tuple[Optional[int], Optional[int]]] = {}
    pins_set: Set[str] = set()
    pin_nets_map: Dict[str, Set[str]] = {}
    net_pins_map: Dict[str, Set[str]] = {}

    def _register_net(net_name: str, msb: Optional[int], lsb: Optional[int]) -> None:
        if net_name not in nets_map:
            nets_map[net_name] = (msb, lsb)
        else:
            cur_msb, cur_lsb = nets_map[net_name]
            if cur_msb is None and msb is not None:
                nets_map[net_name] = (msb, lsb)

    def _bind_bits(bit_to_nets: Dict[int, List[str]], bits: List[Any], net_name: str) -> None:
        for b in bits:
            if _is_signal_bit(b):
                lst = bit_to_nets.setdefault(b, [])
                if net_name not in lst:
                    lst.append(net_name)

    def _flatten(
        mod_name: str,
        parent_path: str,
        parent_bit_to_nets: Optional[Dict[int, List[str]]],
        parent_conns: Optional[Dict[str, List[Any]]],
        stack: Set[str],
    ) -> None:
        mdata = modules[mod_name]
        if not isinstance(mdata, dict):
            return

        bit_to_nets: Dict[int, List[str]] = {}
        mports = mdata.get("ports") or {}

        if not parent_path:
            # Top module: port names take precedence for signal bit mapping.
            if isinstance(mports, dict):
                for pname, pdata in sorted(mports.items()):
                    if not isinstance(pdata, dict):
                        continue
                    msb, lsb = _extract_bus_range(pdata)
                    _register_net(str(pname), msb, lsb)
                    _bind_bits(bit_to_nets, pdata.get("bits") or [], str(pname))
        else:
            # Child module: bind local port bits to the parent's resolved nets.
            if isinstance(mports, dict) and parent_bit_to_nets is not None and parent_conns is not None:
                for pname, pdata in sorted(mports.items()):
                    if not isinstance(pdata, dict):
                        continue
                    c_bits = pdata.get("bits") or []
                    p_bits = parent_conns.get(pname) or []
                    for idx in range(min(len(c_bits), len(p_bits))):
                        cb = c_bits[idx]
                        pb = p_bits[idx]
                        if _is_signal_bit(cb) and _is_signal_bit(pb):
                            for p_net in parent_bit_to_nets.get(pb, []):
                                lst = bit_to_nets.setdefault(cb, [])
                                if p_net not in lst:
                                    lst.append(p_net)

        # Map local netnames (user-visible hide_name=0 first, then hidden fallback).
        netnames_raw = mdata.get("netnames") or {}
        if isinstance(netnames_raw, dict):
            visible_nets = []
            hidden_nets = []
            for nname, ndata in sorted(netnames_raw.items()):
                if not isinstance(ndata, dict):
                    continue
                if _is_truthy_attr(ndata.get("hide_name", 0)):
                    hidden_nets.append((str(nname), ndata))
                else:
                    visible_nets.append((str(nname), ndata))

            for is_hidden, group in ((False, visible_nets), (True, hidden_nets)):
                for nname, ndata in group:
                    nbits = ndata.get("bits") or []
                    sig_bits = [b for b in nbits if _is_signal_bit(b)]
                    if not sig_bits:
                        continue
                    full_net = f"{parent_path}/{nname}" if parent_path else nname
                    if not parent_path:
                        # Top-level declared wire: always include visible wires in nets.
                        if not is_hidden:
                            msb, lsb = _extract_bus_range(ndata)
                            _register_net(full_net, msb, lsb)
                            _bind_bits(bit_to_nets, sig_bits, full_net)
                        else:
                            unmapped = [b for b in sig_bits if b not in bit_to_nets]
                            if unmapped:
                                msb, lsb = _extract_bus_range(ndata)
                                _register_net(full_net, msb, lsb)
                                _bind_bits(bit_to_nets, unmapped, full_net)
                    else:
                        # Submodule net: only introduce hierarchical net if some bits
                        # are not already bound through a parent port connection.
                        unmapped = [b for b in sig_bits if b not in bit_to_nets]
                        if unmapped:
                            msb, lsb = _extract_bus_range(ndata)
                            _register_net(full_net, msb, lsb)
                            _bind_bits(bit_to_nets, unmapped, full_net)

        # Traverse cell instances in this module.
        cells = mdata.get("cells") or {}
        if not isinstance(cells, dict):
            return

        for cname, cdata in sorted(cells.items()):
            if not isinstance(cdata, dict):
                continue
            leaf_name = str(cname)
            inst_path = f"{parent_path}/{leaf_name}" if parent_path else leaf_name
            cell_type = str(cdata.get("type", ""))
            if cell_type:
                modules_seen.add(cell_type)

            instances_out.append({
                "path": inst_path,
                "name": leaf_name,
                "module": cell_type,
                "parent": parent_path,
            })

            pdirs = cdata.get("port_directions") or {}
            if isinstance(pdirs, dict) and cell_type:
                mod_dirs = module_port_dirs.setdefault(cell_type, {})
                for pin_k, raw_d in pdirs.items():
                    nd = _norm_dir(raw_d)
                    if nd in _VALID_DIRS and str(pin_k) not in mod_dirs:
                        mod_dirs[str(pin_k)] = nd

            conns = cdata.get("connections") or {}
            pin_names: Set[str] = set()
            if isinstance(conns, dict):
                pin_names.update(str(k) for k in conns.keys())
            if isinstance(pdirs, dict):
                pin_names.update(str(k) for k in pdirs.keys())

            for pin_name in sorted(pin_names):
                pin_path = f"{inst_path}/{pin_name}"
                pins_set.add(pin_path)
                bits = conns.get(pin_name, []) if isinstance(conns, dict) else []
                if isinstance(bits, list):
                    for b in bits:
                        if _is_signal_bit(b):
                            for net_name in bit_to_nets.get(b, []):
                                pin_nets_map.setdefault(pin_path, set()).add(net_name)
                                net_pins_map.setdefault(net_name, set()).add(pin_path)

            if cell_type in modules:
                if cell_type in stack:
                    raise ValueError(f"cyclic module instantiation detected at '{cell_type}'")
                _flatten(
                    cell_type,
                    inst_path,
                    bit_to_nets,
                    conns if isinstance(conns, dict) else {},
                    stack | {cell_type},
                )

    _flatten(top_module, "", None, None, {top_module})

    nets_out = [
        {"name": nname, "msb": msb, "lsb": lsb}
        for nname, (msb, lsb) in sorted(nets_map.items())
    ]

    return {
        "top_module": top_module,
        "modules": sorted(modules_seen),
        "ports": ports_out,
        "instances": sorted(instances_out, key=lambda x: x["path"]),
        "nets": nets_out,
        "pins": sorted(pins_set),
        "module_port_dirs": {
            m: dict(sorted(dirs.items()))
            for m, dirs in sorted(module_port_dirs.items())
        },
        "pin_nets": {
            p: sorted(ns)
            for p, ns in sorted(pin_nets_map.items())
        },
        "net_pins": {
            n: sorted(ps)
            for n, ps in sorted(net_pins_map.items())
        },
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Convert Yosys write_json output into an Ṛta netlist manifest JSON."
    )
    parser.add_argument("input_json", help="Path to Yosys write_json file")
    parser.add_argument(
        "-o", "--output", default="",
        help="Output manifest JSON path (default: print to stdout)",
    )
    parser.add_argument(
        "--top", default="",
        help="Top module name (optional if Yosys top attribute or hierarchy is unambiguous)",
    )
    args = parser.parse_args(argv)

    in_path = Path(args.input_json)
    try:
        raw = in_path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"Error: cannot read Yosys JSON '{in_path}': {exc}", file=sys.stderr)
        return 2

    try:
        yosys_data = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"Error: malformed Yosys JSON '{in_path}': {exc}", file=sys.stderr)
        return 2

    try:
        manifest = yosys_json_to_manifest(yosys_data, top=args.top)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    text = json.dumps(manifest, indent=2) + "\n"
    if args.output:
        out_path = Path(args.output)
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(text, encoding="utf-8")
        except OSError as exc:
            print(f"Error: cannot write manifest '{out_path}': {exc}", file=sys.stderr)
            return 2
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
