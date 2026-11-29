"""Mocked TurnPipeline beats for simulation truth (not prompt-size hygiene).

No API keys. No live narrator. Isolated in-memory SQLite when run as a script;
pytest's autouse DB fixture covers the same beats in CI.

Usage:
  python scripts/simulate_state_pipeline.py
"""

from __future__ import annotations

import asyncio
import json
import sys
import uuid
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@dataclass
class BeatResult:
    name: str
    ok: bool
    detail: str = ""


def pin_memory_db() -> Any:
    """Named in-memory SQLite shared across memory_store + session_store."""
    import engine.memory_store as ms
    import engine.session_store as ss
    from engine.sqlite_connect import connect_sqlite

    uri = f"file:et_state_sim_{uuid.uuid4().hex}?mode=memory&cache=shared"
    ms.DB_PATH = uri
    ss.DB_PATH = uri
    ms._schema_ready = False
    ss._schema_ready = False
    pin = connect_sqlite(uri)
    ms.ensure_schema()
    ss._ensure_schema(pin)
    return pin


def _narration_json(
    text: str,
    speaker: str = "Mira Ashford",
    *,
    scene_update: str = "",
) -> str:
    from tests.narrator_stub import stub_narrator_body

    body = stub_narrator_body(text, scene_update=scene_update or None)
    # Keep a dialogue tag so intent/cast beats still see speech when needed.
    if speaker:
        body = f"{body}\n<{speaker}>Yeah.</{speaker}>"
    return body


def _base_systems() -> Dict[str, bool]:
    return {
        "lore": True,
        "techniques": True,
        "inventory": True,
        "analyst": True,
        "memory": True,
        "npc_intent": True,
        "rules_validation": True,
        "encounters": True,
        "analyst_fast_path": False,
        "analyst_strict": False,
    }


def build_play_context(
    *,
    scene: str = "Jack and Kim's apartment",
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    from engine.context import create_context
    from engine.state_manager import StateManager

    sm = StateManager(world_name="ashfall_crossing", enable_retriever=False)
    jordan = deepcopy(sm.get_character("jordan_reed") or sm.characters["jordan_reed"])
    mira = deepcopy(sm.get_character("mira_ashford") or sm.characters["mira_ashford"])
    for c, cid, player in (
        (jordan, "jordan_reed", True),
        (mira, "mira_ashford", False),
    ):
        if not isinstance(c, dict):
            raise RuntimeError(f"bad character payload: {c!r}")
        c.setdefault("state", {})
        c["state"].setdefault("stats", {"hp": 100, "max_hp": 100, "energy": 80, "max_energy": 100})
        c["state"].setdefault("relationships", {})
        c["state"].setdefault("inventory", [])
        c["state"].setdefault("unlocked_techniques", [])
        c["character_id"] = cid
        c["is_player"] = player
        c["location"] = {"current": scene}

    ctx = create_context(
        state_manager=sm,
        characters=[jordan, mira],
        user_character="jordan_reed",
        scene=scene,
        mode="api",
        starting_scenario="A quiet Toronto weeknight.",
        memory_isolated=False,
    )
    ctx["characters"] = [jordan, mira]
    ctx["systems"] = _base_systems()
    ctx["session_id"] = str(ctx.get("memory_session_id") or "state-sim")
    ctx["chat_mode"] = "world"
    ctx["chrono"]["start_weekday"] = 0
    ctx["chrono"]["day"] = 1
    ctx["chrono"]["minutes"] = 9 * 60
    ctx["chrono"]["minutes_per_turn"] = 0
    ctx["chrono"]["tick_opt_in"] = False
    if extra:
        ctx.update(extra)
    return ctx


async def run_mocked_turn(
    ctx: Dict[str, Any],
    user_input: str,
    *,
    narration: Optional[str] = None,
    analyst_json: str = '{"changes": []}',
    scene_update: str = "",
) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    """One TurnPipeline turn with canned narrator + extractor JSON."""
    import engine.llm_router as llm_router_mod
    import engine.pipeline as pipeline_mod
    from engine.pipeline import TurnPipeline

    narr = narration or (
        "The scene holds. Someone answers without moving the furniture of the world."
    )

    async def fake_llm_ask(task, prompt, system="", **kwargs):
        if task == "referee":
            return "VALID", 8, 2, None
        if task == "intent":
            return json.dumps({"environment_event": ""}), 10, 10, None
        if task == "narrator":
            return _narration_json(narr, scene_update=scene_update), 40, 80, None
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
        patch.object(llm_router_mod, "ask_sync", side_effect=fake_ask_sync),
    ):
        pipe = TurnPipeline(user_input, ctx, defer_analyst=False)
        result = await pipe.run()
        diag = ((result or {}).get("diagnostics") if isinstance(result, dict) else None) or pipe.tc.diagnostics or {}
        return result, diag


def _run_turn_sync(*args, **kwargs):
    return asyncio.run(run_mocked_turn(*args, **kwargs))


def _ensure_save_session(session_id: str, world: str = "ashfall_crossing") -> None:
    from engine.session_store import persist_session

    persist_session(
        {
            "metadata": {"session_id": session_id, "world": world},
            "context": {"scene": "sim"},
            "turn_log": [],
        },
        bump_updated_at=False,
    )


def beat_location_diner_and_bathroom() -> BeatResult:
    from engine.context import commit_pending_turn_to_history

    ctx = build_play_context()
    result, diag = _run_turn_sync(
        ctx,
        "*Kim and I enter the burger joint. I know Kim loves burgers.*",
        narration="The bell over the diner door jingles. Grease-thick air hits them.",
        scene_update="Burger joint",
    )
    if isinstance(result, dict) and result.get("error"):
        return BeatResult("location_enter_diner", False, str(result.get("error")))
    scene = str(ctx.get("scene") or "")
    enc = diag.get("encounter") or {}
    loc = diag.get("explicit_location_move") or {}
    narr_loc = diag.get("narrator_scene_update") or {}
    session_locs = ctx.get("session_locations") or []
    diner_ok = (
        scene == "Burger joint"
        and (
            loc.get("label") == "Burger joint"
            or narr_loc.get("label") == "Burger joint"
        )
        and enc.get("reason") != "same_site"
        and any(str(r.get("name")) == "Burger joint" for r in session_locs if isinstance(r, dict))
    )
    if not diner_ok:
        return BeatResult(
            "location_enter_diner",
            False,
            f"scene={scene!r} loc={loc} encounter={enc.get('reason')} session={session_locs}",
        )
    commit_pending_turn_to_history(ctx)

    result2, diag2 = _run_turn_sync(
        ctx,
        "*I go to the bathroom.*",
        narration="Kim stays in the booth. The restroom door thuds.",
    )
    if isinstance(result2, dict) and result2.get("error"):
        return BeatResult("location_bathroom_nests", False, str(result2.get("error")))
    enc2 = diag2.get("encounter") or {}
    loc2 = diag2.get("explicit_location_move") or {}
    nested_ok = (
        ctx.get("scene") == "Burger joint"
        and not loc2
        and enc2.get("reason") == "same_site"
    )
    if not nested_ok:
        return BeatResult(
            "location_bathroom_stays_at_diner",
            False,
            f"scene={ctx.get('scene')!r} loc={loc2} encounter={enc2.get('reason')}",
        )
    return BeatResult(
        "location_diner_and_bathroom",
        True,
        "Burger joint is a new site; bathroom/door stays at that site (no room transfer).",
    )


def beat_time_skip_and_invitation() -> BeatResult:
    ctx = build_play_context()
    analyst_thursday = json.dumps(
        {
            "changes": [
                {
                    "type": "time_skip",
                    "weekday": "thursday",
                    "band": "evening",
                    "target_clock_minutes": 19 * 60,
                    "confidence": 0.95,
                }
            ]
        }
    )
    _, diag = _run_turn_sync(
        ctx,
        (
            "With that, Kim and Jack spend the week in quiet anticipation "
            "for their so-called outing. Until it's finally Thursday."
        ),
        narration='Seven o\'clock, Jack. Don\'t make me wait.',
        analyst_json=analyst_thursday,
    )
    ch = ctx.get("chrono") or {}
    from engine.chrono_bands import band_for_minutes

    skip_ok = band_for_minutes(int(ch.get("minutes") or 0)) == "Evening" and int(ch.get("day") or 0) > 1
    if not skip_ok:
        return BeatResult(
            "time_elapsed_skip",
            False,
            f"chrono={ch} diag={diag.get('explicit_time_skip')}",
        )

    invite_ctx = build_play_context()
    day0 = int((invite_ctx.get("chrono") or {}).get("day") or 1)
    mins0 = int((invite_ctx.get("chrono") or {}).get("minutes") or 0)
    _, diag2 = _run_turn_sync(
        invite_ctx,
        (
            "Kim, would you like to go to a restaurant next week? Maybe...Thursday? "
            "I should be free on Thursday."
        ),
        narration="Kim stops mid-stroke and looks at him.",
    )
    skip2 = diag2.get("explicit_time_skip") or {}
    ch2 = invite_ctx.get("chrono") or {}
    invite_ok = (
        not skip2
        and int(ch2.get("day") or 0) == day0
        and int(ch2.get("minutes") or 0) == mins0
    )
    if not invite_ok:
        return BeatResult(
            "time_invitation_no_skip",
            False,
            f"skip={skip2} chrono={ch2} (was day={day0} mins={mins0})",
        )
    return BeatResult(
        "time_skip_and_invitation",
        True,
        "Elapsed skip lands Thursday 7:00 PM; invitation does not move the clock.",
    )


def beat_analyst_gates() -> BeatResult:
    from engine.pipeline import _should_skip_analyst, _turn_has_material_state_signal

    banter_hit, banter_reason = _turn_has_material_state_signal(
        user_input='You cold?\n*I ask, a practiced, doctorly routine.*',
        narration="Kim huffs a laugh under the streetlamp.",
        diagnostics={"dpr": {"mode": "social"}},
        context={"scene": "Jack and Kim's apartment"},
    )
    skip_banter, skip_banter_reason = _should_skip_analyst(
        _base_systems(), material_change=banter_hit, deferred=True
    )
    travel_hit, travel_reason = _turn_has_material_state_signal(
        user_input="*Kim and I enter the burger joint.*",
        narration="The diner bell jingles as we entered the burger joint.",
        diagnostics={"dpr": {"mode": "social"}},
        context={"scene": "Jack and Kim's apartment"},
    )
    skip_travel, skip_travel_reason = _should_skip_analyst(
        _base_systems(), material_change=travel_hit, deferred=True
    )
    if banter_hit or not skip_banter or skip_banter_reason != "stable_turn":
        return BeatResult(
            "analyst_skip_banter",
            False,
            f"banter hit={banter_hit}/{banter_reason} skip={skip_banter}/{skip_banter_reason}",
        )
    if not travel_hit or skip_travel:
        return BeatResult(
            "analyst_runs_on_travel",
            False,
            f"travel hit={travel_hit}/{travel_reason} skip={skip_travel}/{skip_travel_reason}",
        )
    return BeatResult(
        "analyst_gates",
        True,
        f"Banter skips ({banter_reason}); travel runs ({travel_reason}).",
    )


def beat_player_mood_owned() -> BeatResult:
    from engine.analyst import PLAYER_MOOD_OWNED_FLAG, execute_analyst_pipeline

    ctx = build_play_context()
    jordan_name = str(ctx["characters"][0].get("name") or "Jordan Reed")

    def ask_fn(prompt, system="", **kwargs):
        text = str(prompt or "")
        if "Extract durable" in text or "TYPE FIELD" in text or "location.current" in text:
            return (
                json.dumps(
                    {
                        "changes": [
                            {
                                "type": "attribute",
                                "entity": jordan_name,
                                "attribute": "status.mood",
                                "new_value": "anxious",
                                "confidence": 0.95,
                            }
                        ]
                    }
                ),
                10,
                10,
                None,
            )
        return '{"validations": [{"id": 0, "status": "clean"}]}', 5, 5, None

    with patch("engine.analyst.get_entity_id_by_name", return_value=42), patch(
        "engine.analyst.resolve_entity_attributes_for_context",
        return_value={42: {}},
    ), patch("engine.ese_apply.apply_ese_ops", return_value={"vitals_applied": {}}):
        out = execute_analyst_pipeline(
            f"User: I grin too hard.\nNarrator: {jordan_name} looks wrecked.",
            ctx,
            ask_fn,
            persist_changes=False,
        )
    rows = list(out.get("extractions") or [])
    mood = [r for r in rows if str(r.get("attribute") or "") == "status.mood"]
    if mood:
        return BeatResult("player_mood_owned", False, f"unexpected mood row in {rows!r}")
    return BeatResult("player_mood_owned", True, "Thin analyst drops status.mood.")


def beat_recall_query_and_recency() -> BeatResult:
    from engine.context import build_prompt
    from engine.session_store import replace_session_turn_index, search_session_turns

    ctx = build_play_context()
    sid = str(ctx.get("memory_session_id") or "")
    _ensure_save_session(sid)
    ctx["turn_count"] = 12
    ctx["max_his_size"] = 5
    ctx["history"] = [{"role": "user", "content": f"hist {n}"} for n in range(8, 13)]
    ctx["systems"]["memory"] = True
    te = dict(ctx.get("token_economy") or {})
    te["recall_top_k"] = 3
    ctx["token_economy"] = te

    captured: Dict[str, str] = {}

    def _spy_search(session_id, query, limit=3, **_kw):
        captured["query"] = str(query or "")
        return search_session_turns(session_id, query, limit=limit, **_kw)

    replace_session_turn_index(
        sid,
        [
            {
                "turn": 3,
                "user_input": "They bought a used amp on Queen Street.",
                "panels": [{"type": "narration", "text": "The pawn shop smelled like dust and solder."}],
            },
            {
                "turn": 11,
                "user_input": "You cold? Still thinking about Queen Street.",
                "panels": [{"type": "narration", "text": "Kim stops under the buzzing amber glow."}],
            },
        ],
    )
    from engine.memory_store import log_event, resolve_memory_event_id

    mem_sid = resolve_memory_event_id(ctx)
    log_event(
        mem_sid,
        3,
        "turn",
        "They bought a used amp on Queen Street. The pawn shop smelled like dust and solder.",
        witnesses=["Jordan Reed", "Mira Ashford"],
    )

    with patch("engine.context.runtime.search_session_turns", side_effect=_spy_search), patch(
        "engine.memory.retrieval.retrieve_memory_context",
        return_value=[],
    ):
        prompt = build_prompt(
            ctx,
            'You cold?\n*I ask, a practiced, doctorly routine.*',
            npc_decisions="",
        )

    query = captured.get("query") or ""
    if "Jordan Reed" in query or "Mira Ashford" in query or "apartment" in query.lower():
        return BeatResult("recall_query_not_stuffed", False, f"query stuffed: {query[:200]!r}")
    if "You cold?" not in query:
        return BeatResult("recall_query_not_stuffed", False, f"player line missing from query: {query[:200]!r}")

    captured.clear()
    ctx["systems"]["memory"] = True
    with patch("engine.context.runtime.search_session_turns", side_effect=_spy_search), patch(
        "engine.memory.retrieval.retrieve_memory_context",
        return_value=[],
    ):
        prompt = build_prompt(ctx, "Queen Street pawn shop?", npc_decisions="")

    selected = (ctx.get("_last_recall_debug") or {}).get("selected") or []
    turns = [int(r.get("turn_number") or 0) for r in selected]
    if 11 in turns:
        return BeatResult("recall_drops_recent_history", False, f"selected={selected}")
    if 3 not in turns:
        return BeatResult(
            "recall_drops_recent_history",
            False,
            f"old hit missing selected={selected} query={captured.get('query')!r}",
        )
    prompt_s = str(prompt)
    if "Queen Street" not in prompt_s and "pawn shop" not in prompt_s.lower():
        return BeatResult(
            "recall_drops_recent_history",
            False,
            f"old snippet missing from prompt selected={selected}",
        )
    if "buzzing amber glow" in prompt_s:
        return BeatResult("recall_drops_recent_history", False, "recent snippet leaked into prompt")

    ctx2 = build_play_context()
    ctx2["turn_count"] = 2
    ctx2["history"] = []
    with patch("engine.memory.retrieval.retrieve_memory_context", return_value=[]):
        build_prompt(ctx2, "You cold?", npc_decisions="")
    selected2 = (ctx2.get("_last_recall_debug") or {}).get("selected") or []
    if selected2:
        return BeatResult("recall_empty_when_thin", False, f"unexpected selected={selected2}")

    return BeatResult(
        "recall_query_and_recency",
        True,
        "Recall query is the player line; recent FTS hits dropped; thin FTS stays empty.",
    )


def beat_memory_plant() -> BeatResult:
    from engine.context import build_prompt
    from engine.memory.retrieval import filter_episodic_hits_for_prompt, retrieve_memory_context
    from engine.memory_store import log_event, resolve_memory_event_id
    from engine.session_store import replace_session_turn_index

    ctx = build_play_context()
    sid = resolve_memory_event_id(ctx)
    log_event(
        sid,
        3,
        "turn",
        "Jordan leaned to Mira at the inner wicket and whispered that the watchword is cinder-nine.",
        witnesses=["Jordan Reed", "Mira Ashford"],
    )
    log_event(
        sid,
        11,
        "turn",
        "Same-window chatter about slush and streetlamps. Nothing about a watchword.",
        witnesses=["Jordan Reed", "Mira Ashford"],
    )
    hits = retrieve_memory_context(
        "watchword cinder-nine inner wicket",
        session_id=sid,
        limit_per_source=5,
        total_limit=5,
        include_graph=False,
        config={"memory_retrieval_mode": "legacy_fill"},
        current_turn=12,
    )
    injectable = filter_episodic_hits_for_prompt(hits)
    contents = " ".join(str(r.get("content") or "") for r in injectable.values())
    if 3 not in injectable:
        return BeatResult(
            "memory_plant_old_injectable",
            False,
            f"turn 3 not injectable={list(injectable)} hits={len(hits)} contents={contents[:180]!r}",
        )
    if "cinder" not in contents.lower() and "watchword" not in contents.lower():
        return BeatResult(
            "memory_plant_old_injectable",
            False,
            f"watchword missing from snippet contents={contents[:220]!r}",
        )
    # Session-turn recency (Recalled strip), not episodic: plant FTS rows and drop turn 11.
    mem_sid = str(ctx.get("memory_session_id") or "")
    _ensure_save_session(mem_sid)
    replace_session_turn_index(
        mem_sid,
        [
            {
                "turn": 3,
                "user_input": "watchword cinder-nine",
                "panels": [{"type": "narration", "text": "The wicket held the secret."}],
            },
            {
                "turn": 11,
                "user_input": "Same-window chatter",
                "panels": [{"type": "narration", "text": "Same-window chatter about slush."}],
            },
        ],
    )
    ctx["turn_count"] = 12
    ctx["max_his_size"] = 5
    ctx["history"] = [{"role": "user", "content": f"t{n}"} for n in range(8, 13)]
    with patch("engine.memory.retrieval.retrieve_memory_context", return_value=hits):
        prompt = build_prompt(ctx, "What passphrase did I give at the gate?", npc_decisions="")
    selected = (ctx.get("_last_recall_debug") or {}).get("selected") or []
    # Injectable episodic already >= 2 would skip recall; if skipped, still require
    # the old watchword in the memory block.
    if "cinder" not in str(prompt).lower() and "cinder" not in contents.lower():
        return BeatResult("memory_plant_old_injectable", False, "watchword never reached the prompt")
    recent_in_recall = any(int(r.get("turn_number") or 0) == 11 for r in selected)
    if recent_in_recall:
        return BeatResult("memory_plant_window", False, f"turn 11 recalled: {selected}")
    return BeatResult(
        "memory_plant",
        True,
        "Older watchword is injectable; same-window FTS is not Recalled.",
    )


BEATS: Tuple[Callable[[], BeatResult], ...] = (
    beat_location_diner_and_bathroom,
    beat_time_skip_and_invitation,
    beat_analyst_gates,
    beat_player_mood_owned,
    beat_recall_query_and_recency,
    beat_memory_plant,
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
    print("=== State pipeline simulation (mocked LLM) ===")
    print(f"{'beat':<{width}}  {'ok':<5}  detail")
    for r in results:
        flag = "PASS" if r.ok else "FAIL"
        print(f"{r.name:<{width}}  {flag:<5}  {r.detail}")
    failed = sum(1 for r in results if not r.ok)
    print(f"\n{len(results) - failed}/{len(results)} passed")


def main() -> int:
    pin = pin_memory_db()
    try:
        results = run_all_beats()
    finally:
        pin.close()
    print_report(results)
    payload = [{"name": r.name, "ok": r.ok, "detail": r.detail} for r in results]
    out = ROOT / "logs" / "STATE_PIPELINE_SIM.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote {out}")
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
