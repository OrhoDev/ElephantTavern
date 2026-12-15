"""LAN pairing gate: unpaired Wi-Fi clients cannot use the API."""

import pytest
from fastapi.testclient import TestClient

import api as api_mod


@pytest.fixture(autouse=True)
def _isolated_pair_data(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))


def _lan():
    return TestClient(api_mod.app, client=("192.168.1.20", 54321))


def _pc():
    return TestClient(api_mod.app, client=("127.0.0.1", 54321))


def test_unpaired_lan_cannot_list_sessions():
    r = _lan().get("/api/sessions")
    assert r.status_code == 403
    assert r.json()["detail"] == "Pairing required"


def test_unpaired_lan_cannot_read_studio():
    r = _lan().get("/api/studio/characters")
    assert r.status_code == 403


def test_ping_pair_status_and_health_are_public_on_lan():
    r = _lan().get("/api/ping")
    assert r.status_code == 200
    s = _lan().get("/api/pair/status")
    assert s.status_code == 200
    body = s.json()
    assert body["localhost"] is False
    assert body["paired"] is False
    assert body["pairing_required"] is True
    assert body["https_required"] is False
    assert "tls" in body
    health = _lan().get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"ok": True}
    assert "backends" not in health.json()
    ca = _lan().get("/api/pair/ca.crt")
    assert ca.status_code == 404


def test_lan_cannot_read_lan_payload():
    r = _lan().get("/api/lan?port=5173")
    assert r.status_code == 403


def test_claim_then_sessions_then_revoke(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    pc = _pc()
    lan = _lan()
    minted = pc.post("/api/pair/code", json={"page_port": 5173})
    assert minted.status_code == 200
    code = minted.json()["code"]
    assert minted.json()["claim_url"].endswith(f"?pair={code}")

    claimed = lan.post("/api/pair/claim", json={"code": code})
    assert claimed.status_code == 200
    token = claimed.json()["device_token"]
    device_id = claimed.json()["device_id"]
    assert claimed.json()["ttl_sec"] == 14 * 24 * 60 * 60
    cookie = (claimed.headers.get("set-cookie") or "").lower()
    assert "et_pair=" in cookie
    assert "httponly" in cookie
    reuse = lan.post("/api/pair/claim", json={"code": code})
    assert reuse.status_code == 403

    headers = {"Authorization": f"Bearer {token}"}
    ok = lan.get("/api/sessions", headers=headers)
    assert ok.status_code == 200

    keys = lan.get("/api/keys", headers=headers)
    assert keys.status_code == 403
    assert keys.json()["detail"] == "Localhost only"

    revoked = pc.delete(f"/api/pair/devices/{device_id}")
    assert revoked.status_code == 200
    after = lan.get("/api/sessions", headers=headers)
    assert after.status_code == 403


def test_expired_code_rejected(monkeypatch, tmp_path):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("engine.pairing.CLAIM_TTL_SEC", -1)
    pc = _pc()
    lan = _lan()
    minted = pc.post("/api/pair/code", json={})
    assert minted.status_code == 200
    r = lan.post("/api/pair/claim", json={"code": minted.json()["code"]})
    assert r.status_code == 403


def test_loopback_skips_pairing():
    r = _pc().get("/api/sessions")
    assert r.status_code == 200


def test_paired_phone_can_save_inference_not_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    pc = _pc()
    lan = _lan()
    code = pc.post("/api/pair/code", json={}).json()["code"]
    token = lan.post("/api/pair/claim", json={"code": code}).json()["device_token"]
    headers = {"Authorization": f"Bearer {token}"}
    inf = lan.post(
        "/api/session_ui_prefs",
        headers=headers,
        json={"inference": {"stream_narration": False}},
    )
    assert inf.status_code == 200
    groq = lan.post(
        "/api/session_ui_prefs",
        headers=headers,
        json={"groq_api_key": "gsk_should_not_stick"},
    )
    assert groq.status_code == 403


def test_wrong_code_does_not_burn_claim(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    pc = _pc()
    lan = _lan()
    code = pc.post("/api/pair/code", json={}).json()["code"]
    typo = lan.post("/api/pair/claim", json={"code": "NOTACODE"})
    assert typo.status_code == 403
    claimed = lan.post("/api/pair/claim", json={"code": code})
    assert claimed.status_code == 200
    assert claimed.json()["device_token"]


def test_claim_failures_throttle_per_peer(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("engine.pairing._CLAIM_FAIL_MAX", 3)
    from engine import pairing as pairing_mod

    pairing_mod._fail_buckets.clear()
    lan = _lan()
    for _ in range(3):
        assert lan.post("/api/pair/claim", json={"code": "WRONGCODE"}).status_code == 403
    blocked = lan.post("/api/pair/claim", json={"code": "WRONGCODE"})
    assert blocked.status_code == 429
    pairing_mod._fail_buckets.clear()


def test_rotate_revokes_all_devices(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    pc = _pc()
    lan = _lan()
    code = pc.post("/api/pair/code", json={}).json()["code"]
    token = lan.post("/api/pair/claim", json={"code": code}).json()["device_token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert lan.get("/api/sessions", headers=headers).status_code == 200
    rotated = pc.post("/api/pair/rotate")
    assert rotated.status_code == 200
    assert rotated.json()["revoked"] >= 1
    assert lan.get("/api/sessions", headers=headers).status_code == 403


def test_lan_ca_download_requires_https(tmp_path, monkeypatch):
    pytest.importorskip("cryptography")
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    from engine.lan_tls import ensure_tls_material

    ensure_tls_material(lan_ips=["192.168.1.20"])
    cleartext = _lan().get("/api/pair/ca.crt")
    assert cleartext.status_code == 403
    assert cleartext.json()["detail"] == "HTTPS required"
    tls_lan = TestClient(
        api_mod.app, base_url="https://testserver", client=("192.168.1.20", 54321)
    )
    crt = tls_lan.get("/api/pair/ca.crt")
    assert crt.status_code == 200
    assert "BEGIN CERTIFICATE" in crt.text
    profile = tls_lan.get("/api/pair/ca.mobileconfig")
    assert profile.status_code == 200
    assert b"com.apple.security.root" in profile.content


def test_lan_http_claim_and_play_blocked_when_tls_ready():
    pytest.importorskip("cryptography")
    from engine.lan_tls import ensure_tls_material

    ensure_tls_material(lan_ips=["192.168.1.20"])
    lan = _lan()
    sessions = lan.get("/api/sessions")
    assert sessions.status_code == 403
    assert sessions.json()["detail"] == "HTTPS required"
    status = lan.get("/api/pair/status")
    assert status.status_code == 200
    assert status.json()["https_required"] is True
    pc = _pc()
    code = pc.post("/api/pair/code", json={}).json()["code"]
    blocked = lan.post("/api/pair/claim", json={"code": code})
    assert blocked.status_code == 403
    assert blocked.json()["detail"] == "HTTPS required"
    tls_lan = TestClient(
        api_mod.app, base_url="https://testserver", client=("192.168.1.20", 54321)
    )
    claimed = tls_lan.post("/api/pair/claim", json={"code": code})
    assert claimed.status_code == 200
    cookie = (claimed.headers.get("set-cookie") or "").lower()
    assert "httponly" in cookie
    assert "secure" in cookie
    token = claimed.json()["device_token"]
    ok = tls_lan.get("/api/sessions", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200
    health = tls_lan.get("/api/health", headers={"Authorization": f"Bearer {token}"})
    assert health.status_code == 200
    assert "has_any_backend" in health.json()
    still_http = lan.get("/api/sessions", headers={"Authorization": f"Bearer {token}"})
    assert still_http.status_code == 403
    assert still_http.json()["detail"] == "HTTPS required"


def test_expired_device_token_rejected(monkeypatch):
    monkeypatch.setattr("engine.pairing.DEVICE_TTL_SEC", -1)
    pc = _pc()
    lan = _lan()
    code = pc.post("/api/pair/code", json={}).json()["code"]
    claimed = lan.post("/api/pair/claim", json={"code": code})
    assert claimed.status_code == 200
    token = claimed.json()["device_token"]
    denied = lan.get("/api/sessions", headers={"Authorization": f"Bearer {token}"})
    assert denied.status_code == 403
    assert denied.json()["detail"] == "Pairing required"

