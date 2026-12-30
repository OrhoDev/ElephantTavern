"""Connect OpenRouter in the browser instead of copying a key (OAuth with PKCE).

The player signs in on openrouter.ai and allows this app. OpenRouter sends the browser back
here with a one-time code, and only this process holds the secret that turns it into a key.
Docs: https://openrouter.ai/docs/use-cases/oauth-pkce
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import threading
import time
from typing import Any, Callable, Dict
from urllib.parse import urlencode

AUTH_URL = "https://openrouter.ai/auth"
EXCHANGE_URL = "https://openrouter.ai/api/v1/auth/keys"
_LIFETIME = 600  # their codes last ten minutes

_lock = threading.Lock()
_waiting: Dict[str, Any] = {}
_result: Dict[str, str] = {"state": "idle", "error": ""}


class ConnectError(RuntimeError):
    pass


def start(port: int) -> str:
    """The page to open. A newer attempt replaces an older one."""
    verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(24)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    with _lock:
        _waiting.clear()
        _waiting.update(verifier=verifier, state=state, until=time.monotonic() + _LIFETIME)
        _result.update(state="waiting", error="")
    # Their docs promise "localhost" on any port, and say nothing about 127.0.0.1.
    return f"{AUTH_URL}?" + urlencode({
        "callback_url": f"http://localhost:{int(port)}/api/connect/openrouter/back",
        "code_challenge": challenge, "code_challenge_method": "S256", "state": state, "key_label": "ElephantTavern",
    })


def status() -> Dict[str, str]:
    with _lock:
        if _result["state"] == "waiting" and time.monotonic() > _waiting.get("until", 0):
            _result.update(state="error", error="That took too long. Start again.")
        return dict(_result)


def _exchange(code: str, verifier: str) -> str:
    import httpx

    try:
        answer = httpx.post(
            EXCHANGE_URL, json={"code": code, "code_verifier": verifier, "code_challenge_method": "S256"}, timeout=20
        )
        key = answer.json().get("key") if answer.status_code == 200 else ""
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        raise ConnectError("OpenRouter could not be reached. Try again.") from exc
    if not isinstance(key, str) or not key.strip():
        raise ConnectError("OpenRouter did not give a key. Try again.")
    return key.strip()


def finish(code: str, state: str, *, exchange: Callable[[str, str], str] = _exchange) -> str:
    """The new key. Works once, and only for the attempt this process started."""
    with _lock:
        known = _waiting.get("state") or ""
        if not code or not known or not secrets.compare_digest(known.encode(), str(state or "").encode()):
            raise ConnectError("This page does not belong to a connection that ElephantTavern started.")
        verifier, late = _waiting["verifier"], time.monotonic() > _waiting["until"]
        _waiting.clear()
    if late:
        raise fail(ConnectError("That took too long. Start again."))
    try:
        return exchange(code, verifier)
    except ConnectError as exc:
        raise fail(exc)


def fail(exc: ConnectError) -> ConnectError:
    with _lock:
        _result.update(state="error", error=str(exc))
    return exc


def done() -> None:
    with _lock:
        _result.update(state="done", error="")
