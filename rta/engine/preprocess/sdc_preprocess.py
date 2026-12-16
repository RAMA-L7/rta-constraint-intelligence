"""
Shared SDC/Tcl lexical preprocessing.

Normalizes raw SDC text so all consumers (checker, converter, clock relations,
etc.) interpret the same logical commands instead of each module maintaining its
own regexes over raw text.

Provides:
  - preprocess_sdc()   : comment stripping + backslash-newline joining + provenance
  - LogicalCommand     : (text, start_line, end_line) dataclass
  - parse_number()     : full numeric literal parsing (incl. scientific notation)
  - NUM_PATTERN        : regex fragment used by consumers for -flag <number>
  - parse_collection() : braced / bracketed Tcl collection → list of names
  - Bounded Tcl scalar variable support: ``set NAME VALUE`` assignments with
    order-aware ``$NAME`` / ``${NAME}`` substitution

Scope is deliberately limited to verified lexical requirements. This is NOT a
Tcl interpreter. Only plain scalar ``set`` assignments are evaluated; no
procedures, expressions, command substitution, or file/exec access.
"""

import re
from dataclasses import dataclass

# ── Numeric literals ──────────────────────────────────────────────────────────
# Covers: 10, 10.0, 0.25, .25, 2.5e-1, 1e-3, 1E+2, -0.25 (all forms used by SDC)
_NUM_FRAG = r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?'
NUM_PATTERN = _NUM_FRAG
_NUM_RE = re.compile(_NUM_FRAG)
_FLAG_NUM_RE = re.compile(r'(-\w+)\s+(' + _NUM_FRAG + r')')


def parse_number(text: str) -> float:
    """Parse the first complete numeric literal in ``text`` (or 0.0 if none).

    Handles integer, decimal, and scientific-notation forms. ``2.5e-1`` → 0.25.
    """
    m = _NUM_RE.search(text)
    return float(m.group(0)) if m else 0.0


def extract_flag_numbers(text: str):
    """Return list of (flag, value) pairs for every '-flag <number>' in text.

    e.g. '-setup 100.0 -hold 50.0' → [('-setup', 100.0), ('-hold', 50.0)].
    Values are parsed with full numeric semantics (scientific notation safe).
    """
    out = []
    for fm in _FLAG_NUM_RE.finditer(text):
        flag = fm.group(1)
        try:
            out.append((flag, float(fm.group(2))))
        except ValueError:
            continue
    return out


# ── Bounded Tcl scalar variables ─────────────────────────────────────────────
# Supported subset (documented in PHASE4 report):
#   set NAME VALUE            scalar assignment (NAME = [A-Za-z_][A-Za-z0-9_]*)
#   $NAME  /  ${NAME}         substitution, order-aware, only for known names
# NOT supported: expressions, arrays, namespaces, procs, command substitution.
# Unresolved $TOKENS are preserved verbatim so downstream rules can flag them.
_VAR_NAME = r'[A-Za-z_][A-Za-z0-9_]*'
# Matches $NAME or ${NAME} (longest identifier wins, so $CLK2 != $CLK + '2')
_VAR_REF = re.compile(r'\$(' + _VAR_NAME + r'|\{' + _VAR_NAME + r'\})')
# Only the bare Tcl 'set' command (not set_input_delay, set_clock_groups, ...)
_SET_CMD = re.compile(r'^set\s+(' + _VAR_NAME + r')\s+(.+?)\s*$')


def _clean_set_value(value: str) -> str:
    """Strip one layer of surrounding braces or double quotes from a set value.

    ``{core clk}`` → ``core clk``; ``"2.5e-1"`` → ``2.5e-1``; ``2.5`` → ``2.5``.
    """
    v = value.strip()
    if len(v) >= 2 and ((v[0] == '{' and v[-1] == '}') or (v[0] == '"' and v[-1] == '"')):
        return v[1:-1].strip()
    return v


def _substitute_vars(text: str, env: dict) -> str:
    r"""Substitute ``$NAME``/``${NAME}`` in ``text`` using ``env``.

    Follows Tcl substitution rules for the supported subset:
      - ``$`` inside ``{...}`` braces is literal (braces suppress substitution).
      - ``$`` inside double quotes IS substituted (as in Tcl).
      - A backslash escapes the next char (``\$`` is a literal dollar).
      - Unknown names are left untouched (deterministic, no silent 0/empty).
    """
    out: list = []
    if '$' not in text:          # fast path — no variables in this command
        return text
    i, n = 0, len(text)
    brace_depth = 0
    in_quote = None              # None | '"' | "'" — braces inside quotes are literal
    while i < n:
        ch = text[i]
        if ch == '\\' and i + 1 < n:
            out.append(text[i:i + 2])
            i += 2
            continue
        if in_quote:
            # Inside double/single quotes: braces are literal characters and
            # '\' escapes were already consumed above; '$' IS still substituted
            # (Tcl substitutes variables inside double-quoted strings).
            if ch == in_quote:
                in_quote = None
                out.append(ch)
                i += 1
                continue
            if ch == '$':
                m = _VAR_REF.match(text, i)
                if m:
                    name = m.group(1)
                    if name.startswith('{'):
                        name = name[1:-1]
                    if name in env:
                        out.append(env[name])
                        i += m.end() - m.start()
                        continue
            out.append(ch)
            i += 1
            continue
        if ch in ('"', "'"):
            in_quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == '{':
            brace_depth += 1
            out.append(ch)
            i += 1
            continue
        if ch == '}':
            brace_depth = max(brace_depth - 1, 0)
            out.append(ch)
            i += 1
            continue
        if ch == '$' and brace_depth == 0:
            m = _VAR_REF.match(text, i)
            if m:
                name = m.group(1)
                if name.startswith('{'):
                    name = name[1:-1]
                if name in env:
                    out.append(env[name])
                    i += m.end() - m.start()
                    continue
        out.append(ch)
        i += 1
    return ''.join(out)


def _resolve_variables(commands: list) -> list:
    """Order-aware bounded Tcl scalar variable + expression resolution.

    Walks commands in file order; a ``set NAME VALUE`` assignment only affects
    subsequent commands. ``set`` commands are kept in the output (they are inert
    to the SDC consumers) so provenance and line numbers are preserved.

    After variable substitution, every ``[expr ...]`` whose operands are fully
    resolved is evaluated with Tcl arithmetic semantics and replaced by its
    value (the original expression is retained as a diagnostic for provenance).
    A command whose expression cannot be resolved (unknown variable, unsupported
    function) keeps its original text and carries an explicit diagnostic, so
    consumers can mark it TCL_EXECUTION_REQUIRED instead of inventing values.
    """
    env: dict = {}
    resolved: list = []
    for cmd in commands:
        new_text = _substitute_vars(cmd.text, env)
        m = _SET_CMD.match(new_text)
        if m:
            env[m.group(1)] = _clean_set_value(m.group(2))
        diags = list(cmd.diagnostics or [])
        new_text, ok, reason = _resolve_exprs(new_text, env)
        if not ok:
            diags.append(
                f"[expr] could not be evaluated without a Tcl interpreter: {reason} — "
                f"the command needs Tcl execution; no value was guessed")
        elif "[expr" in cmd.text and new_text != cmd.text:
            # Keep provenance of what was evaluated (deterministic evidence).
            for orig_expr in re.findall(r"\[\s*expr\s+[^\]]*\]", cmd.text):
                diags.append(f"[expr] evaluated: {orig_expr}")
        resolved.append(LogicalCommand(new_text, cmd.start_line, cmd.end_line, diags))
    return resolved


# ── Bounded Tcl expression evaluation ─────────────────────────────────────
# Remediation F-01/N-1: a bounded, side-effect-free evaluator for the Tcl
# ``[expr ...]`` forms that occur in real SDCs (arithmetic over numeric
# literals, previously-resolved $VARS, parentheses, unary minus, and the
# numeric helper functions Tcl provides). It implements Tcl's operator
# precedence (quotient/remainder bind like multiplication; comparison is
# non-associative like C, but SDC expressions never chain comparisons) and
# Tcl's numeric semantics: ``/`` is double division, ``%`` and integer ``/``
# follow Tcl's operand-promotion rules (all-integer operands keep integer
# arithmetic; any double promotes the result to double).
#
# An expression that cannot be evaluated (unknown variable, unsupported
# function, syntax error) raises _TclExprError so the caller can leave the
# command verbatim and mark it TCL_EXECUTION_REQUIRED — no number is ever
# invented. This is intentionally NOT a general Tcl interpreter: no command
# substitution inside expressions, no string functions, no file/exec access.

class _TclExprError(Exception):
    """Raised when a bounded [expr] cannot be evaluated without Tcl."""


_EXPR_FUNCS_1 = {
    "double": float,
    "int": lambda x: int(x),
    "round": lambda x: float(round(x)),
    "abs": abs,
    "sqrt": lambda x: x ** 0.5,
    "sin": None, "cos": None, "tan": None,
    "log": None, "exp": None,
}

# Token model: numbers, names, operators, parens.
# NOTE: a signed number is only recognized as such when it cannot be a binary
# operator position — the parser handles unary +/-, so the token regex matches
# unsigned numeric literals and leaves +/- to the operator branch (except when
# the previous token is an operator or '(' / ',' — handled in the tokenizer
# below via a sign-follows-operator rule).
_EXPR_UNSIGNED_NUM = r'(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?'
_EXPR_TOKEN = re.compile(r"\s*(?:(?P<num>" + _EXPR_UNSIGNED_NUM
                         + r")|(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
                         r"|(?P<op><=|>=|==|!=|&&|\|\||[-+*/%()<>!?:,]))")

def _tcl_expr_eval(expr: str, env: dict) -> str:
    """Evaluate a bounded Tcl expression string; returns its Tcl string form.

    ``env`` carries the already-resolved scalar variables (name → string).
    Raises _TclExprError for anything outside the supported subset.
    """
    import math  # local import: only needed when transcendental funcs appear

    tokens: list = []
    pos, n = 0, len(expr)
    expect_operand = True   # after an operator, '(' or ',', a sign belongs to the operand
    while pos < n:
        if expr[pos].isspace():
            pos += 1
            continue
        m = _EXPR_TOKEN.match(expr, pos)
        if not m or m.end() == pos:
            raise _TclExprError(f"unsupported character in expression: {expr[pos]!r}")
        pos = m.end()
        if m.group("num") is not None:
            txt = m.group("num")
            tokens.append(("num", float(txt) if any(c in txt for c in ".eE") else int(txt)))
            expect_operand = False
        elif m.group("name") is not None:
            name = m.group("name")
            if name in env:
                val = env[name].strip()
                try:
                    tokens.append(("num", float(val) if any(c in val for c in ".eE") else int(val)))
                except ValueError:
                    raise _TclExprError(f"variable {name!r} is not numeric ({val!r})")
            elif name in ("double", "int", "round", "abs", "sqrt", "sin",
                          "cos", "tan", "log", "exp", "pow", "min", "max", "true", "false"):
                tokens.append(("name", name))
            else:
                raise _TclExprError(f"unknown identifier {name!r} in expression")
            expect_operand = False
        else:
            op = m.group("op")
            if op in ("+", "-") and expect_operand:
                # Sign belongs to the following numeric literal (Tcl unary +/-).
                m2 = re.match(r"\s*(" + _NUM_FRAG + r")", expr[pos:])
                if m2 and m2.group(1)[0] in "+-":
                    txt = m2.group(1)
                    pos += m2.end()
                    tokens.append(("num", float(txt) if any(c in txt for c in ".eE") else int(txt)))
                    expect_operand = False
                    continue
            tokens.append(("op", op))
            expect_operand = op in ("(", ",", "!") or op in ("+", "-") and expect_operand
    if not tokens:
        raise _TclExprError("empty expression")

    p = [0]

    def peek():
        return tokens[p[0]] if p[0] < len(tokens) else (None, None)

    def take():
        t = peek()
        p[0] += 1
        return t

    def parse_ternary():
        cond = parse_or()
        if peek() == ("op", "?"):
            take()
            a = parse_ternary()
            if peek() != ("op", ":"):
                raise _TclExprError("expected ':' in ?: expression")
            take()
            b = parse_ternary()
            return a if cond else b
        return cond

    def parse_or():
        left = parse_and()
        while peek() == ("op", "||"):
            take()
            right = parse_and()
            left = 1 if (_truthy(left) or _truthy(right)) else 0
        return left

    def parse_and():
        left = parse_cmp()
        while peek() == ("op", "&&"):
            take()
            right = parse_cmp()
            left = 1 if (_truthy(left) and _truthy(right)) else 0
        return left

    def parse_cmp():
        left = parse_add()
        while peek()[0] == "op" and peek()[1] in ("<", ">", "<=", ">=", "==", "!="):
            _, op = take()
            right = parse_add()
            if op == "<":
                left = 1 if left < right else 0
            elif op == ">":
                left = 1 if left > right else 0
            elif op == "<=":
                left = 1 if left <= right else 0
            elif op == ">=":
                left = 1 if left >= right else 0
            elif op == "==":
                left = 1 if left == right else 0
            else:
                left = 1 if left != right else 0
        return left

    def parse_add():
        left = parse_mul()
        while peek()[0] == "op" and peek()[1] in ("+", "-"):
            _, op = take()
            right = parse_mul()
            left = left + right if op == "+" else left - right
        return left

    def parse_mul():
        left = parse_unary()
        while peek()[0] == "op" and peek()[1] in ("*", "/", "%"):
            _, op = take()
            right = parse_unary()
            if op == "*":
                left = left * right
            elif op == "/":
                if right == 0:
                    raise _TclExprError("divide by zero")
                # Tcl: integer / integer is integer division (floor toward
                # -inf per Tcl 8.5+), any double operand promotes to double.
                if isinstance(left, int) and isinstance(right, int):
                    left = left // right
                else:
                    left = left / right
            else:
                if right == 0:
                    raise _TclExprError("divide by zero")
                if isinstance(left, int) and isinstance(right, int):
                    left = left - right * (left // right)   # Tcl: sign of divisor
                else:
                    left = math.fmod(left, right)
        return left

    def parse_unary():
        kind, val = peek()
        if kind == "op" and val == "-":
            take()
            return -parse_unary()
        if kind == "op" and val == "+":
            take()
            return parse_unary()
        if kind == "op" and val == "!":
            take()
            return 0 if _truthy(parse_unary()) else 1
        return parse_atom()

    def parse_atom():
        kind, val = take()
        if kind == "num":
            return val
        if kind == "name":
            if val in ("true", "false"):
                return 1 if val == "true" else 0
            if peek() != ("op", "("):
                raise _TclExprError(f"function {val!r} requires parentheses")
            take()
            args = [parse_ternary()]
            while peek() == ("op", ","):
                take()
                args.append(parse_ternary())
            if peek() != ("op", ")"):
                raise _TclExprError("expected ')' after function arguments")
            take()
            if val in ("double", "int", "round", "abs"):
                if len(args) != 1:
                    raise _TclExprError(f"{val}() takes one argument")
                return _EXPR_FUNCS_1[val](args[0])
            if val in ("sqrt", "sin", "cos", "tan", "log", "exp"):
                if len(args) != 1:
                    raise _TclExprError(f"{val}() takes one argument")
                fn = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos,
                      "tan": math.tan, "log": math.log, "exp": math.exp}[val]
                return fn(args[0])
            if val == "pow":
                if len(args) != 2:
                    raise _TclExprError("pow() takes two arguments")
                return args[0] ** args[1]
            if val in ("min", "max"):
                return (min if val == "min" else max)(args)
            raise _TclExprError(f"unsupported function {val!r}")
        if kind == "op" and val == "(":
            inner = parse_ternary()
            if peek() != ("op", ")"):
                raise _TclExprError("missing closing parenthesis")
            take()
            return inner
        raise _TclExprError(f"unexpected token {val!r}")

    result = parse_ternary()
    if p[0] != len(tokens):
        raise _TclExprError(f"trailing tokens in expression: {tokens[p[0]:]}")

    # Tcl number formatting: integers stay integers; doubles print via repr
    # with at least one decimal when integral (Tcl prints 5.0 as "5.0").
    if isinstance(result, float):
        if result == int(result) and abs(result) < 1e15:
            return f"{result:.1f}"
        return repr(result)
    return str(result)


def _truthy(v):
    return bool(v) and v != 0


_EXPR_RE = re.compile(r"\[\s*expr\s+(.*?)(?:\](?![^\[]*\]))")

def _resolve_exprs(text: str, env: dict):
    """Evaluate every ``[expr ...]`` in ``text`` over ``env`` (resolved vars).

    Returns (new_text, ok: bool, failure_reason: str|None). On any failure the
    original text is returned unchanged and ``ok`` is False — the caller must
    mark the command TCL_EXECUTION_REQUIRED rather than guess a value.
    """
    if "expr" not in text:
        return text, True, None
    m = _EXPR_RE.search(text)
    if not m:
        return text, True, None
    inner = m.group(1).strip().rstrip(']').strip()
    try:
        value = _tcl_expr_eval(inner, env)
    except _TclExprError as e:
        return text, False, str(e)
    except Exception as e:  # defensive: never crash the pipeline
        return text, False, f"{type(e).__name__}: {e}"
    new_text = text[:m.start()] + value + text[m.end():]
    # Nested/repeated exprs: recurse until none remain (bounded at 8).
    if "expr" in new_text and new_text != text:
        for _ in range(8):
            new_text, ok, reason = _resolve_exprs(new_text, env)
            if not ok:
                return text, False, reason
            if "expr" not in new_text:
                break
    return new_text, True, None


# ── Tcl collections ───────────────────────────────────────────────────────
_GET_CLOCK_PAT = re.compile(r'\[(?:get_clocks|get_ports|get_pins|get_cells)\s+([^\]]*)\]')


def parse_collection(text: str):
    """Parse a Tcl collection token into a list of names.

    Handles: ``clk_a`` → ['clk_a']; ``{clk_a clk_b}`` → ['clk_a','clk_b'];
    ``[get_clocks {clk_a clk_b}]`` → ['clk_a','clk_b'];
    ``[get_clocks clk_a]`` → ['clk_a'].
    """
    inner = text.strip()
    m = _GET_CLOCK_PAT.search(inner)
    if m:
        inner = m.group(1).strip()
    if inner.startswith('{') and inner.endswith('}'):
        inner = inner[1:-1]
    return [tok for tok in inner.split() if tok]


# ── Logical command model ─────────────────────────────────────────────────────

@dataclass
class LogicalCommand:
    """One logical SDC command with original source provenance."""
    text: str       # command text (comments removed, continuations joined)
    start_line: int  # 1-based first physical line
    end_line: int    # 1-based last physical line
    diagnostics: list = None  # lexical diagnostics attached during preprocessing

    def __post_init__(self):
        if self.diagnostics is None:
            self.diagnostics = []


def _preprocess_static(text: str) -> tuple:
    """Split raw SDC text into raw LogicalCommands and return (commands, has_lexical_error)."""
    commands: list = []
    cur_buf: list = []
    cur_start: int = 0
    in_brace = 0
    in_bracket = 0
    open_brace_line = 0   # physical line where the current { ... } span opened
    open_bracket_line = 0  # physical line where the current [ ... ] span opened
    open_quote_line = 0    # physical line where the current " ... " span opened
    in_quote = False       # inside an unterminated double quote (Tcl: quotes span lines)
    dangling_cont = False  # a continuation backslash is pending when EOF hits
    has_lexical_error = False

    lines = text.split('\n')
    for idx, raw in enumerate(lines):
        lineno = idx + 1
        line = raw
        # ── Track brace/bracket depth across the physical line ─────────────
        # (used only to decide whether '#' is a comment; braces can span lines)
        stripped = line.lstrip()
        if stripped.startswith('#') and in_brace == 0 and in_bracket == 0:
            # Full-line comment terminates the current logical command.
            if cur_buf:
                commands.append(LogicalCommand(
                    ' '.join(cur_buf).strip(), cur_start, lineno - 1))
                cur_buf, cur_start = [], 0
            dangling_cont = False
            continue

        # Remove comments on this physical line (respecting braces/brackets),
        # then detect continuation on the cleaned line so a backslash that
        # precedes a trailing comment is not mistaken for a continuation.
        cleaned = _strip_line_comment(line, in_brace, in_bracket)
        # Track double-quote state across physical lines (Tcl quotes may span
        # newlines). M07: an unterminated quote previously produced NO lexical
        # diagnostic, so a file Tcl cannot evaluate was reported as merely
        # SDC-006 (missing object) instead of a syntax error.
        was_in_quote = in_quote
        in_quote = _scan_quotes(cleaned, in_quote, in_brace)
        if in_quote and not was_in_quote and open_quote_line == 0:
            open_quote_line = lineno
        cont = bool(re.search(r'\\\s*$', cleaned))

        if not cur_buf:
            cur_start = lineno
        # Per Tcl rule 9, a backslash-newline is replaced by a single space:
        # drop the trailing backslash (and any trailing whitespace) when the
        # line is a continuation line.
        cleaned = cleaned.rstrip()
        if cont:
            cleaned = cleaned.rstrip('\\')
        cur_buf.append(cleaned.strip())
        dangling_cont = cont

        # Update depth after collecting tokens (opening/closing chars).
        in_brace += cleaned.count('{') - cleaned.count('}')
        in_bracket += cleaned.count('[') - cleaned.count(']')
        # Remember the physical line where the current unbalanced span opened.
        if in_brace > 0 and open_brace_line == 0:
            open_brace_line = lineno
        if in_bracket > 0 and open_bracket_line == 0:
            open_bracket_line = lineno
        in_brace = max(in_brace, 0)
        in_bracket = max(in_bracket, 0)

        if cont and in_brace == 0 and in_bracket == 0 and not in_quote:
            continue

        # Command boundary: logical command ends at a non-continued line when
        # we are not inside an open brace/bracket/quote (a Tcl newline inside
        # an open quote is part of the word, so the command has not ended).
        if not cont and in_brace == 0 and in_bracket == 0 and not in_quote:
            commands.append(LogicalCommand(
                ' '.join(cur_buf).strip(), cur_start, lineno))
            cur_buf, cur_start = [], 0
            open_brace_line = 0
            open_bracket_line = 0
            open_quote_line = 0
            dangling_cont = False

    if cur_buf:
        diags = []
        if in_bracket > 0:
            diags.append(
                f"unclosed '[' opened at line {open_bracket_line} — the bracket "
                f"never closes, so lines {open_bracket_line}..{len(lines)} were "
                f"merged into this command; add the missing ']'")
        if in_brace > 0:
            diags.append(
                f"unclosed '{{' opened at line {open_brace_line} — the brace "
                f"never closes, so lines {open_brace_line}..{len(lines)} were "
                f"merged into this command; add the missing '}}'")
        if in_quote:
            diags.append(
                f"unterminated '\"' opened at line {open_quote_line} — the "
                f"double quote never closes, so lines {open_quote_line}.."
                f"{len(lines)} were merged into this command; add the missing '\"'")
        if dangling_cont and not in_brace and not in_bracket and not in_quote:
            diags.append(
                f"dangling backslash continuation at line {len(lines)} — the "
                f"line ends with '\\' but the file ends; the command is incomplete")
        if diags:
            has_lexical_error = True
        commands.append(LogicalCommand(
            ' '.join(cur_buf).strip(), cur_start, len(lines), diags))

    commands = [c for c in commands if c.text.strip()]
    return commands, has_lexical_error


# ── Safe Tcl interpreter preprocessor (tkinter.Tcl) ──────────────────────────

_TCL_SDC_COMMANDS = (
    "create_clock",
    "create_generated_clock",
    "set_input_delay",
    "set_output_delay",
    "set_false_path",
    "set_multicycle_path",
    "set_max_delay",
    "set_min_delay",
    "set_clock_groups",
    "set_clock_uncertainty",
    "set_clock_latency",
    "set_driving_cell",
    "set_load",
    "set_case_analysis",
    "set_disable_timing",
    "group_path",
    "set_units",
    "set_operating_conditions",
    "set_wire_load_model",
    "set_wire_load_mode",
    "set_propagated_clock",
    "set_ideal_network",
    "set_max_transition",
    "set_max_capacitance",
    "set_max_fanout",
    "set_min_capacitance",
    "set_timing_derate",
    "reset_timing_derate",
    "set_clock_sense",
    "set_sense",
    "set_data_check",
    "set_clock_transition",
    "set_input_transition",
    "set_fanout_load",
    "set_port_fanout_number",
    "set_max_area",
    "set_max_time_borrow",
    "set_dont_touch",
    "set_dont_use",
    "set_resistance",
    "set_logic_one",
    "set_logic_zero",
    "set_logic_dc",
    "set_max_dynamic_power",
    "set_max_leakage_power",
    "set_voltage",
    "create_voltage_area",
    "set_level_shifter",
    "set_isolation",
    "set_sdc_version",
    "sdc_version",
)

_TCL_QUERY_COMMANDS = (
    "get_ports",
    "get_pins",
    "get_cells",
    "get_nets",
    "get_clocks",
    "all_inputs",
    "all_outputs",
    "all_clocks",
    "all_registers",
    "all_cells",
    "all_nets",
    "all_fanin",
    "all_fanout",
    "get_lib_cells",
    "get_lib_pins",
    "get_libs",
    "get_designs",
    "filter_collection",
    "sizeof_collection",
    "add_to_collection",
    "remove_from_collection",
    "get_attribute",
    "get_property",
)

_TCL_REMOVED_COMMANDS = (
    "open", "exec", "socket", "file", "load", "source",
    "cd", "pwd", "glob", "exit", "fconfigure", "chan",
    "encoding", "unload", "puts", "read", "gets", "close",
    "flush", "seek", "tell", "eof", "interp", "package",
    "after", "vwait", "update", "auto_load",
)

_TCL_CONTROL_RE = re.compile(
    r"(?:^|[;\[\{])\s*(?:foreach|if|while|for|switch|proc)\b"
)
_TCL_UNSAFE_RE = re.compile(
    r"(?:^|[;\[\{])\s*(?:exec|open|eval|source|file|socket|load)\b"
)


def _is_balanced_bracket_call(s: str) -> bool:
    """Return True when ``s`` is a single balanced ``[...]`` invocation."""
    if not (s.startswith("[") and s.endswith("]")):
        return False
    depth = 0
    for i, ch in enumerate(s):
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0 and i < len(s) - 1:
                return False
    return depth == 0


def _format_tcl_arg(arg: str) -> str:
    """Format a Tcl argument back into clean SDC syntax."""
    if arg == "":
        return "{}"
    if _is_balanced_bracket_call(arg):
        return arg
    if any(ch.isspace() for ch in arg) or any(ch in arg for ch in ('"', '$', ';')):
        depth = 0
        balanced = True
        for ch in arg:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth < 0:
                    balanced = False
                    break
        if balanced and depth == 0 and not arg.endswith("\\"):
            return "{" + arg + "}"
        escaped = (
            arg.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("$", "\\$")
            .replace("[", "\\[")
            .replace("]", "\\]")
        )
        return f'"{escaped}"'
    return arg


def _extract_tcl_frame_lines(tcl, slave: str, phys_lines: list) -> tuple:
    """Resolve (start_line, end_line) in the top-level script via ``info frame``."""
    try:
        depth = int(tcl.call(slave, "eval", "info frame"))
    except Exception:
        return 1, 1

    chosen = None
    for k in range(depth - 1, 0, -1):
        try:
            raw_dict = tcl.call(slave, "eval", f"info frame {k}")
            items = tcl.splitlist(raw_dict)
            info = {items[i]: items[i + 1] for i in range(0, len(items) - 1, 2)}
        except Exception:
            continue
        if info.get("type") == "eval" and info.get("level") == "0":
            chosen = info
            break
        if chosen is None and info.get("type") in ("eval", "source"):
            chosen = info

    if not chosen:
        return 1, 1
    try:
        start_line = max(1, int(chosen.get("line", "1")))
    except ValueError:
        start_line = 1
    cmd_src = chosen.get("cmd", "")
    end_line = start_line + cmd_src.count("\n")
    idx = start_line - 1
    while 0 <= idx < len(phys_lines) - 1 and phys_lines[idx].rstrip().endswith("\\"):
        idx += 1
        end_line = max(end_line, idx + 1)
    return start_line, min(end_line, max(1, len(phys_lines)))


def _fallback_with_diag(text: str, diag: str) -> list:
    """Fall back to bounded static preprocessing while attaching a diagnostic."""
    raw_cmds, _ = _preprocess_static(text)
    resolved = _resolve_variables(raw_cmds)
    if resolved:
        first = resolved[0]
        diags = list(first.diagnostics or [])
        diags.append(diag)
        resolved[0] = LogicalCommand(first.text, first.start_line, first.end_line, diags)
        return resolved
    return [LogicalCommand("", 1, 1, [diag])]


def expand_tcl_sdc(text: str) -> list:
    """Evaluate SDC Tcl control flow in a sandboxed ``tkinter.Tcl`` interpreter.

    Creates a ``-safe`` Tcl slave interpreter with unsafe I/O/process commands
    removed, registers trace stubs for SDC commands and pass-through stubs for
    object queries, and records each emitted command with its physical source
    line range ``(start_line, end_line)``.

    Falls back gracefully to static regex/bounded preprocessing (attaching a
    diagnostic) if ``tkinter.Tcl`` is unavailable or raises ``TclError``.
    """
    try:
        import tkinter
    except Exception as exc:
        return _fallback_with_diag(
            text,
            f"Tcl safe-eval unavailable ({type(exc).__name__}: {exc}); fell back to static preprocessing",
        )

    norm_text = text.replace("\r\n", "\n").replace("\r", "\n")
    phys_lines = norm_text.split("\n")
    emitted: list = []
    slave = "_rta_safe_sdc"

    try:
        tcl = tkinter.Tcl()
    except Exception as exc:
        return _fallback_with_diag(
            text,
            f"Tcl safe-eval unavailable ({type(exc).__name__}: {exc}); fell back to static preprocessing",
        )

    try:
        tcl.eval(f"interp create -safe {slave}")
        tcl.eval(f"interp limit {slave} commands -value 50000")
        tcl.eval(f"interp recursionlimit {slave} 200")
        tcl.call(
            slave,
            "eval",
            "foreach _c {" + " ".join(_TCL_REMOVED_COMMANDS) + "} "
            "{if {[llength [info commands $_c]]} {rename $_c \"\"}}",
        )

        def make_sdc_stub(cmd_name: str):
            def _stub(*args):
                start_line, end_line = _extract_tcl_frame_lines(tcl, slave, phys_lines)
                formatted = " ".join([cmd_name] + [_format_tcl_arg(a) for a in args])
                emitted.append(LogicalCommand(formatted, start_line, end_line))
                return ""
            return _stub

        def make_query_stub(cmd_name: str):
            def _stub(*args):
                if not args:
                    return f"[{cmd_name}]"
                formatted = " ".join(_format_tcl_arg(a) for a in args)
                return f"[{cmd_name} {formatted}]"
            return _stub

        def current_design_stub(*args):
            if not args:
                return "[current_design]"
            start_line, end_line = _extract_tcl_frame_lines(tcl, slave, phys_lines)
            formatted = " ".join(["current_design"] + [_format_tcl_arg(a) for a in args])
            emitted.append(LogicalCommand(formatted, start_line, end_line))
            return ""

        def sdc_version_trace(*_args):
            try:
                val = tcl.call(slave, "eval", "set sdc_version")
            except Exception:
                return ""
            start_line, end_line = _extract_tcl_frame_lines(tcl, slave, phys_lines)
            emitted.append(
                LogicalCommand(f"set sdc_version {_format_tcl_arg(str(val))}", start_line, end_line)
            )
            return ""

        for cmd_name in _TCL_SDC_COMMANDS:
            cb_name = f"_rta_sdc_{cmd_name}"
            tcl.createcommand(cb_name, make_sdc_stub(cmd_name))
            tcl.eval(f"interp alias {slave} {cmd_name} {{}} {cb_name}")

        for q_name in _TCL_QUERY_COMMANDS:
            cb_name = f"_rta_qry_{q_name}"
            tcl.createcommand(cb_name, make_query_stub(q_name))
            tcl.eval(f"interp alias {slave} {q_name} {{}} {cb_name}")

        tcl.createcommand("_rta_sdc_current_design", current_design_stub)
        tcl.eval(f"interp alias {slave} current_design {{}} _rta_sdc_current_design")

        tcl.createcommand("_rta_sdc_version_trace", sdc_version_trace)
        tcl.eval(f"interp alias {slave} _rta_sdc_version_trace {{}} _rta_sdc_version_trace")
        tcl.call(slave, "eval", "trace add variable sdc_version write _rta_sdc_version_trace")

        tcl.call(slave, "eval", norm_text)
        return emitted
    except Exception as exc:
        return _fallback_with_diag(
            text,
            f"Tcl safe-eval failed ({type(exc).__name__}: {exc}); fell back to static preprocessing",
        )
    finally:
        try:
            tcl.eval(f"if {{[interp exists {slave}]}} {{interp delete {slave}}}")
        except Exception:
            pass


def preprocess_sdc(text: str, tcl_eval: bool = True) -> list:
    """Split raw SDC text into logical commands.

    Steps (per Tcl(n) rules 9/10):
      1. Strip comments. A '#' begins a comment only at the start of a command
         (start of line, or after whitespace/';'). '#' inside braces or square
         brackets is literal. Trailing inline comments are removed.
      2. Join backslash-newline continuations into one logical command (a
         backslash-newline is replaced by a single space).
      3. Attach start/end physical-line provenance to every logical command.
      4. When ``tcl_eval`` is True and Tcl control flow (``foreach``, ``if``,
         ``while``, ``for``, ``switch``, ``proc``) or an unresolved ``[expr ...]``
         is detected, evaluate via ``expand_tcl_sdc`` in a sandboxed Tcl interp.

    Returns a list of LogicalCommand. A blank result list means "no commands".

    Lexical diagnostics (``LogicalCommand.diagnostics``): when the file ends
    inside an unclosed Tcl bracket/brace (or with a dangling backslash
    continuation), the affected logical command carries an explicit diagnostic
    naming the opening line so the malformed construct is never silently
    merged away. This mirrors Tcl(n) rule 10: an unclosed bracket/brace is a
    syntax error, and the preprocessor reports it instead of hiding it.
    """
    commands, has_lexical_error = _preprocess_static(text)
    resolved = _resolve_variables(commands)
    if not tcl_eval or has_lexical_error:
        return resolved

    needs_tcl = False
    for cmd in resolved:
        if _TCL_CONTROL_RE.search(cmd.text) or _TCL_UNSAFE_RE.search(cmd.text):
            needs_tcl = True
            break
        if "[expr" in cmd.text or any(
            "[expr] could not be evaluated" in d for d in (cmd.diagnostics or [])
        ):
            needs_tcl = True
            break

    if needs_tcl:
        return expand_tcl_sdc(text)
    return resolved


def collect_diagnostics(commands) -> list:
    """Return every lexical diagnostic attached to a preprocessed command set.

    A convenience for consumers that want to surface preprocessing issues
    (e.g. an unclosed bracket at EOF) without threading diagnostics through
    each analysis module.
    """
    out: list = []
    for c in commands:
        out.extend(c.diagnostics or [])
    return out


_SYNTAX_DIAG_TOKENS = (
    "unclosed",
    "unterminated",
    "dangling backslash",
    "could not be evaluated",
    "unsafe command",
)


def collect_syntax_errors(commands) -> list:
    """Return genuine lexical/evaluation error diagnostics (excluding benign `[expr] evaluated:` notes)."""
    return [
        d for d in collect_diagnostics(commands)
        if any(tok in d.lower() for tok in _SYNTAX_DIAG_TOKENS)
    ]


def _scan_quotes(line: str, in_quote: bool, brace_depth: int) -> bool:
    """Return the double-quote state after scanning one physical line.

    Tracks an unterminated ``"`` across lines (Tcl quotes may span newlines).
    Quotes inside a ``{...}`` region are literal, so they do not toggle state.
    Backslash escapes the next character.
    """
    depth = brace_depth
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if ch == '\\' and i + 1 < n:
            i += 2
            continue
        if in_quote:
            if ch == '"':
                in_quote = False
        elif ch == '{':
            depth += 1
        elif ch == '}':
            depth = max(depth - 1, 0)
        elif ch == '"' and depth <= 0:
            in_quote = True
        i += 1
    return in_quote


def _strip_line_comment(line: str, in_brace: int, in_bracket: int) -> str:
    """Remove a trailing Tcl comment from a physical line.

    '#' starts a comment when it appears at the start of the command or after
    whitespace (and not inside braces/brackets/quotes). Returns the cleaned line.
    """
    depth_brace = in_brace
    depth_bracket = in_bracket
    in_quote = None   # None | '"' | "'" — a quote char inside which '#' is literal
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if in_quote:
            if ch == '\\' and i + 1 < n:   # skip escaped char
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
        elif ch in ('"', "'"):
            in_quote = ch
        elif ch == '{':
            depth_brace += 1
        elif ch == '}':
            depth_brace = max(depth_brace - 1, 0)
        elif ch == '[':
            depth_bracket += 1
        elif ch == ']':
            depth_bracket = max(depth_bracket - 1, 0)
        elif ch == '#' and depth_brace == 0 and depth_bracket == 0:
            # Comment if at start of command or preceded by whitespace/';'.
            if i == 0 or line[i - 1] in ' \t;':
                return line[:i].rstrip()
        i += 1
    return line


def logical_text(text: str) -> str:
    """Return joined logical-command text (one command per line).

    Includes bounded Tcl variable substitution (order-aware).
    """
    return '\n'.join(c.text for c in preprocess_sdc(text))


def find_line(commands: list, needle: str) -> int:
    """Return the original start line of the logical command containing needle.

    Returns 0 if not found (matching the checker's unknown-line convention).
    """
    for c in commands:
        if needle in c.text:
            return c.start_line
    return 0
