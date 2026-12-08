"""Tests for self-contained HTML I/O-budget reporting (`rta budget report --format html`)."""

import json
import re
import sys
import webbrowser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cli
from io_budget import (
    apply_budget_waivers,
    compute_budget_finding_id,
    load_budget_manifest,
    render_budget_html,
    validate_io_budgets,
)
from waivers import WaiverEntry

CROC_MANIFEST = ROOT / "benchmarks" / "croc_budget" / "croc_io_budget.json"


def _run_cli(argv, capsys):
    with pytest.raises(SystemExit) as exc_info:
        cli.main(argv)
    captured = capsys.readouterr()
    return exc_info.value.code, captured.out, captured.err


def _write_case(tmp_path: Path, blocks_sdc: dict, interfaces: list, chip: str = "") -> Path:
    blocks_map = {}
    for bname, content in blocks_sdc.items():
        p = tmp_path / f"{bname}.sdc"
        p.write_text(content, encoding="utf-8")
        blocks_map[bname] = p.name
    payload = {"blocks": blocks_map, "interfaces": interfaces}
    if chip:
        payload["chip"] = chip
    mpath = tmp_path / "io_budget.json"
    mpath.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return mpath


class TestBudgetHtmlGeneration:
    def test_croc_budget_report_html_offline_deterministic_and_sections(self, tmp_path, capsys):
        out1 = tmp_path / "budget_report_1.html"
        out2 = tmp_path / "budget_report_2.html"

        code1, _, err1 = _run_cli(
            [
                "budget", "report",
                "--manifest", str(CROC_MANIFEST),
                "--format", "html",
                "--chip", "pulp_croc",
                "-o", str(out1),
            ],
            capsys,
        )
        assert code1 == 0, err1
        assert out1.is_file()

        # Positional manifest syntax after `report` also works
        code2, _, err2 = _run_cli(
            [
                "budget", "report",
                str(CROC_MANIFEST),
                "--format", "html",
                "--chip", "pulp_croc",
                "-o", str(out2),
            ],
            capsys,
        )
        assert code2 == 0, err2

        html1 = out1.read_text(encoding="utf-8")
        html2 = out2.read_text(encoding="utf-8")
        # Deterministic output by default
        assert html1 == html2
        assert "deterministic (omitted)" in html1

        # Required sections & metadata
        assert "pulp_croc" in html1
        assert "Scenario Matrix" in html1
        assert "Interface Details" in html1
        assert "Violations &amp; Findings" in html1
        assert "Budget Coverage" in html1
        assert "Budget PASS does not equal STA signoff" in html1
        for iface in ("core_to_sram", "core_to_uart", "croc_to_user", "uart_to_pad", "gpio_to_pad"):
            assert iface in html1
        for sc in ("functional_ss_slow", "functional_ff_fast", "scan_ss_slow", "scan_ff_fast"):
            assert sc in html1
            assert f"Scenario: {sc}" in html1
        assert "ss_slow" in html1 and "ff_fast" in html1

    def test_include_timestamp_adds_utc_timestamp(self, tmp_path, capsys):
        out = tmp_path / "ts.html"
        code, _, _ = _run_cli(
            [
                "budget", "report",
                "--manifest", str(CROC_MANIFEST),
                "--format", "html",
                "--include-timestamp",
                "-o", str(out),
            ],
            capsys,
        )
        assert code == 0
        doc = out.read_text(encoding="utf-8")
        assert re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", doc)

    def test_no_external_assets_scripts_or_network_urls(self, tmp_path, capsys):
        out = tmp_path / "offline.html"
        code, _, _ = _run_cli(
            ["budget", "report", "--manifest", str(CROC_MANIFEST), "--format", "html", "-o", str(out)],
            capsys,
        )
        assert code == 0
        doc = out.read_text(encoding="utf-8")
        low = doc.lower()
        assert "<script" not in low
        assert "<link" not in low
        assert "http://" not in low
        assert "https://" not in low
        assert "@import" not in low
        assert "fonts.googleapis" not in low
        assert "<style>" in low and "</style>" in low

    def test_open_flag_invokes_webbrowser_and_rejects_non_html(self, tmp_path, capsys, monkeypatch):
        opened = []
        monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)

        out = tmp_path / "open_me.html"
        code, _, _ = _run_cli(
            [
                "budget", "report",
                "--manifest", str(CROC_MANIFEST),
                "--format", "html",
                "--open",
                "-o", str(out),
            ],
            capsys,
        )
        assert code == 0
        assert len(opened) == 1
        assert opened[0].startswith("file:///")
        assert opened[0].endswith("open_me.html")

        # --open without -o writes a temporary HTML file and opens it
        code_tmp, _, _ = _run_cli(
            ["budget", "report", "--manifest", str(CROC_MANIFEST), "--format", "html", "--open"],
            capsys,
        )
        assert code_tmp == 0
        assert len(opened) == 2
        assert opened[1].startswith("file:///") and opened[1].endswith(".html")

        # --open with --format text fails with exit 2
        code_bad, _, err = _run_cli(
            ["budget", "report", "--manifest", str(CROC_MANIFEST), "--format", "text", "--open"],
            capsys,
        )
        assert code_bad == 2
        assert "--open requires --format html" in err


class TestStatesDriftMissingSetupHold:
    def test_all_four_matrix_states_pass_fail_missing_waived(self, tmp_path, capsys):
        mpath = _write_case(
            tmp_path,
            chip="soc_matrix_test",
            blocks_sdc={
                "drv": (
                    "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
                    "set_output_delay -max -clock clk_sys 3.5 [get_ports p_pass]\n"
                    "set_output_delay -max -clock clk_sys 6.5 [get_ports p_fail]\n"
                    "set_output_delay -max -clock clk_sys 6.2 [get_ports p_waive]\n"
                    # p_missing intentionally omitted
                ),
                "rcv": (
                    "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
                    "set_input_delay -max -clock clk_sys 4.0 [get_ports p_pass_i]\n"
                    "set_input_delay -max -clock clk_sys 4.5 [get_ports p_fail_i]\n"
                    "set_input_delay -max -clock clk_sys 4.5 [get_ports p_waive_i]\n"
                    "set_input_delay -max -clock clk_sys 3.0 [get_ports p_missing_i]\n"
                ),
            },
            interfaces=[
                {
                    "name": "if_pass",
                    "driver_block": "drv",
                    "receiver_block": "rcv",
                    "clock": "clk_sys",
                    "period_ns": 10.0,
                    "scenarios": [
                        {
                            "scenario": "func",
                            "mode": "functional",
                            "check": "setup",
                            "driver": {"port": "p_pass", "output_delay_max_ns": 3.5},
                            "receiver": {"port": "p_pass_i", "input_delay_max_ns": 4.0},
                            "interconnect_delay_ns": 0.5,
                            "setup_margin_ns": 0.5,
                        },
                        {
                            "scenario": "scan",
                            "mode": "scan",
                            "check": "setup",
                            "driver": {"port": "p_pass", "output_delay_max_ns": 3.5},
                            "receiver": {"port": "p_pass_i", "input_delay_max_ns": 4.0},
                            "interconnect_delay_ns": 0.5,
                            "setup_margin_ns": 0.5,
                        },
                    ],
                },
                {
                    "name": "if_fail",
                    "driver_block": "drv",
                    "receiver_block": "rcv",
                    "clock": "clk_sys",
                    "period_ns": 10.0,
                    "scenarios": [
                        {
                            "scenario": "func",
                            "mode": "functional",
                            "check": "setup",
                            "driver": {"port": "p_fail", "output_delay_max_ns": 6.5},
                            "receiver": {"port": "p_fail_i", "input_delay_max_ns": 4.5},
                            "interconnect_delay_ns": 0.5,
                            "setup_margin_ns": 0.5,
                        }
                        # 'scan' omitted -> matrix MISSING cell
                    ],
                },
                {
                    "name": "if_missing_sdc",
                    "driver_block": "drv",
                    "receiver_block": "rcv",
                    "clock": "clk_sys",
                    "period_ns": 10.0,
                    "scenarios": [
                        {
                            "scenario": "func",
                            "mode": "functional",
                            "check": "setup",
                            "driver": {"port": "p_missing", "output_delay_max_ns": 3.0},
                            "receiver": {"port": "p_missing_i", "input_delay_max_ns": 3.0},
                            "interconnect_delay_ns": 0.5,
                            "setup_margin_ns": 0.5,
                        }
                    ],
                },
                {
                    "name": "if_waived",
                    "driver_block": "drv",
                    "receiver_block": "rcv",
                    "clock": "clk_sys",
                    "period_ns": 10.0,
                    "scenarios": [
                        {
                            "scenario": "func",
                            "mode": "functional",
                            "check": "setup",
                            "driver": {"port": "p_waive", "output_delay_max_ns": 6.2},
                            "receiver": {"port": "p_waive_i", "input_delay_max_ns": 4.5},
                            "interconnect_delay_ns": 0.5,
                            "setup_margin_ns": 0.5,
                        }
                    ],
                },
            ],
        )

        # Find deterministic finding ID for if_waived
        manifest = load_budget_manifest(str(mpath))
        rep = validate_io_budgets(manifest)
        waive_finding = next(f for f in rep.findings if f.interface == "if_waived")
        waivers_file = tmp_path / "waivers.json"
        waivers_file.write_text(
            json.dumps({
                "waivers": [
                    {
                        "id": compute_budget_finding_id(waive_finding),
                        "rule_id": waive_finding.code,
                        "reason": "Multi-cycle path approved by STA",
                        "author": "lead@example.com",
                        "expires_on": "2099-12-31",
                    }
                ]
            }),
            encoding="utf-8",
        )

        out_html = tmp_path / "states.html"
        code, _, _ = _run_cli(
            [
                "budget", "report",
                "--manifest", str(mpath),
                "--waivers", str(waivers_file),
                "--format", "html",
                "-o", str(out_html),
            ],
            capsys,
        )
        assert code == 1
        doc = out_html.read_text(encoding="utf-8")

        assert 'class="pill pill-pass">PASS<' in doc
        assert 'class="pill pill-fail">FAIL<' in doc
        assert 'class="pill pill-missing">MISSING<' in doc
        assert 'class="pill pill-waived">WAIVED<' in doc
        assert "Missing Budget" in doc
        assert "Closure Overrun" in doc
        assert "Multi-cycle path approved by STA" in doc
        assert "IOB-001" in doc
        assert "IOB-005" in doc

    def test_drift_and_setup_hold_violations_rendering_and_xss_escape(self, tmp_path, capsys):
        mpath = _write_case(
            tmp_path,
            chip='<script>alert("xss")</script>',
            blocks_sdc={
                "drv": (
                    "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
                    "set_output_delay -max -clock clk_sys 5.2 [get_ports p_drift]\n"
                    "set_output_delay -min -clock clk_sys 0.1 [get_ports p_hold]\n"
                ),
                "rcv": (
                    "create_clock -name clk_sys -period 10.0 [get_ports clk_i]\n"
                    "set_input_delay -max -clock clk_sys 5.5 [get_ports p_drift_i]\n"
                    "set_input_delay -min -clock clk_sys 0.1 [get_ports p_hold_i]\n"
                ),
            },
            interfaces=[
                {
                    "name": "if_drift_setup",
                    "driver_block": "drv",
                    "receiver_block": "rcv",
                    "clock": "clk_sys",
                    "period_ns": 10.0,
                    "scenarios": [
                        {
                            "scenario": "func_setup",
                            "mode": "functional",
                            "check": "setup",
                            "driver": {"port": "p_drift", "output_delay_max_ns": 4.0},
                            "receiver": {"port": "p_drift_i", "input_delay_max_ns": 5.5},
                            "interconnect_delay_ns": 0.5,
                            "setup_margin_ns": 0.5,
                        },
                        {
                            "scenario": "func_hold",
                            "mode": "functional",
                            "check": "hold",
                            "driver": {"port": "p_hold", "output_delay_min_ns": 0.1},
                            "receiver": {"port": "p_hold_i", "input_delay_min_ns": 0.1},
                            "interconnect_delay_ns": 0.05,
                            "hold_margin_ns": 0.4,
                        },
                    ],
                }
            ],
        )

        out_html = tmp_path / "drift_hold.html"
        code, _, _ = _run_cli(
            ["budget", "report", "--manifest", str(mpath), "--format", "html", "-o", str(out_html)],
            capsys,
        )
        assert code == 1
        doc = out_html.read_text(encoding="utf-8")

        # XSS payload escaped; no raw <script> tag
        assert "<script>" not in doc.lower()
        assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in doc

        # Drift, setup overrun, and hold violation all rendered with deltas
        assert "Contract Drift" in doc
        assert "Closure Overrun" in doc
        assert "IOB-003" in doc
        assert "IOB-005" in doc
        assert "IOB-006" in doc
        assert "+1.2ns" in doc
        assert "+0.5ns" in doc
        assert "-0.15ns" in doc
