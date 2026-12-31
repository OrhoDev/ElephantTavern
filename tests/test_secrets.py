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
    SESSION_SECRETS_KEY,
    discoveries_from_context,
    intent_secret_lines_for_npc,
    narrator_secret_lines,
    record_discovery,
    session_secrets,
    store_invented_secret,
    visible_secrets_for_client,
)
from engine.state_manager import StateManager
from engine.studio.world_authoring import load_secrets, save_secrets


KITCHEN_BODY = "REN_KITCHEN_BASS_STASH"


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


def _cast(sm, *, player="Jordan Reed"):
    jordan = {"name": player, "character_id": "jordan", "state": {}}
    ren = {
        "name": "Ren Carver",
        "character_id": "ren",
        "goals": [],
        "enemies": [],
        "personality": "Dry.",
        "state": {},
    }
    guild_officer_kesh = {
        "name": "Guild Officer Kesh",
        "character_id": "guild_officer_kesh",
        "goals": [],
        "enemies": [],
        "personality": "Blunt.",
        "state": {},
    }
    ctx = {
        "state_manager": sm,
        "characters": [jordan, ren, guild_officer_kesh],
        "user_character": "jordan",
        "scene": "Garage",
        "history": [],
        "memory_isolated": False,
        "important": [],
        "max_his_size": 5,
        "turn_count": 1,
        "chat_mode": "play",
    }
    return ctx, ren, guild_officer_kesh, jordan


def test_intent_contains_secret_only_for_audience():
    sm = _sm_with_secret(["Ren Carver"])
    ctx, ren, guild_officer_kesh, _jordan = _cast(sm)
    ren_lines = intent_secret_lines_for_npc(ctx, ren)
    guild_officer_kesh_lines = intent_secret_lines_for_npc(ctx, guild_officer_kesh)
    assert KITCHEN_BODY in ren_lines
    assert KITCHEN_BODY not in guild_officer_kesh_lines
    prompt = build_decision_prompt(ctx, "What now?")
    ren_at = prompt.find("## Ren Carver")
    guild_officer_kesh_at = prompt.find("## Guild Officer Kesh")
    assert ren_at != -1 and guild_officer_kesh_at != -1
    # Multi-NPC intent prompts omit per-character secret bodies; single-NPC includes it.
    assert KITCHEN_BODY not in prompt
    solo_ctx = dict(ctx, characters=[ren, _jordan])
    solo_prompt = build_decision_prompt(solo_ctx, "What now?")
    assert KITCHEN_BODY in solo_prompt


def test_narrator_does_not_see_npc_only_secret():
    sm = _sm_with_secret(["Ren Carver"])
    ctx, _ren, _guild_officer_kesh, _jordan = _cast(sm)
    assert KITCHEN_BODY not in narrator_secret_lines(ctx)
    real_sm = StateManager(world_name="standalone")
    real_sm.secrets = sm.secrets
    player = {"name": "Jordan Reed", "character_id": "jordan", "state": {"stats": {}, "relationships": {}}}
    npc = {
        "name": "Ren Carver",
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
        user_character="jordan",
        scene="Garage",
        mode="api",
    )
    play["chat_mode"] = "character_dm"
    play["characters"] = [player, npc]
    prompt = build_prompt(play, "Hey Ren", npc_decisions="- Ren Carver: DO nods | BEAT dry | AT Jordan Reed")
    assert KITCHEN_BODY not in prompt
    assert "Guarded secrets" in prompt
    assert "Ren Carver knows a private fact" in prompt
    from engine.private_knowledge import holder_private_text, narrator_private_knowledge

    assert KITCHEN_BODY in holder_private_text(play, npc)
    assert KITCHEN_BODY not in narrator_private_knowledge(play)


def test_narrator_sees_player_audience_secret():
    sm = _sm_with_secret(["Jordan Reed"])
    ctx, _ren, _guild_officer_kesh, jordan = _cast(sm)
    assert KITCHEN_BODY in narrator_secret_lines(ctx)
    assert KITCHEN_BODY in intent_secret_lines_for_npc(ctx, jordan)


def test_rewind_drops_session_discovered_audience():
    sm = _sm_with_secret(["Ren Carver"])
    ctx, _ren, _guild_officer_kesh, _jordan = _cast(sm)
    ctx[SECRET_DISCOVERIES_KEY] = {}
    snap = materialize_checkpoint_state(ctx)
    assert record_discovery(ctx, "kitchen", "Jordan Reed") is True
    assert "Jordan Reed" in discoveries_from_context(ctx)["kitchen"]
    load_checkpoint_into_context(snap, ctx)
    assert discoveries_from_context(ctx).get("kitchen") in (None, [])


def test_missing_checkpoint_key_clears_discoveries():
    ctx = {SECRET_DISCOVERIES_KEY: {"kitchen": ["Jordan Reed"]}}
    load_checkpoint_into_context({"characters": []}, ctx)
    assert SECRET_DISCOVERIES_KEY not in ctx


def test_knowledge_attribute_does_not_record_discovery():
    sm = _sm_with_secret(["Ren Carver"])
    ctx, _ren, _guild_officer_kesh, _jordan = _cast(sm)
    apply_ese_ops(
        [
            {
                "type": "attribute",
                "entity": "Jordan Reed",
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
    sm = _sm_with_secret(["Ren Carver"])
    ctx, _ren, _guild_officer_kesh, _jordan = _cast(sm)
    from engine.analyst.extract import parse_analyst_extraction

    rows = parse_analyst_extraction(
        json.dumps(
            {
                "changes": [
                    {
                        "type": "attribute",
                        "entity": "Jordan Reed",
                        "attribute": "knowledge.kitchen",
                        "new_value": True,
                        "confidence": 0.9,
                    }
                ]
            }
        ),
        known_entities=["Jordan Reed", "Ren Carver"],
        context=ctx,
    )
    assert len(rows) == 1
    assert rows[0]["type"] == "secret_discover"
    assert rows[0]["secret_id"] == "kitchen"
    assert rows[0]["entity"] == "Jordan Reed"


def test_secret_discover_pipeline_records_discovery(monkeypatch):
    sm = _sm_with_secret(["Ren Carver"])
    ctx, _ren, _guild_officer_kesh, _jordan = _cast(sm)
    ctx["memory_session_id"] = "test_secrets_discover"
    ctx["_dpr_mode"] = "social"
    from engine.analyst import execute_analyst_pipeline

    payload = json.dumps(
        {
            "changes": [
                {
                    "type": "secret_discover",
                    "entity": "Jordan Reed",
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
        if low in {"jordan", "jordan reed"}:
            return 9
        if low == "garage":
            return 10
        return None

    monkeypatch.setattr("engine.memory_store.get_entity_id_by_name", _fake_eid)

    def learned(message):
        out = execute_analyst_pipeline(message, ctx, ask_fn, persist_changes=False)
        assert out.get("status") == "success"
        return any(e.get("type") == "secret_discover" and e.get("committed") for e in out.get("extractions") or [])

    # The narrator never had the text, so an answer without it can only be a guess.
    assert not learned("Jordan Reed finally learns what is in the kitchen.")
    assert discoveries_from_context(ctx).get("kitchen") in (None, [])
    assert learned(f'Ren Carver sighs. "{KITCHEN_BODY}"')
    assert "Jordan Reed" in discoveries_from_context(ctx).get("kitchen", [])


def test_sanitize_strips_raw_secrets_and_shows_player_audience(monkeypatch):
    sm = _sm_with_secret(["Jordan Reed"])
    ctx, ren, _guild_officer_kesh, jordan = _cast(sm)
    ren["secrets"] = sm.secrets
    jordan["secrets"] = sm.secrets
    monkeypatch.setattr("engine.studio.world_authoring.world_exists", lambda _wid: False)
    out = sanitize_characters_for_client(
        [jordan, ren],
        "ashfall_crossing",
        user_character="jordan",
        play_context=ctx,
    )
    by_name = {row["name"]: row for row in out}
    assert "secrets" not in by_name["Jordan Reed"]
    assert "secrets" not in by_name["Ren Carver"]
    assert any(row["body"] == KITCHEN_BODY for row in by_name["Jordan Reed"].get("visible_secrets") or [])
    assert not by_name["Ren Carver"].get("visible_secrets")


def test_visible_secrets_hidden_when_player_not_audience(monkeypatch):
    sm = _sm_with_secret(["Ren Carver"])
    ctx, ren, _guild_officer_kesh, jordan = _cast(sm)
    ren["secrets"] = sm.secrets
    monkeypatch.setattr("engine.studio.world_authoring.world_exists", lambda _wid: False)
    out = sanitize_characters_for_client(
        [jordan, ren],
        "ashfall_crossing",
        user_character="jordan",
        play_context=ctx,
    )
    assert visible_secrets_for_client(ctx, ren) == []
    assert all(not row.get("visible_secrets") for row in out)


def test_save_and_load_world_secrets(tmp_path, monkeypatch):
    world_id = "secretworld"
    world_dir = tmp_path / "worlds" / world_id
    world_dir.mkdir(parents=True)
    (world_dir / "config.json").write_text(json.dumps({"world_name": "Secret World"}), encoding="utf-8")
    monkeypatch.setattr("engine.studio.world_authoring.WORLDS_DIR", tmp_path / "worlds")
    saved = save_secrets(world_id, [
        {"id": "kitchen", "body": KITCHEN_BODY, "audiences": "Ren Carver"},
        {"id": "kitchen", "body": "duplicate ignored", "audiences": ["Guild Officer Kesh"]},
    ])
    assert len(saved) == 1
    assert saved[0]["audiences"] == ["Ren Carver"]
    loaded = load_secrets(world_id)
    assert loaded[0]["body"] == KITCHEN_BODY
    assert (world_dir / "secrets.json").is_file()


INVENTED_BODY = "REN_PAWNED_THE_BASS_FOR_RENT_MONEY"


def _empty_sm():
    return type(
        "SM",
        (),
        {
            "secrets": [],
            "characters": {},
            "world_name": "standalone",
            "config": {},
            "items_catalog": {},
            "techniques": {},
            "world_rules": {},
        },
    )()


def _run_analyst(ctx, payload, monkeypatch, message="Ren keeps something back."):
    from engine.analyst import execute_analyst_pipeline

    ctx["memory_session_id"] = "test_session_secrets"
    ctx["_dpr_mode"] = "social"

    def ask_fn(prompt, system="", **kw):
        if "durable world-state" in prompt or "Extract durable" in prompt:
            return payload, 0, 0, ""
        return '{"validations":[]}', 0, 0, ""

    def _fake_eid(name, world_id=None):
        low = str(name or "").strip().lower()
        if low in {"jordan", "jordan reed"}:
            return 9
        if low == "ren carver":
            return 11
        if low == "garage":
            return 10
        return None

    monkeypatch.setattr("engine.memory_store.get_entity_id_by_name", _fake_eid)
    monkeypatch.setenv("ANALYST_LOG_RAW", "1")
    return execute_analyst_pipeline(message, ctx, ask_fn, persist_changes=False)


def test_session_secret_stays_hidden_until_discover(monkeypatch):
    sm = _sm_with_secret(["Ren Carver"])
    ctx, ren, _guild_officer_kesh, jordan = _cast(sm)
    authored_before = list(sm.secrets)
    payload = json.dumps(
        {
            "changes": [
                {
                    "type": "secret_invent",
                    "about": "Ren Carver",
                    "body": INVENTED_BODY,
                    "audiences": ["Ren Carver"],
                    "confidence": 0.91,
                }
            ]
        }
    )
    out = _run_analyst(ctx, payload, monkeypatch)
    assert out.get("status") == "success"
    committed = [e for e in out.get("extractions") or [] if e.get("committed")]
    invented = next(e for e in committed if e.get("type") == "secret_invent")
    sid = str(invented.get("secret_id") or "")
    assert sid.startswith("sess_")
    assert sid != "kitchen"
    assert "body" not in invented
    blob = json.dumps(out)
    assert INVENTED_BODY not in blob
    assert sm.secrets == authored_before

    stored = session_secrets(ctx)
    assert len(stored) == 1
    assert stored[0]["id"] == sid
    assert stored[0]["about"] == "Ren Carver"
    assert stored[0]["audiences"] == ["Ren Carver"]
    assert stored[0]["body"] == INVENTED_BODY

    hidden = narrator_secret_lines(ctx)
    assert INVENTED_BODY not in hidden
    assert KITCHEN_BODY not in hidden
    assert "Ren Carver knows a private fact" in hidden
    assert INVENTED_BODY in intent_secret_lines_for_npc(ctx, ren)
    assert INVENTED_BODY not in intent_secret_lines_for_npc(ctx, _guild_officer_kesh)
    assert visible_secrets_for_client(ctx, jordan) == []
    assert visible_secrets_for_client(ctx, ren) == []

    from engine.systems_view import project_play_systems

    projection = str(project_play_systems(ctx, {}))
    assert INVENTED_BODY not in projection

    from api.play_runtime import public_turn_payload

    payload_out = public_turn_payload(
        {
            "diagnostics": {"analyst_pipeline": out, "narration_prompt": f"leak {INVENTED_BODY}"},
            "narration_prompt": INVENTED_BODY,
        }
    )
    assert INVENTED_BODY not in json.dumps(payload_out)

    from engine.analyst.epistemic_context import (
        authored_secret_catalog,
        build_secrets_prompt_block,
    )

    catalog = authored_secret_catalog(ctx)
    assert all(INVENTED_BODY not in json.dumps(row) for row in catalog)
    token = next(row["token"] for row in catalog if row["id"] == sid)
    assert token == "s2"
    block = build_secrets_prompt_block(ctx)
    assert INVENTED_BODY not in block
    assert sid not in block

    revealed = _run_analyst(
        ctx,
        json.dumps(
            {
                "changes": [
                    {
                        "type": "secret_discover",
                        "entity": "Jordan Reed",
                        "secret_id": token,
                        "confidence": 0.9,
                    }
                ]
            }
        ),
        monkeypatch,
        message=f"Ren tells Jordan Reed the thing they had been keeping: {INVENTED_BODY}",
    )
    assert revealed.get("status") == "success"
    assert "Jordan Reed" in discoveries_from_context(ctx).get(sid, [])
    shown = narrator_secret_lines(ctx)
    assert INVENTED_BODY in shown
    assert KITCHEN_BODY not in shown
    visible = visible_secrets_for_client(ctx, jordan)
    assert any(row["body"] == INVENTED_BODY for row in visible)


def test_narration_alone_does_not_invent_a_secret(monkeypatch):
    sm = _empty_sm()
    ctx, *_ = _cast(sm)
    out = _run_analyst(
        ctx,
        '{"changes":[]}',
        monkeypatch,
        message=f"The narration says {INVENTED_BODY} in passing.",
    )
    assert out.get("status") == "skipped"
    assert session_secrets(ctx) == []
    assert SESSION_SECRETS_KEY not in ctx


def test_player_backstory_is_not_a_session_secret(monkeypatch):
    sm = _empty_sm()
    ctx, *_ = _cast(sm)
    out = _run_analyst(
        ctx,
        json.dumps(
            {
                "changes": [
                    {
                        "type": "secret_invent",
                        "about": "Jordan Reed",
                        "body": "Jordan Reed used to run contraband ash-salt at the docks",
                        "audiences": ["Jordan Reed"],
                        "confidence": 0.95,
                    }
                ]
            }
        ),
        monkeypatch,
    )
    rows = out.get("extractions") or []
    assert rows and rows[0].get("committed") is False
    assert rows[0].get("flag") == "player_subject"
    assert INVENTED_BODY not in json.dumps(out)
    assert "contraband ash-salt" not in json.dumps(out)
    assert session_secrets(ctx) == []

    rejected = store_invented_secret(
        ctx,
        body="Jordan Reed used to run contraband ash-salt at the docks",
        about="Ren Carver",
        audiences=["Ren Carver"],
    )
    assert rejected["ok"] is False
    assert rejected["flag"] == "player_subject"


def test_session_secret_cap_and_disclose_reveal():
    sm = _empty_sm()
    ctx, ren, _guild_officer_kesh, _jordan = _cast(sm)
    bodies = [
        "The garage safe code is north wall",
        "Ren keeps a spare mask under the stall",
        "The landlord changed the lock last Tuesday",
    ]
    for body in bodies:
        stored = store_invented_secret(ctx, body=body, about="Ren Carver", audiences=["Ren Carver"])
        assert stored["ok"] is True
        assert str(stored["id"]).startswith("sess_")
    fourth = store_invented_secret(
        ctx,
        body="A fourth fact about the alley behind the garage",
        about="world",
        audiences=["Ren Carver"],
    )
    assert fourth == {"ok": False, "flag": "session_secret_cap"}
    assert len(session_secrets(ctx)) == 3
    assert "fourth fact" not in narrator_secret_lines(ctx)

    from engine.analyst.epistemic_context import authored_secret_catalog
    from engine.secrets import apply_intent_discloses

    first_id = session_secrets(ctx)[0]["id"]
    token = next(row["token"] for row in authored_secret_catalog(ctx) if row["id"] == first_id)
    assert token == "s1"
    assert "north wall" not in narrator_secret_lines(ctx)
    unlocked = apply_intent_discloses(
        ctx,
        {
            "actions": [
                {
                    "actor_id": "ren",
                    "actor_name": "Ren Carver",
                    "action": "leans in",
                    "beat": "tells him",
                    "disclose": token,
                }
            ]
        },
    )
    assert unlocked == [first_id]
    assert "north wall" in narrator_secret_lines(ctx)
    assert "north wall" not in intent_secret_lines_for_npc(ctx, _guild_officer_kesh)


def test_rewind_drops_and_restores_session_secrets():
    sm = _empty_sm()
    ctx, *_ = _cast(sm)
    before = materialize_checkpoint_state(ctx)
    stored = store_invented_secret(
        ctx,
        body=INVENTED_BODY,
        about="Ren Carver",
        audiences=["Ren Carver"],
    )
    assert stored["ok"] is True
    after = materialize_checkpoint_state(ctx)
    record_discovery(ctx, stored["id"], "Jordan Reed")
    assert "Jordan Reed" in discoveries_from_context(ctx)[stored["id"]]
    load_checkpoint_into_context(after, ctx)
    assert session_secrets(ctx)[0]["body"] == INVENTED_BODY
    assert discoveries_from_context(ctx).get(stored["id"]) in (None, [])
    assert INVENTED_BODY not in narrator_secret_lines(ctx)
    load_checkpoint_into_context(before, ctx)
    assert SESSION_SECRETS_KEY not in ctx
    assert session_secrets(ctx) == []


def test_roster_merge_publishes_session_secrets():
    from engine.roster_merge import merge_character_roster_from_snapshot

    sm = _empty_sm()
    live, ren, _guild_officer_kesh, jordan = _cast(sm)
    snap = {
        "characters": [jordan, ren],
        SESSION_SECRETS_KEY: [
            {
                "id": "sess_mergecase01",
                "body": INVENTED_BODY,
                "audiences": ["Ren Carver"],
                "about": "Ren Carver",
            }
        ],
    }
    assert merge_character_roster_from_snapshot(live, snap) is True
    assert session_secrets(live)[0]["id"] == "sess_mergecase01"
    assert INVENTED_BODY not in narrator_secret_lines(live)


def test_narrator_prompt_hides_session_secret_body():
    real_sm = StateManager(world_name="standalone")
    real_sm.secrets = []
    player = {"name": "Jordan Reed", "character_id": "jordan", "state": {"stats": {}, "relationships": {}}}
    npc = {
        "name": "Ren Carver",
        "example_dialogue": "Whatever.",
        "speech_style": "Dry.",
        "personality": "Dry.",
        "goals": [],
        "enemies": [],
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
    }
    play = create_context(
        state_manager=real_sm,
        characters=[player, npc],
        user_character="jordan",
        scene="Garage",
        mode="api",
    )
    play["chat_mode"] = "character_dm"
    play["characters"] = [player, npc]
    stored = store_invented_secret(
        play,
        body=INVENTED_BODY,
        about="Ren Carver",
        audiences=["Ren Carver"],
    )
    assert stored["created"] is True
    prompt = build_prompt(play, "Hey Ren", npc_decisions="- Ren Carver: DO nods | BEAT dry | AT Jordan Reed")
    assert INVENTED_BODY not in prompt
    assert "Guarded secrets" in prompt
    assert "Ren Carver knows a private fact" in prompt
    from engine.private_knowledge import holder_private_text, narrator_private_knowledge

    assert INVENTED_BODY in holder_private_text(play, npc)
    assert INVENTED_BODY not in narrator_private_knowledge(play)


def _validate_one(ctx, ext, *, persist_changes=False, char_entities=None):
    from engine.analyst.validate_ops import ValidateCtx, dispatch_validate

    results = []
    dispatch_validate(
        ValidateCtx(
            ext=ext,
            idx=0,
            results=results,
            context=ctx,
            persist_changes=persist_changes,
            dm_firewall=None,
            world_id="standalone",
            agenda_allowlist=set(),
            char_entities=char_entities or {9: "Jordan Reed", 11: "Ren Carver"},
            session_id=None,
            turn_number=1,
            turn_witnesses=["Jordan Reed", "Ren Carver"],
            validation_status_for=lambda _idx, _ext: "clean",
            message="Jordan Reed learns something Ren had kept.",
            target_entities=char_entities or {9: "Jordan Reed", 11: "Ren Carver"},
            db_state={},
            place_names=set(),
            resolve_offcast_arrival_location=lambda *_a, **_k: None,
        ),
        str(ext.get("type") or ""),
    )
    return results


def test_secret_discover_validate_does_not_record_until_apply():
    sm = _sm_with_secret(["Ren Carver"])
    ctx, *_rest = _cast(sm)
    ctx["_turn_narration"] = KITCHEN_BODY
    ext = {
        "type": "secret_discover",
        "entity": "Jordan Reed",
        "secret_id": "kitchen",
        "confidence": 0.9,
    }
    _validate_one(ctx, ext, persist_changes=False)
    assert ext.get("committed") is True
    assert discoveries_from_context(ctx).get("kitchen") in (None, [])
    assert SECRET_DISCOVERIES_KEY not in ctx

    out = apply_ese_ops([ext], ctx, persist_changes=False)
    applied = out.get("applied_ops") or []
    assert any(op.get("type") == "secret_discover" for op in applied)
    assert "Jordan Reed" in discoveries_from_context(ctx).get("kitchen", [])


def test_secret_discover_validate_only_does_not_stick():
    sm = _sm_with_secret(["Ren Carver"])
    ctx, *_rest = _cast(sm)
    ctx["_turn_narration"] = KITCHEN_BODY
    ext = {
        "type": "secret_discover",
        "entity": "Jordan Reed",
        "secret_id": "kitchen",
        "confidence": 0.9,
    }
    _validate_one(ctx, ext, persist_changes=False)
    assert ext.get("committed") is True
    assert discoveries_from_context(ctx).get("kitchen") in (None, [])
    assert session_secrets(ctx) == []


def test_secret_invent_validate_does_not_store_until_apply():
    sm = _empty_sm()
    ctx, *_rest = _cast(sm)
    ext = {
        "type": "secret_invent",
        "about": "Ren Carver",
        "body": INVENTED_BODY,
        "audiences": ["Ren Carver"],
        "confidence": 0.91,
    }
    _validate_one(ctx, ext, persist_changes=False)
    assert ext.get("committed") is True
    assert session_secrets(ctx) == []
    assert SECRET_DISCOVERIES_KEY not in ctx
    assert ext.get("body") == INVENTED_BODY

    out = apply_ese_ops([ext], ctx, persist_changes=False)
    applied = out.get("applied_ops") or []
    assert len(applied) == 1
    assert applied[0].get("type") == "secret_invent"
    assert "body" not in applied[0]
    assert INVENTED_BODY not in json.dumps(applied)
    stored = session_secrets(ctx)
    assert len(stored) == 1
    assert stored[0]["body"] == INVENTED_BODY
    assert str(stored[0]["id"]).startswith("sess_")


def test_unknown_secret_discover_of_a_spoken_cipher_becomes_invent():
    from engine.analyst.extract import parse_analyst_extraction

    sm = _empty_sm()
    ctx, _ren, _guild_officer_kesh, _jordan = _cast(sm)
    ctx["_turn_user_input"] = (
        "I tell Mira Ashford the Free Company cipher for tonight is 'cinder-nine-ash'."
    )
    ctx["_turn_narration"] = "Mira repeats cinder-nine-ash once, quietly."
    ctx["characters"] = [
        {"name": "Jordan Reed", "character_id": "jordan", "state": {}},
        {"name": "Mira Ashford", "character_id": "mira", "state": {}},
    ]
    ctx["user_character"] = "jordan"
    ctx["user_character_label"] = "Jordan Reed"
    rows = parse_analyst_extraction(
        json.dumps(
            {
                "changes": [
                    {
                        "type": "secret_discover",
                        "secret_id": "cinder-nine-ash",
                        "confidence": 0.9,
                    }
                ]
            }
        ),
        known_entities=["Jordan Reed", "Mira Ashford"],
        context=ctx,
    )
    assert len(rows) == 1
    assert rows[0]["type"] == "secret_invent"
    assert rows[0]["body"] == "cinder-nine-ash"
    assert rows[0]["about"] == "Mira Ashford"
    assert "Mira Ashford" in rows[0]["audiences"]


def test_spoken_cipher_survives_contractions_and_color_hyphens():
    from engine.analyst.extract import spoken_secret_body

    ctx = {
        "_turn_user_input": (
            "I take Mira Ashford aside at her stall and tell her the Free Company "
            "cipher for tonight is 'cinder-nine-ash', and that Kesh already marked "
            "three of her toll chits against the debt."
        ),
        "_turn_narration": (
            "Mira didn't answer right away. She looked back, gray-green eyes narrow.\n"
            "<Mira Ashford>Cinder-nine-ash. Fine. I'll carry it.</>"
        ),
    }
    assert spoken_secret_body(ctx) == "cinder-nine-ash"


def test_two_quoted_player_secrets_do_not_pick_one():
    from engine.analyst.extract import spoken_secret_body

    ctx = {
        "_turn_user_input": (
            "I tell Mira the cipher is 'cinder-nine-ash' and the watchword is "
            "'ember-salt-wicket'."
        ),
        "_turn_narration": "Mira nods.",
    }
    assert spoken_secret_body(ctx) == ""


def test_short_invent_body_takes_the_spoken_cipher():
    from engine.analyst.extract import parse_analyst_extraction

    sm = _empty_sm()
    ctx, _ren, _guild_officer_kesh, _jordan = _cast(sm)
    ctx["_turn_user_input"] = (
        "I tell Mira Ashford the Free Company cipher for tonight is 'cinder-nine-ash'."
    )
    ctx["_turn_narration"] = "Mira tells Jordan not to say the last word."
    rows = parse_analyst_extraction(
        json.dumps(
            {
                "changes": [
                    {
                        "type": "secret_invent",
                        "about": "world",
                        "body": "cipher",
                        "audiences": ["Mira Ashford"],
                        "confidence": 0.9,
                    }
                ]
            }
        ),
        known_entities=["Jordan Reed", "Mira Ashford", "Ren Carver", "Guild Officer Kesh"],
        context=ctx,
    )
    assert len(rows) == 1
    assert rows[0]["type"] == "secret_invent"
    assert rows[0]["body"] == "cinder-nine-ash"


def test_secret_invent_cap_keeps_the_usable_body():
    from engine.analyst.attributes import split_capped_extractions

    kept, overflow = split_capped_extractions(
        [
            {
                "type": "secret_invent",
                "about": "world",
                "body": "cipher",
                "audiences": ["Mira Ashford"],
                "confidence": 0.95,
            },
            {
                "type": "secret_invent",
                "about": "world",
                "body": "cinder-nine-ash",
                "audiences": ["Mira Ashford"],
                "confidence": 0.8,
            },
        ]
    )
    assert len(kept) == 1
    assert kept[0]["body"] == "cinder-nine-ash"
    assert overflow and overflow[0]["body"] == "cipher"


def test_invent_about_resolves_an_offcast_character_id():
    sm = _empty_sm()
    sm.characters = {
        "guild_officer_kesh": {
            "name": "Guild Officer Kesh",
            "character_id": "guild_officer_kesh",
        }
    }
    ctx, ren, _guild_officer_kesh, _jordan = _cast(sm)
    ctx["characters"] = [
        {"name": "Jordan Reed", "character_id": "jordan", "state": {}},
        ren,
    ]
    stored = store_invented_secret(
        ctx,
        body="cinder-nine-ash",
        about="guild_officer_kesh",
        audiences=["Ren Carver"],
    )
    assert stored["ok"] is True
    rows = session_secrets(ctx)
    assert rows[0]["body"] == "cinder-nine-ash"
    assert rows[0]["about"] == "Guild Officer Kesh"


def test_unspoken_paraphrase_is_not_stored_as_a_new_secret():
    from engine.analyst.extract import parse_analyst_extraction

    ctx = {
        "_turn_user_input": (
            "I ask Mira Ashford again for the Free Company cipher she and I just fixed "
            "tonight — the exact word, not a guess."
        ),
        "_turn_narration": "Mira tells Jordan to keep the cipher in his teeth.",
        "user_character_label": "Jordan Reed",
    }
    drops = []
    rows = parse_analyst_extraction(
        json.dumps(
            {
                "changes": [
                    {
                        "type": "secret_invent",
                        "about": "world",
                        "body": "Jordan already told Mira the company cipher in the market.",
                        "audiences": ["Mira Ashford", "Ren Carver"],
                        "confidence": 0.9,
                    }
                ]
            }
        ),
        known_entities=["Jordan Reed", "Mira Ashford", "Ren Carver"],
        context=ctx,
        drop_reasons_out=drops,
    )
    assert rows == []
    assert drops and drops[0]["reason"] == "unspoken_secret"


def test_paraphrase_invent_body_takes_the_spoken_cipher():
    from engine.analyst.extract import parse_analyst_extraction

    ctx = {
        "_turn_user_input": (
            "I tell Mira Ashford the Free Company cipher for tonight is 'cinder-nine-ash'."
        ),
        "_turn_narration": "Mira tells Jordan to keep the cipher in his teeth.",
        "user_character_label": "Jordan Reed",
    }
    rows = parse_analyst_extraction(
        json.dumps(
            {
                "changes": [
                    {
                        "type": "secret_invent",
                        "about": "world",
                        "body": "Jordan told Mira the Free Company cipher.",
                        "audiences": ["Mira Ashford"],
                        "confidence": 0.9,
                    }
                ]
            }
        ),
        known_entities=["Jordan Reed", "Mira Ashford"],
        context=ctx,
    )
    assert len(rows) == 1
    assert rows[0]["body"] == "cinder-nine-ash"


def test_loose_cipher_fields_normalize_to_invent():
    from engine.analyst.extract import parse_analyst_extraction

    rows = parse_analyst_extraction(
        json.dumps(
            {
                "changes": [
                    {
                        "fact": "cinder-nine-ash",
                        "heard_by": ["Mira Ashford"],
                        "confidence": 0.9,
                    }
                ]
            }
        ),
        known_entities=["Mira Ashford"],
    )
    assert len(rows) == 1
    assert rows[0]["type"] == "secret_invent"
    assert rows[0]["body"] == "cinder-nine-ash"
    assert rows[0]["audiences"] == ["Mira Ashford"]


def test_spoken_cipher_in_a_loose_field_becomes_invent():
    from engine.analyst.extract import parse_analyst_extraction

    ctx = {
        "_turn_user_input": (
            "I tell Mira Ashford the Free Company cipher for tonight is 'cinder-nine-ash'."
        ),
        "_turn_narration": "Mira asks Jordan to say it again.",
        "user_character_label": "Jordan Reed",
        "characters": [
            {"name": "Jordan Reed", "character_id": "jordan_reed"},
            {"name": "Mira Ashford", "character_id": "mira"},
        ],
    }
    rows = parse_analyst_extraction(
        json.dumps({"changes": [{"cipher": "cinder-nine-ash"}]}),
        known_entities=["Jordan Reed", "Mira Ashford"],
        context=ctx,
    )
    assert len(rows) == 1
    assert rows[0]["type"] == "secret_invent"
    assert rows[0]["body"] == "cinder-nine-ash"
    assert "Mira Ashford" in rows[0]["audiences"]


def test_unrelated_rejected_change_does_not_mint_the_spoken_cipher():
    from engine.analyst.extract import parse_analyst_extraction

    ctx = {
        "_turn_user_input": (
            "I tell Mira Ashford the Free Company cipher for tonight is 'cinder-nine-ash'."
        ),
        "_turn_narration": "Mira asks Jordan to say it again.",
        "user_character_label": "Jordan Reed",
    }
    drops = []
    rows = parse_analyst_extraction(
        json.dumps({"changes": [{"note": "Mira looks wary"}]}),
        known_entities=["Jordan Reed", "Mira Ashford"],
        context=ctx,
        drop_reasons_out=drops,
    )
    assert rows == []
    assert drops and drops[0]["reason"] == "normalize_failed"
    assert "note" in drops[0].get("keys", [])


def test_secret_body_without_type_normalizes_to_invent():
    from engine.analyst.extract import parse_analyst_extraction

    rows = parse_analyst_extraction(
        json.dumps(
            {
                "changes": [
                    {
                        "body": "cinder-nine-ash",
                        "audiences": ["Mira Ashford"],
                        "confidence": 0.9,
                    }
                ]
            }
        ),
        known_entities=["Mira Ashford"],
    )
    assert len(rows) == 1
    assert rows[0]["type"] == "secret_invent"
    assert rows[0]["about"] == "world"
    assert rows[0]["body"] == "cinder-nine-ash"


def test_catalog_secret_discover_is_not_rewritten_as_invent():
    from engine.analyst.extract import parse_analyst_extraction

    sm = _sm_with_secret(["Ren Carver"])
    ctx, _ren, _guild_officer_kesh, _jordan = _cast(sm)
    ctx["_turn_user_input"] = "I ask Ren about the kitchen."
    ctx["_turn_narration"] = "Ren mentions the kitchen stash."
    rows = parse_analyst_extraction(
        json.dumps(
            {
                "changes": [
                    {
                        "type": "secret_discover",
                        "entity": "Jordan Reed",
                        "secret_id": "kitchen",
                        "confidence": 0.9,
                    }
                ]
            }
        ),
        known_entities=["Jordan Reed", "Ren Carver"],
        context=ctx,
    )
    assert len(rows) == 1
    assert rows[0]["type"] == "secret_discover"
    assert rows[0]["secret_id"] == "kitchen"


def test_quoted_cipher_is_stored_when_the_extract_misses_it(monkeypatch):
    sm = _empty_sm()
    ctx, _ren, _guild_officer_kesh, _jordan = _cast(sm)
    mira = {
        "name": "Mira Ashford",
        "character_id": "mira",
        "goals": [],
        "enemies": [],
        "personality": "Wary.",
        "state": {},
    }
    ctx["characters"] = list(ctx["characters"]) + [mira]
    ctx["user_character_label"] = "Jordan Reed"
    ctx["_turn_user_input"] = (
        "I tell Mira Ashford the Free Company cipher for tonight is 'cinder-nine-ash'."
    )
    ctx["_turn_narration"] = "Mira tells Jordan Reed to keep it quiet."
    ctx["_analyst_material"] = {"hit": True, "reason": "material_cue"}
    out = _run_analyst(
        ctx,
        json.dumps(
            {
                "changes": [
                    {
                        "type": "relation",
                        "subject": "Jordan Reed",
                        "predicate": "trusts",
                        "object": "Mira Ashford",
                        "confidence": 0.9,
                    }
                ]
            }
        ),
        monkeypatch,
        message=ctx["_turn_user_input"],
    )
    stored = session_secrets(ctx)
    assert len(stored) == 1
    assert stored[0]["body"] == "cinder-nine-ash"
    assert stored[0]["audiences"] == ["Mira Ashford"]
    invented = [
        row
        for row in (out.get("extractions") or [])
        if row.get("type") == "secret_invent" and row.get("committed")
    ]
    assert invented
    assert "body" not in invented[0]


def test_narration_quote_alone_does_not_store_a_cipher(monkeypatch):
    sm = _empty_sm()
    ctx, *_ = _cast(sm)
    ctx["_turn_user_input"] = "I wait by the stall."
    ctx["_turn_narration"] = "Someone in the fog says 'cinder-nine-ash'."
    out = _run_analyst(ctx, '{"changes":[]}', monkeypatch, message="I wait by the stall.")
    assert session_secrets(ctx) == []
    assert out.get("status") in {"skipped", "success"}


def test_punctuated_restatement_stays_the_same_session_secret():
    sm = _empty_sm()
    ctx, ren, _guild_officer_kesh, _jordan = _cast(sm)
    ctx["characters"] = [
        {"name": "Jordan Reed", "character_id": "jordan", "state": {}},
        ren,
        {
            "name": "Mira Ashford",
            "character_id": "mira",
            "state": {},
        },
    ]
    first = store_invented_secret(
        ctx,
        body="cinder-nine-ash",
        about="world",
        audiences=["Mira Ashford"],
    )
    again = store_invented_secret(
        ctx,
        body="Cinder, nine, ash.",
        about="world",
        audiences=["Ren Carver"],
    )
    assert first["ok"] is True
    assert again["ok"] is True
    assert again["id"] == first["id"]
    assert again.get("created") is False
    rows = session_secrets(ctx)
    assert len(rows) == 1
    assert rows[0]["body"] == "cinder-nine-ash"
    assert rows[0]["audiences"] == ["Mira Ashford"]


def test_spoken_lore_sentence_is_not_a_session_secret():
    from engine.analyst.extract import parse_analyst_extraction

    ctx = {
        "_turn_user_input": (
            "I ask Guild Officer Kesh whether ash-lung is real and what the "
            "Cinder Church preaches."
        ),
        "_turn_narration": (
            "<Guild Officer Kesh>Ash-lung is a fact. It's in the medical rolls.</>"
        ),
        "user_character_label": "Jordan Reed",
    }
    drops = []
    rows = parse_analyst_extraction(
        json.dumps(
            {
                "changes": [
                    {
                        "type": "secret_invent",
                        "about": "world",
                        "body": "Ash-lung is a fact.",
                        "audiences": ["Guild Officer Kesh"],
                        "confidence": 1.0,
                    }
                ]
            }
        ),
        known_entities=["Jordan Reed", "Guild Officer Kesh"],
        context=ctx,
        drop_reasons_out=drops,
    )
    assert rows == []
    assert drops and drops[0]["reason"] == "not_spoken_cipher"


def test_spoken_dialogue_paragraph_is_not_a_session_secret():
    sm = _empty_sm()
    ctx, ren, _guild_officer_kesh, _jordan = _cast(sm)
    paragraph = (
        "The cross-lane. The one with no bell on the post. Thieves don't work "
        "where they can be heard. They come through here, cut across the fog "
        "to the far ring, and they're gone before a buyer's hand comes out of "
        "his pocket."
    )
    stored = store_invented_secret(
        ctx,
        body=paragraph,
        about="world",
        audiences=["Ren Carver"],
    )
    assert stored == {"ok": False, "flag": "dialogue_body"}
    assert session_secrets(ctx) == []

    from engine.analyst.extract import parse_analyst_extraction

    ctx["_turn_user_input"] = "I ask Mira which lane the pickpockets use."
    ctx["_turn_narration"] = paragraph
    drops = []
    rows = parse_analyst_extraction(
        json.dumps(
            {
                "changes": [
                    {
                        "type": "secret_invent",
                        "about": "world",
                        "body": paragraph,
                        "audiences": ["Ren Carver"],
                        "confidence": 1.0,
                    }
                ]
            }
        ),
        known_entities=["Jordan Reed", "Ren Carver", "Mira Ashford"],
        context=ctx,
        drop_reasons_out=drops,
    )
    assert rows == []
    assert drops and drops[0]["reason"] == "dialogue_secret"
