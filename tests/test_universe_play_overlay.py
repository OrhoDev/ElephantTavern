"""Play facts stay on the save. A leftover world_play_state row is not a character source."""

import json

from engine.chat import handle_command
from engine.context import create_context
from engine.memory.schema import ensure_schema, get_db_connection
from engine.state_manager import StateManager


def _play_rows():
    ensure_schema()
    conn = get_db_connection()
    try:
        return [
            (row["world"], row["state_json"])
            for row in conn.execute(
                "SELECT world, state_json FROM world_play_state ORDER BY world"
            ).fetchall()
        ]
    finally:
        conn.close()


def test_character_load_ignores_world_play_state():
    ensure_schema()
    payload = json.dumps(
        {
            "character_overrides": {
                "ren_carver": {"unlocked_techniques": ["overlay_tech"], "form": "titan"},
            },
            "relationship_updates": {"ren_carver": {"Mira": "ex"}},
            "dead_characters": ["ren_carver"],
        }
    )
    conn = get_db_connection()
    try:
        conn.execute(
            """
            INSERT INTO world_play_state (world, state_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(world) DO UPDATE SET
                state_json = excluded.state_json,
                updated_at = excluded.updated_at
            """,
            ("standalone", payload, "2020-01-01T00:00:00"),
        )
        conn.commit()
    finally:
        conn.close()

    sm = StateManager(world_name="standalone", enable_retriever=False)
    sm.characters["ren_carver"] = {
        "name": "Ren Carver",
        "state": {"unlocked_techniques": ["pack_only"]},
    }
    char = sm.get_character("Ren Carver")
    state = char["state"]
    assert state["unlocked_techniques"] == ["pack_only"]
    assert state.get("form") != "titan"
    assert "Mira" not in (state.get("relationships") or {})


def test_dead_does_not_write_world_play_state():
    sm = StateManager(world_name="standalone", enable_retriever=False)
    kim = {
        "name": "Ren Carver",
        "character_id": "ren_carver",
        "state": {
            "stats": {"hp": 100, "max_hp": 100},
            "conditions": [],
        },
    }
    context = create_context(
        state_manager=sm,
        characters=[kim],
        user_character="someone_else",
        scene="The pit",
        mode="api",
    )
    before = _play_rows()
    events = []
    handle_command("/dead Ren Carver", context, events)
    assert kim["state"]["stats"]["hp"] == 0
    assert "Incapacitated" in kim["state"]["conditions"]
    assert kim not in context["characters"]
    assert events and "defeated" in events[0]["text"]
    assert _play_rows() == before
