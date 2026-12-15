"""Localhost-only mutations must not treat a Vite-proxied phone as loopback."""

import pytest
from fastapi.testclient import TestClient

import api as api_mod
from api.localhost_guard import request_is_localhost


@pytest.fixture(autouse=True)
def _isolated_data(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))


def _client(peer="127.0.0.1"):
    return TestClient(api_mod.app, client=(peer, 54321))


def test_loopback_without_forwarded_headers_is_local():
    r = _client().get("/api/keys")
    assert r.status_code == 200


def test_vite_proxied_lan_cannot_read_keys():
    r = _client().get("/api/keys", headers={"x-forwarded-for": "192.168.0.50"})
    assert r.status_code == 403
    assert r.json()["detail"] in ("Localhost only", "Pairing required")


def test_lan_peer_cannot_spoof_forwarded_for():
    r = _client("192.168.0.50").get(
        "/api/keys",
        headers={"x-forwarded-for": "127.0.0.1"},
    )
    assert r.status_code == 403


def test_lan_peer_cannot_change_models():
    r = _client("10.0.0.8").post("/api/settings/models/apply-free-tier")
    assert r.status_code == 403


def test_data_folder_stays_on_this_computer(monkeypatch, tmp_path):
    opened = {}

    def _fake_open(folder):
        opened["folder"] = folder
        return True

    monkeypatch.setattr("api.routers.settings._open_data_folder", _fake_open)
    local = _client()
    listed = local.get("/api/settings/data-folder")
    assert listed.status_code == 200
    assert listed.json()["path"] == str(tmp_path.resolve())
    opened_resp = local.post("/api/settings/data-folder/open")
    assert opened_resp.status_code == 200
    assert opened_resp.json()["opened"] is True
    assert opened["folder"] == tmp_path.resolve()
    assert _client("10.0.0.8").post("/api/settings/data-folder/open").status_code == 403


def test_lan_peer_cannot_apply_ready_or_scan_st():
    r = _client("10.0.0.8").post("/api/settings/models/apply-ready", json={"prefer": "openrouter"})
    assert r.status_code == 403
    r2 = _client("10.0.0.8").post("/api/import/st-scan", json={"path": "C:/SillyTavern/data"})
    assert r2.status_code == 403


def test_lan_peer_cannot_toggle_local_routing_mode():
    r = _client("10.0.0.8").post(
        "/api/settings/models/routing-mode",
        json={"mode": "local"},
    )
    assert r.status_code == 403


def test_lan_peer_cannot_install_groq_override():
    r = _client("192.168.1.20").post(
        "/api/session_ui_prefs",
        json={"groq_api_key": "gsk_should_not_stick"},
    )
    assert r.status_code == 403


def test_phone_inference_requires_pairing_or_localhost():
    r = _client("192.168.1.20").post(
        "/api/session_ui_prefs",
        json={"inference": {"stream_narration": False}},
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "Pairing required"


def test_request_is_localhost_helper_matches_xff():
    class _Client:
        host = "127.0.0.1"

    class _Req:
        client = _Client()
        headers = {"x-forwarded-for": "172.16.0.9"}

    assert request_is_localhost(_Req()) is False
