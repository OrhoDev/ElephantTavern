"""Chat avatar resize helpers for Studio portraits / world covers."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from engine.studio.media_manager import (
    CHAT_AVATAR_PX,
    CHAT_AVATAR_SUFFIX,
    ensure_chat_avatar,
    resolve_image_for_response,
)


def test_ensure_chat_avatar_creates_square_webp(tmp_path: Path):
    src = tmp_path / "cover.png"
    Image.new("RGB", (800, 400), color=(40, 80, 120)).save(src)

    avatar = ensure_chat_avatar(src)
    assert avatar is not None
    assert avatar.name == f"cover{CHAT_AVATAR_SUFFIX}"
    assert avatar.is_file()

    with Image.open(avatar) as im:
        assert im.size[0] == im.size[1]
        assert im.size[0] == CHAT_AVATAR_PX

    again = ensure_chat_avatar(src)
    assert again == avatar


def test_resolve_image_for_response_avatar_size(tmp_path: Path):
    src = tmp_path / "hero.jpg"
    Image.new("RGB", (64, 64), color=(200, 100, 50)).save(src, format="JPEG")

    original = resolve_image_for_response(src, size=None)
    assert original == src

    avatar = resolve_image_for_response(src, size="avatar")
    assert avatar != src
    assert avatar.suffix == ".webp"
