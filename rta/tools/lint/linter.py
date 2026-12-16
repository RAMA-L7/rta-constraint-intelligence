"""
SDC Linter — Format, reorganize, and clean up SDC constraint files.

Usage:
    from linter import lint_sdc
    result = lint_sdc(sdc_text)
    print(result.formatted_text)

CLI:
    sdc-tools lint input.sdc                    # formatted to stdout
    sdc-tools lint input.sdc --fix              # overwrite in-place
    sdc-tools lint input.sdc --output out.sdc   # write to file
    sdc-tools lint input.sdc --check            # exit 1 if not lint-clean
"""

import re
from dataclasses import dataclass, field
from typing import List, Tuple, Optional

try:
    from rta.engine.preprocess.text_io import read_text_auto
except ImportError:  # pragma: no cover
    from text_io import read_text_auto


# ── Section ordering ────────────────────────────────────────────────────────────

SECTION_ORDER = [
    "header",
    "design_context",  # N-7: `current_design` establishes design context FIRST
    "variables",        # N-7: Tcl `set NAME value` definitions come FIRST
    "sdc_version",
    "units",
    "clocks",
    "generated_clocks",
    "clock_attributes",
    "clock_groups",
    "io_constraints",
    "false_paths",
    "multicycle_paths",
    "max_min_delay",
    "case_analysis",
    "disable_timing",
    "design_rules",
    "operating_conditions",
    "timing_derate",
    "wire_load",
    "ideal_network",
    "power",
    "dft",
    "dont_use",
    "other",
]

# SDC command → category mapping
COMMAND_CATEGORY: dict[str, str] = {
    "current_design":         "design_context",  # N-7: must precede every constraint
    "variables":              "variables",   # N-7: bare `set NAME value` (assigned in _classify_line)
    "set_sdc_version":        "sdc_version",
    "set_units":              "units",
    "create_clock":           "clocks",
    "create_generated_clock": "generated_clocks",
    "set_clock_latency":      "clock_attributes",
    "set_clock_transition":   "clock_attributes",
    "set_clock_uncertainty":  "clock_attributes",
    "set_clock_jitter":       "clock_attributes",
    "set_propagated_clock":   "clock_attributes",
    "set_clock_gating_check": "clock_attributes",
    "set_clock_groups":       "clock_groups",
    "set_input_delay":        "io_constraints",
    "set_output_delay":       "io_constraints",
    "set_driving_cell":       "io_constraints",
    "set_input_transition":   "io_constraints",
    "set_drive":              "io_constraints",
    "set_load":               "io_constraints",
    "set_false_path":         "false_paths",
    "set_multicycle_path":    "multicycle_paths",
    "set_max_delay":          "max_min_delay",
    "set_min_delay":          "max_min_delay",
    "set_case_analysis":      "case_analysis",
    "set_disable_timing":     "disable_timing",
    "set_max_fanout":         "design_rules",
    "set_max_transition":     "design_rules",
    "set_max_capacitance":    "design_rules",
    "set_min_capacitance":    "design_rules",
    "set_max_area":           "design_rules",
    "set_operating_conditions": "operating_conditions",
    "set_timing_derate":      "timing_derate",
    "set_wire_load_mode":     "wire_load",
    "set_wire_load_model":    "wire_load",
    "set_ideal_network":      "ideal_network",
    "set_max_dynamic_power":  "power",
    "set_max_leakage_power":  "power",
    "set_min_pulse_width":    "power",
    "set_dont_use":           "dont_use",
    "set_dont_touch":         "dont_use",
    "group_path":             "other",
    "set_voltage":            "other",
    "create_voltage_area":    "other",
}

SECTION_LABELS: dict[str, str] = {
    "design_context":     "Design Context",
    "variables":          "Variable Definitions",
    "sdc_version":        "SDC Version",
    "units":              "Units",
    "clocks":             "Clock Definitions",
    "generated_clocks":   "Generated Clock Definitions",
    "clock_attributes":   "Clock Attributes",
    "clock_groups":       "Clock Groups (CDC)",
    "io_constraints":     "I/O Constraints",
    "false_paths":        "False Paths",
    "multicycle_paths":   "Multicycle Paths",
    "max_min_delay":      "Max / Min Delay",
    "case_analysis":      "Case Analysis",
    "disable_timing":     "Disable Timing Arcs",
    "design_rules":       "Design Rule Constraints",
    "operating_conditions": "Operating Conditions",
    "timing_derate":      "Timing Derate (AOCV)",
    "wire_load":          "Wire Load Models",
    "ideal_network":      "Ideal Networks / Reset",
    "power":              "Power Constraints",
    "dft":                "DFT / Scan",
    "dont_use":           "Don't-Use / Don't-Touch Cells",
    "other":              "Other Constraints",
}

# Commands whose continuation lines start with whitespace
_MULTI_LINE_COMMANDS = {
    "set_false_path", "set_multicycle_path", "set_max_delay", "set_min_delay",
    "set_input_delay", "set_output_delay", "set_driving_cell",
    "set_load", "set_case_analysis", "set_disable_timing",
    "create_clock", "create_generated_clock", "set_clock_groups",
}


# ── Data classes ────────────────────────────────────────────────────────────────

@dataclass
class SdcLine:
    """A single line from an SDC file with its classification."""
    raw: str
    category: str = "other"
    is_comment: bool = False
    is_blank: bool = False
    is_section_header: bool = False
    is_continuation: bool = False
    command: str = ""


@dataclass
class LintResult:
    """Result of linting an SDC file."""
    original_text: str
    formatted_text: str = ""
    issues: List[str] = field(default_factory=list)
    line_count_original: int = 0
    line_count_formatted: int = 0
    warnings: int = 0
    fixed: int = 0


# ── Line parsing ────────────────────────────────────────────────────────────────

_COMMAND_RE = re.compile(r'^\s*(current_design|set\s+\w+|set_\w+|create_\w+|group_\w+)\b')

def _classify_line(raw: str) -> SdcLine:
    """Classify a single SDC line."""
    stripped = raw.strip()
    line = SdcLine(raw=raw)

    if not stripped:
        line.is_blank = True
        return line

    if stripped.startswith("#"):
        line.is_comment = True
        return line

    if stripped.startswith("\\") or raw.startswith("  ") or raw.startswith("\t"):
        line.is_continuation = True
        return line
    # Treat leading - as continuation only for indented arguments
    # (not standalone commands that start with a flag)
    if stripped.startswith("-") and raw.startswith("  "):
        line.is_continuation = True
        return line

    m = _COMMAND_RE.match(stripped)
    if m:
        cmd = m.group(1).replace(" ", "_")  # normalize "set sdc_version" → "set_sdc_version"
        line.command = cmd
        line.category = COMMAND_CATEGORY.get(cmd, "other")
        # N-7 remediation: a bare Tcl variable assignment (`set NAME …`) is a
        # DEFINITION, not an SDC constraint. It must never be categorized as
        # "other" and pushed to the end of the file — downstream commands
        # reference the variable, so moving the definition behind them breaks
        # Tcl evaluation order. A dedicated "variables" section emitted before
        # all constraints keeps definition-before-use.
        if (re.match(r"^set\s+[A-Za-z_]\w*\s+", stripped)
                and not stripped.startswith("set_")
                and cmd not in COMMAND_CATEGORY):
            # `set sdc_version 2.2` is a real SDC command (normalized to
            # `set_sdc_version`), not a Tcl variable binding — only a bare
            # `set NAME value` whose normalized form is NOT a known SDC
            # command is treated as a variable definition.
            line.category = "variables"
            line.command = "variables"
    else:
        line.category = "other"

    return line


def _parse_lines(text: str) -> List[SdcLine]:
    """Parse all lines of an SDC file."""
    lines = []
    for raw in text.splitlines(keepends=False):
        line = _classify_line(raw)
        # Detect continuation lines (indented lines after multi-line commands)
        if line.is_continuation and lines:
            lines[-1].is_continuation = True
            # Actually: continuation means the PREVIOUS line continues
            # We want to group them together
        lines.append(line)
    return lines


# ── Formatting ──────────────────────────────────────────────────────────────────

def _categorize_lines(
    lines: List[SdcLine],
) -> Tuple[dict[str, List[SdcLine]], List[SdcLine], bool]:
    """Group lines by category.

    Returns (categories, leading_comments, order_locked).

    N-7 remediation: ``order_locked`` is True when the file's constraint
    commands depend on definitions that reordering would move behind their
    uses — then the formatter must keep the ORIGINAL command order (it may
    only normalize whitespace) because moving ``set`` (variable definitions)
    or ``current_design`` behind the commands that reference them changes
    Tcl evaluation semantics (the formatted file can stop evaluating).
    """
    categories: dict[str, List[SdcLine]] = {}
    leading_comments: List[SdcLine] = []
    in_leading = True

    # ── Dataflow scan over logical command order (N-7) ─────────────────
    # Track $VAR definitions in file order; any command that references a
    # variable BEFORE its defining `set` (or `current_design` appearing after
    # a command that needs design context) locks the original order.
    defined: set = set()
    order_locked = False
    seen_current_design = False
    for line in lines:
        if line.is_comment or line.is_blank or line.is_continuation:
            continue
        cmd_text = line.raw.strip()
        if not cmd_text:
            continue
        used = set(re.findall(r"\$([A-Za-z_][A-Za-z0-9_]*)", cmd_text))
        if used - defined:
            # A variable is referenced before definition in file order —
            # reordering would be unsafe (and Tcl would already fail; the
            # formatter must not make it worse by moving the definition even
            # further away).
            order_locked = True
        m = re.match(r"set\s+([A-Za-z_][A-Za-z0-9_]*)\b", cmd_text)
        if m and not cmd_text.startswith("set_"):
            defined.add(m.group(1))
        if cmd_text.startswith("current_design"):
            seen_current_design = True
    # `current_design` must stay ahead of every command: if it appears at all,
    # lock order when it is not already the very first command.
    if seen_current_design:
        first_cmd = next((l.raw.strip() for l in lines
                          if not l.is_comment and not l.is_blank
                          and not l.is_continuation and l.raw.strip()), "")
        if not first_cmd.startswith("current_design"):
            order_locked = True

    for line in lines:
        if in_leading and (line.is_comment or line.is_blank):
            leading_comments.append(line)
            continue
        in_leading = False

        if line.is_comment or line.is_blank or line.is_continuation:
            continue

        cat = line.category
        if cat not in categories:
            categories[cat] = []
        categories[cat].append(line)

        # Collect trailing comment that follows this command
        # (handled by joining approach below)

    return categories, leading_comments, order_locked


def _assemble_formatted(
    categories: dict[str, List[SdcLine]],
    leading_comments: List[SdcLine],
    original_lines: List[str],
    order_locked: bool = False,
) -> str:
    """Assemble the formatted SDC text from categorized lines.

    N-7 remediation: when ``order_locked`` is set (reordering would change
    Tcl evaluation semantics) the commands are emitted in ORIGINAL file order
    under their existing structure — only whitespace-safe normalization is
    applied. N-8 remediation: the banner is only added when the text does not
    already carry one, so repeated lint passes are idempotent.
    """
    output: List[str] = []

    if order_locked:
        # Preserve original command order (semantics safety) but still
        # normalize: strip trailing whitespace, normalize blank runs. A banner
        # left by a previous (unlocked) pass is preserved verbatim — stripping
        # it would make pass 2 differ from pass 1 and re-add it on pass 3
        # (oscillation); keeping it makes every pass a fixed point.
        return _normalize_whitespace(original_lines)

    # Leading comments (existing header). N-8: banner/section-header comment
    # lines produced by a PREVIOUS lint pass are dropped (wherever they sit in
    # the leading run) so a second pass does not accrete another banner block.
    # Genuine user header comments are preserved.
    def _is_banner(comment_raw: str) -> bool:
        s = comment_raw.strip()
        return (s == BANNER_LINE or s == BANNER_TITLE
                or s.startswith("# ── "))

    leading_comments = [c for c in leading_comments
                        if not (c.raw.strip() and _is_banner(c.raw))]
    _emitted_header = False
    for c in leading_comments:
        if c.raw.strip():
            output.append(c.raw)
            _emitted_header = True
    if not _emitted_header and output and output[-1] == "":
        output.pop()   # no header survived; avoid double blank before banner

    output.append("")
    output.append(BANNER_LINE)
    output.append(BANNER_TITLE)
    output.append(BANNER_LINE)
    output.append("")

    # Build index of original line content by looking up original text
    # We want to preserve original text for each command, including continuations
    original_by_cmd: dict[str, List[str]] = {}
    _command_start_re = re.compile(r'^\s*(current_design|set\s+\w+|set_\w+|create_\w+|group_\w+)\b')

    i = 0
    while i < len(original_lines):
        line_text = original_lines[i]
        stripped = line_text.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        m = _command_start_re.match(stripped)
        if m:
            cmd = m.group(1).replace(" ", "_")
            # Collect the full command including backslash continuations
            full_line = line_text.rstrip()
            i += 1
            while i < len(original_lines) and original_lines[i].rstrip().endswith("\\"):
                full_line += " " + original_lines[i].strip().lstrip("\\").strip()
                i += 1
            if cmd not in original_by_cmd:
                original_by_cmd[cmd] = []
            original_by_cmd[cmd].append(full_line)
        else:
            i += 1

    for section in SECTION_ORDER:
        lines_in_section = categories.get(section, [])
        if not lines_in_section:
            continue

        label = SECTION_LABELS.get(section, section.replace("_", " ").title())
        output.append("")
        output.append(f"# ── {label} {'─' * max(2, 50 - len(label))}")
        output.append("")

        for sdc_line in lines_in_section:
            cmd = sdc_line.command
            # Use original text if available
            if cmd in original_by_cmd and original_by_cmd[cmd]:
                orig = original_by_cmd[cmd].pop(0)
                output.append(orig)
            else:
                output.append(sdc_line.raw.rstrip())

    output.append("")
    return "\n".join(output)


# N-8 remediation: exact banner markers, so a second lint pass recognizes the
# file as already formatted instead of accreting another banner block.
BANNER_LINE = "# ═══════════════════════════════════════════════════════════════"
BANNER_TITLE = "#  SDC Lint — Reorganized Constraint File"


def _normalize_whitespace(lines: List[str]) -> str:
    """Whitespace-only normalization preserving command order (N-7 safety mode).

    Idempotence (N-8) note: banner lines and section headers from a previous
    pass are NOT stripped here. Stripping them changed the text on the first
    safety-mode pass (the pass that locked the order re-emits the input nearly
    verbatim, so it would delete the banner a previous unlocked pass added and
    then re-add it on the next pass — oscillation). Instead: this mode leaves
    comment lines exactly as-is; because the pass itself adds no banner, the
    output is a fixed point from the second pass on for text already carrying
    a banner, and comment-free whitespace normalization is stable otherwise.
    """
    out: List[str] = [line.rstrip() for line in lines]
    # Collapse a blank run to one blank — but never remove a blank that sits
    # between two comment lines (that blank separates a banner from a header;
    # removing it makes pass 1 differ from pass 2 which sees no banner).
    collapsed: List[str] = []
    blank_run = 0
    for line in out:
        if not line.strip():
            blank_run += 1
            if blank_run > 1:
                continue
        else:
            blank_run = 0
        collapsed.append(line)
    return "\n".join(collapsed) + "\n"


def _count_issues(
    lines: List[str],
) -> Tuple[List[str], int]:
    """Check for common SDC issues and count warnings."""
    issues: List[str] = []
    warnings = 0

    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        # Check for trailing whitespace
        if line != line.rstrip():
            issues.append(f"Line {i}: Trailing whitespace")
            warnings += 1

        # Check for tabs
        if "\t" in line:
            issues.append(f"Line {i}: Contains tab character")
            warnings += 1

        # Check for long lines (>120 chars)
        if len(line) > 120:
            issues.append(f"Line {i}: Line too long ({len(line)} chars, max 120)")
            warnings += 1

    return issues, warnings


# ── Main lint function ──────────────────────────────────────────────────────────

def lint_sdc(text: str, fix: bool = True) -> LintResult:
    """Lint an SDC file: detect issues and optionally reformat.

    Args:
        text: Raw SDC text.
        fix: If True, generate formatted text. If False, only detect issues.

    Returns:
        LintResult with issues, warnings count, and optionally formatted text.
    """
    result = LintResult(original_text=text)
    lines = text.splitlines(keepends=False)
    result.line_count_original = len(lines)

    # Detect issues
    issues, warnings = _count_issues(lines)
    result.issues = issues
    result.warnings = warnings

    if fix:
        parsed = [_classify_line(l) for l in lines]
        categories, leading_comments, order_locked = _categorize_lines(parsed)
        fmt = _assemble_formatted(categories, leading_comments, lines,
                                  order_locked=order_locked)
        result.formatted_text = fmt
        result.line_count_formatted = len(fmt.splitlines())

        # Count lines that changed
        orig_clean = [l.rstrip() for l in lines if l.strip() and not l.strip().startswith("#")]
        fmt_clean = [l.rstrip() for l in fmt.splitlines() if l.strip() and not l.strip().startswith("#")]
        if orig_clean != fmt_clean:
            result.fixed = 1  # at minimum, reorganized

    return result


def lint_sdc_file(
    filepath: str,
    fix: bool = True,
    output_path: Optional[str] = None,
    encoding: str = "auto",
) -> LintResult:
    """Lint an SDC file on disk. Optionally write formatted output."""
    text = read_text_auto(filepath, encoding=encoding)

    result = lint_sdc(text, fix=fix)

    if fix and result.formatted_text:
        out = output_path or filepath
        with open(out, "w", encoding="utf-8") as f:
            f.write(result.formatted_text)

    return result
