"""When a played scene changes a storyline.

The analyst reports it and has to copy the words of the narration that show it. The player's
own line is no proof: saying that something is settled does not settle it.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, Optional, Sequence

from engine.storylines import record
from engine.storylines.authored import clean


def refusal(context: Dict[str, Any], change: Dict[str, Any]) -> str:
    """Why this change does not count, or nothing."""
    from engine.presence.arrival import _MIN_QUOTE_WORDS, _TAG_RE, _words

    line = record.book_of(context)["lines"].get(str(change.get("storyline") or ""))
    if line is None or line["status"] != "running":
        return "unknown_storyline"
    quote = _words(_TAG_RE.sub(" ", str(change.get("evidence") or "")))
    seen = _words(_TAG_RE.sub(" ", str(context.get("_turn_narration") or "")))
    if len(quote.split()) < _MIN_QUOTE_WORDS or quote not in seen:
        return "storyline_not_shown"
    return ""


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
