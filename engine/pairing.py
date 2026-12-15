"""LAN device pairing: short claim codes and hashed device tokens on disk."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine.paths import data_root

CLAIM_TTL_SEC = 8 * 60
DEVICE_TTL_SEC = 14 * 24 * 60 * 60
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CLAIM_FAIL_WINDOW_SEC = 60
_CLAIM_FAIL_MAX = 8
_lock = threading.Lock()
_fail_lock = threading.Lock()
_fail_buckets: Dict[str, List[float]] = {}


def pairing_path() -> Path:
    return data_root() / "pairings.json"


def _hash_secret(secret: str, value: str) -> str:
    return hmac.new(secret.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).hexdigest()


def _empty_store() -> Dict[str, Any]:
    return {
        "pairing_secret": secrets.token_hex(32),
        "claim": None,
        "devices": [],
    }


def _load_unlocked() -> Dict[str, Any]:
    path = pairing_path()
    if not path.is_file():
        return _empty_store()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty_store()
    if not isinstance(data, dict):
        return _empty_store()
    if not str(data.get("pairing_secret") or "").strip():
        data["pairing_secret"] = secrets.token_hex(32)
    if not isinstance(data.get("devices"), list):
        data["devices"] = []
    return data


def _save_unlocked(data: Dict[str, Any]) -> None:
    path = pairing_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    from engine.secret_files import restrict_secret_file

    restrict_secret_file(path)


def _mint_code() -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))


def _peer_key(peer: str) -> str:
    return str(peer or "").strip()[:128]


def claim_is_throttled(peer: str) -> bool:
    """True when this IP has too many recent failed claim attempts."""
    key = _peer_key(peer)
    if not key:
        return False
    now = time.time()
    cutoff = now - _CLAIM_FAIL_WINDOW_SEC
    with _fail_lock:
        stamps = [t for t in _fail_buckets.get(key, []) if t >= cutoff]
        if stamps:
            _fail_buckets[key] = stamps
        else:
            _fail_buckets.pop(key, None)
        return len(stamps) >= _CLAIM_FAIL_MAX


def record_claim_failure(peer: str) -> None:
    key = _peer_key(peer)
    if not key:
        return
    now = time.time()
    cutoff = now - _CLAIM_FAIL_WINDOW_SEC
    with _fail_lock:
        stamps = [t for t in _fail_buckets.get(key, []) if t >= cutoff]
        stamps.append(now)
        _fail_buckets[key] = stamps


def record_claim_success(peer: str) -> None:
    key = _peer_key(peer)
    if not key:
        return
    with _fail_lock:
        _fail_buckets.pop(key, None)


def mint_claim_code() -> Dict[str, Any]:
    """Replace any outstanding claim code. Localhost Settings → Phone."""
    now = int(time.time())
    code = _mint_code()
    with _lock:
        data = _load_unlocked()
        secret = str(data["pairing_secret"])
        data["claim"] = {
            "code_hash": _hash_secret(secret, code),
            "expires_at": now + CLAIM_TTL_SEC,
        }
        _save_unlocked(data)
    return {"code": code, "expires_at": now + CLAIM_TTL_SEC, "ttl_sec": CLAIM_TTL_SEC}


def claim_code(code: str) -> Optional[Dict[str, Any]]:
    """Single-use claim. Returns plaintext device_token once."""
    raw = str(code or "").strip().upper().replace(" ", "").replace("-", "")
    if not raw:
        return None
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    device_id = str(uuid.uuid4())
    device_expires = now + DEVICE_TTL_SEC
    with _lock:
        data = _load_unlocked()
        secret = str(data["pairing_secret"])
        claim = data.get("claim") or {}
        if not isinstance(claim, dict):
            return None
        expires = int(claim.get("expires_at") or 0)
        expected = str(claim.get("code_hash") or "")
        if not expected or expires < now:
            data["claim"] = None
            _save_unlocked(data)
            return None
        if not hmac.compare_digest(expected, _hash_secret(secret, raw)):
            return None
        data["claim"] = None
        data["devices"].append(
            {
                "id": device_id,
                "token_hash": _hash_secret(secret, token),
                "created_at": now,
                "expires_at": device_expires,
            }
        )
        _save_unlocked(data)
    return {
        "device_token": token,
        "device_id": device_id,
        "expires_at": device_expires,
        "ttl_sec": DEVICE_TTL_SEC,
    }


def token_is_valid(token: str) -> bool:
    raw = str(token or "").strip()
    if not raw:
        return False
    now = int(time.time())
    with _lock:
        data = _load_unlocked()
        secret = str(data["pairing_secret"])
        digest = _hash_secret(secret, raw)
        for row in data.get("devices") or []:
            if not isinstance(row, dict):
                continue
            stored = str(row.get("token_hash") or "")
            if not stored or not hmac.compare_digest(stored, digest):
                continue
            expires = int(row.get("expires_at") or 0)
            if not expires:
                created = int(row.get("created_at") or 0)
                expires = created + DEVICE_TTL_SEC if created else 0
            if not expires or expires < now:
                return False
            return True
    return False


def list_devices() -> List[Dict[str, Any]]:
    with _lock:
        data = _load_unlocked()
        out = []
        for row in data.get("devices") or []:
            if not isinstance(row, dict):
                continue
            did = str(row.get("id") or "").strip()
            if not did:
                continue
            created = int(row.get("created_at") or 0)
            expires_at = int(row.get("expires_at") or 0)
            if not expires_at and created:
                expires_at = created + DEVICE_TTL_SEC
            out.append(
                {
                    "id": did,
                    "created_at": created,
                    "expires_at": expires_at,
                }
            )
        return out


def revoke_device(device_id: str) -> bool:
    did = str(device_id or "").strip()
    if not did:
        return False
    with _lock:
        data = _load_unlocked()
        before = len(data.get("devices") or [])
        data["devices"] = [
            row
            for row in (data.get("devices") or [])
            if not (isinstance(row, dict) and str(row.get("id") or "") == did)
        ]
        if len(data["devices"]) == before:
            return False
        _save_unlocked(data)
        return True


def rotate_all() -> int:
    """Invalidate every device token and outstanding claim code."""
    with _lock:
        data = _load_unlocked()
        n = len(data.get("devices") or [])
        data["pairing_secret"] = secrets.token_hex(32)
        data["claim"] = None
        data["devices"] = []
        _save_unlocked(data)
        return n
