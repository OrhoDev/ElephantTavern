"""Authored lore, NCE search, a save milestone, and the ignored world overlay in one pass."""

import json

from engine.memory.identity import normalize_memory_event_id
from engine.memory.retrieval_bm25 import search_events_bm25
from engine.memory_store import (
    get_active_attributes,
    get_entity_id_by_name,
    log_event,
    sync_world_rules_to_db,
)
from engine.nce.engine import NceEngine
from engine.nce.session_overrides import apply_lore_mutes, muted_entry_ids
from engine.state_manager import StateManager


def test_lore_write_search_and_save_fact_stay_on_their_shelves(tmp_path):
    world = tmp_path / "lorekeep"
    world.mkdir()
    setting = "A fortified hub on a dead volcano. Trade runs on ember-salt."
    factions = "Ash Guild officers wear gray sashes. Exile strips the license."
    church = "Cinder Church healers deny ash-lung and work for donations."
    (world / "world.json").write_text(
        json.dumps({"setting": setting, "factions": factions}),
        encoding="utf-8",
    )
    lorebooks = world / "lorebooks"
    lorebooks.mkdir()
    (lorebooks / "church.json").write_text(
        json.dumps(
            {
                "character_key": "church",
                "entries": [
                    {
                        "id": "lore:cinder_church",
                        "keys": ["cinder church", "ash-lung"],
                        "content": church,
                        "constant": False,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    engine = NceEngine.recompile(world)
    try:
        faction_ids = [e.id for e in engine.entries if e.source == "world:factions"]
        assert faction_ids
        direct = engine.fts.query_entries("gray sashes exile", limit=8)
        assert faction_ids[0] in {eid for eid, _score in direct}

        shown = engine.run_turn(
            history=[],
            scene="Crossing Gate",
            extras=["Tell me about the factions and the Cinder Church."],
        )
        blob = f"{shown.world_block}\n{shown.immediate_block}"
        assert "dead volcano" in blob
        assert "gray sashes" in blob
        assert "deny ash-lung" in blob

        ctx = {}
        apply_lore_mutes(ctx, ["lore:cinder_church"], 2, reason="The Church collapsed.")
        muted = engine.run_turn(
            history=[],
            scene="Crossing Gate",
            extras=["What does the Cinder Church say about ash-lung?"],
            muted_entry_ids=muted_entry_ids(ctx),
        )
        muted_blob = f"{muted.world_block}\n{muted.immediate_block}"
        assert "deny ash-lung" not in muted_blob
        assert "dead volcano" in muted_blob
        assert "lore:cinder_church" in (muted.debug.get("muted_entries") or [])
    finally:
        engine.fts.close()

    synced = sync_world_rules_to_db(
        {"setting": setting, "factions": factions},
        world_id="lorekeep_world",
    )
    assert synced >= 2
    eid = get_entity_id_by_name("lorekeep_world", world_id="lorekeep_world")
    assert eid is not None
    attrs = get_active_attributes(int(eid))
    assert attrs.get("world.factions") == factions
    assert attrs.get("world.setting") == setting

    sid = normalize_memory_event_id("lorekeep-save")
    milestone = "The Ash Guild exiled Mara at the Gate. Token lorekeepexile."
    assert log_event(sid, 3, "milestone", milestone, is_milestone=True)
    hits = search_events_bm25("lorekeepexile", session_id=sid, limit=5)
    assert hits
    assert any("lorekeepexile" in str(hit.get("content") or "") for hit in hits)
    assert any(str(hit.get("type") or "") == "milestone" for hit in hits)

    sm = StateManager(world_name="standalone", enable_retriever=False)
    sm.characters["mara"] = {
        "name": "Mara",
        "state": {"unlocked_techniques": ["pack_only"]},
    }
    from engine.memory.schema import get_db_connection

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
            (
                "standalone",
                json.dumps(
                    {
                        "character_overrides": {
                            "mara": {"unlocked_techniques": ["overlay_tech"], "form": "titan"}
                        },
                        "dead_characters": ["mara"],
                    }
                ),
                "2020-01-01T00:00:00",
            ),
        )
        conn.commit()
    finally:
        conn.close()
    loaded = sm.get_character("Mara")
    assert loaded["state"]["unlocked_techniques"] == ["pack_only"]
    assert loaded["state"].get("form") != "titan"
