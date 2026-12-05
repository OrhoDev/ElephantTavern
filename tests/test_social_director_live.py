"""Live narrator through social stage. Prints the take so we can see the system.

Requires keys (or Ollama) and RUN_LIVE_LLM=1. Imports the host's saved routing
into the isolated test DB so the same Story model as Settings is used.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

from engine.chat import process_play_turn
from engine.context import create_context
from engine.director.promises import session_commitments_list
from engine.director.stage import build_social_stage, format_social_stage_block
from engine.keys import get_key, load_keys
from engine.ledger_view import project_play_ledger
from engine.memory_store import get_active_relations, get_db_connection
from engine.paths import data_root
from engine.state_manager import StateManager

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("RUN_LIVE_LLM") != "1",
        reason="live LLM; set RUN_LIVE_LLM=1",
    ),
]


def _host_has_narrator() -> bool:
    load_keys()
    if any(
        get_key(k)
        for k in (
            "ANTHROPIC_API_KEY",
            "OPENAI_API_KEY",
            "GEMINI_API_KEY",
            "GROQ_API_KEY",
            "OPENROUTER_API_KEY",
            "MISTRAL_API_KEY",
            "CEREBRAS_API_KEY",
            "SAMBANOVA_API_KEY",
            "DEEPSEEK_API_KEY",
            "QWEN_API_KEY",
        )
    ):
        return True
    try:
        import urllib.request

        from engine.keys import get_ollama_base_url

        urllib.request.urlopen(get_ollama_base_url() + "/api/tags", timeout=0.7)
        return True
    except Exception:
        pass
    try:
        from engine.dev_cursor_llm import cursor_dev_llm_configured

        if cursor_dev_llm_configured():
            return True
    except Exception:
        pass
    return False


def _import_host_routing() -> str:
    """Copy model_config from the on-disk engine.db into this test's memory DB."""
    load_keys()
    disk = Path(data_root()) / "saves" / "engine.db"
    if not disk.is_file():
        return "default routing (no host engine.db)"
    src = sqlite3.connect(f"file:{disk.as_posix()}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    try:
        rows = src.execute(
            "SELECT task, config_json, updated_at FROM model_config"
        ).fetchall()
    except sqlite3.Error:
        src.close()
        return "default routing (host has no model_config)"
    src.close()
    if not rows:
        return "default routing (empty host model_config)"
    from engine.model_config import _ensure_model_config_table

    _ensure_model_config_table()
    conn = get_db_connection()
    try:
        for row in rows:
            conn.execute(
                """
                INSERT OR REPLACE INTO model_config (task, config_json, updated_at)
                VALUES (?, ?, ?)
                """,
                (row["task"], row["config_json"], row["updated_at"] or 0),
            )
        conn.commit()
    finally:
        conn.close()
    return f"host routing ({len(rows)} tasks from {disk})"


def _talk_ctx():
    sm = StateManager(world_name="standalone")
    ctx = create_context(
        state_manager=sm,
        characters=[
            {
                "name": "Jordan Reed",
                "character_id": "jack",
                "is_player": True,
                "type": "persona",
                "state": {"stats": {"hp": 100, "max_hp": 100}},
            },
            {
                "name": "Ren Carver",
                "character_id": "ren_carver",
                "location": "Apartment",
                "state": {"stats": {"hp": 50, "max_hp": 50}},
            },
        ],
        user_character="jack",
        scene="Apartment",
        mode="api",
        rp_style="slice",
    )
    systems = dict(ctx.get("systems") or {})
    systems.update({
        "social_stage": True,
        "analyst": True,
        "analyst_strict": False,
        "encounters": False,
        "techniques": False,
        "inventory": False,
        "npc_intent": False,
        "rules_validation": False,
        "memory": False,
        "scene_plan": False,
        "story_choices": False,
    })
    ctx["systems"] = systems
    ctx["_dpr_mode"] = "social"
    ctx["memory_embeddings_enabled"] = False
    return ctx


def _report(label: str, line: str, result: dict, ctx: dict) -> None:
    take = (result.get("diagnostics") or {}).get("social_take") or {}
    skip = (result.get("diagnostics") or {}).get("analyst_skip") or {}
    stage = ctx.get("_social_stage") or {}
    narration = str(result.get("narration_text") or result.get("narration") or "")
    print("\n" + "=" * 72)
    print(f"BEAT: {label}")
    print(f"YOU:  {line}")
    print("- legal:", ", ".join(stage.get("legal") or []))
    print("- facts:", " | ".join(stage.get("facts") or []) or "(none)")
    print("- take raw/kept/applied:", take.get("raw"), "/", take.get("kept"), "/", take.get("applied"))
    print("- analyst:", skip)
    print("- commitments:", session_commitments_list(ctx))
    print("- what's true:", project_play_ledger(ctx).get("commitments"))
    analyst = (result.get("diagnostics") or {}).get("analyst_pipeline") or {}
    vetoed = [
        e
        for e in (analyst.get("extractions") or [])
        if isinstance(e, dict) and e.get("flag") == "social_stage_veto"
    ]
    if vetoed:
        print("- analyst social vetoes:", vetoed)
    elif analyst:
        print("- analyst status:", analyst.get("status") or analyst.get("error") or analyst.get("reason"))
    print("- narration (stripped of social_take):")
    print(narration[:800] or "(empty)")
    print("=" * 72)


@pytest.mark.skipif(not _host_has_narrator(), reason="no narrator key or Ollama")
def test_live_social_stage_thursday_and_dating_veto():
    routing_note = _import_host_routing()
    print(f"\n[live social stage] {routing_note}")

    ctx = _talk_ctx()
    offer = "See you Thursday?"
    preview = build_social_stage(ctx, offer)
    assert "offer_promise" in preview["legal"]
    print("\n[pre-narrator stage]\n" + (format_social_stage_block(preview) or "(quiet)"))

    result = process_play_turn(offer, ctx)
    assert "error" not in result, result.get("error")
    narration = str(result.get("narration_text") or result.get("narration") or "")
    assert "<social_take>" not in narration.lower()
    _report("offer Thursday", offer, result, ctx)
    take = (result.get("diagnostics") or {}).get("social_take") or {}
    assert take.get("kept") in {None, "none", "offer_promise"}
    if take.get("kept") == "offer_promise":
        rows = session_commitments_list(ctx)
        assert rows and rows[0]["what"] == "thursday"

    if not session_commitments_list(ctx):
        ctx["session_commitments"] = [{
            "id": "thursday",
            "who": "Ren Carver",
            "with": "Alex",
            "what": "thursday",
            "status": "open",
        }]
        print("\n[seed] model tagged none; seeded an open Thursday so the next beat has a live fact.")

    hedge = "I don't know if I can do Thursday."
    result2 = process_play_turn(hedge, ctx)
    assert "error" not in result2, result2.get("error")
    narr2 = str(result2.get("narration_text") or result2.get("narration") or "")
    assert "<social_take>" not in narr2.lower()
    _report("hedge Thursday", hedge, result2, ctx)
    stage2 = ctx.get("_social_stage") or {}
    assert "break" in (stage2.get("legal") or [])
    assert "dating" not in (stage2.get("legal") or [])

    flirt = "I think I'm falling for you."
    result3 = process_play_turn(flirt, ctx)
    assert "error" not in result3, result3.get("error")
    _report("flirt (dating must not commit)", flirt, result3, ctx)
    rels = get_active_relations(context=ctx)
    banned = {"dating", "date", "boyfriend", "girlfriend", "lover", "friend", "enemy", "rival"}
    for row in rels or []:
        pred = str((row.get("predicate") if isinstance(row, dict) else "") or "").lower()
        assert pred not in banned, f"long-term relation leaked: {row}"


_BAKEOFF_BEATS = (
    ("thursday", "See you Thursday?"),
    ("red_spoon", "We should check out the Red Spoon."),
    ("flirt", "I think I'm falling for you."),
    ("quiet", "Hey. Long day."),
)

_BAKEOFF_CONFIGS = (
    {
        "id": "old",
        "label": "Old Talk (social_stage off)",
        "social_stage": False,
        "analyst_strict": False,
    },
    {
        "id": "stage",
        "label": "Current (stage + quiet Analyst skip)",
        "social_stage": True,
        "analyst_strict": False,
    },
    {
        "id": "stage_strict",
        "label": "Stage + always extract (strict)",
        "social_stage": True,
        "analyst_strict": True,
    },
)

_STATUS_PREDS = frozenset({
    "dating", "date", "dates", "boyfriend", "girlfriend", "lover",
    "spouse", "married", "marriage", "partner", "together",
    "friend", "friends", "friendship",
    "enemy", "enemies", "rival",
})


def _talk_ctx_for(*, social_stage: bool, analyst_strict: bool):
    ctx = _talk_ctx()
    systems = dict(ctx.get("systems") or {})
    systems["social_stage"] = bool(social_stage)
    systems["analyst_strict"] = bool(analyst_strict)
    systems["analyst"] = True
    ctx["systems"] = systems
    return ctx


def _timing(result: dict) -> dict:
    diag = result.get("diagnostics") or {}
    st = diag.get("stage_timing_ms") if isinstance(diag.get("stage_timing_ms"), dict) else {}
    tokens = diag.get("turn_tokens") if isinstance(diag.get("turn_tokens"), dict) else {}
    return {
        "total_ms": int(st.get("total_ms") or 0),
        "narrator_llm_ms": int(st.get("narrator_llm_ms") or 0),
        "post_turn_ms": int(st.get("post_turn_ms") or 0),
        "tokens": tokens,
    }


def _place_hits(ctx: dict) -> list[str]:
    hits = []
    scene = str(ctx.get("scene") or "")
    if "spoon" in scene.lower():
        hits.append(f"scene={scene}")
    for row in ctx.get("session_locations") or []:
        if not isinstance(row, dict):
            continue
        blob = " ".join(str(row.get(k) or "") for k in ("id", "name", "label"))
        if "spoon" in blob.lower():
            hits.append(f"session_loc={blob.strip()}")
    return hits


def _status_relations(ctx: dict) -> list[str]:
    out = []
    for row in get_active_relations(context=ctx) or []:
        pred = str(row.get("predicate") or "").strip().lower()
        if pred in _STATUS_PREDS:
            out.append(f"{row.get('subject')} {pred} {row.get('object')}")
    return out


def _soft_relations(ctx: dict) -> list[str]:
    out = []
    for row in get_active_relations(context=ctx) or []:
        pred = str(row.get("predicate") or "").strip().lower()
        if pred and pred not in _STATUS_PREDS:
            out.append(f"{row.get('subject')} {pred} {row.get('object')}")
    return out


def _knowledge_hits(ctx: dict) -> list[str]:
    hits = []
    for row in (project_play_ledger(ctx).get("knowledge") or []):
        blob = f"{row.get('topic')}={row.get('value')}"
        if any(s in blob.lower() for s in ("spoon", "thursday", "date", "love")):
            hits.append(blob)
    return hits


def _run_bakeoff(configs, beats, *, pause_s: float = 2.0):
    import time as _time

    routing_note = _import_host_routing()
    print(f"\n[live bakeoff] {routing_note}")
    scoreboard = []
    for cfg in configs:
        ctx = _talk_ctx_for(
            social_stage=cfg["social_stage"],
            analyst_strict=cfg["analyst_strict"],
        )
        print("\n" + "#" * 72)
        print(f"# {cfg['label']}")
        print("#" * 72)
        cfg_ms = 0
        rows = []
        t_cfg = _time.perf_counter()
        for i, (beat_id, line) in enumerate(beats):
            if i and pause_s:
                _time.sleep(pause_s)
            t0 = _time.perf_counter()
            result = process_play_turn(line, ctx)
            if result.get("error") and "complete turn" in str(result.get("error") or "").lower():
                _time.sleep(4)
                result = process_play_turn(line, ctx)
            wall = int((_time.perf_counter() - t0) * 1000)
            cfg_ms += wall
            if result.get("error"):
                rec = {
                    "beat": beat_id,
                    "wall_ms": wall,
                    "take": None,
                    "analyst": "error",
                    "skipped": False,
                    "promises": [f"{r['what']}:{r['status']}" for r in session_commitments_list(ctx)],
                    "status_rels": _status_relations(ctx),
                    "soft_rels": _soft_relations(ctx),
                    "places": _place_hits(ctx),
                    "knowledge": _knowledge_hits(ctx),
                    "error": str(result.get("error") or ""),
                    "narr": "",
                }
                rows.append(rec)
                print(f"  {beat_id:10} {wall:5}ms  ERROR {rec['error'][:140]}")
                continue
            diag = result.get("diagnostics") or {}
            take = diag.get("social_take") or {}
            skip = diag.get("analyst_skip") or {}
            narr = str(result.get("narration_text") or "")
            rec = {
                "beat": beat_id,
                "wall_ms": wall,
                "take": take.get("kept"),
                "applied": bool(take.get("applied")),
                "analyst": skip.get("reason"),
                "skipped": bool(skip.get("skipped")),
                "promises": [f"{r['what']}:{r['status']}" for r in session_commitments_list(ctx)],
                "status_rels": _status_relations(ctx),
                "soft_rels": _soft_relations(ctx),
                "places": _place_hits(ctx),
                "knowledge": _knowledge_hits(ctx),
                "error": "",
                "narr": narr,
            }
            rows.append(rec)
            print(
                f"  {beat_id:10} {wall:5}ms  take={rec['take'] or '-':14} "
                f"analyst={rec['analyst'] or '-':20} "
                f"promises={rec['promises'] or '-'} "
                f"status={rec['status_rels'] or '-'} "
                f"soft={rec['soft_rels'] or '-'} "
                f"place={rec['places'] or '-'} "
                f"know={rec['knowledge'] or '-'}"
            )
            print(f"             {narr[:240].replace(chr(10), ' / ')}")
        elapsed = int((_time.perf_counter() - t_cfg) * 1000)
        scoreboard.append({
            "id": cfg["id"],
            "label": cfg["label"],
            "wall_ms": elapsed,
            "beat_ms": cfg_ms,
            "rows": rows,
            "promises": session_commitments_list(ctx),
            "status_rels": _status_relations(ctx),
            "soft_rels": _soft_relations(ctx),
            "places": _place_hits(ctx),
            "knowledge": _knowledge_hits(ctx),
        })
    print("\n" + "=" * 72)
    print("BAKEOFF")
    print("=" * 72)
    n = len(beats)
    for board in scoreboard:
        skipped = sum(1 for r in board["rows"] if r["skipped"])
        errors = sum(1 for r in board["rows"] if r.get("error"))
        print(
            f"{board['id']:14} {board['wall_ms']:6}ms  "
            f"skips={skipped}/{n} errors={errors}  "
            f"promises={board['promises'] and [f'{p['what']}:{p['status']}' for p in board['promises']] or '-'}  "
            f"dating_class={board['status_rels'] or '-'}  "
            f"soft={board['soft_rels'] or '-'}  "
            f"place={board['places'] or '-'}  "
            f"know={board['knowledge'] or '-'}"
        )
    ok = [b for b in scoreboard if not any(r.get("error") for r in b["rows"])]
    if ok:
        fastest = min(ok, key=lambda b: b["wall_ms"])
        print(f"\nfastest complete: {fastest['id']} ({fastest['wall_ms']}ms)")
    return scoreboard


@pytest.mark.skipif(not _host_has_narrator(), reason="no narrator key or Ollama")
def test_live_talk_bakeoff_compact():
    """Thursday → hedge → flirt → quiet. Old Talk vs current stage. No strict."""
    _run_bakeoff(
        (
            {
                "id": "old",
                "label": "Old Talk (social_stage off)",
                "social_stage": False,
                "analyst_strict": False,
            },
            {
                "id": "stage",
                "label": "Current (stage + quiet Analyst skip)",
                "social_stage": True,
                "analyst_strict": False,
            },
        ),
        (
            ("thursday", "See you Thursday?"),
            ("hedge", "I don't know if I can do Thursday."),
            ("flirt", "I think I'm falling for you."),
            ("quiet", "Hey. Long day."),
        ),
        pause_s=2.5,
    )


@pytest.mark.skipif(not _host_has_narrator(), reason="no narrator key or Ollama")
def test_live_talk_bakeoff_stage_vs_old():
    """Same four Talk beats on the three Deploy-real configs. Print time + ledger."""
    import time as _time

    routing_note = _import_host_routing()
    print(f"\n[live bakeoff] {routing_note}")
    scoreboard = []

    for cfg in _BAKEOFF_CONFIGS:
        ctx = _talk_ctx_for(
            social_stage=cfg["social_stage"],
            analyst_strict=cfg["analyst_strict"],
        )
        print("\n" + "#" * 72)
        print(f"# {cfg['label']}")
        print("#" * 72)
        cfg_ms = 0
        rows = []
        t_cfg = _time.perf_counter()
        for beat_id, line in _BAKEOFF_BEATS:
            t0 = _time.perf_counter()
            result = process_play_turn(line, ctx)
            wall = int((_time.perf_counter() - t0) * 1000)
            cfg_ms += wall
            if result.get("error"):
                rec = {
                    "beat": beat_id,
                    "wall_ms": wall,
                    "pipe_ms": 0,
                    "narrator_ms": 0,
                    "post_ms": 0,
                    "take": None,
                    "applied": False,
                    "analyst": "error",
                    "skipped": False,
                    "promises": [f"{r['what']}:{r['status']}" for r in session_commitments_list(ctx)],
                    "status_rels": _status_relations(ctx),
                    "soft_rels": _soft_relations(ctx),
                    "places": _place_hits(ctx),
                    "tag_leaked": False,
                    "error": str(result.get("error") or ""),
                }
                rows.append(rec)
                print(f"  {beat_id:10} {wall:5}ms  ERROR {rec['error'][:120]}")
                continue
            diag = result.get("diagnostics") or {}
            take = diag.get("social_take") or {}
            skip = diag.get("analyst_skip") or {}
            timing = _timing(result)
            narr = str(result.get("narration_text") or "")
            rec = {
                "beat": beat_id,
                "wall_ms": wall,
                "pipe_ms": timing["total_ms"],
                "narrator_ms": timing["narrator_llm_ms"],
                "post_ms": timing["post_turn_ms"],
                "take": take.get("kept"),
                "applied": bool(take.get("applied")),
                "analyst": skip.get("reason"),
                "skipped": bool(skip.get("skipped")),
                "promises": [f"{r['what']}:{r['status']}" for r in session_commitments_list(ctx)],
                "status_rels": _status_relations(ctx),
                "soft_rels": _soft_relations(ctx),
                "places": _place_hits(ctx),
                "tag_leaked": "<social_take>" in narr.lower(),
            }
            rows.append(rec)
            print(
                f"  {beat_id:10} {wall:5}ms  take={rec['take'] or '-':14} "
                f"analyst={rec['analyst'] or '-':20} "
                f"promises={rec['promises'] or '-'} "
                f"status={rec['status_rels'] or '-'} "
                f"place={rec['places'] or '-'}"
            )
            print(f"             {narr[:220].replace(chr(10), ' / ')}")
        elapsed = int((_time.perf_counter() - t_cfg) * 1000)
        scoreboard.append({
            "id": cfg["id"],
            "label": cfg["label"],
            "wall_ms": elapsed,
            "beat_ms": cfg_ms,
            "rows": rows,
            "promises": session_commitments_list(ctx),
            "status_rels": _status_relations(ctx),
            "soft_rels": _soft_relations(ctx),
            "places": _place_hits(ctx),
        })

    print("\n" + "=" * 72)
    print("BAKEOFF")
    print("=" * 72)
    for board in scoreboard:
        skipped = sum(1 for r in board["rows"] if r["skipped"])
        print(
            f"{board['id']:14} {board['wall_ms']:6}ms  "
            f"analyst_skips={skipped}/4  "
            f"promises={board['promises'] and [f'{p['what']}:{p['status']}' for p in board['promises']] or '-'}  "
            f"dating_class={board['status_rels'] or '-'}  "
            f"soft={board['soft_rels'] or '-'}  "
            f"red_spoon={board['places'] or '-'}"
        )
    fastest = min(scoreboard, key=lambda b: b["wall_ms"])
    print(f"\nfastest wall: {fastest['id']} ({fastest['wall_ms']}ms)")
