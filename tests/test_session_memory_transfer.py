"""Session JSON 1.2 memory graph round-trip, new ids, overwrite, 1.1 fallback."""

from __future__ import annotations

import json
from datetime import datetime

import pytest

from engine.context.session_persist import export_session, import_session
from engine.memory.policy import enable_event_sourced_mode
from engine.memory.replay import write_checkpoint
from engine.memory.retrieval import filter_episodic_hits_for_prompt, retrieve_memory_context
from engine.memory.schema import _connect
from engine.memory_store import (
    create_entity,
    get_active_relations,
    log_event,
    normalize_memory_event_id,
    replace_turn_episodic_event,
    resolve_memory_event_id,
    set_relation,
)
from engine.session_store import persist_session
import engine.session_store as session_store

TURN_QUOTE = "Player: I bought the river-mint tea.\nNarrator: Ren took the cup without thanking him."
OATH = "Crossing Gate coffee betrayal oath sealed the pact"
MEMO = "Talks too much, but at least he bought the river-mint tea."


def _pkg(session_id: str, ctx: dict, turn_log: list) -> dict:
    return {
        "metadata": {
            "session_id": session_id,
            "world": "scenario_world",
            "label": session_id,
            "created_at": datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
            "parent_session_id": "parent-save",
            "fork_turn_number": 2,
            "is_branch": True,
        },
        "context": ctx,
        "turn_log": turn_log,
    }


def _kitchen_save(save_id: str = "graph-kitchen"):
    ctx = {
        "memory_session_id": save_id,
        "world": "scenario_world",
        "scene": "Kitchen",
        "user_character": "jordan",
        "user_character_label": "Jordan Reed",
        "characters": [
            {"name": "Jordan Reed", "character_id": "jordan"},
            {"name": "Ren Carver", "character_id": "ren"},
        ],
        "turn_count": 4,
    }
    enable_event_sourced_mode(ctx)
    sid = normalize_memory_event_id(save_id, ctx)
    ren = create_entity("Ren Carver", "character", world_id="scenario_world")
    jordan = create_entity("Jordan Reed", "character", world_id="scenario_world")
    set_relation(
        ren,
        "tolerates",
        jordan,
        strength=0.7,
        valence="complex",
        memo=MEMO,
        session_id=sid,
    )
    log_event(sid, 4, "milestone", OATH, is_milestone=True, witnesses=["Ren Carver", "Jordan Reed"])
    replace_turn_episodic_event(sid, 4, TURN_QUOTE, witnesses=["Ren Carver", "Jordan Reed"])
    write_checkpoint(ctx, turn_number=4)
    persist_session(
        _pkg(
            save_id,
            ctx,
            [
                {
                    "turn": 4,
                    "user_input": "I bought the river-mint tea",
                    "panels": [{"type": "narration", "text": "Ren took the cup without thanking him."}],
                }
            ],
        )
    )
    return save_id, sid, ctx


def test_graph_round_trip_new_ids_keep_turn_memo_checkpoint():
    save_id, orig_sid, _ctx = _kitchen_save()
    exported = export_session(save_id)
    assert (exported.get("export_info") or {}).get("format_version") == "1.2"
    assert (exported.get("memory_graph") or {}).get("events")
    first = import_session(exported)
    second = import_session(exported)
    new_id = first["session_id"]
    assert new_id != save_id
    assert second["session_id"] != new_id
    assert first.get("memory_imported") is True
    loaded = export_session(new_id)
    assert loaded is not None
    assert not (loaded.get("metadata") or {}).get("parent_session_id")
    orig_hits = retrieve_memory_context(
        "Crossing Gate coffee betrayal oath",
        session_id=orig_sid,
        include_graph=False,
        total_limit=5,
        limit_per_source=5,
        scene_names=["Ren Carver", "Jordan Reed"],
    )
    assert "river-mint tea" in " ".join(str(h.get("content") or "") for h in orig_hits)
    new_ctx = loaded["context"]
    new_sid = resolve_memory_event_id(new_ctx)
    assert new_sid != orig_sid
    new_hits = retrieve_memory_context(
        "Crossing Gate coffee betrayal oath",
        session_id=new_sid,
        include_graph=False,
        total_limit=5,
        limit_per_source=5,
        scene_names=["Ren Carver", "Jordan Reed"],
    )
    injectable = filter_episodic_hits_for_prompt(new_hits)
    assert 4 in injectable
    assert "river-mint tea" in injectable[4]["content"]
    assert "betrayal oath" not in injectable[4]["content"]
    rels = get_active_relations(new_sid)
    assert any(str(r.get("memo") or "") == MEMO for r in rels)
    conn = _connect()
    try:
        ck = conn.execute(
            "SELECT turn_number FROM checkpoints WHERE session_id = ?",
            (new_sid,),
        ).fetchall()
    finally:
        conn.close()
    assert any(int(r["turn_number"]) == 4 for r in ck)


def test_import_v11_without_graph_seeds_turns():
    pkg = {
        "metadata": {"session_id": "v11-save", "world": "standalone", "label": "Nyx"},
        "context": {
            "memory_session_id": "v11-mem",
            "user_character_label": "Jordan",
            "characters": [
                {"name": "Jordan", "character_id": "jordan"},
                {"name": "Nyx", "character_id": "nyx"},
            ],
            "scene": "Alley",
        },
        "turn_log": [
            {
                "turn": 1,
                "user_input": "Just passing through.",
                "panels": [{"type": "dialogue", "text": 'Nyx: "Papers, then."'}],
            }
        ],
        "export_info": {"engine": "ElephantTavern", "format_version": "1.1"},
    }
    result = import_session(pkg)
    sid = result["session_id"]
    assert sid != "v11-save"
    exported = export_session(sid)
    mem_sid = resolve_memory_event_id(exported["context"])
    hits = retrieve_memory_context(
        "Papers then",
        session_id=mem_sid,
        include_graph=False,
        total_limit=5,
        limit_per_source=5,
        scene_names=["Nyx", "Jordan"],
    )
    assert 1 in filter_episodic_hits_for_prompt(hits)


def test_overwrite_replaces_session_turns_and_events():
    save_id = "overwrite-me"
    ctx = {
        "memory_session_id": save_id,
        "world": "standalone",
        "scene": "Alley",
        "user_character_label": "Jordan",
        "characters": [
            {"name": "Jordan", "character_id": "jordan"},
            {"name": "Nyx", "character_id": "nyx"},
        ],
    }
    enable_event_sourced_mode(ctx)
    persist_session(
        {
            "metadata": {"session_id": save_id, "world": "standalone", "label": "old"},
            "context": ctx,
            "turn_log": [
                {"turn": 1, "user_input": "Hi", "panels": [{"type": "narration", "text": "Nyx waved."}]},
                {"turn": 2, "user_input": "Bye", "panels": [{"type": "narration", "text": "Nyx left."}]},
            ],
        }
    )
    incoming = {
        "metadata": {"session_id": save_id, "world": "standalone", "label": "new"},
        "context": dict(ctx),
        "turn_log": [
            {
                "turn": 1,
                "user_input": "Just passing through.",
                "panels": [{"type": "dialogue", "text": 'Nyx: "Papers, then."'}],
            }
        ],
    }
    result = import_session(incoming, overwrite=True)
    assert result["session_id"] == save_id
    conn = session_store._connect()
    try:
        rows = conn.execute(
            "SELECT turn_no FROM session_turns WHERE session_id = ? ORDER BY turn_no",
            (save_id,),
        ).fetchall()
    finally:
        conn.close()
    turns = [int(r["turn_no"]) for r in rows]
    assert turns == [1]
    with pytest.raises(ValueError, match="not found"):
        import_session(
            {
                "metadata": {"session_id": "does-not-exist"},
                "context": {},
                "turn_log": [],
            },
            overwrite=True,
        )


def test_reached_goals_and_set_aside_facts_travel_with_the_chat():
    from engine.agenda_manager import complete_session_agenda, get_session_agendas, hydrate_session_agendas, seed_entity_agendas
    from engine.memory.archive import dismiss_archive_item, list_archive, write_analyst_archive
    from engine.memory.transfer import apply_session_memory_graph, dump_session_memory_graph

    ctx = {"world": "scenario_world", "memory_session_id": "goals-here", "turn_count": 4}
    sid = resolve_memory_event_id(ctx) or normalize_memory_event_id("goals-here", ctx)
    ren = create_entity("Ren Carver", "character", world_id="scenario_world")
    seed_entity_agendas(ren, [{"goal": "Find the ledger", "agenda_key": "ledger"}, {"goal": "Pay Kesh", "agenda_key": "kesh"}])
    hydrate_session_agendas(sid, "scenario_world")
    assert complete_session_agenda(sid, ren, "ledger", 3, world_id="scenario_world")
    write_analyst_archive(sid, 2, [{"type": "attribute", "entity": "Ren Carver", "attribute": n, "new_value": "x"} for n in "ab"])
    assert dismiss_archive_item(ctx, source_session_id=sid, source_turn=2, ordinal=0)["status"] != "error"
    log_event(sid, 3, "turn", TURN_QUOTE)

    copy = {"world": "scenario_world", "memory_session_id": "goals-there"}
    new = normalize_memory_event_id("goals-there", copy)
    hydrate_session_agendas(new, "scenario_world")
    apply_session_memory_graph(copy, json.loads(json.dumps(dump_session_memory_graph(ctx))))

    def goals(of):
        return [(g["agenda_key"], g["status"], g["resolved_turn"]) for g in get_session_agendas(of, "scenario_world", include_done=True)]

    def aside(of):
        return [(i["source_turn"], i["ordinal"], i["status"], i["payload"]) for i in list_archive([(of, 0, 9)], decided_on_session=of, pending_only=False)]

    assert new != sid and goals(new) == goals(sid) and ("ledger", "done", 3) in goals(new)
    assert aside(new) == aside(sid) and [row[2] for row in aside(new)] == ["dismissed", "pending"]
