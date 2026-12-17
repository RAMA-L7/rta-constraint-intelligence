"""Deterministic SystemVerilog RTL fileset loader and structural elaborator.

Reads an RTL fileset manifest (e.g. ``croc_rtl_fileset.json``), preprocesses
directives/comments safely (no external simulator, compiler, shell, or LLM),
extracts package parameters, module definitions, port directions, bus ranges,
parameter overrides, ``if``/``for`` generate blocks, continuous ``assign``s, and
hierarchical instances, and produces a populated :class:`DesignContext` plus
:class:`RtlContextInfo` for structural netlist & I/O-budget validation.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from rta.engine.context.design_context import DesignContext, DesignInstance, DesignPort
from rta.engine.preprocess.sdc_preprocess import preprocess_sdc
from rta.engine.preprocess.text_io import InputEncodingError, read_text_auto


class RtlFilesetError(ValueError):
    """Raised when an RTL fileset manifest is missing, malformed, or lacks files/top."""


@dataclass
class RtlFileset:
    top_module: str
    source_files: List[Path]
    source_rel_paths: List[str] = field(default_factory=list)
    root_dir: Optional[Path] = None
    include_dirs: List[Path] = field(default_factory=list)
    macros: Dict[str, str] = field(default_factory=dict)
    parameters: Dict[str, Any] = field(default_factory=dict)
    generate_strategy: Dict[str, Any] = field(default_factory=dict)
    manifest_path: str = ""
    chip: str = ""


@dataclass
class RtlContextInfo:
    """Supplemental structural metadata produced alongside DesignContext."""
    top_module: str
    source_files: List[str] = field(default_factory=list)
    packages_seen: List[str] = field(default_factory=list)
    modules_seen: List[str] = field(default_factory=list)
    generated_instances: List[str] = field(default_factory=list)
    scoped_nets: Dict[str, Dict[str, Tuple[Optional[int], Optional[int]]]] = field(default_factory=dict)
    scoped_net_map: Dict[str, Dict[str, str]] = field(default_factory=dict)
    module_port_ranges: Dict[str, Dict[str, Tuple[Optional[int], Optional[int]]]] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)


# ── Fileset manifest loader ──────────────────────────────────────────────────

def load_rtl_fileset(
    path: str | Path,
    *,
    top_override: str = "",
    encoding: str = "auto",
) -> RtlFileset:
    """Load and validate an RTL fileset JSON manifest."""
    mpath = Path(path)
    if not mpath.is_file():
        raise RtlFilesetError(f"RTL fileset manifest not found: '{mpath}'")
    try:
        raw = json.loads(read_text_auto(mpath, encoding=encoding))
    except (OSError, InputEncodingError, json.JSONDecodeError) as exc:
        raise RtlFilesetError(f"cannot parse RTL fileset manifest '{mpath}': {exc}") from exc

    if not isinstance(raw, dict):
        raise RtlFilesetError(f"RTL fileset '{mpath}' must be a JSON object")

    top_module = (top_override or str(raw.get("top_module", "") or raw.get("top", "") or "")).strip()
    if not top_module:
        raise RtlFilesetError(f"RTL fileset '{mpath}' is missing 'top_module' (or 'top')")

    root_raw = str(raw.get("root_dir", ".") or ".")
    root_dir = (mpath.parent / root_raw).resolve()
    if not root_dir.exists():
        raise RtlFilesetError(f"RTL root_dir does not exist: '{root_dir}'")

    src_list = raw.get("source_files")
    if not isinstance(src_list, list) or not src_list:
        raise RtlFilesetError(f"RTL fileset '{mpath}' must provide a non-empty 'source_files' list")

    resolved_files: List[Path] = []
    rel_paths: List[str] = []
    for entry in src_list:
        if not isinstance(entry, str) or not entry.strip():
            raise RtlFilesetError(f"invalid source_files entry in '{mpath}': {entry!r}")
        rel = entry.strip().replace("\\", "/")
        fpath = (root_dir / rel).resolve()
        if not fpath.is_file():
            raise RtlFilesetError(
                f"[IOB-RTL-001] missing RTL source file: '{rel}' (resolved '{fpath}') "
                f"declared in '{mpath}' — update 'source_files' or 'root_dir' in the RTL fileset"
            )
        resolved_files.append(fpath)
        rel_paths.append(rel)

    inc_dirs: List[Path] = []
    for inc in raw.get("include_dirs", []) or []:
        if isinstance(inc, str) and inc.strip():
            inc_dirs.append((root_dir / inc.strip()).resolve())

    macros: Dict[str, str] = {}
    if isinstance(raw.get("macros"), dict):
        for k, v in raw["macros"].items():
            macros[str(k)] = "" if v is None else str(v)

    params: Dict[str, Any] = {}
    if isinstance(raw.get("parameters"), dict):
        for k, v in raw["parameters"].items():
            params[str(k)] = v

    gen_strat = raw.get("generate_strategy") if isinstance(raw.get("generate_strategy"), dict) else {}

    return RtlFileset(
        top_module=top_module,
        source_files=resolved_files,
        source_rel_paths=rel_paths,
        root_dir=root_dir,
        include_dirs=inc_dirs,
        macros=macros,
        parameters=params,
        generate_strategy=dict(gen_strat),
        manifest_path=str(mpath),
        chip=str(raw.get("chip", "") or ""),
    )


# ── Preprocessing & Lexical Helpers ──────────────────────────────────────────

def _strip_comments_preserve_newlines(text: str) -> str:
    """Remove // and /* ... */ comments while ignoring string literals."""
    out: List[str] = []
    i = 0
    n = len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "/":
                j = text.find("\n", i + 2)
                if j == -1:
                    break
                out.append("\n")
                i = j + 1
                continue
            if nxt == "*":
                j = text.find("*/", i + 2)
                if j == -1:
                    break
                newlines = text[i:j + 2].count("\n")
                out.append("\n" * newlines if newlines else " ")
                i = j + 2
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _eval_ifdef_cond(expr: str, defines: Dict[str, str]) -> bool:
    return expr.strip().split()[0] in defines if expr.strip() else False


def _preprocess_sv(text: str, initial_defines: Optional[Dict[str, str]] = None) -> str:
    """Strip comments, attributes, directives (`ifdef/`ifndef, `include, `FF(...) macros)."""
    code = _strip_comments_preserve_newlines(text)
    defines = dict(initial_defines or {})

    # Handle conditional compilation (`ifdef / `ifndef / `elsif / `else / `endif)
    lines = code.splitlines()
    kept: List[str] = []
    # Stack items: (any_branch_taken, currently_active)
    stack: List[Tuple[bool, bool]] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        stripped = ln.strip()
        # Handle line continuations on `define
        if stripped.startswith("`define"):
            while stripped.endswith("\\") and i + 1 < len(lines):
                i += 1
                stripped = stripped[:-1] + " " + lines[i].strip()
            active = all(s[1] for s in stack)
            if active:
                m = re.match(r"^`define\s+([A-Za-z_]\w*)(?:\([^)]*\))?(?:\s+(.*))?$", stripped)
                if m:
                    defines[m.group(1)] = (m.group(2) or "1").strip()
            i += 1
            continue
        if stripped.startswith("`ifdef"):
            cond = _eval_ifdef_cond(stripped[6:], defines)
            parent_active = all(s[1] for s in stack)
            stack.append((cond, parent_active and cond))
            i += 1
            continue
        if stripped.startswith("`ifndef"):
            cond = not _eval_ifdef_cond(stripped[7:], defines)
            parent_active = all(s[1] for s in stack)
            stack.append((cond, parent_active and cond))
            i += 1
            continue
        if stripped.startswith("`elsif"):
            if stack:
                taken, _ = stack[-1]
                parent_active = all(s[1] for s in stack[:-1])
                cond = (not taken) and _eval_ifdef_cond(stripped[6:], defines)
                stack[-1] = (taken or cond, parent_active and cond)
            i += 1
            continue
        if stripped.startswith("`else"):
            if stack:
                taken, _ = stack[-1]
                parent_active = all(s[1] for s in stack[:-1])
                stack[-1] = (True, parent_active and (not taken))
            i += 1
            continue
        if stripped.startswith("`endif"):
            if stack:
                stack.pop()
            i += 1
            continue
        if stripped.startswith("`undef"):
            active = all(s[1] for s in stack)
            if active:
                toks = stripped.split()
                if len(toks) > 1:
                    defines.pop(toks[1], None)
            i += 1
            continue
        if any(not s[1] for s in stack):
            i += 1
            continue
        # Skip single-line compiler directives (`include, `timescale, etc.)
        if re.match(r"^`(?:include|timescale|default_nettype|pragma|celldefine|endcelldefine|resetall|unconnected_drive|nounconnected_drive)\b", stripped):
            i += 1
            continue
        kept.append(ln)
        i += 1

    joined = "\n".join(kept)
    # Strip SV attributes (* ... *)
    joined = re.sub(r"\(\*.*?\*\)", " ", joined, flags=re.DOTALL)
    # Strip paren-macro calls like `FF(...) or `ASSERT(...) cleanly
    out: List[str] = []
    idx = 0
    n = len(joined)
    while idx < n:
        if joined[idx] == "`":
            m = re.match(r"`[A-Za-z_]\w*", joined[idx:])
            if m:
                j = idx + m.end()
                while j < n and joined[j] in " \t":
                    j += 1
                if j < n and joined[j] == "(":
                    end_p = _balanced_delim(joined, j, "(", ")")
                    if end_p != -1:
                        # Emit ';' separator so adjacent declarations stay separated if needed
                        out.append(" ; ")
                        idx = end_p
                        continue
                out.append(" ")
                idx += m.end()
                continue
        out.append(joined[idx])
        idx += 1
    return "".join(out)


def _balanced_delim(s: str, start: int, op: str = "(", cl: str = ")") -> int:
    depth = 0
    i = start
    n = len(s)
    in_str = False
    while i < n:
        ch = s[i]
        if in_str:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
        elif ch == op:
            depth += 1
        elif ch == cl:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return -1


def _split_top_level(s: str, sep: str = ",") -> List[str]:
    out: List[str] = []
    cur: List[str] = []
    dp = db = dc = 0
    in_str = False
    i = 0
    while i < len(s):
        ch = s[i]
        if in_str:
            cur.append(ch)
            if ch == "\\" and i + 1 < len(s):
                cur.append(s[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
        elif ch == "(":
            dp += 1
        elif ch == ")":
            dp = max(dp - 1, 0)
        elif ch == "[":
            db += 1
        elif ch == "]":
            db = max(db - 1, 0)
        elif ch == "{":
            dc += 1
        elif ch == "}":
            dc = max(dc - 1, 0)
        if ch == sep and dp == 0 and db == 0 and dc == 0:
            tok = "".join(cur).strip()
            if tok:
                out.append(tok)
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    tok = "".join(cur).strip()
    if tok:
        out.append(tok)
    return out


# ── Integer / Parameter Expression Evaluator ─────────────────────────────────

def _parse_sv_literal(tok: str) -> Optional[int]:
    t = tok.strip()
    if t in ("'0", "'b0"):
        return 0
    if t in ("'1", "'b1"):
        return 1
    m = re.fullmatch(r"(?:\d+)?'([sS]?[bBdDhHoO])([0-9a-fA-FxXzZ_]+)", t)
    if m:
        base_ch = m.group(1)[-1].lower()
        digits = m.group(2).replace("_", "")
        if any(c in digits.lower() for c in "xz?"):
            return 0
        base = {"b": 2, "o": 8, "d": 10, "h": 16}[base_ch]
        return int(digits, base)
    if re.fullmatch(r"\d+", t):
        return int(t)
    return None


def _eval_int_expr(expr: str, env: Dict[str, Any], array_sizes: Optional[Dict[str, int]] = None) -> Optional[int]:
    """Evaluate a constant SystemVerilog integer expression safely."""
    if not expr or not isinstance(expr, str):
        return None
    s = expr.strip()
    if not s:
        return None

    # Handle simple literal fast-path
    lit = _parse_sv_literal(s)
    if lit is not None:
        return lit

    # Strip SystemVerilog casts like 32'(x), int'(x), unsigned'(x)
    s = re.sub(r"\b(?:int|unsigned|signed|bit|logic|\d+)\s*'\s*\(", "(", s)

    # Resolve $clog2(...) and $size(...)
    array_sizes = array_sizes or {}

    def _repl_size(m: re.Match) -> str:
        nm = m.group(1).strip()
        if nm in array_sizes:
            return str(array_sizes[nm])
        if "::" in nm and nm.split("::", 1)[1] in array_sizes:
            return str(array_sizes[nm.split("::", 1)[1]])
        return "1"

    s = re.sub(r"\$size\s*\(\s*([A-Za-z_]\w*(?:::[A-Za-z_]\w*)?)\s*\)", _repl_size, s)

    # Replace $clog2(...) recursively from innermost outward
    for _ in range(8):
        cm = re.search(r"\$clog2\s*\(([^()]+)\)", s)
        if not cm:
            break
        inner_v = _eval_int_expr(cm.group(1), env, array_sizes)
        if inner_v is None:
            return None
        cval = max(1, math.ceil(math.log2(max(inner_v, 1)))) if inner_v > 1 else 0
        s = s[:cm.start()] + str(cval) + s[cm.end():]

    # Tokenize expression into Python arithmetic expression
    # First replace Verilog literals and scoped names
    s = re.sub(r"(?:\b\d+)?'[sS]?[bBdDhHoO][0-9a-fA-FxXzZ_]+\b", lambda m: str(_parse_sv_literal(m.group(0)) or 0), s)
    s = re.sub(r"'0\b", "0", s)
    s = re.sub(r"'1\b", "1", s)

    # Substitute identifiers (pkg::sym and bare sym)
    def _repl_ident(m: re.Match) -> str:
        tok = m.group(0)
        if tok in env and isinstance(env[tok], int):
            return str(env[tok])
        if "::" in tok:
            bare = tok.split("::", 1)[1]
            if bare in env and isinstance(env[bare], int):
                return str(env[bare])
        return tok

    s = re.sub(r"\b[A-Za-z_]\w*(?:::[A-Za-z_]\w*)?\b", _repl_ident, s)

    # Reject if any unresolved identifiers or function calls remain
    if re.search(r"[A-Za-z_$]", s):
        return None

    # Convert SV operators to integer Python arithmetic cleanly
    # Handle ternary a ? b : c if present
    py_s = s.replace("&&", " and ").replace("||", " or ").replace("/", "//")
    # Safe recursive descent via restricted tokenizer/eval on numeric-only string
    if "?" in py_s:
        parts = py_s.split("?", 1)
        rhs = parts[1].split(":", 1)
        if len(rhs) == 2:
            c_v = _eval_pure_numeric(parts[0])
            if c_v is None:
                return None
            return _eval_pure_numeric(rhs[0] if c_v else rhs[1])
        return None
    return _eval_pure_numeric(py_s)


def _eval_pure_numeric(expr: str) -> Optional[int]:
    """Evaluate strictly numeric/operator expression via AST without eval()."""
    import ast
    import operator as op

    if not re.fullmatch(r"[\d\s+\-*/%()!<>=&|^andor ]+", expr):
        return None
    # Replace unary '!' (not '!=') cleanly
    cleaned = re.sub(r"!(?!=)", " not ", expr)
    try:
        node = ast.parse(cleaned, mode="eval").body
    except SyntaxError:
        return None

    bin_ops = {
        ast.Add: op.add,
        ast.Sub: op.sub,
        ast.Mult: op.mul,
        ast.FloorDiv: op.floordiv,
        ast.Div: op.floordiv,
        ast.Mod: op.mod,
        ast.BitAnd: op.and_,
        ast.BitOr: op.or_,
        ast.BitXor: op.xor,
        ast.LShift: op.lshift,
        ast.RShift: op.rshift,
    }
    cmp_ops = {
        ast.Eq: op.eq,
        ast.NotEq: op.ne,
        ast.Lt: op.lt,
        ast.LtE: op.le,
        ast.Gt: op.gt,
        ast.GtE: op.ge,
    }

    def _ev(nd: ast.AST) -> Optional[int]:
        if isinstance(nd, ast.Constant) and isinstance(nd.value, int) and not isinstance(nd.value, bool):
            return int(nd.value)
        if isinstance(nd, ast.UnaryOp):
            v = _ev(nd.operand)
            if v is None:
                return None
            if isinstance(nd.op, ast.UAdd):
                return v
            if isinstance(nd.op, ast.USub):
                return -v
            if isinstance(nd.op, ast.Not):
                return int(not v)
            if isinstance(nd.op, ast.Invert):
                return ~v
            return None
        if isinstance(nd, ast.BinOp) and type(nd.op) in bin_ops:
            l = _ev(nd.left)
            r = _ev(nd.right)
            if l is None or r is None:
                return None
            if isinstance(nd.op, (ast.FloorDiv, ast.Div, ast.Mod)) and r == 0:
                return None
            return int(bin_ops[type(nd.op)](l, r))
        if isinstance(nd, ast.BoolOp):
            vals = [_ev(v) for v in nd.values]
            if any(v is None for v in vals):
                return None
            if isinstance(nd.op, ast.And):
                return int(all(vals))
            if isinstance(nd.op, ast.Or):
                return int(any(vals))
        if isinstance(nd, ast.Compare) and len(nd.ops) == 1 and len(nd.comparators) == 1:
            l = _ev(nd.left)
            r = _ev(nd.comparators[0])
            fn = cmp_ops.get(type(nd.ops[0]))
            if l is None or r is None or fn is None:
                return None
            return int(fn(l, r))
        return None

    return _ev(node)


# ── Package Parser ───────────────────────────────────────────────────────────

def _extract_packages(code: str, base_env: Dict[str, int], array_sizes: Dict[str, int]) -> List[str]:
    """Extract packages, localparams, enum items, and packed array sizes."""
    packages: List[str] = []
    pos = 0
    while True:
        m = re.search(r"\bpackage\s+([A-Za-z_]\w*)\s*;", code[pos:])
        if not m:
            break
        pkg_name = m.group(1)
        start = pos + m.end()
        em = re.search(r"\bendpackage\b", code[start:])
        if not em:
            break
        body = code[start:start + em.start()]
        packages.append(pkg_name)

        # Parse typedef enum { A = 0, B = 1, ... } ...;
        for enm in re.finditer(r"\btypedef\s+enum\b[^{]*\{([^}]*)\}", body, flags=re.DOTALL):
            val = 0
            for item in enm.group(1).split(","):
                item = item.strip()
                if not item:
                    continue
                if "=" in item:
                    k, ve = item.split("=", 1)
                    k = k.strip()
                    ev = _eval_int_expr(ve.strip(), base_env, array_sizes)
                    val = ev if ev is not None else val
                else:
                    k = item.strip()
                if re.fullmatch(r"[A-Za-z_]\w*", k):
                    base_env[k] = val
                    base_env[f"{pkg_name}::{k}"] = val
                    val += 1

        # Parse localparam / parameter statements inside package
        # Scan top-level ';' statements cleanly
        for stmt in _iter_semicolon_stmts(body):
            lm = re.match(r"^(?:localparam|parameter)\b(.*)$", stmt, flags=re.DOTALL)
            if not lm:
                continue
            rest = lm.group(1).strip()
            if "=" not in rest:
                continue
            lhs, rhs = rest.split("=", 1)
            nm = re.findall(r"[A-Za-z_]\w*", lhs)
            if not nm:
                continue
            pname = nm[-1]
            rhs_clean = rhs.strip()
            if rhs_clean.startswith("'{") and rhs_clean.endswith("}"):
                elems = _split_top_level(rhs_clean[2:-1], ",")
                array_sizes[pname] = len(elems)
                array_sizes[f"{pkg_name}::{pname}"] = len(elems)
            ev = _eval_int_expr(rhs_clean, base_env, array_sizes)
            if ev is not None:
                base_env[pname] = ev
                base_env[f"{pkg_name}::{pname}"] = ev

        pos = start + em.end()
    return packages


def _iter_semicolon_stmts(text: str) -> List[str]:
    out: List[str] = []
    cur: List[str] = []
    dp = db = dc = 0
    in_str = False
    i = 0
    while i < len(text):
        ch = text[i]
        if in_str:
            cur.append(ch)
            if ch == "\\" and i + 1 < len(text):
                cur.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
        elif ch == "(":
            dp += 1
        elif ch == ")":
            dp = max(dp - 1, 0)
        elif ch == "[":
            db += 1
        elif ch == "]":
            db = max(db - 1, 0)
        elif ch == "{":
            dc += 1
        elif ch == "}":
            dc = max(dc - 1, 0)
        elif ch == ";" and dp == 0 and db == 0 and dc == 0:
            s = "".join(cur).strip()
            if s:
                out.append(s)
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    return out


# ── Module AST Structures & Parser ───────────────────────────────────────────

@dataclass
class _SvPort:
    name: str
    direction: str
    msb_expr: Optional[str] = None
    lsb_expr: Optional[str] = None


@dataclass
class _SvPortDeclItem:
    direction: str
    msb_expr: Optional[str]
    lsb_expr: Optional[str]
    names: Tuple[str, ...]


@dataclass
class _SvParamItem:
    name: str
    expr: str


@dataclass
class _SvNetItem:
    name: str
    msb_expr: Optional[str] = None
    lsb_expr: Optional[str] = None


@dataclass
class _SvAssignItem:
    lhs: str
    rhs: str


@dataclass
class _SvInstanceItem:
    module: str
    name: str
    params: List[Tuple[str, str]]
    conns: List[Tuple[str, str]]


@dataclass
class _SvForGenItem:
    var_name: str
    init_expr: str
    limit_expr: str
    cmp_op: str
    label: str
    body: List[Any] = field(default_factory=list)


@dataclass
class _SvIfGenItem:
    cond_expr: str
    then_label: str
    then_body: List[Any] = field(default_factory=list)
    else_label: str = ""
    else_body: List[Any] = field(default_factory=list)


@dataclass
class _SvModule:
    name: str
    imports: List[str] = field(default_factory=list)
    params: List[Tuple[str, str]] = field(default_factory=list)
    ports: List[_SvPort] = field(default_factory=list)
    body: List[Any] = field(default_factory=list)


_NON_INST_TYPES = frozenset({
    "input", "output", "inout", "wire", "tri", "trireg", "supply0", "supply1",
    "uwire", "assign", "reg", "logic", "bit", "byte", "shortint", "int",
    "longint", "integer", "real", "time", "genvar", "always", "always_comb",
    "always_ff", "always_latch", "initial", "final", "parameter", "localparam",
    "typedef", "import", "export", "function", "task", "begin", "end",
    "generate", "endgenerate", "if", "else", "for", "case", "assert",
    "assume", "cover", "property", "sequence", "struct", "enum", "union",
    "return", "module", "endmodule",
})


def _split_first_range(text: str) -> Tuple[Optional[str], Optional[str], str]:
    """Extract leading packed range ``[msb:lsb]`` and return (msb_expr, lsb_expr, tail)."""
    s = text.strip()
    if not s.startswith("["):
        return None, None, s
    end_b = _balanced_delim(s, 0, "[", "]")
    if end_b == -1:
        return None, None, s
    inner = s[1:end_b - 1]
    tail = s[end_b:].strip()
    # Skip nested additional packed dimensions after capturing outermost range
    while tail.startswith("["):
        eb2 = _balanced_delim(tail, 0, "[", "]")
        if eb2 == -1:
            break
        tail = tail[eb2:].strip()
    # Split inner on ':' outside parens/brackets
    dp = 0
    for idx, ch in enumerate(inner):
        if ch == "(":
            dp += 1
        elif ch == ")":
            dp = max(dp - 1, 0)
        elif ch == ":" and dp == 0:
            return inner[:idx].strip(), inner[idx + 1:].strip(), tail
    return None, None, tail


def _parse_port_header(portlist: str) -> List[_SvPort]:
    ports: List[_SvPort] = []
    cur_dir = ""
    cur_msb: Optional[str] = None
    cur_lsb: Optional[str] = None
    for item in _split_top_level(portlist, ","):
        s = item.strip()
        if not s:
            continue
        dm = re.match(r"^(input|output|inout)\b(.*)$", s, flags=re.DOTALL)
        had_decl = False
        if dm:
            cur_dir = dm.group(1).lower()
            cur_msb = None
            cur_lsb = None
            had_decl = True
            rest = dm.group(2).strip()
        else:
            rest = s
        if not rest:
            continue
        # Strip type keywords / pkg::type prefixes
        rest2 = re.sub(r"^(?:var|wire|reg|logic|bit|signed|unsigned)\b\s*", "", rest)
        if rest2 != rest:
            had_decl = True
            rest = rest2
        while True:
            nxt = re.sub(r"^(?:wire|reg|logic|bit|signed|unsigned)\b\s*", "", rest)
            if nxt == rest:
                break
            had_decl = True
            rest = nxt
        msb_e, lsb_e, tail = _split_first_range(rest)
        if msb_e is not None or lsb_e is not None:
            had_decl = True
        # If first token is a type name (e.g., sbr_obi_req_t or obi_pkg::obi_req_t or dm::dmi_req_t)
        # followed by [range] and/or port_name
        tm = re.match(r"^([A-Za-z_]\w*(?:::[A-Za-z_]\w*)?)\s+(.+)$", tail, flags=re.DOTALL)
        if tm:
            had_decl = True
            tail = tm.group(2).strip()
            if msb_e is None and tail.startswith("["):
                msb_e, lsb_e, tail = _split_first_range(tail)
        if had_decl:
            cur_msb, cur_lsb = msb_e, lsb_e
        else:
            msb_e, lsb_e = cur_msb, cur_lsb
        # Name (strip optional = default)
        tail = re.sub(r"\s*=.*$", "", tail).strip()
        nm_m = re.match(r"^([A-Za-z_]\w*)(?:\[.*\])?$", tail)
        if nm_m:
            ports.append(_SvPort(name=nm_m.group(1), direction=cur_dir, msb_expr=msb_e, lsb_expr=lsb_e))
    return ports


def _parse_param_header(paramlist: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for item in _split_top_level(paramlist, ","):
        s = item.strip()
        if not s or "=" not in s:
            continue
        lhs, rhs = s.split("=", 1)
        if re.search(r"\btype\b", lhs):
            continue
        names = re.findall(r"[A-Za-z_]\w*", lhs)
        if names:
            out.append((names[-1], rhs.strip()))
    return out


class _ModuleBodyCursor:
    """Recursive-descent cursor over a single module body text."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.n = len(text)
        self.i = 0

    def skip_ws(self) -> None:
        while self.i < self.n and self.text[self.i].isspace():
            self.i += 1

    def peek_word(self) -> str:
        self.skip_ws()
        m = re.match(r"[A-Za-z_$]\w*", self.text[self.i:])
        return m.group(0) if m else ""

    def read_until_semicolon(self) -> str:
        start = self.i
        dp = db = dc = 0
        in_str = False
        while self.i < self.n:
            ch = self.text[self.i]
            if in_str:
                if ch == "\\" and self.i + 1 < self.n:
                    self.i += 2
                    continue
                if ch == '"':
                    in_str = False
                self.i += 1
                continue
            if ch == '"':
                in_str = True
            elif ch == "(":
                dp += 1
            elif ch == ")":
                dp = max(dp - 1, 0)
            elif ch == "[":
                db += 1
            elif ch == "]":
                db = max(db - 1, 0)
            elif ch == "{":
                dc += 1
            elif ch == "}":
                dc = max(dc - 1, 0)
            elif ch == ";" and dp == 0 and db == 0 and dc == 0:
                stmt = self.text[start:self.i].strip()
                self.i += 1
                return stmt
            self.i += 1
        return self.text[start:].strip()

    def skip_balanced_block(self) -> None:
        """Skip until matching end/endfunction/endtask."""
        depth = 0
        while self.i < self.n:
            m = re.search(r"\b(begin|case|casex|casez|end|endcase|endfunction|endtask|endmodule)\b", self.text[self.i:])
            if not m:
                self.i = self.n
                return
            kw = m.group(1)
            self.i += m.end()
            if kw in ("begin", "case", "casex", "casez"):
                depth += 1
            elif kw in ("end", "endcase"):
                depth -= 1
                if depth <= 0:
                    return
            elif kw in ("endfunction", "endtask", "endmodule"):
                if kw == "endmodule":
                    self.i -= len(kw)
                return

    def skip_if_else_chain_stmt(self) -> None:
        """Skip a non-generate or complex behavioral statement if needed."""
        self.skip_ws()
        if self.text.startswith("begin", self.i):
            self.skip_balanced_block()
        else:
            self.read_until_semicolon()

    def parse_block_items(self, stop_words: Set[str]) -> List[Any]:
        items: List[Any] = []
        while self.i < self.n:
            self.skip_ws()
            if self.i >= self.n:
                break
            if self.text[self.i] == ";":
                self.i += 1
                continue
            kw = self.peek_word()
            if kw in stop_words:
                break

            if kw in ("generate", "endgenerate"):
                self.i += len(kw)
                continue

            if kw == "begin":
                self.i += len("begin")
                self.skip_ws()
                if self.i < self.n and self.text[self.i] == ":":
                    self.i += 1
                    self.skip_ws()
                    lm = re.match(r"[A-Za-z_]\w*", self.text[self.i:])
                    if lm:
                        self.i += lm.end()
                items.extend(self.parse_block_items({"end"}))
                self.skip_ws()
                if self.peek_word() == "end":
                    self.i += 3
                continue

            if kw in ("always", "always_comb", "always_ff", "always_latch", "initial", "final", "function", "task"):
                if kw in ("function", "task"):
                    self.skip_balanced_block()
                    continue
                # Behavioral block: skip optional event control / label until begin or ';'
                m_b = re.search(r"\bbegin\b", self.text[self.i:])
                m_s = self.text.find(";", self.i)
                if m_b and (m_s == -1 or self.i + m_b.start() < m_s):
                    self.i += m_b.start()
                    self.skip_balanced_block()
                else:
                    self.read_until_semicolon()
                continue

            if kw in ("import", "typedef", "genvar", "assert", "assume", "cover", "$error", "$fatal", "$warning", "$info"):
                self.read_until_semicolon()
                continue

            if kw == "for":
                fg = self._try_parse_for_gen()
                if fg is not None:
                    items.append(fg)
                    continue

            if kw == "if":
                ig = self._try_parse_if_gen()
                if ig is not None:
                    items.append(ig)
                    continue

            stmt = self.read_until_semicolon()
            if not stmt:
                continue
            parsed = _parse_structural_statement(stmt)
            if isinstance(parsed, list):
                items.extend(parsed)
            elif parsed is not None:
                items.append(parsed)
        return items

    def _try_parse_for_gen(self) -> Optional[_SvForGenItem]:
        saved = self.i
        self.i += len("for")
        self.skip_ws()
        if self.i >= self.n or self.text[self.i] != "(":
            self.i = saved
            return None
        end_p = _balanced_delim(self.text, self.i, "(", ")")
        if end_p == -1:
            self.i = saved
            return None
        hdr = self.text[self.i + 1:end_p - 1]
        self.i = end_p
        hm = re.match(
            r"^\s*(?:genvar\s+|int\s+(?:unsigned\s+)?)?([A-Za-z_]\w*)\s*=\s*([^;]+);\s*"
            r"(?:unsigned'\(\s*[A-Za-z_]\w*\s*\)|[A-Za-z_]\w*)\s*(<=|<)\s*([^;]+);",
            hdr,
        )
        label, body = self._parse_named_or_single_stmt_body()
        if not hm:
            return _SvForGenItem(var_name="i", init_expr="0", limit_expr="0", cmp_op="<", label=label, body=[])
        return _SvForGenItem(
            var_name=hm.group(1),
            init_expr=hm.group(2).strip(),
            cmp_op=hm.group(3),
            limit_expr=hm.group(4).strip(),
            label=label,
            body=body,
        )

    def _try_parse_if_gen(self) -> Optional[_SvIfGenItem]:
        saved = self.i
        self.i += len("if")
        self.skip_ws()
        if self.i >= self.n or self.text[self.i] != "(":
            self.i = saved
            return None
        end_p = _balanced_delim(self.text, self.i, "(", ")")
        if end_p == -1:
            self.i = saved
            return None
        cond = self.text[self.i + 1:end_p - 1].strip()
        self.i = end_p
        then_label, then_body = self._parse_named_or_single_stmt_body()
        else_label = ""
        else_body: List[Any] = []
        self.skip_ws()
        if self.peek_word() == "else":
            self.i += len("else")
            self.skip_ws()
            if self.peek_word() == "if":
                nested = self._try_parse_if_gen()
                if nested is not None:
                    else_body = [nested]
            else:
                else_label, else_body = self._parse_named_or_single_stmt_body()
        return _SvIfGenItem(
            cond_expr=cond,
            then_label=then_label,
            then_body=then_body,
            else_label=else_label,
            else_body=else_body,
        )

    def _parse_named_or_single_stmt_body(self) -> Tuple[str, List[Any]]:
        self.skip_ws()
        if self.peek_word() == "begin":
            self.i += len("begin")
            self.skip_ws()
            label = ""
            if self.i < self.n and self.text[self.i] == ":":
                self.i += 1
                self.skip_ws()
                lm = re.match(r"[A-Za-z_]\w*", self.text[self.i:])
                if lm:
                    label = lm.group(0)
                    self.i += lm.end()
            body = self.parse_block_items({"end"})
            self.skip_ws()
            if self.peek_word() == "end":
                self.i += 3
            return label, body
        stmt = self.read_until_semicolon()
        parsed = _parse_structural_statement(stmt) if stmt else None
        if isinstance(parsed, list):
            return "", parsed
        return "", [parsed] if parsed is not None else []


def _parse_structural_statement(stmt: str) -> Any:
    s = stmt.strip()
    if not s:
        return None
    low = s.split()[0].lower() if s.split() else ""

    if low in ("parameter", "localparam"):
        rest = s[len(low):].strip()
        if "=" not in rest:
            return None
        # Could be multi-assignment localparam a = 1, b = 2; or array '{ ... }
        lhs, rhs = rest.split("=", 1)
        names = re.findall(r"[A-Za-z_]\w*", lhs)
        if names:
            return _SvParamItem(name=names[-1], expr=rhs.strip())
        return None

    if low == "assign":
        rest = s[len("assign"):].strip()
        if "=" in rest:
            lhs, rhs = rest.split("=", 1)
            return _SvAssignItem(lhs=lhs.strip(), rhs=rhs.strip())
        return None

    if low in ("input", "output", "inout"):
        rest = s[len(low):].strip()
        while True:
            nxt = re.sub(r"^(?:var|wire|reg|logic|bit|signed|unsigned)\b\s*", "", rest)
            if nxt == rest:
                break
            rest = nxt
        msb_e, lsb_e, tail = _split_first_range(rest)
        tm = re.match(r"^([A-Za-z_]\w*(?:::[A-Za-z_]\w*)?)\s+(?![,=])(.+)$", tail, flags=re.DOTALL)
        if tm:
            tail = tm.group(2).strip()
            if msb_e is None and tail.startswith("["):
                msb_e, lsb_e, tail = _split_first_range(tail)
        names: List[str] = []
        for tok in _split_top_level(tail, ","):
            t = re.sub(r"\s*=.*$", "", tok).strip()
            t = re.sub(r"\[.*\]$", "", t).strip()
            if re.fullmatch(r"[A-Za-z_]\w*", t):
                names.append(t)
        if names:
            return _SvPortDeclItem(direction=low, msb_expr=msb_e, lsb_expr=lsb_e, names=tuple(names))
        return None

    # Signal / net declarations: wire/logic/bit/reg or custom_t [range] a, b;
    net_m = re.match(
        r"^(?:wire|tri|trireg|supply0|supply1|uwire|logic|bit|reg)\b(.*)$",
        s,
        flags=re.DOTALL,
    )
    if net_m:
        return _parse_sv_net_decl(net_m.group(1))

    # Custom type net declaration without instantiation parens: e.g. sbr_obi_req_t [Num-1:0] foo, bar;
    if "(" not in s:
        tm = re.match(r"^([A-Za-z_]\w*(?:::[A-Za-z_]\w*)?)\s+(.*)$", s, flags=re.DOTALL)
        if tm and tm.group(1).lower() not in _NON_INST_TYPES:
            return _parse_sv_net_decl(tm.group(2))
        return None

    # Otherwise try module instantiation: mod_type [#(...)] inst_name (...);
    return _parse_sv_instance(s)


def _parse_sv_net_decl(rest: str) -> List[_SvNetItem]:
    s = rest.strip()
    s = re.sub(r"^(?:signed|unsigned)\b\s*", "", s)
    msb_e, lsb_e, tail = _split_first_range(s)
    items: List[_SvNetItem] = []
    for tok in _split_top_level(tail, ","):
        t = re.sub(r"\s*=.*$", "", tok).strip()
        t = re.sub(r"\[.*\]$", "", t).strip()
        if re.fullmatch(r"[A-Za-z_]\w*", t):
            items.append(_SvNetItem(name=t, msb_expr=msb_e, lsb_expr=lsb_e))
    return items


def _parse_sv_instance(s: str) -> Optional[_SvInstanceItem]:
    # Must start with module_type identifier
    tm = re.match(r"^([A-Za-z_]\w*)\b", s)
    if not tm:
        return None
    mtype = tm.group(1)
    if mtype.lower() in _NON_INST_TYPES:
        return None
    idx = tm.end()
    n = len(s)
    while idx < n and s[idx].isspace():
        idx += 1

    params: List[Tuple[str, str]] = []
    if idx < n and s[idx] == "#":
        idx += 1
        while idx < n and s[idx].isspace():
            idx += 1
        if idx >= n or s[idx] != "(":
            return None
        end_p = _balanced_delim(s, idx, "(", ")")
        if end_p == -1:
            return None
        p_inner = s[idx + 1:end_p - 1]
        for pi in _split_top_level(p_inner, ","):
            pm = re.match(r"^\.([A-Za-z_]\w*)\s*\((.*)\)$", pi.strip(), flags=re.DOTALL)
            if pm:
                params.append((pm.group(1), pm.group(2).strip()))
        idx = end_p
        while idx < n and s[idx].isspace():
            idx += 1

    im = re.match(r"^([A-Za-z_]\w*(?:\[[^\]]+\])?)\b", s[idx:])
    if not im:
        return None
    iname = im.group(1)
    idx += im.end()
    while idx < n and s[idx].isspace():
        idx += 1
    if idx >= n or s[idx] != "(":
        return None
    end_c = _balanced_delim(s, idx, "(", ")")
    if end_c == -1:
        return None
    c_inner = s[idx + 1:end_c - 1]
    conns: List[Tuple[str, str]] = []
    pos_idx = 0
    for c in _split_top_level(c_inner, ","):
        cs = c.strip()
        if not cs:
            continue
        if cs == ".*":
            conns.append((".*", ".*"))
            continue
        cm = re.match(r"^\.([A-Za-z_]\w*)(?:\s*\((.*)\))?$", cs, flags=re.DOTALL)
        if cm:
            pin = cm.group(1)
            if cm.group(2) is None:
                # Implicit SystemVerilog named port connection: `.clk_i` == `.clk_i(clk_i)`
                conns.append((pin, pin))
            else:
                conns.append((pin, cm.group(2).strip()))
        else:
            conns.append((f"__pos{pos_idx}__", cs))
            pos_idx += 1
    return _SvInstanceItem(module=mtype, name=iname, params=params, conns=conns)


def _extract_modules(code: str) -> Tuple[Dict[str, _SvModule], List[str]]:
    modules: Dict[str, _SvModule] = {}
    order: List[str] = []
    pos = 0
    n = len(code)
    while pos < n:
        mm = re.search(r"\bmodule\s+([A-Za-z_]\w*)\b", code[pos:])
        if not mm:
            break
        mname = mm.group(1)
        idx = pos + mm.end()
        # Extract imports before #() or ()
        header_scan_end = idx
        imports: List[str] = []
        while True:
            while idx < n and code[idx].isspace():
                idx += 1
            im = re.match(r"import\s+([A-Za-z_]\w*)::\*\s*;", code[idx:])
            if im:
                imports.append(im.group(1))
                idx += im.end()
                continue
            break

        params: List[Tuple[str, str]] = []
        if idx < n and code[idx] == "#":
            idx += 1
            while idx < n and code[idx].isspace():
                idx += 1
            if idx < n and code[idx] == "(":
                end_pp = _balanced_delim(code, idx, "(", ")")
                if end_pp != -1:
                    params = _parse_param_header(code[idx + 1:end_pp - 1])
                    idx = end_pp

        while idx < n and code[idx].isspace():
            idx += 1
        ports: List[_SvPort] = []
        if idx < n and code[idx] == "(":
            end_pl = _balanced_delim(code, idx, "(", ")")
            if end_pl != -1:
                ports = _parse_port_header(code[idx + 1:end_pl - 1])
                idx = end_pl

        while idx < n and code[idx].isspace():
            idx += 1
        if idx < n and code[idx] == ";":
            idx += 1

        # Find endmodule outside strings
        em = re.search(r"\bendmodule\b", code[idx:])
        if not em:
            break
        body_text = code[idx:idx + em.start()]
        body_items_raw = _ModuleBodyCursor(body_text).parse_block_items(set())
        body_items: List[Any] = []
        port_by_name = {p.name: p for p in ports}
        extra_params: List[Tuple[str, str]] = list(params)
        for item in body_items_raw:
            if isinstance(item, _SvPortDeclItem):
                for pn in item.names:
                    existing = port_by_name.get(pn)
                    if existing is not None:
                        existing.direction = item.direction
                        if item.msb_expr is not None:
                            existing.msb_expr = item.msb_expr
                        if item.lsb_expr is not None:
                            existing.lsb_expr = item.lsb_expr
                    else:
                        new_p = _SvPort(
                            name=pn,
                            direction=item.direction,
                            msb_expr=item.msb_expr,
                            lsb_expr=item.lsb_expr,
                        )
                        ports.append(new_p)
                        port_by_name[pn] = new_p
                continue
            if isinstance(item, _SvParamItem):
                extra_params.append((item.name, item.expr))
            body_items.append(item)
        modules[mname] = _SvModule(
            name=mname,
            imports=imports,
            params=extra_params,
            ports=ports,
            body=body_items,
        )
        order.append(mname)
        pos = idx + em.end()
    return modules, order


# ── Signal Name & Bus Index Normalization ────────────────────────────────────

def _normalize_sig_ref(expr: str, env: Dict[str, Any], *, allow_member: bool = True) -> str:
    """Resolve constant array/bit indices in a signal expression (e.g. sig[i] -> sig[0])."""
    e = expr.strip()
    if not e:
        return ""
    if e.startswith("{") and e.endswith("}"):
        return ""
    if _parse_sv_literal(e) is not None:
        return ""
    # Replace [expr] when constant
    def _repl_idx(m: re.Match) -> str:
        inner = m.group(1).strip()
        if ":" in inner:
            p0, p1 = inner.split(":", 1)
            v0 = _eval_int_expr(p0, env)
            v1 = _eval_int_expr(p1, env)
            if v0 is not None and v1 is not None:
                return f"[{v0}:{v1}]"
            return m.group(0)
        v = _eval_int_expr(inner, env)
        return f"[{v}]" if v is not None else m.group(0)

    e = re.sub(r"\[([^\[\]]+)\]", _repl_idx, e)
    if not allow_member and "." in e:
        return ""
    # Strip struct member access like foo.a.addr -> foo
    m_base = re.match(r"^([A-Za-z_]\w*(?:\[\d+(?::\d+)?\])?)(?:\.[A-Za-z_]\w*)*$", e)
    if m_base:
        return m_base.group(1)
    return ""


# ── Elaboration into DesignContext + RtlContextInfo ──────────────────────────

class _UnionFind:
    def __init__(self) -> None:
        self.parent: Dict[str, str] = {}

    def find(self, x: str) -> str:
        if x not in self.parent:
            self.parent[x] = x
            return x
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        # Prefer shorter / shallower hierarchical net names as canonical representative
        if (ra.count("/"), len(ra), ra) <= (rb.count("/"), len(rb), rb):
            self.parent[rb] = ra
        else:
            self.parent[ra] = rb


def elaborate_rtl_fileset(
    fileset: RtlFileset,
    *,
    encoding: str = "auto",
) -> Tuple[DesignContext, RtlContextInfo]:
    """Parse all SV files in ``fileset`` and elaborate hierarchy from ``fileset.top_module``."""
    base_env: Dict[str, Any] = {}
    array_sizes: Dict[str, int] = {}
    defines = dict(fileset.macros)

    all_chunks: List[str] = []
    for fpath in fileset.source_files:
        try:
            raw = read_text_auto(fpath, encoding=encoding)
        except (OSError, InputEncodingError) as exc:
            raise RtlFilesetError(f"cannot read RTL source '{fpath}': {exc}") from exc
        all_chunks.append(_preprocess_sv(raw, defines))

    combined = "\n".join(all_chunks)
    packages_seen = _extract_packages(combined, base_env, array_sizes)
    modules, order = _extract_modules(combined)

    if not order:
        raise RtlFilesetError("no SystemVerilog module declarations found in RTL fileset")
    if fileset.top_module not in modules:
        raise RtlFilesetError(
            f"[IOB-RTL-002] top module '{fileset.top_module}' not found in RTL fileset "
            f"'{fileset.manifest_path}' (available: {', '.join(order[:12])}{'...' if len(order) > 12 else ''}) "
            f"— pass --top <module> or update 'top_module' in the fileset"
        )

    max_iters = int(fileset.generate_strategy.get("max_loop_iterations", 64) or 64)

    ctx = DesignContext(top_module=fileset.top_module)
    ctx.modules = set(order)
    info = RtlContextInfo(
        top_module=fileset.top_module,
        source_files=list(fileset.source_rel_paths),
        packages_seen=packages_seen,
        modules_seen=order,
    )

    uf = _UnionFind()
    raw_pin_nets: List[Tuple[str, str]] = []  # (pin_path, scoped_net)
    raw_scoped_nets: List[Tuple[str, str, Optional[int], Optional[int], str]] = []  # (inst_scope, bare, msb, lsb, scoped_net)

    def _make_mod_env(mod: _SvModule, overrides: Dict[str, int]) -> Dict[str, Any]:
        env = dict(base_env)
        for pname, pexpr in mod.params:
            if pname in overrides:
                env[pname] = overrides[pname]
            else:
                ev = _eval_int_expr(pexpr, env, array_sizes)
                if ev is not None:
                    env[pname] = ev
        for k, v in overrides.items():
            env[k] = v
        return env

    def _eval_range(msb_e: Optional[str], lsb_e: Optional[str], env: Dict[str, Any]) -> Tuple[Optional[int], Optional[int]]:
        if msb_e is None or lsb_e is None:
            return None, None
        mv = _eval_int_expr(msb_e, env, array_sizes)
        lv = _eval_int_expr(lsb_e, env, array_sizes)
        if mv is None or lv is None:
            return None, None
        return mv, lv

    # Pre-populate top ports
    top_mod = modules[fileset.top_module]
    top_overrides: Dict[str, int] = {}
    for pk, pv in fileset.parameters.items():
        if isinstance(pv, bool):
            top_overrides[pk] = int(pv)
        elif isinstance(pv, int):
            top_overrides[pk] = pv
        elif isinstance(pv, str):
            ev = _eval_int_expr(pv, base_env, array_sizes)
            if ev is not None:
                top_overrides[pk] = ev
    top_env = _make_mod_env(top_mod, top_overrides)
    for p in top_mod.ports:
        msb, lsb = _eval_range(p.msb_expr, p.lsb_expr, top_env)
        ctx.ports[p.name] = DesignPort(p.name, p.direction or "inout", msb, lsb)
        uf.find(p.name)

    for mn, svmod in modules.items():
        ctx.module_ports[mn] = [p.name for p in svmod.ports]
        ctx.module_port_dirs[mn] = {p.name: (p.direction or "inout") for p in svmod.ports}
        menv = _make_mod_env(svmod, top_overrides if mn == fileset.top_module else {})
        info.module_port_ranges[mn] = {
            p.name: _eval_range(p.msb_expr, p.lsb_expr, menv) for p in svmod.ports
        }

    def _scoped(mod_scope: str, sig: str) -> str:
        return f"{mod_scope}/{sig}" if mod_scope else sig

    def _elaborate_items(
        mod_scope: str,
        hier_prefix: str,
        items: Sequence[Any],
        env: Dict[str, Any],
        is_generated: bool = False,
    ) -> None:
        for item in items:
            if isinstance(item, _SvParamItem):
                ev = _eval_int_expr(item.expr, env, array_sizes)
                if ev is not None:
                    env[item.name] = ev
                continue

            if isinstance(item, _SvNetItem):
                msb, lsb = _eval_range(item.msb_expr, item.lsb_expr, env)
                sc_name = _scoped(mod_scope, item.name)
                uf.find(sc_name)
                raw_scoped_nets.append((mod_scope, item.name, msb, lsb, sc_name))
                if not mod_scope:
                    ctx.nets[item.name] = (msb, lsb)
                continue

            if isinstance(item, _SvAssignItem):
                lhs_sig = _normalize_sig_ref(item.lhs, env, allow_member=False)
                rhs_sig = _normalize_sig_ref(item.rhs, env, allow_member=False)
                if lhs_sig and rhs_sig:
                    sc_l = _scoped(mod_scope, lhs_sig)
                    sc_r = _scoped(mod_scope, rhs_sig)
                    uf.union(sc_l, sc_r)
                continue

            if isinstance(item, _SvIfGenItem):
                cv = _eval_int_expr(item.cond_expr, env, array_sizes)
                if cv:
                    sub_prefix = (
                        f"{hier_prefix}/{item.then_label}"
                        if (hier_prefix and item.then_label)
                        else (item.then_label or hier_prefix)
                    )
                    _elaborate_items(mod_scope, sub_prefix, item.then_body, dict(env), is_generated=True)
                elif item.else_body:
                    sub_prefix = (
                        f"{hier_prefix}/{item.else_label}"
                        if (hier_prefix and item.else_label)
                        else (item.else_label or hier_prefix)
                    )
                    _elaborate_items(mod_scope, sub_prefix, item.else_body, dict(env), is_generated=True)
                continue

            if isinstance(item, _SvForGenItem):
                s_val = _eval_int_expr(item.init_expr, env, array_sizes)
                e_val = _eval_int_expr(item.limit_expr, env, array_sizes)
                if s_val is None or e_val is None:
                    continue
                stop = e_val + 1 if item.cmp_op == "<=" else e_val
                count = max(0, min(stop - s_val, max_iters))
                for idx_v in range(s_val, s_val + count):
                    loop_env = dict(env)
                    loop_env[item.var_name] = idx_v
                    lbl = f"{item.label}[{idx_v}]" if item.label else f"gen[{idx_v}]"
                    sub_prefix = f"{hier_prefix}/{lbl}" if hier_prefix else lbl
                    _elaborate_items(mod_scope, sub_prefix, item.body, loop_env, is_generated=True)
                continue

            if isinstance(item, _SvInstanceItem):
                inst_path = f"{hier_prefix}/{item.name}" if hier_prefix else item.name
                parent_inst = mod_scope
                ctx.instances[inst_path] = DesignInstance(
                    path=inst_path,
                    name=item.name,
                    module=item.module,
                    parent=parent_inst,
                )
                ctx._instance_leaves.add(item.name)
                if is_generated:
                    info.generated_instances.append(inst_path)

                child_mod = modules.get(item.module)
                # Expand .* connections if child module is known
                resolved_conns: List[Tuple[str, str]] = []
                child_port_names = [p.name for p in child_mod.ports] if child_mod else []
                for pin, expr in item.conns:
                    if pin == ".*" and child_mod:
                        seen_pins = {p0 for p0, _ in item.conns if p0 != ".*"}
                        for cpn in child_port_names:
                            if cpn not in seen_pins:
                                resolved_conns.append((cpn, cpn))
                    elif pin.startswith("__pos") and pin.endswith("__") and child_mod:
                        pidx = int(pin[5:-2])
                        cpin = child_port_names[pidx] if pidx < len(child_port_names) else pin
                        resolved_conns.append((cpin, expr))
                    else:
                        resolved_conns.append((pin, expr))

                for pin, expr in resolved_conns:
                    pin_path = f"{inst_path}/{pin}"
                    ctx.pins.add(pin_path)
                    sig = _normalize_sig_ref(expr, env)
                    if sig:
                        parent_net = _scoped(mod_scope, sig)
                        child_port_net = _scoped(inst_path, pin)
                        uf.union(parent_net, child_port_net)
                        raw_pin_nets.append((pin_path, parent_net))
                        if not mod_scope and sig not in ctx.nets:
                            ctx.nets[sig] = (None, None)

                if child_mod is not None:
                    child_ov: Dict[str, int] = {}
                    for pn, pe in item.params:
                        ev = _eval_int_expr(pe, env, array_sizes)
                        if ev is not None:
                            child_ov[pn] = ev
                    child_env = _make_mod_env(child_mod, child_ov)
                    # Record child's module port ranges as scoped signals in inst_path
                    for cp in child_mod.ports:
                        cmsb, clsb = _eval_range(cp.msb_expr, cp.lsb_expr, child_env)
                        cnet = _scoped(inst_path, cp.name)
                        uf.find(cnet)
                        raw_scoped_nets.append((inst_path, cp.name, cmsb, clsb, cnet))
                    _elaborate_items(inst_path, inst_path, child_mod.body, child_env, is_generated=False)

    _elaborate_items("", "", top_mod.body, top_env, is_generated=False)

    # Finalize canonical union-find nets into DesignContext & RtlContextInfo
    for pin_path, sc_net in raw_pin_nets:
        rep = uf.find(sc_net)
        ctx.pin_nets.setdefault(pin_path, set()).add(rep)
        ctx.net_pins.setdefault(rep, set()).add(pin_path)

    for inst_scope, bare, msb, lsb, sc_net in raw_scoped_nets:
        rep = uf.find(sc_net)
        if msb is not None and lsb is not None:
            ctx.nets[rep] = (msb, lsb)
            ctx.nets.setdefault(bare, (msb, lsb))
        else:
            ctx.nets.setdefault(rep, (None, None))
        if inst_scope:
            info.scoped_nets.setdefault(inst_scope, {})[bare] = (msb, lsb)
            info.scoped_net_map.setdefault(inst_scope, {})[bare] = rep
            if msb is not None and lsb is not None:
                lo, hi = min(lsb, msb), max(lsb, msb)
                if hi - lo < 64:
                    for bi in range(lo, hi + 1):
                        elem_rep = uf.find(_scoped(inst_scope, f"{bare}[{bi}]"))
                        info.scoped_net_map[inst_scope][f"{bare}[{bi}]"] = elem_rep

    return ctx, info


def _clock_name_for_port(port_name: str) -> Tuple[str, float]:
    low = port_name.lower()
    if "jtag" in low or "tck" in low:
        return "clk_jtg", 25.0
    if "ref" in low or "rtc" in low:
        return "clk_rtc", 50.0
    return "clk_sys", 10.0


def _strip_tcl_braces(tok: str) -> str:
    t = tok.strip()
    if len(t) >= 2 and ((t[0] == "{" and t[-1] == "}") or (t[0] == '"' and t[-1] == '"')):
        return t[1:-1].strip()
    return t


def _extract_sdc_clock_specs(
    sdc_paths: Sequence[Path],
    *,
    encoding: str = "auto",
) -> Tuple[Dict[str, Tuple[str, float]], Dict[str, Tuple[str, float]], List[Tuple[str, float, Tuple[str, ...]]]]:
    """Parse supplied SDCs (with Safe-Tcl variable resolution) to extract real create_clock periods."""
    by_port: Dict[str, Tuple[str, float]] = {}
    by_name: Dict[str, Tuple[str, float]] = {}
    all_clocks: List[Tuple[str, float, Tuple[str, ...]]] = []

    seen: Set[Path] = set()
    for sp in sdc_paths:
        resolved = sp.resolve()
        if resolved in seen or not resolved.is_file():
            continue
        seen.add(resolved)
        try:
            text = read_text_auto(resolved, encoding=encoding)
        except (OSError, InputEncodingError) as exc:
            raise RtlFilesetError(f"cannot read SDC '{resolved}': {exc}") from exc
        logical = preprocess_sdc(text)
        expanded = "\n".join(c.text for c in logical)
        for m in re.finditer(r'\bcreate_clock\b([^\n;]*)', expanded):
            body = m.group(1)
            per_m = re.search(r'-period\s+\{?\s*([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)\s*\}?', body)
            if not per_m:
                continue
            period_ns = float(per_m.group(1))
            if period_ns <= 0:
                continue
            name_m = re.search(r'-name\s+(\{[^}]+\}|"[^"]+"|\S+)', body)
            clk_name = _strip_tcl_braces(name_m.group(1)) if name_m else ""
            ports: List[str] = []
            for pm in re.finditer(r'\[(?:get_ports|get_pins|all_inputs)\s*([^\]]*)\]', body):
                raw_ports = pm.group(1).strip().strip("{}")
                for tok in re.split(r'\s+', raw_ports):
                    tok_c = _strip_tcl_braces(tok)
                    if tok_c and not tok_c.startswith("-"):
                        ports.append(tok_c.split("/")[-1])
            if not clk_name and ports:
                clk_name = ports[0]
            if clk_name:
                by_name[clk_name] = (clk_name, period_ns)
            for p_name in ports:
                by_port[p_name] = (clk_name or p_name, period_ns)
            all_clocks.append((clk_name, period_ns, tuple(ports)))
    return by_port, by_name, all_clocks


def _four_scenario_contract(
    drv_port: str,
    rcv_port: str,
    period_ns: float,
    drv_width: Optional[int],
) -> List[Dict[str, Any]]:
    setup_drv = round(period_ns * 0.36, 4)
    setup_rcv = round(period_ns * 0.40, 4)
    ic_setup = round(period_ns * 0.06, 4)
    margin_setup = round(period_ns * 0.05, 4)
    scan_drv = round(period_ns * 0.40, 4)
    scan_rcv = round(period_ns * 0.42, 4)
    hold_drv = round(min(0.4, period_ns * 0.12), 4)
    hold_rcv = round(min(0.35, period_ns * 0.10), 4)
    ic_hold = round(min(0.15, period_ns * 0.05), 4)
    hold_margin = round(min(0.2, period_ns * 0.06), 4)
    scan_hold_drv = round(min(0.3, period_ns * 0.10), 4)
    scan_hold_rcv = round(min(0.25, period_ns * 0.08), 4)
    return [
        {
            "scenario": "functional_ss_slow",
            "mode": "functional",
            "corner": "ss_slow",
            "check": "setup",
            "driver": {"port": drv_port, "output_delay_max_ns": setup_drv},
            "receiver": {"port": rcv_port, "input_delay_max_ns": setup_rcv},
            "interconnect_delay_ns": ic_setup,
            "setup_margin_ns": margin_setup,
        },
        {
            "scenario": "functional_ff_fast",
            "mode": "functional",
            "corner": "ff_fast",
            "check": "hold",
            "driver": {"port": drv_port, "output_delay_min_ns": hold_drv},
            "receiver": {"port": rcv_port, "input_delay_min_ns": hold_rcv},
            "interconnect_delay_ns": ic_hold,
            "hold_margin_ns": hold_margin,
        },
        {
            "scenario": "scan_ss_slow",
            "mode": "scan",
            "corner": "ss_slow",
            "check": "setup",
            "driver": {"port": drv_port, "output_delay_max_ns": scan_drv},
            "receiver": {"port": rcv_port, "input_delay_max_ns": scan_rcv},
            "interconnect_delay_ns": ic_setup,
            "setup_margin_ns": margin_setup,
        },
        {
            "scenario": "scan_ff_fast",
            "mode": "scan",
            "corner": "ff_fast",
            "check": "hold",
            "driver": {"port": drv_port, "output_delay_min_ns": scan_hold_drv},
            "receiver": {"port": rcv_port, "input_delay_min_ns": scan_hold_rcv},
            "interconnect_delay_ns": ic_hold,
            "hold_margin_ns": hold_margin,
        },
    ]


def generate_budget_manifest_from_rtl(
    fileset: RtlFileset,
    *,
    seed_manifest: Optional[Dict[str, Any]] = None,
    sdc_paths: Sequence[str | Path] = (),
    seed_path: Optional[Path] = None,
    clock_periods: Optional[Dict[str, float]] = None,
    pad_block: bool = False,
    encoding: str = "auto",
) -> Tuple[Dict[str, Any], DesignContext, RtlContextInfo]:
    """Elaborate real RTL and synthesize a structural + CDC-classified I/O-budget manifest."""
    ctx, info = elaborate_rtl_fileset(fileset, encoding=encoding)

    explicit_sdcs: List[Path] = [Path(p) for p in sdc_paths]
    seed_base_dir = seed_path.parent if seed_path is not None else Path(".")
    seed_sdcs: List[Path] = []
    if seed_manifest:
        raw_blocks = seed_manifest.get("blocks")
        if isinstance(raw_blocks, dict):
            for bp in raw_blocks.values():
                if isinstance(bp, str) and bp.strip():
                    seed_sdcs.append(seed_base_dir / bp.strip())
        raw_scenarios = seed_manifest.get("scenarios")
        if isinstance(raw_scenarios, dict):
            for sc_obj in raw_scenarios.values():
                if isinstance(sc_obj, dict) and isinstance(sc_obj.get("blocks"), dict):
                    for bp in sc_obj["blocks"].values():
                        if isinstance(bp, str) and bp.strip():
                            seed_sdcs.append(seed_base_dir / bp.strip())

    sdc_by_port, sdc_by_name, sdc_all = _extract_sdc_clock_specs(explicit_sdcs, encoding=encoding)
    seed_sdc_by_port, seed_sdc_by_name, _seed_sdc_all = _extract_sdc_clock_specs(seed_sdcs, encoding=encoding)

    seed_clocks_by_name: Dict[str, Tuple[float, str]] = {}
    if seed_manifest:
        if isinstance(seed_manifest.get("clocks"), dict):
            for ck, cv in seed_manifest["clocks"].items():
                if isinstance(cv, dict) and isinstance(cv.get("period_ns"), (int, float)):
                    seed_clocks_by_name[str(ck)] = (float(cv["period_ns"]), str(cv.get("port", "") or ""))
                elif isinstance(cv, (int, float)):
                    seed_clocks_by_name[str(ck)] = (float(cv), "")
        if isinstance(seed_manifest.get("interfaces"), list):
            for sif in seed_manifest["interfaces"]:
                if isinstance(sif, dict) and sif.get("clock") and isinstance(sif.get("period_ns"), (int, float)):
                    seed_clocks_by_name.setdefault(str(sif["clock"]), (float(sif["period_ns"]), ""))
    for spn, (sck, sc_per) in seed_sdc_by_port.items():
        seed_clocks_by_name.setdefault(sck, (sc_per, spn))
    for sck, (_, sc_per) in seed_sdc_by_name.items():
        seed_clocks_by_name.setdefault(sck, (sc_per, ""))

    cli_clocks = {str(k): float(v) for k, v in (clock_periods or {}).items()}

    clocks: Dict[str, Dict[str, Any]] = {}
    defaulted_clocks: List[str] = []
    manifest_warnings: List[str] = []

    def _is_clock_port(name: str) -> bool:
        """True for real clock ports, not clock enables/gates/muxes.

        SweRV exposes dbg_bus_clk_en / dma_bus_clk_en / ifu_bus_clk_en next to
        the real `clk`; treating enables as clocks multiplied the manifest and
        hid the SDC's 1.75 ns core clock behind a 10 ns default.
        """
        low = name.lower()
        if "clk" not in low and "tck" not in low:
            return False
        return not any(tok in low for tok in (
            "clk_en", "clk_gate", "clk_sel", "clk_mux", "clk_div", "clock_en",
            "clock_gate", "clock_sel", "clock_mux",
        ))

    rtl_clock_ports = [
        (pname, dp)
        for pname, dp in sorted(ctx.ports.items())
        if dp.direction == "input" and _is_clock_port(pname)
    ]

    for pname, _dp in rtl_clock_ports:
        cname, fallback_per = _clock_name_for_port(pname)

        # Tier 2: explicit --sdc
        sdc_match: Optional[Tuple[str, float]] = None
        if pname in sdc_by_port:
            sdc_match = sdc_by_port[pname]
        elif cname in sdc_by_name:
            sdc_match = (cname, sdc_by_name[cname][1])
        elif len(sdc_all) == 1 and len(rtl_clock_ports) == 1:
            sdc_match = (sdc_all[0][0] or cname, sdc_all[0][1])

        if sdc_match and sdc_match[0] and sdc_match[0] not in clocks and (
            cname not in seed_clocks_by_name or sdc_match[0] in seed_clocks_by_name
        ):
            cname = sdc_match[0]

        # Tier 3: seed manifest / seed block SDCs
        seed_match: Optional[Tuple[str, float]] = None
        if cname in seed_clocks_by_name:
            seed_match = (cname, seed_clocks_by_name[cname][0])
        elif pname in seed_sdc_by_port:
            seed_match = seed_sdc_by_port[pname]
        else:
            for sck, (sc_per, sc_port) in seed_clocks_by_name.items():
                if sc_port == pname:
                    seed_match = (sck, sc_per)
                    break

        # Tier 1: explicit CLI --clock-period
        cli_val: Optional[float] = None
        for key in (pname, cname, sdc_match[0] if sdc_match else "", seed_match[0] if seed_match else ""):
            if key and key in cli_clocks:
                cli_val = cli_clocks[key]
                break

        if cli_val is not None:
            resolved_per = cli_val
            source = "cli"
            if sdc_match is not None and abs(sdc_match[1] - resolved_per) > 1e-6:
                manifest_warnings.append(
                    f"Clock '{cname}' period conflict: using {resolved_per:g} ns (cli) "
                    f"instead of {sdc_match[1]:g} ns (sdc)."
                )
            if seed_match is not None and abs(seed_match[1] - resolved_per) > 1e-6:
                manifest_warnings.append(
                    f"Clock '{cname}' period conflict: using {resolved_per:g} ns (cli) "
                    f"instead of {seed_match[1]:g} ns (seed)."
                )
        elif sdc_match is not None:
            resolved_per = sdc_match[1]
            source = "sdc"
            if seed_match is not None and abs(seed_match[1] - resolved_per) > 1e-6:
                manifest_warnings.append(
                    f"Clock '{cname}' period conflict: using {resolved_per:g} ns (sdc) "
                    f"instead of {seed_match[1]:g} ns (seed)."
                )
        elif seed_match is not None:
            if not sdc_match:
                cname = seed_match[0]
            resolved_per = seed_match[1]
            source = "seed"
        else:
            resolved_per = fallback_per
            source = "default_unverified"
            defaulted_clocks.append(cname)
            manifest_warnings.append(
                f"Clock '{cname}' (port '{pname}') defaulted to {resolved_per} ns because no "
                f"--sdc, --clock-period, or seed clock period was provided."
            )

        clocks[cname] = {"period_ns": resolved_per, "port": pname, "period_source": source}

    # Include any SDC clocks not matched by RTL port heuristic (e.g. non-*clk* port names or virtual clocks)
    for sdc_cname, sdc_per, sdc_ports in sdc_all:
        if sdc_cname and sdc_cname not in clocks and not any(
            c.get("port") in sdc_ports for c in clocks.values()
        ):
            eff_per = cli_clocks.get(sdc_cname, sdc_per)
            eff_src = "cli" if sdc_cname in cli_clocks else "sdc"
            clocks[sdc_cname] = {
                "period_ns": eff_per,
                "port": sdc_ports[0] if sdc_ports else "",
                "period_source": eff_src,
            }

    if not clocks:
        if len(cli_clocks) == 1:
            ck, cp = next(iter(cli_clocks.items()))
            clocks[ck] = {"period_ns": cp, "port": "clk_i", "period_source": "cli"}
        elif seed_clocks_by_name:
            ck, (cp, cport) = next(iter(seed_clocks_by_name.items()))
            clocks[ck] = {"period_ns": cp, "port": cport or "clk_i", "period_source": "seed"}
        else:
            clocks["clk_sys"] = {"period_ns": 10.0, "port": "clk_i", "period_source": "default_unverified"}
            defaulted_clocks.append("clk_sys")
            manifest_warnings.append(
                "No RTL clock ports discovered and no --sdc / --clock-period / seed clock provided; "
                "defaulted 'clk_sys' to 10.0 ns (unverified)."
            )

    clock_groups: List[Dict[str, Any]] = []
    if len(clocks) >= 2:
        clock_groups.append({
            "type": "asynchronous",
            "groups": [[cname] for cname in sorted(clocks)],
        })

    rst_sync_insts = [
        i.path for i in ctx.instances.values()
        if "rstgen" in i.module.lower() or "rst_sync" in i.module.lower()
    ]
    resets: List[Dict[str, Any]] = []
    for pname, dp in sorted(ctx.ports.items()):
        low = pname.lower()
        if dp.direction == "input" and ("rst" in low or "reset" in low):
            r_entry: Dict[str, Any] = {"name": pname, "active_low": low.endswith("n") or low.endswith("ni")}
            if rst_sync_insts and "trst" not in low:
                r_entry["synchronizer"] = rst_sync_insts[0]
                r_entry["target_clocks"] = ["clk_sys"] if "clk_sys" in clocks else [next(iter(clocks))]
            elif "trst" in low:
                r_entry["target_clocks"] = ["clk_jtg"] if "clk_jtg" in clocks else [next(iter(clocks))]
            resets.append(r_entry)

    scan_cfg: Dict[str, Any] = {}
    for pname, dp in sorted(ctx.ports.items()):
        low = pname.lower()
        if dp.direction == "input" and any(tok in low for tok in ("testmode", "scan_en", "scan_mode", "test_mode")):
            scan_cfg = {"enable_signal": pname, "functional_value": "0", "scan_value": "1"}
            break

    top_label = f"{fileset.chip.split('_')[-1]}_top" if fileset.chip else ctx.top_module
    blocks: Dict[str, str] = {top_label: f"{top_label}.sdc"}
    inst_to_block: Dict[str, str] = {}
    for ipath, inst in sorted(ctx.instances.items()):
        if not inst.parent:
            bname = inst.module
            if bname not in ("rstgen",):
                blocks.setdefault(bname, f"{bname}.sdc")
                inst_to_block[ipath] = bname
        else:
            ml = inst.module.lower()
            if ml == "obi_uart":
                blocks.setdefault("uart", "uart.sdc")
                inst_to_block[ipath] = "uart"
            elif ml == "obi_sram_shim":
                blocks.setdefault("sram", "sram.sdc")
                inst_to_block[ipath] = "sram"
            elif ml == "dmi_jtag":
                blocks.setdefault("dmi_jtag", "dmi_jtag.sdc")
                inst_to_block[ipath] = "dmi_jtag"

    seed_ifaces: Dict[str, Dict[str, Any]] = {}
    is_template_seed = bool(seed_manifest and seed_manifest.get("is_template"))
    if seed_manifest and isinstance(seed_manifest.get("interfaces"), list) and not is_template_seed:
        for sif in seed_manifest["interfaces"]:
            if isinstance(sif, dict) and sif.get("name"):
                seed_ifaces[str(sif["name"])] = sif

    interfaces: List[Dict[str, Any]] = []
    if seed_ifaces:
        # Preserve discovered blocks & real RTL verification while using seed's scenario contracts when matching
        for if_name, sif in seed_ifaces.items():
            entry = dict(sif)
            blocks.setdefault(str(entry["driver_block"]), f"{entry['driver_block']}.sdc")
            blocks.setdefault(str(entry["receiver_block"]), f"{entry['receiver_block']}.sdc")
            clk_ref = str(entry.get("clock", "") or "")
            if clk_ref in clocks and clocks[clk_ref].get("period_source") in ("cli", "sdc"):
                entry["period_ns"] = clocks[clk_ref]["period_ns"]
            elif "period_ns" not in entry and clk_ref in clocks:
                entry["period_ns"] = clocks[clk_ref]["period_ns"]
            interfaces.append(entry)
    else:
        # Auto-discover inter-block & top-level boundary connections from elaborated RTL nets
        seen_names: Set[str] = set()
        for ipath, bname in sorted(inst_to_block.items()):
            inst = ctx.instances[ipath]
            mdirs = ctx.module_port_dirs.get(inst.module, {})
            for pin_p in sorted(ctx.pins):
                if not pin_p.startswith(ipath + "/"):
                    continue
                leaf = pin_p[len(ipath) + 1:]
                if "/" in leaf:
                    continue
                pdir = mdirs.get(leaf, "")
                if pdir != "output" or any(k in leaf.lower() for k in ("clk", "rst", "irq", "busy", "sync", "oe", "rsp")):
                    continue
                nets = ctx.pin_nets.get(pin_p, set())
                for n in sorted(nets):
                    # Check top-level output port match
                    dp = ctx.ports.get(n)
                    if dp is not None and dp.direction == "output":
                        drv_port = f"{leaf}[*]" if dp.is_bus() else leaf
                        rcv_port = f"{n}[*]" if dp.is_bus() else n
                        clk_n = "clk_jtg" if ("jtag" in n.lower() and "clk_jtg" in clocks) else (
                            "clk_sys" if "clk_sys" in clocks else next(iter(clocks))
                        )
                        per_n = clocks[clk_n]["period_ns"]
                        if_nm = f"{bname}_to_{top_label}_{leaf}"
                        if "txd" in leaf.lower():
                            if_nm = "uart_to_pad"
                        elif "gpio_o" in leaf.lower():
                            if_nm = "gpio_to_pad"
                        elif "td_o" in leaf.lower():
                            if_nm = "jtag_to_pad"
                        if if_nm in seen_names:
                            continue
                        seen_names.add(if_nm)
                        ctype = (
                            "source_synchronous" if clk_n == "clk_jtg"
                            else ("quasi_static" if dp.is_bus() else "control")
                        )
                        if_dict: Dict[str, Any] = {
                            "name": if_nm,
                            "driver_block": bname,
                            "receiver_block": top_label,
                            "clock": clk_n,
                            "period_ns": per_n,
                            "clock_relationship": "synchronous",
                            "crossing_type": ctype,
                            "protocol": "jtag_tck_tdo" if ctype == "source_synchronous" else ("quasi_static" if ctype == "quasi_static" else "2ff"),
                            "owner": "rtl-auto",
                            "rationale": f"Discovered from elaborated RTL pin '{pin_p}' -> top port '{n}'",
                            "scenarios": _four_scenario_contract(drv_port, rcv_port, per_n, None),
                        }
                        if ctype == "quasi_static":
                            if_dict["stability_assumption"] = "Static configuration / infrequent software register updates"
                        interfaces.append(if_dict)
                    # Check peer block inputs on the same net
                    for peer_pin in sorted(ctx.net_pins.get(n, set())):
                        if peer_pin == pin_p or "/" not in peer_pin:
                            continue
                        peer_inst, _, peer_leaf = peer_pin.rpartition("/")
                        if peer_inst not in inst_to_block or inst_to_block[peer_inst] == bname:
                            continue
                        rb = inst_to_block[peer_inst]
                        p_inst_obj = ctx.instances[peer_inst]
                        rdir = ctx.module_port_dirs.get(p_inst_obj.module, {}).get(peer_leaf, "")
                        if rdir != "input":
                            continue
                        if_nm = "croc_to_user" if (bname == "croc_domain" and rb == "user_domain") else f"{bname}_to_{rb}_{leaf}"
                        if if_nm in seen_names:
                            continue
                        seen_names.add(if_nm)
                        if_clk = "clk_sys" if "clk_sys" in clocks else next(iter(clocks))
                        if_per = clocks[if_clk]["period_ns"]
                        interfaces.append({
                            "name": if_nm,
                            "driver_block": bname,
                            "receiver_block": rb,
                            "clock": if_clk,
                            "period_ns": if_per,
                            "clock_relationship": "synchronous",
                            "crossing_type": "data",
                            "protocol": "valid_ready",
                            "valid_ready": True,
                            "data_width": 32,
                            "owner": "rtl-auto",
                            "rationale": f"Discovered from elaborated RTL net '{n}' ({pin_p} -> {peer_pin})",
                            "scenarios": _four_scenario_contract(leaf, peer_leaf, if_per, 32),
                        })

    pad_block_used = False
    if not interfaces and (pad_block or is_template_seed):
        primary_clk = "clk_sys" if "clk_sys" in clocks else next(iter(clocks))
        primary_per = float(clocks[primary_clk]["period_ns"])
        data_in: List[Tuple[str, Any]] = []
        data_out: List[Tuple[str, Any]] = []
        for pname, dp in sorted(ctx.ports.items()):
            low = pname.lower()
            if any(tok in low for tok in ("clk", "tck", "rst", "reset", "testmode", "scan_en", "scan_mode", "test_mode")):
                continue
            if dp.direction == "input":
                data_in.append((pname, dp))
            elif dp.direction == "output":
                data_out.append((pname, dp))
        if data_in or data_out:
            pad_block_used = bool(pad_block)
            if pad_block_used:
                blocks = {top_label: f"{top_label}.sdc", "pad_ring": "pad_ring.sdc"}
            else:
                blocks["pad_ring"] = "pad_ring.sdc"
            if data_in:
                rep_in, rep_dp = data_in[0]
                pat_in = f"{rep_in}[*]" if rep_dp.is_bus() else rep_in
                in_width = (
                    abs(rep_dp.msb - rep_dp.lsb) + 1
                    if (rep_dp.is_bus() and rep_dp.msb is not None and rep_dp.lsb is not None)
                    else 1
                )
                in_iface: Dict[str, Any] = {
                    "name": f"pad_to_{top_label}",
                    "driver_block": "pad_ring",
                    "receiver_block": top_label,
                    "clock": primary_clk,
                    "period_ns": primary_per,
                    "clock_relationship": "synchronous",
                    "crossing_type": "data" if rep_dp.is_bus() else "control",
                    "protocol": "valid_ready" if rep_dp.is_bus() else "2ff",
                    "owner": "rtl-pad-block",
                    "rationale": (
                        f"Flat-design external pad-ring input boundary on '{top_label}' "
                        f"(representative port '{pat_in}')"
                    ),
                    "scenarios": _four_scenario_contract(pat_in, pat_in, primary_per, in_width),
                }
                if rep_dp.is_bus():
                    in_iface["valid_ready"] = True
                    in_iface["data_width"] = in_width
                interfaces.append(in_iface)
            if data_out:
                rep_out, rep_odp = data_out[0]
                pat_out = f"{rep_out}[*]" if rep_odp.is_bus() else rep_out
                out_width = (
                    abs(rep_odp.msb - rep_odp.lsb) + 1
                    if (rep_odp.is_bus() and rep_odp.msb is not None and rep_odp.lsb is not None)
                    else 1
                )
                out_iface: Dict[str, Any] = {
                    "name": f"{top_label}_to_pad",
                    "driver_block": top_label,
                    "receiver_block": "pad_ring",
                    "clock": primary_clk,
                    "period_ns": primary_per,
                    "clock_relationship": "synchronous",
                    "crossing_type": "data" if rep_odp.is_bus() else "control",
                    "protocol": "valid_ready" if rep_odp.is_bus() else "2ff",
                    "owner": "rtl-pad-block",
                    "rationale": (
                        f"Flat-design external pad-ring output boundary on '{top_label}' "
                        f"(representative port '{pat_out}')"
                    ),
                    "scenarios": _four_scenario_contract(pat_out, pat_out, primary_per, out_width),
                }
                if rep_odp.is_bus():
                    out_iface["valid_ready"] = True
                    out_iface["data_width"] = out_width
                interfaces.append(out_iface)
            if pad_block_used:
                manifest_warnings.append(
                    f"Opt-in --pad-block mode active for flat top module '{ctx.top_module}': "
                    f"'pad_ring' represents external chip I/O assumptions, not an internal RTL sub-block."
                )

    if not interfaces:
        if pad_block:
            raise RtlFilesetError(
                f"[IOB-SCHEMA] --pad-block requested for top module '{ctx.top_module}', but no external "
                f"input/output data ports were resolved (found {len(ctx.ports)} total ports). "
                f"Verify top module name (--top) and RTL port declarations, or supply interfaces via --seed <manifest.json>."
            )
        raise RtlFilesetError(
            f"[IOB-SCHEMA] RTL auto-discovery found no block-to-pad or block-to-block interfaces "
            f"in top module '{ctx.top_module}' (flat design or no inter-block hierarchy resolved). "
            f"Copy and customize rta/examples/budget_demo/flat_seed_template.json with --seed <manifest.json>, "
            f"or pass --pad-block to synthesize opt-in 'pad_ring' boundary pseudo-block interfaces."
        )

    enable_cdc_default = bool(seed_manifest and seed_manifest.get("cdc_validation") is True)
    payload: Dict[str, Any] = {
        "chip": fileset.chip or ctx.top_module,
        "cdc_validation": enable_cdc_default,
        "clocks": clocks,
        "clock_groups": clock_groups,
        "resets": resets,
        "scan": scan_cfg,
        "blocks": blocks,
        "scenarios": {
            "functional_ss_slow": {"mode": "functional", "corner": "ss_slow", "check": "setup"},
            "functional_ff_fast": {"mode": "functional", "corner": "ff_fast", "check": "hold"},
            "scan_ss_slow": {"mode": "scan", "corner": "ss_slow", "check": "setup"},
            "scan_ff_fast": {"mode": "scan", "corner": "ff_fast", "check": "hold"},
        },
        "interfaces": interfaces,
    }
    if pad_block_used:
        payload["pad_block_mode"] = True
    if defaulted_clocks:
        payload["defaulted_clock_periods"] = True
        payload["defaulted_clocks"] = defaulted_clocks
    if manifest_warnings:
        payload["warnings"] = manifest_warnings
    return payload, ctx, info

