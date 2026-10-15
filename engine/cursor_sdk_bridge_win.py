"""Windows-safe cursor-sdk bridge discovery (avoids select() on stderr pipes)."""

from __future__ import annotations

import os
import time
from typing import Any, Mapping


def patch_cursor_bridge_discovery_on_windows() -> None:
    if os.name != "nt":
        return
    try:
        import cursor_sdk._bridge as bridge_mod
    except ImportError:
        return
    if getattr(bridge_mod, "_read_discovery", None) is _read_discovery_blocking:
        return
    bridge_mod._read_discovery = _read_discovery_blocking  # type: ignore[assignment]


def _read_discovery_blocking(
    process: Any,
    timeout: float,
) -> Mapping[str, Any]:
    from cursor_sdk._bridge import parse_discovery_line
    from cursor_sdk.errors import CursorSDKError

    if process.stderr is None:
        raise CursorSDKError("Bridge process stderr is unavailable")

    deadline = time.monotonic() + float(timeout)
    stderr_lines: list[str] = []

    while time.monotonic() < deadline:
        # Blocking readline on text PIPE — OK in subprocess / worker; no selectors.
        line = process.stderr.readline()
        if line:
            stderr_lines.append(line)
            discovery = parse_discovery_line(line)
            if discovery is not None:
                return discovery
        code = process.poll()
        if code is not None:
            rest = process.stderr.read() or ""
            if rest:
                stderr_lines.append(rest)
                discovery = parse_discovery_line(rest)
                if discovery is not None:
                    return discovery
            raise CursorSDKError(
                f"Bridge exited before discovery with status {code}: "
                + "".join(stderr_lines)
            )
        if not line:
            time.sleep(0.05)

    raise CursorSDKError("Timed out waiting for bridge discovery")
