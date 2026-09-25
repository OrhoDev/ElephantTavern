"""Session-scoped agenda arcs (templates + per-save state)."""

from __future__ import annotations

import pytest

from engine.agenda_manager import (
    backfill_agenda_keys_for_world,
    complete_session_agenda,
    get_active_agendas,
    get_session_agendas,
    hydrate_session_agendas,
    normalize_character_agendas,
    purge_agenda_state_after_turn,
    seed_agendas_from_characters,
    seed_entity_agendas,
    slugify_agenda_key,
)
from engine.memory.identity import ensure_memory_event_id
from engine.memory_store import _connect, create_entity, ensure_schema, get_entity_id_by_name


def test_normalize_character_agendas_from_structured_rows():
    rows = normalize_character_agendas(
        {
            "agendas": [
                {
                    "goal": "Pay the toll",
                    "priority": 4,
                    "blocking_condition": "needs papers",
                    "agenda_key": "pay_toll",
                    "requires_agenda_key": "get_papers",
                },
                {"goal": "", "priority": 2},
            ]
        }
    )
    assert len(rows) == 1
    assert rows[0]["goal"] == "Pay the toll"
    assert rows[0]["agenda_key"] == "pay_toll"
    assert rows[0]["requires_agenda_key"] == "get_papers"


def test_normalize_character_agendas_hydrates_legacy_goals():
    rows = normalize_character_agendas({"goals": ["Escort the convoy", "  ", "Find Ren"]})
    assert [r["goal"] for r in rows] == ["Escort the convoy", "Find Ren"]
    assert rows[0]["agenda_key"] == slugify_agenda_key("Escort the convoy")


def test_seed_entity_agendas_idempotent_and_backfills_key():
    ensure_schema()
    eid = create_entity("AgendaSeedNpc", "character", world_id="world_a")
    created = seed_entity_agendas(
        eid,
        [{"goal": "Recover the ledger", "priority": 3, "agenda_key": "recover_ledger"}],
    )
    assert created == 1
    again = seed_entity_agendas(
        eid,
        [{"goal": "Recover the ledger", "priority": 5}],
    )
    assert again == 0

    conn = _connect()
    try:
        row = conn.execute(
            "SELECT agenda_key, priority FROM agendas WHERE entity_id = ? AND goal = ?",
            (eid, "Recover the ledger"),
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert row["agenda_key"] == "recover_ledger"
    assert int(row["priority"]) == 3


def test_hydrate_and_complete_session_agenda():
    ensure_schema()
    eid = create_entity("ArcNpc", "character", world_id="arc_world")
    seed_entity_agendas(
        eid,
        [{"goal": "First step", "priority": 3, "agenda_key": "step_one"}],
    )
    ctx = {"world": "arc_world", "memory_session_id": "arc-session-1"}
    sid = int(ensure_memory_event_id(ctx))
    hydrate_session_agendas(sid, "arc_world")
    active = get_session_agendas(sid, "arc_world")
    assert len(active) == 1
    assert active[0]["status"] == "active"

    goal = complete_session_agenda(sid, eid, "step_one", 3, world_id="arc_world")
    assert goal == "First step"
    again = complete_session_agenda(sid, eid, "step_one", 4, world_id="arc_world")
    assert again is None

    done_rows = get_session_agendas(sid, "arc_world", include_done=True)
    assert done_rows[0]["status"] == "done"


def test_backfill_agenda_keys_for_legacy_rows():
    ensure_schema()
    eid = create_entity("LegacyNpc", "character", world_id="legacy_world")
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO agendas (entity_id, goal, priority, progress, created_at, agenda_key)
            VALUES (?, ?, 3, 0.0, 0, NULL)
            """,
            (eid, "Recover the ancient blade"),
        )
        conn.commit()
    finally:
        conn.close()
    n = backfill_agenda_keys_for_world("legacy_world")
    assert n >= 1
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT agenda_key FROM agendas WHERE entity_id = ? AND goal = ?",
            (eid, "Recover the ancient blade"),
        ).fetchone()
    finally:
        conn.close()
    assert row["agenda_key"] == slugify_agenda_key("Recover the ancient blade")


def test_hydrate_session_agendas_is_idempotent():
    ensure_schema()
    eid = create_entity("HydrateNpc", "character", world_id="hydr_world")
    seed_entity_agendas(eid, [{"goal": "One goal", "priority": 3, "agenda_key": "one"}])
    sid = 424242
    first = hydrate_session_agendas(sid, "hydr_world")
    second = hydrate_session_agendas(sid, "hydr_world")
    assert first >= 1
    assert second == 0
    conn = _connect()
    try:
        count = conn.execute(
            "SELECT COUNT(*) AS n FROM agenda_session_state WHERE session_id = ?",
            (sid,),
        ).fetchone()["n"]
    finally:
        conn.close()
    assert int(count) == 1


def test_allowlist_scoped_to_named_entities():
    ensure_schema()
    eid_on = create_entity("OnScreen", "character", world_id="allow_world")
    eid_off = create_entity("OffScreen", "character", world_id="allow_world")
    seed_entity_agendas(eid_on, [{"goal": "Visible", "priority": 3, "agenda_key": "vis"}])
    seed_entity_agendas(eid_off, [{"goal": "Hidden", "priority": 3, "agenda_key": "hid"}])
    sid = 515151
    hydrate_session_agendas(sid, "allow_world")
    from engine.agenda_manager import complete_agenda_allowlist

    scoped = complete_agenda_allowlist(sid, "allow_world", ["OnScreen"])
    assert ("onscreen", "vis") in scoped
    assert ("offscreen", "hid") not in scoped


def test_prereq_hides_chained_goal_until_first_done():
    ensure_schema()
    eid = create_entity("ChainNpc", "character", world_id="chain_world")
    seed_entity_agendas(
        eid,
        [
            {"goal": "Train basics", "priority": 3, "agenda_key": "train"},
            {
                "goal": "Win the match",
                "priority": 4,
                "agenda_key": "win_match",
                "requires_agenda_key": "train",
            },
        ],
    )
    ctx = {"world": "chain_world", "memory_session_id": "chain-sess"}
    sid = int(ensure_memory_event_id(ctx))
    hydrate_session_agendas(sid, "chain_world")

    visible = get_session_agendas(sid, "chain_world")
    keys = {r["agenda_key"] for r in visible}
    assert keys == {"train"}

    complete_session_agenda(sid, eid, "train", 1, world_id="chain_world")
    visible = get_session_agendas(sid, "chain_world")
    keys = {r["agenda_key"] for r in visible}
    assert keys == {"win_match"}

    from engine.agenda_manager import active_agendas_for_extractor, complete_agenda_allowlist

    allow = complete_agenda_allowlist(sid, "chain_world", ["ChainNpc"])
    assert ("chainnpc", "win_match") in allow
    assert ("chainnpc", "train") not in allow
    extract_rows = active_agendas_for_extractor(sid, "chain_world", ["ChainNpc"])
    assert {r["agenda_key"] for r in extract_rows} == {"win_match"}


def test_purge_reverts_done_after_rewind_turn():
    ensure_schema()
    eid = create_entity("RewindNpc", "character", world_id="rew_world")
    seed_entity_agendas(eid, [{"goal": "Finish", "priority": 3, "agenda_key": "finish"}])
    ctx = {"world": "rew_world", "memory_session_id": "rew-sess"}
    sid = int(ensure_memory_event_id(ctx))
    hydrate_session_agendas(sid, "rew_world")
    complete_session_agenda(sid, eid, "finish", 5, world_id="rew_world")
    purge_agenda_state_after_turn(sid, 4)
    rows = get_session_agendas(sid, "rew_world", include_done=True)
    assert rows[0]["status"] == "active"


def test_get_active_agendas_scoped_by_world():
    ensure_schema()
    eid_a = create_entity("WorldA Npc", "character", world_id="world_a")
    eid_b = create_entity("WorldB Npc", "character", world_id="world_b")
    seed_entity_agendas(eid_a, [{"goal": "Goal A", "priority": 3, "agenda_key": "goal_a"}])
    seed_entity_agendas(eid_b, [{"goal": "Goal B", "priority": 3, "agenda_key": "goal_b"}])

    ctx = {"world": "world_a", "memory_session_id": "scoped-sess"}
    scoped = get_active_agendas("scoped-sess", world_id="world_a", context=ctx)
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
