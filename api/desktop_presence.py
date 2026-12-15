"""Quit the desktop engine after the browser is gone.

A refresh and a second tab must not kill the process. Each open page
checks in with its own id. Closing the last page starts a short grace
so the replacement page can check in. A page left in the background
keeps its id until its check-ins go stale, which is long enough for a
browser to throttle timers.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Callable

_STARTUP_S = 90.0
_IDLE_S = 75.0
_REFRESH_S = 8.0

_lock = threading.Lock()
_started = time.monotonic()
_clients: dict[str, float] = {}
_ever = False
_empty_since: float | None = None
_watch_started = False


def _seconds(name: str, default: float) -> float:
    raw = (os.environ.get(name) or "").strip()
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def startup_grace_s() -> float:
    return _seconds("ET_DESKTOP_STARTUP_GRACE_S", _STARTUP_S)


def idle_s() -> float:
    return _seconds("ET_DESKTOP_IDLE_S", _IDLE_S)


def refresh_grace_s() -> float:
    return _seconds("ET_DESKTOP_REFRESH_GRACE_S", _REFRESH_S)


def desktop_mode() -> bool:
    return (os.environ.get("ELEPHANTTAVERN_DESKTOP") or "").strip().lower() in (
        "1",
        "true",
        "yes",
    )


def reset_for_tests() -> None:
    global _started, _ever, _empty_since, _watch_started
    with _lock:
        _started = time.monotonic()
        _clients.clear()
        _ever = False
        _empty_since = None
        _watch_started = False


def note_presence(client_id: str, *, bye: bool = False, now: float | None = None) -> None:
    """Record one open page. ``bye`` drops that page."""
    global _ever, _empty_since
    ident = str(client_id or "").strip()[:64]
    if not ident:
        return
    moment = time.monotonic() if now is None else float(now)
    with _lock:
        if bye:
            _clients.pop(ident, None)
        else:
            _clients[ident] = moment
            _ever = True
        _sweep_locked(moment)


def _sweep_locked(now: float) -> None:
    global _empty_since
    stale = [ident for ident, seen in _clients.items() if now - seen >= idle_s()]
    for ident in stale:
        _clients.pop(ident, None)
    if _clients:
        _empty_since = None
    elif _ever and _empty_since is None:
        _empty_since = now


def should_exit(now: float | None = None) -> bool:
    """True when no page is open and the grace period has elapsed."""
    moment = time.monotonic() if now is None else float(now)
    with _lock:
        _sweep_locked(moment)
        if not _ever:
            return moment - _started >= startup_grace_s()
        if _clients:
            return False
        if _empty_since is None:
            return False
        return moment - _empty_since >= refresh_grace_s()


def start_watch(stop: Callable[[], None]) -> None:
    """Daemon thread. ``stop`` should ask every uvicorn server to exit."""
    global _watch_started
    with _lock:
        if _watch_started:
            return
        _watch_started = True

    def _loop() -> None:
        while True:
            time.sleep(1.0)
            if should_exit():
                try:
                    stop()
                except Exception:
                    pass
                return

    threading.Thread(target=_loop, name="desktop-presence", daemon=True).start()
