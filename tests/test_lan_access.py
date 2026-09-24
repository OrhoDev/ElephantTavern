"""LAN phone-access helpers."""

import re
from urllib.parse import unquote

import pytest

from engine.lan_access import is_private_lan_ipv4, lan_access_payload, qr_svg_data_uri


@pytest.fixture(autouse=True)
def _isolated_lan_data(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))


def test_private_lan_ipv4_accepts_rfc1918():
    assert is_private_lan_ipv4("192.168.1.20")
    assert is_private_lan_ipv4("10.0.0.5")
    assert is_private_lan_ipv4("172.16.0.2")
    assert is_private_lan_ipv4("172.31.255.1")


def test_private_lan_ipv4_rejects_loopback_and_public():
    assert not is_private_lan_ipv4("127.0.0.1")
    assert not is_private_lan_ipv4("0.0.0.0")
    assert not is_private_lan_ipv4("8.8.8.8")
    assert not is_private_lan_ipv4("169.254.1.1")
    assert not is_private_lan_ipv4("not-an-ip")


def test_lan_payload_uses_page_port(monkeypatch):
    monkeypatch.setenv("ELEPHANTTAVERN_LISTEN_HOST", "0.0.0.0")
    monkeypatch.setenv("ELEPHANTTAVERN_LISTEN_PORT", "8000")
    monkeypatch.setattr("engine.lan_access.lan_ipv4_addresses", lambda: ["192.168.1.40"])
    monkeypatch.setattr("engine.lan_access.port_open_on", lambda *a, **k: True)
    payload = lan_access_payload(page_port=5173)
    assert payload["listen_all"] is True
    assert payload["page_port"] == 5173
    assert payload["urls"] == ["http://192.168.1.40:5173"]
    assert payload["primary_url"] == "http://192.168.1.40:5173"
    assert payload["scheme"] == "http"
    assert payload["tls"] is False
    assert payload["listening"] is True
    assert payload["reachable"] is True
    assert payload["qr_data_uri"].startswith("data:image/svg+xml")


def test_lan_payload_prefers_reachable_address(monkeypatch):
    monkeypatch.setenv("ELEPHANTTAVERN_LISTEN_PORT", "8000")
    monkeypatch.setattr(
        "engine.lan_access.lan_ipv4_addresses", lambda: ["172.28.32.1", "192.168.0.28"]
    )
    monkeypatch.setattr(
        "engine.lan_access.port_open_on", lambda host, port, **k: host == "192.168.0.28"
    )
    payload = lan_access_payload(page_port=5173)
    assert payload["primary_url"] == "http://192.168.0.28:5173"
    assert payload["urls"][1] == "http://172.28.32.1:5173"
    assert payload["listening"] is True
    assert payload["reachable"] is True


def test_lan_payload_flags_unreachable_port(monkeypatch):
    monkeypatch.setattr("engine.lan_access.lan_ipv4_addresses", lambda: ["192.168.1.40"])
    monkeypatch.setattr("engine.lan_access.port_open_on", lambda *a, **k: False)
    payload = lan_access_payload(page_port=5173)
    assert payload["listening"] is False
    assert payload["reachable"] is False
    assert payload["primary_url"] == "http://192.168.1.40:5173"


def test_qr_svg_data_uri_roundtrip():
    uri = qr_svg_data_uri("http://192.168.1.40:8000")
    assert uri.startswith("data:image/svg+xml")
    assert "svg" in uri


def test_qr_svg_keeps_four_module_quiet_zone():
    """Scanners need the spec quiet zone; a tighter border breaks phone cameras."""
    svg = unquote(qr_svg_data_uri("http://192.168.1.40:5173").split(",", 1)[1])
    size = int(re.search(r'viewBox="0 0 (\d+) \d+"', svg).group(1))
    coords = [
        (int(x), int(y)) for x, y in re.findall(r"M(\d+) (\d+)h", svg)
    ]
    assert coords
    assert min(x for x, _ in coords) >= 4
    assert min(y for _, y in coords) >= 4
    assert max(y for _, y in coords) <= size - 5


def test_lan_payload_uses_https_when_engine_tls_is_ready(tmp_path, monkeypatch):
    pytest.importorskip("cryptography")
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ELEPHANTTAVERN_LISTEN_HOST", "0.0.0.0")
    monkeypatch.setenv("ELEPHANTTAVERN_LISTEN_PORT", "8000")
    monkeypatch.setenv("ELEPHANTTAVERN_LISTEN_TLS_PORT", "8443")
    from engine.lan_tls import ensure_tls_material

    ensure_tls_material(lan_ips=["192.168.1.40"])
    monkeypatch.setattr("engine.lan_access.lan_ipv4_addresses", lambda: ["192.168.1.40"])
    monkeypatch.setattr("engine.lan_access.port_open_on", lambda *a, **k: True)
    payload = lan_access_payload(page_port=8000)
    assert payload["tls"] is True
    assert payload["scheme"] == "https"
    assert payload["primary_url"] == "https://192.168.1.40:8443"
    vite = lan_access_payload(page_port=5173)
    assert vite["tls"] is True
    assert vite["scheme"] == "https"
    assert vite["primary_url"] == "https://192.168.1.40:8443"
