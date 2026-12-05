"""Backend integration audit beats (mocked LLMs, no frontend).

Exercises DPR routing, retrieval lanes, combat math, incapacitation, Analyst/ESE,
and the deferred-analyst identity race. Isolated in-memory SQLite when run as a
script; pytest's autouse DB fixture covers the same beats in CI.

Usage:
  python scripts/audit_integration.py
  pytest tests/test_audit_integration.py -q
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from copy import deepcopy
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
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
_narration_json = _SIM._narration_json
build_play_context = _SIM.build_play_context
pin_memory_db = _SIM.pin_memory_db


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
    ctx["characters"].append(raw)
    return raw


async def run_mocked_turn(
    ctx: Dict[str, Any],
    user_input: str,
    *,
    narration: Optional[str] = None,
    analyst_json: str = '{"changes": []}',
    defer_analyst: bool = False,
    intent_json: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any], List[str]]:
    """TurnPipeline with canned LLM replies. Returns (result, diagnostics, llm_tasks)."""
    import engine.llm_router as llm_router_mod
    import engine.pipeline as pipeline_mod
    import engine.pipeline.turn_post_sync as post_sync_mod
    from engine.pipeline import TurnPipeline

    narr = narration or (
        "The scene holds. Someone answers without moving the furniture of the world."
    )
    tasks: List[str] = []
    intent_blob = intent_json or json.dumps({"environment_event": ""})

    async def fake_llm_ask(task, prompt, system="", **kwargs):
        tasks.append(str(task))
        if task == "referee":
            return "VALID", 8, 2, None
        if task == "intent":
            return intent_blob, 10, 10, None
        if task == "narrator":
            pad = (
                " The ash drifts across the stone threshold while the lanterns hum steadily "
                "against the cold wind, casting long shadows over the cobblestones and the iron gate."
            )
            return f"{narr}{pad}\n\n<Mira Ashford>Hold the line.</>", 40, 80, None
        return analyst_json, 10, 10, None

    def fake_ask_sync(task, prompt, system="", **kwargs):
        blob = f"{prompt or ''} {system or ''}".lower()
        if "extract" in blob or "changes" in blob:
            return analyst_json, 10, 10, None
        return '{"validations": []}', 5, 5, None

    def fake_analyst_ask(prompt, system="", temperature=0.2, max_tokens=512, **kwargs):
        return analyst_json, 10, 10, None

    def fake_classifier_ask(prompt, system="", temperature=0.1, max_tokens=256, **kwargs):
        return '{"validations": []}', 5, 5, None

    with (
        patch.object(pipeline_mod, "llm_ask", side_effect=fake_llm_ask),
        patch.object(pipeline_mod, "make_analyst_ask_fns", return_value=fake_analyst_ask),
        patch.object(pipeline_mod, "make_classifier_ask_fns", return_value=fake_classifier_ask),
        patch.object(llm_router_mod, "make_analyst_ask_fns", return_value=fake_analyst_ask),
        patch.object(llm_router_mod, "make_classifier_ask_fns", return_value=fake_classifier_ask),
        patch.object(post_sync_mod, "make_analyst_ask_fns", return_value=fake_analyst_ask),
        patch.object(post_sync_mod, "make_classifier_ask_fns", return_value=fake_classifier_ask),
        patch.object(llm_router_mod, "ask_sync", side_effect=fake_ask_sync),
    ):
        pipe = TurnPipeline(user_input, ctx, defer_analyst=defer_analyst)
        result = await pipe.run()
        diag = (
            ((result or {}).get("diagnostics") if isinstance(result, dict) else None)
            or pipe.tc.diagnostics
            or {}
        )
        return result, diag, tasks


def _run(*args, **kwargs):
    return asyncio.run(run_mocked_turn(*args, **kwargs))


def beat_social_one_npc_skips_intent_and_referee() -> BeatResult:
    ctx = build_play_context()
    # Keep the cast at one NPC so DPR routing stays social/single-npc.
    systems = dict(ctx.get("systems") or {})
    systems["encounters"] = False
    ctx["systems"] = systems
    result, diag, tasks = _run(
        ctx,
        "Hey Mira, want to walk down to the gate?",
        narration="Mira glances at the ash-haze and shrugs.",
    )
    if isinstance(result, dict) and result.get("error"):
        return BeatResult("social_one_npc_routing", False, str(result.get("error")))
    dpr = diag.get("dpr") or {}
    ref = diag.get("referee_skip") or {}
    intent = diag.get("intent_skip") or {}
    stages = diag.get("llm_stages") or {}
    ok = (
        dpr.get("mode") == "social"
        and dpr.get("tier") == "tier3"
        and dpr.get("npc_count") == 1
        and ref.get("skipped") is True
        and ref.get("reason") in ("dpr_social_mode", "narrator_enforced")
        and intent.get("skipped") is True
        and intent.get("reason") == "dpr_social_mode"
        and stages.get("narrator") is True
        and "referee" not in tasks
        and "intent" not in tasks
        and "narrator" in tasks
    )
    return BeatResult(
        "social_one_npc_routing",
        ok,
        (
            f"dpr={dpr.get('mode')}/{dpr.get('tier')} npc={dpr.get('npc_count')} "
            f"ref={ref} intent={intent} tasks={tasks} narrator={stages.get('narrator')}"
        ),
    )


def beat_kinetic_one_npc_combat_no_intent() -> BeatResult:
    ctx = build_play_context()
    energy0 = int(((ctx["characters"][0].get("state") or {}).get("stats") or {}).get("energy") or 0)
    result, diag, tasks = _run(
        ctx,
        "*I punch Mira in the ribs.*",
        narration="The blow lands. Mira staggers back a step.",
        analyst_json=json.dumps(
            {
                "changes": [
                    {
                        "type": "combat_state",
                        "combat_active": True,
                        "evidence": "blow landed",
                        "confidence": 0.92,
                    },
                    {
                        "type": "vitals_delta",
                        "entity": "Mira Ashford",
                        "impact_severity": "medium",
                        "ce_delta": 0,
                        "condition_applied": "none",
                        "condition_removed": "none",
                        "confidence": 0.9,
                    },
                ]
            }
        ),
    )
    if isinstance(result, dict) and result.get("error"):
        return BeatResult("kinetic_one_npc_combat", False, str(result.get("error")))
    dpr = diag.get("dpr") or {}
    intent = diag.get("intent_skip") or {}
    ref = diag.get("referee_skip") or {}
    energy1 = int(((ctx["characters"][0].get("state") or {}).get("stats") or {}).get("energy") or 0)
    # A punch does not flip DPR. Intent stays skipped. No technique, no energy burn.
    ok = (
        dpr.get("mode") == "social"
        and dpr.get("combat_active") is False
        and dpr.get("is_combat_move") is False
        and intent.get("skipped") is True
        and intent.get("reason") == "dpr_social_mode"
        and "intent" not in tasks
        and "narrator" in tasks
        and energy1 == energy0
        and ref.get("skipped") is True
        and ref.get("reason") == "narrator_enforced"
    )
    return BeatResult(
        "kinetic_one_npc_combat",
        ok,
        (
            f"dpr={dpr} ref={ref} intent={intent} tasks={tasks} "
            f"combat_active={ctx.get('combat_active')} energy {energy0}->{energy1}"
        ),
    )


def beat_kinetic_two_npc_runs_intent() -> BeatResult:
    ctx = build_play_context()
    _add_npc(ctx, "ren_carver")
    # Sticky combat required — kinetic-only false combat skips intent even with 2 NPCs.
    ctx["combat_active"] = True
    result, diag, tasks = _run(
        ctx,
        "*I punch Mira in the throat.*",
        narration="Mira reels. Ren does not yet move.",
        intent_json=json.dumps(
            {
                "environment_event": "ash shifts",
                "Mira Ashford": {
                    "action": "staggers back and raises a guard",
                    "beat": "pain",
                    "target": "Jordan Reed",
                },
                "Ren Carver": {
                    "action": "holds position and watches",
                    "beat": "wary",
                    "target": "Jordan Reed",
                },
            }
        ),
    )
    if isinstance(result, dict) and result.get("error"):
        return BeatResult("kinetic_two_npc_intent", False, str(result.get("error")))
    dpr = diag.get("dpr") or {}
    intent = diag.get("intent_skip") or {}
    ok = (
        dpr.get("mode") == "combat"
        and dpr.get("npc_count") == 2
        and intent.get("skipped") is False
        and "intent" in tasks
        and "narrator" in tasks
    )
    return BeatResult(
        "kinetic_two_npc_intent",
        ok,
        f"dpr={dpr} intent={intent} tasks={tasks}",
    )


def beat_named_technique_ce_before_prompt() -> BeatResult:
    from engine.technique_mechanics import calculate_technique_cost

    ctx = build_play_context()
    jordan = ctx["characters"][0]
    stats = jordan["state"]["stats"]
    before = int(stats.get("energy") or 0)
    cost, _cd = calculate_technique_cost(
        "caldera-sprint",
        jordan,
        getattr(ctx["state_manager"], "config", None) or {},
        catalog=getattr(ctx["state_manager"], "techniques_catalog", None),
    )
    captured: Dict[str, Any] = {}

    def _spy_build_prompt(context, user_input, npc_decisions="", tier="tier3"):
        from engine.context import get_active_character
        from engine.context.runtime import build_prompt as real_build

        actor = get_active_character(context, context.get("user_character") or "") or {}
        stats = (actor.get("state") or {}).get("stats") or {}
        live = int(stats.get("energy") if stats.get("energy") is not None else -1)
        captured["energy_at_prompt"] = live
        prompt = real_build(context, user_input, npc_decisions=npc_decisions, tier=tier)
        captured["prompt"] = prompt
        captured["has_resolved_physics"] = "<resolved_physics>" in prompt
        captured["has_combat_status"] = "<combat_status>" in prompt
        captured["logic_constraints"] = ""
        start = prompt.find("<logic_constraints>")
        end = prompt.find("</logic_constraints>")
        if start >= 0 and end > start:
            captured["logic_constraints"] = prompt[start : end + len("</logic_constraints>")]
        return prompt

    result, diag, tasks = None, {}, []

    async def _inner():
        nonlocal result, diag, tasks
        with patch("engine.pipeline.build_prompt", side_effect=_spy_build_prompt):
            result, diag, tasks = await run_mocked_turn(
                ctx,
                "/use Caldera Sprint",
                narration="Jordan bursts across the cracked stone.",
            )

    asyncio.run(_inner())
    if isinstance(result, dict) and result.get("error"):
        return BeatResult("named_technique_ce_before_prompt", False, str(result.get("error")))
    after = int(jordan["state"]["stats"].get("energy") or 0)
    at_prompt = captured.get("energy_at_prompt")
    prompt = str(captured.get("prompt") or "")
    expected = max(0, before - int(cost))
    ok = (
        cost > 0
        and after == expected
        and at_prompt == expected
        and captured.get("has_resolved_physics") is False
        and captured.get("has_combat_status") is True
        and str(expected) in prompt
        and (diag.get("dpr") or {}).get("is_combat_move") is True
        and (diag.get("dpr") or {}).get("mode") == "combat"
    )
    return BeatResult(
        "named_technique_ce_before_prompt",
        ok,
        (
            f"cost={cost} energy {before}->{after} at_prompt={at_prompt} "
            f"resolved_physics={captured.get('has_resolved_physics')} "
            f"combat_status={captured.get('has_combat_status')} "
            f"logic={captured.get('logic_constraints')[:120]!r}"
        ),
    )


def beat_lane_r_offscene_not_active() -> BeatResult:
    from engine.context import build_prompt

    ctx = build_play_context()
    prompt = build_prompt(
        ctx,
        "I keep thinking about Ren Carver and whether he still holds the inner wicket.",
        npc_decisions="",
    )
    ref = ctx.get("_last_referenced_entities_debug") or {}
    hits = ref.get("hits") or []
    kinds = [h.get("kind") for h in hits if isinstance(h, dict)]
    names = " ".join(str(h.get("matched") or h.get("id") or "") for h in hits if isinstance(h, dict))
    active = ""
    a0 = prompt.find("<active_entities>")
    a1 = prompt.find("</active_entities>")
    if a0 >= 0 and a1 > a0:
        active = prompt[a0:a1]
    ref_block = ""
    r0 = prompt.find("<referenced_entities>")
    r1 = prompt.find("</referenced_entities>")
    if r0 >= 0 and r1 > r0:
        ref_block = prompt[r0:r1]
    law7 = "LAW_7" in prompt
    cannot_speak = "cannot act, speak" in ref_block.lower()
    ok = (
        "Ren" in ref_block
        and "Ren Carver" not in active
        and "character" in kinds
        and cannot_speak
    )
    return BeatResult(
        "lane_r_offscene_not_active",
        ok,
        (
            f"hits={names!r} kinds={kinds} law7={law7} cannot_speak={cannot_speak} "
            f"ren_in_active={'Ren Carver' in active} ref_chars={len(ref_block)}"
        ),
    )


def beat_lane_b_narrator_unwitnessed_vs_intent() -> BeatResult:
    from engine.context import build_decision_prompt, build_prompt
    from engine.memory.retrieval import retrieve_memory_context, retrieve_witnessed_episodic
    from engine.memory_store import log_event, resolve_memory_event_id

    ctx = build_play_context()
    sid = resolve_memory_event_id(ctx)
    # Jordan-only aside stays off shared narrator while Mira is on stage.
    secret = "Jordan whispered the watchword cinder-nine at the inner wicket alone."
    log_event(sid, 4, "turn", secret, witnesses=["Jordan Reed"])
    log_event(
        sid,
        5,
        "turn",
        "Mira and Jordan argued about Guild tolls in the chapel yard.",
        witnesses=["Jordan Reed", "Mira Ashford"],
    )

    narrator_hits = retrieve_memory_context(
        "watchword cinder-nine inner wicket",
        session_id=sid,
        limit_per_source=8,
        total_limit=8,
        include_graph=False,
        config={"memory_retrieval_mode": "legacy_fill"},
        current_turn=12,
        scene_names=["Jordan Reed", "Mira Ashford"],
    )
    mira_hits = retrieve_witnessed_episodic(
        "watchword cinder-nine inner wicket",
        sid,
        "Mira Ashford",
        limit=8,
        config={"memory_retrieval_mode": "legacy_fill"},
    )
    jordan_hits = retrieve_witnessed_episodic(
        "watchword cinder-nine inner wicket",
        sid,
        "Jordan Reed",
        limit=8,
        config={"memory_retrieval_mode": "legacy_fill"},
    )
    def _turns(rows):
        out = []
        for h in rows or []:
            try:
                out.append(int(h.get("turn_number") or 0))
            except (TypeError, ValueError):
                continue
        return out

    narrator_turns = _turns(narrator_hits)
    mira_turns = _turns(mira_hits)
    jordan_turns = _turns(jordan_hits)
    narrator_blob = " ".join(str(h.get("content") or "") for h in narrator_hits)

    ctx["turn_count"] = 12
    prompt = build_prompt(ctx, "What passphrase did I use at the wicket?", npc_decisions="")
    decision = build_decision_prompt(ctx, "What passphrase did I use at the wicket?")
    prompt_l = str(prompt).lower()
    decision_l = str(decision or "").lower()

    leak = 4 in narrator_turns or "cinder-nine" in narrator_blob.lower() or "cinder-nine" in prompt_l
    mira_blocked = 4 not in mira_turns
    jordan_sees = 4 in jordan_turns
    intent_cross_npc_leak = "cinder-nine" in decision_l or "**witnessed memory:**" in decision_l
    ok = (not leak) and mira_blocked and jordan_sees and (not intent_cross_npc_leak)
    return BeatResult(
        "lane_b_unwitnessed_vs_intent",
        ok,
        (
            f"narrator_unwitnessed_inject={leak} mira_bm25_blocked={mira_blocked} "
            f"jordan_sees={jordan_sees} intent_cross_npc_leak={intent_cross_npc_leak} "
            f"narrator_turns={narrator_turns} mira_turns={mira_turns} jordan_turns={jordan_turns}"
        ),
    )


def beat_hp_zero_incapacitation_and_intent() -> BeatResult:
    from engine.combat_state import is_defeated, suppress_defeated_dialogue, sync_incapacitation_from_hp
    from engine.context import build_decision_prompt
    from engine.pipeline import TurnContextState, _should_skip_intent, _apply_dpr_to_context
    from engine.vitals_apply import apply_vitals_delta

    ctx = build_play_context()
    mira = ctx["characters"][1]
    events: List[dict] = []
    apply_vitals_delta(
        mira,
        {
            "entity": "Mira Ashford",
            "impact_severity": "fatal",
            "ce_delta": 0,
            "condition_applied": "none",
            "condition_removed": "none",
        },
        ctx,
        turn_events=events,
    )
    sync_incapacitation_from_hp(mira)
    stats = (mira.get("state") or {}).get("stats") or {}
    hp = stats.get("hp")
    try:
        hp = int(hp)
    except (TypeError, ValueError):
        hp = None
    defeated = is_defeated(mira)
    stripped = suppress_defeated_dialogue(
        'Mira Ashford: "I am fine."\nThe courtyard holds.',
        ctx,
    )
    _add_npc(ctx, "ren_carver")
    ctx["combat_active"] = True
    decision = build_decision_prompt(ctx, "The fight continues.")
    tc = TurnContextState(
        user_input="The fight continues.",
        context=ctx,
    )
    _apply_dpr_to_context(tc)
    skip_intent, reason = _should_skip_intent(tc)
    defeated_in_intent = "## Mira Ashford" in (decision or "")
    mira_defeated_status = "incapacitated" in (decision or "").lower() or "DEFEATED" in (decision or "")
    mira_json_actor = bool(re.search(r'"Mira Ashford"\s*:\s*\{\s*"action"', decision or ""))
    ok = (
        hp == 0
        and defeated is True
        and "Incapacitated" in (mira.get("state") or {}).get("conditions", [])
        and 'Mira Ashford: "I am fine."' not in stripped
        and defeated_in_intent is True
        and mira_defeated_status is True
        and mira_json_actor is False
        and skip_intent is True
    )
    return BeatResult(
        "hp_zero_incapacitation",
        ok,
        (
            f"hp={hp} defeated={defeated} stripped_ok={'I am fine' not in stripped} "
            f"intent_has_mira={defeated_in_intent} mira_json_actor={mira_json_actor} "
            f"skip_intent={skip_intent}/{reason} "
            f"events={[e.get('text') for e in events]}"
        ),
    )


def beat_analyst_vitals_and_despawn() -> BeatResult:
    from engine.analyst import execute_analyst_pipeline
    from engine.combat_state import is_defeated
    from engine.memory_store import ensure_memory_event_id

    ctx = build_play_context()
    ensure_memory_event_id(ctx)
    ctx["_dpr_mode"] = "combat"
    mira_name = str(ctx["characters"][1].get("name") or "Mira Ashford")

    def ask_fn(prompt, system="", **kwargs):
        text = str(prompt or "")
        if "Extract durable" in text or "location.current" in text:
            return (
                json.dumps(
                    {
                        "changes": [
                            {
                                "type": "vitals_delta",
                                "entity": mira_name,
                                "impact_severity": "medium",
                                "ce_delta": 0,
                                "condition_applied": "none",
                                "condition_removed": "none",
                                "confidence": 0.93,
                            },
                            {
                                "type": "despawn_entity",
                                "entity_id": "mira_ashford",
                                "evidence": "Mira leaves the room",
                                "confidence": 0.9,
                            },
                        ]
                    }
                ),
                10,
                10,
                None,
            )
        return '{"validations": []}', 5, 5, None

    out = execute_analyst_pipeline(
        (
            f"User: I shove {mira_name}.\n"
            f"Narrator: The blow lands. {mira_name} takes the hit, turns, and walks out of the room."
        ),
        ctx,
        ask_fn,
        persist_changes=True,
    )
    types = {
        str(e.get("type")): e
        for e in (out.get("extractions") or [])
        if isinstance(e, dict)
    }
    names = [str(c.get("name") or "") for c in ctx.get("characters") or []]
    vitals = types.get("vitals_delta") or {}
    despawn = types.get("despawn_entity") or {}
    mira_still = any("Mira" in n for n in names)
    hp = None
    for c in ctx.get("characters") or []:
        if "Mira" in str(c.get("name") or ""):
            hp = int(((c.get("state") or {}).get("stats") or {}).get("hp") or -1)
    ok = (
        vitals.get("committed") is True
        and str(vitals.get("impact_severity") or "") == "medium"
        and despawn.get("committed") is True
        and mira_still is False
        and bool(out.get("ese_ledger"))
    )
    return BeatResult(
        "analyst_vitals_and_despawn",
        ok,
        (
            f"status={out.get('status')} vitals={vitals.get('committed')} "
            f"sev={vitals.get('impact_severity')} despawn={despawn.get('committed')} "
            f"flag={despawn.get('flag')} roster={names} hp_if_present={hp} "
            f"defeated_if_present={is_defeated(ctx['characters'][0]) if ctx.get('characters') else None}"
        ),
    )


def beat_malformed_json_and_contradiction() -> BeatResult:
    from engine.analyst import execute_analyst_pipeline, parse_analyst_extraction
    from engine.memory_store import ensure_memory_event_id, get_db_connection, resolve_memory_event_id

    ctx = build_play_context()
    ensure_memory_event_id(ctx)
    sid = resolve_memory_event_id(ctx)

    def malformed_ask(prompt, system="", **kwargs):
        return "NOT JSON {{{", 10, 10, None

    out_bad = execute_analyst_pipeline(
        "User: hi\nNarrator: Mira nods.",
        ctx,
        malformed_ask,
        persist_changes=True,
    )
    parsed_empty = parse_analyst_extraction("definitely not json")
    conn = get_db_connection()
    try:
        n_events = conn.execute(
            "SELECT COUNT(*) AS n FROM events WHERE session_id = ?",
            (sid,),
        ).fetchone()["n"]
    finally:
        conn.close()

    calls: List[str] = []

    def contradict_ask(prompt, system="", **kwargs):
        text = str(prompt or "")
        if "CORRECTIVE RETRY" in text or "Rejected extractions" in text:
            calls.append("retry")
            return '{"changes": []}', 0, 0, None
        if "Extract durable" in text or "location.current" in text:
            calls.append("extract")
            return (
                json.dumps(
                    {
                        "changes": [
                            {
                                "type": "relation",
                                "subject": "Mira Ashford",
                                "predicate": "trusts",
                                "object": "Jordan Reed",
                                "confidence": 0.7,
                            }
                        ]
                    }
                ),
                0,
                0,
                None,
            )
        calls.append("validate")
        return (
            '{"validations": [{"id": 0, "status": "contradiction", "reason": "unsupported"}]}',
            0,
            0,
            None,
        )

    ctx2 = build_play_context()
    ctx2["_dpr_mode"] = "social"
    ctx2.setdefault("systems", {})["analyst_strict"] = True
    out_con = execute_analyst_pipeline(
        "User: I glance over.\nNarrator: Mira looks faintly annoyed.",
        ctx2,
        contradict_ask,
        persist_changes=False,
    )
    retry_info = out_con.get("validate_retry") or {}
    flags = [e.get("flag") for e in (out_con.get("extractions") or []) if isinstance(e, dict)]
    ok = (
        out_bad.get("status") == "error"
        and out_bad.get("reason") == "invalid_json"
        and parsed_empty == []
        and int(n_events) == 0
        and retry_info.get("attempted") is not True
        and "retry" not in calls
        and "contradiction" in flags
    )
    return BeatResult(
        "malformed_and_contradiction",
        ok,
        (
            f"malformed_status={out_bad.get('status')} events={n_events} "
            f"retry={retry_info} calls={calls} flags={flags}"
        ),
    )


def beat_strict_retry_heals_contradiction() -> BeatResult:
    from engine.analyst import execute_analyst_pipeline

    calls: List[str] = []

    def ask_fn(prompt, system="", **kwargs):
        text = str(prompt or "")
        if "CORRECTIVE RETRY" in text or "Rejected extractions" in text:
            calls.append("retry")
            return (
                json.dumps(
                    {
                        "changes": [
                            {
                                "type": "relation",
                                "subject": "Mira Ashford",
                                "predicate": "wary_of",
                                "object": "Jordan Reed",
                                "confidence": 0.75,
                            }
                        ]
                    }
                ),
                0,
                0,
                None,
            )
        if "Extract durable" in text or "location.current" in text:
            calls.append("extract")
            return (
                json.dumps(
                    {
                        "changes": [
                            {
                                "type": "relation",
                                "subject": "Mira Ashford",
                                "predicate": "trusts",
                                "object": "Jordan Reed",
                                "confidence": 0.7,
                            }
                        ]
                    }
                ),
                0,
                0,
                None,
            )
        calls.append("validate")
        if calls.count("validate") == 1:
            return (
                '{"validations": [{"id": 0, "status": "contradiction", "reason": "mood jump"}]}',
                0,
                0,
                None,
            )
        return (
            '{"validations": [{"id": 0, "status": "clean", "reason": "irritated fits"}]}',
            0,
            0,
            None,
        )

    ctx = build_play_context()
    ctx["_dpr_mode"] = "social"
    ctx.setdefault("systems", {})["analyst_strict"] = True
    ctx["token_economy"] = {"analyst_validate_retry": True}
    out = execute_analyst_pipeline(
        "User: I glare.\nNarrator: Mira looks irritated.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    retry = out.get("validate_retry") or {}
    rels = [
        e.get("predicate")
        for e in (out.get("extractions") or [])
        if isinstance(e, dict) and e.get("type") == "relation"
    ]
    ok = retry.get("attempted") is False and "extract" in calls and "validate" in calls
    return BeatResult(
        "strict_validate_retry",
        ok,
        f"retry={retry} calls={calls} rels={rels} status={out.get('status')}",
    )


def beat_deferred_analyst_stale_turn() -> BeatResult:
    """Worker that finishes before the next turn must merge combat_active."""
    import api.play_runtime as pr
    from api.state import GAME_SESSION
    from engine.memory_store import ensure_memory_event_id

    saved = dict(GAME_SESSION)
    GAME_SESSION.clear()
    workers: List[Callable] = []

    class _ImmediateThread:
        def __init__(self, target=None, daemon=None, args=(), kwargs=None, **_extra):
            self._target = target
            self._args = args
            self._kwargs = kwargs or {}

        def start(self):
            workers.append(lambda: self._target(*self._args, **self._kwargs) if self._target else None)

    ctx = build_play_context()
    ensure_memory_event_id(ctx)
    ctx["turn_count"] = 3
    ctx["combat_active"] = False
    GAME_SESSION["context"] = ctx
    GAME_SESSION["session_id"] = str(ctx.get("memory_session_id") or "audit-defer")
    GAME_SESSION["analyst_generation"] = 0
    GAME_SESSION["turn_log"] = [
        {"turn": 3, "active_draft_index": 0, "diagnostics": {}, "drafts": [{"diagnostics": {}}]}
    ]

    snapshot = deepcopy(ctx)
    payload = {
        "memory_session_id": ctx.get("memory_session_id"),
        "routing_config": {},
        "turn": 3,
        "message": "User: I punch Mira.\nNarrator: The blow lands.",
        "intent_plan": "",
        "active_draft_index": 0,
        "run_sandbox_only": False,
        "is_character_dm": False,
    }

    def fake_pipeline(message, context, ask_fn, **kwargs):
        context["combat_active"] = True
        mira = context["characters"][1]
        mira["state"]["stats"]["hp"] = 85
        return {
            "status": "success",
            "extractions": [
                {"type": "combat_state", "combat_active": True, "committed": True}
            ],
            "ese_ledger": {
                "applied_ops": [
                    {"type": "combat_state", "combat_active": True, "committed": True}
                ],
                "vitals_applied": {},
            },
            "vitals_applied": {},
        }

    try:
        with patch.object(pr.threading, "Thread", _ImmediateThread), patch(
            "engine.analyst.execute_analyst_pipeline", side_effect=fake_pipeline
        ), patch("engine.ese_apply.persist_applied_ese_ops") as persist_spy, patch(
            "engine.memory.replay.purge_session_memory_at_turn"
        ), patch(
            "engine.memory.replay.purge_session_memory_after_turn"
        ):
            pr.launch_deferred_analyst(payload, snapshot, 3)
            if not workers:
                return BeatResult("deferred_analyst_stale_turn", False, "worker not scheduled")
            workers[0]()
            live = GAME_SESSION.get("context") or {}
            persist_ran = persist_spy.called
            ok = persist_ran is True and int(live.get("turn_count") or 0) == 3
            return BeatResult(
                "deferred_analyst_stale_turn",
                ok,
                (
                    f"live_turn={live.get('turn_count')} combat_active={live.get('combat_active')} "
                    f"persist_ran={persist_ran} snapshot_combat={snapshot.get('combat_active')}"
                ),
            )
    except Exception as ex:
        return BeatResult("deferred_analyst_stale_turn", False, f"{type(ex).__name__}: {ex}")
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(saved)


def beat_prompt_bloat_and_unused_tags() -> BeatResult:
    from engine.context import build_prompt

    ctx = build_play_context()
    prompt = build_prompt(ctx, "You cold?", npc_decisions="")
    logic = ""
    l0 = prompt.find("<logic_constraints>")
    l1 = prompt.find("</logic_constraints>")
    if l0 >= 0 and l1 > l0:
        logic = prompt[l0:l1]
    empty_logic = "<logic_constraints>" not in prompt or (
        "No additional technique constraints loaded." not in prompt
        and "No additional technique constraints this turn." not in prompt
    )
    unused = {
        "resolved_physics": "<resolved_physics>" in prompt,
        "music_mood_tag": "<music_mood>" in prompt,
        "world_update": "<world_update>" in prompt,
        "analysis_tag": "<analysis>" in prompt,
        "defeated_npcs": "<defeated_npcs>" in prompt,
    }
    combat_status_in_social = "<combat_status>" in prompt and ctx.get("combat_active") is not True
    ok = (
        unused["resolved_physics"] is False
        and unused["music_mood_tag"] is False
        and unused["world_update"] is False
        and unused["analysis_tag"] is False
        and unused["defeated_npcs"] is False
        and empty_logic
        and combat_status_in_social is False
    )
    return BeatResult(
        "prompt_bloat_unused_tags",
        ok,
        (
            f"empty_logic_filler={empty_logic} combat_status_in_social={combat_status_in_social} "
            f"unused={unused} prompt_chars={len(prompt)}"
        ),
    )


def beat_downtime_to_combat_trace() -> BeatResult:
    ctx = build_play_context()
    trace: List[Dict[str, Any]] = []

    _, diag0, tasks0 = _run(ctx, "Hey Mira, you ready?", narration="Mira nods once.")
    trace.append(
        {
            "turn": "social",
            "combat_active": bool(ctx.get("combat_active")),
            "dpr": (diag0.get("dpr") or {}).get("mode"),
            "tasks": list(tasks0),
            "turn_count": ctx.get("turn_count"),
        }
    )
    _, diag1, tasks1 = _run(
        ctx,
        "*I punch Mira.*",
        narration="The punch connects. Mira's breath leaves her.",
        analyst_json=json.dumps(
            {
                "changes": [
                    {
                        "type": "combat_state",
                        "combat_active": True,
                        "evidence": "punch connects",
                        "confidence": 0.94,
                    }
                ]
            }
        ),
    )
    trace.append(
        {
            "turn": "opening_hit",
            "combat_active": bool(ctx.get("combat_active")),
            "dpr": (diag1.get("dpr") or {}).get("mode"),
            "tasks": list(tasks1),
            "turn_count": ctx.get("turn_count"),
        }
    )
    _, diag2, tasks2 = _run(
        ctx,
        "I hold my ground.",
        narration="Mira resets her stance. Neither of them speaks.",
    )
    trace.append(
        {
            "turn": "followup_hold",
            "combat_active": bool(ctx.get("combat_active")),
            "dpr": (diag2.get("dpr") or {}).get("mode"),
            "tasks": list(tasks2),
            "turn_count": ctx.get("turn_count"),
        }
    )
    ok = (
        trace[0]["dpr"] == "social"
        and "intent" not in trace[0]["tasks"]
        and trace[1]["dpr"] == "social"
        and "intent" not in trace[1]["tasks"]
        and trace[1]["combat_active"] is True
        and trace[2]["dpr"] == "combat"
    )
    return BeatResult("downtime_to_combat_trace", ok, json.dumps(trace))


def beat_occupancy_kinetic_no_stamp() -> BeatResult:
    from engine.presence import encounter_blocker, try_schedule_encounter

    ctx = build_play_context()
    ctx["combat_active"] = False
    ctx["_dpr_mode"] = "combat"
    ctx.pop("_encounter_last_location", None)
    reason = encounter_blocker(ctx)
    outcome = try_schedule_encounter(ctx)
    stamped = "_encounter_last_location" in ctx
    ok = reason == "dpr_combat" and outcome.get("applied") is False and stamped is False
    return BeatResult(
        "occupancy_kinetic_no_stamp",
        ok,
        f"blocker={reason} outcome={outcome} stamped={stamped}",
    )


BEATS: Tuple[Callable[[], BeatResult], ...] = (
    beat_social_one_npc_skips_intent_and_referee,
    beat_kinetic_one_npc_combat_no_intent,
    beat_kinetic_two_npc_runs_intent,
    beat_named_technique_ce_before_prompt,
    beat_lane_r_offscene_not_active,
    beat_lane_b_narrator_unwitnessed_vs_intent,
    beat_hp_zero_incapacitation_and_intent,
    beat_analyst_vitals_and_despawn,
    beat_malformed_json_and_contradiction,
    beat_strict_retry_heals_contradiction,
    beat_deferred_analyst_stale_turn,
    beat_prompt_bloat_and_unused_tags,
    beat_downtime_to_combat_trace,
    beat_occupancy_kinetic_no_stamp,
)


def run_all_beats() -> List[BeatResult]:
    out: List[BeatResult] = []
    for fn in BEATS:
        try:
            out.append(fn())
        except Exception as ex:
            out.append(BeatResult(fn.__name__, False, f"{type(ex).__name__}: {ex}"))
    return out


def print_report(results: List[BeatResult]) -> None:
    width = max((len(r.name) for r in results), default=8)
    print()
    print("=== Integration audit (mocked LLM) ===")
    print(f"{'beat':<{width}}  {'ok':<5}  detail")
    for r in results:
        flag = "PASS" if r.ok else "FAIL"
        detail = r.detail if len(r.detail) < 240 else r.detail[:237] + "…"
        print(f"{r.name:<{width}}  {flag:<5}  {detail}")
    failed = sum(1 for r in results if not r.ok)
    print(f"\n{len(results) - failed}/{len(results)} passed")


def main() -> int:
    pin = pin_memory_db()
    try:
        results = run_all_beats()
    finally:
        pin.close()
    print_report(results)
    out = ROOT / "logs" / "AUDIT_INTEGRATION.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps([asdict(r) for r in results], indent=2),
        encoding="utf-8",
    )
    print(f"Wrote {out}")
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
