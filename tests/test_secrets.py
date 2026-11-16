"""Authored secrets with audiences — intent-only inject and discovery rewind."""

from __future__ import annotations

import json

from api.init_runtime import sanitize_characters_for_client
from engine.context import build_decision_prompt, build_prompt, create_context
from engine.ese_apply import apply_ese_ops
from engine.memory.replay import (
    load_checkpoint_into_context,
    materialize_checkpoint_state,
)
from engine.secrets import (
    SECRET_DISCOVERIES_KEY,
    discoveries_from_context,
    intent_secret_lines_for_npc,
    narrator_secret_lines,
    record_discovery,
    visible_secrets_for_client,
)
from engine.state_manager import StateManager
from engine.studio.world_authoring import load_secrets, save_secrets


KITCHEN_BODY = "KIM_KITCHEN_BASS_STASH"


def _sm_with_secret(audiences):
    return type(
        "SM",
        (),
        {
            "secrets": [
                {
                    "id": "kitchen",
                    "body": KITCHEN_BODY,
                    "audiences": audiences,
                }
            ],
            "characters": {},
            "world_name": "standalone",
            "config": {},
            "items_catalog": {},
            "techniques": {},
            "world_rules": {},
        },
    )()


def _cast(sm, *, player="Joh"):
    joh = {"name": player, "character_id": "joh", "state": {}}
    kim = {
        "name": "Kim Pine",
        "character_id": "kim",
        "goals": [],
        "enemies": [],
        "personality": "Dry.",
        "state": {},
    }
    maki = {
        "name": "Maki Zenin",
        "character_id": "maki",
        "goals": [],
        "enemies": [],
        "personality": "Blunt.",
        "state": {},
    }
    ctx = {
        "state_manager": sm,
        "characters": [joh, kim, maki],
        "user_character": "joh",
        "scene": "Garage",
        "history": [],
        "memory_isolated": False,
        "important": [],
        "max_his_size": 5,
        "turn_count": 1,
        "chat_mode": "play",
    }
    return ctx, kim, maki, joh


def test_intent_contains_secret_only_for_audience():
    sm = _sm_with_secret(["Kim Pine"])
    ctx, kim, maki, _joh = _cast(sm)
    kim_lines = intent_secret_lines_for_npc(ctx, kim)
    maki_lines = intent_secret_lines_for_npc(ctx, maki)
    assert KITCHEN_BODY in kim_lines
    assert KITCHEN_BODY not in maki_lines
    prompt = build_decision_prompt(ctx, "What now?")
    kim_at = prompt.find("## Kim Pine")
    maki_at = prompt.find("## Maki Zenin")
    assert kim_at != -1 and maki_at > kim_at
    # Multi-NPC intent prompts omit per-character secret bodies; single-NPC includes it.
    assert KITCHEN_BODY not in prompt[maki_at:]
    solo_ctx = dict(ctx, characters=[kim, _joh])
    solo_prompt = build_decision_prompt(solo_ctx, "What now?")
    assert KITCHEN_BODY in solo_prompt


def test_narrator_does_not_see_npc_only_secret():
    sm = _sm_with_secret(["Kim Pine"])
    ctx, _kim, _maki, _joh = _cast(sm)
    assert KITCHEN_BODY not in narrator_secret_lines(ctx)
    real_sm = StateManager(world_name="standalone")
    real_sm.secrets = sm.secrets
    player = {"name": "Joh", "character_id": "joh", "state": {"stats": {}, "relationships": {}}}
    npc = {
        "name": "Kim Pine",
        "example_dialogue": "Whatever.",
        "speech_style": "Dry.",
        "personality": "Dry.",
        "goals": [],
        "enemies": [],
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
        "secrets": sm.secrets,
    }
    play = create_context(
        state_manager=real_sm,
        characters=[player, npc],
        user_character="joh",
        scene="Garage",
        mode="api",
    )
    play["chat_mode"] = "character_dm"
    play["characters"] = [player, npc]
    prompt = build_prompt(play, "Hey Kim", npc_decisions="- Kim Pine: DO nods | BEAT dry | AT Joh")
    assert KITCHEN_BODY not in prompt
    assert "Guarded secrets" in prompt
    assert "Kim Pine knows a private fact" in prompt
    from engine.private_knowledge import holder_private_text, narrator_private_knowledge

    assert KITCHEN_BODY in holder_private_text(play, npc)
    assert KITCHEN_BODY not in narrator_private_knowledge(play)


def test_narrator_sees_player_audience_secret():
    sm = _sm_with_secret(["Joh"])
    ctx, _kim, _maki, joh = _cast(sm)
    assert KITCHEN_BODY in narrator_secret_lines(ctx)
    assert KITCHEN_BODY in intent_secret_lines_for_npc(ctx, joh)


def test_rewind_drops_session_discovered_audience():
    sm = _sm_with_secret(["Kim Pine"])
    ctx, _kim, _maki, _joh = _cast(sm)
    ctx[SECRET_DISCOVERIES_KEY] = {}
    snap = materialize_checkpoint_state(ctx)
    assert record_discovery(ctx, "kitchen", "Joh") is True
    assert "Joh" in discoveries_from_context(ctx)["kitchen"]
    load_checkpoint_into_context(snap, ctx)
    assert discoveries_from_context(ctx).get("kitchen") in (None, [])


def test_missing_checkpoint_key_clears_discoveries():
    ctx = {SECRET_DISCOVERIES_KEY: {"kitchen": ["Joh"]}}
    load_checkpoint_into_context({"characters": []}, ctx)
    assert SECRET_DISCOVERIES_KEY not in ctx


def test_knowledge_attribute_does_not_record_discovery():
    sm = _sm_with_secret(["Kim Pine"])
    ctx, _kim, _maki, _joh = _cast(sm)
    apply_ese_ops(
        [
            {
                "type": "attribute",
                "entity": "Joh",
                "attribute": "knowledge.kitchen",
                "new_value": True,
                "committed": True,
                "_entity_id": 9,
            }
        ],
        ctx,
        persist_changes=False,
    )
    assert discoveries_from_context(ctx).get("kitchen") in (None, [])


def test_legacy_knowledge_secret_id_normalizes_to_secret_discover():
    sm = _sm_with_secret(["Kim Pine"])
    ctx, _kim, _maki, _joh = _cast(sm)
    from engine.analyst.extract import parse_analyst_extraction

    rows = parse_analyst_extraction(
        json.dumps(
            {
                "changes": [
                    {
                        "type": "attribute",
                        "entity": "Joh",
                        "attribute": "knowledge.kitchen",
                        "new_value": True,
                        "confidence": 0.9,
                    }
                ]
            }
        ),
        known_entities=["Joh", "Kim Pine"],
        context=ctx,
    )
    assert len(rows) == 1
    assert rows[0]["type"] == "secret_discover"
    assert rows[0]["secret_id"] == "kitchen"
    assert rows[0]["entity"] == "Joh"


def test_secret_discover_pipeline_records_discovery(monkeypatch):
    sm = _sm_with_secret(["Kim Pine"])
    ctx, _kim, _maki, _joh = _cast(sm)
    ctx["memory_session_id"] = "test_secrets_discover"
    ctx["_dpr_mode"] = "social"
    from engine.analyst import execute_analyst_pipeline

    payload = json.dumps(
        {
            "changes": [
                {
                    "type": "secret_discover",
                    "entity": "Joh",
                    "secret_id": "kitchen",
                    "confidence": 0.9,
                }
            ]
        }
    )

    def ask_fn(prompt, system="", **kw):
        if "durable world-state" in prompt or "Extract durable" in prompt:
            return payload, 0, 0, ""
        return '{"validations":[]}', 0, 0, ""

    def _fake_eid(name, world_id=None):
        low = str(name or "").strip().lower()
        if low == "joh":
            return 9
        if low == "garage":
            return 10
        return None

    monkeypatch.setattr("engine.memory_store.get_entity_id_by_name", _fake_eid)

    out = execute_analyst_pipeline(
        "Joh finally learns what is in the kitchen.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert out.get("status") == "success"
    committed = [e for e in out.get("extractions") or [] if e.get("committed")]
    assert any(e.get("type") == "secret_discover" for e in committed)
    assert "Joh" in discoveries_from_context(ctx).get("kitchen", [])


def test_sanitize_strips_raw_secrets_and_shows_player_audience(monkeypatch):
    sm = _sm_with_secret(["Joh"])
    ctx, kim, _maki, joh = _cast(sm)
    kim["secrets"] = sm.secrets
    joh["secrets"] = sm.secrets
    monkeypatch.setattr("engine.studio.world_authoring.world_exists", lambda _wid: False)
    out = sanitize_characters_for_client(
        [joh, kim],
        "jjk",
        user_character="joh",
        play_context=ctx,
    )
    by_name = {row["name"]: row for row in out}
    assert "secrets" not in by_name["Joh"]
    assert "secrets" not in by_name["Kim Pine"]
    assert any(row["body"] == KITCHEN_BODY for row in by_name["Joh"].get("visible_secrets") or [])
    assert not by_name["Kim Pine"].get("visible_secrets")


def test_visible_secrets_hidden_when_player_not_audience(monkeypatch):
    sm = _sm_with_secret(["Kim Pine"])
    ctx, kim, _maki, joh = _cast(sm)
    kim["secrets"] = sm.secrets
    monkeypatch.setattr("engine.studio.world_authoring.world_exists", lambda _wid: False)
    out = sanitize_characters_for_client(
        [joh, kim],
        "jjk",
        user_character="joh",
        play_context=ctx,
    )
    assert visible_secrets_for_client(ctx, kim) == []
    assert all(not row.get("visible_secrets") for row in out)


def test_save_and_load_world_secrets(tmp_path, monkeypatch):
    world_id = "secretworld"
    world_dir = tmp_path / "worlds" / world_id
    world_dir.mkdir(parents=True)
    (world_dir / "config.json").write_text(json.dumps({"world_name": "Secret World"}), encoding="utf-8")
    monkeypatch.setattr("engine.studio.world_authoring.WORLDS_DIR", tmp_path / "worlds")
    saved = save_secrets(world_id, [
        {"id": "kitchen", "body": KITCHEN_BODY, "audiences": "Kim Pine"},
        {"id": "kitchen", "body": "duplicate ignored", "audiences": ["Maki Zenin"]},
    ])
    assert len(saved) == 1
    assert saved[0]["audiences"] == ["Kim Pine"]
    loaded = load_secrets(world_id)
    assert loaded[0]["body"] == KITCHEN_BODY
    assert (world_dir / "secrets.json").is_file()
