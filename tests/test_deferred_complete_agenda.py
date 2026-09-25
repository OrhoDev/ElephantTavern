"""complete_agenda must survive deferred analyst (RAM apply + persist_applied_ese_ops)."""

from __future__ import annotations

from engine.agenda_manager import get_session_agendas, hydrate_session_agendas, seed_entity_agendas
from engine.ese_apply import apply_ese_ops, persist_applied_ese_ops
from engine.memory.identity import ensure_memory_event_id
from engine.memory_store import create_entity, ensure_schema


def test_deferred_apply_then_persist_completes_agenda(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()

    eid = create_entity("Hero", "character", world_id="defer_world")
    seed_entity_agendas(
        eid,
        [{"goal": "Win the duel", "priority": 5, "agenda_key": "win_duel"}],
    )
    context = {
        "world": "defer_world",
        "memory_session_id": "defer-agenda-1",
        "turn_count": 3,
        "characters": [{"name": "Hero"}],
        "combat_active": False,
    }
    sid = int(ensure_memory_event_id(context))
    hydrate_session_agendas(sid, "defer_world")

    committed = {
        "type": "complete_agenda",
        "entity": "Hero",
        "agenda_key": "win_duel",
        "confidence": 0.9,
        "committed": True,
        "_entity_id": eid,
    }
    ese_out = apply_ese_ops(
        [committed],
        context,
        session_id=sid,
        turn_number=3,
        persist_changes=False,
    )
    persist_applied_ese_ops(
        ese_out,
        context,
        session_id=sid,
        turn_number=3,
    )

    rows = get_session_agendas(sid, "defer_world", include_done=True)
    assert rows[0]["status"] == "done"
