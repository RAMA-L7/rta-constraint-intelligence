"""Tests for the reproducible offline PULP Croc governance lifecycle demo."""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
DEMO_SCRIPT = ROOT / "scripts" / "demo" / "governance_demo.py"


def test_croc_governance_demo_cli_deterministic_and_artifacts(tmp_path: Path):
    run1 = tmp_path / "run1"
    run2 = tmp_path / "run2"

    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    proc1 = subprocess.run(
        [sys.executable, str(DEMO_SCRIPT), "--out-dir", str(run1)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    assert proc1.returncode == 0, f"Demo failed:\nSTDOUT:\n{proc1.stdout}\nSTDERR:\n{proc1.stderr}"
    assert "VERIFIED" in proc1.stdout
    assert "IOB-GOV-TAMPER" in proc1.stdout
    assert "never STA signoff or formal CDC signoff" in proc1.stdout

    proc2 = subprocess.run(
        [sys.executable, str(DEMO_SCRIPT), "--out-dir", str(run2), "--quiet"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    assert proc2.returncode == 0, proc2.stderr

    html1 = run1 / "governance_demo_report.html"
    audit1 = run1 / "governance_demo_audit.json"
    csv1 = run1 / "governance_demo_changes.csv"

    assert html1.is_file()
    assert audit1.is_file()
    assert csv1.is_file()

    # Deterministic artifacts across independent output directories (normalizing output directory prefix)
    norm_html1 = html1.read_text(encoding="utf-8").replace(str(run1.resolve()), "OUT_DIR")
    norm_html2 = (run2 / "governance_demo_report.html").read_text(encoding="utf-8").replace(str(run2.resolve()), "OUT_DIR")
    assert norm_html1 == norm_html2
    assert audit1.read_text(encoding="utf-8") == (run2 / "governance_demo_audit.json").read_text(encoding="utf-8")
    assert csv1.read_text(encoding="utf-8") == (run2 / "governance_demo_changes.csv").read_text(encoding="utf-8")

    # Validate audit JSON payload
    audit = json.loads(audit1.read_text(encoding="utf-8"))
    assert audit["deterministic"] is True
    assert audit["offline"] is True
    assert audit["tampered_proposal_check"]["blocked"] is True
    assert audit["tampered_proposal_check"]["exit_code"] == 2
    assert audit["tampered_proposal_check"]["error_code"] == "IOB-GOV-TAMPER"
    assert audit["sta_import_coverage"]["mapped_paths"] == 2
    assert audit["sta_import_coverage"]["unmapped_paths"] == 0
    assert audit["verify_governance"]["status"] == "VERIFIED"
    assert audit["verify_governance"]["passed"] is True
    assert audit["verify_governance"]["revision"] == 2
    assert audit["verify_governance"]["approval_status"] == "approved"
    assert len(audit["governance_history"]["revision_history"]) == 2
    assert len(audit["governance_history"]["approvals"]) == 1
    assert "do not equal STA signoff or formal CDC signoff" in audit["disclaimer"]

    # Validate offline self-contained HTML report
    html_text = html1.read_text(encoding="utf-8")
    assert "Budget Governance, Ownership &amp; Audit Trail" in html_text
    assert "Revision History" in html_text
    assert "Approval Audit Trail" in html_text
    assert "Budget-Change Diff Report" in html_text
    assert "timing-lead@example.com" in html_text
    assert "VERIFIED" in html_text
    assert "Budget PASS does not equal STA signoff" in html_text
    assert "<script" not in html_text.lower()
    assert "http://" not in html_text.lower()
    assert "https://" not in html_text.lower()

    # Validate change diff CSV
    with csv1.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 6
    assert any(
        r["interface"] == "croc_to_user"
        and r["field"] == "driver.output_delay_max_ns"
        and r["before"] == "3.6"
        and r["after"] == "4.05"
        for r in rows
    )
    assert all(r["integrity_status"] == "VERIFIED" for r in rows)
