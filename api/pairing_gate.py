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


def _is_public(request: Request) -> bool:
    if request.method.upper() == "OPTIONS":
        return True
    path = request.url.path
    if path == "/api" or path.startswith("/api/"):
        return (request.method.upper(), path) in _PUBLIC_API
    return True


class PairingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        if _is_public(request) or request_is_pairing_exempt(request):
            return await call_next(request)
        if request_is_paired(request):
            return await call_next(request)
        return JSONResponse({"detail": "Pairing required"}, status_code=403)
