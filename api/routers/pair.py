"""Phone pairing endpoints."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from api.localhost_guard import require_localhost
from api.pairing_gate import lan_https_required, request_is_paired, request_is_pairing_exempt, request_is_tls
from engine.lan_access import lan_access_payload, qr_svg_data_uri
from engine.lan_tls import ca_mobileconfig, read_ca_pem, tls_material_present
from engine.pairing import (
    DEVICE_TTL_SEC,
    claim_code,
    claim_is_throttled,
    list_devices,
    mint_claim_code,
    record_claim_failure,
    record_claim_success,
    revoke_device,
    rotate_all,
)

router = APIRouter(tags=["pair"])

_PAIR_COOKIE = "et_pair"


class ClaimBody(BaseModel):
    code: str = ""


class PairCodeBody(BaseModel):
    page_port: Optional[int] = None


def _claim_url(base: str, code: str) -> str:
    root = str(base or "").rstrip("/")
    if not root:
        return f"?pair={code}"
    return f"{root}/?pair={code}"


@router.get("/pair/status")
def pair_status(request: Request) -> Dict[str, Any]:
    localhost = request_is_pairing_exempt(request)
    paired = request_is_paired(request)
    return {
        "localhost": localhost,
        "paired": paired,
        "pairing_required": not localhost and not paired,
        "tls": tls_material_present(),
        "https_required": lan_https_required(),
    }


@router.post("/pair/claim")
def pair_claim(body: ClaimBody, request: Request):
    if (
        lan_https_required()
        and not request_is_tls(request)
        and not request_is_pairing_exempt(request)
    ):
        raise HTTPException(status_code=403, detail="HTTPS required")
    peer = str(getattr(getattr(request, "client", None), "host", "") or "")
    if claim_is_throttled(peer):
        raise HTTPException(status_code=429, detail="Too many pairing attempts")
    result = claim_code(body.code)
    if not result:
        record_claim_failure(peer)
        raise HTTPException(status_code=403, detail="Invalid or expired pairing code")
    record_claim_success(peer)
    response = JSONResponse(result)
    response.set_cookie(
        key=_PAIR_COOKIE,
        value=result["device_token"],
        max_age=DEVICE_TTL_SEC,
        httponly=True,
        samesite="lax",
        path="/",
        secure=request_is_tls(request),
    )
    return response


@router.post("/pair/code")
def pair_mint_code(request: Request, body: PairCodeBody | None = None):
    require_localhost(request)
    minted = mint_claim_code()
    page_port = int(body.page_port) if body and body.page_port else None
    lan = lan_access_payload(page_port=page_port)
    claim_url = _claim_url(str(lan.get("primary_url") or ""), minted["code"])
    return {
        **minted,
        "claim_url": claim_url,
        "qr_data_uri": qr_svg_data_uri(claim_url) if claim_url else "",
        "listening": lan.get("listening"),
        "primary_url": lan.get("primary_url"),
        "tls": bool(lan.get("tls")),
        "tls_port": lan.get("tls_port"),
    }


@router.get("/pair/ca.crt")
def pair_ca_crt():
    pem = read_ca_pem()
    if not pem:
        raise HTTPException(status_code=404, detail="TLS is off")
    return Response(
        content=pem,
        media_type="application/x-x509-ca-cert",
        headers={"Content-Disposition": "attachment; filename=elephantavern-ca.crt"},
    )


@router.get("/pair/ca.mobileconfig")
def pair_ca_ios():
    raw = ca_mobileconfig()
    if not raw:
        raise HTTPException(status_code=404, detail="TLS is off")
    return Response(
        content=raw,
        media_type="application/x-apple-aspen-config",
        headers={"Content-Disposition": "attachment; filename=elephantavern.mobileconfig"},
    )


@router.get("/pair/devices")
def pair_devices(request: Request):
    require_localhost(request)
    return {"devices": list_devices()}


@router.delete("/pair/devices/{device_id}")
def pair_revoke(device_id: str, request: Request):
    require_localhost(request)
    if not revoke_device(device_id):
        raise HTTPException(status_code=404, detail="Unknown device")
    return {"status": "revoked", "id": device_id}


@router.post("/pair/rotate")
def pair_rotate(request: Request):
    require_localhost(request)
    n = rotate_all()
    return {"status": "rotated", "revoked": n}
