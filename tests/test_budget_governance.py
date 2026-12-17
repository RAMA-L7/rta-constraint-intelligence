"""Unit and CLI tests for I/O-budget governance, ownership, approvals, and audit trails."""

from __future__ import annotations

import csv
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cli
from io_budget import BudgetManifestError, load_budget_manifest, validate_io_budgets
from rta.engine.budget.governance import (
    GovernanceError,
    compute_budget_content_hash,
    verify_manifest_governance,
)
from sta_feedback import StaFeedbackError, analyze_sta_feedback, approve_proposal


def _run_cli(argv, capsys):
    with pytest.raises(SystemExit) as exc_info:
        cli.main(argv)
    captured = capsys.readouterr()
    return exc_info.value.code, captured.out, captured.err


def _write_case(tmp_path: Path, chip: str = "gov_soc") -> tuple[Path, Path]:
    (tmp_path / "drv.sdc").write_text(
        "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
        "set_output_delay -max -clock clk_sys 4.0 [get_ports {req_o}]\n"
        "set_output_delay -min -clock clk_sys 0.3 [get_ports {req_o}]\n",
        encoding="utf-8",
    )
    (tmp_path / "rcv.sdc").write_text(
        "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
        "set_input_delay -max -clock clk_sys 4.5 [get_ports {req_i}]\n"
        "set_input_delay -min -clock clk_sys 0.3 [get_ports {req_i}]\n",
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
                            "driver": {"port": "req_o", "output_delay_max_ns": 4.0},
                            "receiver": {"port": "req_i", "input_delay_max_ns": 4.5},
                            "interconnect_delay_ns": 0.4,
                            "setup_margin_ns": 0.5,
                        },
                        {
                            "scenario": "functional_ff_fast",
                            "mode": "functional",
                            "corner": "ff_fast",
                            "check": "hold",
                            "driver": {"port": "req_o", "output_delay_min_ns": 0.3},
                            "receiver": {"port": "req_i", "input_delay_min_ns": 0.3},
                            "interconnect_delay_ns": 0.1,
                            "hold_margin_ns": 0.2,
                        },
                    ],
                }
            ],
        }, indent=2),
        encoding="utf-8",
    )
    fb_path = tmp_path / "sta_fb.json"
    fb_path.write_text(
        json.dumps({
            "chip": chip,
            "records": [
                {
                    "chip": chip,
                    "scenario": "functional_ss_slow",
                    "mode": "functional",
                    "corner": "ss_slow",
                    "check_type": "setup",
                    "interface": "if_a",
                    "driver_block": "drv",
                    "receiver_block": "rcv",
                    "clock": "clk_sys",
                    "port": "req_o",
                    "direction": "output",
                    "arrival_ns": 4.4,
                    "required_ns": 4.0,
                    "slack_ns": -0.4,
                    "worst_path": "drv/u_reg/Q -> req_o",
                    "source_report": "sta.rpt",
                }
            ],
        }, indent=2),
        encoding="utf-8",
    )
    return mpath, fb_path


class TestGovernanceBackwardCompatibilityAndSchema:
    def test_legacy_manifest_without_governance_fields_loads_and_passes(self, tmp_path, capsys):
        mpath, _ = _write_case(tmp_path)
        manifest = load_budget_manifest(str(mpath))
        assert manifest.owner == ""
        assert manifest.required_approvers == ()
        assert manifest.revision == 0
        assert manifest.revision_history == []
        assert manifest.approvals == []
        assert manifest.content_hash == ""
        assert manifest.governance_report.integrity_status == "LEGACY_UNTRACKED"
        assert manifest.governance_report.passed is True

        rep = validate_io_budgets(manifest)
        assert rep.passed is True
        d = rep.to_dict()
        assert d["governance"]["integrity_status"] == "LEGACY_UNTRACKED"

        code, out_csv, _ = _run_cli(["budget", "--manifest", str(mpath), "--format", "csv"], capsys)
        assert code == 0
        rows = list(csv.DictReader(io.StringIO(out_csv)))
        assert len(rows) == 2
        assert "budget_owner" not in rows[0]

    @pytest.mark.parametrize("bad_patch", [
        {"revision": -1},
        {"revision": "one"},
        {"approval_status": "signed_off"},
        {"required_approvers": "alice@example.com"},
        {"approvals": {"bad": 1}},
        {"revision_history": "bad"},
    ])
    def test_invalid_governance_schema_fields_rejected(self, tmp_path, bad_patch):
        mpath, _ = _write_case(tmp_path)
        data = json.loads(mpath.read_text(encoding="utf-8"))
        data.update(bad_patch)
        mpath.write_text(json.dumps(data, indent=2), encoding="utf-8")
        with pytest.raises(BudgetManifestError, match="IOB-GOV-SCHEMA"):
            load_budget_manifest(str(mpath))


class TestOwnershipAndApprovalGovernance:
    def test_owner_set_and_show_creates_immutable_revision_and_hash(self, tmp_path, capsys):
        mpath, _ = _write_case(tmp_path)

        c_set, out_set, err_set = _run_cli(
            [
                "budget", "owner", "set",
                "--manifest", str(mpath),
                "--owner", "soc-lead@example.com",
                "--required-approvers", "timing-lead@example.com,arch-lead@example.com",
                "--reason", "Initial ownership assignment",
                "--approver", "admin@example.com",
                "--timestamp", "2026-12-09T10:00:00Z",
                "--format", "json",
            ],
            capsys,
        )
        assert c_set == 0, err_set
        res = json.loads(out_set)
        assert res["owner"] == "soc-lead@example.com"
        assert res["required_approvers"] == ["timing-lead@example.com", "arch-lead@example.com"]
        assert res["revision"] == 1
        assert res["content_hash"].startswith("sha256:")

        raw = json.loads(mpath.read_text(encoding="utf-8"))
        assert raw["owner"] == "soc-lead@example.com"
        assert raw["revision"] == 1
        assert raw["approval_status"] == "draft"
        assert raw["change_reason"] == "Initial ownership assignment"
        assert raw["content_hash"] == compute_budget_content_hash(raw)
        assert len(raw["revision_history"]) == 1
        assert raw["revision_history"][0]["action"] == "owner_set"
        assert raw["revision_history"][0]["author"] == "admin@example.com"
        assert raw["revision_history"][0]["timestamp"] == "2026-12-09T10:00:00Z"

        c_show, out_show, _ = _run_cli(
            ["budget", "owner", "show", "--manifest", str(mpath), "--format", "json"],
            capsys,
        )
        assert c_show == 0
        shown = json.loads(out_show)
        assert shown["owner"] == "soc-lead@example.com"
        assert shown["integrity_status"] == "VERIFIED"

    def test_proposal_approval_enforces_required_approver_and_double_approval_rejected(self, tmp_path, capsys):
        mpath, fb_path = _write_case(tmp_path)
        _run_cli(
            [
                "budget", "owner", "set",
                "--manifest", str(mpath),
                "--owner", "soc-lead@example.com",
                "--required-approvers", "timing-lead@example.com",
                "--timestamp", "2026-12-09T10:00:00Z",
            ],
            capsys,
        )

        prop_path = tmp_path / "proposal.json"
        c_up, _, _ = _run_cli(
            ["budget", "update-from-sta", "--manifest", str(mpath), "--feedback", str(fb_path), "--output", str(prop_path)],
            capsys,
        )
        assert c_up == 0
        prop = json.loads(prop_path.read_text(encoding="utf-8"))
        assert prop["proposal_hash"].startswith("sha256:")
        assert prop["source_content_hash"].startswith("sha256:")

        # Unauthorized approver fails exit 2
        c_unauth, _, err_unauth = _run_cli(
            [
                "budget", "approve",
                "--proposal", str(prop_path),
                "--confirm",
                "--approver", "random-user@example.com",
            ],
            capsys,
        )
        assert c_unauth == 2
        assert "IOB-GOV-APPROVER" in err_unauth

        # Authorized approver succeeds cleanly and records full audit trail
        c_app, out_app, err_app = _run_cli(
            [
                "budget", "approve",
                "--proposal", str(prop_path),
                "--confirm",
                "--approver", "timing-lead@example.com",
                "--reason", "Rebalance if_a based on STA arrival",
                "--timestamp", "2026-12-09T11:00:00Z",
                "--format", "json",
            ],
            capsys,
        )
        assert c_app == 0, err_app
        approved_prop = json.loads(out_app)
        assert approved_prop["approval_status"] == "approved"
        assert approved_prop["approved_by"] == "timing-lead@example.com"
        assert approved_prop["approved_at"] == "2026-12-09T11:00:00Z"

        updated_m = json.loads(mpath.read_text(encoding="utf-8"))
        assert updated_m["revision"] == 2
        assert updated_m["approval_status"] == "approved"
        assert updated_m["approved_by"] == "timing-lead@example.com"
        assert updated_m["approved_at"] == "2026-12-09T11:00:00Z"
        assert updated_m["content_hash"] == approved_prop["approved_content_hash"]
        assert len(updated_m["approvals"]) == 1
        assert updated_m["approvals"][0]["approver"] == "timing-lead@example.com"
        assert updated_m["approvals"][0]["proposal_hash"] == prop["proposal_hash"]
        assert updated_m["approvals"][0]["content_hash"] == updated_m["content_hash"]
        assert len(updated_m["revision_history"]) == 2
        assert updated_m["revision_history"][0]["revision"] == 1
        assert updated_m["revision_history"][1]["revision"] == 2
        assert updated_m["revision_history"][1]["action"] == "approved"
        assert updated_m["revision_history"][1]["previous_content_hash"] == prop["source_content_hash"]
        assert any(
            c["field"] == "driver.output_delay_max_ns" and c["before"] == 4.0 and c["after"] == 4.4
            for c in updated_m["revision_history"][1]["changes"]
        )

        # Double approval of same proposal MUST fail (exit 2)
        c_dup, _, err_dup = _run_cli(
            [
                "budget", "approve",
                "--proposal", str(prop_path),
                "--confirm",
                "--approver", "timing-lead@example.com",
            ],
            capsys,
        )
        assert c_dup == 2
        assert "IOB-GOV-DOUBLE-APPROVAL" in err_dup

    def test_tampered_proposal_and_stale_proposal_rejected(self, tmp_path, capsys):
        mpath, fb_path = _write_case(tmp_path)
        _run_cli(
            [
                "budget", "owner", "set",
                "--manifest", str(mpath),
                "--owner", "soc-lead@example.com",
                "--timestamp", "2026-12-09T10:00:00Z",
            ],
            capsys,
        )
        prop_path = tmp_path / "prop.json"
        _run_cli(
            ["budget", "update-from-sta", "--manifest", str(mpath), "--feedback", str(fb_path), "--output", str(prop_path)],
            capsys,
        )
        raw_prop = json.loads(prop_path.read_text(encoding="utf-8"))

        # 1. Tamper with proposed delay inside proposal without regenerating -> rejected
        tampered = json.loads(json.dumps(raw_prop))
        tampered["proposed_manifest"]["interfaces"][0]["scenarios"][0]["driver"]["output_delay_max_ns"] = 7.7
        tampered_path = tmp_path / "tampered_prop.json"
        tampered_path.write_text(json.dumps(tampered, indent=2), encoding="utf-8")

        c_tamper, _, err_tamper = _run_cli(
            ["budget", "approve", "--proposal", str(tampered_path), "--confirm"],
            capsys,
        )
        assert c_tamper == 2
        assert "IOB-GOV-TAMPER" in err_tamper

        # 2. Mutate manifest cleanly (owner set advances revision 1 -> 2) -> original proposal is now STALE
        _run_cli(
            [
                "budget", "owner", "set",
                "--manifest", str(mpath),
                "--owner", "new-owner@example.com",
                "--timestamp", "2026-12-09T10:30:00Z",
            ],
            capsys,
        )
        c_stale, _, err_stale = _run_cli(
            ["budget", "approve", "--proposal", str(prop_path), "--confirm"],
            capsys,
        )
        assert c_stale == 2
        assert "IOB-GOV-STALE" in err_stale

    def test_reject_records_reason_and_retains_original_budget(self, tmp_path, capsys):
        mpath, fb_path = _write_case(tmp_path)
        _run_cli(
            [
                "budget", "owner", "set",
                "--manifest", str(mpath),
                "--owner", "soc-lead@example.com",
                "--timestamp", "2026-12-09T10:00:00Z",
            ],
            capsys,
        )
        orig_manifest_bytes = mpath.read_bytes()

        prop_path = tmp_path / "prop.json"
        _run_cli(
            ["budget", "update-from-sta", "--manifest", str(mpath), "--feedback", str(fb_path), "--output", str(prop_path)],
            capsys,
        )

        # Missing reason fails exit 2
        c_no_rsn, _, _ = _run_cli(["budget", "reject", "--proposal", str(prop_path)], capsys)
        assert c_no_rsn == 2

        c_rej, out_rej, _ = _run_cli(
            [
                "budget", "reject",
                "--proposal", str(prop_path),
                "--reason", "Keep 4.0ns cap; add register stage in drv",
                "--reviewer", "arch-lead@example.com",
                "--timestamp", "2026-12-09T12:00:00Z",
                "--format", "json",
            ],
            capsys,
        )
        assert c_rej == 0
        rej = json.loads(out_rej)
        assert rej["approval_status"] == "rejected"
        assert rej["rejected_by"] == "arch-lead@example.com"
        assert rej["rejected_at"] == "2026-12-09T12:00:00Z"
        assert "Keep 4.0ns cap" in rej["decision_reason"]
        # Original budget manifest untouched
        assert mpath.read_bytes() == orig_manifest_bytes


class TestTamperDetectionHistoryAndAuditReports:
    def test_content_hash_mismatch_and_history_tamper_detected(self, tmp_path, capsys):
        mpath, _ = _write_case(tmp_path)
        _run_cli(
            [
                "budget", "owner", "set",
                "--manifest", str(mpath),
                "--owner", "soc-lead@example.com",
                "--timestamp", "2026-12-09T10:00:00Z",
            ],
            capsys,
        )

        # Unauthorized manual edit to output_delay_max_ns inside manifest JSON
        tampered = json.loads(mpath.read_text(encoding="utf-8"))
        tampered["interfaces"][0]["scenarios"][0]["driver"]["output_delay_max_ns"] = 4.2
        mpath.write_text(json.dumps(tampered, indent=2), encoding="utf-8")

        c_rep, out_rep, _ = _run_cli(
            ["budget", "report", "--manifest", str(mpath), "--format", "json"],
            capsys,
        )
        assert c_rep == 1
        rep_json = json.loads(out_rep)
        assert rep_json["passed"] is False
        assert rep_json["governance"]["integrity_status"] == "TAMPERED"
        assert any(f["code"] == "IOB-GOV-001" for f in rep_json["findings"])

        # History CLI also flags TAMPERED with exit 1
        c_hist, out_hist, _ = _run_cli(
            ["budget", "history", "--manifest", str(mpath), "--format", "json"],
            capsys,
        )
        assert c_hist == 1
        hist_json = json.loads(out_hist)
        assert hist_json["integrity_status"] == "TAMPERED"

        # Tampered manifest blocks further owner mutation
        c_own, _, err_own = _run_cli(
            ["budget", "owner", "set", "--manifest", str(mpath), "--owner", "attacker@example.com"],
            capsys,
        )
        assert c_own == 2
        assert "IOB-GOV-001" in err_own

        # Restore hash, then tamper ONLY inside revision_history entry_hash -> IOB-GOV-002 detected
        tampered["content_hash"] = compute_budget_content_hash(tampered)
        tampered["revision_history"][0]["change_reason"] = "Rewritten history"
        mpath.write_text(json.dumps(tampered, indent=2), encoding="utf-8")
        gov = verify_manifest_governance(tampered)
        assert not gov.integrity_valid
        assert any(f.code == "IOB-GOV-002" for f in gov.findings)

    def test_governance_reports_history_and_export_changes_all_formats(self, tmp_path, capsys):
        mpath, fb_path = _write_case(tmp_path)
        _run_cli(
            [
                "budget", "owner", "set",
                "--manifest", str(mpath),
                "--owner", "soc-lead@example.com",
                "--required-approvers", "timing-lead@example.com",
                "--reason", "Assign SoC owner",
                "--timestamp", "2026-12-09T09:00:00Z",
            ],
            capsys,
        )
        base_copy = tmp_path / "rev1_manifest.json"
        base_copy.write_bytes(mpath.read_bytes())

        prop_path = tmp_path / "prop.json"
        _run_cli(
            ["budget", "update-from-sta", "--manifest", str(mpath), "--feedback", str(fb_path), "--output", str(prop_path)],
            capsys,
        )
        _run_cli(
            [
                "budget", "approve",
                "--proposal", str(prop_path),
                "--confirm",
                "--approver", "timing-lead@example.com",
                "--reason", "Approve STA closure adjustment",
                "--timestamp", "2026-12-09T10:00:00Z",
            ],
            capsys,
        )
        # Update SDC to match approved budget 4.4ns so validation passes cleanly
        (tmp_path / "drv.sdc").write_text(
            "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
            "set_output_delay -max -clock clk_sys 4.4 [get_ports {req_o}]\n"
            "set_output_delay -min -clock clk_sys 0.3 [get_ports {req_o}]\n",
            encoding="utf-8",
        )

        # 1. HTML report includes Governance Status, Revision History, Approval Audit Trail, Change Diff
        html_out = tmp_path / "gov_report.html"
        c_html, _, _ = _run_cli(
            ["budget", "report", "--manifest", str(mpath), "--format", "html", "-o", str(html_out)],
            capsys,
        )
        assert c_html == 0
        doc = html_out.read_text(encoding="utf-8")
        assert "Budget Governance, Ownership &amp; Audit Trail" in doc
        assert "Revision History" in doc
        assert "Approval Audit Trail" in doc
        assert "Budget-Change Diff Report" in doc
        assert "soc-lead@example.com" in doc
        assert "timing-lead@example.com" in doc
        assert "VERIFIED" in doc
        assert "APPROVED" in doc
        assert "http://" not in doc.lower() and "https://" not in doc.lower()

        # 2. CSV report on governed manifest includes governance columns
        c_csv, out_csv, _ = _run_cli(
            ["budget", "report", "--manifest", str(mpath), "--format", "csv"],
            capsys,
        )
        assert c_csv == 0
        csv_rows = list(csv.DictReader(io.StringIO(out_csv)))
        assert len(csv_rows) == 2
        assert csv_rows[0]["budget_owner"] == "soc-lead@example.com"
        assert csv_rows[0]["revision"] == "2"
        assert csv_rows[0]["approval_status"] == "approved"
        assert csv_rows[0]["integrity_status"] == "VERIFIED"

        # 3. rta budget history (text, json, csv, html)
        c_hjson, out_hjson, _ = _run_cli(
            ["budget", "history", "--manifest", str(mpath), "--format", "json"],
            capsys,
        )
        assert c_hjson == 0
        hdata = json.loads(out_hjson)
        assert len(hdata["revision_history"]) == 2
        assert len(hdata["approvals"]) == 1

        c_hcsv, out_hcsv, _ = _run_cli(
            ["budget", "history", "--manifest", str(mpath), "--format", "csv"],
            capsys,
        )
        assert c_hcsv == 0
        hrows = list(csv.DictReader(io.StringIO(out_hcsv)))
        assert len(hrows) == 2
        assert [r["action"] for r in hrows] == ["owner_set", "approved"]

        # 4. rta budget export-changes (revision history + --against diff + html/csv/json)
        changes_json = tmp_path / "changes.json"
        c_ex, _, _ = _run_cli(
            ["budget", "export-changes", "--manifest", str(mpath), "-o", str(changes_json)],
            capsys,
        )
        assert c_ex == 0
        ex_data = json.loads(changes_json.read_text(encoding="utf-8"))
        assert ex_data["integrity_status"] == "VERIFIED"
        assert ex_data["total_changes"] >= 2
        assert any(c["field"] == "driver.output_delay_max_ns" and c["after"] == 4.4 for c in ex_data["changes"])

        changes_against = tmp_path / "diff_against.csv"
        c_ag, _, _ = _run_cli(
            [
                "budget", "export-changes",
                "--manifest", str(mpath),
                "--against", str(base_copy),
                "-o", str(changes_against),
            ],
            capsys,
        )
        assert c_ag == 0
        ag_rows = list(csv.DictReader(io.StringIO(changes_against.read_text(encoding="utf-8"))))
        assert any(r["field"] == "driver.output_delay_max_ns" and r["before"] == "4.0" and r["after"] == "4.4" for r in ag_rows)

        changes_html = tmp_path / "changes.html"
        c_ch, _, _ = _run_cli(
            ["budget", "export-changes", "--manifest", str(mpath), "-o", str(changes_html)],
            capsys,
        )
        assert c_ch == 0
        ch_doc = changes_html.read_text(encoding="utf-8")
        assert "Budget-Change Diff Report" in ch_doc
        assert "driver.output_delay_max_ns" in ch_doc


def _make_approved_manifest(tmp_path: Path, capsys) -> tuple[Path, Path]:
    mpath, fb_path = _write_case(tmp_path)
    _run_cli(
        [
            "budget", "owner", "set",
            "--manifest", str(mpath),
            "--owner", "soc-lead@example.com",
            "--required-approvers", "timing-lead@example.com",
            "--reason", "Assign ownership",
            "--timestamp", "2026-12-09T09:00:00Z",
        ],
        capsys,
    )
    prop_path = tmp_path / "prop.json"
    _run_cli(
        ["budget", "update-from-sta", "--manifest", str(mpath), "--feedback", str(fb_path), "--output", str(prop_path)],
        capsys,
    )
    _run_cli(
        [
            "budget", "approve",
            "--proposal", str(prop_path),
            "--confirm",
            "--approver", "timing-lead@example.com",
            "--reason", "Initial approved STA rebalance",
            "--timestamp", "2026-12-09T10:00:00Z",
        ],
        capsys,
    )
    return mpath, fb_path


class TestCiVerifyGovernance:
    def test_valid_governed_manifest_and_non_governed_skip(self, tmp_path, capsys):
        # Non-governed legacy manifest skips cleanly (exit 0)
        legacy_dir = tmp_path / "legacy"
        legacy_dir.mkdir()
        legacy_m, _ = _write_case(legacy_dir)
        c_skip, out_skip, _ = _run_cli(
            ["budget", "verify-governance", "--manifest", str(legacy_m), "--format", "json"],
            capsys,
        )
        assert c_skip == 0
        skip_data = json.loads(out_skip)
        assert skip_data["status"] == "SKIPPED_NON_GOVERNED"
        assert skip_data["governed"] is False

        # Text mode also succeeds cleanly on non-governed manifest
        c_sk_txt, out_sk_txt, _ = _run_cli(
            ["budget", "verify-governance", "--manifest", str(legacy_m)],
            capsys,
        )
        assert c_sk_txt == 0
        assert "SKIPPED_NON_GOVERNED" in out_sk_txt

        # Approved governed manifest passes with --require-approvals & --fail-on-missing-owner
        gov_dir = tmp_path / "gov"
        gov_dir.mkdir()
        mpath, _ = _make_approved_manifest(gov_dir, capsys)
        c_ok, out_ok, err_ok = _run_cli(
            [
                "budget", "verify-governance",
                "--manifest", str(mpath),
                "--require-approvals",
                "--fail-on-missing-owner",
                "--format", "json",
            ],
            capsys,
        )
        assert c_ok == 0, err_ok
        ok_data = json.loads(out_ok)
        assert ok_data["status"] == "VERIFIED"
        assert ok_data["passed"] is True
        assert ok_data["owner"] == "soc-lead@example.com"
        assert ok_data["revision"] == 2
        assert ok_data["approval_status"] == "approved"
        assert ok_data["findings"] == []

        c_txt, out_txt, _ = _run_cli(
            [
                "budget", "verify-governance",
                "--manifest", str(mpath),
                "--require-approvals",
                "--fail-on-missing-owner",
            ],
            capsys,
        )
        assert c_txt == 0
        assert "VERIFIED" in out_txt
        assert "soc-lead@example.com" in out_txt

    def test_tampered_content_broken_chain_and_missing_approval_fail(self, tmp_path, capsys):
        mpath, _ = _make_approved_manifest(tmp_path, capsys)
        orig_raw = json.loads(mpath.read_text(encoding="utf-8"))

        # 1. Tampered budget delay -> exit 1 with actionable file/field/revision/hashes
        tampered = json.loads(json.dumps(orig_raw))
        tampered["interfaces"][0]["scenarios"][0]["driver"]["output_delay_max_ns"] = 5.1
        mpath.write_text(json.dumps(tampered, indent=2), encoding="utf-8")

        c_t, out_t, _ = _run_cli(
            ["budget", "verify-governance", "--manifest", str(mpath), "--format", "json"],
            capsys,
        )
        assert c_t == 1
        t_data = json.loads(out_t)
        assert t_data["status"] == "FAILED"
        f_hash = next(f for f in t_data["findings"] if f["code"] == "IOB-GOV-001")
        assert f_hash["field"] == "content_hash"
        assert f_hash["revision"] == 2
        assert f_hash["expected_value"].startswith("sha256:")
        assert f_hash["actual_value"] == orig_raw["content_hash"]

        # Text output also includes actionable file, field, rev, expected/actual hash
        c_tt, out_tt, _ = _run_cli(
            ["budget", "verify-governance", "--manifest", str(mpath)],
            capsys,
        )
        assert c_tt == 1
        assert "[IOB-GOV-001]" in out_tt
        assert "field=content_hash" in out_tt
        assert "rev=2" in out_tt
        assert "expected=" in out_tt and "actual=" in out_tt

        # 2. Broken revision_history chain -> exit 1 (IOB-GOV-002)
        broken_chain = json.loads(json.dumps(orig_raw))
        broken_chain["revision_history"][1]["previous_content_hash"] = "sha256:" + "0" * 64
        mpath.write_text(json.dumps(broken_chain, indent=2), encoding="utf-8")

        c_bc, out_bc, _ = _run_cli(
            ["budget", "verify-governance", "--manifest", str(mpath), "--format", "json"],
            capsys,
        )
        assert c_bc == 1
        bc_data = json.loads(out_bc)
        assert any(f["code"] == "IOB-GOV-002" for f in bc_data["findings"])

        # 3. Missing approval / draft manifest with --require-approvals & --fail-on-missing-owner
        draft_dir = tmp_path / "draft"
        draft_dir.mkdir()
        draft_m, _ = _write_case(draft_dir)
        _run_cli(
            [
                "budget", "owner", "set",
                "--manifest", str(draft_m),
                "--required-approvers", "timing-lead@example.com",
                "--timestamp", "2026-12-09T09:00:00Z",
            ],
            capsys,
        )
        c_ma, out_ma, _ = _run_cli(
            [
                "budget", "verify-governance",
                "--manifest", str(draft_m),
                "--require-approvals",
                "--fail-on-missing-owner",
                "--format", "json",
            ],
            capsys,
        )
        assert c_ma == 1
        ma_codes = {f["code"] for f in json.loads(out_ma)["findings"]}
        assert "IOB-GOV-005" in ma_codes
        assert "IOB-GOV-007" in ma_codes

        # 4. Schema error / missing file -> exit 2
        c_bad, _, _ = _run_cli(
            ["budget", "verify-governance", "--manifest", str(tmp_path / "does_not_exist.json")],
            capsys,
        )
        assert c_bad == 2

    def test_git_base_ref_unapproved_change_and_outside_repo_degradation(self, tmp_path, capsys):
        # 1. Outside a Git repo, --base-ref degrades gracefully without error
        non_git = tmp_path / "no_git"
        non_git.mkdir()
        m_ng, _ = _make_approved_manifest(non_git, capsys)
        c_ng, out_ng, _ = _run_cli(
            [
                "budget", "verify-governance",
                "--manifest", str(m_ng),
                "--base-ref", "main",
                "--require-approvals",
                "--format", "json",
            ],
            capsys,
        )
        assert c_ng == 0
        ng_data = json.loads(out_ng)
        assert ng_data["git_comparison"]["status"] == "UNAVAILABLE"

        # 2. Real Git repository: detect unapproved changes vs base_ref
        repo = tmp_path / "git_repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "ci@example.com"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "CI"], cwd=str(repo), check=True, capture_output=True)

        m_git, _ = _make_approved_manifest(repo, capsys)
        subprocess.run(["git", "add", "."], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "base approved budget"], cwd=str(repo), check=True, capture_output=True)

        # Unchanged manifest vs main passes
        c_same, out_same, _ = _run_cli(
            [
                "budget", "verify-governance",
                "--manifest", str(m_git),
                "--base-ref", "main",
                "--require-approvals",
                "--fail-on-unapproved-change",
                "--format", "json",
            ],
            capsys,
        )
        assert c_same == 0
        assert json.loads(out_same)["git_comparison"]["changed"] is False

        # Modify budget via owner set (increments revision + valid content_hash, but NO new approval)
        raw = json.loads(m_git.read_text(encoding="utf-8"))
        raw["interfaces"][0]["scenarios"][0]["driver"]["output_delay_max_ns"] = 4.5
        m_git.write_text(json.dumps(raw, indent=2), encoding="utf-8")

        # Direct edit without revision or approval -> fails IOB-GOV-001 + IOB-GOV-006
        c_unrev, out_unrev, _ = _run_cli(
            [
                "budget", "verify-governance",
                "--manifest", str(m_git),
                "--base-ref", "main",
                "--fail-on-unapproved-change",
                "--format", "json",
            ],
            capsys,
        )
        assert c_unrev == 1
        unrev_codes = {f["code"] for f in json.loads(out_unrev)["findings"]}
        assert "IOB-GOV-006" in unrev_codes

        # Even if content_hash + revision_history are updated via a fresh feedback+approve cycle, passing works
        # First restore to committed base and run a proper update-from-sta -> approve flow
        subprocess.run(["git", "checkout", "--", "budget.json"], cwd=str(repo), check=True, capture_output=True)
        fb2 = repo / "fb2.json"
        fb2.write_text(
            json.dumps({
                "chip": "gov_soc",
                "records": [{
                    "chip": "gov_soc", "scenario": "functional_ss_slow", "mode": "functional",
                    "corner": "ss_slow", "check_type": "setup", "interface": "if_a",
                    "driver_block": "drv", "receiver_block": "rcv", "clock": "clk_sys",
                    "port": "req_o", "direction": "output", "arrival_ns": 4.6,
                    "required_ns": 4.4, "slack_ns": -0.2, "worst_path": "drv/Q -> req_o",
                    "source_report": "sta2.rpt",
                }],
            }),
            encoding="utf-8",
        )
        prop2 = repo / "prop2.json"
        _run_cli(
            ["budget", "update-from-sta", "--manifest", str(m_git), "--feedback", str(fb2), "--output", str(prop2)],
            capsys,
        )
        _run_cli(
            [
                "budget", "approve",
                "--proposal", str(prop2),
                "--confirm",
                "--approver", "timing-lead@example.com",
                "--reason", "Approve rev 3 timing rebalance",
                "--timestamp", "2026-12-10T10:00:00Z",
            ],
            capsys,
        )
        c_app_vs_base, out_app_vs_base, err_app_vs_base = _run_cli(
            [
                "budget", "verify-governance",
                "--manifest", str(m_git),
                "--base-ref", "main",
                "--require-approvals",
                "--fail-on-unapproved-change",
                "--format", "json",
            ],
            capsys,
        )
        assert c_app_vs_base == 0, err_app_vs_base
        app_cmp = json.loads(out_app_vs_base)
        assert app_cmp["status"] == "VERIFIED"
        assert app_cmp["revision"] == 3
        assert app_cmp["git_comparison"]["changed"] is True
        assert app_cmp["git_comparison"]["change_count"] >= 1


class TestAsymmetricApprovalSigning:
    def test_rfc8032_ed25519_vectors(self):
        from rta.engine.budget.ed25519 import derive_public_key, sign_message, verify_signature

        # Official RFC 8032 Section 7.1 Test Vectors 1 & 2
        vectors = [
            (
                bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"),
                bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"),
                b"",
                bytes.fromhex(
                    "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
                    "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
                ),
            ),
            (
                bytes.fromhex("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb"),
                bytes.fromhex("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c"),
                b"\x72",
                bytes.fromhex(
                    "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
                    "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"
                ),
            ),
        ]
        for seed, expected_pub, msg, expected_sig in vectors:
            pub = derive_public_key(seed)
            assert pub == expected_pub
            sig = sign_message(seed, msg)
            assert sig == expected_sig
            assert verify_signature(pub, msg, sig) is True
            # Flip 1 bit -> fails cleanly
            bad_msg = b"x" if not msg else bytes([msg[0] ^ 1])
            assert verify_signature(pub, bad_msg, sig) is False

    def test_valid_ed25519_signature_passes_and_tampered_payload_fails(self, tmp_path, capsys):
        mpath, fb_path = _write_case(tmp_path)
        _run_cli(
            [
                "budget", "owner", "set",
                "--manifest", str(mpath),
                "--owner", "soc-lead@example.com",
                "--required-approvers", "timing-lead@example.com",
                "--timestamp", "2026-12-10T00:00:00Z",
            ],
            capsys,
        )

        # Generate keypair and register public key into isolated repo config .rta/governance_keys.json
        priv_key = tmp_path / "keys" / "timing_lead.priv.json"
        pub_key = tmp_path / "keys" / "timing_lead.pub.json"
        key_cfg = tmp_path / ".rta" / "governance_keys.json"
        c_kg, out_kg, err_kg = _run_cli(
            [
                "budget", "keygen",
                "--output", str(priv_key),
                "--public-out", str(pub_key),
                "--approver", "timing-lead@example.com",
                "--key-id", "timing-lead-2026",
                "--update-key-config", str(key_cfg),
                "--format", "json",
            ],
            capsys,
        )
        assert c_kg == 0, err_kg
        kg_info = json.loads(out_kg)
        assert kg_info["algorithm"] == "ed25519"
        assert kg_info["public_key"].startswith("ed25519:")

        prop_path = tmp_path / "prop.json"
        _run_cli(
            ["budget", "update-from-sta", "--manifest", str(mpath), "--feedback", str(fb_path), "--output", str(prop_path)],
            capsys,
        )
        c_app, out_app, err_app = _run_cli(
            [
                "budget", "approve",
                "--proposal", str(prop_path),
                "--confirm",
                "--approver", "timing-lead@example.com",
                "--signing-key", str(priv_key),
                "--reason", "Signed approval",
                "--timestamp", "2026-12-10T00:05:00Z",
                "--format", "json",
            ],
            capsys,
        )
        assert c_app == 0, err_app
        app_payload = json.loads(out_app)
        assert app_payload["signature"]["algorithm"] == "ed25519"
        assert app_payload["signature"]["key_id"] == "timing-lead-2026"

        # 1. verify-governance passes with configured key config & --require-signatures
        c_ok, out_ok, err_ok = _run_cli(
            [
                "budget", "verify-governance",
                "--manifest", str(mpath),
                "--require-approvals",
                "--require-signatures",
                "--format", "json",
            ],
            capsys,
        )
        assert c_ok == 0, err_ok
        ver_ok = json.loads(out_ok)
        assert ver_ok["status"] == "VERIFIED"
        assert ver_ok["signature_status"] == "VERIFIED"

        # Also passes via explicit --public-key
        c_pk, out_pk, _ = _run_cli(
            [
                "budget", "verify-governance",
                "--manifest", str(mpath),
                "--public-key", str(pub_key),
                "--require-signatures",
                "--format", "json",
            ],
            capsys,
        )
        assert c_pk == 0
        assert json.loads(out_pk)["signature_status"] == "VERIFIED"

        # 2. Tamper budget delay AND attacker recomputes content_hash locally WITHOUT private key -> FAILS IOB-GOV-SIG
        tampered = json.loads(mpath.read_text(encoding="utf-8"))
        tampered["interfaces"][0]["scenarios"][0]["driver"]["output_delay_max_ns"] = 7.5
        recomputed_h = compute_budget_content_hash(tampered)
        tampered["content_hash"] = recomputed_h
        tampered["approvals"][0]["content_hash"] = recomputed_h
        tampered["revision_history"][1]["content_hash"] = recomputed_h
        from rta.engine.budget.governance import compute_history_entry_hash
        tampered["revision_history"][1]["entry_hash"] = compute_history_entry_hash(tampered["revision_history"][1])
        mpath.write_text(json.dumps(tampered, indent=2), encoding="utf-8")

        c_tamper, out_tamper, _ = _run_cli(
            [
                "budget", "verify-governance",
                "--manifest", str(mpath),
                "--require-approvals",
                "--require-signatures",
                "--format", "json",
            ],
            capsys,
        )
        assert c_tamper == 1
        tamper_res = json.loads(out_tamper)
        assert tamper_res["signature_status"] == "FAILED"
        assert any(f["code"] == "IOB-GOV-SIG" for f in tamper_res["findings"])

    def test_missing_key_degrades_cleanly_unless_require_signatures(self, tmp_path, capsys):
        mpath, fb_path = _write_case(tmp_path)
        _run_cli(
            [
                "budget", "owner", "set",
                "--manifest", str(mpath),
                "--owner", "soc-lead@example.com",
                "--required-approvers", "timing-lead@example.com",
                "--timestamp", "2026-12-10T00:00:00Z",
            ],
            capsys,
        )
        priv_key = tmp_path / "timing.priv.json"
        _run_cli(
            [
                "budget", "keygen",
                "--output", str(priv_key),
                "--approver", "timing-lead@example.com",
            ],
            capsys,
        )
        prop_path = tmp_path / "prop.json"
        _run_cli(
            ["budget", "update-from-sta", "--manifest", str(mpath), "--feedback", str(fb_path), "--output", str(prop_path)],
            capsys,
        )
        _run_cli(
            [
                "budget", "approve",
                "--proposal", str(prop_path),
                "--confirm",
                "--approver", "timing-lead@example.com",
                "--signing-key", str(priv_key),
                "--timestamp", "2026-12-10T00:05:00Z",
            ],
            capsys,
        )

        # With NO key config present (.rta/governance_keys.json absent or empty) -> degrades cleanly (exit 0)
        empty_cfg = tmp_path / "empty_keys.json"
        empty_cfg.write_text(json.dumps({"schema_version": 1, "algorithm": "ed25519", "require_signatures": False, "keys": {}}), encoding="utf-8")

        c_deg, out_deg, _ = _run_cli(
            [
                "budget", "verify-governance",
                "--manifest", str(mpath),
                "--key-config", str(empty_cfg),
                "--require-approvals",
                "--format", "json",
            ],
            capsys,
        )
        assert c_deg == 0
        deg_res = json.loads(out_deg)
        assert deg_res["status"] == "VERIFIED"
        assert deg_res["signature_status"] == "UNVERIFIED_MISSING_KEY"

        # Passing --require-signatures without any configured key -> fails (IOB-GOV-SIG)
        c_req, out_req, _ = _run_cli(
            [
                "budget", "verify-governance",
                "--manifest", str(mpath),
                "--key-config", str(empty_cfg),
                "--require-signatures",
                "--format", "json",
            ],
            capsys,
        )
        assert c_req == 1
        assert any(f["code"] == "IOB-GOV-SIG" for f in json.loads(out_req)["findings"])



def test_approve_current_manifest_without_sta_proposal(tmp_path, capsys):
    """`budget approve --current` approves the manifest as-is and satisfies --require-approvals."""
    import shutil
    demo = ROOT / "rta" / "examples" / "budget_demo"
    work = tmp_path / "demo"
    shutil.copytree(demo, work)
    manifest = work / "io_budget.json"

    code, out, err = _run_cli(
        ["budget", "approve", "--manifest", str(manifest), "--current",
         "--approver", "lead@example.org", "--confirm"], capsys)
    assert code == 0, err
    assert "Approved proposal" in out

    code, out, err = _run_cli(
        ["budget", "verify-governance", "--manifest", str(manifest), "--require-approvals"], capsys)
    assert code == 0, err
    assert "VERIFIED" in out