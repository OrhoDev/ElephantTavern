"""When a played scene changes a storyline.

The analyst reports it and has to quote the narration that shows it. Models shorten and join
their quotes, so the words have to be in the narration, not the exact sentence. The player's
own line is no proof: saying that something is settled does not settle it.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, Optional, Sequence

from engine.storylines import record
from engine.storylines.authored import clean


_MIN_SHARE = 0.7
_MIN_WORDS = 4


def _shown(evidence: str, narration: str, said: str) -> bool:
    from engine.presence.arrival import _MIN_QUOTE_WORDS, _TAG_RE, _words

    quote, seen, own = (_words(_TAG_RE.sub(" ", text)) for text in (evidence, narration, said))
    if len(quote.split()) >= _MIN_QUOTE_WORDS and quote in seen:
        return True
    words = {w for w in quote.split() if len(w) > 3}
    if len(words) < _MIN_WORDS:
        return False
    in_reply = len(words & set(seen.split())) / len(words)
    return in_reply >= _MIN_SHARE and in_reply > len(words & set(own.split())) / len(words)


def refusal(context: Dict[str, Any], change: Dict[str, Any]) -> str:
    """Why this change does not count, or nothing."""
    line = record.book_of(context)["lines"].get(str(change.get("storyline") or ""))
    if line is None or line["status"] != "running":
        return "unknown_storyline"
    texts = (change.get("evidence"), context.get("_turn_narration"), context.get("_turn_user_input"))
    return "" if _shown(*(str(text or "") for text in texts)) else "storyline_not_shown"


def write_change(
    context: Dict[str, Any], sid: int, turn: int, change: Dict[str, Any], witnesses: Sequence[str], conn: Optional[sqlite3.Connection]
) -> None:
    """One row per reported change. Writing a take's ledger twice does not add another."""
    from engine.memory.events import log_event

    told = clean(change.get("outcome") or change.get("evidence"), 420)
    settled = change.get("effect") == "settled"
    data: Dict[str, Any] = {
        "line": str(change.get("storyline") or ""),
        "what": "end" if settled else "touch",
        "clock": int(change.get("clock") or 0),
        "effect": str(change.get("effect") or ""),
        "did": told,
        "by": "scene",
        **({"signs": told} if settled else {}),
    }
    if any(row["data"] == data for row in record.rows_of(sid, turn=turn, conn=conn)):
        return
    log_event(sid, turn, record.EVENT_TYPE, "", extractions=data, witnesses=list(witnesses), conn=conn, context=context)
