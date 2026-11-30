"""Read and extend witnessed off-screen beats.

A name on the witness list is someone who was there or was later told.
The chat transcript is not rewritten here.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Sequence

from engine.message_format import neutralize_prompt_markup
from engine.witness_utils import normalize_witness_names


def _loads(raw: Any) -> List[str]:
    if isinstance(raw, list):
        return [str(item) for item in raw]
    try:
        parsed = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item) for item in parsed]


def _who_can_speak(names: Sequence[str]) -> str:
    cleaned = [str(name).strip() for name in names if str(name).strip()]
    if len(cleaned) == 1:
        return f"{cleaned[0]} can speak of it."
    if len(cleaned) == 2:
        return f"{cleaned[0]} and {cleaned[1]} can speak of it."
    return f"{', '.join(cleaned[:-1])}, and {cleaned[-1]} can speak of it."


def select_witnessed(
    rows: Sequence[Dict[str, Any]],
    scene_names: Sequence[str],
    *,
    limit: int = 2,
) -> List[str]:
    """Sentences a person now on stage is allowed to know.

    The line names which people on stage may tell it. Everyone else
    in the room stays quiet about it.
    """
    present = {str(name or "").strip().casefold() for name in scene_names or [] if str(name or "").strip()}
    if not present:
        return []
    chosen: List[str] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        witnesses = _loads(row.get("witnesses"))
        here = [
            str(name).strip()
            for name in witnesses
            if str(name).strip().casefold() in present
        ]
        if not here:
            continue
        content = " ".join(str(row.get("content") or "").split())
        if not content:
            continue
        line = neutralize_prompt_markup(f"{content} {_who_can_speak(here)}")
        chosen.append(line)
        if len(chosen) >= limit:
            break
    return chosen


def _session_id(context: Optional[dict]) -> Optional[int]:
    if not isinstance(context, dict):
        return None
    raw = str(context.get("memory_session_id") or "").strip()
    if not raw and context.get("memory_event_id") in (None, ""):
        return None
    from engine.memory.identity import resolve_memory_event_id

    return resolve_memory_event_id(context)


def recent_world_events(session_id: int, *, limit: int = 30) -> List[Dict[str, Any]]:
    from engine.memory.schema import _connect, ensure_schema

    ensure_schema()
    conn = _connect()
    try:
        rows = conn.execute(
            """SELECT id, content, witnesses_json, extractions_json, turn_number
               FROM events
               WHERE session_id = ? AND type = 'world_event'
               ORDER BY id DESC
               LIMIT ?""",
            (int(session_id), int(limit)),
        ).fetchall()
    finally:
        conn.close()
    out: List[Dict[str, Any]] = []
    for row in rows:
        extra = {}
        try:
            parsed = json.loads(row["extractions_json"] or "{}")
            if isinstance(parsed, dict):
                extra = parsed
        except (TypeError, ValueError):
            extra = {}
        out.append({
            "id": int(row["id"]),
            "content": str(row["content"] or ""),
            "witnesses": _loads(row["witnesses_json"]),
            "turn_number": int(row["turn_number"] or 0),
            "signature": str(extra.get("signature") or ""),
        })
    return out


def witnessed_event_lines(context: Optional[dict], scene_names: Sequence[str]) -> List[str]:
    sid = _session_id(context)
    if sid is None:
        return []
    try:
        rows = recent_world_events(sid, limit=40)
    except Exception:
        return []
    return select_witnessed(rows, scene_names, limit=2)


def witnessed_section(context: Optional[dict], scene_names: Sequence[str]) -> str:
    lines = witnessed_event_lines(context, scene_names)
    if not lines:
        return ""
    body = "\n".join(f"- {line}" for line in lines)
    return (
        "[WITNESSED]\n"
        "Only the people named as able to speak of a beat can bring it up.\n"
        + body
    )


def add_event_witness(event_id: int, name: str) -> List[str]:
    """Record that someone was later told. Empty when the row is not a world event."""
    from engine.memory.schema import ensure_schema, owned_write_conn

    label = str(name or "").strip()
    if not label:
        return []
    ensure_schema()
    with owned_write_conn() as db:
        row = db.execute(
            "SELECT witnesses_json, type FROM events WHERE id = ?",
            (int(event_id),),
        ).fetchone()
        if row is None or str(row["type"] or "") != "world_event":
            return []
        merged = normalize_witness_names(_loads(row["witnesses_json"]) + [label])
        db.execute(
            "UPDATE events SET witnesses_json = ? WHERE id = ?",
            (json.dumps(merged), int(event_id)),
        )
        return merged
