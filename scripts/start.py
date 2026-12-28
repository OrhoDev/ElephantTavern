"""Prepare a source checkout and launch the desktop app.

  python scripts/start.py
  python scripts/start.py --prepare-only
  python scripts/start.py --rebuild-ui

Creates ``.venv`` when needed, installs Python packages, serves the shipped
UI in ``frontend/dist``, fetches the local embedder when missing, then starts
``desktop/run_desktop.py`` so the browser opens on http://127.0.0.1:8000.
Keys are entered in the first-run Setup sheet. ``.env`` is optional.
Node.js is only needed to rebuild the UI after frontend changes.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENV_DIR = ROOT / ".venv"
REQUIREMENTS = ROOT / "requirements.txt"
FRONTEND = ROOT / "frontend"
DIST_INDEX = FRONTEND / "dist" / "index.html"
REQ_STAMP_NAME = ".et_requirements_stamp"
MIN_PYTHON = (3, 10)


def venv_python(venv_dir: Path = VENV_DIR) -> Path:
    if sys.platform == "win32":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def python_ok(version: tuple[int, int] | None = None) -> bool:
    current = version or sys.version_info[:2]
    return current >= MIN_PYTHON


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def requirements_stamp_path(venv_dir: Path = VENV_DIR) -> Path:
    return venv_dir / REQ_STAMP_NAME


def requirements_need_install(
    requirements: Path = REQUIREMENTS,
    venv_dir: Path = VENV_DIR,
) -> bool:
    python = venv_python(venv_dir)
    stamp = requirements_stamp_path(venv_dir)
    if not python.is_file() or not stamp.is_file() or not requirements.is_file():
        return True
    try:
        return stamp.read_text(encoding="utf-8").strip() != file_sha256(requirements)
    except OSError:
        return True


def write_requirements_stamp(
    requirements: Path = REQUIREMENTS,
    venv_dir: Path = VENV_DIR,
) -> None:
    requirements_stamp_path(venv_dir).write_text(
        file_sha256(requirements) + "\n",
        encoding="utf-8",
    )


def node_available() -> bool:
    return shutil.which("npm") is not None and shutil.which("node") is not None


def port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def launch_port(argv: list[str], default: int = 8000) -> int:
    if "--port" in argv:
        idx = argv.index("--port")
        if idx + 1 < len(argv):
            return int(argv[idx + 1])
    return default


def _run(cmd: list[str], *, cwd: Path = ROOT) -> None:
    resolved = list(cmd)
    if resolved:
        exe = str(resolved[0])
        if not Path(exe).is_file():
            found = shutil.which(exe)
            if found:
                resolved[0] = found
    print("+", " ".join(str(part) for part in resolved))
    subprocess.check_call(resolved, cwd=str(cwd))


def ensure_venv(venv_dir: Path = VENV_DIR) -> Path:
    python = venv_python(venv_dir)
    if python.is_file():
        return python
    print(f"[start] creating {venv_dir}")
    _run([sys.executable, "-m", "venv", str(venv_dir)])
    if not python.is_file():
        raise SystemExit(f"virtualenv was created but {python} is missing")
    return python


def maybe_reexec_in_venv(argv: list[str]) -> None:
    if os.environ.get("ELEPHANTTAVERN_START_INNER") == "1":
        return
    python = ensure_venv()
    current = Path(sys.executable).resolve()
    target = python.resolve()
    if current == target:
        return
    env = os.environ.copy()
    env["ELEPHANTTAVERN_START_INNER"] = "1"
    print(f"[start] using {target}")
    raise SystemExit(
        subprocess.call([str(target), str(Path(__file__).resolve()), *argv], env=env)
    )


def install_python_deps() -> None:
    if not requirements_need_install():
        print("[start] Python packages already match requirements.txt")
        return
    print("[start] installing Python packages")
    _run([sys.executable, "-m", "pip", "install", "-r", str(REQUIREMENTS)])
    write_requirements_stamp()


def frontend_deps_need_install(
    frontend: Path = FRONTEND,
) -> bool:
    node_modules = frontend / "node_modules"
    if not node_modules.is_dir():
        return True
    marker = frontend / "package-lock.json"
    if not marker.is_file():
        marker = frontend / "package.json"
    if not marker.is_file():
        return True
    try:
        return marker.stat().st_mtime > node_modules.stat().st_mtime
    except OSError:
        return True


def install_frontend_deps() -> None:
    if not frontend_deps_need_install():
        return
    print("[start] installing frontend packages")
    lock = FRONTEND / "package-lock.json"
    if lock.is_file():
        try:
            _run(["npm", "ci"], cwd=FRONTEND)
            return
        except subprocess.CalledProcessError:
            print("[start] npm ci failed; falling back to npm install")
    _run(["npm", "install"], cwd=FRONTEND)


def ensure_ui_build(*, force: bool = False) -> None:
    # Git checkout mtimes are not a reliable rebuild signal. A clone ships
    # frontend/dist, so players start without Node. Rebuild only when asked
    # or when that shipped build is missing.
    if DIST_INDEX.is_file() and not force:
        print("[start] using shipped UI build")
        return
    if not node_available():
        if force:
            raise SystemExit(
                "Node.js 20.19+ is required to rebuild the UI.\n"
                "Install Node, then run python scripts/start.py --rebuild-ui."
            )
        raise SystemExit(
            "The built UI is missing from frontend/dist, and Node.js 20.19+ is not installed.\n"
            "Restore frontend/dist from the repository, or install Node and run "
            "python scripts/start.py --rebuild-ui."
        )
    install_frontend_deps()
    print("[start] building UI")
    _run(["npm", "run", "build"], cwd=FRONTEND)
    if not DIST_INDEX.is_file():
        raise SystemExit(f"UI build finished but {DIST_INDEX} is missing")


def ensure_embedder() -> None:
    sys.path.insert(0, str(ROOT))
    from desktop.fetch_embed_model import try_ensure_embed_model

    try_ensure_embed_model()


def launch_desktop(passthrough: list[str]) -> int:
    cmd = [sys.executable, str(ROOT / "desktop" / "run_desktop.py"), *passthrough]
    print("[start] launching ElephantTavern")
    return subprocess.call(cmd, cwd=str(ROOT))


def parse_args(argv: list[str] | None = None) -> tuple[argparse.Namespace, list[str]]:
    parser = argparse.ArgumentParser(
        description="Prepare a source checkout and start ElephantTavern",
    )
    parser.add_argument(
        "--prepare-only",
        action="store_true",
        help="Install packages and ensure the UI is present, then exit",
    )
    parser.add_argument(
        "--rebuild-ui",
        action="store_true",
        help="Rebuild frontend/dist with Node.js even when a shipped build exists",
    )
    return parser.parse_known_args(argv)


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if not python_ok():
        raise SystemExit("ElephantTavern needs Python 3.10 or newer.")
    maybe_reexec_in_venv(raw)
    args, rest = parse_args(raw)
    os.chdir(ROOT)
    install_python_deps()
    ensure_ui_build(force=args.rebuild_ui)
    ensure_embedder()
    if args.prepare_only:
        print("[start] prepare finished")
        return 0
    port = launch_port(rest)
    if port_in_use(port):
        raise SystemExit(
            f"Port {port} is already in use. Quit the running ElephantTavern "
            "or npm start process, then start again."
        )
    return launch_desktop(rest)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
