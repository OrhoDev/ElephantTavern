"""LAN HTTPS for phone pairing: a local CA plus a server cert with IP SANs.

Public CAs will not issue for RFC1918 addresses, so the phone still has to
trust this computer once. HTTP on loopback stays the PC browser origin.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from engine.paths import data_root

_CA_DAYS = 3650
_SERVER_DAYS = 90
_RENEW_WITHIN_DAYS = 14
_DEFAULT_TLS_PORT = 8443


def tls_listen_port() -> int:
    raw = (os.environ.get("ELEPHANTTAVERN_LISTEN_TLS_PORT") or "").strip()
    if raw.isdigit():
        return int(raw)
    return _DEFAULT_TLS_PORT


def tls_dir() -> Path:
    return data_root() / "tls"


def ca_cert_path() -> Path:
    return tls_dir() / "ca.pem"


def ca_key_path() -> Path:
    return tls_dir() / "ca-key.pem"


def server_cert_path() -> Path:
    return tls_dir() / "server.pem"


def server_key_path() -> Path:
    return tls_dir() / "server-key.pem"


def _sans_path() -> Path:
    return tls_dir() / "server.sans.json"


def tls_material_present() -> bool:
    return (
        ca_cert_path().is_file()
        and server_cert_path().is_file()
        and server_key_path().is_file()
    )


def _write_secret(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    from engine.secret_files import restrict_secret_file

    restrict_secret_file(path)


def _write_public(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _load_crypto():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    return x509, hashes, serialization, rsa, ExtendedKeyUsageOID, NameOID


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _new_key(rsa: Any):
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _pem_key(serialization: Any, key: Any) -> bytes:
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    )


def _pem_cert(serialization: Any, cert: Any) -> bytes:
    return cert.public_bytes(serialization.Encoding.PEM)


def _issuer_name(x509: Any, NameOID: Any, common: str):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common)])


def _san_values(lan_ips: Sequence[str]) -> List[str]:
    out: List[str] = ["DNS:localhost", "IP:127.0.0.1", "IP:::1"]
    seen = {"localhost", "127.0.0.1", "::1"}
    for ip in lan_ips:
        ip = str(ip or "").strip()
        if not ip or ip in seen:
            continue
        seen.add(ip)
        out.append(f"IP:{ip}")
    return out


def _san_extension(x509: Any, lan_ips: Sequence[str]):
    import ipaddress

    names: List[Any] = [
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
        x509.IPAddress(ipaddress.ip_address("::1")),
    ]
    seen = {"localhost", "127.0.0.1", "::1"}
    for ip in lan_ips:
        ip = str(ip or "").strip()
        if not ip or ip in seen:
            continue
        seen.add(ip)
        try:
            names.append(x509.IPAddress(ipaddress.ip_address(ip)))
        except ValueError:
            continue
    return x509.SubjectAlternativeName(names)


def _cert_needs_renewal(x509: Any, cert_path: Path, wanted: Sequence[str]) -> bool:
    if not cert_path.is_file():
        return True
    try:
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    except Exception:
        return True
    now = _utc_now()
    expiry = cert.not_valid_after_utc
    if expiry <= now + timedelta(days=_RENEW_WITHIN_DAYS):
        return True
    stored = []
    if _sans_path().is_file():
        try:
            stored = json.loads(_sans_path().read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            stored = []
    return list(stored) != list(wanted)


def ensure_tls_material(*, lan_ips: Optional[Iterable[str]] = None) -> Optional[Dict[str, Path]]:
    """Create or refresh the local CA and server cert. None if cryptography is missing."""
    try:
        x509, hashes, serialization, rsa, ExtendedKeyUsageOID, NameOID = _load_crypto()
    except ImportError:
        return None

    from engine.lan_access import lan_ipv4_addresses

    ips = [str(ip) for ip in (lan_ips if lan_ips is not None else lan_ipv4_addresses())]
    wanted = _san_values(ips)
    tls_dir().mkdir(parents=True, exist_ok=True)

    if not ca_cert_path().is_file() or not ca_key_path().is_file():
        ca_key = _new_key(rsa)
        now = _utc_now()
        ca_cert = (
            x509.CertificateBuilder()
            .subject_name(_issuer_name(x509, NameOID, "ElephantTavern Phone CA"))
            .issuer_name(_issuer_name(x509, NameOID, "ElephantTavern Phone CA"))
            .public_key(ca_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=_CA_DAYS))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=False,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=True,
                    crl_sign=True,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .sign(ca_key, hashes.SHA256())
        )
        _write_secret(ca_key_path(), _pem_key(serialization, ca_key))
        _write_public(ca_cert_path(), _pem_cert(serialization, ca_cert))

    if _cert_needs_renewal(x509, server_cert_path(), wanted) or not server_key_path().is_file():
        ca_key = serialization.load_pem_private_key(ca_key_path().read_bytes(), password=None)
        ca_cert = x509.load_pem_x509_certificate(ca_cert_path().read_bytes())
        server_key = _new_key(rsa)
        now = _utc_now()
        server_cert = (
            x509.CertificateBuilder()
            .subject_name(_issuer_name(x509, NameOID, "ElephantTavern"))
            .issuer_name(ca_cert.subject)
            .public_key(server_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=_SERVER_DAYS))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(_san_extension(x509, ips), critical=False)
            .add_extension(
                x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
                critical=False,
            )
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=True,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=False,
                    crl_sign=False,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .sign(ca_key, hashes.SHA256())
        )
        _write_secret(server_key_path(), _pem_key(serialization, server_key))
        _write_public(server_cert_path(), _pem_cert(serialization, server_cert))
        _sans_path().write_text(json.dumps(wanted), encoding="utf-8")

    return {
        "ca_cert": ca_cert_path(),
        "ca_key": ca_key_path(),
        "server_cert": server_cert_path(),
        "server_key": server_key_path(),
    }


def read_ca_pem() -> str:
    path = ca_cert_path()
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def ca_mobileconfig() -> bytes:
    """iOS configuration profile that installs the local CA."""
    pem = read_ca_pem()
    if not pem:
        return b""
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
    except ImportError:
        return b""
    cert = x509.load_pem_x509_certificate(pem.encode("utf-8"))
    der = cert.public_bytes(serialization.Encoding.DER)
    import base64

    b64 = base64.encodebytes(der).decode("ascii").replace("\n", "").strip()
    fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    inner = str(uuid.uuid5(uuid.NAMESPACE_URL, f"elephantavern-ca-cert-{fingerprint}"))
    outer = str(uuid.uuid5(uuid.NAMESPACE_URL, f"elephantavern-ca-profile-{fingerprint}"))
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>PayloadContent</key>
    <array>
        <dict>
            <key>PayloadCertificateFileName</key>
            <string>ElephantTavern-CA.cer</string>
            <key>PayloadContent</key>
            <data>{b64}</data>
            <key>PayloadDescription</key>
            <string>Trust ElephantTavern on this Wi-Fi</string>
            <key>PayloadDisplayName</key>
            <string>ElephantTavern</string>
            <key>PayloadIdentifier</key>
            <string>app.elephantavern.phone-ca</string>
            <key>PayloadType</key>
            <string>com.apple.security.root</string>
            <key>PayloadUUID</key>
            <string>{inner}</string>
            <key>PayloadVersion</key>
            <integer>1</integer>
        </dict>
    </array>
    <key>PayloadDisplayName</key>
    <string>ElephantTavern</string>
    <key>PayloadIdentifier</key>
    <string>app.elephantavern.phone</string>
    <key>PayloadRemovalDisallowed</key>
    <false/>
    <key>PayloadType</key>
    <string>Configuration</string>
    <key>PayloadUUID</key>
    <string>{outer}</string>
    <key>PayloadVersion</key>
    <integer>1</integer>
</dict>
</plist>
"""
    return xml.encode("utf-8")


def server_paths() -> Optional[Tuple[Path, Path]]:
    if not tls_material_present():
        return None
    return server_cert_path(), server_key_path()
