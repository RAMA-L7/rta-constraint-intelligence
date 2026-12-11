#!/usr/bin/env python3
"""Verify internal relative links across Markdown and site HTML files.

Usage:
    python scripts/docs/verify_links.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[2]

SCAN_ROOTS = (
    ROOT / "README.md",
    ROOT / "CONTRIBUTING.md",
    ROOT / "CHANGELOG.md",
    ROOT / "index.html",
    ROOT / "docs",
    ROOT / "rta" / "README.md",
    ROOT / "rta" / "docs",
    ROOT / "rta" / "business-site",
    ROOT / "rta" / "evidence" / "README.md",
    ROOT / "rta" / "evidence" / "RELEASE_MANIFEST.md",
    ROOT / "rta" / "website" / "index.html",
)

MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
HTML_ATTR_RE = re.compile(r'\b(?:href|src)\s*=\s*"([^"]+)"', re.IGNORECASE)
FENCE_RE = re.compile(r"^\s*```")


def _iter_files() -> list[Path]:
    files: list[Path] = []
    for item in SCAN_ROOTS:
        if item.is_file():
            files.append(item)
        elif item.is_dir():
            for p in sorted(item.rglob("*")):
                if p.is_file() and p.suffix.lower() in {".md", ".html"}:
                    files.append(p)
    return files


def _strip_fences(text: str) -> str:
    out: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            out.append(line)
    return "\n".join(out)


def _should_skip_target(raw: str) -> bool:
    t = raw.strip()
    if not t or t.startswith(("#", "http://", "https://", "mailto:", "javascript:", "data:")):
        return True
    return False


def main() -> int:
    broken: list[str] = []
    files = _iter_files()
    for fpath in files:
        text = fpath.read_text(encoding="utf-8", errors="replace")
        if fpath.suffix.lower() == ".md":
            targets = MD_LINK_RE.findall(_strip_fences(text))
        else:
            targets = HTML_ATTR_RE.findall(text)

        for raw in targets:
            target = raw.strip().split()[0].strip("<>")
            if _should_skip_target(target):
                continue
            path_part = unquote(target.split("#", 1)[0].split("?", 1)[0])
            if not path_part:
                continue
            resolved = (fpath.parent / path_part).resolve()
            if not resolved.exists():
                rel_src = fpath.relative_to(ROOT).as_posix()
                broken.append(f"{rel_src}: broken link '{raw}' -> {path_part}")

    if broken:
        print(f"BROKEN LINKS ({len(broken)}):")
        for item in broken:
            print(" -", item)
        return 1

    print(f"links OK: checked {len(files)} files, 0 broken relative links")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
