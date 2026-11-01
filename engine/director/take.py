"""Parse, strip, and veto <social_take> from narrator output."""

from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

_TAKE_RE = re.compile(
    r"<\s*social_take\b[^>]*>.*?</\s*social_take\s*>",
    re.IGNORECASE | re.DOTALL,
)
_LEGAL_TAG_RE = re.compile(
    r"<\s*legal_tag\b[^>]*>\s*([^<]+?)\s*</\s*legal_tag\s*>",
    re.IGNORECASE | re.DOTALL,
)
_BARE_IDS = (
    "offer_promise",
    "let_slide",
    "remind",
    "break",
    "none",
)


def _id_from_take_block(block: str) -> str:
    """Pull a legal id out of a social_take, including nested legal_tag markup."""
    inner = re.sub(
        r"<\s*social_take\b[^>]*>|</\s*social_take\s*>",
        " ",
        str(block or ""),
        flags=re.IGNORECASE,
    )
    tagged = _LEGAL_TAG_RE.search(inner)
    blobs = [tagged.group(1)] if tagged else []
    blobs.append(inner)
    for blob in blobs:
        low = str(blob or "").lower()
        for token in _BARE_IDS:
            if re.search(rf"\b{token}\b", low):
                return token
    return "none"


def pop_social_take(text: str) -> Tuple[str, str]:
    """Return (raw_id, text_without_tag). Missing tag → none.

    Nested markup such as legal_tag and reason is removed with the block.
    """
    raw = str(text or "")
    found: list[str] = []

    def _keep(match: re.Match[str]) -> str:
        found.append(_id_from_take_block(match.group(0)))
        return ""

    cleaned = _TAKE_RE.sub(_keep, raw)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    take = found[-1] if found else "none"
    if take not in _BARE_IDS:
        take = "none"
    return take, cleaned


def veto_social_take(raw_take: str, stage: Optional[Dict[str, Any]]) -> str:
    take = str(raw_take or "none").strip().lower()
    legal = []
    if isinstance(stage, dict):
        legal = [str(x).strip().lower() for x in (stage.get("legal") or []) if str(x).strip()]
    if not legal:
        legal = ["none"]
    if take not in legal:
        return "none"
    return take
