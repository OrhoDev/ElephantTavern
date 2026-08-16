"""Loopback-only gate for key and admin mutations.

Vite's LAN proxy makes TCP connections from 127.0.0.1, so checking
``request.client.host`` alone treats a phone as localhost. Forwarded
headers from that proxy must be honored, and a non-loopback peer is
never trusted even if it spoofs ``X-Forwarded-For``.
"""

from __future__ import annotations

from fastapi import HTTPException, Request

_LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})


def request_peer_host(raw: str | None) -> str:
    host = (raw or "").strip().lower()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if host.startswith("::ffff:"):
        host = host[7:]
    if "%" in host:
        host = host.split("%", 1)[0]
    if host.count(":") == 1:
        maybe_ipv4, maybe_port = host.rsplit(":", 1)
        if maybe_port.isdigit():
            host = maybe_ipv4
    return host


def _is_loopback_host(raw: str | None) -> bool:
    return request_peer_host(raw) in _LOOPBACK


def request_is_localhost(request: Request) -> bool:
    client = getattr(request, "client", None)
    if not _is_loopback_host(getattr(client, "host", None) if client else None):
        return False
    xff = request.headers.get("x-forwarded-for") or ""
    if xff and not _is_loopback_host(xff.split(",", 1)[0]):
        return False
    xri = (request.headers.get("x-real-ip") or "").strip()
    if xri and not _is_loopback_host(xri.split(",", 1)[0]):
        return False
    return True


def require_localhost(request: Request) -> None:
    if not request_is_localhost(request):
        raise HTTPException(status_code=403, detail="Localhost only")
