"""One real fixture per advanced rule (SDC-150..157).

Each fixture under ``samples/advanced_rules/`` must trigger exactly the rule it
is named after, so the advanced rules stay demonstrable and regression-guarded.
Netlist-dependent rules (SDC-151/152/153) ship a matching ``.v`` file.
"""

import json
from pathlib import Path

import pytest

from checker import check_sdc
from design_context import parse_verilog

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "samples" / "advanced_rules"

CASES = [
    ("SDC-150_missing_rationale.sdc", None),
    ("SDC-151_reset_unconstrained.sdc", "SDC-151_reset_unconstrained.v"),
    ("SDC-152_blanket_false_path.sdc", "SDC-151_reset_unconstrained.v"),
    ("SDC-153_sync_input_unconstrained.sdc", "SDC-153_sync_input_unconstrained.v"),
    ("SDC-154_scan_without_mode.sdc", None),
    ("SDC-155_scan_blanket_false_path.sdc", None),
    ("SDC-156_advanced_node_flat_derate.sdc", None),
    ("SDC-157_derate_methodology_mix.sdc", None),
]


@pytest.mark.parametrize("sdc_name,netlist_name", CASES)
def test_advanced_rule_fixture_triggers_its_rule(sdc_name, netlist_name):
    expected = sdc_name.split("_")[0]
    sdc_text = (FIXTURES / sdc_name).read_text(encoding="utf-8")

    context = None
    if netlist_name:
        netlist_text = (FIXTURES / netlist_name).read_text(encoding="utf-8")
        outcome = parse_verilog(netlist_text, top="top")
        assert not outcome.errors, outcome.errors
        context = outcome.context
        assert context is not None

    result = check_sdc(sdc_text, context=context)
    codes = {i.code for i in list(result.errors) + list(result.warnings) + list(result.info)}
    assert expected in codes, f"{sdc_name}: expected {expected}, got {sorted(codes)}"


def test_advanced_rule_fixtures_are_all_covered():
    """Every SDC-15x fixture on disk is listed in CASES (no orphan fixtures)."""
    on_disk = sorted(p.name for p in FIXTURES.glob("SDC-15*.sdc"))
    listed = sorted(c[0] for c in CASES)
    assert on_disk == listed
