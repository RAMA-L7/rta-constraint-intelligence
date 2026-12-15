"""Tests for scripts/docs/sync_metrics.py — documentation metric sync & drift checks."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts" / "docs") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts" / "docs"))

import gen_cli_reference  # noqa: E402
import gen_rules_reference  # noqa: E402
import sync_metrics  # noqa: E402


def test_repo_synced_docs_in_sync():
    """All tracked docs/websites in SYNCED_TARGETS and discovery assets must match RELEASE_EVIDENCE.json."""
    import re
    import urllib.robotparser
    import xml.etree.ElementTree as ET
    import site_discovery

    assert sync_metrics.main(["--check"]) == 0
    manifest = json.loads(sync_metrics.MANIFEST_PATH.read_text(encoding="utf-8"))
    site_dir = ROOT / "rta" / "business-site"

    # 1. Validate llms.txt & llms-full.txt metrics and canonical sections
    llms = (site_dir / "llms.txt").read_text(encoding="utf-8")
    llms_full = (site_dir / "llms-full.txt").read_text(encoding="utf-8")
    assert llms.startswith(f"# {manifest['product_name']}\n")
    for token in (
        str(manifest["total_checks"]),
        str(manifest["rule_count"]),
        str(manifest["iob_engine_rule_count"]),
        str(manifest["iob_diagnostic_code_count"]),
        manifest["version"],
    ):
        assert token in llms
        assert token in llms_full
    for sub in ("report", "cdc", "init-from-rtl", "update-from-sta", "approve", "reject",
                "owner", "history", "export-changes", "verify-governance", "keygen",
                "cross-check-rtl", "import-sta"):
        assert f"`rta budget {sub}`" in llms_full

    # 2. Validate sitemap.xml syntax and full public HTML coverage
    sm_root = ET.fromstring((site_dir / "sitemap.xml").read_text(encoding="utf-8"))
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = {el.text for el in sm_root.findall("sm:url/sm:loc", ns)}
    expected_locs = {site_discovery._canonical_url(p) for p in site_discovery.iter_site_html_pages()}
    assert locs == expected_locs

    # 3. Validate robots.txt bots, Sitemap, and robotparser parsing
    robots_txt = (site_dir / "robots.txt").read_text(encoding="utf-8")
    assert "llms.txt" in robots_txt
    assert f"Sitemap: {site_discovery.BASE_URL}/sitemap.xml" in robots_txt
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(robots_txt.splitlines())
    for bot in ("OAI-SearchBot", "GPTBot", "PerplexityBot", "ClaudeBot", "Googlebot", "Google-Extended"):
        assert f"User-agent: {bot}" in robots_txt
        assert rp.can_fetch(bot, f"{site_discovery.BASE_URL}/features/budget.html")

    # 4. Validate Schema.org JSON-LD and <link rel="llms"> across all 18 HTML pages
    ld_re = re.compile(r'<script type="application/ld\+json">\s*(.*?)\s*</script>', re.S)
    for page in site_discovery.iter_site_html_pages():
        html = page.read_text(encoding="utf-8")
        assert '<link rel="llms"' in html, page.name
        m = ld_re.search(html)
        assert m, f"missing JSON-LD in {page}"
        ld = json.loads(m.group(1))
        assert ld["@context"] == "https://schema.org"
        by_type = {node["@type"]: node for node in ld["@graph"]}
        app = by_type["SoftwareApplication"]
        assert app["name"] == manifest["product_name"]
        assert app["applicationCategory"] == "DeveloperApplication"
        assert app["operatingSystem"] == "Any"
        assert app["softwareVersion"] == manifest["version"]
        assert app["offers"]["price"] == "0"
        assert "SoftwareSourceCode" in by_type


def test_generated_cli_and_rules_references_up_to_date():
    """Auto-generated docs/reference/{cli,rules}.md must match live code."""
    assert gen_cli_reference.main(["--check"]) == 0
    assert gen_rules_reference.main(["--check"]) == 0


def test_generated_reference_check_fails_on_drift(tmp_path):
    """Manual edits to generated reference files fail --check."""
    cli_copy = tmp_path / "cli.md"
    cli_copy.write_text("# stale\n", encoding="utf-8")
    assert gen_cli_reference.main(["--output", str(cli_copy), "--check"]) == 1
    assert gen_cli_reference.main(["--output", str(cli_copy)]) == 0
    assert gen_cli_reference.main(["--output", str(cli_copy), "--check"]) == 0

    rules_copy = tmp_path / "rules.md"
    rules_copy.write_text("# stale\n", encoding="utf-8")
    assert gen_rules_reference.main(["--output", str(rules_copy), "--check"]) == 1
    assert gen_rules_reference.main(["--output", str(rules_copy)]) == 0
    assert gen_rules_reference.main(["--output", str(rules_copy), "--check"]) == 0


def test_sync_rewrites_drifted_markers(tmp_path):
    """Drifted marker values fail --check and are cleanly rewritten without --check."""
    manifest = json.loads(sync_metrics.MANIFEST_PATH.read_text(encoding="utf-8"))
    readme = tmp_path / "README.md"
    readme.write_text(
        "<!-- METRICS:start:version_badge -->\n"
        '  <img src="https://img.shields.io/badge/Version-0.0.1-blue" alt="Version">\n'
        "<!-- METRICS:end:version_badge -->\n"
        "Testing <!-- METRICS:start:test_count -->**1 pytest tests**<!-- METRICS:end:test_count -->\n"
        "<!-- METRICS:start:golden_runner_count -->**1 golden runners**<!-- METRICS:end:golden_runner_count -->\n"
        "<!-- METRICS:start:benchmark_suites -->**1 benchmark suites**<!-- METRICS:end:benchmark_suites -->\n"
        "<!-- METRICS:start:rule_count -->1 Rules<!-- METRICS:end:rule_count -->\n"
        "<!-- METRICS:start:total_checks_raw -->1<!-- METRICS:end:total_checks_raw -->\n",
        encoding="utf-8",
    )

    assert sync_metrics.main(["--file", str(readme), "--check"]) == 1
    assert sync_metrics.main(["--file", str(readme)]) == 0
    assert sync_metrics.main(["--file", str(readme), "--check"]) == 0

    synced = readme.read_text(encoding="utf-8")
    assert f"**{manifest['test_count']} pytest tests**" in synced
    assert f"**{manifest['golden_runner_count']} golden runners**" in synced
    assert f"**{manifest['benchmark_suites']} benchmark suites**" in synced
    assert f"{manifest['rule_count']} Rules" in synced
    assert f"<!-- METRICS:start:total_checks_raw -->{manifest['total_checks']}<!-- METRICS:end:total_checks_raw -->" in synced


def test_unmarked_prose_metric_fails_check(tmp_path):
    """Hardcoding live core metrics outside METRICS markers fails --check."""
    manifest = json.loads(sync_metrics.MANIFEST_PATH.read_text(encoding="utf-8"))
    doc = tmp_path / "GUIDE.md"
    doc.write_text(
        f"This guide covers {manifest['rule_count']} rules and "
        f"{manifest['test_count']} pytest tests.\n",
        encoding="utf-8",
    )

    assert sync_metrics.main(["--file", str(doc), "--check"]) == 1


def test_fenced_code_block_does_not_false_trigger_check(tmp_path):
    """Code examples inside fenced code blocks should not require HTML comments."""
    manifest = json.loads(sync_metrics.MANIFEST_PATH.read_text(encoding="utf-8"))
    doc = tmp_path / "CLI.md"
    doc.write_text(
        "```bash\n"
        f"rta rules list  # all {manifest['rule_count']} rules\n"
        "```\n",
        encoding="utf-8",
    )

    assert sync_metrics.main(["--file", str(doc), "--check"]) == 0


def test_unknown_marker_key_fails(tmp_path):
    """Unknown METRICS marker names are rejected."""
    doc = tmp_path / "BAD.md"
    doc.write_text(
        "<!-- METRICS:start:nonexistent_key -->foo<!-- METRICS:end:nonexistent_key -->\n",
        encoding="utf-8",
    )
    assert sync_metrics.main(["--file", str(doc), "--check"]) == 1


def test_js_comment_markers_sync(tmp_path):
    """JS /* METRICS:... */ markers preserve valid JS quotes while syncing cleanly."""
    manifest = json.loads(sync_metrics.MANIFEST_PATH.read_text(encoding="utf-8"))
    js_file = tmp_path / "facts.js"
    js_file.write_text(
        'var FACTS = {\n'
        '  version: /* METRICS:start:version_js_str */"0.0.0"/* METRICS:end:version_js_str */,\n'
        '  rules: /* METRICS:start:rule_count_raw */1/* METRICS:end:rule_count_raw */,\n'
        '  tests: /* METRICS:start:test_count_raw */1/* METRICS:end:test_count_raw */,\n'
        '};\n',
        encoding="utf-8",
    )
    assert sync_metrics.main(["--file", str(js_file), "--check"]) == 1
    assert sync_metrics.main(["--file", str(js_file)]) == 0
    assert sync_metrics.main(["--file", str(js_file), "--check"]) == 0
    synced = js_file.read_text(encoding="utf-8")
    assert f'"{manifest["version"]}"' in synced
    assert f': /* METRICS:start:rule_count_raw */{manifest["rule_count"]}/* METRICS:end:rule_count_raw */,' in synced
