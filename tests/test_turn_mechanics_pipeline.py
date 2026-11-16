"""Full TurnPipeline turns that apply occupancy, techniques, status, and ghost damage.

These are offline: narrator LLM is stubbed. Python still runs the live turn order
(combat math → occupancy leave/arrive → narration → post-sync ticks).
"""

from __future__ import annotations

import copy
import json
from unittest.mock import AsyncMock, patch

from engine.chat import process_turn
from engine.context import create_context
from engine.state_manager import StateManager
from tests.narrator_stub import stub_narrator_body, stub_narrator_return


def _narrator_llm(text: str) -> str:
    return stub_narrator_body(text)


_NARRATION = _narrator_llm("The beat lands.")

_LOCATIONS = [
    {"id": "second-cup", "name": "Second Cup", "parent": ""},
    {"id": "apartment", "name": "Apartment", "parent": ""},
    {"id": "living-room", "name": "Living Room", "parent": "Apartment"},
    {"id": "kitchen", "name": "Kitchen", "parent": "Apartment"},
    {"id": "gatehouse", "name": "The Gatehouse", "parent": ""},
]

_WORLD_ROSTER = {
    "clerk": {
        "character_id": "clerk",
        "name": "Cafe Clerk",
        "location": "Second Cup",
        "state": {"stats": {"hp": 30, "max_hp": 30}},
    },
    "kim_pine": {
        "character_id": "kim_pine",
        "name": "Kim Pine",
        "location": "Apartment",
        "state": {"stats": {"hp": 50, "max_hp": 50}},
    },
    "tollkeep_vane": {
        "character_id": "tollkeep_vane",
        "name": "Tollkeep Vane",
        "location": "The Gatehouse",
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    },
}

_EMBER = {
    "id": "ember-lance",
    "name": "Ember Lance",
    "mechanics": {
        "energy_cost": 15,
        "cooldown": 2,
        "applies_status": "Ash Lung",
    },
}


def _player():
    return {
        "name": "Jack Doyle",
        "character_id": "jack",
        "type": "persona",
        "is_player": True,
        "base_techniques": ["ember-lance"],
        "state": {
            "stats": {"hp": 100, "max_hp": 100, "energy": 40, "max_energy": 40},
            "cooldowns": {},
            "status_effects": {},
            "conditions": [],
            "unlocked_techniques": [],
        },
    }


def _live_cafe_cast():
    clerk = copy.deepcopy(_WORLD_ROSTER["clerk"])
    clerk["_presence_origin"] = "occupancy"
    return [
        _player(),
        clerk,
        copy.deepcopy(_WORLD_ROSTER["kim_pine"]),
    ]


def _play_context(*, scene="Second Cup", characters=None):
    sm = StateManager(world_name="standalone")
    sm.locations = copy.deepcopy(_LOCATIONS)
    sm.characters = copy.deepcopy(_WORLD_ROSTER)
    sm.techniques_catalog = {"ember-lance": copy.deepcopy(_EMBER)}
    sm.techniques = {"ember-lance": "Ember Lance"}
    if not isinstance(sm.config, dict):
        sm.config = {}
    ctx = create_context(
        state_manager=sm,
        characters=characters if characters is not None else _live_cafe_cast(),
        user_character="jack",
        scene=scene,
        mode="api",
    )
    ctx["systems"] = {
        "encounters": True,
        "techniques": True,
        "inventory": True,
        "rules_validation": False,
        "analyst": False,
        "memory": False,
        "npc_intent": False,
    }
    return ctx


def _present(ctx):
    return [c.get("name") for c in (ctx.get("characters") or [])]


def _char(ctx, name):
    needle = str(name or "").strip().lower()
    for c in ctx.get("characters") or []:
        if str(c.get("name") or "").strip().lower() == needle:
            return c
        if str(c.get("character_id") or "").strip().lower() == needle:
            return c
    return None


def _departed_npc_names(diag: dict) -> list:
    diag = diag if isinstance(diag, dict) else {}
    explicit = diag.get("explicit_location_move")
    narr = diag.get("narrator_scene_update")
    finalize = explicit.get("finalize") if isinstance(explicit, dict) else {}
    if not isinstance(finalize, dict):
        finalize = narr.get("finalize") if isinstance(narr, dict) else {}
    if not isinstance(finalize, dict):
        finalize = {}
    raw = (
        diag.get("encounter_departed")
        or finalize.get("departed")
        or finalize.get("cast_left_behind")
        or []
    )
    return list(raw) if isinstance(raw, list) else []


def test_player_travel_turn_drops_cafe_staff_keeps_kim_injects_nothing_at_home():
    ctx = _play_context()
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask:
        mock_ask.return_value = (
            stub_narrator_body(
                "You leave Second Cup and walk home.",
                scene_update="Apartment",
            ),
            40,
            10,
            "ok",
        )
        result = process_turn("*Kim and I walk back to the apartment.*", ctx)

    assert "error" not in result
    assert ctx["scene"] == "Apartment"
    names = _present(ctx)
    assert "Jack Doyle" in names
    assert "Kim Pine" in names
    assert "Cafe Clerk" not in names
    assert "Tollkeep Vane" not in names
    diag = result.get("diagnostics") or {}
    assert "Cafe Clerk" in _departed_npc_names(diag)
    move = diag.get("explicit_location_move")
    assert isinstance(move, dict) and move.get("label") == "Apartment"
    loc = (_char(ctx, "Kim Pine") or {}).get("location")
    if isinstance(loc, dict):
        assert str(loc.get("current") or "") == "Apartment"
    else:
        assert str(loc or "") == "Apartment"


def test_player_walk_commits_only_with_narrator_scene_update():
    ctx = _play_context()
    ctx["systems"]["analyst"] = True
    # Cue alone must not mint place — narrator tag is the authority.
    bare = stub_narrator_body("Kim keeps talking. Nobody names a new place.")
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask:
        mock_ask.return_value = (bare, 40, 10, "ok")
        result = process_turn("I walk to the Gatehouse.", ctx)

    assert "error" not in result
    assert "<scene_update>" not in bare
    assert ctx["scene"] == "Second Cup"

    narration = stub_narrator_body(
        "You reach the Gatehouse. The tollkeep waits.",
        scene_update="The Gatehouse",
    )
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask:
        mock_ask.return_value = (narration, 40, 10, "ok")
        result = process_turn("I walk to the Gatehouse.", ctx)

    assert "error" not in result
    assert ctx["scene"] == "The Gatehouse"
    assert "Tollkeep Vane" in _present(ctx)


def test_greeting_does_not_move_the_scene():
    ctx = _play_context()
    ctx["systems"]["analyst"] = True
    narration = stub_narrator_body("Kim looks up.")
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask:
        mock_ask.return_value = (narration, 40, 10, "ok")
        result = process_turn("Hey, Kim.", ctx)

    assert "error" not in result
    assert ctx["scene"] == "Second Cup"


def test_narrator_only_travel_turn_still_runs_occupancy_leave_and_arrive():
    ctx = _play_context()
    narration = stub_narrator_body(
        "You leave Second Cup and walk to the Gatehouse. "
        "The tollkeep is already at the door.",
        scene_update="The Gatehouse",
    )
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask:
        mock_ask.return_value = (narration, 40, 10, "ok")
        result = process_turn("I walk to the Gatehouse.", ctx)

    assert ctx["scene"] == "The Gatehouse"
    names = _present(ctx)
    assert "Cafe Clerk" not in names
    assert "Tollkeep Vane" in names
    diag = result.get("diagnostics") or {}
    assert "Cafe Clerk" in _departed_npc_names(diag)
    encounter = diag.get("encounter") or {}
    assert encounter.get("applied") is True
    assert "Tollkeep Vane" in (encounter.get("names") or [])


def test_kitchen_to_living_room_turn_does_not_despawn_kim():
    kim = copy.deepcopy(_WORLD_ROSTER["kim_pine"])
    ctx = _play_context(scene="Kitchen", characters=[_player(), kim])
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask:
        mock_ask.return_value = stub_narrator_return(
            "You step into the living room.",
            prompt_tokens=20,
            completion_tokens=8,
            scene_update="Living Room",
        )
        process_turn("I go to the living room.", ctx)

    assert ctx["scene"] == "Living Room"
    assert "Kim Pine" in _present(ctx)
    assert "Cafe Clerk" not in _present(ctx)


def test_named_technique_turn_charges_energy_cooldown_and_applies_status(monkeypatch):
    import engine.status_mechanics as sm

    monkeypatch.setattr(
        sm,
        "lookup_status_entry",
        lambda _k: {
            "id": "ash-lung",
            "name": "Ash Lung",
            "mechanics": {
                "tick": {"mode": "lose", "amount": 4, "stat": "hp"},
                "duration_default": 3,
                "auto_expire": True,
            },
        },
    )
    ctx = _play_context(characters=[_player()])
    jack = _char(ctx, "jack")
    assert jack is not None
    start_hp = int(jack["state"]["stats"]["hp"])
    start_energy = int(jack["state"]["stats"]["energy"])

    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask:
        mock_ask.return_value = stub_narrator_return(
            "Jack fires Ember Lance. Ash hangs in the air.",
            prompt_tokens=50,
            completion_tokens=12,
        )
        result = process_turn("/use Ember Lance", ctx)

    assert "error" not in result
    mock_ask.assert_awaited()
    jack = _char(ctx, "jack")
    stats = jack["state"]["stats"]
    assert int(stats["energy"]) == start_energy - 15
    # Charge sets cooldown 2; post-sync decrements it on the same turn.
    cds = jack["state"].get("cooldowns") or {}
    assert int(cds.get("ember-lance") or 0) == 1
    statuses = jack["state"].get("status_effects") or {}
    assert "Ash Lung" in statuses
    # Same-turn status tick applies the DoT once.
    assert int(stats["hp"]) == start_hp - 4
    assert int(statuses["Ash Lung"]) == 2


def test_ash_lung_ticks_again_on_a_second_wait_turn(monkeypatch):
    """DoT is not a one-shot: a later full pipeline turn ticks remaining duration."""
    import engine.status_mechanics as sm

    monkeypatch.setattr(
        sm,
        "lookup_status_entry",
        lambda _k: {
            "id": "ash-lung",
            "name": "Ash Lung",
            "mechanics": {
                "tick": {"mode": "lose", "amount": 4, "stat": "hp"},
                "duration_default": 3,
                "auto_expire": True,
            },
        },
    )
    ctx = _play_context(characters=[_player()])
    jack = _char(ctx, "jack")
    start_hp = int(jack["state"]["stats"]["hp"])

    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask:
        mock_ask.side_effect = [
            stub_narrator_return(
                "Jack fires Ember Lance. Ash hangs in the air.",
                prompt_tokens=50,
                completion_tokens=12,
            ),
            stub_narrator_return(
                "Jack waits it out. The burn still sits in his chest.",
                prompt_tokens=20,
                completion_tokens=8,
            ),
        ]
        first = process_turn("/use Ember Lance", ctx)
        wait = process_turn("I wait here.", ctx)

    assert "error" not in first
    assert "error" not in wait
    jack = _char(ctx, "jack")
    stats = jack["state"]["stats"]
    statuses = jack["state"].get("status_effects") or {}
    assert int(stats["hp"]) == start_hp - 8
    assert int(statuses["Ash Lung"]) == 1
    assert "ember-lance" not in (jack["state"].get("cooldowns") or {})
    assert mock_ask.await_count == 2


def test_second_technique_turn_blocked_until_cooldown_expires():
    ctx = _play_context(characters=[_player()])
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask:
        mock_ask.return_value = (_NARRATION, 20, 8, "ok")
        first = process_turn("/use Ember Lance", ctx)
        blocked = process_turn("/use Ember Lance", ctx)

    assert "error" not in first
    assert "error" not in blocked
    rej = (blocked.get("diagnostics") or {}).get("player_technique_rejection") or {}
    assert "cooldown" in str(rej.get("reason") or "").lower()
    assert mock_ask.await_count == 2
    jack = _char(ctx, "jack")
    assert int(jack["state"]["stats"]["energy"]) == 40 - 15


def test_empty_energy_does_not_charge_or_narrate():
    player = _player()
    player["state"]["stats"]["energy"] = 4
    ctx = _play_context(characters=[player])
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask:
        mock_ask.return_value = (_NARRATION, 20, 8, "ok")
        result = process_turn("/use Ember Lance", ctx)

    assert "error" not in result
    rej = (result.get("diagnostics") or {}).get("player_technique_rejection") or {}
    assert rej.get("reason")
    jack = _char(ctx, "jack")
    assert int(jack["state"]["stats"]["energy"]) == 4
    assert not (jack["state"].get("cooldowns") or {})


def test_unnamed_attack_applies_python_kinetic_vitals():
    ctx = _play_context()
    clerk = _char(ctx, "cafe clerk")
    assert clerk is not None
    start_hp = int(clerk["state"]["stats"]["hp"])
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask:
        mock_ask.return_value = (
            _narrator_llm("The hit lands on the clerk."),
            30,
            10,
            "ok",
        )
        result = process_turn("I punch the Cafe Clerk.", ctx)

    clerk = _char(ctx, "cafe clerk")
    assert int(clerk["state"]["stats"]["hp"]) < start_hp
    py = (result.get("diagnostics") or {}).get("python_vitals") or {}
    assert py.get("applied")


def test_combat_travel_turn_still_drops_staff_without_injecting_vane():
    ctx = _play_context()
    ctx["combat_active"] = True
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask:
        mock_ask.return_value = stub_narrator_return(
            "You run to the Gatehouse, still fighting.",
            scene_update="The Gatehouse",
        )
        result = process_turn("*Kim and I run to the Gatehouse.*", ctx)

    names = _present(ctx)
    assert "Cafe Clerk" not in names
    assert "Kim Pine" in names
    assert "Tollkeep Vane" not in names
    diag = result.get("diagnostics") or {}
    assert "Cafe Clerk" in _departed_npc_names(diag)
    enc = diag.get("encounter") or {}
    assert enc.get("applied") is False
    assert enc.get("reason") in {"combat_active", "dpr_combat"}
    assert ctx["scene"] == "The Gatehouse"


def _rook():
    return {
        "name": "Rook",
        "character_id": "rook",
        "base_techniques": ["ember-lance"],
        "state": {
            "stats": {"hp": 80, "max_hp": 80, "energy": 50, "max_energy": 50},
            "cooldowns": {},
            "status_effects": {},
            "conditions": [],
            "unlocked_techniques": [],
        },
    }


def _fight_cast():
    kim = copy.deepcopy(_WORLD_ROSTER["kim_pine"])
    kim["base_techniques"] = []
    kim.setdefault("state", {}).setdefault("stats", {})
    kim["state"]["stats"].update({"energy": 40, "max_energy": 40})
    kim["state"].setdefault("cooldowns", {})
    kim["state"].setdefault("status_effects", {})
    kim["state"].setdefault("conditions", [])
    return [_player(), kim, _rook()]


async def _task_llm(task, *args, **kwargs):
    if task == "intent":
        payload = {
            "environment": "",
            "actions": [
                {
                    "actor_id": "kim_pine",
                    "action": "uses Crushing Fist",
                    "beat": "finisher",
                    "target_id": "jack",
                },
                {
                    "actor_id": "rook",
                    "action": "fires Ember Lance at Jack",
                    "beat": "a column of fire",
                    "target_id": "jack",
                },
            ],
        }
        return (json.dumps(payload), 12, 8, "ok")
    if task == "referee":
        return ("VALID", 6, 4, "ok")
    if task == "narrator":
        return stub_narrator_return(
            "The melee breaks apart. Rook's lance never forms; "
            "Kim stumbles through an empty swing.",
            prompt_tokens=40,
            completion_tokens=12,
        )
    return ("", 0, 0, "ok")


def test_full_turn_rejects_unknown_npc_technique_and_charges_catalog_use():
    ctx = _play_context(characters=_fight_cast())
    ctx["systems"]["npc_intent"] = True
    ctx["systems"]["rules_validation"] = True
    # Sticky combat required: kinetic-only false combat skips intent.
    ctx["combat_active"] = True
    kim = _char(ctx, "kim_pine")
    rook = _char(ctx, "rook")
    kim_energy = int(kim["state"]["stats"]["energy"])
    rook_energy = int(rook["state"]["stats"]["energy"])

    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask:
        mock_ask.side_effect = _task_llm
        result = process_turn("I punch Rook.", ctx)

    assert "error" not in result
    assert result.get("blocked") is not True
    kim = _char(ctx, "kim_pine")
    rook = _char(ctx, "rook")
    assert int(kim["state"]["stats"]["energy"]) == kim_energy
    assert int(rook["state"]["stats"]["energy"]) == rook_energy - 15
    # Charge 2, same-turn tick to 1.
    assert int((rook["state"].get("cooldowns") or {}).get("ember-lance") or 0) == 1
    rejections = (result.get("diagnostics") or {}).get("npc_technique_rejections") or []
    assert any(
        r.get("npc") == "Kim Pine" and r.get("reason") == "unknown_technique"
        for r in rejections
    )
    parsed = (result.get("diagnostics") or {}).get("npc_decisions_parsed") or {}
    actions = parsed.get("actions") or []
    kim_row = next((a for a in actions if a.get("actor_id") == "kim_pine"), None)
    assert kim_row is not None
    assert "Crushing Fist" not in str(kim_row.get("action") or "")
    tasks = [c.args[0] for c in mock_ask.await_args_list if c.args]
    assert "intent" in tasks
    assert "narrator" in tasks


def test_full_turn_hard_rule_block_restores_player_technique_charge():
    ctx = _play_context(characters=_fight_cast())
    ctx["systems"]["npc_intent"] = True
    ctx["systems"]["rules_validation"] = True
    jack = _char(ctx, "jack")
    start_energy = int(jack["state"]["stats"]["energy"])

    hard_rules = [
        {
            "id": 1,
            "rule_text": "Named fire techniques are forbidden at Second Cup.",
            "trigger_terms_json": None,
            "bucket": "world",
            "bucket_label": "",
        }
    ]

    async def _blocked_llm(task, *args, **kwargs):
        if task == "intent":
            return (
                json.dumps({"environment": "", "actions": []}),
                4,
                2,
                "ok",
            )
        raise AssertionError(f"unexpected llm task {task!r}")

    with (
        patch(
            "engine.pipeline.turn_referee_intent.collect_hard_rules",
            return_value=hard_rules,
        ),
        patch(
            "engine.pipeline.turn_referee_intent.backfill_uncompiled",
            lambda *_a, **_k: None,
        ),
        patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask,
    ):
        mock_ask.side_effect = _blocked_llm
        result = process_turn("/use Ember Lance", ctx)

    assert result.get("blocked") is True
    assert result.get("reason") == "rule_violation"
    jack = _char(ctx, "jack")
    assert int(jack["state"]["stats"]["energy"]) == start_energy
    assert not (jack["state"].get("cooldowns") or {})
    tasks = [c.args[0] for c in mock_ask.await_args_list if c.args]
    assert "referee" not in tasks
    assert "narrator" not in tasks
