"""Corpus regression tests running all PrimeTime, Tempus, and OpenSTA fixtures through ``rta budget import-sta``."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import cli  # noqa: E402
from sta_feedback import validate_sta_feedback_data  # noqa: E402

CORPUS_DIR = REPO_ROOT / "tests" / "fixtures" / "sta_reports"
CORPUS_MANIFEST = CORPUS_DIR / "manifest.yaml"
CORPUS_DATA = yaml.safe_load(CORPUS_MANIFEST.read_text(encoding="utf-8"))
BUDGET_MANIFEST = REPO_ROOT / CORPUS_DATA["budget_manifest"]


def _run_cli(argv, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    cap = capsys.readouterr()
    return exc.value.code, cap.out, cap.err


@pytest.mark.parametrize(
    "entry",
    CORPUS_DATA["fixtures"],
    ids=[f"{e['tool']}:{e['file']}" for e in CORPUS_DATA["fixtures"]],
)
def test_sta_corpus_fixture_via_import_sta(entry: dict, tmp_path: Path, capsys):
    rpt_path = CORPUS_DIR / entry["file"]
    assert rpt_path.is_file(), f"Missing fixture: {rpt_path}"

    out_json = tmp_path / f"{rpt_path.stem}_feedback.json"
    argv = [
        "budget",
        "import-sta",
        "--manifest",
        str(BUDGET_MANIFEST),
        "--feedback",
        str(rpt_path),
        "--block",
        "sram",
        "--output",
        str(out_json),
    ]
    if entry.get("strict"):
        argv.append("--strict")

    code, _, err = _run_cli(argv, capsys)
    assert code == entry["expected_exit"], f"Unexpected exit={code}, stderr={err}"

    if entry["expected_error"]:
        assert entry["expected_error"] in err
        assert "file=" in err and "tool=" in err and "port=" in err and "reason=" in err

    if entry["expected_exit"] != 0 and not out_json.is_file():
        return

    payload = json.loads(out_json.read_text(encoding="utf-8"))
    validate_sta_feedback_data(payload)

    assert payload["source_tool"] == entry["tool"]
    cov = payload["coverage"]
    assert cov["parsed_reports"] == 1
    assert cov["mapped_paths"] >= entry["mapped_path_count"]
    assert cov["unmapped_paths"] == entry.get("expected_unmapped", 0)
    if entry.get("expected_warning"):
        assert cov["warnings"] >= 1
        assert all(
            k in payload["warnings"][0]
            for k in ("file", "line", "tool", "scenario", "interface", "port", "reason")
        )
    if entry.get("expected_unsupported"):
        assert cov["unsupported_constructs"] >= entry["expected_unsupported"]

    target_recs = [
        r for r in payload["records"]
        if r["interface"] == entry["interface"]
        and r["check_type"] == entry["check_type"]
        and (entry["scenario"] == "-" or r["scenario"] == entry["scenario"])
    ]
    assert target_recs, f"Expected record for {entry['interface']} ({entry['scenario']}/{entry['check_type']})"
    worst_rec = min(target_recs, key=lambda r: r["slack_ns"])
    assert worst_rec["slack_ns"] == pytest.approx(entry["worst_slack"], abs=1e-6)


def test_sta_corpus_covers_all_three_tools_and_non_strict_unmapped_report(tmp_path: Path, capsys):
    tools = {e["tool"] for e in CORPUS_DATA["fixtures"] if e["expected_exit"] == 0}
    assert tools == {"primetime", "tempus", "opensta"}

    # Same unmapped/warning fixture passes exit 0 when --strict is omitted, preserving coverage
    out_json = tmp_path / "non_strict.json"
    code, _, _ = _run_cli(
        [
            "budget",
            "import-sta",
            "--manifest",
            str(BUDGET_MANIFEST),
            "--feedback",
            str(CORPUS_DIR / "pt_unmapped_warn.rpt"),
            "--output",
            str(out_json),
        ],
        capsys,
    )
    assert code == 0
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["coverage"]["mapped_paths"] == 1
    assert payload["coverage"]["unmapped_paths"] == 1
    assert payload["coverage"]["warnings"] == 1
    assert payload["unmapped_paths"][0]["port"] == "ext_mystery_sig"
    assert all(
        k in payload["unmapped_paths"][0]
        for k in ("file", "line", "tool", "scenario", "interface", "port", "reason")
    )
