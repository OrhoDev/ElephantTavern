"""Agenda authoring, seeding, and world scoping."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from engine.agenda_manager import (
    get_active_agendas,
    normalize_character_agendas,
    seed_agendas_from_characters,
    seed_entity_agendas,
    tick_agendas,
)
from engine.memory_store import create_entity, ensure_schema, get_entity_id_by_name


def test_normalize_character_agendas_from_structured_rows():
    rows = normalize_character_agendas(
        {
            "agendas": [
                {"goal": "Pay the toll", "priority": 4, "blocking_condition": "needs papers"},
                {"goal": "", "priority": 2},
            ]
        }
    )
    assert len(rows) == 1
    assert rows[0]["goal"] == "Pay the toll"
    assert rows[0]["priority"] == 4
    assert rows[0]["blocking_condition"] == "needs papers"


def test_normalize_character_agendas_hydrates_legacy_goals():
    rows = normalize_character_agendas({"goals": ["Escort the convoy", "  ", "Find Ren"]})
    assert [r["goal"] for r in rows] == ["Escort the convoy", "Find Ren"]
    assert all(r["priority"] == 3 for r in rows)


def test_seed_entity_agendas_upserts_without_resetting_progress():
    ensure_schema()
    eid = create_entity("AgendaSeedNpc", "character", world_id="world_a")
    created = seed_entity_agendas(
        eid,
        [{"goal": "Recover the ledger", "priority": 3}],
    )
    assert created == 1

    from engine.memory_store import _connect

    conn = _connect()
    try:
        conn.execute(
            "UPDATE agendas SET progress = 0.42 WHERE entity_id = ? AND goal = ?",
            (eid, "Recover the ledger"),
        )
        conn.commit()
    finally:
        conn.close()

    again = seed_entity_agendas(
        eid,
        [{"goal": "Recover the ledger", "priority": 5}],
    )
    assert again == 0

    conn = _connect()
    try:
        row = conn.execute(
            "SELECT progress, priority FROM agendas WHERE entity_id = ? AND goal = ?",
            (eid, "Recover the ledger"),
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert float(row["progress"]) == pytest.approx(0.42)
    assert int(row["priority"]) == 3


def test_get_active_agendas_scoped_by_world():
    ensure_schema()
    eid_a = create_entity("WorldA Npc", "character", world_id="world_a")
    eid_b = create_entity("WorldB Npc", "character", world_id="world_b")
    seed_entity_agendas(eid_a, [{"goal": "Goal A", "priority": 3}])
    seed_entity_agendas(eid_b, [{"goal": "Goal B", "priority": 3}])

    scoped = get_active_agendas("session-1", world_id="world_a")
    goals = {row["goal"] for row in scoped}
    assert goals == {"Goal A"}


def test_seed_agendas_from_characters_uses_character_name():
    ensure_schema()
    create_entity("Jordan Reed", "character", world_id="ashfall")
    total = seed_agendas_from_characters(
        "ashfall",
        {
            "jordan": {
                "name": "Jordan Reed",
                "goals": ["Pay off the Guild toll"],
            }
        },
    )
    assert total == 1
    assert get_entity_id_by_name("Jordan Reed", world_id="ashfall")


def test_tick_agendas_uses_world_scoped_rows():
    ensure_schema()
    eid = create_entity("Offscreen Npc", "character", world_id="tick_world")
    seed_entity_agendas(eid, [{"goal": "Scout the ridge", "priority": 3}])

    other = create_entity("Other World Npc", "character", world_id="other_world")
    seed_entity_agendas(other, [{"goal": "Other goal", "priority": 3}])

    ask_fn = MagicMock(
        return_value=(
            '{"progress": 0.5, "is_resolved": false, "offscreen_event": null}',
            1,
            1,
            "ok",
        )
    )
    context = {
        "world": "tick_world",
        "event_log": [{"detail": "The party rested at the gate."}],
        "turn_count": 2,
        "characters": [{"name": "Player"}],
    }
    out = tick_agendas("mem-1", context, ask_fn)
    assert len(out) == 1
    assert out[0]["entity"] == "Offscreen Npc"
    assert out[0]["goal"] == "Scout the ridge"
    ask_fn.assert_called_once()
