"""One click instead of a copied key: the code only works for the attempt this app started."""

import base64
import hashlib
from urllib.parse import parse_qs, urlsplit

import pytest

from engine import openrouter_connect as connect


def _query(url):
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def test_the_page_carries_a_challenge_and_never_the_secret():
    url = connect.start(8123)
    query = _query(url)
    assert url.startswith("https://openrouter.ai/auth?")
    assert query["callback_url"] == "http://localhost:8123/api/connect/openrouter/back"
    verifier = connect._waiting["verifier"]
    assert verifier not in url
    assert query["code_challenge"] == base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert connect.status()["state"] == "waiting"


def test_a_code_works_once_and_only_with_our_state():
    state = _query(connect.start(8000))["state"]
    sent = []
    for bad in ("", "other", "é"):
        with pytest.raises(connect.ConnectError):
            connect.finish("code", bad, exchange=lambda c, v: sent.append(c))
    assert not sent, "a page from elsewhere spends nothing"
    assert connect.finish("code", state, exchange=lambda c, v: "sk-or-new") == "sk-or-new"
    with pytest.raises(connect.ConnectError):
        connect.finish("code", state, exchange=lambda c, v: "again")


def test_too_late(monkeypatch):
    state = _query(connect.start(8000))["state"]
    connect._waiting["until"] = 0
    assert connect.status() == {"state": "error", "error": "That took too long. Start again."}
    with pytest.raises(connect.ConnectError):
        connect.finish("code", state, exchange=lambda c, v: "late")


def test_the_way_back_saves_the_key(monkeypatch):
    from fastapi.testclient import TestClient

    import engine.keys
    import engine.model_config
    from api.app import create_app

    saved = {}
    monkeypatch.setattr(engine.keys, "set_key", lambda name, value: saved.update({name: value}))
    monkeypatch.setattr(engine.model_config, "apply_ready_routing_preset", lambda prefer=None: saved.update(prefer=prefer))
    monkeypatch.setattr(connect, "_exchange", lambda code, verifier: "sk-or-new")
    monkeypatch.setattr(connect.finish, "__kwdefaults__", {"exchange": lambda code, verifier: "sk-or-new"})
    client = TestClient(create_app(), client=("127.0.0.1", 5000), base_url="http://127.0.0.1:8000")
    state = _query(client.post("/api/connect/openrouter").json()["url"])["state"]
    assert client.get("/api/connect/openrouter/back", params={"code": "x", "state": "wrong"}).status_code == 400
    assert not saved
    page = client.get("/api/connect/openrouter/back", params={"code": "x", "state": state})
    assert page.status_code == 200 and "sk-or-new" not in page.text
    assert saved == {"OPENROUTER_API_KEY": "sk-or-new", "prefer": "openrouter"}
    assert client.get("/api/connect/openrouter").json()["state"] == "done"
    away = TestClient(create_app(), client=("192.168.1.9", 5000), base_url="http://192.168.1.5:8443")
    assert away.post("/api/connect/openrouter").status_code in (401, 403)
