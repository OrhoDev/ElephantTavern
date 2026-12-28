"""Live narrator through social stage. Prints the take so we can see the system.

Requires keys (or Ollama) and RUN_LIVE_LLM=1. Imports the host's saved routing
into the isolated test DB so the same Story model as Settings is used.
"""

from __future__ import annotations

import os

import pytest

from engine.chat import process_play_turn
from engine.director.promises import session_commitments_list
from engine.director.stage import build_social_stage, format_social_stage_block
from engine.ledger_view import project_play_ledger
from engine.memory_store import get_active_relations
from tests.helpers.live_host import host_has_narrator as _host_has_narrator
from tests.helpers.live_host import import_host_routing as _import_host_routing
from tests.helpers.live_host import report as _report
from tests.helpers.live_host import talk_ctx as _talk_ctx

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("RUN_LIVE_LLM") != "1",
        reason="live LLM; set RUN_LIVE_LLM=1",
    ),
]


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
            f"promises={board['promises'] and [p['what'] + ':' + p['status'] for p in board['promises']] or '-'}  "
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
            f"promises={board['promises'] and [p['what'] + ':' + p['status'] for p in board['promises']] or '-'}  "
            f"dating_class={board['status_rels'] or '-'}  "
            f"soft={board['soft_rels'] or '-'}  "
            f"red_spoon={board['places'] or '-'}"
        )
    fastest = min(scoreboard, key=lambda b: b["wall_ms"])
    print(f"\nfastest wall: {fastest['id']} ({fastest['wall_ms']}ms)")
