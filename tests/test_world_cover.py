"""World cover upload API."""

from __future__ import annotations

import engine._module_shims  # noqa: F401

import struct
import zlib

import pytest
from fastapi.testclient import TestClient


def _mini_png() -> bytes:
    import binascii

    sig = b"\x89PNG\r\n\x1a\n"

    def chunk(tag: bytes, data: bytes) -> bytes:
        c = tag + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", binascii.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    raw = (
        chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(b"\x00\xfc\x00\x01\x00\x00\x05\x00\x01"))
        + chunk(b"IEND", b"")
    )
    return sig + raw


@pytest.fixture
def cover_world(tmp_path, monkeypatch):
    import engine.studio.media_manager as mm
    import engine.studio.world_authoring as wa

    wid = "cover_test"
    root = tmp_path / "worlds" / wid
    root.mkdir(parents=True)
    (root / "config.json").write_text('{"world_name":"Cover Test"}', encoding="utf-8")
    (root / "world.json").write_text('{"setting":"test"}', encoding="utf-8")

    monkeypatch.setattr(wa, "WORLDS_DIR", tmp_path / "worlds")
    monkeypatch.setattr(mm, "WORLDS_DIR", tmp_path / "worlds")
    import engine._authoring as authoring

    monkeypatch.setattr(authoring, "WORLDS_DIR", tmp_path / "worlds")
    return wid


def test_missing_world_cover_returns_204(cover_world):
    import api._app_main as api

    client = TestClient(api.app)
    assert client.get(f"/api/studio/world/cover?world_id={cover_world}").status_code == 204


def test_world_cover_upload_get_delete(cover_world):
    import api._app_main as api

    client = TestClient(api.app)
    wid = cover_world
    png = _mini_png()

    post = client.post(
        "/api/studio/world/cover",
        files={"file": ("cover.png", png, "image/png")},
        data={"world_id": wid},
    )
    assert post.status_code == 200, post.text
    body = post.json()
    assert "cover_url" in body
    assert f"world_id={wid}" in body["cover_url"]

    get = client.get(f"/api/studio/world/cover?world_id={wid}")
    assert get.status_code == 200
    assert get.headers.get("content-type", "").startswith("image/")
    assert get.content == png

    from engine.studio.media_manager import world_cover_dir

    for old in world_cover_dir(wid).iterdir():
        if old.is_file():
            old.unlink()
    assert client.get(f"/api/studio/world/cover?world_id={wid}").status_code == 204


def test_world_cover_api_url_cache_bust(cover_world, tmp_path, monkeypatch):
    from engine.studio import media_manager as mm

    monkeypatch.setattr(mm, "WORLDS_DIR", tmp_path / "worlds")
    wid = cover_world
    cover_dir = tmp_path / "worlds" / wid / "cover"
    cover_dir.mkdir(parents=True)
    dest = cover_dir / "cover.png"
    dest.write_bytes(_mini_png())

    url = mm.world_cover_api_url(wid)
    assert url.startswith(f"/api/studio/world/cover?world_id={wid}")
    assert "t=" in url

    assert mm.world_cover_api_url("missing_world") == ""
