"""Episodic memory commits only on finalized turns (history commit)."""

from engine.context.runtime import commit_pending_turn_to_history, set_pending_turn
from engine.memory_store import ensure_memory_event_id, get_db_connection


def _episodic_rows(ctx, *, turn: int | None = None):
    eid = ensure_memory_event_id(ctx)
    conn = get_db_connection()
    try:
        if turn is None:
            rows = conn.execute(
                "SELECT content, turn_number, type FROM events WHERE session_id = ? AND type = 'turn' ORDER BY id",
                (eid,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT content, turn_number, type FROM events WHERE session_id = ? AND type = 'turn' AND turn_number = ?",
                (eid, int(turn)),
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _ctx(session_id: str = "test_episodic_commit"):
    ctx = {
        "scene": "Apartment",
        "history": [],
        "max_his_size": 20,
        "turn_count": 2,
        "memory_session_id": session_id,
        "characters": [{"name": "Ren Carver", "state": {}}],
        "user_character": "jordan_reed",
        "systems": {"memory": True},
        "state_manager": type("SM", (), {"config": {}})(),
    }
    ensure_memory_event_id(ctx)
    return ctx


def test_episodic_not_written_until_commit():
    ctx = _ctx("test_episodic_pending_only")
    set_pending_turn(
        ctx,
        "Let's go.",
        "Ren grabs her keys.",
        turn_number=1,
        witnesses=["Ren Carver", "Jordan Reed"],
    )
    assert not ctx.get("history")
    assert _episodic_rows(ctx) == []


def test_episodic_written_on_history_commit_replaces_regen():
    ctx = _ctx("test_episodic_commit_replace")

    set_pending_turn(ctx, "Crossing Gate?", "Draft A narration.", turn_number=1)
    set_pending_turn(ctx, "Crossing Gate?", "Draft B narration.", turn_number=1)
    commit_pending_turn_to_history(ctx)

    turn_one = _episodic_rows(ctx, turn=1)
    assert len(turn_one) == 1
    assert "Draft B" in str(turn_one[0].get("content") or "")


def test_episodic_skips_empty_narration():
    ctx = _ctx("test_episodic_skip_empty")
    set_pending_turn(ctx, "Hello?", "(No narration block returned.)", turn_number=1)
    assert commit_pending_turn_to_history(ctx) is True
    assert _episodic_rows(ctx) == []
