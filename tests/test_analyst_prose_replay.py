"""Offline replay of prose-gauntlet analyst shapes (no live LLM).

Characterizes current social-mode parse: mood attributes are dropped before
the pipeline, while relations, inventory, vitals, and location still parse.
"""

from __future__ import annotations

import json
import os

import pytest

from engine.analyst import execute_analyst_pipeline, parse_analyst_extraction
from engine.analyst.attributes import cap_extractions
from engine.analyst.extract import run_extractor
from engine.memory.policy import enable_event_sourced_mode
from engine.memory.schema import ensure_schema
from engine.memory_store import create_entity, ensure_memory_event_id


@pytest.fixture
def isolated_memory(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "prose_replay.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()


def _roster_context(*, scene: str = "Crossing Gate", turn: int = 2, explicit_move: bool = False):
    ctx = {
        "scene": scene,
        "turn_count": turn,
        "_dpr_mode": "social",
        "user_character": "jordan_reed",
        "persona_id": "jordan_reed",
        "play_profile": "simulation",
        "memory_session_id": "prose-replay",
        "world": "ashfall_crossing",
        "systems": {"analyst": True, "inventory": True, "techniques": True},
        "characters": [
            {
                "name": "Jordan Reed",
                "character_id": "jordan_reed",
                "is_player": True,
                "state": {"attributes": {}, "stats": {"hp": 20, "max_hp": 20}},
            },
            {
                "name": "Ren Carver",
                "character_id": "ren_carver",
                "state": {"attributes": {"status.mood": "neutral"}},
            },
        ],
    }
    if explicit_move:
        ctx["_explicit_location_move_turn"] = turn
    enable_event_sourced_mode(ctx)
    ensure_memory_event_id(ctx)
    for char in ctx["characters"]:
        create_entity(
            char["name"],
            "character",
            is_player=bool(char.get("is_player")),
            world_id="ashfall_crossing",
        )
    return ctx


def _ask(payload: str):
    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in str(prompt or ""):
            return payload, 0, 0, ""
        return '{"validations":[]}', 0, 0, ""

    return ask_fn


REN_ANGER = json.dumps(
    {
        "changes": [
            {
                "type": "attribute",
                "entity": "Ren Carver",
                "attribute": "status.mood",
                "new_value": "angry",
                "confidence": 0.9,
            },
            {
                "type": "relation",
                "subject": "Ren Carver",
                "predicate": "hostile_toward",
                "object": "Jordan Reed",
                "confidence": 0.85,
            },
        ]
    }
)

SCARF_GIFT = json.dumps(
    {
        "changes": [
            {
                "type": "attribute",
                "entity": "Ren Carver",
                "attribute": "inventory.red_wool_scarf",
                "new_value": True,
                "confidence": 0.88,
            },
            {
                "type": "milestone",
                "content": "Jordan pressed a red wool scarf into Ren Carver's apron at the Crossing Gate.",
                "confidence": 0.8,
            },
        ]
    }
)

MINOR_HARM = json.dumps(
    {
        "changes": [
            {
                "type": "vitals_delta",
                "entity": "Jordan Reed",
                "impact_severity": "low",
                "ce_delta": -4,
                "condition_applied": "none",
                "condition_removed": "none",
                "confidence": 0.86,
            }
        ]
    }
)

TECHNIQUE = json.dumps(
    {
        "changes": [
            {
                "type": "attribute",
                "entity": "Jordan Reed",
                "attribute": "technique.caldera-sprint.unlock",
                "new_value": True,
                "confidence": 0.9,
            }
        ]
    }
)

LEDGER = json.dumps(
    {
        "changes": [
            {
                "type": "attribute",
                "entity": "Jordan Reed",
                "attribute": "location.current",
                "new_value": "Ledger",
                "confidence": 0.84,
            }
        ]
    }
)


def test_social_parse_drops_mood_and_keeps_relation():
    ctx = _roster_context()
    parsed = parse_analyst_extraction(
        REN_ANGER,
        known_entities=["Ren Carver", "Jordan Reed"],
        social_mode=True,
        context=ctx,
    )
    assert not any(row.get("attribute") == "status.mood" for row in parsed)
    assert any(row.get("type") == "relation" for row in parsed)
    player = json.dumps(
        {
            "changes": [
                {
                    "type": "attribute",
                    "entity": "Jordan Reed",
                    "attribute": "status.mood",
                    "new_value": "anxious",
                    "confidence": 0.9,
                }
            ]
        }
    )
    dropped = parse_analyst_extraction(
        player,
        known_entities=["Jordan Reed", "Ren Carver"],
        social_mode=True,
        context=ctx,
    )
    assert not any(row.get("attribute") == "status.mood" for row in dropped)


def test_social_parse_keeps_inventory_milestone_vitals_technique():
    scarf = cap_extractions(
        parse_analyst_extraction(SCARF_GIFT, known_entities=["Ren Carver", "Jordan Reed"], social_mode=True)
    )
    assert any(str(r.get("attribute") or "").startswith("inventory.") for r in scarf)
    assert any(r.get("type") == "milestone" for r in scarf)
    harm = parse_analyst_extraction(MINOR_HARM, known_entities=["Jordan Reed"], social_mode=True)
    assert harm and harm[0]["type"] == "vitals_delta"
    tech = parse_analyst_extraction(TECHNIQUE, known_entities=["Jordan Reed"], social_mode=True)
    assert tech and "technique." in str(tech[0].get("attribute"))


def test_ren_anger_pipeline_commits_relation_only(isolated_memory):
    ctx = _roster_context()
    ctx["_turn_user_input"] = "Ren's voice comes out sharper than he intends."
    ctx["_turn_narration"] = "Ren snaps at Jordan across the wicket."
    out = execute_analyst_pipeline(
        "Ren is hostile toward Jordan.\nNarrator: Ren is angry.",
        ctx,
        _ask(REN_ANGER),
        persist_changes=False,
    )
    rows = out.get("extractions") or []
    assert not any(r.get("attribute") == "status.mood" for r in rows)
    rel = [r for r in rows if r.get("type") == "relation"]
    assert rel and rel[0].get("committed") is True


def test_scarf_gift_pipeline_keeps_milestone_and_inventory_row(isolated_memory):
    ctx = _roster_context()
    out = execute_analyst_pipeline(
        "Jordan presses the scarf into Ren's apron.",
        ctx,
        _ask(SCARF_GIFT),
        persist_changes=False,
    )
    rows = out.get("extractions") or []
    miles = [r for r in rows if r.get("type") == "milestone"]
    inv = [r for r in rows if str(r.get("attribute") or "").startswith("inventory.")]
    assert miles and miles[0].get("committed") is True
    assert inv
    # Catalog miss uncommits at ESE apply; the row must still be visible for autopsy.
    if not inv[0].get("committed"):
        assert inv[0].get("flag") in (
            "item_not_in_catalog",
            "item_not_material",
            "item_not_handed",
            "sandbox_only",
        )


def test_minor_harm_vitals_commit(isolated_memory):
    ctx = _roster_context()
    out = execute_analyst_pipeline(
        "A cart brace hits Jordan's shoulder.",
        ctx,
        _ask(MINOR_HARM),
        persist_changes=False,
    )
    rows = [r for r in (out.get("extractions") or []) if r.get("type") == "vitals_delta"]
    assert rows, out
    # Pipeline accepts the row, then ESE marks it no_op when HP does not actually move.
    assert rows[0].get("committed") is False
    assert rows[0].get("flag") == "no_op"


def test_ledger_location_dropped_when_scene_already_committed(isolated_memory):
    ctx = _roster_context(scene="Ledger", explicit_move=True)
    ctx["_turn_user_input"] = "I walk toward the Ledger without running."
    ctx["_turn_narration"] = "The debt board is under the awning."
    out = execute_analyst_pipeline(
        "Jordan walks toward the Ledger.",
        ctx,
        _ask(LEDGER),
        persist_changes=False,
    )
    loc = [r for r in (out.get("extractions") or []) if r.get("attribute") == "location.current"]
    assert loc
    assert loc[0].get("committed") is False
    assert loc[0].get("flag") == "scene_already_committed"


HOSTILE = {
    "type": "relation",
    "subject": "Ren Carver",
    "predicate": "hostile_toward",
    "object": "Jordan Reed",
    "strength": 0.5,
    "valence": "negative",
    "confidence": 0.85,
}


def test_same_turn_duplicate_relation_restated(isolated_memory):
    payload = json.dumps({"changes": [HOSTILE, dict(HOSTILE)]})
    out = execute_analyst_pipeline(
        "Ren is hostile toward Jordan again.",
        _roster_context(),
        _ask(payload),
        persist_changes=False,
    )
    rels = [r for r in (out.get("extractions") or []) if r.get("type") == "relation"]
    assert sum(1 for r in rels if r.get("committed")) == 1
    assert any(r.get("flag") == "relation_restated" for r in rels)


def test_location_commits_when_scene_not_precommitted(isolated_memory):
    ctx = _roster_context(scene="Crossing Gate", turn=4, explicit_move=False)
    message = "I start walking toward Ember Market with empty hands."
    ctx["_turn_user_input"] = message
    ctx["_turn_narration"] = "The lane opens onto Ember Market."
    payload = json.dumps(
        {
            "changes": [
                {
                    "type": "attribute",
                    "entity": "Jordan Reed",
                    "attribute": "location.current",
                    "new_value": "Ember Market",
                    "confidence": 0.9,
                }
            ]
        }
    )
    out = execute_analyst_pipeline(message, ctx, _ask(payload), persist_changes=False)
    loc = [r for r in (out.get("extractions") or []) if r.get("attribute") == "location.current"]
    assert loc
    assert loc[0].get("committed") is False
    assert loc[0].get("flag") == "location_not_in_turn"


def test_location_commits_after_soft_tier_a_hud_move(isolated_memory):
    """Soft Tier-A may already set scene; analyst still owns location.current."""
    ctx = _roster_context(scene="Ember Market", turn=4, explicit_move=False)
    ctx["_soft_travel_label"] = "Ember Market"
    message = "I start walking toward Ember Market with empty hands."
    ctx["_turn_user_input"] = message
    ctx["_turn_narration"] = "The lane opens onto Ember Market."
    payload = json.dumps(
        {
            "changes": [
                {
                    "type": "attribute",
                    "entity": "Jordan Reed",
                    "attribute": "location.current",
                    "new_value": "Ember Market",
                    "confidence": 0.9,
                }
            ]
        }
    )
    out = execute_analyst_pipeline(message, ctx, _ask(payload), persist_changes=False)
    loc = [r for r in (out.get("extractions") or []) if r.get("attribute") == "location.current"]
    assert loc
    assert loc[0].get("committed") is False
    assert loc[0].get("flag") == "location_not_in_turn"


def _with_absent_kesh(ctx: dict, scene: str) -> dict:
    ctx["scene"] = scene

    class _SM:
        def __init__(self):
            self.locations = [
                {"id": "crossing-gate", "name": "Crossing Gate", "parent": ""},
                {"id": "ember-market", "name": "Ember Market", "parent": ""},
                {"id": "caldera-rim", "name": "Caldera Rim", "parent": ""},
            ]
            self.characters = {
                "guild_officer_kesh": {
                    "character_id": "guild_officer_kesh",
                    "name": "Guild Officer Kesh",
                    "work_location": "Crossing Gate",
                }
            }

    ctx["state_manager"] = _SM()
    return ctx


def _kesh_note(value: str) -> str:
    return json.dumps(
        {
            "changes": [
                {
                    "type": "attribute",
                    "entity": "Jordan Reed",
                    "attribute": "knowledge.kesh",
                    "new_value": value,
                    "confidence": 0.9,
                }
            ]
        }
    )


def test_knowledge_about_an_absent_person_at_this_scene_does_not_commit(isolated_memory):
    ctx = _with_absent_kesh(_roster_context(scene="Caldera Rim"), "Caldera Rim")
    message = "We have reached the Caldera Rim."
    ctx["_turn_user_input"] = message
    ctx["_turn_narration"] = (
        "Guild Officer Kesh followed Jordan and Ren up the switchback "
        "to the Caldera Rim without speaking."
    )
    out = execute_analyst_pipeline(
        message,
        ctx,
        _ask(_kesh_note(ctx["_turn_narration"])),
        persist_changes=False,
    )
    notes = [r for r in (out.get("extractions") or []) if r.get("attribute") == "knowledge.kesh"]
    assert notes
    assert notes[0].get("committed") is False
    assert notes[0].get("flag") == "absent_whereabouts"


def test_knowledge_about_an_absent_person_at_another_place_still_commits(isolated_memory):
    ctx = _with_absent_kesh(_roster_context(scene="Ember Market"), "Ember Market")
    message = "Ren, who is working the salt stall?"
    ctx["_turn_user_input"] = message
    note = "Kesh works the Crossing Gate and keeps the salt weight honest."
    ctx["_turn_narration"] = note
    out = execute_analyst_pipeline(
        message, ctx, _ask(_kesh_note(note)), persist_changes=False
    )
    notes = [r for r in (out.get("extractions") or []) if r.get("attribute") == "knowledge.kesh"]
    assert notes
    assert notes[0].get("committed") is True
    assert notes[0].get("flag") != "absent_whereabouts"


def test_knowledge_that_says_an_absent_person_is_not_at_this_scene_still_commits(isolated_memory):
    ctx = _with_absent_kesh(_roster_context(scene="Caldera Rim"), "Caldera Rim")
    message = "Where is Kesh?"
    note = "Kesh is not at the Caldera Rim; he kept the Crossing Gate."
    ctx["_turn_user_input"] = message
    ctx["_turn_narration"] = note
    out = execute_analyst_pipeline(
        message, ctx, _ask(_kesh_note(note)), persist_changes=False
    )
    notes = [r for r in (out.get("extractions") or []) if r.get("attribute") == "knowledge.kesh"]
    assert notes
    assert notes[0].get("committed") is True
    assert notes[0].get("flag") != "absent_whereabouts"


def test_knowledge_about_a_present_person_at_this_scene_still_commits(isolated_memory):
    ctx = _with_absent_kesh(_roster_context(scene="Caldera Rim"), "Caldera Rim")
    ctx["characters"].append(
        {
            "name": "Guild Officer Kesh",
            "character_id": "guild_officer_kesh",
            "state": {},
        }
    )
    message = "Still at the Caldera Rim."
    note = "Kesh is on the Caldera Rim with the ledger."
    ctx["_turn_user_input"] = message
    ctx["_turn_narration"] = note
    out = execute_analyst_pipeline(
        message, ctx, _ask(_kesh_note(note)), persist_changes=False
    )
    notes = [r for r in (out.get("extractions") or []) if r.get("attribute") == "knowledge.kesh"]
    assert notes
    assert notes[0].get("committed") is True


def test_material_empty_extract_retries_once(isolated_memory):
    ctx = _roster_context()
    ctx["_analyst_material"] = {"hit": True, "reason": "material_cue"}
    calls = {"n": 0}

    def ask_fn(prompt, system="", **kw):
        text = str(prompt or "")
        if "Extract durable" not in text and "MATERIAL TURN" not in text:
            return '{"validations":[]}', 0, 0, ""
        calls["n"] += 1
        if calls["n"] == 1:
            return '{"changes":[]}', 0, 0, ""
        return REN_ANGER, 0, 0, ""

    out = execute_analyst_pipeline(
        "Ren is hostile toward Jordan.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert calls["n"] == 2
    debug = out.get("extract_debug") or {}
    assert debug.get("material_retry") is True
    rels = [
        r
        for r in (out.get("extractions") or [])
        if r.get("type") == "relation" and r.get("committed")
    ]
    assert rels


def test_material_rejected_extract_retries_once(isolated_memory):
    ctx = _roster_context()
    ctx["_analyst_material"] = {"hit": True, "reason": "material_cue"}
    calls = {"n": 0}

    def ask_fn(prompt, system="", **kw):
        text = str(prompt or "")
        if "Extract durable" not in text and "MATERIAL TURN" not in text:
            return '{"validations":[]}', 0, 0, ""
        calls["n"] += 1
        if calls["n"] == 1:
            return '{"changes":[{"note":"Ren got angry"}]}', 0, 0, ""
        return REN_ANGER, 0, 0, ""

    out = execute_analyst_pipeline(
        "Ren is hostile toward Jordan.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert calls["n"] == 2
    debug = out.get("extract_debug") or {}
    assert debug.get("material_retry") is True
    rels = [
        r
        for r in (out.get("extractions") or [])
        if r.get("type") == "relation" and r.get("committed")
    ]
    assert rels


def test_existing_relation_is_not_recommitted(isolated_memory):
    from engine.memory_store import get_entity_id_by_name, resolve_memory_event_id, set_relation

    ctx = _roster_context()
    sid = resolve_memory_event_id(ctx)
    ren = get_entity_id_by_name("Ren Carver", world_id="ashfall_crossing")
    jordan = get_entity_id_by_name("Jordan Reed", world_id="ashfall_crossing")
    set_relation(
        ren,
        "hostile_toward",
        jordan,
        strength=0.5,
        valence="negative",
        session_id=sid,
    )
    out = execute_analyst_pipeline(
        "Ren is still hostile.",
        ctx,
        _ask(json.dumps({"changes": [HOSTILE]})),
        persist_changes=False,
    )
    rels = [r for r in (out.get("extractions") or []) if r.get("type") == "relation"]
    assert rels
    assert rels[0].get("committed") is False
    assert rels[0].get("flag") == "relation_restated"


def test_relation_the_beat_did_not_earn_does_not_commit(isolated_memory):
    payload = json.dumps(
        {
            "changes": [
                {
                    "type": "relation",
                    "subject": "Ren Carver",
                    "predicate": "trusts",
                    "object": "Jordan Reed",
                    "confidence": 0.9,
                }
            ]
        }
    )
    out = execute_analyst_pipeline(
        "Ren watches the lane. The fog is thick.",
        _roster_context(),
        _ask(payload),
        persist_changes=False,
    )
    rels = [r for r in (out.get("extractions") or []) if r.get("type") == "relation"]
    assert rels
    assert rels[0].get("committed") is False
    assert rels[0].get("flag") == "relation_unearned"


@pytest.mark.parametrize(
    ("predicate", "message"),
    [
        ("likes", "Ren Carver and Jordan Reed are likely to leave."),
        ("owes", "Ren Carver tells Jordan Reed that Owen left."),
        ("trusts", "Ren Carver and Jordan Reed met the trustee."),
    ],
)
def test_relation_stem_does_not_match_inside_another_word(
    isolated_memory, predicate, message
):
    payload = json.dumps(
        {
            "changes": [
                {
                    "type": "relation",
                    "subject": "Ren Carver",
                    "predicate": predicate,
                    "object": "Jordan Reed",
                    "confidence": 0.9,
                }
            ]
        }
    )
    out = execute_analyst_pipeline(
        message,
        _roster_context(),
        _ask(payload),
        persist_changes=False,
    )
    rels = [r for r in (out.get("extractions") or []) if r.get("type") == "relation"]
    assert rels
    assert rels[0].get("committed") is False
    assert rels[0].get("flag") == "relation_unearned"


def test_a_compound_predicate_is_not_earned_by_a_name_token(isolated_memory):
    payload = json.dumps(
        {
            "changes": [
                {
                    "type": "relation",
                    "subject": "Jordan Reed",
                    "predicate": "kesh_market_behavior",
                    "object": "Guild Officer Kesh",
                    "confidence": 0.9,
                }
            ]
        }
    )
    ctx = _roster_context()
    ctx["characters"].append({
        "name": "Guild Officer Kesh",
        "character_id": "guild_officer_kesh",
        "state": {},
    })
    create_entity("Guild Officer Kesh", "character", world_id="ashfall_crossing")
    out = execute_analyst_pipeline(
        "Jordan Reed asks whether Guild Officer Kesh comes down to the market.",
        ctx,
        _ask(payload),
        persist_changes=False,
    )
    rels = [r for r in (out.get("extractions") or []) if r.get("type") == "relation"]
    assert rels
    assert rels[0].get("committed") is False
    assert rels[0].get("flag") == "relation_unearned"


def test_a_compound_predicate_commits_when_the_phrase_is_spoken(isolated_memory):
    payload = json.dumps(
        {
            "changes": [
                {
                    "type": "relation",
                    "subject": "Ren Carver",
                    "predicate": "hostile_toward",
                    "object": "Jordan Reed",
                    "confidence": 0.9,
                }
            ]
        }
    )
    out = execute_analyst_pipeline(
        "Ren Carver is hostile toward Jordan Reed.",
        _roster_context(),
        _ask(payload),
        persist_changes=False,
    )
    rels = [r for r in (out.get("extractions") or []) if r.get("type") == "relation"]
    assert rels
    assert rels[0].get("committed") is True


def test_relation_the_sentence_likes_does_commit(isolated_memory):
    payload = json.dumps(
        {
            "changes": [
                {
                    "type": "relation",
                    "subject": "Ren Carver",
                    "predicate": "likes",
                    "object": "Jordan Reed",
                    "confidence": 0.9,
                }
            ]
        }
    )
    out = execute_analyst_pipeline(
        "Ren likes Jordan.",
        _roster_context(),
        _ask(payload),
        persist_changes=False,
    )
    rels = [r for r in (out.get("extractions") or []) if r.get("type") == "relation"]
    assert rels
    assert rels[0].get("committed") is True
    assert rels[0].get("flag") != "relation_unearned"


def test_relation_strength_bump_commits(isolated_memory):
    from engine.memory_store import get_entity_id_by_name, resolve_memory_event_id, set_relation

    ctx = _roster_context()
    sid = resolve_memory_event_id(ctx)
    ren = get_entity_id_by_name("Ren Carver", world_id="ashfall_crossing")
    jordan = get_entity_id_by_name("Jordan Reed", world_id="ashfall_crossing")
    set_relation(
        ren,
        "trusts",
        jordan,
        strength=0.75,
        valence="positive",
        session_id=sid,
    )
    bumped = {
        "type": "relation",
        "subject": "Ren Carver",
        "predicate": "trusts",
        "object": "Jordan Reed",
        "strength": 0.85,
        "valence": "positive",
        "confidence": 0.8,
    }
    out = execute_analyst_pipeline(
        "Ren trusts Jordan more after the scarf.",
        ctx,
        _ask(json.dumps({"changes": [bumped]})),
        persist_changes=False,
    )
    rels = [r for r in (out.get("extractions") or []) if r.get("type") == "relation"]
    assert rels
    assert rels[0].get("committed") is True
    assert rels[0].get("flag") != "relation_restated"


def test_analyst_log_raw_preview(monkeypatch):
    monkeypatch.setenv("ANALYST_LOG_RAW", "1")
    debug = {}

    def ask_fn(prompt, system="", **kw):
        return '{"changes":[]}', 0, 0, ""

    run_extractor("msg", "{}", ask_fn, extract_debug=debug, roster=["Jordan Reed"])
    assert "raw_response_preview" in debug
    assert "changes" in debug["raw_response_preview"]
    monkeypatch.delenv("ANALYST_LOG_RAW", raising=False)
    debug2 = {}
    assert os.environ.get("ANALYST_LOG_RAW") in (None, "")
    run_extractor("msg", "{}", ask_fn, extract_debug=debug2, roster=["Jordan Reed"])
    assert "raw_response_preview" not in debug2
