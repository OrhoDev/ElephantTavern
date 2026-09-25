"""Analyst complete_agenda → session state + milestone."""

from __future__ import annotations

from engine.agenda_manager import (
    complete_session_agenda,
    get_session_agendas,
    hydrate_session_agendas,
    seed_entity_agendas,
)
from engine.ese_apply import apply_ese_ops
from engine.memory.identity import ensure_memory_event_id
from engine.memory_store import _connect, create_entity, ensure_schema


def test_apply_complete_agenda_writes_milestone():
    ensure_schema()
    eid = create_entity("Baki", "character", world_id="baki_world")
    seed_entity_agendas(
        eid,
        [{"goal": "Surpass father", "priority": 5, "agenda_key": "surpass_father"}],
    )
    context = {
        "world": "baki_world",
        "memory_session_id": "baki-mem-1",
        "turn_count": 2,
        "characters": [{"name": "Baki"}],
    }
    sid = int(ensure_memory_event_id(context))
    hydrate_session_agendas(sid, "baki_world")

    change = {
        "type": "complete_agenda",
        "entity": "Baki",
        "agenda_key": "surpass_father",
        "confidence": 0.9,
        "committed": True,
        "_entity_id": eid,
    }
    apply_ese_ops(
        [change],
        context,
        session_id=sid,
        turn_number=2,
        persist_changes=True,
    )

    rows = get_session_agendas(sid, "baki_world", include_done=True)
    assert rows[0]["status"] == "done"

    conn = _connect()
    try:
        row = conn.execute(
            """
            SELECT content FROM events
            WHERE session_id = ? AND type = 'milestone' AND turn_number = 2
            """,
            (sid,),
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert "Surpass father" in row["content"]

    apply_ese_ops(
        [dict(change)],
        context,
        session_id=sid,
        turn_number=3,
        persist_changes=True,
    )
    conn = _connect()
    try:
        count = conn.execute(
            """
            SELECT COUNT(*) AS n FROM events
            WHERE session_id = ? AND type = 'milestone' AND content LIKE '%Surpass father%'
            """,
            (sid,),
        ).fetchone()["n"]
    finally:
        conn.close()
    assert int(count) == 1
