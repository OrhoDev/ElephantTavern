"""The player corrects what the narrator remembers: reword a note, forget it, or forget a scene.

A correction lives on the turn's ``event_notes`` rows. It goes when the turn is replaced,
and a branch takes its own copy, so fixing one chat never changes another.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence, Set

from engine.memory.schema import get_db_connection

# An empty note row with this model marks a scene the player told us to forget.
HIDDEN = "hidden"
_MAX_CHARS = 300


def _ids(values: Iterable[Any]) -> List[int]:
    return list(dict.fromkeys(int(v) for v in values))[:200]


def memory_state(session_id: int, note_ids: Sequence[int], event_ids: Sequence[int]) -> Dict[str, Any]:
    """How these notes and scenes stand now. Ids from another chat are left out."""
    notes, events = _ids(note_ids), _ids(event_ids)
    conn = get_db_connection()
    try:
        note_rows = conn.execute(
            f"""
            SELECT n.id, n.content, n.edited FROM event_notes n JOIN events e ON e.id = n.event_id
            WHERE e.session_id = ? AND n.model != ? AND n.id IN ({",".join("?" * len(notes))})
            """,
            (int(session_id), HIDDEN, *notes),
        ).fetchall()
        event_rows = conn.execute(
            f"""
            SELECT e.id, EXISTS (SELECT 1 FROM event_notes n WHERE n.event_id = e.id AND n.model = ?) AS hidden
            FROM events e WHERE e.session_id = ? AND e.type = 'turn' AND e.id IN ({",".join("?" * len(events))})
            """,
            (HIDDEN, int(session_id), *events),
        ).fetchall()
    finally:
        conn.close()
    return {
        "notes": {str(r["id"]): {"text": r["content"], "edited": bool(r["edited"])} for r in note_rows},
        "scenes": {str(r["id"]): {"forgotten": bool(r["hidden"])} for r in event_rows},
    }


def fix_note(session_id: int, note_id: int, text: str, config: Optional[dict] = None) -> bool:
    """Reword one note. Empty text forgets it. The row stays, so it is not written again."""
    from engine.memory.retrieval import embed_text_with_meta
    from engine.memory.vec_index import pack_f32

    text = " ".join(str(text or "").split())[:_MAX_CHARS]
    blob, model = b"", ""
    if text:
        vector, name = embed_text_with_meta(text, config, purpose="document")
        if vector:  # without one, the next pass over the notes fills it in
            blob, model = pack_f32(vector), name
    conn = get_db_connection()
    try:
        with conn:
            changed = conn.execute(
                """
                UPDATE event_notes SET content = ?, embedding = ?, model = ?, edited = 1,
                       about = CASE WHEN ? = '' THEN '' ELSE about END
                WHERE id = ? AND model != ? AND event_id IN (SELECT id FROM events WHERE session_id = ?)
                """,
                (text, blob, model, text, int(note_id), HIDDEN, int(session_id)),
            ).rowcount
        return bool(changed)
    finally:
        conn.close()


def forget_scene(session_id: int, event_id: int, forgotten: bool = True) -> bool:
    """Stop bringing an old scene back, with everything noted about it. Can be undone."""
    conn = get_db_connection()
    try:
        with conn:
            if not conn.execute(
                "SELECT 1 FROM events WHERE id = ? AND session_id = ? AND type = 'turn'",
                (int(event_id), int(session_id)),
            ).fetchone():
                return False
            conn.execute("DELETE FROM event_notes WHERE event_id = ? AND model = ?", (int(event_id), HIDDEN))
            if forgotten:
                conn.execute(
                    "INSERT INTO event_notes (event_id, content, embedding, model, about, edited) VALUES (?, '', X'', ?, '', 1)",
                    (int(event_id), HIDDEN),
                )
        return True
    finally:
        conn.close()


def forgotten_turns(session_id: Optional[int], session_scope: Sequence[Any] | None = None) -> Set[int]:
    from engine.memory.retrieval_bm25 import _session_scope_clause

    scope_sql, scope_params = _session_scope_clause(session_id, session_scope)
    if not scope_sql:
        return set()
    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"SELECT e.turn_number FROM event_notes n JOIN events e ON e.id = n.event_id WHERE n.model = ? {scope_sql}",
            (HIDDEN, *scope_params),
        ).fetchall()
        return {int(row[0]) for row in rows if row[0] is not None}
    finally:
        conn.close()


def corrections(event_ids: Iterable[Any]) -> Dict[int, List[str]]:
    """What the player reworded about these scenes. The scene's own text still says the old thing."""
    ids = _ids(v for v in event_ids if v)
    if not ids:
        return {}
    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT event_id, content FROM event_notes
            WHERE edited = 1 AND content != '' AND event_id IN ({",".join("?" * len(ids))}) ORDER BY id
            """,
            ids,
        ).fetchall()
    finally:
        conn.close()
    out: Dict[int, List[str]] = {}
    for row in rows:
        out.setdefault(int(row["event_id"]), []).append(str(row["content"]))
    return out
