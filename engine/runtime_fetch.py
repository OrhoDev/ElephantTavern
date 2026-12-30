"""Download a local runtime into the data directory when the person asks.

The release does not contain Ollama or KoboldCpp. URLs come from pinned GitHub
release assets only. A client cannot supply a download URL.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import tarfile
import threading
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

from engine.local_hardware import disk_fits
from engine.paths import data_root

_LOCK = threading.Lock()
_DOWNLOAD_LOCK = threading.Lock()
_CANCEL = threading.Event()
_GEN = 0
_STATUS: dict[str, Any] = {"state": "idle"}

_OLLAMA_REPO = "ollama/ollama"
_KOBOLD_REPO = "LostRuins/koboldcpp"


def runtimes_dir() -> Path:
    path = data_root() / "runtimes"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _manifest_path() -> Path:
    return runtimes_dir() / "manifest.json"


def read_manifest() -> dict[str, Any]:
    try:
        raw = json.loads(_manifest_path().read_text(encoding="utf-8"))
    except Exception:
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_manifest(payload: dict[str, Any]) -> None:
    _manifest_path().write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _host_allowed(url: str) -> bool:
    host = (urlparse(str(url or "")).hostname or "").lower()
    return host in {"github.com", "api.github.com"} or host.endswith(".githubusercontent.com")


def _machine() -> tuple[str, str]:
    system = sys_platform()
    machine = (platform.machine() or "").lower()
    if machine in {"amd64", "x86_64"}:
        arch = "x64"
    elif machine in {"arm64", "aarch64"}:
        arch = "arm64"
    else:
        arch = machine or "unknown"
    return system, arch


def sys_platform() -> str:
    if os.name == "nt":
        return "windows"
    if sys_darwin():
        return "mac"
    return "linux"


def sys_darwin() -> bool:
    return platform.system().lower() == "darwin"


def ollama_asset_name() -> str:
    system, arch = _machine()
    if system == "windows" and arch == "arm64":
        return "ollama-windows-arm64.zip"
    if system == "windows":
        return "ollama-windows-amd64.zip"
    if system == "mac":
        return "ollama-darwin.tgz"
    if arch == "arm64":
        return "ollama-linux-arm64.tar.zst"
    return "ollama-linux-amd64.tar.zst"


def kobold_asset_name(variant: str) -> str:
    """nocuda is the default. cuda is the larger NVIDIA build."""
    choice = "cuda" if str(variant or "").strip().lower() == "cuda" else "nocuda"
    system, arch = _machine()
    if system == "windows":
        return "koboldcpp.exe" if choice == "cuda" else "koboldcpp-nocuda.exe"
    if system == "mac":
        if arch != "arm64":
            raise ValueError("KoboldCpp publishes an Apple Silicon build only.")
        return "koboldcpp-mac-arm64"
    return "koboldcpp-linux-x64" if choice == "cuda" else "koboldcpp-linux-x64-nocuda"


def _release_asset(repo: str, asset_name: str) -> tuple[str, str, int]:
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    if not _host_allowed(url):
        raise ValueError("Runtime downloads only come from GitHub.")
    response = requests.get(url, timeout=(10, 30), headers={"Accept": "application/vnd.github+json"})
    response.raise_for_status()
    data = response.json()
    tag = str(data.get("tag_name") or "")
    for asset in data.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        if str(asset.get("name") or "") != asset_name:
            continue
        download = str(asset.get("browser_download_url") or "")
        if not _host_allowed(download):
            raise ValueError("Refusing a release URL that is not on GitHub.")
        try:
            size = int(asset.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        return download, tag, size
    raise ValueError(f"Release asset {asset_name} was not found.")


def _partial(dest: Path) -> Path:
    return dest.with_name(dest.name + ".partial")


def _still_current(gen: int) -> bool:
    return gen == _GEN


def _download(url: str, dest: Path, *, status_key: str, gen: int) -> None:
    if not _host_allowed(url):
        raise ValueError("Refusing a download URL that is not on GitHub.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with _DOWNLOAD_LOCK:
        _download_locked(url, dest, status_key=status_key, gen=gen)


def _download_locked(url: str, dest: Path, *, status_key: str, gen: int) -> None:
    if not _still_current(gen) or _CANCEL.is_set():
        raise RuntimeError("cancelled")
    partial = _partial(dest)
    existing = partial.stat().st_size if partial.is_file() else 0
    headers = {"Range": f"bytes={existing}-"} if existing else {}
    with requests.get(url, headers=headers, stream=True, timeout=(10, 120), allow_redirects=True) as response:
        final = response.url
        if not _host_allowed(final):
            raise ValueError("Refusing a redirect off GitHub.")
        if response.status_code == 200 and existing:
            existing = 0
            partial.unlink(missing_ok=True)
        elif response.status_code not in (200, 206):
            raise ValueError(f"Download failed with HTTP {response.status_code}.")
        total = existing
        try:
            span = int(response.headers.get("Content-Length") or 0)
            total = existing + span
        except (TypeError, ValueError):
            total = existing
        mode = "ab" if response.status_code == 206 else "wb"
        got = existing
        with partial.open(mode) as handle:
            for chunk in response.iter_content(chunk_size=1024 * 256):
                if not _still_current(gen) or _CANCEL.is_set():
                    raise RuntimeError("cancelled")
                if not chunk:
                    continue
                handle.write(chunk)
                got += len(chunk)
                with _LOCK:
                    if not _still_current(gen):
                        raise RuntimeError("cancelled")
                    _STATUS["bytes"] = got
                    _STATUS["total"] = total
                    _STATUS["state"] = "fetching"
                    _STATUS["runtime"] = status_key
    partial.replace(dest)


def _zip_member_dest(root: Path, name: str) -> Path:
    """Destination for one zip member. Same path rules as world-bundle import.

    Chat-import byte caps are not applied. Pinned runtime archives are larger
    than those imports; this only decides where a member may be written.
    """
    rel = (name or "").replace("\\", "/").strip()
    if not rel or rel.startswith("/") or (len(rel) >= 2 and rel[1] == ":"):
        raise ValueError("Archive path is not safe.")
    parts = [part for part in rel.split("/") if part and part != "."]
    if not parts or any(part == ".." for part in parts):
        raise ValueError("Archive path is not safe.")
    base = root.resolve()
    target = base.joinpath(*parts).resolve()
    if target != base and base not in target.parents:
        raise ValueError("Archive path is not safe.")
    return target


def _extract_zip(blob: zipfile.ZipFile, dest: Path) -> None:
    """Write zip members only after each path resolves inside ``dest``."""
    dest.mkdir(parents=True, exist_ok=True)
    for info in blob.infolist():
        mode = (info.external_attr >> 16) & 0o170000
        if mode == 0o120000:
            raise ValueError("Archive path is not safe.")
        name = info.filename or ""
        if name.endswith("/") or info.is_dir():
            stripped = name.strip("/")
            if stripped:
                _zip_member_dest(dest, stripped).mkdir(parents=True, exist_ok=True)
            continue
        target = _zip_member_dest(dest, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        with blob.open(info, "r") as src, open(target, "wb") as out:
            shutil.copyfileobj(src, out)


def _extract(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    name = archive.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as blob:
            _extract_zip(blob, dest)
        return
    if name.endswith(".tar.zst") or name.endswith(".tzst"):
        # Not the tar program: it needs a separate zstd one, which many Linux systems lack.
        import zstandard

        with archive.open("rb") as raw, zstandard.ZstdDecompressor().stream_reader(raw) as plain:
            with tarfile.open(fileobj=plain, mode="r|") as blob:
                blob.extractall(dest, filter="data")
        return
    with tarfile.open(archive, "r:*") as blob:
        blob.extractall(dest, filter="data")


def _find_named(root: Path, names: tuple[str, ...]) -> Path | None:
    if not root.is_dir():
        return None
    for path in root.rglob("*"):
        if path.is_file() and path.name in names:
            return path
    return None


def installed_ollama() -> Path | None:
    folder = runtimes_dir() / "ollama"
    name = "ollama.exe" if os.name == "nt" else "ollama"
    return _find_named(folder, (name,))


def installed_kobold() -> Path | None:
    folder = runtimes_dir() / "koboldcpp"
    asset = str((read_manifest().get("kobold") or {}).get("asset") or "")
    if asset:
        direct = folder / asset
        if direct.is_file():
            return direct
    names = (
        "koboldcpp.exe",
        "koboldcpp-nocuda.exe",
        "koboldcpp-linux-x64",
        "koboldcpp-linux-x64-nocuda",
        "koboldcpp-mac-arm64",
    )
    return _find_named(folder, names)


def fetch_status() -> dict[str, Any]:
    with _LOCK:
        return dict(_STATUS)


def cancel_fetch() -> dict[str, Any]:
    _CANCEL.set()
    with _LOCK:
        if _STATUS.get("state") == "fetching":
            _STATUS["state"] = "cancelled"
    return fetch_status()


def _publish(gen: int, payload: dict[str, Any]) -> bool:
    with _LOCK:
        if not _still_current(gen):
            return False
        _STATUS.update(payload)
        return True


def _run_fetch(kind: str, variant: str, gen: int) -> None:
    try:
        if kind == "kobold":
            asset = kobold_asset_name(variant)
            repo = _KOBOLD_REPO
            folder = runtimes_dir() / "koboldcpp"
        else:
            asset = ollama_asset_name()
            repo = _OLLAMA_REPO
            folder = runtimes_dir() / "ollama"
        url, tag, size = _release_asset(repo, asset)
        if size and not disk_fits(runtimes_dir(), size / (1024 ** 3)):
            raise ValueError("Not enough free disk for this runtime.")
        archive = folder / asset
        folder.mkdir(parents=True, exist_ok=True)
        complete = archive.is_file() and size > 0 and archive.stat().st_size == size
        if not _publish(gen, {
            "state": "extracting" if complete else "fetching",
            "runtime": kind,
            "variant": variant,
            "asset": asset,
            "version": tag,
            "bytes": size if complete else (_partial(archive).stat().st_size if _partial(archive).is_file() else 0),
            "total": size,
            "ok": True,
        }):
            return
        if not complete:
            _download(url, archive, status_key=kind, gen=gen)
        if not _still_current(gen) or _CANCEL.is_set():
            return
        _publish(gen, {"state": "extracting"})
        if kind == "ollama":
            _extract(archive, folder)
            archive.unlink(missing_ok=True)  # up to 2 GB that nobody needs again
        elif os.name != "nt":
            archive.chmod(archive.stat().st_mode | 0o755)
        manifest = read_manifest()
        manifest[kind] = {"version": tag, "asset": asset, "path": str(folder)}
        _write_manifest(manifest)
        _publish(gen, {"state": "done", "ok": True, "runtime": kind, "version": tag})
    except RuntimeError as exc:
        if str(exc) == "cancelled":
            _publish(gen, {"state": "cancelled", "ok": False})
            return
        _publish(gen, {"state": "error", "ok": False, "error": str(exc)[:200]})
    except Exception as exc:
        _publish(gen, {"state": "error", "ok": False, "error": str(exc)[:200]})


def start_fetch(kind: str, *, variant: str = "nocuda") -> dict[str, Any]:
    """Begin a download if one is not already running. Returns immediately."""
    global _GEN
    name = "kobold" if str(kind).strip().lower() == "kobold" else "ollama"
    with _LOCK:
        if _STATUS.get("state") in {"fetching", "extracting"}:
            return dict(_STATUS)
        _GEN += 1
        gen = _GEN
        _CANCEL.clear()
        _STATUS.clear()
        _STATUS.update({"state": "fetching", "runtime": name, "variant": variant, "ok": True, "bytes": 0, "total": 0})
    threading.Thread(target=_run_fetch, args=(name, variant, gen), daemon=True).start()
    return fetch_status()


def kobold_models_dir() -> Path:
    path = runtimes_dir() / "koboldcpp" / "models"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _kobold_answering() -> bool:
    from engine.local_discover import openai_v1_answers
    from engine.local_state import kobold_child_record

    if openai_v1_answers("http://127.0.0.1:5001", timeout_s=0.3):
        return True
    base = str(kobold_child_record().get("base_url") or "")
    return bool(base and openai_v1_answers(base, timeout_s=0.3))


def _first_gguf() -> Path | None:
    found = sorted(kobold_models_dir().glob("*.gguf"))
    return found[0] if found else None


def _pick_kobold_port() -> int:
    from engine.local_discover import openai_v1_answers

    for port in range(5001, 5020):
        if not openai_v1_answers(f"http://127.0.0.1:{port}", timeout_s=0.2):
            return port
    return 5002


_KOBOLD_PROC: subprocess.Popen | None = None


def spawn_kobold(binary: Path) -> dict[str, Any]:
    """Start the fetched exe only when a GGUF is already in the Kobold models folder."""
    global _KOBOLD_PROC
    from engine.local_state import save_kobold_child_record

    model = _first_gguf()
    if model is None:
        return {
            "ok": True,
            "started": False,
            "fetched": True,
            "reason": "Runtime is here. A model file is the next download.",
        }
    port = _pick_kobold_port()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    proc = subprocess.Popen(
        [str(binary), "--model", str(model), "--host", "127.0.0.1", "--port", str(port), "--skiplauncher"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    )
    _KOBOLD_PROC = proc
    record = {
        "pid": proc.pid,
        "port": port,
        "base_url": f"http://127.0.0.1:{port}",
        "binary_path": str(binary),
        "model": str(model),
    }
    manifest = read_manifest().get("kobold") or {}
    record["runtime_version"] = str(manifest.get("version") or "")
    save_kobold_child_record(record)
    return {"ok": True, "started": True, **record}


def start_kobold(*, variant: str = "nocuda") -> dict[str, Any]:
    """Fetch and start KoboldCpp only when nothing Kobold-shaped is already answering."""
    if _kobold_answering():
        return {"ok": True, "started": False, "reason": "Kobold is already answering."}
    choice = "cuda" if str(variant or "").strip().lower() == "cuda" else "nocuda"
    want = kobold_asset_name(choice)
    have = installed_kobold()
    recorded = str((read_manifest().get("kobold") or {}).get("asset") or "")
    if have is not None and recorded == want:
        return spawn_kobold(have)
    status = start_fetch("kobold", variant=choice)
    return {"ok": True, "fetching": True, "started": False, **status}


def stop_kobold() -> None:
    """Kill only a Kobold process this app started."""
    global _KOBOLD_PROC
    from engine.local_state import clear_kobold_child_record, kobold_child_record

    proc = _KOBOLD_PROC
    _KOBOLD_PROC = None
    row = kobold_child_record()
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass
    else:
        try:
            pid = int(row.get("pid") or 0)
        except (TypeError, ValueError):
            pid = 0
        if pid > 0:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False, capture_output=True)
                else:
                    os.kill(pid, 15)
            except Exception:
                pass
    clear_kobold_child_record()
