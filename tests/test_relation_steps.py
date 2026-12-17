"""A changed relationship replaces the old label and sits above the card."""

from __future__ import annotations

import json

import pytest

from engine.analyst import execute_analyst_pipeline
from engine.context.prompts.blocks import (
    _build_scene_social_map,
    _character_scene_stance_line,
)
from engine.memory.policy import enable_event_sourced_mode
from engine.memory.schema import ensure_schema
from engine.memory_store import create_entity, ensure_memory_event_id, get_active_relations, set_relation
from engine.relation_steps import (
    clamp_quiet_below,
    judge_label_step,
    quiet_below_from_context,
    ties_for_pair,
)
from engine.relationship_context import relationship_bridge_suffix


@pytest.fixture
def isolated_memory(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "steps.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()


def test_hostile_step_uses_the_number_and_not_the_word_alone():
    hot = [{"predicate": "Romantic rival", "strength": 0.8}]
    cool = [{"predicate": "Romantic rival", "strength": 0.3}]
    bare = [{"predicate": "Romantic rival", "strength": None}]
    assert judge_label_step(hot, "neutral") == "heat"
    assert judge_label_step(cool, "neutral") == "quiet"
    assert judge_label_step(cool, "lover") == "step"
    assert judge_label_step(bare, "neutral") == "heat"
    assert judge_label_step(hot, "rivals") == "recast"
    assert judge_label_step([{"predicate": "crush", "strength": 0.8}], "lover") == "proposed"
    assert judge_label_step([], "lover") == "none"


def test_the_player_line_moves_when_a_hostile_tie_can_become_neutral():
    row = [{"predicate": "rivals", "strength": 0.5}]
    assert judge_label_step(row, "neutral") == "heat"
    assert judge_label_step(row, "neutral", quiet_below=0.6) == "quiet"
    assert judge_label_step(row, "neutral", quiet_below=0) == "heat"
    assert quiet_below_from_context({"session_prefs": {"relation_neutral_below": 0.6}}) == 0.6
    assert quiet_below_from_context({}) == 0.35
    assert clamp_quiet_below(4) == 1.0
    assert clamp_quiet_below(-0.2) == 0.0


def test_the_neutral_line_round_trips():
    from api.routers.session_prefs import (
        SessionPlayPrefsBody,
        _apply_play_prefs_patch,
        _default_session_prefs,
        _play_prefs_from_context,
    )

    ctx = {"session_prefs": _default_session_prefs(), "chrono": {}}
    assert _play_prefs_from_context(ctx)["relation_neutral_below"] == 0.35
    _apply_play_prefs_patch(ctx, SessionPlayPrefsBody(relation_neutral_below=0.6))
    assert ctx["session_prefs"]["relation_neutral_below"] == 0.6
    assert _play_prefs_from_context(ctx)["relation_neutral_below"] == 0.6
    _apply_play_prefs_patch(ctx, SessionPlayPrefsBody(relation_neutral_below=9))
    assert ctx["session_prefs"]["relation_neutral_below"] == 1.0


def test_the_analyst_hears_the_player_line():
    from engine.analyst.extract import _relation_step_rule

    text = _relation_step_rule({"session_prefs": {"relation_neutral_below": 0.6}})
    assert "below 0.60" in text


def test_a_live_row_hides_the_card_tie():
    live = [{"subject": "Young Courier", "predicate": "trusts", "object": "Sera Voss", "strength": 0.5}]
    cards = [{
        "name": "Young Courier",
        "relationship_triples": [{
            "object": "Sera Voss",
            "predicate": "Romantic rival",
            "strength": 0.8,
        }],
    }]
    ties = ties_for_pair(live, cards, "Young Courier", "Sera Voss")
    assert [row["predicate"] for row in ties] == ["trusts"]
    assert judge_label_step(ties, "neutral") == "proposed"


def test_replace_pair_retires_the_old_predicate_only(isolated_memory):
    world = "steps"
    knives = create_entity("Young Courier", "character", world_id=world)
    ramona = create_entity("Sera Voss", "character", world_id=world)
    scott = create_entity("Mira Ashford", "character", world_id=world)
    set_relation(knives, "rivals", ramona, strength=0.8, session_id=4)
    set_relation(knives, "promised", ramona, strength=0.0, session_id=4, source="social_stage")
    set_relation(knives, "rivals", scott, strength=0.7, session_id=4)
    set_relation(knives, "rivals", ramona, strength=0.9, session_id=None, source="studio")
    set_relation(
        knives, "neutral", ramona, strength=0.4, session_id=4, replace_pair=True,
    )
    active = get_active_relations(4)
    pair = {
        (row["predicate"], row["object"])
        for row in active
        if row["subject"] == "Young Courier" and row["object"] == "Sera Voss"
    }
    assert pair == {("neutral", "Sera Voss"), ("promised", "Sera Voss")}
    assert any(row["predicate"] == "rivals" and row["object"] == "Mira Ashford" for row in active)
    baseline = [
        row for row in get_active_relations(None)
        if row["subject"] == "Young Courier"
        and row["predicate"] == "rivals"
        and row["object"] == "Sera Voss"
    ]
    assert len(baseline) == 1


def _ask(payload: str):
    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in str(prompt or ""):
            return payload, 0, 0, ""
        return '{"validations":[]}', 0, 0, ""

    return ask_fn


def _play_context():
    ctx = {
        "scene": "Second Cup",
        "turn_count": 3,
        "_dpr_mode": "social",
        "user_character": "scott",
        "persona_id": "scott",
        "play_profile": "simulation",
        "memory_session_id": "steps-play",
        "world": "mira_ashford",
        "systems": {"analyst": True},
        "characters": [
            {"name": "Mira Ashford", "character_id": "scott", "is_player": True, "state": {}},
            {"name": "Young Courier", "character_id": "knives", "state": {}},
            {"name": "Sera Voss", "character_id": "ramona", "state": {}},
        ],
    }
    enable_event_sourced_mode(ctx)
    ensure_memory_event_id(ctx)
    for char in ctx["characters"]:
        create_entity(
            char["name"],
            "character",
            is_player=bool(char.get("is_player")),
            world_id="mira_ashford",
        )
    return ctx


def _relation(subject, predicate, obj, strength=0.5, confidence=0.9):
    return {
        "type": "relation",
        "subject": subject,
        "predicate": predicate,
        "object": obj,
        "strength": strength,
        "valence": "neutral",
        "confidence": confidence,
    }


def _flags(ctx, change, message="They meet."):
    out = execute_analyst_pipeline(
        message,
        ctx,
        _ask(json.dumps({"changes": [change]})),
        persist_changes=True,
    )
    rels = [row for row in (out.get("extractions") or []) if row.get("type") == "relation"]
    return rels, get_active_relations(ctx["memory_session_id"], ctx)


def test_a_raised_player_line_lets_a_warmer_rivalry_become_neutral(isolated_memory):
    ctx = _play_context()
    ctx["session_prefs"] = {"relation_neutral_below": 0.6}
    knives = create_entity("Young Courier", "character", world_id="mira_ashford")
    ramona = create_entity("Sera Voss", "character", world_id="mira_ashford")
    set_relation(knives, "rivals", ramona, strength=0.5, session_id=ctx["memory_session_id"])
    rels, active = _flags(
        ctx,
        _relation("Young Courier", "neutral", "Sera Voss", 0.4),
        "Young Courier and Sera Voss are neutral now.",
    )
    assert rels[0]["committed"] is True
    predicates = [row["predicate"] for row in active if row["subject"] == "Young Courier"]
    assert predicates == ["neutral"]


def test_a_hot_rivalry_keeps_its_label(isolated_memory):
    ctx = _play_context()
    knives = create_entity("Young Courier", "character", world_id="mira_ashford")
    ramona = create_entity("Sera Voss", "character", world_id="mira_ashford")
    set_relation(knives, "rivals", ramona, strength=0.8, session_id=ctx["memory_session_id"])
    rels, active = _flags(
        ctx,
        _relation("Young Courier", "neutral", "Sera Voss", 0.2),
        "Young Courier and Sera Voss are neutral now.",
    )
    assert rels[0]["committed"] is False
    assert rels[0]["flag"] == "relation_heat"
    assert any(row["predicate"] == "rivals" for row in active)


def test_a_cooled_rivalry_becomes_neutral_and_the_old_word_retires(isolated_memory):
    ctx = _play_context()
    knives = create_entity("Young Courier", "character", world_id="mira_ashford")
    ramona = create_entity("Sera Voss", "character", world_id="mira_ashford")
    set_relation(knives, "rivals", ramona, strength=0.3, session_id=ctx["memory_session_id"])
    rels, active = _flags(
        ctx,
        _relation("Young Courier", "neutral", "Sera Voss", 0.4),
        "Young Courier and Sera Voss are neutral now.",
    )
    assert rels[0]["committed"] is True
    predicates = [row["predicate"] for row in active if row["subject"] == "Young Courier"]
    assert predicates == ["neutral"]


def test_a_crush_can_become_lover_when_the_analyst_says_so(isolated_memory):
    ctx = _play_context()
    knives = create_entity("Young Courier", "character", world_id="mira_ashford")
    scott = create_entity("Mira Ashford", "character", world_id="mira_ashford")
    set_relation(knives, "crush", scott, strength=0.8, session_id=ctx["memory_session_id"])
    rels, active = _flags(
        ctx,
        _relation("Young Courier", "lover", "Mira Ashford", 0.7),
        "Young Courier is Mira Ashford's lover now.",
    )
    assert rels[0]["committed"] is True
    predicates = [row["predicate"] for row in active if row["object"] == "Mira Ashford"]
    assert predicates == ["lover"]


def test_a_new_lover_with_no_tie_is_still_refused(isolated_memory):
    ctx = _play_context()
    rels, _active = _flags(
        ctx,
        _relation("Young Courier", "lover", "Sera Voss", 0.7),
        "Young Courier is Sera Voss's lover now.",
    )
    assert rels[0]["committed"] is False
    assert rels[0]["flag"] == "social_stage_veto"


def test_an_unnumbered_card_rivalry_cannot_skip_to_neutral(isolated_memory):
    ctx = _play_context()
    ctx["characters"] = [ctx["characters"][0]]
    ctx["state_manager"] = type("SM", (), {
        "world_name": "mira_ashford",
        "characters": {
            "knives": {
                "name": "Young Courier",
                "relationship_triples": [{
                    "object": "Sera Voss",
                    "predicate": "Romantic rival",
                    "context": "Blames her for Mira leaving",
                }],
            },
            "ramona": {"name": "Sera Voss", "relationship_triples": []},
        },
    })()
    rels, active = _flags(
        ctx,
        _relation("Young Courier", "neutral", "Sera Voss", 0.2),
        "Young Courier and Sera Voss are neutral now.",
    )
    assert rels[0]["committed"] is False
    assert rels[0]["flag"] == "relation_heat"
    assert active == []


def test_the_scene_shows_the_live_label_instead_of_the_card(isolated_memory):
    world = "mira_ashford"
    knives = create_entity("Young Courier", "character", world_id=world)
    ramona = create_entity("Sera Voss", "character", world_id=world)
    set_relation(knives, "neutral", ramona, strength=0.4, session_id=9)
    chars = [
        {
            "name": "Young Courier",
            "enemies": ["Sera Voss"],
            "relationship_triples": [{
                "object": "Sera Voss",
                "predicate": "Romantic rival",
                "context": "Blames her for Mira leaving",
            }],
            "state": {"relationships": {"Sera Voss": "Romantic rival"}},
        },
        {
            "name": "Sera Voss",
            "state": {"relationships": {"Young Courier": "Rival for Mira's attention"}},
        },
    ]
    ctx = {
        "user_character": "scott",
        "memory_session_id": 9,
        "scene": "Second Cup",
        "characters": chars,
        "state_manager": type("SM", (), {"world_name": world, "config": {}})(),
    }
    social = _build_scene_social_map(ctx)
    assert "neutral" in social
    assert "Romantic rival" not in social
    assert "Blames her for Mira leaving" not in social
    assert "declared enemy" not in social
    stance = _character_scene_stance_line(chars[0], ctx)
    assert "neutral" in stance
    assert "Romantic rival" not in stance
    bridge = relationship_bridge_suffix(
        "Sera Voss",
        [chars[0]],
        live_rows=get_active_relations(9),
    )
    assert "neutral" in bridge
    assert "Blames her for Mira leaving" not in bridge
