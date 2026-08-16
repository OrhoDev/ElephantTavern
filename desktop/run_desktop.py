"""
Desktop launcher for ElephantTavern.

Starts uvicorn (default 0.0.0.0:8000 so a phone on the same Wi-Fi can open the
app), serves the API + built frontend, and opens the system browser on loopback.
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
    parser = argparse.ArgumentParser(description="ElephantTavern desktop launcher")
    parser.add_argument(
        "--host",
        default="0.0.0.0",
        help="Bind address. Default 0.0.0.0 so a phone on the same Wi-Fi can open the app. "
        "Use 127.0.0.1 to stay on this computer only.",
    )
    parser.add_argument("--port", type=int, default=8000)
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

    _prepare_sys_path()

    # Create AppData / Application Support before engine imports that mkdir saves/.
    from engine.paths import ensure_data_layout, frontend_dist_dir

    data = ensure_data_layout()
    log_path = _setup_desktop_logging(data)

    import engine._module_shims  # noqa: F401

    dist = frontend_dist_dir()
    if not (dist / "index.html").is_file():
        print(
            f"WARNING: UI build not found at {dist}\n"
            "  Run: npm run build --prefix frontend\n"
            "  API will still start; open the Vite dev UI separately if needed."
        )
    else:
        print(f"[desktop] Serving UI from {dist}")
    print(f"[desktop] Data directory: {data}")
    if log_path:
        print(f"[desktop] Log file: {log_path}")

    from engine.keys import load_keys

    load_keys()

    os.environ["ELEPHANTTAVERN_DESKTOP"] = "1"
    os.environ["ELEPHANTTAVERN_LISTEN_HOST"] = str(args.host)
    os.environ["ELEPHANTTAVERN_LISTEN_PORT"] = str(args.port)

    import uvicorn
    from api.app import create_app

    app = create_app()
    browser_url = f"http://127.0.0.1:{args.port}"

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

    print(f"[desktop] ElephantTavern listening on {args.host}:{args.port}")
    print(f"[desktop] This computer: {browser_url}")
    try:
        from engine.lan_access import lan_ipv4_addresses

        for ip in lan_ipv4_addresses():
            print(f"[desktop] Phone (same Wi-Fi): http://{ip}:{args.port}")
    except Exception:
        pass
    if getattr(sys, "frozen", False):
        print("[desktop] Windowed mode — engine keeps running after you close the browser tab.")
        print("[desktop] Stop it from Task Manager (ElephantTavern.exe) when finished.")
    else:
        print("[desktop] Press Ctrl+C to stop.")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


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
