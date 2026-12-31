"""What became of each storyline in one chat.

Every change is one ``events`` row of type ``storyline``, stamped with its turn. Nothing
else is stored: where a storyline stands is always worked out from its rows. So a rewind
that drops the rows after a turn, a branch that copies them and an export that carries
them need no rules of their own.

The text sits in ``extractions_json`` and ``content`` stays empty. That keeps what happens
out of sight out of the memory search, where anybody could find it.

One case does need care. Drafts of the same turn share a turn number, and switching between
them rewrites that turn's rows from the draft's ledger. What time or the player changed after
the reply is in no ledger. ``keep_take`` puts it with the draft that is left, and
``return_take`` brings it back exactly as it was.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from engine.storylines.authored import STAGES, normalize_storyline

EVENT_TYPE = "storyline"
KEEP_KEY = "_storyline_rows"
OVER = len(STAGES) + 1  # one step past the breaking point
_MAX_DEEDS = 12


def session_of(context: Any) -> Optional[int]:
    from engine.memory_store import resolve_memory_event_id

    if not isinstance(context, dict):
        return None
    try:
        return int(resolve_memory_event_id(context) or 0) or None
    except (TypeError, ValueError):
        return None


def write_row(
    context: dict,
    line_id: str,
    what: str,
    *,
    witnesses: Sequence[str] = (),
    turn: Optional[int] = None,
    conn: Optional[sqlite3.Connection] = None,
    **more: Any,
) -> None:
    """``what``: begin, clock, skip, start, move, touch, nudge, end, pause or resume."""
    from engine.goal_moves import story_minutes
    from engine.memory.events import log_event
    from engine.memory_store import chrono_absolute_minutes

    log_event(
        session_of(context),
        int(context.get("turn_count") or 0) if turn is None else int(turn),
        EVENT_TYPE,
        "",
        extractions={"line": line_id, "what": what, "clock": story_minutes(context), **more},
        witnesses=list(witnesses),
        conn=conn,
        world_clock=chrono_absolute_minutes(context),
        context=context,
    )


def _load(raw: Any, fallback: Any) -> Any:
    try:
        value = json.loads(raw or "null")
    except (TypeError, ValueError):
        return fallback
    return value if isinstance(value, type(fallback)) else fallback


def rows_of(sid: Optional[int], *, turn: Optional[int] = None, conn: Optional[sqlite3.Connection] = None) -> List[Dict[str, Any]]:
    from engine.memory.schema import ensure_schema, owned_read_conn

    if not sid:
        return []
    ensure_schema()
    where, args = "", [int(sid), EVENT_TYPE]
    if turn is not None:
        where = " AND turn_number = ?"
        args.append(int(turn))
    with owned_read_conn(conn) as db:
        found = db.execute(
            f"SELECT turn_number, extractions_json, witnesses_json, world_clock FROM events WHERE session_id = ? AND type = ?{where} ORDER BY id",
            args,
        ).fetchall()
    out = []
    for row in found:
        data = _load(row["extractions_json"], {})
        if data.get("what"):
            out.append({
                "turn": int(row["turn_number"] or 0),
                "who": _load(row["witnesses_json"], []),
                "world_clock": row["world_clock"],
                "data": data,
            })
    return out


def _clamp(step: Any) -> int:
    try:
        return max(1, min(OVER, int(step)))
    except (TypeError, ValueError):
        return 1


def read_rows(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Every storyline of the chat, in the order they started."""
    book: Dict[str, Any] = {"begun": None, "auto": False, "lines": {}, "seeds": [], "last": None}
    lines: Dict[str, Dict[str, Any]] = book["lines"]
    for row in rows:
        data, turn = row["data"], row["turn"]
        what, clock = str(data["what"]), int(data.get("clock") or 0)
        if what == "begin":
            book.update(begun=clock, auto=bool(data.get("auto")), last=clock)
            continue
        if what == "clock":  # the player set the clock back
            for line in lines.values():
                line["since"] = min(line["since"], clock)
            book["begun"] = min(book["begun"] or clock, clock)
            book["last"] = min(book["last"] or clock, clock)
            continue
        if what == "skip":  # nothing usable came of a new one: the wait begins again
            book["last"] = clock
            continue
        line_id = str(data.get("line") or "")
        if what == "start":
            base = normalize_storyline(data.get("def"))
            if not line_id or base is None:
                continue
            lines.pop(line_id, None)  # started again: it goes to the end of the list
            lines[line_id] = {
                **base, "id": line_id, "step": 1, "status": "running", "lean": 0, "goal": None, "since": clock,
                "born": clock, "by": str(data.get("by") or ""), "seed": str(data.get("seed") or ""), "signs": "", "deeds": [], "moved_turn": turn,
            }
            if data.get("seed"):
                book["seeds"].append(str(data["seed"]))
            book["last"] = clock
        line = lines.get(line_id)
        if line is None:
            continue
        if what == "move":
            line.update(step=min(_clamp(data.get("step")), OVER - 1), since=clock, lean=0, goal=None)
        elif what == "touch":
            line["lean"] = max(-2, min(2, line["lean"] + (1 if data.get("effect") == "worse" else -1)))
        elif what == "nudge":
            line["goal"] = _clamp(data.get("goal"))
        elif what == "end":
            line.update(status="over", step=OVER, since=clock, lean=0, goal=None)
            book["last"] = clock
        elif what in ("pause", "resume"):
            line.update(status="paused" if what == "pause" else "running", since=clock)
        if "signs" in data:
            line["signs"] = str(data["signs"] or "")
            line["moved_turn"] = turn
        if data.get("did"):
            line["deeds"] = [*line["deeds"], {"did": str(data["did"]), "who": row["who"], "by": str(data.get("by") or "")}][-_MAX_DEEDS:]
    return book


def book_of(context: Any) -> Dict[str, Any]:
    return read_rows(rows_of(session_of(context)))


# --- drafts of one turn ------------------------------------------------------------------


def keep_take(slot: Any, sid: Optional[int], turn: int) -> List[Dict[str, Any]]:
    """Before a turn's rows are rewritten: leave them with the draft they belong to."""
    kept = rows_of(sid, turn=turn)
    if isinstance(slot, dict):
        slot[KEEP_KEY] = {"turn": int(turn), "rows": kept}
    return kept


def return_take(context: Any, kept: Any, turn: int) -> None:
    """After a turn's rows were rewritten from a draft's ledger: put its storylines back.

    The kept rows come first and in their old order. A change the analyst reported after the
    player had left the draft is only in the ledger, so it follows.
    """
    from engine.memory.replay import _delete_event_side_tables
    from engine.memory.schema import memory_transaction

    sid = session_of(context)
    if not sid or not isinstance(kept, dict) or int(kept.get("turn") or -1) != int(turn):
        return
    rows = [r for r in kept.get("rows") or [] if isinstance(r, dict) and isinstance(r.get("data"), dict)]
    with memory_transaction() as conn:
        now = rows_of(sid, turn=turn, conn=conn)
        have = [r["data"] for r in rows]
        rows += [r for r in now if r["data"] not in have]
        doomed = [
            int(r["id"]) for r in conn.execute(
                "SELECT id FROM events WHERE session_id = ? AND type = ? AND turn_number = ?", (sid, EVENT_TYPE, int(turn))
            ).fetchall()
        ]
        _delete_event_side_tables(conn, doomed)
        conn.executemany("DELETE FROM events WHERE id = ?", [(i,) for i in doomed])
        from engine.memory.events import log_event

        for row in rows:
            log_event(
                sid, int(turn), EVENT_TYPE, "", extractions=row["data"], witnesses=row.get("who") or [],
                conn=conn, world_clock=row.get("world_clock"),
            )
