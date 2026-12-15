"""Pure-Python RFC 8032 Ed25519 asymmetric signing and verification.

Zero external dependencies: relies solely on Python standard-library ``hashlib``,
``base64``, ``json``, and ``os`` so air-gapped EDA hosts and lightweight CI runners
can generate keys, sign approvals, and verify signatures consistently.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional, Tuple


class Ed25519Error(ValueError):
    """Raised when an Ed25519 key, signature, or key configuration is invalid."""


# RFC 8032 Section 5.1 constants
_P = (1 << 255) - 19
_L = (1 << 252) + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)
_BY = (4 * pow(5, _P - 2, _P)) % _P
_BX = 15112221349535400772501151409588531511454012693041857206046113283949847762202
_B = (_BX, _BY, 1, (_BX * _BY) % _P)
_NEUTRAL = (0, 1, 1, 0)

# ASN.1 DER prefixes for standard Ed25519 PKCS#8 private / SPKI public keys
_PKCS8_ED25519_PREFIX = bytes.fromhex("302e020100300506032b657004220420")
_SPKI_ED25519_PREFIX = bytes.fromhex("302a300506032b6570032100")

_Point = Tuple[int, int, int, int]


def _sha512(data: bytes) -> bytes:
    return hashlib.sha512(data).digest()


def _point_add(p: _Point, q: _Point) -> _Point:
    x1, y1, z1, t1 = p
    x2, y2, z2, t2 = q
    a = ((y1 - x1) * (y2 - x2)) % _P
    b = ((y1 + x1) * (y2 + x2)) % _P
    c = (2 * t1 * t2 * _D) % _P
    d = (2 * z1 * z2) % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _point_mul(s: int, p: _Point) -> _Point:
    acc = _NEUTRAL
    cur = p
    k = s
    while k > 0:
        if k & 1:
            acc = _point_add(acc, cur)
        cur = _point_add(cur, cur)
        k >>= 1
    return acc


def _point_eq(p: _Point, q: _Point) -> bool:
    return ((p[0] * q[2] - q[0] * p[2]) % _P == 0) and ((p[1] * q[2] - q[1] * p[2]) % _P == 0)


def _point_compress(p: _Point) -> bytes:
    zinv = pow(p[2], _P - 2, _P)
    x = (p[0] * zinv) % _P
    y = (p[1] * zinv) % _P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _point_decompress(enc: bytes) -> Optional[_Point]:
    if len(enc) != 32:
        return None
    y_raw = int.from_bytes(enc, "little")
    sign = y_raw >> 255
    y = y_raw & ((1 << 255) - 1)
    if y >= _P:
        return None
    y2 = (y * y) % _P
    u = (y2 - 1) % _P
    v = (_D * y2 + 1) % _P
    v3 = (v * v * v) % _P
    v7 = (v3 * v3 * v) % _P
    x = (u * v3 * pow((u * v7) % _P, (_P - 5) // 8, _P)) % _P
    chk = (v * x * x) % _P
    if chk != u:
        x = (x * _I) % _P
        if (v * x * x) % _P != u:
            return None
    if x == 0 and sign == 1:
        return None
    if (x & 1) != sign:
        x = (_P - x) % _P
    return (x, y, 1, (x * y) % _P)


def _clamp_scalar(digest_low32: bytes) -> int:
    arr = bytearray(digest_low32)
    arr[0] &= 248
    arr[31] &= 127
    arr[31] |= 64
    return int.from_bytes(arr, "little")


def derive_public_key(seed: bytes) -> bytes:
    """Derive 32-byte RFC 8032 Ed25519 public key from a 32-byte private seed."""
    if len(seed) != 32:
        raise Ed25519Error(f"Ed25519 private seed must be 32 bytes, got {len(seed)}")
    h = _sha512(seed)
    a = _clamp_scalar(h[:32])
    return _point_compress(_point_mul(a, _B))


def sign_message(seed: bytes, message: bytes) -> bytes:
    """Sign ``message`` with a 32-byte Ed25519 private seed, returning 64-byte signature."""
    if len(seed) != 32:
        raise Ed25519Error(f"Ed25519 private seed must be 32 bytes, got {len(seed)}")
    h = _sha512(seed)
    a = _clamp_scalar(h[:32])
    prefix = h[32:]
    pub = _point_compress(_point_mul(a, _B))

    r = int.from_bytes(_sha512(prefix + message), "little") % _L
    r_enc = _point_compress(_point_mul(r, _B))
    k = int.from_bytes(_sha512(r_enc + pub + message), "little") % _L
    s = (r + k * a) % _L
    return r_enc + s.to_bytes(32, "little")


def verify_signature(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """Verify a 64-byte RFC 8032 Ed25519 ``signature`` against ``public_key`` and ``message``."""
    if len(public_key) != 32 or len(signature) != 64:
        return False
    a_pt = _point_decompress(public_key)
    r_pt = _point_decompress(signature[:32])
    if a_pt is None or r_pt is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        return False
    k = int.from_bytes(_sha512(signature[:32] + public_key + message), "little") % _L
    lhs = _point_mul(s, _B)
    rhs = _point_add(r_pt, _point_mul(k, a_pt))
    return _point_eq(lhs, rhs)


def generate_keypair() -> Tuple[bytes, bytes]:
    """Generate a random ``(seed_32, public_key_32)`` Ed25519 keypair."""
    seed = os.urandom(32)
    return seed, derive_public_key(seed)


def encode_key_string(raw32: bytes) -> str:
    return "ed25519:" + base64.b64encode(raw32).decode("ascii")


def _decode_raw_key_str(text: str, *, der_prefix: bytes, label: str) -> bytes:
    s = str(text or "").strip()
    if not s:
        raise Ed25519Error(f"empty Ed25519 {label}")

    if s.startswith("-----BEGIN "):
        lines = [ln.strip() for ln in s.splitlines() if ln.strip() and not ln.strip().startswith("-----")]
        try:
            der = base64.b64decode("".join(lines), validate=True)
        except Exception as exc:
            raise Ed25519Error(f"invalid PEM Ed25519 {label}: {exc}") from exc
        if len(der) == len(der_prefix) + 32 and der.startswith(der_prefix):
            return der[-32:]
        if len(der) == 32:
            return der
        raise Ed25519Error(f"unsupported PEM Ed25519 {label} structure")

    if s.lower().startswith("ed25519:"):
        s = s.split(":", 1)[1].strip()

    if len(s) == 64 and all(c in "0123456789abcdefABCDEF" for c in s):
        return bytes.fromhex(s)

    try:
        raw = base64.b64decode(s, validate=True)
    except Exception as exc:
        raise Ed25519Error(f"invalid base64/hex Ed25519 {label}: {exc}") from exc
    if len(raw) != 32:
        raise Ed25519Error(f"Ed25519 {label} must decode to 32 bytes, got {len(raw)}")
    return raw


def parse_public_key_spec(spec: str | Path) -> Tuple[bytes, str]:
    """Load a 32-byte Ed25519 public key and optional ``key_id`` from a key string or file path."""
    raw_str = str(spec or "").strip()
    if not raw_str:
        raise Ed25519Error("empty public key specification")

    p = Path(raw_str)
    key_id = ""
    if p.is_file():
        txt = p.read_text(encoding="utf-8-sig").strip()
        if txt.startswith("{"):
            try:
                obj = json.loads(txt)
            except json.JSONDecodeError as exc:
                raise Ed25519Error(f"malformed JSON public key file '{raw_str}': {exc}") from exc
            key_id = str(obj.get("key_id", "") or "").strip()
            raw_str = str(obj.get("public_key", "") or "").strip()
        else:
            raw_str = txt

    pub = _decode_raw_key_str(raw_str, der_prefix=_SPKI_ED25519_PREFIX, label="public key")
    return pub, key_id


def parse_private_key_file(path: str | Path) -> Tuple[bytes, bytes, str]:
    """Load ``(seed_32, public_key_32, key_id)`` from a private key JSON or PEM/key file."""
    p = Path(path)
    try:
        txt = p.read_text(encoding="utf-8-sig").strip()
    except OSError as exc:
        raise Ed25519Error(f"cannot read Ed25519 signing key '{path}': {exc}") from exc

    key_id = ""
    pub_expected: Optional[bytes] = None
    if txt.startswith("{"):
        try:
            obj = json.loads(txt)
        except json.JSONDecodeError as exc:
            raise Ed25519Error(f"malformed JSON signing key '{path}': {exc}") from exc
        if not isinstance(obj, dict):
            raise Ed25519Error(f"signing key '{path}' JSON must be an object")
        key_id = str(obj.get("key_id", "") or "").strip()
        priv_str = str(obj.get("private_key", "") or obj.get("seed", "") or "").strip()
        seed = _decode_raw_key_str(priv_str, der_prefix=_PKCS8_ED25519_PREFIX, label="private key")
        pub_str = str(obj.get("public_key", "") or "").strip()
        if pub_str:
            pub_expected = _decode_raw_key_str(pub_str, der_prefix=_SPKI_ED25519_PREFIX, label="public key")
    else:
        seed = _decode_raw_key_str(txt, der_prefix=_PKCS8_ED25519_PREFIX, label="private key")

    derived_pub = derive_public_key(seed)
    if pub_expected is not None and pub_expected != derived_pub:
        raise Ed25519Error(f"signing key '{path}' public_key does not match private_key")
    return seed, derived_pub, key_id
