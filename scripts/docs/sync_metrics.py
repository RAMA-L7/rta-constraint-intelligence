#!/usr/bin/env python3
"""Synchronize or verify METRICS markers across docs and websites from RELEASE_EVIDENCE.json.

Single Source of Truth (SSOT):
    rta/evidence/manifest/RELEASE_EVIDENCE.json

Marker syntax (Markdown / HTML outside fenced code blocks):
    <!-- METRICS:start:<key> -->rendered value<!-- METRICS:end:<key> -->

Usage:
    python scripts/docs/sync_metrics.py            # rewrite synced files in-place
    python scripts/docs/sync_metrics.py --check    # verify markers & prose drift; exit 1 on drift
    python scripts/docs/sync_metrics.py --dry-run  # print unified diff without writing
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = ROOT / "rta" / "evidence" / "manifest" / "RELEASE_EVIDENCE.json"
DEFAULT_TARGET = ROOT / "README.md"

SYNCED_TARGETS = (
    ROOT / "README.md",
    ROOT / "CONTRIBUTING.md",
    ROOT / "docs" / "README.md",
    ROOT / "docs" / "GETTING_STARTED.md",
    ROOT / "docs" / "ARCHITECTURE.md",
    ROOT / "docs" / "features" / "README-08-rules-registry.md",
    ROOT / "docs" / "features" / "README-11-cli-user-guide.md",
    ROOT / "docs" / "features" / "README-13-example-library.md",
    ROOT / "docs" / "features" / "README-17-mcp-exercises.md",
    ROOT / "docs" / "features" / "README-19-budget.md",
    ROOT / "docs" / "reference" / "rules.md",
    ROOT / "docs" / "reference" / "configuration.md",
    ROOT / "docs" / "reference" / "json-schema.md",
    ROOT / "rta" / "business-site" / "index.html",
    ROOT / "rta" / "business-site" / "assets" / "js" / "business.js",
    ROOT / "rta" / "business-site" / "features" / "advanced-rules.html",
    ROOT / "rta" / "business-site" / "features" / "budget.html",
    ROOT / "rta" / "business-site" / "features" / "rules.html",
    ROOT / "rta" / "business-site" / "features" / "validation.html",
    ROOT / "rta" / "evidence" / "README.md",
    ROOT / "rta" / "evidence" / "RELEASE_MANIFEST.md",
)

REQUIRED_MANIFEST_KEYS = (
    "product",
    "product_name",
    "version",
    "release_status",
    "license",
    "python_requirement",
    "test_count",
    "test_files",
    "rule_count",
    "iob_engine_rule_count",
    "iob_diagnostic_code_count",
    "iob_total_count",
    "total_checks",
    "golden_runner_count",
    "benchmark_suites",
    "phase_count",
    "evidence_updated",
)

# Core markers expected in README.md so no live manifest metric drifts out of sync.
REQUIRED_README_MARKERS = (
    "version_badge",
    "test_count",
    "golden_runner_count",
    "benchmark_suites",
    "rule_count",
    "total_checks_raw",
)

MARKER_RE = re.compile(
    r"(<!--\s*METRICS:start:([a-zA-Z0-9_]+)\s*-->|/\*\s*METRICS:start:([a-zA-Z0-9_]+)\s*\*/)(.*?)(<!--\s*METRICS:end:(?:\2|\3)\s*-->|/\*\s*METRICS:end:(?:\2|\3)\s*\*/)",
    re.S,
)
START_TAG_RE = re.compile(r"(?:<!--\s*METRICS:start:([a-zA-Z0-9_]+)\s*-->|/\*\s*METRICS:start:([a-zA-Z0-9_]+)\s*\*/)")
END_TAG_RE = re.compile(r"(?:<!--\s*METRICS:end:([a-zA-Z0-9_]+)\s*-->|/\*\s*METRICS:end:([a-zA-Z0-9_]+)\s*\*/)")
FENCE_RE = re.compile(r"^\s*```")


def load_manifest(manifest_path: Path = MANIFEST_PATH) -> dict:
    """Load and validate rta/evidence/manifest/RELEASE_EVIDENCE.json."""
    if not manifest_path.is_file():
        raise FileNotFoundError(f"SSOT manifest missing: {manifest_path}")
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    missing = [k for k in REQUIRED_MANIFEST_KEYS if k not in data]
    if missing:
        raise ValueError(f"Manifest {manifest_path} missing required keys: {missing}")
    return data


def _split_version(ver: str) -> str:
    """Render '2.0.0' as 'v2.0<span class=\"suffix\">.0</span>' for styled display."""
    parts = ver.split(".")
    if len(parts) >= 3:
        major_minor = ".".join(parts[:2])
        tail = "." + ".".join(parts[2:])
        return f'v{major_minor}<span class="suffix">{tail}</span>'
    return f"v{ver}"


def build_renderers(manifest: dict) -> dict[str, str]:
    """Build deterministic formatted strings keyed by METRICS marker name."""
    ver = str(manifest["version"])
    badge_ver = ver.replace("-", "--")
    test_count = int(manifest["test_count"])
    test_files = int(manifest["test_files"])
    rule_count = int(manifest["rule_count"])
    iob_engine = int(manifest["iob_engine_rule_count"])
    iob_diag = int(manifest["iob_diagnostic_code_count"])
    iob_total = int(manifest["iob_total_count"])
    total_checks = int(manifest["total_checks"])
    golden = int(manifest["golden_runner_count"])
    suites = int(manifest["benchmark_suites"])
    phases = int(manifest["phase_count"])

    repo_counts = manifest.get("repo_test_counts") or {}
    repo_total = int(repo_counts.get("total", test_count))
    v2_tests = int(repo_counts.get("v2_and_integration_tests", 0))
    ev_tests = int(repo_counts.get("evidence_benchmark_tests", 0))

    return {
        "product_name": str(manifest["product_name"]),
        "version": ver,
        "version_v": f"v{ver}",
        "version_js_str": f'"{ver}"',
        "version_badge": (
            f'\n  <img src="https://img.shields.io/badge/Version-{badge_ver}-blue" alt="Version">\n'
        ),
        "version_split_span": _split_version(ver),
        "test_count": f"**{test_count} pytest tests**",
        "test_count_raw": str(test_count),
        "test_count_data_span": f'<span data-count="{test_count}">0</span>',
        "repo_test_count_raw": str(repo_total),
        "v2_test_count_raw": str(v2_tests),
        "evidence_test_count_raw": str(ev_tests),
        "test_files": f"{test_files} test files",
        "test_files_raw": str(test_files),
        "rule_count": f"{rule_count} Rules",
        "rule_count_checks": f"{rule_count} semantic checks",
        "rule_count_codes": f"{rule_count} rule codes",
        "rule_count_raw": str(rule_count),
        "rule_count_data_span": f'<span data-count="{rule_count}">0</span>',
        "iob_engine_rule_count_raw": str(iob_engine),
        "iob_diagnostic_code_count_raw": str(iob_diag),
        "iob_total_count_raw": str(iob_total),
        "total_checks": f"{total_checks} checks",
        "total_checks_bold": f"**{total_checks} checks**",
        "total_checks_raw": str(total_checks),
        "total_checks_data_span": f'<span data-count="{total_checks}">0</span>',
        "checks_breakdown": (
            f"{rule_count} SDC/CHG rules + {iob_engine} IOB engine rules + "
            f"{iob_diag} IOB diagnostic codes"
        ),
        "golden_runner_count": f"**{golden} golden runners**",
        "golden_runner_count_raw": str(golden),
        "benchmark_suites": f"**{suites} benchmark suites**",
        "benchmark_suites_raw": str(suites),
        "benchmark_suites_data_span": f'<span data-count="{suites}">0</span>',
        "phase_count": str(phases),
        "python_requirement": str(manifest["python_requirement"]),
        "release_status": str(manifest["release_status"]),
        "evidence_updated": str(manifest["evidence_updated"]),
    }


def validate_marker_syntax(text: str, rel_name: str) -> list[str]:
    """Validate that every METRICS start/end comment is cleanly paired."""
    errors: list[str] = []
    starts = [(m.start(), m.group(1) or m.group(2)) for m in START_TAG_RE.finditer(text)]
    ends = [(m.start(), m.group(1) or m.group(2)) for m in END_TAG_RE.finditer(text)]
    if len(starts) != len(ends):
        errors.append(
            f"{rel_name}: mismatched METRICS marker count ({len(starts)} start vs {len(ends)} end)"
        )
    for (s_pos, s_key), (e_pos, e_key) in zip(starts, ends):
        if s_key != e_key:
            errors.append(
                f"{rel_name}: mismatched marker pair '{s_key}' vs '{e_key}' near offset {s_pos}"
            )
        elif e_pos < s_pos:
            errors.append(f"{rel_name}: end marker '{e_key}' precedes start marker")
    return errors


def render_synced_text(text: str, manifest: dict, rel_name: str = "README.md") -> tuple[str, list[str]]:
    """Return rewritten text with METRICS markers synced to manifest, plus errors."""
    errors = validate_marker_syntax(text, rel_name)
    renderers = build_renderers(manifest)

    def _replace(match: re.Match[str]) -> str:
        prefix = match.group(1)
        key = match.group(2) or match.group(3)
        suffix = match.group(5)
        if key not in renderers:
            errors.append(f"{rel_name}: unknown METRICS marker key '{key}'")
            return match.group(0)
        return f"{prefix}{renderers[key]}{suffix}"

    updated = MARKER_RE.sub(_replace, text)
    return updated, errors


def check_unmarked_prose_metrics(text: str, manifest: dict, rel_name: str) -> list[str]:
    """Detect hardcoded core manifest counts outside METRICS markers in prose.

    Skips fenced code blocks (`` ``` ``) where HTML comments cannot render cleanly,
    and strips HTML tags for HTML files so markup attributes aren't misread.
    """
    stripped = MARKER_RE.sub(" ", text)
    if rel_name.lower().endswith(".html"):
        stripped = re.sub(r"<[^>]+>", " ", stripped)

    tc = int(manifest["test_count"])
    rc = int(manifest["rule_count"])
    tchk = int(manifest["total_checks"])
    iob_t = int(manifest["iob_total_count"])
    gc = int(manifest["golden_runner_count"])
    sc = int(manifest["benchmark_suites"])

    patterns = (
        ("test_count", re.compile(rf"\b{tc}\s+(?:pytest\s+tests?|tests?|/{tc})\b", re.I)),
        ("rule_count", re.compile(rf"\b{rc}\s+(?:documented\s+)?(?:rules?|semantic\s+checks?|rule\s+codes?)\b", re.I)),
        ("total_checks", re.compile(rf"\b{tchk}\s+(?:total\s+)?(?:checks?|rules?(?:\s*&\s*checks?)?)\b", re.I)),
        ("iob_total_count", re.compile(rf"\b{iob_t}\s+IOB\b", re.I)),
        ("golden_runner_count", re.compile(rf"\b{gc}\s+golden\s+runners?\b", re.I)),
        ("benchmark_suites", re.compile(rf"\b{sc}\s+benchmark\s+suites?\b", re.I)),
    )

    errors: list[str] = []
    in_fence = False
    for lineno, line in enumerate(stripped.splitlines(), 1):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for key, pat in patterns:
            m = pat.search(line)
            if m:
                errors.append(
                    f"{rel_name}:{lineno}: hardcoded metric '{m.group(0)}' outside METRICS:{key} marker"
                )
    return errors


def check_target(
    target_path: Path,
    manifest: dict,
    *,
    require_core_markers: bool = True,
) -> tuple[bool, str, list[str]]:
    """Verify or render target_path against manifest; return (in_sync, updated_text, errors)."""
    try:
        rel_name = target_path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        rel_name = target_path.name
    original = target_path.read_text(encoding="utf-8")
    updated, errors = render_synced_text(original, manifest, rel_name=rel_name)

    if require_core_markers:
        present_keys = {m.group(2) or m.group(3) for m in MARKER_RE.finditer(original)}
        for req in REQUIRED_README_MARKERS:
            if req not in present_keys:
                errors.append(f"{rel_name}: missing required METRICS marker '{req}'")

    errors.extend(check_unmarked_prose_metrics(original, manifest, rel_name))

    if updated != original:
        diff = "".join(
            difflib.unified_diff(
                original.splitlines(keepends=True),
                updated.splitlines(keepends=True),
                fromfile=f"{rel_name} (current)",
                tofile=f"{rel_name} (from {MANIFEST_PATH.name})",
            )
        )
        errors.append(f"{rel_name}: METRICS marker drift detected:\n{diff}")

    return len(errors) == 0, updated, errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Sync or check METRICS markers across docs/site files against RELEASE_EVIDENCE.json."
    )
    ap.add_argument(
        "--manifest",
        type=Path,
        default=MANIFEST_PATH,
        help="Path to RELEASE_EVIDENCE.json manifest",
    )
    ap.add_argument(
        "--file",
        type=Path,
        action="append",
        dest="files",
        help="Target Markdown/HTML file(s) to sync/check (default: all SYNCED_TARGETS)",
    )
    ap.add_argument(
        "--check",
        action="store_true",
        help="Fail (exit 1) if markers are out of sync or prose contains unmarked metrics",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview unified diff without writing changes",
    )
    args = ap.parse_args(argv)

    try:
        manifest = load_manifest(args.manifest)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    targets = args.files or [p for p in SYNCED_TARGETS if p.is_file()]
    exit_code = 0

    for target in targets:
        if not target.is_file():
            print(f"ERROR: target file missing: {target}", file=sys.stderr)
            return 2
        require_core = target.resolve() == DEFAULT_TARGET.resolve()
        in_sync, updated, errors = check_target(
            target, manifest, require_core_markers=require_core
        )

        if args.check:
            if not in_sync:
                for err in errors:
                    print(err, file=sys.stderr)
                exit_code = 1
        elif args.dry_run:
            original = target.read_text(encoding="utf-8")
            if updated != original:
                sys.stdout.writelines(
                    difflib.unified_diff(
                        original.splitlines(keepends=True),
                        updated.splitlines(keepends=True),
                        fromfile=str(target),
                        tofile=f"{target} (synced)",
                    )
                )
        else:
            original = target.read_text(encoding="utf-8")
            syntax_errors = [e for e in errors if "marker drift detected" not in e and "outside METRICS:" not in e]
            if syntax_errors:
                for err in syntax_errors:
                    print(err, file=sys.stderr)
                return 2
            if updated != original:
                target.write_text(updated, encoding="utf-8")
                print(f"updated {target} from {args.manifest.name}")

    discovery_count = 0
    if not args.files:
        scripts_docs_dir = str(Path(__file__).resolve().parent)
        if scripts_docs_dir not in sys.path:
            sys.path.insert(0, scripts_docs_dir)
        import site_discovery

        discovery_files = {
            site_discovery.SITE_DIR / "llms.txt": site_discovery.build_llms_txt(manifest),
            site_discovery.SITE_DIR / "llms-full.txt": site_discovery.build_llms_full_txt(manifest),
            site_discovery.SITE_DIR / "sitemap.xml": site_discovery.build_sitemap_xml(manifest),
            site_discovery.SITE_DIR / "robots.txt": site_discovery.build_robots_txt(),
        }
        for page in site_discovery.iter_site_html_pages():
            orig_html = page.read_text(encoding="utf-8")
            discovery_files[page] = site_discovery.sync_html_discovery_head(orig_html, page, manifest)

        discovery_count = len(discovery_files)
        for dpath, expected_text in discovery_files.items():
            rel_d = dpath.resolve().relative_to(ROOT.resolve()).as_posix()
            cur_text = dpath.read_text(encoding="utf-8") if dpath.is_file() else None
            if cur_text == expected_text:
                continue
            if args.check:
                if cur_text is None:
                    print(f"MISSING discovery artifact: {rel_d}", file=sys.stderr)
                else:
                    diff = "".join(
                        difflib.unified_diff(
                            cur_text.splitlines(keepends=True),
                            expected_text.splitlines(keepends=True),
                            fromfile=f"{rel_d} (current)",
                            tofile=f"{rel_d} (expected)",
                        )
                    )
                    print(f"{rel_d}: discovery/JSON-LD drift detected:\n{diff}", file=sys.stderr)
                exit_code = 1
            elif args.dry_run:
                sys.stdout.writelines(
                    difflib.unified_diff(
                        (cur_text or "").splitlines(keepends=True),
                        expected_text.splitlines(keepends=True),
                        fromfile=str(dpath),
                        tofile=f"{dpath} (synced)",
                    )
                )
            else:
                dpath.parent.mkdir(parents=True, exist_ok=True)
                dpath.write_text(expected_text, encoding="utf-8")
                print(f"updated discovery asset {dpath}")

    if args.check and exit_code == 0:
        disc_note = f" + {discovery_count} discovery asset(s)" if discovery_count else ""
        print(
            f"metrics OK: {len(targets)} file(s){disc_note} synced with "
            f"{args.manifest.name} (v{manifest['version']}, "
            f"{manifest['test_count']} tests, {manifest['total_checks']} total checks "
            f"[{manifest['rule_count']}+{manifest['iob_engine_rule_count']}+{manifest['iob_diagnostic_code_count']}], "
            f"{manifest['benchmark_suites']} suites)"
        )
    elif not args.check and not args.dry_run:
        print(f"sync complete: {len(targets)} file(s) checked against {args.manifest.name}")

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
