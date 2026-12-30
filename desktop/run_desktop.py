"""
Desktop launcher for ElephantTavern.

Starts uvicorn (HTTP on 127.0.0.1:8000 for this computer's browser, plus
HTTPS on 0.0.0.0:8443 so a phone on the same Wi-Fi can pair without sending
the claim in the clear).
Used unpackaged for smoke tests and as the PyInstaller entry.

Frozen Windows builds are windowed (no console). Logs go to
``%APPDATA%/ElephantTavern/logs/desktop.log``.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path


def _repo_root() -> Path:
    # desktop/run_desktop.py -> repo root
    return Path(__file__).resolve().parent.parent


def _prepare_sys_path() -> None:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        root = str(Path(sys._MEIPASS))
    else:
        root = str(_repo_root())
    if root not in sys.path:
        sys.path.insert(0, root)


def _setup_desktop_logging(data: Path) -> Path | None:
    """Tee stdout/stderr to a log file when frozen (no console window)."""
    if not getattr(sys, "frozen", False):
        return None
    log_dir = data / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "desktop.log"

    class _Tee:
        def __init__(self, *streams):
            self._streams = streams

        def write(self, data: str) -> int:
            for s in self._streams:
                try:
                    s.write(data)
                    s.flush()
                except Exception:
                    pass
            return len(data)

        def flush(self) -> None:
            for s in self._streams:
                try:
                    s.flush()
                except Exception:
                    pass

        def isatty(self) -> bool:
            # Windowed builds are not a TTY; disable ANSI color formatters.
            return False

        def fileno(self) -> int:
            for s in self._streams:
                try:
                    return s.fileno()
                except Exception:
                    continue
            raise OSError("tee has no fileno")

        @property
        def encoding(self) -> str:
            for s in self._streams:
                enc = getattr(s, "encoding", None)
                if enc:
                    return enc
            return "utf-8"

        @property
        def errors(self) -> str:
            for s in self._streams:
                err = getattr(s, "errors", None)
                if err:
                    return err
            return "replace"

        def writable(self) -> bool:
            return True

        def readable(self) -> bool:
            return False

        def seekable(self) -> bool:
            return False

    log_fp = open(log_path, "a", encoding="utf-8", buffering=1)
    log_fp.write(f"\n----- launch {time.strftime('%Y-%m-%d %H:%M:%S')} -----\n")
    sys.stdout = _Tee(sys.stdout, log_fp)
    sys.stderr = _Tee(sys.stderr, log_fp)
    return log_path


def main(argv: list[str] | None = None) -> int:
    _prepare_sys_path()
    try:
        from engine.stdio_utf8 import force_utf8_stdio

        force_utf8_stdio()
    except Exception:
        pass

    parser = argparse.ArgumentParser(description="ElephantTavern desktop launcher")
    parser.add_argument(
        "--host",
        default="0.0.0.0",
        help="HTTPS bind for phones. Default 0.0.0.0 (all interfaces). "
        "HTTP always stays on 127.0.0.1. Use 127.0.0.1 to disable phone access.",
    )
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--tls-port",
        type=int,
        default=8443,
        help="HTTPS port for phones (0 disables). The PC browser stays on HTTP loopback.",
    )
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument(
        "--data-dir",
        default="",
        help="Override writable data directory (sets ELEPHANTTAVERN_DATA_DIR)",
    )
    args = parser.parse_args(argv)

    if args.data_dir.strip():
        os.environ["ELEPHANTTAVERN_DATA_DIR"] = str(
            Path(args.data_dir).expanduser().resolve()
        )

    # Two copies would write to the same saves, so a second start only shows the first one.
    from engine.already_open import pick_port

    wanted = args.port
    args.port, running = pick_port(wanted)
    if running:
        print(f"[desktop] ElephantTavern is already running at http://127.0.0.1:{args.port}")
        if not args.no_browser:
            webbrowser.open(f"http://127.0.0.1:{args.port}")
        return 0

    # Create AppData / Application Support before engine imports that mkdir saves/.
    from engine.paths import ensure_data_layout, frontend_dist_dir

    data = ensure_data_layout()
    log_path = _setup_desktop_logging(data)

    dist = frontend_dist_dir()
    if not (dist / "index.html").is_file():
        print(
            f"WARNING: UI build not found at {dist}\n"
            "  Source play ships frontend/dist. Restore that folder, or run:\n"
            "  python scripts/start.py --rebuild-ui\n"
            "  API will still start; open the Vite dev UI separately if needed."
        )
    else:
        print(f"[desktop] Serving UI from {dist}")
    if args.port != wanted:
        print(f"[desktop] Another program uses port {wanted}. Using {args.port} instead.")
    print(f"[desktop] Data directory: {data}")
    if log_path:
        print(f"[desktop] Log file: {log_path}")

    if not getattr(sys, "frozen", False):
        from desktop.fetch_embed_model import try_ensure_embed_model

        try_ensure_embed_model()

    from engine.keys import load_keys

    load_keys()

    os.environ["ELEPHANTTAVERN_DESKTOP"] = "1"
    os.environ["ELEPHANTTAVERN_LISTEN_HOST"] = str(args.host)
    os.environ["ELEPHANTTAVERN_LISTEN_PORT"] = str(args.port)
    os.environ["ELEPHANTTAVERN_LISTEN_TLS_PORT"] = str(args.tls_port)

    from api.app import create_app
    from engine.lan_tls import ensure_tls_material, server_paths

    app = create_app()
    browser_url = f"http://127.0.0.1:{args.port}"
    http_host = "127.0.0.1"
    https_host = str(args.host)
    tls_files = None
    phone_ok = args.tls_port > 0 and https_host not in ("127.0.0.1", "localhost", "::1")
    if phone_ok:
        try:
            ensure_tls_material()
            tls_files = server_paths()
        except Exception as ex:
            print(f"[desktop] HTTPS for phones skipped: {ex}")
            tls_files = None

    def _open_browser() -> None:
        import urllib.request

        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(browser_url + "/api/health", timeout=1) as resp:
                    if 200 <= getattr(resp, "status", 200) < 500:
                        break
            except Exception:
                time.sleep(0.25)
        try:
            webbrowser.open(browser_url)
        except Exception as ex:
            print(f"[desktop] Could not open browser: {ex}")
            print(f"[desktop] Open {browser_url} manually.")

    if not args.no_browser:
        threading.Thread(target=_open_browser, daemon=True).start()

    print(f"[desktop] HTTP (this computer): {http_host}:{args.port}")
    print(f"[desktop] This computer: {browser_url}")
    try:
        from engine.lan_access import lan_ipv4_addresses

        if tls_files:
            print(f"[desktop] HTTPS phones: {https_host}:{args.tls_port}")
            for ip in lan_ipv4_addresses():
                print(f"[desktop] Phone (same Wi-Fi): https://{ip}:{args.tls_port}")
        elif phone_ok:
            print("[desktop] Phone access off: HTTPS certs were not created.")
        else:
            print("[desktop] Phone access off: HTTP is loopback-only.")
    except Exception:
        pass
    watch_browser = not args.no_browser
    if watch_browser:
        print("[desktop] Closing the last browser page quits the engine.")
        print("[desktop] A refresh, another tab, or a phone that still has the page open keeps it running.")
    elif getattr(sys, "frozen", False):
        print("[desktop] Started without a browser. Stop ElephantTavern.exe in Task Manager when finished.")
    else:
        print("[desktop] Press Ctrl+C to stop.")
    _run_uvicorn(
        app,
        http_host=http_host,
        https_host=https_host,
        port=args.port,
        tls_port=args.tls_port,
        tls_files=tls_files,
        watch_browser=watch_browser,
    )
    return 0


def _run_uvicorn(
    app,
    *,
    http_host: str,
    https_host: str,
    port: int,
    tls_port: int,
    tls_files,
    watch_browser: bool = False,
) -> None:
    import asyncio

    import uvicorn

    http = uvicorn.Server(
        uvicorn.Config(app, host=http_host, port=port, log_level="info", lifespan="on")
    )
    servers = [http]
    if tls_files and tls_port > 0:
        cert, key = tls_files
        https = uvicorn.Server(
            uvicorn.Config(
                app,
                host=https_host,
                port=tls_port,
                log_level="info",
                ssl_certfile=str(cert),
                ssl_keyfile=str(key),
                lifespan="off",
            )
        )
        https.install_signal_handlers = lambda: None
        servers.append(https)

    async def _serve() -> None:
        if watch_browser:
            from api.desktop_presence import start_watch

            def _stop_servers() -> None:
                for server in servers:
                    server.should_exit = True

            start_watch(_stop_servers)
        await asyncio.gather(*(server.serve() for server in servers))

    asyncio.run(_serve())


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        # Windowed builds: keep a message box so users aren't left with a silent fail.
        if getattr(sys, "frozen", False) and sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.user32.MessageBoxW(
                    0,
                    "ElephantTavern failed to start.\n\n"
                    "See %APPDATA%\\ElephantTavern\\logs\\desktop.log",
                    "ElephantTavern",
                    0x10,
                )
            except Exception:
                pass
        raise SystemExit(1)
