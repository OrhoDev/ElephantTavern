"""Padded tagged-prose narrator responses for offline TurnPipeline tests."""

from __future__ import annotations

from typing import Optional, Tuple

_FILLER = " The scene holds."
_MIN_CHARS = 220


def stub_narrator_body(
    prose: str,
    *,
    scene_update: Optional[str] = None,
    present: Optional[str] = None,
) -> str:
    """Wire-format narrator stub (tagged prose). Optional place/cast tags."""
    text = str(prose or "").strip()
    while len(text) < _MIN_CHARS:
        text = f"{text}{_FILLER}"
    text = text.strip()
    site = str(scene_update or "").strip()
    if site and site.lower() != "none":
        text = f"{text}\n<scene_update>{site}</scene_update>"
    cast = str(present or "").strip()
    if cast and cast.lower() != "none":
        text = f"{text}\n<present>{cast}</present>"
    return text


def stub_narrator_return(
    prose: str,
    *,
    prompt_tokens: int = 40,
    completion_tokens: int = 10,
    status: str = "ok",
    scene_update: Optional[str] = None,
    present: Optional[str] = None,
) -> Tuple[str, int, int, str]:
    return (
        stub_narrator_body(prose, scene_update=scene_update, present=present),
        prompt_tokens,
        completion_tokens,
        status,
    )
