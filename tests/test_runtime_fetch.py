"""Runtime fetch stays off the network unless a test builds the file itself."""

from __future__ import annotations

import sys
import os
import zipfile
from pathlib import Path

import pytest

from engine.runtime_fetch import (
    _download,
    _host_allowed,
    kobold_asset_name,
    ollama_asset_name,
)
from engine import runtime_fetch as runtime_mod


def runtime_fetch_gen() -> int:
    return runtime_mod._GEN


def test_ollama_asset_is_the_portable_archive():
    name = ollama_asset_name()
    assert "OllamaSetup" not in name
    assert "Setup.exe" not in name
    assert name.endswith((".zip", ".tgz", ".tar.zst"))


def test_kobold_default_is_the_smaller_build():
    if os.name != "nt":
        pytest.skip("Windows asset names")
    assert kobold_asset_name("nocuda") == "koboldcpp-nocuda.exe"
    assert kobold_asset_name("cuda") == "koboldcpp.exe"
    assert kobold_asset_name("nocuda") != kobold_asset_name("cuda")


def test_client_host_is_refused(tmp_path: Path):
    assert _host_allowed("https://github.com/ollama/ollama/releases/latest")
    assert _host_allowed("https://api.github.com/repos/ollama/ollama/releases/latest")
    assert not _host_allowed("https://example.com/ollama.zip")
    with pytest.raises(ValueError):
        _download("https://example.com/ollama.zip", tmp_path / "ollama.zip", status_key="ollama", gen=runtime_fetch_gen())


def test_resume_sends_a_range(monkeypatch, tmp_path: Path):
    dest = tmp_path / "ollama-windows-amd64.zip"
    partial = dest.with_name(dest.name + ".partial")
    partial.write_bytes(b"ABCD")
    seen: dict[str, str] = {}

    class _Resp:
        status_code = 206
        headers = {"Content-Length": "4"}
        url = "https://github.com/ollama/ollama/releases/download/v0/ollama-windows-amd64.zip"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_content(self, chunk_size=0):
            yield b"WXYZ"

    def _get(url, headers=None, **kwargs):
        seen["range"] = (headers or {}).get("Range", "")
        return _Resp()

    monkeypatch.setattr("engine.runtime_fetch.requests.get", _get)
    from engine.runtime_fetch import _CANCEL

    _CANCEL.clear()
    _download(
        "https://github.com/ollama/ollama/releases/download/v0/ollama-windows-amd64.zip",
        dest,
        status_key="ollama",
        gen=runtime_fetch_gen(),
    )
    assert seen["range"] == "bytes=4-"
    assert dest.read_bytes() == b"ABCDWXYZ"


def test_resolve_binary_uses_the_data_dir_copy(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("ELEPHANTTAVERN_OLLAMA_BIN", raising=False)
    folder = tmp_path / "runtimes" / "ollama"
    folder.mkdir(parents=True)
    name = "ollama.exe" if os.name == "nt" else "ollama"
    (folder / name).write_bytes(b"x")
    from engine.ollama_supervisor import resolve_binary

    path, source = resolve_binary()
    assert source == "fetched"
    assert path is not None
    assert path.name == name


def test_start_child_fetches_when_nothing_is_installed(monkeypatch):
    monkeypatch.setattr("engine.ollama_supervisor.reclaim_child", lambda **kwargs: None)
    monkeypatch.setattr("engine.ollama_supervisor.resolve_binary", lambda: (None, ""))
    monkeypatch.setattr("engine.ollama_supervisor._spawn_after_fetch", lambda: None)
    called: dict[str, str] = {}

    def _fetch(kind, variant="nocuda"):
        called["kind"] = kind
        return {"state": "fetching", "runtime": kind}

    monkeypatch.setattr("engine.runtime_fetch.start_fetch", _fetch)
    from engine.ollama_supervisor import start_child

    result = start_child()
    assert result["fetching"] is True
    assert called["kind"] == "ollama"


def test_cancelled_download_cannot_clobber_a_resume(monkeypatch, tmp_path: Path):
    import time

    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    runtime_mod._STATUS.clear()
    runtime_mod._STATUS.update({"state": "idle"})
    runtime_mod._CANCEL.clear()
    monkeypatch.setattr(
        runtime_mod,
        "_release_asset",
        lambda repo, name: (
            "https://github.com/LostRuins/koboldcpp/releases/download/v0/file",
            "v0",
            4,
        ),
    )
    monkeypatch.setattr("engine.local_hardware.disk_fits", lambda *args, **kwargs: True)

    class _Resp:
        status_code = 200
        headers = {"Content-Length": "4"}
        url = "https://github.com/LostRuins/koboldcpp/releases/download/v0/file"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_content(self, chunk_size=0):
            time.sleep(0.3)
            yield b"WXYZ"

    monkeypatch.setattr(runtime_mod.requests, "get", lambda *args, **kwargs: _Resp())
    from engine.runtime_fetch import cancel_fetch, fetch_status, start_fetch

    start_fetch("kobold", variant="nocuda")
    time.sleep(0.05)
    cancel_fetch()
    start_fetch("kobold", variant="nocuda")
    deadline = time.time() + 5
    status = fetch_status()
    while time.time() < deadline and status.get("state") not in {"done", "error"}:
        time.sleep(0.05)
        status = fetch_status()
    assert status.get("state") == "done"


def _zip_with(path: Path, members: list[tuple[str, bytes, int]]) -> None:
    with zipfile.ZipFile(path, "w") as blob:
        for name, payload, mode in members:
            info = zipfile.ZipInfo(name)
            if mode:
                info.external_attr = mode << 16
            blob.writestr(info, payload)


def test_pinned_zip_extracts_inside_the_destination(tmp_path: Path):
    archive = tmp_path / "ollama-windows-amd64.zip"
    dest = tmp_path / "ollama"
    _zip_with(
        archive,
        [
            ("ollama.exe", b"bin", 0),
            ("lib/foo.dll", b"lib", 0),
        ],
    )
    runtime_mod._extract(archive, dest)
    assert (dest / "ollama.exe").read_bytes() == b"bin"
    assert (dest / "lib" / "foo.dll").read_bytes() == b"lib"


def test_zip_slip_cannot_leave_the_destination(tmp_path: Path):
    dest = tmp_path / "out"
    outside = tmp_path / "escape.txt"
    for name in ("../escape.txt", "bin/../../escape.txt", "/tmp/escape.txt", "C:/Windows/evil.txt"):
        with pytest.raises(ValueError, match="not safe"):
            runtime_mod._zip_member_dest(dest, name)
    archive = tmp_path / "bad.zip"
    _zip_with(archive, [("bin/../../escape.txt", b"nope", 0), ("ollama.exe", b"ok", 0)])
    with pytest.raises(ValueError, match="not safe"):
        runtime_mod._extract(archive, dest)
    assert not outside.exists()
    assert not any(path.name == "escape.txt" for path in tmp_path.rglob("*"))


def test_zip_symlink_member_is_refused(tmp_path: Path):
    archive = tmp_path / "link.zip"
    dest = tmp_path / "out"
    _zip_with(archive, [("link", b"/tmp/escape", 0o120777)])
    with pytest.raises(ValueError, match="not safe"):
        runtime_mod._extract(archive, dest)
    assert not (dest / "link").exists()


def test_kobold_skips_fetch_when_one_is_already_answering(monkeypatch):
    monkeypatch.setattr("engine.runtime_fetch._kobold_answering", lambda: True)
    from engine.runtime_fetch import start_kobold

    result = start_kobold(variant="cuda")
    assert result["started"] is False
    assert "answering" in result["reason"]


@pytest.mark.skipif(sys.platform != "linux", reason="only the Linux download is packed this way")
def test_the_linux_server_unpacks_without_a_zstd_program_and_leaves_no_archive(tmp_path, monkeypatch):
    import io
    import tarfile

    import zstandard

    plain = io.BytesIO()
    with tarfile.open(fileobj=plain, mode="w") as blob:
        row = tarfile.TarInfo("bin/ollama")
        row.size, row.mode = 5, 0o755
        blob.addfile(row, io.BytesIO(b"hello"))
    packed = zstandard.ZstdCompressor().compress(plain.getvalue())
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(runtime_mod, "runtimes_dir", lambda: tmp_path)
    monkeypatch.setattr(runtime_mod, "_manifest_path", lambda: tmp_path / "manifest.json")
    monkeypatch.setattr(runtime_mod, "_release_asset", lambda _repo, _name: ("https://github.com/x", "v1", len(packed)))
    monkeypatch.setattr(runtime_mod, "_download", lambda _url, dest, **_k: dest.write_bytes(packed))
    runtime_mod._run_fetch("ollama", "nocuda", runtime_fetch_gen())
    assert runtime_mod.fetch_status()["state"] == "done"
    found = runtime_mod.installed_ollama()
    assert found and found.read_bytes() == b"hello" and os.access(found, os.X_OK)
    assert not list(tmp_path.rglob("*.zst"))
