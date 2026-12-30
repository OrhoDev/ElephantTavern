"""What to do when the port is taken: show the app that already runs, or move to a free port."""

from __future__ import annotations

import json
import socket
import urllib.request


def _taken(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def is_elephant_tavern(port: int) -> bool:
    """True when the program on this port is another ElephantTavern."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/ping", timeout=2) as answer:
            body = json.loads(answer.read(2000))
    except (OSError, ValueError):
        return False
    return isinstance(body, dict) and body.get("ok") == "true" and "desktop" in body


def pick_port(wanted: int, tries: int = 10) -> tuple[int, bool]:
    """(port, already running). Raises OSError when every port nearby is taken."""
    for port in range(wanted, wanted + tries):
        if not _taken(port):
            return port, False
        if is_elephant_tavern(port):
            return port, True
    raise OSError(f"Ports {wanted} to {wanted + tries - 1} are all in use.")
