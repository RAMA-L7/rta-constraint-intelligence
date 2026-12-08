"""Tests for structured waivers (--waivers) and SARIF 2.1.0 output (--format sarif)."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cli
from checker import check_sdc
from waivers import (
    WaiverError,
    apply_waivers,
    compute_finding_id,
    load_waivers,
    validate_waiver_data,
)


def _run_cli(argv, capsys):
    with pytest.raises(SystemExit) as exc_info:
        cli.main(argv)
    captured = capsys.readouterr()
    return exc_info.value.code, captured.out, captured.err


# SDC that triggers an error (SDC-014 negative period) + warnings cleanly.
ERROR_SDC = (
    "# corner: tt_1p0v_25c\n"
    "set sdc_version 2.2\n"
    "create_clock -name bad_clk -period -5.0 [get_ports clk]\n"
)

CLEAN_SDC = (
    "# corner: tt_1p0v_25c\n"
    "set sdc_version 2.2\n"
    "create_clock -name clk -period 10.0 [get_ports clk]\n"
    "set_input_delay -clock clk -max 2.0 -min 0.5 [get_ports din]\n"
    "set_output_delay -clock clk -max 2.0 -min 0.5 [get_ports dout]\n"
    "set_clock_uncertainty -setup 0.15 [get_clocks clk]\n"
    "set_clock_uncertainty -hold 0.10 [get_clocks clk]\n"
)


class TestSarifOutput:
    def test_sarif_2_1_0_structure_and_deterministic_fingerprints(self, tmp_path, capsys):
        sdc_path = tmp_path / "design.sdc"
        sdc_path.write_text(ERROR_SDC, encoding="utf-8")

        code1, out1, _ = _run_cli(["check", str(sdc_path), "--format", "sarif"], capsys)
        assert code1 == 1
        doc1 = json.loads(out1)

        code2, out2, _ = _run_cli(["check", str(sdc_path), "--format", "sarif"], capsys)
        assert code2 == 1
        doc2 = json.loads(out2)

        assert doc1["version"] == "2.1.0"
        assert "sarif-schema-2.1.0" in doc1["$schema"]
        assert len(doc1["runs"]) == 1

        run = doc1["runs"][0]
        driver = run["tool"]["driver"]
        assert driver["name"] == "Rta"
        assert "semanticVersion" in driver
        assert isinstance(driver["rules"], list) and len(driver["rules"]) >= 1

        rule_ids = {r["id"] for r in driver["rules"]}
        for r in driver["rules"]:
            assert "shortDescription" in r and "text" in r["shortDescription"]
            assert r["defaultConfiguration"]["level"] in ("error", "warning", "note")

        results = run["results"]
        assert len(results) >= 1
        assert any(res["ruleId"] in rule_ids and res["level"] == "error" for res in results)

        for res in results:
            assert res["ruleId"] in rule_ids
            assert res["level"] in ("error", "warning", "note")
            assert isinstance(res["message"]["text"], str) and res["message"]["text"]
            loc = res["locations"][0]["physicalLocation"]
            assert loc["artifactLocation"]["uri"].endswith("design.sdc")
            if "region" in loc:
                assert loc["region"]["startLine"] >= 1
            fp = res["fingerprints"]["rta/findingId/v1"]
            pfp = res["partialFingerprints"]["rta/findingId/v1"]
            assert fp.startswith(f"{res['ruleId']}:")
            assert fp == pfp

        # Fingerprints must be deterministic across identical runs
        fps1 = [r["fingerprints"]["rta/findingId/v1"] for r in doc1["runs"][0]["results"]]
        fps2 = [r["fingerprints"]["rta/findingId/v1"] for r in doc2["runs"][0]["results"]]
        assert fps1 == fps2

    def test_sarif_output_to_file_and_verbose_info(self, tmp_path, capsys):
        sdc_path = tmp_path / "clean.sdc"
        out_path = tmp_path / "out.sarif"
        sdc_path.write_text(CLEAN_SDC, encoding="utf-8")

        code, _out, _err = _run_cli(
            ["check", str(sdc_path), "--format", "sarif", "--verbose", "-o", str(out_path)],
            capsys,
        )
        assert code in (0, 1)
        doc = json.loads(out_path.read_text(encoding="utf-8"))
        assert doc["version"] == "2.1.0"
        assert doc["runs"][0]["tool"]["driver"]["name"] == "Rta"


class TestWaivers:
    def _error_waivers_for_sdc(self, sdc_text: str, expires_on=None):
        res = check_sdc(sdc_text)
        waivers = []
        for iss in res.errors:
            fid = compute_finding_id(iss, logical=res.logical)
            entry = {
                "id": fid,
                "rule_id": iss.code,
                "reason": "Approved signoff waiver",
                "author": "qa@example.com",
            }
            if expires_on is not None:
                entry["expires_on"] = expires_on
            waivers.append(entry)
        assert waivers, "expected at least one error finding in test SDC"
        return waivers

    def test_active_waivers_clear_exit_code_and_report_counts(self, tmp_path, capsys):
        sdc_path = tmp_path / "err.sdc"
        sdc_path.write_text(ERROR_SDC, encoding="utf-8")
        waivers = self._error_waivers_for_sdc(ERROR_SDC, expires_on="2099-12-31")

        waiver_path = tmp_path / "waivers.json"
        waiver_path.write_text(json.dumps({"waivers": waivers}), encoding="utf-8")

        code, out, _err = _run_cli(
            ["check", str(sdc_path), "--waivers", str(waiver_path), "--json"],
            capsys,
        )
        assert code == 0
        payload = json.loads(out)
        assert payload["summary"]["errors"] == 0
        assert payload["waivers"]["active_count"] == len(waivers)
        assert payload["waivers"]["expired_count"] == 0
        assert payload["waivers"]["stale_count"] == 0

        # Also check text mode reporting
        code_txt, out_txt, _ = _run_cli(
            ["check", str(sdc_path), "--waivers", str(waiver_path)],
            capsys,
        )
        assert code_txt == 0
        assert f"Waivers: active={len(waivers)} expired=0 stale=0" in out_txt

    def test_yaml_waiver_file_supported_without_external_deps(self, tmp_path, capsys):
        sdc_path = tmp_path / "err.sdc"
        sdc_path.write_text(ERROR_SDC, encoding="utf-8")
        waivers = self._error_waivers_for_sdc(ERROR_SDC)

        lines = ["waivers:"]
        for w in waivers:
            lines.append(f'  - id: "{w["id"]}"')
            lines.append(f'    rule_id: "{w["rule_id"]}"')
            lines.append(f'    reason: "{w["reason"]}"')
            lines.append(f'    author: "{w["author"]}"')
        waiver_yaml = tmp_path / "waivers.yaml"
        waiver_yaml.write_text("\n".join(lines) + "\n", encoding="utf-8")

        code, out, _ = _run_cli(
            ["check", str(sdc_path), "--waivers", str(waiver_yaml), "--json"],
            capsys,
        )
        assert code == 0
        payload = json.loads(out)
        assert payload["waivers"]["active_count"] == len(waivers)

    def test_expired_waiver_keeps_finding_active_and_fails_exit_1(self, tmp_path, capsys):
        sdc_path = tmp_path / "err.sdc"
        sdc_path.write_text(ERROR_SDC, encoding="utf-8")
        waivers = self._error_waivers_for_sdc(ERROR_SDC, expires_on="2020-01-01")

        waiver_path = tmp_path / "expired_waivers.json"
        waiver_path.write_text(json.dumps({"waivers": waivers}), encoding="utf-8")

        code, out, _ = _run_cli(
            ["check", str(sdc_path), "--waivers", str(waiver_path), "--json"],
            capsys,
        )
        assert code == 1
        payload = json.loads(out)
        assert payload["summary"]["errors"] == len(waivers)
        assert payload["waivers"]["active_count"] == 0
        assert payload["waivers"]["expired_count"] == len(waivers)
        assert payload["waivers"]["stale_count"] == 0

        code_txt, out_txt, _ = _run_cli(
            ["check", str(sdc_path), "--waivers", str(waiver_path)],
            capsys,
        )
        assert code_txt == 1
        assert "[EXPIRED WAIVER]" in out_txt

    def test_stale_waiver_reported_when_unmatched(self, tmp_path, capsys):
        sdc_path = tmp_path / "clean.sdc"
        sdc_path.write_text(CLEAN_SDC, encoding="utf-8")
        waiver_path = tmp_path / "stale_waivers.json"
        waiver_path.write_text(
            json.dumps({
                "waivers": [
                    {
                        "id": "SDC-999:0000000000000000",
                        "rule_id": "SDC-999",
                        "reason": "Old finding resolved in RTL",
                        "author": "qa@example.com",
                        "expires_on": "2099-01-01",
                    }
                ]
            }),
            encoding="utf-8",
        )

        code, out, _ = _run_cli(
            ["check", str(sdc_path), "--waivers", str(waiver_path), "--json"],
            capsys,
        )
        assert code == 0
        payload = json.loads(out)
        assert payload["waivers"]["active_count"] == 0
        assert payload["waivers"]["stale_count"] == 1
        assert payload["waivers"]["stale"][0]["id"] == "SDC-999:0000000000000000"

        code_txt, out_txt, _ = _run_cli(
            ["check", str(sdc_path), "--waivers", str(waiver_path)],
            capsys,
        )
        assert code_txt == 0
        assert "[STALE WAIVER]" in out_txt

    def test_sarif_embeds_waivers_in_run_properties(self, tmp_path, capsys):
        sdc_path = tmp_path / "err.sdc"
        sdc_path.write_text(ERROR_SDC, encoding="utf-8")
        waivers = self._error_waivers_for_sdc(ERROR_SDC)
        waiver_path = tmp_path / "waivers.json"
        waiver_path.write_text(json.dumps({"waivers": waivers}), encoding="utf-8")

        code, out, _ = _run_cli(
            ["check", str(sdc_path), "--waivers", str(waiver_path), "--format", "sarif"],
            capsys,
        )
        assert code == 0
        doc = json.loads(out)
        assert doc["runs"][0]["properties"]["waivers"]["active_count"] == len(waivers)
        assert not any(r["level"] == "error" for r in doc["runs"][0]["results"])

    @pytest.mark.parametrize("bad_doc", [
        [],
        "not-a-dict",
        {},
        {"waivers": "not-a-list"},
        {"waivers": ["not-an-object"]},
        {"waivers": [{"rule_id": "SDC-014", "reason": "x", "author": "a"}]},
        {"waivers": [{"id": "", "rule_id": "SDC-014", "reason": "x", "author": "a"}]},
        {"waivers": [{"id": "SDC-014:1", "reason": "x", "author": "a"}]},
        {"waivers": [{"id": "SDC-014:1", "rule_id": "SDC-014", "author": "a"}]},
        {"waivers": [{"id": "SDC-014:1", "rule_id": "SDC-014", "reason": "x"}]},
        {"waivers": [{"id": "SDC-014:1", "rule_id": "SDC-014", "reason": "x", "author": "a", "expires_on": "2026/01/01"}]},
        {"waivers": [{"id": "SDC-014:1", "rule_id": "SDC-014", "reason": "x", "author": "a", "expires_on": "2026-02-30"}]},
        {"waivers": [{"id": "SDC-014:1", "rule_id": "SDC-014", "reason": "x", "author": "a", "expires_on": 20260101}]},
        {"waivers": [
            {"id": "dup", "rule_id": "SDC-014", "reason": "x", "author": "a"},
            {"id": "dup", "rule_id": "SDC-014", "reason": "y", "author": "b"},
        ]},
    ])
    def test_validate_waiver_data_rejects_invalid_schemas(self, bad_doc):
        with pytest.raises(WaiverError):
            validate_waiver_data(bad_doc)

    def test_cli_exit_2_on_missing_malformed_and_invalid_waiver_file(self, tmp_path, capsys):
        sdc_path = tmp_path / "clean.sdc"
        sdc_path.write_text(CLEAN_SDC, encoding="utf-8")

        # Missing file
        code, _, err = _run_cli(
            ["check", str(sdc_path), "--waivers", str(tmp_path / "missing.json")],
            capsys,
        )
        assert code == 2
        assert "waivers:" in err

        # Malformed JSON
        malformed = tmp_path / "bad.json"
        malformed.write_text("{bad json", encoding="utf-8")
        code, _, err = _run_cli(
            ["check", str(sdc_path), "--waivers", str(malformed)],
            capsys,
        )
        assert code == 2
        assert "waivers:" in err

        # Invalid schema
        invalid = tmp_path / "invalid.json"
        invalid.write_text(json.dumps({"waivers": [{"id": "x"}]}), encoding="utf-8")
        code, _, err = _run_cli(
            ["check", str(sdc_path), "--waivers", str(invalid)],
            capsys,
        )
        assert code == 2
        assert "waivers:" in err
