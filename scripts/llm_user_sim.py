#!/usr/bin/env python3
"""LLM-vs-LLM Play session on DeepSeek. Isolated memory DB. Host routing untouched.

One hop writes the player's next line (player_suggest prompts). The next hop is
the real narrator through process_play_turn. Spend is metered from usage + official
Flash rates.

  python scripts/llm_user_sim.py --scenes gate,palace,streetcar --turns 10
  python scripts/llm_user_sim.py --scene gate --turns 12
  python scripts/llm_user_sim.py --resume --turns 16
"""

from __future__ import annotations

import argparse
import json
import secrets
import sys
import time
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Official deepseek-flash USD / 1M. https://api-docs.deepseek.com/quick_start/pricing
_RATES = {
    "off_peak": {"hit": 0.003, "miss": 0.15, "output": 0.60},
    "peak": {"hit": 0.006, "miss": 0.30, "output": 1.20},
}
_SEED = (
    "*I sit hunched over my laptop on the couch, playing Fallout 1. "
    "Not the most exciting way to spend a Friday, but it's better than nothing.*"
)
_SCENES = {
    "apartment": {
        "kind": "talk",
        "label": "Talk / Jack Doyle / Kim Pine / Apartment",
        "world": "standalone",
        "scene": "Apartment",
        "player": "jack",
        "cast": ["jack", "kim_pine"],
        "minutes": 21 * 60,
        "weather": "",
        "starting_scenario": "",
        "rp_style": "slice",
    },
    "gate": {
        "kind": "world",
        "label": "Ashfall / Jordan Reed / Guild Officer Kesh / Crossing Gate",
        "world": "ashfall_crossing",
        "scene": "Crossing Gate",
        "player": "jordan_reed",
        "cast": ["jordan_reed", "guild_officer_kesh"],
        "minutes": 18 * 60,
        "weather": "ash haze",
        "starting_scenario": "Ash in the air. The queue is slow.",
        "rp_style": "balanced",
    },
    "palace": {
        "kind": "world",
        "label": "Scott world / Jack Doyle / Kim Pine / Lee's Palace",
        "world": "scott_pilgrim",
        "scene": "Lee's Palace",
        "player": "jack_doyle",
        "cast": ["jack_doyle", "kim_pine"],
        "minutes": 21 * 60 + 30,
        "weather": "damp Toronto night",
        "starting_scenario": "Doors are open. Sound check is late.",
        "rp_style": "slice",
    },
    "streetcar": {
        "kind": "world",
        "label": "Scott world / Jack Doyle / Ramona Flowers / Toronto Streetcar",
        "world": "scott_pilgrim",
        "scene": "Toronto Streetcar",
        "player": "jack_doyle",
        "cast": ["jack_doyle", "ramona_flowers"],
        "minutes": 16 * 60 + 40,
        "weather": "overcast",
        "starting_scenario": "The car is crowded. Next stop is unannounced.",
        "rp_style": "slice",
    },
}


def _is_peak(now: datetime) -> bool:
    if now.weekday() >= 5:
        return False
    minutes = now.hour * 60 + now.minute
    return (60 <= minutes < 240) or (360 <= minutes < 600)


def _usd(hit: int, miss: int, out: int, rates: dict) -> float:
    return (hit * rates["hit"] + miss * rates["miss"] + out * rates["output"]) / 1_000_000.0


def _cache_pair(status: str, prompt: int) -> tuple[int, int]:
    from engine.prompt_prefix_cache import parse_cache_status

    cache = parse_cache_status(str(status or ""))
    hit = int(cache.get("cache_hit_tokens") or cache.get("cache_read_tokens") or 0)
    miss = cache.get("cache_miss_tokens")
    if miss is None:
        miss = max(0, int(prompt) - hit)
    return hit, int(miss)


def _diag_cache(diag: dict, prompt: int, prefix: str = "") -> tuple[int, int]:
    cache = dict(diag.get("cache_telemetry") or {})
    hit_key = f"{prefix}cache_hit_tokens" if prefix else "cache_hit_tokens"
    read_key = f"{prefix}cache_read_tokens" if prefix else "cache_read_tokens"
    miss_key = f"{prefix}cache_miss_tokens" if prefix else "cache_miss_tokens"
    hit = int(cache.get(hit_key) or cache.get(read_key) or 0)
    miss = cache.get(miss_key)
    if miss is None:
        miss = max(0, int(prompt) - hit)
    return hit, int(miss)


def _isolate_db() -> object:
    import engine.memory_store as ms
    import engine.session_store as ss
    from engine.sqlite_connect import connect_sqlite

    uri = f"file:et_user_sim_{uuid.uuid4().hex}?mode=memory&cache=shared"
    ms.DB_PATH = uri
    ss.DB_PATH = uri
    ms._schema_ready = False
    ss._schema_ready = False
    pin = connect_sqlite(uri)
    ms.ensure_schema()
    ss._ensure_schema(pin)
    return pin


def _latest_report() -> Path | None:
    qa = ROOT / "docs" / "qa" / "llm_user_sim.json"
    if qa.is_file():
        return qa
    logs = sorted((ROOT / "logs").glob("llm_user_sim_*.json"), key=lambda p: p.stat().st_mtime)
    return logs[-1] if logs else None


def _hydrate_from_report(ctx: dict, report: dict) -> list[dict]:
    from engine.context.session_lifecycle import add_to_history, set_pending_turn
    from engine.turn_history import ingest_narrator_turn, ingest_player_turn

    prior = [b for b in (report.get("beats") or []) if isinstance(b, dict) and b.get("player_line")]
    if not prior:
        return []
    ctx["max_his_size"] = max(int(ctx.get("max_his_size") or 10), len(prior) * 2 + 8)
    for beat in prior[:-1]:
        add_to_history(ctx, ingest_player_turn(str(beat.get("player_line") or "")))
        narr = str(beat.get("narration") or "").strip()
        if narr:
            add_to_history(ctx, ingest_narrator_turn(narr))
    last = prior[-1]
    set_pending_turn(
        ctx,
        str(last.get("player_line") or ""),
        str(last.get("narration") or ""),
        turn_number=int(last.get("n") or len(prior)),
    )
    ctx["turn_count"] = int(last.get("n") or len(prior))
    return prior


def _pin_deepseek() -> None:
    from engine.model_config import (
        FallbackChain,
        ModelAssignment,
        save_routing_mode,
        save_task_config,
    )

    chain = FallbackChain([
        ModelAssignment("deepseek", "deepseek-flash", max_tokens=0, temperature=0.7),
    ])
    save_routing_mode("cloud")
    save_task_config("narrator", chain)
    save_task_config("analyst", chain)


def _load_char(sm, token: str, scene: str, *, is_player: bool) -> dict:
    raw = sm.get_character(token)
    if raw is None and isinstance(getattr(sm, "characters", None), dict):
        raw = sm.characters.get(token)
    if not isinstance(raw, dict):
        raise RuntimeError(f"missing character {token!r} in {getattr(sm, 'world_name', '?')}")
    row = deepcopy(raw)
    cid = str(row.get("character_id") or row.get("char_key") or token).strip()
    row["character_id"] = cid
    row["is_player"] = is_player
    row["present"] = True
    row["location"] = {"current": scene}
    row.setdefault("state", {})
    if not isinstance(row["state"], dict):
        row["state"] = {}
    row["state"].setdefault("stats", {"hp": 100, "max_hp": 100})
    return row


def _build_scene_ctx(spec: dict) -> dict:
    from engine.context import create_context
    from engine.play_profile import apply_play_profile_to_context, merge_systems
    from engine.state_manager import StateManager

    if spec.get("kind") == "talk":
        from tests.test_social_director_live import _talk_ctx

        ctx = _talk_ctx()
    else:
        sm = StateManager(world_name=str(spec["world"]), enable_retriever=False)
        try:
            from engine.memory_store import bootstrap_world_to_db

            bootstrap_world_to_db(str(spec["world"]), getattr(sm, "world_rules", {}) or {}, sm.characters)
        except Exception as exc:
            _log(f"  bootstrap {spec['world']}: {exc}")
        scene = str(spec["scene"])
        player_key = str(spec["player"])
        chars = [
            _load_char(sm, token, scene, is_player=(str(token) == player_key))
            for token in spec["cast"]
        ]
        ctx = create_context(
            state_manager=sm,
            characters=chars,
            user_character=player_key,
            scene=scene,
            starting_scenario=str(spec.get("starting_scenario") or ""),
            mode="api",
            rp_style=str(spec.get("rp_style") or "balanced"),
            use_inventory=True,
        )
        ctx["characters"] = chars
        ctx["chat_mode"] = "world"
    systems = merge_systems("adaptive")
    systems["memory"] = True
    systems["analyst"] = True
    systems["analyst_fast_path"] = False
    ctx["systems"] = systems
    apply_play_profile_to_context(ctx, "adaptive")
    ctx["memory_isolated"] = False
    ctx["memory_embeddings_enabled"] = False
    ctx["_dpr_mode"] = "social"
    chrono = ctx.setdefault("chrono", {})
    chrono["minutes"] = int(spec.get("minutes") or chrono.get("minutes") or 18 * 60)
    prefs = ctx.setdefault("session_prefs", {})
    if spec.get("weather"):
        prefs["weather"] = str(spec["weather"])
    return ctx


def _player_line(ctx: dict, avoided: list[str], *, opening: bool = False) -> dict:
    from engine.llm_router import ask_sync
    from engine.model_config import FallbackChain, ModelAssignment, get_routing_config
    from engine.player_suggest import (
        SUGGEST_MAX_TOKENS,
        SUGGEST_REROLL_PRESENCE_PENALTY,
        SUGGEST_REROLL_TEMPERATURE,
        SUGGEST_TEMPERATURE,
        build_suggest_prompt,
        build_suggest_system,
        sanitize_suggested_reply,
        snapshot_suggest_context,
    )

    snap = snapshot_suggest_context(ctx)
    seed = secrets.randbelow(2_147_483_646) + 1
    system = build_suggest_system(snap)
    prompt = build_suggest_prompt(
        snap,
        "",
        avoid=avoided,
        seed=seed,
        opening=opening,
    )
    routing = dict(get_routing_config())
    routing["narrator"] = FallbackChain([
        ModelAssignment("deepseek", "deepseek-flash", max_tokens=SUGGEST_MAX_TOKENS, temperature=0.9),
    ])
    ask_kw = {
        "temperature": SUGGEST_REROLL_TEMPERATURE if avoided else SUGGEST_TEMPERATURE,
        "max_tokens": SUGGEST_MAX_TOKENS,
        "seed": seed,
    }
    if avoided:
        ask_kw["presence_penalty"] = SUGGEST_REROLL_PRESENCE_PENALTY
    t0 = time.monotonic()
    content, p, c, status = ask_sync(
        "narrator",
        prompt,
        system=system,
        routing_config=routing,
        **ask_kw,
    )
    ms = int((time.monotonic() - t0) * 1000)
    text = sanitize_suggested_reply(
        content,
        str(snap.get("player_name") or ""),
        markers=snap.get("markers"),
    )
    hit, miss = _cache_pair(str(status or ""), int(p or 0))
    return {
        "ok": bool(text),
        "text": text,
        "raw_error": "" if text else str(content or "")[:240],
        "prompt_tokens": int(p or 0),
        "completion_tokens": int(c or 0),
        "cache_hit_tokens": hit,
        "cache_miss_tokens": miss,
        "ms": ms,
        "status": str(status or "")[:160],
    }


def _meter_row(kind: str, prompt: int, completion: int, hit: int, miss: int, now: datetime) -> dict:
    window = "peak" if _is_peak(now) else "off_peak"
    return {
        "kind": kind,
        "window": window,
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "cache_hit_tokens": hit,
        "cache_miss_tokens": miss,
        "usd_this_window": round(_usd(hit, miss, completion, _RATES[window]), 8),
        "usd_off_peak": round(_usd(hit, miss, completion, _RATES["off_peak"]), 8),
        "usd_peak": round(_usd(hit, miss, completion, _RATES["peak"]), 8),
    }


def _log(msg: str) -> None:
    print(msg, flush=True)


def _parse_scenes(raw: str) -> list[str]:
    names = [part.strip().lower() for part in str(raw or "").split(",") if part.strip()]
    unknown = [name for name in names if name not in _SCENES]
    if unknown:
        raise SystemExit(f"SIM_ABORT unknown scene(s): {', '.join(unknown)}")
    return names or ["gate", "palace", "streetcar"]


def main() -> int:
    import engine.memory_store as ms
    import engine.session_store as ss

    host_ms, host_ss = ms.DB_PATH, ss.DB_PATH
    try:
        return _main_impl()
    finally:
        ms.DB_PATH = host_ms
        ss.DB_PATH = host_ss
        ms._schema_ready = False
        ss._schema_ready = False


def _main_impl() -> int:
    parser = argparse.ArgumentParser(description="Isolated DeepSeek LLM-vs-LLM Play session")
    parser.add_argument("--turns", type=int, default=10)
    parser.add_argument("--seed-line", default="", help="If set, use this as beat 1 instead of the player LLM")
    parser.add_argument("--scene", default="", help="One scene id: gate, palace, streetcar, apartment")
    parser.add_argument(
        "--scenes",
        default="gate,palace,streetcar",
        help="Comma-separated scene ids (ignored when --scene or --resume)",
    )
    parser.add_argument(
        "--resume",
        nargs="?",
        const="latest",
        default="",
        help="Continue from docs/qa/llm_user_sim.json or a report path",
    )
    args = parser.parse_args()
    turns = max(1, min(int(args.turns), 40))

    from engine.keys import get_key, load_keys

    load_keys()
    if not get_key("DEEPSEEK_API_KEY"):
        _log("SIM_ABORT no DEEPSEEK_API_KEY")
        return 2

    if args.resume:
        scene_ids = ["apartment"]
    elif str(args.scene or "").strip():
        scene_ids = _parse_scenes(args.scene)
    else:
        scene_ids = _parse_scenes(args.scenes)

    reports: list[dict] = []
    batch_stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    for scene_id in scene_ids:
        spec = _SCENES[scene_id]
        pin = _isolate_db()
        try:
            payload = _run_scene(
                scene_id=scene_id,
                spec=spec,
                turns=turns,
                seed_line=str(args.seed_line or ""),
                resume_arg=str(args.resume or "") if scene_id == scene_ids[0] else "",
                stamp=f"{batch_stamp}_{scene_id}",
            )
            reports.append(payload)
        except Exception as ex:
            import traceback
            _log(f"SIM_SCENE_FAIL {scene_id}: {ex}")
            _log(traceback.format_exc())
            reports.append({
                "scene_id": scene_id,
                "fixture": spec.get("label"),
                "beats_completed": 0,
                "totals": {"usd_this_window": 0},
                "error": str(ex)[:400],
            })
        finally:
            pin.close()

    qa = ROOT / "docs" / "qa"
    qa.mkdir(parents=True, exist_ok=True)
    combined = {
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": "scripts/llm_user_sim.py",
        "model": "deepseek-flash",
        "scenes": [row.get("scene_id") for row in reports],
        "usd_this_window": round(sum(float((r.get("totals") or {}).get("usd_this_window") or 0) for r in reports), 8),
        "reports": [
            {
                "scene_id": r.get("scene_id"),
                "fixture": r.get("fixture"),
                "beats_completed": r.get("beats_completed"),
                "usd_this_window": (r.get("totals") or {}).get("usd_this_window"),
                "jsonl": r.get("jsonl"),
            }
            for r in reports
        ],
    }
    (qa / "llm_user_sim_scenes.json").write_text(
        json.dumps(combined, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    if reports:
        latest = qa / "llm_user_sim.json"
        latest.write_text(json.dumps(reports[-1], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _log(f"SIM_BATCH scenes={','.join(scene_ids)} usd={combined['usd_this_window']:.6f}")
    return 0 if reports and all(int(r.get("beats_completed") or 0) > 0 for r in reports) else 1


def _run_scene(
    *,
    scene_id: str,
    spec: dict,
    turns: int,
    seed_line: str,
    resume_arg: str,
    stamp: str,
) -> dict:
    from engine.chat import process_play_turn

    _pin_deepseek()
    ctx = _build_scene_ctx(spec)
    started = datetime.now(timezone.utc)
    prior_beats: list[dict] = []
    resume_path = ""
    if resume_arg:
        path = Path(resume_arg) if resume_arg != "latest" else _latest_report()
        if path is None or not path.is_file():
            raise RuntimeError("SIM_ABORT --resume but no prior report")
        resume_path = str(path)
        prior_beats = _hydrate_from_report(ctx, json.loads(path.read_text(encoding="utf-8")))
    beats: list[dict] = []
    avoided = [str(b.get("player_line") or "") for b in prior_beats if b.get("player_line")][-3:]
    player_fails = 0
    start_n = len(prior_beats)

    logs = ROOT / "logs"
    qa = ROOT / "docs" / "qa"
    logs.mkdir(exist_ok=True)
    qa.mkdir(parents=True, exist_ok=True)
    jsonl_path = logs / f"llm_user_sim_{stamp}.jsonl"

    _log(
        f"SIM_START scene={scene_id} turns={turns} resume={start_n} "
        f"model=deepseek-flash isolated=1 memory=1 utc={started.isoformat()}"
    )
    for i in range(turns):
        now = datetime.now(timezone.utc)
        if i == 0 and not prior_beats and seed_line.strip():
            player = {
                "ok": True,
                "text": seed_line.strip(),
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "cache_hit_tokens": 0,
                "cache_miss_tokens": 0,
                "ms": 0,
                "seeded": True,
            }
        else:
            player = _player_line(
                ctx,
                avoided,
                opening=(i == 0 and not prior_beats),
            )
            player["seeded"] = False
            if not player["ok"]:
                player_fails += 1
                _log(f"  beat {start_n + i + 1}: PLAYER_FAIL {player.get('raw_error')}")
                if player_fails >= 2:
                    _log("SIM_ABORT two player failures")
                    break
                continue
            player_fails = 0

        line = str(player["text"]).strip()
        t0 = time.monotonic()
        result = process_play_turn(line, ctx)
        if result.get("error") and "rate limited" in str(result.get("error") or "").lower():
            _log("  rate-limited, waiting 50s")
            time.sleep(50)
            t0 = time.monotonic()
            result = process_play_turn(line, ctx)
        # One soft retry on incomplete/provider miss — same line, fresh call.
        if result.get("error") and "rate limited" not in str(result.get("error") or "").lower():
            _log(
                f"  beat {start_n + i + 1}: NARRATOR_FAIL {result.get('error')} — retrying once"
            )
            time.sleep(1.0)
            t0 = time.monotonic()
            result = process_play_turn(line, ctx)
        narr_ms = int((time.monotonic() - t0) * 1000)
        if result.get("error"):
            err = str(result.get("error") or "unknown")[:240]
            _log(f"  beat {start_n + i + 1}: NARRATOR_FAIL {err} — skipping beat, continuing")
            beats.append(
                {
                    "n": start_n + i + 1,
                    "error": err,
                    "player_line": line,
                    "player_seeded": bool(player.get("seeded")),
                    "player_ms": int(player.get("ms") or 0),
                    "player": _meter_row(
                        "player",
                        int(player.get("prompt_tokens") or 0),
                        int(player.get("completion_tokens") or 0),
                        int(player.get("cache_hit_tokens") or 0),
                        int(player.get("cache_miss_tokens") or 0),
                        now,
                    ),
                    "skipped": True,
                }
            )
            with jsonl_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(beats[-1], ensure_ascii=False) + "\n")
            avoided = [b["player_line"] for b in beats if b.get("player_line")][-3:]
            continue

        diag = result.get("diagnostics") or {}
        narr_tok = diag.get("token_totals_narrator")
        tokens = diag.get("token_totals_this_turn") or {}
        a_usage = diag.get("analyst_tokens") or {}
        a_p = int(a_usage.get("prompt_tokens") or 0)
        a_c = int(a_usage.get("completion_tokens") or 0)
        if isinstance(narr_tok, dict):
            prompt = int(narr_tok.get("prompt") or 0)
            completion = int(narr_tok.get("completion") or 0)
        else:
            total_p = int(tokens.get("prompt") or 0)
            total_c = int(tokens.get("completion") or 0)
            prompt = max(0, total_p - a_p)
            completion = max(0, total_c - a_c)
        hit, miss = _diag_cache(diag, prompt)
        a_hit, a_miss = _diag_cache(diag, a_p, prefix="analyst_")
        routes = diag.get("llm_routes") or []
        narrator = next((r for r in routes if r.get("stage") == "narrator"), routes[0] if routes else {})
        narration = str(result.get("narration_text") or result.get("narration") or "")
        skip = diag.get("analyst_skip") or {}
        pipe = diag.get("analyst_pipeline") or {}
        extract_dbg = pipe.get("extract_debug") if isinstance(pipe, dict) else {}
        changes = pipe.get("extractions") if isinstance(pipe, dict) else None
        player_meter = _meter_row(
            "player",
            int(player.get("prompt_tokens") or 0),
            int(player.get("completion_tokens") or 0),
            int(player.get("cache_hit_tokens") or 0),
            int(player.get("cache_miss_tokens") or 0),
            now,
        )
        narr_meter = _meter_row("narrator", prompt, completion, hit, miss, now)
        analyst_meter = _meter_row("analyst", a_p, a_c, a_hit, a_miss, now)
        compact = ctx.get("_history_compact") if isinstance(ctx.get("_history_compact"), dict) else {}
        beat = {
            "n": start_n + i + 1,
            "player_line": line,
            "player_seeded": bool(player.get("seeded")),
            "player_ms": int(player.get("ms") or 0),
            "player": player_meter,
            "narrator": {
                **narr_meter,
                "provider": str(narrator.get("provider") or ""),
                "model": str(narrator.get("model") or ""),
                "ms": narr_ms,
                "analyst_skip": str(skip.get("reason") or ""),
                "history_compacted": bool(compact.get("compacted")),
                "history_rows": len(ctx.get("history") or []),
            },
            "analyst": {
                **analyst_meter,
                "status": str(pipe.get("status") or pipe.get("reason") or ""),
                "parse": (extract_dbg or {}).get("parse") if isinstance(extract_dbg, dict) else None,
                "changes": len(changes) if isinstance(changes, list) else 0,
                "calls": int(a_usage.get("calls") or 0),
            },
            "narration": narration,
        }
        beats.append(beat)
        avoided = [b["player_line"] for b in beats if b.get("player_line")][-3:]
        usd = (
            player_meter["usd_this_window"]
            + narr_meter["usd_this_window"]
            + analyst_meter["usd_this_window"]
        )
        _log(
            f"  beat {start_n + i + 1}/{start_n + turns}: "
            f"narrator={beat['narrator']['provider']}/{beat['narrator']['model']} "
            f"{prompt}P/{completion}C hit={hit} hist={beat['narrator']['history_rows']} "
            f"analyst={a_p}P/{a_c}C hit={a_hit} parse={beat['analyst']['parse']} "
            f"${usd:.6f} player_ms={beat['player_ms']} narr_ms={narr_ms}"
        )
        _log(f"    YOU: {line[:160]}")
        _log(f"    NARR: {narration.replace(chr(10), ' ')[:200]}")
        with jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(beat, ensure_ascii=False) + "\n")

    def _sum(kind: str, field: str) -> int:
        total = 0
        for b in beats:
            row = b.get(kind)
            if not isinstance(row, dict):
                continue
            try:
                total += int(row.get(field) or 0)
            except (TypeError, ValueError):
                continue
        return total

    p_hit, p_miss, p_out = _sum("player", "cache_hit_tokens"), _sum("player", "cache_miss_tokens"), _sum("player", "completion_tokens")
    n_hit, n_miss, n_out = _sum("narrator", "cache_hit_tokens"), _sum("narrator", "cache_miss_tokens"), _sum("narrator", "completion_tokens")
    a_hit, a_miss, a_out = _sum("analyst", "cache_hit_tokens"), _sum("analyst", "cache_miss_tokens"), _sum("analyst", "completion_tokens")
    window = "peak" if _is_peak(datetime.now(timezone.utc)) else "off_peak"
    usd_now = _usd(p_hit + n_hit + a_hit, p_miss + n_miss + a_miss, p_out + n_out + a_out, _RATES[window])
    usd_off = _usd(p_hit + n_hit + a_hit, p_miss + n_miss + a_miss, p_out + n_out + a_out, _RATES["off_peak"])
    payload = {
        "recorded_at_utc": started.isoformat(),
        "source": "scripts/llm_user_sim.py",
        "model": "deepseek-flash",
        "scene_id": scene_id,
        "fixture": f"{spec.get('label')} / memory on",
        "world": spec.get("world"),
        "scene": spec.get("scene"),
        "continued_from": resume_path or None,
        "prior_beats": start_n,
        "beats_requested": turns,
        "beats_completed": len(beats),
        "session_beats": start_n + len(beats),
        "window_at_end": window,
        "rates_usd_per_1m": _RATES,
        "totals": {
            "player_prompt_tokens": _sum("player", "prompt_tokens"),
            "player_completion_tokens": p_out,
            "narrator_prompt_tokens": _sum("narrator", "prompt_tokens"),
            "narrator_completion_tokens": n_out,
            "analyst_prompt_tokens": _sum("analyst", "prompt_tokens"),
            "analyst_completion_tokens": a_out,
            "cache_hit_tokens": p_hit + n_hit + a_hit,
            "cache_miss_tokens": p_miss + n_miss + a_miss,
            "usd_this_window": round(usd_now, 8),
            "usd_off_peak": round(usd_off, 8),
            "usd_peak": round(
                _usd(
                    p_hit + n_hit + a_hit,
                    p_miss + n_miss + a_miss,
                    p_out + n_out + a_out,
                    _RATES["peak"],
                ),
                8,
            ),
        },
        "this_run_beats": beats,
        "beats": prior_beats + beats,
        "jsonl": str(jsonl_path),
    }
    out_json = logs / f"llm_user_sim_{stamp}.json"
    latest = qa / "llm_user_sim.json"
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    out_json.write_text(text, encoding="utf-8")
    latest.write_text(text, encoding="utf-8")
    _log(
        f"SIM_DONE beats={payload['beats_completed']} "
        f"session={payload['session_beats']} "
        f"usd={payload['totals']['usd_this_window']:.6f}"
    )
    _log(f"WROTE {out_json}")
    return payload


if __name__ == "__main__":
    raise SystemExit(main())
