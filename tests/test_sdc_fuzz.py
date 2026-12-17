"""Deterministic fuzzing of the SDC checker.

The checker must never raise on arbitrary input: malformed SDC is normal user
input and has to come back as findings (or an empty result), never a traceback.
Mutations are seeded so every failure is reproducible.
"""

import random

import pytest

from checker import check_sdc

BASE = """\
set sdc_version 2.2
set_units -time ns -capacitance pF
create_clock -name clk -period 10 [get_ports clk]
set_clock_uncertainty -setup 0.15 [get_clocks clk]
set_input_delay 1.0 -clock clk [remove_from_collection [all_inputs] [get_ports clk]]
set_output_delay 1.0 -clock clk [all_outputs]
set_false_path -from [get_ports rst_n]
set_multicycle_path 2 -setup -from [get_ports a] -to [get_ports b]
set_max_fanout 20 [all_inputs]
set_propagated_clock [get_clocks clk]
"""


def _mutations(seed: int = 20261217, count: int = 40):
    rng = random.Random(seed)
    cases = []
    for _ in range(count):
        text = BASE
        op = rng.choice(["truncate", "dup", "inject", "number", "brackets", "unicode", "line", "null"])
        if op == "truncate":
            text = text[: rng.randrange(0, len(text))]
        elif op == "dup":
            lines = text.splitlines()
            line = rng.choice(lines)
            lines.insert(rng.randrange(len(lines)), line * rng.randint(2, 5))
            text = "\n".join(lines)
        elif op == "inject":
            pos = rng.randrange(len(text))
            text = text[:pos] + rng.choice(['"', "'", "[", "]", "{", "}", "\\", "$", "#"]) + text[pos:]
        elif op == "number":
            text = text.replace("10", rng.choice(["0", "-1", "1e309", "nan", "inf", "999999999999"]), 1)
        elif op == "brackets":
            text = "[" * rng.randint(1, 30) + text + "]" * rng.randint(1, 30)
        elif op == "unicode":
            pos = rng.randrange(len(text))
            text = text[:pos] + rng.choice(["Ṛta", "⚡", "\u0000", "\u200b", "é", "😀"]) + text[pos:]
        elif op == "line":
            text = text + "\n" + "set_input_delay " + "9" * rng.randint(1, 200) + " -clock clk [get_ports x]"
        elif op == "null":
            text = ""
        cases.append(text)
    return cases


CASES = _mutations()


@pytest.mark.parametrize("text", CASES, ids=lambda t: f"fuzz-{abs(hash(t)) % 10_000}")
def test_checker_never_raises_on_fuzzed_input(text):
    result = check_sdc(text)
    assert result is not None
    # findings are lists of Issue objects, never raw exceptions
    for item in list(result.errors) + list(result.warnings) + list(result.info):
        assert str(item.code)
        assert str(item.msg)


def test_checker_handles_very_long_line():
    text = "create_clock -name clk -period 10 [get_ports " + "a" * 200_000 + "]\n"
    assert check_sdc(text) is not None
