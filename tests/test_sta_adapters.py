"""Tests for PrimeTime, Tempus, and OpenSTA timing report import adapters."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import cli  # noqa: E402
from rta.engine.budget.sta_adapters import (  # noqa: E402
    StaAdapterError,
    convert_paths_to_feedback,
    detect_sta_tool,
    parse_opensta_report,
    parse_primetime_report,
    parse_tempus_report,
)
from rta.engine.budget.io_budget import load_budget_manifest  # noqa: E402
from sta_feedback import validate_sta_feedback_data  # noqa: E402

CROC_MANIFEST = REPO_ROOT / "benchmarks" / "croc_budget" / "croc_io_budget.json"


PRIMETIME_REPORT = """\
****************************************
Report : timing
        -path_type full
        -delay_type max
        -max_paths 2
Design : pulp_croc
Version: T-2022.03-SP5
****************************************

  Startpoint: i_croc/i_user_xbar/u_mux/gnt_q_reg
              (rising edge-triggered flip-flop clocked by clk_sys)
  Endpoint: user_sbr_obi_req_o
            (output port clocked by clk_sys)
  Path Group: clk_sys
  Path Type: max
  Scenario: functional_ss_slow

  Point                                    Incr       Path
  -----------------------------------------------------------
  clock clk_sys (rise edge)                0.00       0.00
  clock network delay (propagated)         0.20       0.20
  i_croc/i_user_xbar/u_mux/gnt_q_reg/CP    0.00       0.20 r
  i_croc/i_user_xbar/u_mux/gnt_q_reg/Q     0.15       0.35 r
  user_sbr_obi_req_o (out)                 0.00       4.05 r
  data arrival time                                   4.05

  clock clk_sys (rise edge)               10.00      10.00
  clock uncertainty                       -0.15       9.85
  output external delay                   -6.25       3.60
  data required time                                  3.60
  -----------------------------------------------------------
  data required time                                  3.60
  data arrival time                                  -4.05
  -----------------------------------------------------------
  slack (VIOLATED)                                   -0.45

  Startpoint: obi_req_i
              (input port clocked by clk_sys)
  Endpoint: i_sram_shim/req_q_reg
            (rising edge-triggered flip-flop clocked by clk_sys)
  Path Group: clk_sys
  Path Type: min
  Scenario: functional_ff_fast

  Point                                    Incr       Path
  -----------------------------------------------------------
  clock clk_sys (rise edge)                0.00       0.00
  input external delay                     0.55       0.55 r
  i_sram_shim/req_q_reg/D                  0.00       0.55 r
  data arrival time                                   0.55

  clock clk_sys (rise edge)                0.00       0.00
  library hold time                        0.40       0.40
  data required time                                  0.40
  -----------------------------------------------------------
  data required time                                  0.40
  data arrival time                                   0.55
  -----------------------------------------------------------
  slack (MET)                                         0.15
"""


TEMPUS_REPORT = """\
Design: pulp_croc
Path 1: VIOLATED Setup Check with Pin i_user/u_obi_slave/req_q_reg/D
Endpoint:   i_user/u_obi_slave/req_q_reg/D (^) checked with leading edge of 'clk_sys'
Beginpoint: user_sbr_obi_req_i             (^) triggered by leading edge of 'clk_sys'
Path Groups: {clk_sys}
Analysis View: functional_ss_slow
Other End Arrival Time          0.000
- Setup                         0.200
+ Phase Shift                  10.000
= Required Time                 4.400
- Arrival Time                  4.750
= Slack Time                   -0.350
     Clock Rise Edge                      0.000
     + Input Delay                        4.750

Path 2: MET Hold Check with Pin xbar_mem_bank_obi_req[0]
Endpoint:   xbar_mem_bank_obi_req[0]   (^) checked with leading edge of 'clk_sys'
Beginpoint: i_croc/i_main_xbar/req_q_reg/Q (v) triggered by leading edge of 'clk_sys'
Path Groups: {clk_sys}
Analysis View: functional_ff_fast
Other End Arrival Time          0.000
+ Output Delay                  0.400
= Required Time                 0.400
- Arrival Time                  0.550
= Slack Time                    0.150
"""


OPENSTA_REPORT = """\
Startpoint: obi_req_i (input port clocked by clk_sys)
Endpoint: i_sram_shim/req_q (rising edge-triggered flip-flop clocked by clk_sys)
Path Group: clk_sys
Path Type: max

  Delay    Time   Description
---------------------------------------------------------
   0.00    0.00   clock clk_sys (rise edge)
   0.00    0.00   clock network delay (ideal)
   4.10    4.10 ^ obi_req_i (in)
   0.00    4.10 ^ i_sram_shim/req_q/D (sky130_fd_sc_hd__dfxtp_1)
           4.10   data arrival time

  10.00   10.00   clock clk_sys (rise edge)
  -5.50    4.50   input external delay
           4.50   data required time
---------------------------------------------------------
           4.50   data required time
          -4.10   data arrival time
---------------------------------------------------------
           0.40   slack (MET)

Startpoint: obi_req_i (input port clocked by clk_sys)
Endpoint: i_sram_shim/req_q_alt (rising edge-triggered flip-flop clocked by clk_sys)
Path Group: clk_sys
Path Type: max

  Delay    Time   Description
---------------------------------------------------------
           4.70   data arrival time
           4.50   data required time
---------------------------------------------------------
          -0.20   slack (VIOLATED)
"""


def _run_cli(argv, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    cap = capsys.readouterr()
    return exc.value.code, cap.out, cap.err


def test_detect_and_parse_primetime_tempus_opensta():
    assert detect_sta_tool(PRIMETIME_REPORT) == "primetime"
    assert detect_sta_tool(TEMPUS_REPORT) == "tempus"
    assert detect_sta_tool(OPENSTA_REPORT) == "opensta"
    assert detect_sta_tool('{"chip": "x", "records": []}') == "json"

    pt_paths = parse_primetime_report(PRIMETIME_REPORT, source_report="pt.rpt")
    assert len(pt_paths) == 2
    assert pt_paths[0].port == "user_sbr_obi_req_o"
    assert pt_paths[0].direction == "output"
    assert pt_paths[0].check_type == "setup"
    assert pt_paths[0].arrival_ns == pytest.approx(4.05)
    assert pt_paths[0].required_ns == pytest.approx(3.60)
    assert pt_paths[0].slack_ns == pytest.approx(-0.45)
    assert pt_paths[1].port == "obi_req_i"
    assert pt_paths[1].direction == "input"
    assert pt_paths[1].check_type == "hold"
    assert pt_paths[1].slack_ns == pytest.approx(0.15)

    tp_paths = parse_tempus_report(TEMPUS_REPORT, source_report="tempus.rpt")
    assert len(tp_paths) == 2
    assert tp_paths[0].port == "user_sbr_obi_req_i"
    assert tp_paths[0].direction == "input"
    assert tp_paths[0].check_type == "setup"
    assert tp_paths[0].slack_ns == pytest.approx(-0.35)
    assert tp_paths[1].port == "xbar_mem_bank_obi_req[0]"
    assert tp_paths[1].direction == "output"
    assert tp_paths[1].check_type == "hold"

    osta_paths = parse_opensta_report(OPENSTA_REPORT, source_report="opensta.rpt")
    assert len(osta_paths) == 2
    assert osta_paths[0].slack_ns == pytest.approx(0.40)
    assert osta_paths[1].slack_ns == pytest.approx(-0.20)


def test_import_sta_cli_primetime_and_tempus_to_validated_feedback_and_proposal(
    tmp_path: Path, capsys
):
    pt_file = tmp_path / "pt_croc.rpt"
    pt_file.write_text(PRIMETIME_REPORT, encoding="utf-8")
    tp_file = tmp_path / "tempus_croc.rpt"
    tp_file.write_text(TEMPUS_REPORT, encoding="utf-8")
    fb_out = tmp_path / "imported_feedback.json"

    c_imp, _, _ = _run_cli(
        [
            "budget",
            "import-sta",
            "--manifest",
            str(CROC_MANIFEST),
            "--sta-report",
            str(pt_file),
            "--sta-report",
            str(tp_file),
            "--block",
            "sram",
            "--output",
            str(fb_out),
        ],
        capsys,
    )
    assert c_imp == 0
    fb_doc = json.loads(fb_out.read_text(encoding="utf-8"))
    records = validate_sta_feedback_data(fb_doc)
    assert len(records) == 4
    by_iface = {(r.interface, r.direction, r.check_type): r for r in records}
    assert ("croc_to_user", "output", "setup") in by_iface
    assert ("croc_to_user", "input", "setup") in by_iface
    assert ("core_to_sram", "input", "hold") in by_iface
    assert ("core_to_sram", "output", "hold") in by_iface
    assert by_iface[("croc_to_user", "output", "setup")].slack_ns == pytest.approx(-0.45)

    # Feed imported JSON into update-from-sta
    prop_out = tmp_path / "proposal.json"
    c_upd, _, _ = _run_cli(
        [
            "budget",
            "update-from-sta",
            "--manifest",
            str(CROC_MANIFEST),
            "--feedback",
            str(fb_out),
            "--output",
            str(prop_out),
        ],
        capsys,
    )
    assert c_upd == 0
    prop = json.loads(prop_out.read_text(encoding="utf-8"))
    assert prop["approval_status"] == "proposed"
    assert prop["summary"]["revisions_proposed"] >= 1


def test_direct_opensta_report_in_update_from_sta_picks_worst_slack(tmp_path: Path, capsys):
    osta_file = tmp_path / "opensta_setup.rpt"
    osta_file.write_text(OPENSTA_REPORT, encoding="utf-8")
    prop_out = tmp_path / "osta_proposal.json"

    code, _, _ = _run_cli(
        [
            "budget",
            "update-from-sta",
            "--manifest",
            str(CROC_MANIFEST),
            "--feedback",
            str(osta_file),
            "--interface",
            "core_to_sram",
            "--scenario",
            "functional_ss_slow",
            "--output",
            str(prop_out),
        ],
        capsys,
    )
    assert code == 0
    prop = json.loads(prop_out.read_text(encoding="utf-8"))
    matched = [p for p in prop["proposals"] if p["interface"] == "core_to_sram" and p["scenario"] == "functional_ss_slow"]
    assert len(matched) == 1
    # Must pick the worst path (-0.20ns), not +0.40ns
    assert matched[0]["sta_actual"]["worst_slack_ns"] == pytest.approx(-0.20)


def test_sta_adapter_unrecognized_and_unmapped_errors(tmp_path: Path, capsys):
    bad_rpt = tmp_path / "garbage.rpt"
    bad_rpt.write_text("not a timing report at all\n", encoding="utf-8")
    c_bad, _, err_bad = _run_cli(
        [
            "budget",
            "import-sta",
            "--manifest",
            str(CROC_MANIFEST),
            "--feedback",
            str(bad_rpt),
        ],
        capsys,
    )
    assert c_bad == 2
    assert "[IOB-STA-FORMAT]" in err_bad

    # Valid OpenSTA path whose port does not exist in Croc manifest
    unmapped_rpt = tmp_path / "unmapped.rpt"
    unmapped_rpt.write_text(
        OPENSTA_REPORT.replace("obi_req_i", "nonexistent_top_port"),
        encoding="utf-8",
    )
    manifest = load_budget_manifest(CROC_MANIFEST)
    paths = parse_opensta_report(unmapped_rpt.read_text(encoding="utf-8"), source_report="unmapped.rpt")
    with pytest.raises(StaAdapterError, match="IOB-STA-MAP"):
        convert_paths_to_feedback(paths, manifest)
