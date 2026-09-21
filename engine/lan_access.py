"""LAN addresses for in-app phone access (same engine, keys stay on this machine)."""

from __future__ import annotations

import ipaddress
import os
import socket
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List
from urllib.parse import quote


def listen_host() -> str:
    return (os.environ.get("ELEPHANTTAVERN_LISTEN_HOST") or "127.0.0.1").strip() or "127.0.0.1"


def listen_port() -> int:
    raw = (os.environ.get("ELEPHANTTAVERN_LISTEN_PORT") or "").strip()
    if raw.isdigit():
        return int(raw)
    return 8000


def listen_all_interfaces() -> bool:
    host = listen_host().lower()
    return host in ("0.0.0.0", "::", "*")


def is_private_lan_ipv4(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if addr.version != 4:
        return False
    if addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_unspecified:
        return False
    return bool(addr.is_private)


def lan_ipv4_addresses() -> List[str]:
    """Private IPv4 addresses on this machine, primary interface first."""
    found: List[str] = []

    def _add(ip: str) -> None:
        ip = str(ip or "").strip()
        if is_private_lan_ipv4(ip) and ip not in found:
            found.append(ip)

    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("8.8.8.8", 80))
            _add(probe.getsockname()[0])
        finally:
            probe.close()
    except OSError:
        pass

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            _add(info[4][0])
    except OSError:
        pass

    return found


def port_open_on(host: str, port: int, timeout: float = 0.35) -> bool:
    """True when something is accepting connections on this interface.

    Catches the common failure where the dev server or engine is still bound to
    loopback only, so the advertised LAN URL can never load on a phone.
    """
    if not host or not port:
        return False
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def qr_svg_data_uri(text: str) -> str:
    """SVG QR as a data URI. Empty if qrcode is unavailable or text is empty.

    Uses the spec's 4-module quiet zone and one merged path: a smaller quiet zone
    or per-module rects snapped at a fractional scale make phone cameras fail.
    """
    payload = str(text or "").strip()
    if not payload:
        return ""
    try:
        import qrcode
    except ImportError:
        return ""
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    qr.add_data(payload)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    if not matrix:
        return ""
    n = len(matrix)
    segments: List[str] = []
    for y, row in enumerate(matrix):
        run_start = None
        for x in range(n + 1):
            on = x < n and bool(row[x])
            if on and run_start is None:
                run_start = x
            elif not on and run_start is not None:
                segments.append(f"M{run_start} {y}h{x - run_start}v1h-{x - run_start}z")
                run_start = None
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}">'
        f'<rect width="{n}" height="{n}" fill="#fff"/>'
        f'<path d="{"".join(segments)}" fill="#111"/>'
        "</svg>"
    )
    return "data:image/svg+xml;charset=utf-8," + quote(svg, safe="")


def _phone_uses_tls(page_port: int, engine_port: int) -> bool:
    """HTTPS is the engine's TLS port, not Vite's LAN page."""
    from engine.lan_tls import tls_listen_port, tls_material_present

    if not listen_all_interfaces():
        return False
    tls_port = tls_listen_port()
    if tls_port <= 0:
        return False
    if page_port not in (engine_port, tls_port):
        return False
    return tls_material_present()


def lan_access_payload(*, page_port: int | None = None) -> Dict[str, Any]:
    """JSON for Settings → Phone. Frontend supplies the page port (Vite vs desktop).

    Each candidate address is probed on the advertised port from this machine. That
    proves a listener exists; it cannot see Windows Firewall or phone routing.
    Desktop pairing prefers HTTPS (local CA on the TLS port). Vite keeps HTTP.
    """
    from engine.lan_tls import tls_listen_port

    ips = lan_ipv4_addresses()[:6]
    engine_port = listen_port()
    ui_port = int(page_port) if page_port and int(page_port) > 0 else engine_port
    use_tls = _phone_uses_tls(ui_port, engine_port)
    tls_port = tls_listen_port()
    advertise_port = tls_port if use_tls else ui_port
    scheme = "https" if use_tls else "http"
    reachable: List[str] = []
    if ips:
        with ThreadPoolExecutor(max_workers=min(6, len(ips))) as pool:
            futures = {pool.submit(port_open_on, ip, advertise_port): ip for ip in ips}
            for fut in as_completed(futures):
                ip = futures[fut]
                try:
                    if fut.result():
                        reachable.append(ip)
                except Exception:
                    pass
        reachable = [ip for ip in ips if ip in reachable]
    ordered = reachable + [ip for ip in ips if ip not in reachable]
    urls = [f"{scheme}://{ip}:{advertise_port}" for ip in ordered]
    primary = urls[0] if urls else ""
    return {
        "listen_host": listen_host(),
        "listen_all": listen_all_interfaces(),
        "engine_port": engine_port,
        "page_port": ui_port,
        "tls": use_tls,
        "tls_port": tls_port,
        "scheme": scheme,
        "desktop": (os.environ.get("ELEPHANTTAVERN_DESKTOP") or "").strip().lower()
        in ("1", "true", "yes"),
        "addresses": ordered,
        "urls": urls,
        "primary_url": primary,
        "listening": bool(reachable),
        "reachable": bool(reachable),
        "qr_data_uri": qr_svg_data_uri(primary) if primary else "",
    }
