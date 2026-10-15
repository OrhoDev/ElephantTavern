"""Padded JSON narrator responses for offline TurnPipeline tests."""

from __future__ import annotations

import json
from typing import Tuple

_FILLER = " The scene holds."
_MIN_CHARS = 220


def stub_narrator_body(prose: str) -> str:
    text = str(prose or "").strip()
    while len(text) < _MIN_CHARS:
        text = f"{text}{_FILLER}"
    return json.dumps({"narration": text.strip(), "dialogue": []})


def stub_narrator_return(
    prose: str,
    *,
    prompt_tokens: int = 40,
    completion_tokens: int = 10,
    status: str = "ok",
) -> Tuple[str, int, int, str]:
    return (stub_narrator_body(prose), prompt_tokens, completion_tokens, status)
