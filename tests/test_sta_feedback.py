"""Tests for STA-feedback-driven I/O-budget analysis, proposals, and approval workflow."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cli
from sta_feedback import (
    StaFeedbackError,
    analyze_sta_feedback,
    approve_proposal,
    load_sta_feedback,
    reject_proposal,
    validate_sta_feedback_data,
)
from io_budget import load_budget_manifest

CROC_MANIFEST = ROOT / "benchmarks" / "croc_budget" / "croc_io_budget.json"
CROC_FEEDBACK = ROOT / "benchmarks" / "croc_budget" / "sta_feedback.json"


def _run_cli(argv, capsys):
    with pytest.raises(SystemExit) as exc_info:
        cli.main(argv)
    captured = capsys.readouterr()
    return exc_info.value.code, captured.out, captured.err


def _fb_record(**overrides):
    base = {
        "chip": "test_chip",
        "scenario": "functional_ss_slow",
        "mode": "functional",
        "corner": "ss_slow",
        "check_type": "setup",
        "interface": "if_a",
        "driver_block": "drv",
        "receiver_block": "rcv",
        "clock": "clk_sys",
        "port": "p_out",
        "direction": "output",
        "arrival_ns": 3.5,
        "required_ns": 4.0,
        "slack_ns": 0.5,
        "worst_path": "drv/u_reg/Q -> p_out",
        "source_report": "sta.rpt",
    }
    base.update(overrides)
    return base


def _write_minimal_case(tmp_path: Path, chip: str = "test_chip"):
    (tmp_path / "drv.sdc").write_text(
        "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
        "set_output_delay -max -clock clk_sys 4.0 [get_ports {p_out}]\n"
        "set_output_delay -min -clock clk_sys 0.3 [get_ports {p_out}]\n",
        encoding="utf-8",
    )
    (tmp_path / "rcv.sdc").write_text(
        "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
        "set_input_delay -max -clock clk_sys 4.5 [get_ports {p_in}]\n"
        "set_input_delay -min -clock clk_sys 0.3 [get_ports {p_in}]\n",
        encoding="utf-8",
    )
    mpath = tmp_path / "budget.json"
    mpath.write_text(
        json.dumps({
            "chip": chip,
            "blocks": {"drv": "drv.sdc", "rcv": "rcv.sdc"},
            "scenarios": {
                "functional_ss_slow": {"mode": "functional", "corner": "ss_slow", "check": "setup"},
                "functional_ff_fast": {"mode": "functional", "corner": "ff_fast", "check": "hold"},
            },
            "interfaces": [
                {
                    "name": "if_a",
                    "driver_block": "drv",
                    "receiver_block": "rcv",
                    "clock": "clk_sys",
                    "period_ns": 10.0,
                    "scenarios": [
                        {
                            "scenario": "functional_ss_slow",
                            "mode": "functional",
                            "corner": "ss_slow",
                            "check": "setup",
                            "driver": {"port": "p_out", "output_delay_max_ns": 4.0},
                            "receiver": {"port": "p_in", "input_delay_max_ns": 4.5},
                            "interconnect_delay_ns": 0.4,
                            "setup_margin_ns": 0.5,
                        },
                        {
                            "scenario": "functional_ff_fast",
                            "mode": "functional",
                            "corner": "ff_fast",
                            "check": "hold",
                            "driver": {"port": "p_out", "output_delay_min_ns": 0.3},
                            "receiver": {"port": "p_in", "input_delay_min_ns": 0.3},
                            "interconnect_delay_ns": 0.1,
                            "hold_margin_ns": 0.2,
                        },
                    ],
                }
            ],
        }, indent=2),
        encoding="utf-8",
    )
    return mpath


class TestStaFeedbackSchemaAndMatching:
    def test_croc_sta_feedback_produces_valid_proposal_without_modifying_manifest(self, tmp_path, capsys):
        orig_manifest_bytes = CROC_MANIFEST.read_bytes()
        prop_out = tmp_path / "proposed_budget.json"

        code, out, _ = _run_cli(
            [
                "budget", "update-from-sta",
                "--manifest", str(CROC_MANIFEST),
                "--feedback", str(CROC_FEEDBACK),
                "--output", str(prop_out),
            ],
            capsys,
        )
        assert code == 0
        assert CROC_MANIFEST.read_bytes() == orig_manifest_bytes
        assert prop_out.is_file()

        prop = json.loads(prop_out.read_text(encoding="utf-8"))
        assert prop["approval_status"] == "proposed"
        assert prop["summary"]["matched"] == 5
        assert prop["summary"]["missing_feedback"] == 15
        assert prop["summary"]["conflicts"] == 0
        assert prop["summary"]["revisions_proposed"] == 1

        croc_user = next(
            p for p in prop["proposals"]
            if p["interface"] == "croc_to_user" and p["scenario"] == "functional_ss_slow"
        )
        assert croc_user["feedback_status"] == "matched"
        assert croc_user["revision_needed"] is True
        assert croc_user["current_budget"]["driver_delay_ns"] == pytest.approx(3.6)
        assert croc_user["proposed_budget"]["driver_delay_ns"] == pytest.approx(4.05)
        assert croc_user["proposed_budget"]["receiver_delay_ns"] == pytest.approx(3.95)
        assert croc_user["proposed_budget"]["margin_ns"] == pytest.approx(0.5)
        assert croc_user["slack_before_ns"] == pytest.approx(-0.45)
        assert croc_user["slack_after_ns"] >= 0.0
        assert "user_sbr_obi_req_o" in croc_user["worst_path"]

    def test_missing_feedback_and_slack_improvement(self, tmp_path):
        mpath = _write_minimal_case(tmp_path)
        manifest = load_budget_manifest(str(mpath))
        # Feedback only for functional_ss_slow with large positive slack (improved); functional_ff_fast missing
        records = validate_sta_feedback_data([
            _fb_record(slack_ns=1.2, arrival_ns=2.8, required_ns=4.0),
        ])
        prop = analyze_sta_feedback(manifest, records, manifest_path=str(mpath))
        assert prop["summary"]["matched"] == 1
        assert prop["summary"]["missing_feedback"] == 1
        assert prop["summary"]["revisions_proposed"] == 0

        setup_p = next(p for p in prop["proposals"] if p["scenario"] == "functional_ss_slow")
        assert setup_p["feedback_status"] == "matched"
        assert setup_p["trend"] == "improved"
        assert setup_p["revision_needed"] is False
        assert setup_p["proposed_budget"] == setup_p["current_budget"]
        assert setup_p["remaining_margin_ns"] == pytest.approx(1.7)

        hold_p = next(p for p in prop["proposals"] if p["scenario"] == "functional_ff_fast")
        assert hold_p["feedback_status"] == "missing_feedback"
        assert hold_p["trend"] == "missing"

    def test_slack_degradation_proposes_setup_and_hold_revisions_preserving_margin(self, tmp_path):
        mpath = _write_minimal_case(tmp_path)
        manifest = load_budget_manifest(str(mpath))
        records = validate_sta_feedback_data([
            _fb_record(
                scenario="functional_ss_slow",
                check_type="setup",
                direction="output",
                port="p_out",
                arrival_ns=4.4,
                required_ns=4.0,
                slack_ns=-0.4,
            ),
            _fb_record(
                scenario="functional_ss_slow",
                check_type="setup",
                direction="input",
                port="p_in",
                arrival_ns=3.9,
                required_ns=4.5,
                slack_ns=0.6,
                worst_path="p_in -> rcv/in_q",
            ),
            _fb_record(
                scenario="functional_ff_fast",
                corner="ff_fast",
                check_type="hold",
                direction="output",
                port="p_out",
                arrival_ns=0.15,
                required_ns=0.3,
                slack_ns=-0.15,
                worst_path="drv/fast_q -> p_out",
            ),
        ])
        prop = analyze_sta_feedback(manifest, records, manifest_path=str(mpath))
        assert prop["summary"]["revisions_proposed"] == 2

        setup_p = next(p for p in prop["proposals"] if p["scenario"] == "functional_ss_slow")
        assert setup_p["trend"] == "degraded"
        assert setup_p["revision_needed"] is True
        assert setup_p["proposed_budget"]["margin_ns"] == pytest.approx(0.5)
        assert setup_p["proposed_budget"]["driver_delay_ns"] == pytest.approx(4.4)
        assert setup_p["proposed_budget"]["receiver_delay_ns"] == pytest.approx(4.1)
        assert setup_p["slack_after_ns"] >= 0.0

        hold_p = next(p for p in prop["proposals"] if p["scenario"] == "functional_ff_fast")
        assert hold_p["trend"] == "degraded"
        assert hold_p["revision_needed"] is True
        assert hold_p["proposed_budget"]["margin_ns"] == pytest.approx(0.2)
        assert hold_p["proposed_budget"]["driver_delay_ns"] == pytest.approx(0.45)
        assert hold_p["slack_after_ns"] >= 0.0

    def test_conflicting_feedback_detected_and_blocks_approval(self, tmp_path, capsys):
        mpath = _write_minimal_case(tmp_path)
        fb_path = tmp_path / "conflict_fb.json"
        fb_path.write_text(
            json.dumps({
                "records": [
                    _fb_record(mode="scan"),  # conflicts with functional_ss_slow mode='functional'
                ]
            }),
            encoding="utf-8",
        )
        prop_path = tmp_path / "prop.json"
        code, _, _ = _run_cli(
            [
                "budget", "update-from-sta",
                "--manifest", str(mpath),
                "--feedback", str(fb_path),
                "--output", str(prop_path),
            ],
            capsys,
        )
        assert code == 1
        prop = json.loads(prop_path.read_text(encoding="utf-8"))
        assert prop["summary"]["conflicts"] == 1
        assert prop["proposals"][0]["feedback_status"] == "conflict"

        # Attempting to approve a proposal with conflicts exits 2
        c_app, _, err = _run_cli(
            ["budget", "approve", "--proposal", str(prop_path), "--confirm"],
            capsys,
        )
        assert c_app == 2
        assert "conflict" in err

    @pytest.mark.parametrize("bad_fb", [
        "not-a-list",
        {"wrong": []},
        [{"scenario": "s1"}],
        [_fb_record(check_type="bogus")],
        [_fb_record(direction="inout")],
        [_fb_record(slack_ns="nan_str")],
    ])
    def test_invalid_sta_feedback_rejected(self, bad_fb):
        with pytest.raises(StaFeedbackError):
            validate_sta_feedback_data(bad_fb)


class TestApprovalRejectionAndReports:
    def test_approve_requires_explicit_confirmation_and_never_silently_overwrites(self, tmp_path, capsys):
        mpath = _write_minimal_case(tmp_path)
        orig_text = mpath.read_text(encoding="utf-8")

        fb_path = tmp_path / "fb.json"
        fb_path.write_text(
            json.dumps({"records": [_fb_record(slack_ns=-0.4, arrival_ns=4.4, required_ns=4.0)]}),
            encoding="utf-8",
        )
        prop_path = tmp_path / "proposal.json"
        code, _, _ = _run_cli(
            ["budget", "update-from-sta", "--manifest", str(mpath), "--feedback", str(fb_path), "--output", str(prop_path)],
            capsys,
        )
        assert code == 0
        assert mpath.read_text(encoding="utf-8") == orig_text

        # Non-interactive approve WITHOUT --confirm fails (exit 2) and leaves manifest untouched
        c_no_conf, _, err = _run_cli(
            ["budget", "approve", "--proposal", str(prop_path)],
            capsys,
        )
        assert c_no_conf == 2
        assert "confirmation" in err
        assert mpath.read_text(encoding="utf-8") == orig_text

        # Approve WITH --confirm updates target manifest and proposal status='approved'
        approved_manifest = tmp_path / "approved_budget.json"
        c_ok, out_ok, _ = _run_cli(
            [
                "budget", "approve",
                "--proposal", str(prop_path),
                "--confirm",
                "--approver", "alice@example.com",
                "--output", str(approved_manifest),
                "--format", "json",
            ],
            capsys,
        )
        assert c_ok == 0
        app_payload = json.loads(out_ok)
        assert app_payload["approval_status"] == "approved"
        assert app_payload["approved_by"] == "alice@example.com"
        assert approved_manifest.is_file()
        new_m = json.loads(approved_manifest.read_text(encoding="utf-8"))
        assert new_m["interfaces"][0]["scenarios"][0]["driver"]["output_delay_max_ns"] == pytest.approx(4.4)
        # Original manifest untouched because --output pointed to approved_manifest
        assert mpath.read_text(encoding="utf-8") == orig_text

    def test_reject_records_reason_and_retains_original_budget(self, tmp_path, capsys):
        mpath = _write_minimal_case(tmp_path)
        orig_text = mpath.read_text(encoding="utf-8")

        fb_path = tmp_path / "fb.json"
        fb_path.write_text(
            json.dumps({"records": [_fb_record(slack_ns=-0.4, arrival_ns=4.4, required_ns=4.0)]}),
            encoding="utf-8",
        )
        prop_path = tmp_path / "proposal.json"
        _run_cli(
            ["budget", "update-from-sta", "--manifest", str(mpath), "--feedback", str(fb_path), "--output", str(prop_path)],
            capsys,
        )

        c_rej, out_rej, _ = _run_cli(
            [
                "budget", "reject",
                "--proposal", str(prop_path),
                "--reason", "Fix RTL pipeline stage instead of relaxing budget",
                "--reviewer", "bob@example.com",
                "--format", "json",
            ],
            capsys,
        )
        assert c_rej == 0
        rej_payload = json.loads(out_rej)
        assert rej_payload["approval_status"] == "rejected"
        assert rej_payload["rejected_by"] == "bob@example.com"
        assert "Fix RTL pipeline stage" in rej_payload["decision_reason"]
        assert mpath.read_text(encoding="utf-8") == orig_text

        # Cannot approve a rejected proposal
        c_app, _, err = _run_cli(
            ["budget", "approve", "--proposal", str(prop_path), "--confirm"],
            capsys,
        )
        assert c_app == 2
        assert "rejected" in err

    def test_html_and_json_reports_show_proposed_and_approved_states(self, tmp_path, capsys):
        prop_path = tmp_path / "croc_proposal.json"
        c_up, _, _ = _run_cli(
            [
                "budget", "update-from-sta",
                "--manifest", str(CROC_MANIFEST),
                "--feedback", str(CROC_FEEDBACK),
                "--output", str(prop_path),
            ],
            capsys,
        )
        assert c_up == 0

        # HTML report with proposed state
        html_prop = tmp_path / "croc_prop.html"
        c_hp, _, _ = _run_cli(
            [
                "budget", "report",
                "--manifest", str(CROC_MANIFEST),
                "--proposal", str(prop_path),
                "--format", "html",
                "-o", str(html_prop),
            ],
            capsys,
        )
        assert c_hp == 0
        doc_prop = html_prop.read_text(encoding="utf-8")
        assert "STA Feedback &amp; Proposed Budget Revisions" in doc_prop
        assert "PROPOSED" in doc_prop
        assert "Utilization" in doc_prop
        assert "Remaining Margin" in doc_prop
        assert "user_sbr_obi_req_o" in doc_prop
        assert "drv 4.05ns / rcv 3.95ns" in doc_prop

        # JSON report includes sta_feedback payload
        c_jp, out_jp, _ = _run_cli(
            [
                "budget", "report",
                "--manifest", str(CROC_MANIFEST),
                "--proposal", str(prop_path),
                "--format", "json",
            ],
            capsys,
        )
        assert c_jp == 0
        j_payload = json.loads(out_jp)
        assert j_payload["sta_feedback"]["approval_status"] == "proposed"

        # Approve to a temp copy of manifest, then verify HTML shows APPROVED
        approved_m = tmp_path / "croc_approved.json"
        for p in CROC_MANIFEST.parent.glob("*.sdc"):
            (tmp_path / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
        _run_cli(
            [
                "budget", "approve",
                "--proposal", str(prop_path),
                "--confirm",
                "--output", str(approved_m),
            ],
            capsys,
        )
        html_app = tmp_path / "croc_app.html"
        # Note: approved_m has proposed delays; report against proposal shows APPROVED
        _run_cli(
            [
                "budget", "report",
                "--manifest", str(CROC_MANIFEST),
                "--proposal", str(prop_path),
                "--format", "html",
                "-o", str(html_app),
            ],
            capsys,
        )
        doc_app = html_app.read_text(encoding="utf-8")
        assert "APPROVED" in doc_app
