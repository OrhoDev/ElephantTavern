"""Require a paired device token for LAN API access; loopback stays open."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from api.localhost_guard import request_is_localhost, request_peer_host
from engine.pairing import token_is_valid

_PUBLIC_API = frozenset(
    {
        ("GET", "/api/ping"),
        ("GET", "/api/health"),
        ("POST", "/api/pair/claim"),
        ("GET", "/api/pair/status"),
        ("GET", "/api/pair/ca.crt"),
        ("GET", "/api/pair/ca.mobileconfig"),
        ("POST", "/api/desktop/presence"),
    }
)

# HTTP on the LAN is liveness and pairing status only. The CA is fetched
# after the phone has opened the HTTPS QR, so a cleartext response cannot
# substitute a different certificate.
_CLEARTEXT_LAN_OK = frozenset(
    {
        ("GET", "/api/ping"),
        ("GET", "/api/health"),
        ("GET", "/api/pair/status"),
    }
)

# Starlette TestClient default peer; not a real TCP address.
_TESTCLIENT_PEER = "testclient"


def extract_pair_token(request: Request) -> str:
    auth = (request.headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    header = (request.headers.get("x-et-pair-token") or "").strip()
    if header:
        return header
    return (request.cookies.get("et_pair") or "").strip()


def request_is_pairing_exempt(request: Request) -> bool:
    if request_is_localhost(request):
        return True
    return request_peer_host(getattr(getattr(request, "client", None), "host", None)) == _TESTCLIENT_PEER


def request_is_paired(request: Request) -> bool:
    return token_is_valid(extract_pair_token(request))


def request_is_tls(request: Request) -> bool:
    """True when this request arrived on HTTPS.

    Do not trust X-Forwarded-Proto from a LAN peer — that header is easy to spoof.
    Vite's loopback proxy may set it; loopback is pairing-exempt anyway.
    """
    if str(request.url.scheme or "").lower() == "https":
        return True
    return False


def lan_https_required() -> bool:
    """LAN pairing and play must use HTTPS when the local CA exists."""
    from engine.lan_tls import tls_listen_port, tls_material_present

    return tls_listen_port() > 0 and tls_material_present()


def _is_public(request: Request) -> bool:
    if request.method.upper() == "OPTIONS":
        return True
    path = request.url.path
    if path == "/api" or path.startswith("/api/"):
        return (request.method.upper(), path) in _PUBLIC_API
    return True


def _cleartext_lan_ok(request: Request) -> bool:
    if request.method.upper() == "OPTIONS":
        return True
    path = request.url.path
    if path == "/api" or path.startswith("/api/"):
        return (request.method.upper(), path) in _CLEARTEXT_LAN_OK
    return False


class PairingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        if request_is_pairing_exempt(request):
            return await call_next(request)
        if lan_https_required() and not request_is_tls(request) and not _cleartext_lan_ok(request):
            return JSONResponse({"detail": "HTTPS required"}, status_code=403)
        if _is_public(request):
            return await call_next(request)
        if request_is_paired(request):
            return await call_next(request)
        return JSONResponse({"detail": "Pairing required"}, status_code=403)
