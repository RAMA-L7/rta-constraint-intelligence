#!/usr/bin/env python3
"""Generate and validate static AI/search discovery assets for rta/business-site/.

Outputs synced deterministically from RELEASE_EVIDENCE.json and live CLI/rule registries:
  - rta/business-site/llms.txt
  - rta/business-site/llms-full.txt
  - rta/business-site/sitemap.xml
  - rta/business-site/robots.txt
  - Schema.org JSON-LD + <link rel="llms"> in index.html & features/*.html
"""

from __future__ import annotations

import html as _html
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SITE_DIR = ROOT / "rta" / "business-site"
BASE_URL = "https://rama-l7.github.io/rta-constraint-intelligence"
REPO_URL = "https://github.com/RAMA-L7/rta-constraint-intelligence"
PYPI_URL = "https://pypi.org/project/rta-constraint-intelligence/"
DOCS_URL = f"{REPO_URL}/tree/main/docs"

LLMS_START = "<!-- DISCOVERY:start -->"
LLMS_END = "<!-- DISCOVERY:end -->"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def iter_site_html_pages() -> list[Path]:
    """Return index.html followed by sorted features/*.html."""
    pages: list[Path] = []
    idx = SITE_DIR / "index.html"
    if idx.is_file():
        pages.append(idx)
    feat_dir = SITE_DIR / "features"
    if feat_dir.is_dir():
        pages.extend(sorted(feat_dir.glob("*.html")))
    return pages


def _canonical_url(page: Path) -> str:
    rel = page.relative_to(SITE_DIR).as_posix()
    if rel == "index.html":
        return f"{BASE_URL}/"
    return f"{BASE_URL}/{rel}"


def build_llms_txt(manifest: dict) -> str:
    """Build concise llmstxt.org-compliant llms.txt from RELEASE_EVIDENCE.json."""
    pname = manifest["product_name"]
    ver = manifest["version"]
    total_checks = manifest["total_checks"]
    rc = manifest["rule_count"]
    iob_e = manifest["iob_engine_rule_count"]
    iob_d = manifest["iob_diagnostic_code_count"]
    repo_tests = (manifest.get("repo_test_counts") or {}).get("total", manifest["test_count"])
    eng_tests = manifest["test_count"]
    suites = manifest["benchmark_suites"]
    runners = manifest["golden_runner_count"]
    py_req = manifest["python_requirement"]

    return "\n".join([
        f"# {pname}",
        "",
        f"> {pname} ({ver}) is a zero-LLM, offline-capable, deterministic pre-STA constraint intelligence engine combining block-level SDC validation (`rta check`) with hierarchical SoC I/O budgeting, 4-corner MMMC closure, real-RTL/netlist connectivity, type-aware CDC hygiene, PrimeTime/Tempus/OpenSTA timing report import, and tamper-evident SHA-256 + Ed25519 governance (`rta budget`).",
        "",
        "## Overview",
        "",
        f"- [Homepage]({BASE_URL}/): Overview, live metrics, feature catalog, audio overview, and CLI quickstart.",
        f"- [Full Technical Dossier (llms-full.txt)]({BASE_URL}/llms-full.txt): Complete architecture, all {total_checks} check families, 14 CLI commands, 13 `rta budget` subcommands, governance, STA import, and canonical URLs.",
        "- Scope Boundary: Pre-STA deterministic validation only — `READY`, `Budget PASS`, `CDC PASS`, and `CI PASS` verify constraint intent, structural wiring, and change provenance, never replacing PrimeTime/Tempus/OpenSTA signoff.",
        "",
        "## Install & Quickstart",
        "",
        f"- Requirements: Python `{py_req}` and `pyyaml>=6.0` (MIT License).",
        f"- Install: `pip install rta-constraint-intelligence=={ver}`",
        "- Verify install & unified total: `rta --version` and `rta rules list`",
        "- Validate block SDC: `rta check design.sdc --netlist top.v --top top --format sarif` (exits `0` on clean/warnings-only unless errors exist or `--gate` triggers)",
        "- Validate SoC I/O budgets: `rta budget report --manifest croc_io_budget.json --require-scenarios standard --format html -o budget.html`",
        "- Exit-code contract: `0` = clean/warnings-only (or gate pass), `1` = blocker errors / gate failure / budget or governance violation, `2` = invalid input / schema error, `3` = engine failure",
        "",
        "## Verification Metrics",
        "",
        f"- Version: `v{ver}` (`{manifest['release_status']}`, verified `{manifest['evidence_updated']}`)",
        f"- Total Unified Checks: `{total_checks}` (`{rc}` SDC/CHG rules + `{iob_e}` IOB engine rules + `{iob_d}` IOB diagnostic codes)",
        f"- Automated Tests: `{repo_tests}` repository-wide (`{eng_tests}` core engine tests across `{manifest['test_files']}` files)",
        f"- Evidence Runners & Suites: `{runners}` golden runners, `{suites}` benchmark suites",
        "",
        "## Key Pages",
        "",
        f"- [Unified Rules & Checks Catalog]({BASE_URL}/features/rules.html): Searchable catalog of all {total_checks} checks (`SDC-*`, `CHG-*`, `IOB-*`) driven by `assets/data/rules.json`.",
        f"- [Hierarchical SoC I/O Budget]({BASE_URL}/features/budget.html): 4-corner MMMC closure, real SystemVerilog RTL elaboration, type-aware CDC, STA adapters, Ed25519 governance, and live `IOB-*` rule reference.",
        f"- [SDC Validation]({BASE_URL}/features/validation.html): Block-level SDC checks (`SDC-*`), safe-Tcl preprocessing, and structural netlist resolution (`SDC-055..059`).",
        f"- [Advanced Rules]({BASE_URL}/features/advanced-rules.html): Signoff-hygiene checks (`SDC-150..157`) for rationale, async reset trees, DFT scan, and AOCV/POCV derates.",
        f"- [Documentation Hub]({DOCS_URL}): Getting started, architecture, troubleshooting, schema references, and feature guides.",
        "",
        "## Repo & PyPI Links",
        "",
        f"- [GitHub Repository]({REPO_URL}): Source code, issue tracker, CI workflows, and PULP Croc end-to-end benchmarks.",
        f"- [PyPI Package]({PYPI_URL}): Official Python wheel and source distribution (`rta-constraint-intelligence=={ver}`).",
        f"- [Release Evidence SSOT]({REPO_URL}/blob/main/rta/evidence/manifest/RELEASE_EVIDENCE.json): Machine-readable manifest backing all metrics.",
        f"- [XML Sitemap]({BASE_URL}/sitemap.xml): Complete index of public site pages.",
        "",
    ])


def build_llms_full_txt(manifest: dict) -> str:
    """Build complete structured dossier llms-full.txt from live manifest, rules, and CLI."""
    from rta.cli.cli import build_parser
    from rta.engine.rules.rules_registry import (
        get_all_checks,
        get_all_rules,
        get_iob_diagnostic_codes,
        get_iob_engine_rules,
    )

    pname = manifest["product_name"]
    ver = manifest["version"]
    total_checks = manifest["total_checks"]
    rc = manifest["rule_count"]
    iob_e = manifest["iob_engine_rule_count"]
    iob_d = manifest["iob_diagnostic_code_count"]
    iob_t = manifest["iob_total_count"]
    repo_counts = manifest.get("repo_test_counts") or {}

    sdc_rules = get_all_rules()
    iob_eng = get_iob_engine_rules()
    iob_diag = get_iob_diagnostic_codes()
    all_checks = get_all_checks()

    sdc_mods = Counter(r.module for r in sdc_rules)
    iob_eng_mods = Counter(r.module for r in iob_eng)
    iob_diag_mods = Counter(r.module for r in iob_diag)
    sev_counts = Counter(r.severity for r in all_checks)

    root_parser = build_parser()
    top_commands: list[str] = []
    budget_actions: list[str] = []
    for act in root_parser._actions:
        if hasattr(act, "choices") and isinstance(act.choices, dict):
            top_commands = list(act.choices.keys())
            if "budget" in act.choices:
                for bact in act.choices["budget"]._actions:
                    if bact.dest == "action" and getattr(bact, "choices", None):
                        budget_actions = list(bact.choices)
                        break
            break

    pages = iter_site_html_pages()

    lines = [
        f"# {pname} — Full Technical Dossier (v{ver})",
        "",
        f"> Canonical Identity: {pname}",
        f"> Website: {BASE_URL}/",
        f"> Repository: {REPO_URL}",
        f"> PyPI: {PYPI_URL} (`rta-constraint-intelligence=={ver}`)",
        f"> License: {manifest['license']} | Python: `{manifest['python_requirement']}` | Status: `{manifest['release_status']}` | Evidence Updated: `{manifest['evidence_updated']}`",
        "",
        "---",
        "",
        "## 1. Architecture",
        "",
        "Ṛta is one unified deterministic, zero-LLM static constraint-intelligence engine with root shim compatibility:",
        "- `rta/engine/rules/`: Core SDC checker (`checker.py`), 118 block/diff rules (`rules_registry.py`), and 56 IOB engine/diagnostic rules (`iob_rules.py`).",
        "- `rta/engine/preprocess/`: Safe-Tcl preprocessor (`sdc_preprocess.py`) with line provenance and sandboxed slave evaluation.",
        "- `rta/engine/trust/`: Per-construct support boundary classification (`support_boundary.py`: `VALIDATED`, `NETLIST_REQUIRED`, `TCL_EXECUTION_REQUIRED`, `UNSUPPORTED`).",
        "- `rta/engine/context/`: Structural Verilog netlist parser and reference validator (`design_context.py`).",
        "- `rta/engine/analysis/`: Clock relations (`clock_relations.py`), coverage (`design_coverage.py`), constraint interactions (`constraint_interactions.py`), readiness (`constraint_readiness.py`), async reset, DFT scan, and AOCV/POCV derates.",
        "- `rta/engine/diff/`: Semantic diff (`constraint_diff.py`), stable finding identity (`finding_identity.py`), readiness diff (`readiness_diff.py`), and waivers (`waivers.py`).",
        "- `rta/engine/budget/`: Hierarchical I/O-budget engine (`io_budget.py`), HTML/SARIF reporters (`budget_html.py`, `budget_sarif.py`), netlist/connectivity validator (`netlist_validation.py`), SystemVerilog RTL elaborator (`rtl_netlist.py`), optional Surelog/Verilator cross-check (`rtl_crosscheck.py`), type-aware CDC validation (`cdc_validation.py`), PrimeTime/Tempus/OpenSTA adapters (`sta_adapters.py`), STA feedback & proposal manager (`sta_feedback.py`), SHA-256 governance engine (`governance.py`), and pure-Python RFC 8032 Ed25519 signing (`ed25519.py`).",
        "- `rta/tools/`: SDC generator, linter, converter (JSON/YAML), batch runner, multi-corner manager (MMC), HTML/SARIF reporters, and custom policy engine.",
        "- `rta/cli/cli.py` & `rta/api/`: Unified `rta` CLI (14 commands + 13 `rta budget` sub-actions) and `rta-mcp` stdio server (14 MCP tools).",
        "",
        "---",
        "",
        f"## 2. Unified Rules & Checks Catalog ({total_checks} Total Checks)",
        "",
        f"- **Total Checks:** `{total_checks}` (`{rc}` SDC/CHG rules + `{iob_e}` IOB engine rules + `{iob_d}` IOB diagnostic codes; `{iob_t}` total IOB checks)",
        "- **Severities Across All Families:** " + ", ".join(f"`{k}`={v}" for k, v in sorted(sev_counts.items())),
        f"- **Data SSOT for Docs & Site:** `docs/reference/rules.md` and `rta/business-site/assets/data/rules.json` (both auto-generated by `scripts/docs/gen_rules_reference.py`).",
        "",
        f"### Family A: Block SDC & Diff Rules (`SDC-*` / `CHG-*`) — {rc} rules",
        "- Breakdown by module: " + ", ".join(f"`{k}` ({v})" for k, v in sorted(sdc_mods.items())),
        "",
        f"### Family B: Hierarchical I/O-Budget Engine Rules (`IOB-*`) — {iob_e} rules",
        "- Subfamilies: `IOB-001..007` (7 closure & missing scenario rules), `IOB-NET-001..006` (6 netlist/connectivity rules), `IOB-CMP-001..007` (7 modeled-vs-RTL diff rules), `IOB-CDC-001..006` (6 CDC rules), `IOB-RTL-001..002` (2 RTL elaboration rules), `IOB-GOV-001..007` (7 governance & Git verification rules).",
        "- Breakdown by module: " + ", ".join(f"`{k}` ({v})" for k, v in sorted(iob_eng_mods.items())),
        "",
        f"### Family C: IOB Diagnostic, STA Adapter & Audit Codes (`IOB-*`) — {iob_d} codes",
        "- Scope: schema/baseline/file errors (`IOB-BASELINE`, `IOB-FILE-MISSING`, `IOB-SCHEMA`, `IOB-SDC-MISSING`), governance audit/key/signature diagnostics (`IOB-GOV-*`), PrimeTime/Tempus/OpenSTA timing report adapter errors (`IOB-STA-*`), and external RTL cross-check diagnostics (`IOB-XCHK-*`).",
        "- Breakdown by module: " + ", ".join(f"`{k}` ({v})" for k, v in sorted(iob_diag_mods.items())),
        "",
        "---",
        "",
        "## 3. CLI Surface & `rta budget` Subcommands",
        "",
        f"- **Top-Level CLI Commands ({len(top_commands)} + `rta-mcp`):** " + ", ".join(f"`rta {c}`" for c in top_commands) + ", `rta-mcp`.",
        f"- **All {len(budget_actions)} `rta budget` Subcommands:** " + ", ".join(f"`rta budget {a}`" for a in budget_actions) + ".",
        "",
        "### Budget, MMMC, CDC, STA Import & Governance Highlights",
        "- **4-Corner MMMC Matrix:** `functional_ss_slow` (setup), `functional_ff_fast` (hold), `scan_ss_slow` (setup), `scan_ff_fast` (hold), `--require-scenarios standard`, per-scenario SDC generation (`--generate-sdcs <dir> --per-scenario`).",
        "- **Type-Aware CDC:** Enforces explicit `crossing_type` (`control`, `data`, `quasi_static`, `reset`, `scan`, `source_synchronous`, `custom`), `set_clock_groups`, reset synchronizers, and scan-mode isolation via `rta budget cdc` / `--check-cdc`.",
        "- **Real-RTL Connectivity & Cross-Check:** Elaborates SystemVerilog filesets (`init-from-rtl`, `--rtl-fileset`), diffs modeled manifests (`--compare-manifest`), and compares against optional external `surelog` or `verilator` (`cross-check-rtl`, supporting Verilator `< 5.046` `--xml-only` and `>= 5.046` `--json-only`).",
        "- **STA Timing Report Adapters:** Parses PrimeTime, Tempus, and OpenSTA timing reports via `rta budget import-sta` (`--strict` fails exit 2 on any unmapped path or parse warning), computing utilization/margins and generating non-destructive proposals (`rta budget update-from-sta`).",
        "- **Tamper-Evident Governance & Ed25519 Signing:** Tracks owners (`owner set/show`), immutable SHA-256 `content_hash` + `revision_history` hash chains, optional RFC 8032 Ed25519 approval signatures (`keygen`, `approve --signing-key --confirm`), explicit rejections (`reject`), diffs (`history`, `export-changes`), and Git `--base-ref` CI PR gates (`verify-governance`).",
        "- **Exit-Code Contract:** `0` = clean or warnings-only (without a failing `--gate`), `1` = blocker errors / `--gate` failure / budget or governance violation / `lint --check` failure, `2` = invalid input / schema / `--strict` unmapped path / missing external cross-check tool, `3` = internal engine error.",
        "",
        "---",
        "",
        "## 4. Complete Verification Metrics (SSOT: `RELEASE_EVIDENCE.json`)",
        "",
        f"- Product: `{pname}` (`{manifest['product']}`)",
        f"- Version: `{ver}`",
        f"- Core Engine Tests (`rta/tests/`): `{manifest['test_count']}` across `{manifest['test_files']}` test files",
        f"- v2 & Integration Tests (`tests/`): `{repo_counts.get('v2_and_integration_tests', 0)}`",
        f"- Evidence Benchmark Tests (`rta/evidence/`): `{repo_counts.get('evidence_benchmark_tests', 0)}`",
        f"- Total Repository Tests: `{repo_counts.get('total', manifest['test_count'])}`",
        f"- Unified Checks Total: `{total_checks}` (`sdc_chg_rules={rc}`, `iob_engine_rules={iob_e}`, `iob_diagnostic_codes={iob_d}`, `iob_total={iob_t}`)",
        f"- Golden Runners: `{manifest['golden_runner_count']}` ({', '.join(manifest['golden_runners'])})",
        f"- Benchmark Suites: `{manifest['benchmark_suites']}`",
        f"- Archived Phase Reports: `{manifest['phase_count']}`",
        "",
        "> **Trust & Signoff Disclaimer:** READY, Budget PASS, CDC PASS, Governance/Signature PASS, and CI PASS validate constraint hygiene, boundary contracts, connectivity, and change provenance only — never substituting for PrimeTime/Tempus/OpenSTA timing closure or formal CDC signoff.",
        "",
        "---",
        "",
        "## 5. Canonical URLs",
        "",
        f"- Site Home: {BASE_URL}/",
        f"- LLM Concise Index: {BASE_URL}/llms.txt",
        f"- LLM Full Dossier: {BASE_URL}/llms-full.txt",
        f"- XML Sitemap: {BASE_URL}/sitemap.xml",
        f"- Robots Policy: {BASE_URL}/robots.txt",
        f"- Rules Data JSON: {BASE_URL}/assets/data/rules.json",
        f"- GitHub Repository: {REPO_URL}",
        f"- Documentation Hub: {DOCS_URL}",
        f"- PyPI Project: {PYPI_URL}",
    ]
    lines.append("")
    lines.append("### Public Business-Site HTML Pages")
    for p in pages:
        rel = p.relative_to(SITE_DIR).as_posix()
        lines.append(f"- `{rel}` -> {_canonical_url(p)}")
    lines.append("")
    return "\n".join(lines)


def build_sitemap_xml(manifest: dict) -> str:
    """Build deterministic XML sitemap listing every public business-site HTML page."""
    lastmod = str(manifest["evidence_updated"])
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for page in iter_site_html_pages():
        loc = _canonical_url(page)
        is_home = page.name == "index.html" and page.parent == SITE_DIR
        prio = "1.0" if is_home else ("0.9" if page.name in {"budget.html", "rules.html", "validation.html"} else "0.8")
        lines.extend([
            "  <url>",
            f"    <loc>{loc}</loc>",
            f"    <lastmod>{lastmod}</lastmod>",
            "    <changefreq>weekly</changefreq>",
            f"    <priority>{prio}</priority>",
            "  </url>",
        ])
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


def build_robots_txt() -> str:
    """Build static robots.txt welcoming search & AI discovery crawlers."""
    return "\n".join([
        f"# AI & LLM Discovery Index: {BASE_URL}/llms.txt",
        f"# AI & LLM Full Dossier:    {BASE_URL}/llms-full.txt",
        "",
        "User-agent: OAI-SearchBot",
        "Allow: /",
        "",
        "User-agent: GPTBot",
        "Allow: /",
        "",
        "User-agent: PerplexityBot",
        "Allow: /",
        "",
        "User-agent: ClaudeBot",
        "Allow: /",
        "",
        "User-agent: Googlebot",
        "Allow: /",
        "",
        "User-agent: Google-Extended",
        "Allow: /",
        "",
        "User-agent: *",
        "Allow: /",
        "",
        f"Sitemap: {BASE_URL}/sitemap.xml",
        "",
    ])


def _extract_head_meta(html_text: str) -> tuple[str, str]:
    tm = re.search(r"<title>(.*?)</title>", html_text, re.S | re.I)
    dm = re.search(r'<meta\s+name="description"\s+content="([^"]*)"', html_text, re.S | re.I)
    title = _html.unescape(tm.group(1).strip()) if tm else "Ṛta Constraint Intelligence with I/O Budgeting"
    desc = _html.unescape(dm.group(1).strip()) if dm else title
    return title, desc


def build_json_ld_block(manifest: dict, page_url: str, page_title: str, page_desc: str) -> str:
    """Build Schema.org JSON-LD graph with SoftwareApplication + SoftwareSourceCode."""
    ver = str(manifest["version"])
    pname = str(manifest["product_name"])
    payload = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "SoftwareApplication",
                "name": pname,
                "alternateName": "Ṛta",
                "applicationCategory": "DeveloperApplication",
                "operatingSystem": "Any",
                "softwareVersion": ver,
                "license": "https://opensource.org/licenses/MIT",
                "url": page_url,
                "description": page_desc,
                "sameAs": [REPO_URL, PYPI_URL],
                "offers": {
                    "@type": "Offer",
                    "price": "0",
                    "priceCurrency": "USD",
                },
            },
            {
                "@type": "SoftwareSourceCode",
                "name": pname,
                "description": page_title,
                "codeRepository": REPO_URL,
                "programmingLanguage": "Python",
                "runtimePlatform": f"Python {manifest['python_requirement']}",
                "license": "https://opensource.org/licenses/MIT",
                "version": ver,
                "url": f"{BASE_URL}/",
            },
        ],
    }
    return '<script type="application/ld+json">\n' + json.dumps(payload, indent=2, ensure_ascii=False) + "\n  </script>"


def sync_html_discovery_head(html_text: str, page: Path, manifest: dict) -> str:
    """Insert or update the <link rel='llms'> + JSON-LD block cleanly before </head>."""
    title, desc = _extract_head_meta(html_text)
    page_url = _canonical_url(page)
    llms_href = "llms.txt" if page.parent == SITE_DIR else "../llms.txt"
    block = (
        f"  {LLMS_START}\n"
        f'  <link rel="llms" href="{llms_href}">\n'
        f"  {build_json_ld_block(manifest, page_url, title, desc)}\n"
        f"  {LLMS_END}"
    )
    existing_re = re.compile(
        r"[ \t]*" + re.escape(LLMS_START) + r".*?" + re.escape(LLMS_END),
        re.S,
    )
    if existing_re.search(html_text):
        return existing_re.sub(lambda _m: block, html_text, count=1)
    return html_text.replace("</head>", f"{block}\n</head>", 1)


def main(argv=None) -> int:
    """Sync (or --check) the discovery assets.

    Historically this module had no entry point, so `site_discovery.py --check`
    exited 0 without checking anything. This mirrors what sync_metrics.py does
    with the same builders, so the documented gate is real.
    """
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="verify the assets are up to date instead of writing them")
    parser.add_argument("--manifest", type=Path,
                        default=ROOT / "rta" / "evidence" / "manifest" / "RELEASE_EVIDENCE.json")
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    files = {
        SITE_DIR / "llms.txt": build_llms_txt(manifest),
        SITE_DIR / "llms-full.txt": build_llms_full_txt(manifest),
        SITE_DIR / "sitemap.xml": build_sitemap_xml(manifest),
        SITE_DIR / "robots.txt": build_robots_txt(),
    }
    for page in iter_site_html_pages():
        files[page] = sync_html_discovery_head(page.read_text(encoding="utf-8"), page, manifest)

    stale = [p for p, expected in files.items()
             if not p.is_file() or p.read_text(encoding="utf-8") != expected]
    if args.check:
        if stale:
            for p in stale:
                print(f"STALE discovery asset: {p.relative_to(ROOT).as_posix()}", file=sys.stderr)
            return 1
        print(f"discovery OK: {len(files)} asset(s) up to date")
        return 0
    for p, expected in files.items():
        if p in stale:
            p.write_text(expected, encoding="utf-8")
    print(f"discovery synced: {len(files) - len(stale)} unchanged, {len(stale)} written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
