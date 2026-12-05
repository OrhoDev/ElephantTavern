"""Deep mocked mechanic pass: ~18 turns covering DPR, occupancy, combat math,
intent, defeated presence, retrieval, Analyst/ESE, and slash commands.

No live providers. pytest's autouse DB fixture covers CI; pin_memory_db when
run as a script.

Usage:
  python scripts/mechanic_long_sim.py
  pytest tests/test_mechanic_long_sim.py -q
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_sim():
    import importlib.util

    script = ROOT / "scripts" / "simulate_state_pipeline.py"
    spec = importlib.util.spec_from_file_location("simulate_state_pipeline", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_SIM = _load_sim()
BeatResult = _SIM.BeatResult
build_play_context = _SIM.build_play_context
pin_memory_db = _SIM.pin_memory_db


def _changes(*rows: Dict[str, Any]) -> str:
    return json.dumps({"changes": list(rows)})


def _narration(
    text: str,
    *,
    speaker: str = "Mira Ashford",
    line: str = "Hold the line.",
    scene_update: str = "",
    present: str = "",
) -> str:
    pad = (
        " The ash drifts across the stone threshold while the lanterns hum steadily "
        "against the cold wind, casting long shadows over the cobblestones and the iron gate."
    )
    body = f"{text}{pad}\n\n<{speaker}>{line}</>"
    site = str(scene_update or "").strip()
    if site:
        body = f"{body}\n<scene_update>{site}</scene_update>"
    who = str(present or "").strip()
    if who:
        body = f"{body}\n<present>{who}</present>"
    return body


def _add_npc(ctx: Dict[str, Any], character_id: str) -> Dict[str, Any]:
    sm = ctx["state_manager"]
    raw = deepcopy(sm.get_character(character_id) or sm.characters[character_id])
    if not isinstance(raw, dict):
        raise RuntimeError(f"missing character {character_id}")
    raw.setdefault("state", {})
    raw["state"].setdefault(
        "stats",
        {"hp": 100, "max_hp": 100, "energy": 80, "max_energy": 100},
    )
    raw["state"].setdefault("relationships", {})
    raw["state"].setdefault("inventory", [])
    raw["state"].setdefault("unlocked_techniques", [])
    raw["character_id"] = character_id
    raw["is_player"] = False
    raw["location"] = {"current": ctx.get("scene") or ""}
    names = {str(c.get("name") or "").lower() for c in ctx["characters"]}
    if str(raw.get("name") or "").lower() not in names:
        ctx["characters"].append(raw)
    return raw


def _char(ctx: Dict[str, Any], name: str) -> Dict[str, Any]:
    from engine.context import get_active_character

    found = get_active_character(ctx, name)
    if not found:
        raise RuntimeError(f"missing {name}")
    return found


def _hp(ctx: Dict[str, Any], name: str) -> int:
    stats = (_char(ctx, name).get("state") or {}).get("stats") or {}
    return int(stats.get("hp") if stats.get("hp") is not None else -1)


def _energy(ctx: Dict[str, Any], name: str) -> int:
    stats = (_char(ctx, name).get("state") or {}).get("stats") or {}
    return int(stats.get("energy") if stats.get("energy") is not None else -1)


def _names(ctx: Dict[str, Any]) -> List[str]:
    return [str(c.get("name") or "") for c in ctx.get("characters") or []]


def _unlock_player(ctx: Dict[str, Any], *techs: str) -> None:
    jordan = _char(ctx, "Jordan Reed")
    owned = jordan.setdefault("state", {}).setdefault("unlocked_techniques", [])
    for tid in techs:
        if tid not in owned:
            owned.append(tid)


@contextmanager
def _offline_memory():
    """Keep retrieval on BM25. Live embedders would stall a mocked sim for minutes."""
    with ExitStack() as stack:
        stack.enter_context(patch("engine.memory.retrieval.get_embedding", return_value=None))
        stack.enter_context(patch("engine.memory.retrieval._embed_and_store_event", return_value=None))
        stack.enter_context(patch("engine.embedding.embed_text", return_value=None))
        stack.enter_context(
            patch("engine.embedding.embed_text_with_meta", return_value=(None, "offline"))
        )
        stack.enter_context(patch("engine.embedding._cached_ollama_reachable", return_value=False))
        stack.enter_context(patch("engine.referenced_entities.embed_text", return_value=None))
        yield


async def _turn(
    ctx: Dict[str, Any],
    user_input: str,
    *,
    narration: str = "The scene holds.",
    speaker: str = "Mira Ashford",
    line: str = "Yeah.",
    analyst_json: str = '{"changes": []}',
    intent_json: Optional[str] = None,
    captured: Optional[Dict[str, str]] = None,
    scene_update: str = "",
    present: str = "",
) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any], List[str]]:
    import engine.llm_router as llm_router_mod
    import engine.pipeline as pipeline_mod
    import engine.pipeline.turn_post_sync as post_sync_mod
    from engine.context import build_decision_prompt, build_prompt, commit_pending_turn_to_history
    from engine.pipeline import TurnPipeline

    commit_pending_turn_to_history(ctx)
    tasks: List[str] = []
    bag = captured if captured is not None else {}
    intent_blob = intent_json or json.dumps({"environment_event": ""})
    narr_blob = _narration(
        narration,
        speaker=speaker,
        line=line,
        scene_update=scene_update,
        present=present,
    )

    def spy_build_prompt(context, user_input, npc_decisions="", tier="tier3"):
        prompt = build_prompt(context, user_input, npc_decisions=npc_decisions, tier=tier)
        bag["narrator"] = prompt
        bag["decision"] = build_decision_prompt(context, user_input) or ""
        return prompt

    async def fake_llm_ask(task, prompt, system="", **kwargs):
        tasks.append(str(task))
        bag[str(task)] = str(prompt or "")
        if task == "referee":
            return "VALID", 8, 2, None
        if task == "intent":
            return intent_blob, 10, 10, None
        if task == "narrator":
            return narr_blob, 40, 80, None
        return analyst_json, 10, 10, None

    def fake_ask_sync(task, prompt, system="", **kwargs):
        blob = f"{prompt or ''} {system or ''}".lower()
        if "extract" in blob or "changes" in blob:
            return analyst_json, 10, 10, None
        return '{"validations": []}', 5, 5, None

    def fake_analyst_ask(prompt, system="", temperature=0.2, max_tokens=512, **kwargs):
        bag["analyst"] = str(prompt or "")
        return analyst_json, 10, 10, None

    def fake_classifier_ask(prompt, system="", temperature=0.1, max_tokens=256, **kwargs):
        return '{"validations": []}', 5, 5, None

    with (
        patch.object(pipeline_mod, "build_prompt", side_effect=spy_build_prompt),
        patch.object(pipeline_mod, "llm_ask", side_effect=fake_llm_ask),
        patch.object(pipeline_mod, "make_analyst_ask_fns", return_value=fake_analyst_ask),
        patch.object(pipeline_mod, "make_classifier_ask_fns", return_value=fake_classifier_ask),
        patch.object(llm_router_mod, "make_analyst_ask_fns", return_value=fake_analyst_ask),
        patch.object(llm_router_mod, "make_classifier_ask_fns", return_value=fake_classifier_ask),
        patch.object(post_sync_mod, "make_analyst_ask_fns", return_value=fake_analyst_ask),
        patch.object(post_sync_mod, "make_classifier_ask_fns", return_value=fake_classifier_ask),
        patch.object(llm_router_mod, "ask_sync", side_effect=fake_ask_sync),
    ):
        pipe = TurnPipeline(user_input, ctx, defer_analyst=False)
        result = await pipe.run()
        diag = (
            ((result or {}).get("diagnostics") if isinstance(result, dict) else None)
            or pipe.tc.diagnostics
            or {}
        )
        if isinstance(result, dict) and result.get("error"):
            diag = dict(diag)
            diag["error"] = result.get("error")
        return result, diag, tasks


def _run(*args, **kwargs):
    return asyncio.run(_turn(*args, **kwargs))


def run_long_sim() -> List[BeatResult]:
    with _offline_memory():
        return _run_long_sim_impl()


def _run_long_sim_impl() -> List[BeatResult]:
    from engine.chat import handle_command
    from engine.combat_state import is_defeated, sync_incapacitation_from_hp
    from engine.presence import encounter_blocker, try_schedule_encounter
    from engine.memory_store import ensure_memory_event_id, log_event, resolve_memory_event_id

    out: List[BeatResult] = []
    ctx = build_play_context(scene="Crossing Gate")
    ensure_memory_event_id(ctx)
    _unlock_player(ctx, "ember-lance", "ash-veil")
    captured: Dict[str, str] = {}

    def rec(name: str, ok: bool, detail: str = "") -> None:
        out.append(BeatResult(name, bool(ok), detail))

    # 1. Social greeting — 1 NPC, skip intent/referee, no combat_status.
    _, diag, tasks = _run(
        ctx,
        "Hey Mira, you ready?",
        narration="Mira nods once at the Crossing Gate.",
        captured=captured,
    )
    dpr = diag.get("dpr") or {}
    rec(
        "t01_social_skip_intent_referee",
        dpr.get("mode") == "social"
        and "intent" not in tasks
        and "referee" not in tasks
        and "<combat_status>" not in (captured.get("narrator") or "")
        and ctx.get("combat_active") is not True,
        f"dpr={dpr.get('mode')} tasks={tasks} combat_status={'<combat_status>' in (captured.get('narrator') or '')}",
    )

    # 2. Social talk stays social.
    _, diag, tasks = _run(
        ctx,
        "What's the Guild charging today?",
        narration="Mira glances at the queue and keeps her voice low.",
        captured=captured,
    )
    rec(
        "t02_social_talk",
        (diag.get("dpr") or {}).get("mode") == "social" and "intent" not in tasks,
        f"dpr={(diag.get('dpr') or {}).get('mode')} tasks={tasks}",
    )

    # 3. Walk to Ember Market — location extract / scene change.
    _, diag, tasks = _run(
        ctx,
        "*We walk into Ember Market.*",
        narration="Ash-fog stalls open around them. Ember-salt glints in paper twists.",
        speaker="Mira Ashford",
        line="Keep your chit visible.",
        scene_update="Ember Market",
        present="Mira Ashford",
        analyst_json=_changes(
            {
                "type": "attribute",
                "entity": "Jordan Reed",
                "attribute": "location.current",
                "new_value": "Ember Market",
                "confidence": 0.95,
            }
        ),
        captured=captured,
    )
    scene = str(ctx.get("scene") or "")
    loc = diag.get("explicit_location_move") or {}
    rec(
        "t03_location_ember_market",
        "Ember Market" in scene or str(loc.get("label") or loc.get("location") or "").find("Ember") >= 0
        or "Ember Market" in json.dumps(loc),
        f"scene={scene!r} loc={loc} dpr={(diag.get('dpr') or {}).get('mode')}",
    )

    # 4. Occupancy check after travel (authored occupants or a clean skip, not a crash).
    enc = diag.get("encounter") or {}
    rec(
        "t04_occupancy_ran",
        isinstance(enc, dict) and "reason" in enc,
        f"encounter={enc}",
    )

    # 5. A punch stays social at DPR. The analyst may still propose the fight.
    _, diag, tasks = _run(
        ctx,
        "*I punch Mira.*",
        narration="The punch connects. Mira's breath leaves her.",
        speaker="Mira Ashford",
        line="That actually hurt.",
        analyst_json=_changes(
            {
                "type": "combat_state",
                "combat_active": True,
                "evidence": "punch connects",
                "confidence": 0.94,
            },
            {
                "type": "vitals_delta",
                "entity": "Mira Ashford",
                "impact_severity": "medium",
                "ce_delta": 0,
                "condition_applied": "none",
                "condition_removed": "none",
                "confidence": 0.93,
            },
        ),
        captured=captured,
    )
    rec(
        "t05_punch_stays_social",
        (diag.get("dpr") or {}).get("mode") == "social"
        and (diag.get("dpr") or {}).get("combat_active") is False
        and "intent" not in tasks,
        f"dpr={diag.get('dpr')} tasks={tasks} hp={_hp(ctx, 'Mira Ashford')} combat={ctx.get('combat_active')}",
    )

    # 6. Occupancy blocked mid-fight, no last-seen stamp from the blocker.
    ctx["combat_active"] = True
    ctx.pop("_encounter_last_location", None)
    blocker = encounter_blocker(ctx)
    blocked = try_schedule_encounter(ctx)
    rec(
        "t06_occupancy_blocked_in_combat",
        blocker in ("combat_active", "dpr_combat")
        and blocked.get("applied") is False
        and "_encounter_last_location" not in ctx,
        f"blocker={blocker} outcome={blocked}",
    )

    # 7. Named technique — Caldera Sprint catalog cost 8 before prompt.
    energy_before = _energy(ctx, "Jordan Reed")
    _, diag, tasks = _run(
        ctx,
        "/use Caldera Sprint I burst across the stall ring.",
        narration="Jordan's boots hammer wet ash between the stalls.",
        speaker="Mira Ashford",
        line="Don't lose me in the fog.",
        analyst_json=_changes(
            {
                "type": "combat_state",
                "combat_active": True,
                "confidence": 0.9,
            }
        ),
        captured=captured,
    )
    energy_after = _energy(ctx, "Jordan Reed")
    rec(
        "t07_caldera_sprint_energy",
        (diag.get("dpr") or {}).get("is_combat_move") is True
        and energy_after == energy_before - 8
        and "<combat_status>" in (captured.get("narrator") or ""),
        f"energy {energy_before}->{energy_after} dpr={diag.get('dpr')}",
    )

    # 8. Two more NPCs — intent runs for coordination (needs sticky combat).
    _add_npc(ctx, "ren_carver")
    _add_npc(ctx, "guild_officer_kesh")
    ctx["combat_active"] = True
    _, diag, tasks = _run(
        ctx,
        "*I swing at Kesh while Mira covers the left aisle.*",
        narration="Ren ducks behind a salt crate. Kesh raises a baton.",
        speaker="Ren Carver",
        line="Not the stall, not the stall!",
        intent_json=json.dumps(
            {
                "environment": "A crate tips.",
                "actions": [
                    {"actor_id": "mira_ashford", "action": "flanks left", "beat": "cover", "target_id": "guild_officer_kesh"},
                    {"actor_id": "ren_carver", "action": "dives for cover", "beat": "panic", "target_id": "crate"},
                    {"actor_id": "guild_officer_kesh", "action": "raises baton", "beat": "official", "target_id": "jordan_reed"},
                ],
            }
        ),
        analyst_json=_changes({"type": "combat_state", "combat_active": True, "confidence": 0.9}),
        captured=captured,
    )
    rec(
        "t08_two_plus_npc_intent",
        (diag.get("dpr") or {}).get("mode") == "combat"
        and "intent" in tasks
        and (diag.get("dpr") or {}).get("npc_count", 0) >= 2,
        f"dpr={diag.get('dpr')} tasks={tasks} roster={_names(ctx)}",
    )

    # 9. Fatal hit on Mira — still on roster, incapacitated.
    _, diag, tasks = _run(
        ctx,
        "*I drive my elbow into Mira by accident in the crush.*",
        narration="Mira hits the boards and does not get up.",
        speaker="Mira Ashford",
        line="I am fine.",
        analyst_json=_changes(
            {
                "type": "vitals_delta",
                "entity": "Mira Ashford",
                "impact_severity": "fatal",
                "ce_delta": 0,
                "condition_applied": "none",
                "condition_removed": "none",
                "confidence": 0.96,
            },
            {"type": "combat_state", "combat_active": True, "confidence": 0.9},
        ),
        captured=captured,
    )
    mira = _char(ctx, "Mira Ashford")
    sync_incapacitation_from_hp(mira)
    rec(
        "t09_mira_incapacitated_still_present",
        _hp(ctx, "Mira Ashford") == 0
        and is_defeated(mira)
        and "Mira Ashford" in _names(ctx),
        f"hp={_hp(ctx, 'Mira Ashford')} defeated={is_defeated(mira)} roster={_names(ctx)}",
    )

    # 10. Defeated Mira cannot speak; structured dialogue is stripped.
    ctx["combat_active"] = True
    dialogue_panels = []
    result, diag, tasks = _run(
        ctx,
        "I hold my ground over Mira.",
        narration="Mira stays down. Ren shouts from the crate.",
        speaker="Mira Ashford",
        line="I am fine.",
        intent_json=json.dumps(
            {
                "environment": "",
                "actions": [
                    {"actor_id": "ren_carver", "action": "stays behind crate", "beat": "fear", "target_id": "self"},
                    {"actor_id": "guild_officer_kesh", "action": "advances", "beat": "duty", "target_id": "jordan_reed"},
                ],
            }
        ),
        analyst_json=_changes({"type": "combat_state", "combat_active": True, "confidence": 0.9}),
        captured=captured,
    )
    panels = (result or {}).get("panels") if isinstance(result, dict) else []
    for p in panels or []:
        if isinstance(p, dict) and p.get("type") == "dialogue":
            dialogue_panels.append(p)
    mira_spoke = any(
        "I am fine" in str(p.get("text") or "") or str(p.get("speaker") or "") == "Mira Ashford"
        for p in dialogue_panels
    )
    rec(
        "t10_defeated_dialogue_stripped",
        mira_spoke is False
        and "Mira Ashford" in (captured.get("narrator") or "")
        and (
            "PRESENT BUT DEFEATED" in (captured.get("narrator") or "")
            or "Defeated/incapacitated" in (captured.get("narrator") or "")
            or "Incapacitated (present, unable to act or speak)" in (captured.get("narrator") or "")
        ),
        f"dialogue_panels={dialogue_panels} structured={diag.get('narration_structured')} "
        f"present_line={'PRESENT BUT DEFEATED' in (captured.get('narrator') or '') or 'Defeated/incapacitated' in (captured.get('narrator') or '')}",
    )

    # 11. Intent still sees Mira as present/incapacitated, but she is not an actor.
    decision = captured.get("decision") or ""
    rec(
        "t11_intent_defeated_not_actor",
        "## Mira Ashford" in decision
        and ("DEFEATED" in decision or "incapacitated" in decision.lower())
        and not re.search(r'"Mira Ashford"\s*:\s*\{\s*"action"', decision)
        and "intent" in tasks,
        f"has_header={'## Mira Ashford' in decision} json_actor="
        f"{bool(re.search(r'\"Mira Ashford\"\\s*:\\s*\\{{\\s*\"action\"', decision))} tasks={tasks}",
    )

    # 12. Ember Lance catalog cost 15.
    energy_before = _energy(ctx, "Jordan Reed")
    _, diag, tasks = _run(
        ctx,
        "/use Ember Lance I drive heat along the baton line.",
        narration="A short heat-line pops off the rod. Cloth smokes.",
        speaker="Ren Carver",
        line="Guild crime if they saw that.",
        analyst_json=_changes({"type": "combat_state", "combat_active": True, "confidence": 0.9}),
        captured=captured,
    )
    rec(
        "t12_ember_lance_energy",
        (diag.get("dpr") or {}).get("is_combat_move") is True
        and _energy(ctx, "Jordan Reed") == energy_before - 15
        and not diag.get("error"),
        f"energy {energy_before}->{_energy(ctx, 'Jordan Reed')} dpr={diag.get('dpr')} err={diag.get('error')}",
    )

    energy_before = _energy(ctx, "Jordan Reed")
    _, diag, tasks = _run(
        ctx,
        "/use Ash Veil I throw pinch-ash across the aisle.",
        narration="Ash hangs in a dull curtain. Ren coughs behind the crate.",
        speaker="Ren Carver",
        line="I can't see the officer.",
        analyst_json=_changes({"type": "combat_state", "combat_active": True, "confidence": 0.9}),
        captured=captured,
    )
    rec(
        "t12b_ash_veil_energy",
        (diag.get("dpr") or {}).get("is_combat_move") is True
        and _energy(ctx, "Jordan Reed") == energy_before - 10
        and not diag.get("error"),
        f"energy {energy_before}->{_energy(ctx, 'Jordan Reed')} dpr={diag.get('dpr')} err={diag.get('error')}",
    )

    # 13. Mira-only aside must not land in the omniscient narrator while others
    # are on stage (scene ⊆ witnesses).
    sid = resolve_memory_event_id(ctx)
    log_event(
        sid,
        int(ctx.get("turn_count") or 1),
        "turn",
        "Mira whispered the watchword cinder-nine at the inner wicket alone.",
        witnesses=["Mira Ashford"],
    )
    from engine.context import build_prompt

    mem_prompt = build_prompt(ctx, "What passphrase did I use at the wicket?")
    rec(
        "t13_private_memory_not_in_narrator",
        "cinder-nine" not in mem_prompt.lower(),
        f"prompt_has_watchword={'cinder-nine' in mem_prompt.lower()} chars={len(mem_prompt)}",
    )

    # 14. Public witnessed event may be retrieved (both on stage).
    log_event(
        sid,
        int(ctx.get("turn_count") or 1) + 1,
        "turn",
        "Mira and Jordan argued about Guild tolls in the chapel yard.",
        witnesses=["Jordan Reed", "Mira Ashford", "Ren Carver", "Guild Officer Kesh"],
    )
    from engine.memory.retrieval import retrieve_memory_context

    pub_hits = retrieve_memory_context(
        "Guild tolls chapel yard",
        session_id=sid,
        limit_per_source=8,
        total_limit=8,
        include_graph=False,
        config={"memory_retrieval_mode": "legacy_fill"},
        scene_names=_names(ctx),
    )
    pub_blob = " ".join(str(h.get("content") or "") for h in pub_hits)
    rec(
        "t14_scene_public_memory_allowed",
        "cinder-nine" not in pub_blob.lower(),
        f"hits={len(pub_hits)} blob={pub_blob[:180]!r}",
    )

    # 15. Despawn Kesh; Mira stays as the downed body.
    _, diag, tasks = _run(
        ctx,
        "Kesh peels off into the fog after the heat-line.",
        narration="Kesh is gone between stalls. Mira is still on the boards.",
        speaker="Ren Carver",
        line="Officer's gone. She's not.",
        analyst_json=_changes(
            {
                "type": "despawn_entity",
                "entity_id": "guild_officer_kesh",
                "evidence": "Kesh leaves into the fog",
                "confidence": 0.92,
            },
            {"type": "combat_state", "combat_active": True, "confidence": 0.85},
        ),
        captured=captured,
    )
    rec(
        "t15_despawn_kesh_mira_remains",
        not any("Kesh" in n for n in _names(ctx))
        and "Mira Ashford" in _names(ctx)
        and is_defeated(_char(ctx, "Mira Ashford")),
        f"roster={_names(ctx)}",
    )

    # 16. Combat ends.
    _, diag, tasks = _run(
        ctx,
        "I lower my hands. Nobody else is swinging.",
        narration="The market noise rushes back. Mira still does not rise.",
        speaker="Ren Carver",
        line="It's over. Check her.",
        analyst_json=_changes(
            {
                "type": "combat_state",
                "combat_active": False,
                "evidence": "fighting stops",
                "confidence": 0.93,
            }
        ),
        captured=captured,
    )
    rec(
        "t16_combat_ends",
        ctx.get("combat_active") is False,
        f"combat_active={ctx.get('combat_active')} dpr={(diag.get('dpr') or {}).get('mode')}",
    )

    # 17. Social kneel — defeated Mira still on SCENE ROSTER, no act/speak slot.
    _, diag, tasks = _run(
        ctx,
        "I kneel beside Mira.",
        narration="Jordan kneels. Mira's chest still moves. Ren stays back.",
        speaker="Ren Carver",
        line="Don't jostle her.",
        captured=captured,
    )
    narr = captured.get("narrator") or ""
    rec(
        "t17_social_roster_keeps_defeated",
        (diag.get("dpr") or {}).get("mode") == "social"
        and "Mira Ashford" in narr
        and (
            "Defeated/incapacitated" in narr
            or "PRESENT BUT DEFEATED" in narr
            or "DEFEATED" in narr
            or "Incapacitated (present, unable to act or speak)" in narr
        )
        and "<combat_status>" not in narr
        and "intent" not in tasks,
        f"dpr={(diag.get('dpr') or {}).get('mode')} tasks={tasks} "
        f"defeated_note={'DEFEATED' in narr}",
    )

    # 18. /heal no-ops while Incapacitated; RAM recover then she can act.
    mira = _char(ctx, "Mira Ashford")
    heal_events: List[str] = []
    handle_command("/heal 20 Mira Ashford", ctx, heal_events)
    rec(
        "t18a_heal_noop_while_incapacitated",
        _hp(ctx, "Mira Ashford") == 0 and is_defeated(mira) and not heal_events,
        f"hp={_hp(ctx, 'Mira Ashford')} defeated={is_defeated(mira)} events={heal_events}",
    )
    mira["state"]["stats"]["hp"] = 40
    sync_incapacitation_from_hp(mira)
    _, diag, tasks = _run(
        ctx,
        "Mira, can you hear me?",
        narration="Mira's eyes open. She drags in a raw breath.",
        speaker="Mira Ashford",
        line="Don't... don't say my name that loud.",
        captured=captured,
    )
    allowed = ""
    narr_prompt = captured.get("narrator") or ""
    for marker in ("Active cast:", "Scene cast:", "ALLOWED TO ACT/SPEAK:", "SCENE ROSTER"):
        if marker in narr_prompt:
            allowed = narr_prompt.split(marker, 1)[1].split("\n")[0]
            break
    rec(
        "t18_mira_recovered_can_act",
        not is_defeated(mira)
        and _hp(ctx, "Mira Ashford") == 40
        and "Mira Ashford" in allowed
        and "PRESENT BUT DEFEATED" not in allowed,
        f"defeated={is_defeated(mira)} hp={_hp(ctx, 'Mira Ashford')} roster_line={allowed[:160]!r}",
    )

    # 19. A shove does not flip DPR by itself. The referee stays narrator-enforced.
    _, diag, tasks = _run(
        ctx,
        "*I shove Ren aside as Kesh's men shout from the fog.*",
        narration="Ren stumbles, catches the crate, and stays on his feet.",
        speaker="Ren Carver",
        line="Hands off the salt!",
        analyst_json=_changes({"type": "combat_state", "combat_active": True, "confidence": 0.9}),
        captured=captured,
    )
    rec(
        "t19_shove_referee_stays_narrator",
        str((diag.get("referee_skip") or {}).get("reason") or "") == "narrator_enforced",
        f"tasks={tasks} referee_skip={diag.get('referee_skip')} dpr={diag.get('dpr')}",
    )

    # 20. Malformed Analyst JSON does not auto-commit.
    hp_before = _hp(ctx, "Ren Carver")
    _, diag, tasks = _run(
        ctx,
        "*I punch the crate beside Ren.*",
        narration="Ren rights the crate and does not look at Mira.",
        speaker="Ren Carver",
        line="Leave it.",
        analyst_json="{not json",
        captured=captured,
    )
    rec(
        "t20_malformed_analyst_no_autocommit",
        _hp(ctx, "Ren Carver") == hp_before
        and str((diag.get("analyst_pipeline") or {}).get("status") or "") == "error"
        and str((diag.get("analyst_pipeline") or {}).get("reason") or "") == "invalid_json",
        f"hp {hp_before}->{_hp(ctx, 'Ren Carver')} pipeline={diag.get('analyst_pipeline')}",
    )

    return out


def main() -> int:
    pin = pin_memory_db()
    try:
        results = run_long_sim()
    finally:
        pin.close()
    width = max((len(r.name) for r in results), default=8)
    failed = [r for r in results if not r.ok]
    print()
    print("=== Mechanic long sim (mocked LLM) ===")
    for r in results:
        mark = "PASS" if r.ok else "FAIL"
        print(f"{r.name:<{width}}  {mark:<5}  {r.detail}")
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
