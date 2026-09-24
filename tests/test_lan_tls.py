"""Local CA + server cert for LAN HTTPS."""

import pytest

pytest.importorskip("cryptography")

from cryptography import x509

from engine.lan_tls import (
    ca_mobileconfig,
    ensure_tls_material,
    read_ca_pem,
    tls_material_present,
)


def test_ensure_tls_material_writes_ca_and_server(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    paths = ensure_tls_material(lan_ips=["192.168.1.40"])
    assert paths is not None
    assert tls_material_present()
    pem = read_ca_pem()
    assert "BEGIN CERTIFICATE" in pem
    server = x509.load_pem_x509_certificate(paths["server_cert"].read_bytes())
    sans = server.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    ips = {str(n) for n in sans.get_values_for_type(x509.IPAddress)}
    assert "192.168.1.40" in ips
    assert "127.0.0.1" in ips
    names = set(sans.get_values_for_type(x509.DNSName))
    assert "localhost" in names


def test_ensure_tls_material_is_stable_for_same_sans(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    first = ensure_tls_material(lan_ips=["10.0.0.8"])
    first_bytes = first["server_cert"].read_bytes()
    second = ensure_tls_material(lan_ips=["10.0.0.8"])
    assert second["server_cert"].read_bytes() == first_bytes


def test_ensure_tls_material_refreshes_when_lan_ip_changes(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    first = ensure_tls_material(lan_ips=["10.0.0.8"])
    first_bytes = first["server_cert"].read_bytes()
    second = ensure_tls_material(lan_ips=["10.0.0.9"])
    assert second["server_cert"].read_bytes() != first_bytes


def test_ca_mobileconfig_is_an_apple_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    ensure_tls_material(lan_ips=["192.168.0.20"])
    raw = ca_mobileconfig()
    assert raw.startswith(b"<?xml")
    assert b"com.apple.security.root" in raw
    assert b"ElephantTavern" in raw
