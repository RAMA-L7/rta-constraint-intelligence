"""BOM- and locale-tolerant text decoding helpers shared across Ṛta CLI and engines."""

from __future__ import annotations

import locale
from pathlib import Path
import sys
from typing import Optional, TextIO


class InputEncodingError(ValueError):
    """Raised when an input file cannot be decoded safely into text."""


def read_text_auto(
    path: str | Path,
    encoding: str = "auto",
    *,
    warn: bool = True,
    stream: Optional[TextIO] = None,
) -> str:
    """Read text file using explicit encoding or auto (UTF-8-SIG -> locale/cp1252).

    Emits an explicit warning to ``stderr`` whenever a non-UTF-8 fallback encoding
    is used so ANSI-encoded inputs (e.g. PowerShell 5.1 default cp1252) succeed
    without masking silent encoding assumptions. Binary/invalid byte sequences
    raise ``InputEncodingError`` naming the first bad byte offset and hex value.
    """
    p = Path(path)
    raw = p.read_bytes()

    nul_idx = raw.find(b"\x00")
    if nul_idx != -1:
        raise InputEncodingError(
            f"cannot decode '{p}': NUL byte (0x00) detected at offset {nul_idx}; "
            "save the file as UTF-8 text or pass --encoding <name>"
        )

    enc_req = (encoding or "auto").strip()
    if enc_req.lower() != "auto":
        try:
            return raw.decode(enc_req, errors="strict")
        except LookupError as exc:
            raise InputEncodingError(
                f"unknown encoding '{enc_req}' for '{p}': {exc}"
            ) from exc
        except UnicodeDecodeError as exc:
            bad = raw[exc.start] if exc.start < len(raw) else 0
            raise InputEncodingError(
                f"cannot decode '{p}' using '{enc_req}' at byte offset {exc.start} "
                f"(byte 0x{bad:02x}); save as UTF-8 or pass --encoding <name>"
            ) from exc

    try:
        return raw.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as utf_exc:
        loc_enc = (locale.getpreferredencoding(False) or "").strip()
        candidates: list[str] = []
        if loc_enc and loc_enc.lower().replace("-", "") not in ("utf8", "utf8sig", "ascii"):
            candidates.append(loc_enc)
        if "cp1252" not in {c.lower() for c in candidates}:
            candidates.append("cp1252")

        for cand in candidates:
            try:
                text = raw.decode(cand, errors="strict")
                if warn:
                    err_io = stream if stream is not None else sys.stderr
                    err_io.write(
                        f"Note: '{p}' decoded as {cand} (not UTF-8); "
                        f"save as UTF-8 or pass --encoding {cand}.\n"
                    )
                return text
            except (UnicodeDecodeError, LookupError):
                continue

        bad = raw[utf_exc.start] if utf_exc.start < len(raw) else 0
        loc_disp = loc_enc or "unknown"
        raise InputEncodingError(
            f"cannot decode '{p}' as UTF-8 (first invalid byte 0x{bad:02x} at offset "
            f"{utf_exc.start}) or locale '{loc_disp}'/cp1252; save the file as UTF-8 "
            f"or pass --encoding <name>"
        ) from utf_exc
