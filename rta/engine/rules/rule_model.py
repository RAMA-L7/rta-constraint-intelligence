"""Shared Rule dataclass for SDC, diff, and I/O-budget registries."""

from dataclasses import dataclass


@dataclass
class Rule:
    """One check/rule/diagnostic definition."""

    code: str           # e.g. "SDC-001", "CHG-FP-001", "IOB-001"
    severity: str       # "error" | "warning" | "info" | "fatal"
    short_name: str     # short label, e.g. "Missing Clock Definition"
    description: str    # what the check detects
    why_matters: str    # real engineering impact
    fix: str            # how to fix it
    reference_url: str  # external docs (empty string if none)
    module: str         # which module produces this code
    added_version: str  # when this rule was introduced
