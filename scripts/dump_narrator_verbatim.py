#!/usr/bin/env python3
"""Dump the exact narrator LLM wire payload (system, few-shot, user, response_format).

Usage:
  python scripts/dump_narrator_verbatim.py
  python scripts/dump_narrator_verbatim.py --session-id scott_pilgrim_...
  python scripts/dump_narrator_verbatim.py --user-input '*I wave.* \"Hey.\"'
"""

from __future__ import annotations

import argparse
import json
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _schema_min_length(payload: Dict[str, Any]) -> Optional[int]:
    rf = payload.get("response_format") or {}
    js = rf.get("json_schema") or {}
    schema = js.get("schema") if isinstance(js.get("schema"), dict) else js
    if not isinstance(schema, dict):
        return None
    narr = (schema.get("properties") or {}).get("narration") or {}
    try:
        return int(narr.get("minLength"))
    except (TypeError, ValueError):
        return None


def _write_txt_sidecars(out: Path, dump: Dict[str, Any]) -> None:
    stem = out.with_suffix("")
    payload = dump.get("payload") or {}
    msgs = payload.get("messages") or []
    if msgs:
        (stem.with_suffix(".system.txt")).write_text(
            str(msgs[0].get("content") or ""), encoding="utf-8"
        )
    if len(msgs) >= 4:
        (stem.with_suffix(".few_shot_user.txt")).write_text(
            str(msgs[1].get("content") or ""), encoding="utf-8"
        )
        (stem.with_suffix(".few_shot_assistant.txt")).write_text(
            str(msgs[2].get("content") or ""), encoding="utf-8"
        )
    user_msg = msgs[-1] if msgs else {}
    (stem.with_suffix(".user.txt")).write_text(
        str(user_msg.get("content") or dump.get("user_prompt") or ""), encoding="utf-8"
    )
    rf = payload.get("response_format")
    if rf:
        (stem.with_suffix(".response_format.json")).write_text(
            json.dumps(rf, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def _latest_session_id(prefix: str = "scott_pilgrim") -> Optional[str]:
    import sqlite3

    db = ROOT / "saves" / "engine.db"
    if not db.is_file():
        return None
    with sqlite3.connect(db) as conn:
        row = conn.execute(
            "SELECT session_id FROM sessions WHERE session_id LIKE ? "
            "ORDER BY updated_at DESC LIMIT 1",
            (f"{prefix}%",),
        ).fetchone()
    return str(row[0]) if row else None


def _load_context(session_id: str) -> dict:
    from api.state import deepcopy_context
    from engine.context import load_session

    data = load_session(session_id)
    if not data:
        raise SystemExit(f"Session not found: {session_id}")
    raw_ctx = data.get("context")
    if not isinstance(raw_ctx, dict):
        raise SystemExit("Session package missing context")
    ctx = deepcopy_context(raw_ctx)
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    ctx.setdefault("memory_session_id", session_id)
    if meta.get("world"):
        ctx.setdefault("world_name", meta.get("world"))
    return ctx


def _build_wire(
    ctx: dict,
    user_input: str,
    tier: str,
    *,
    provider: str,
    model: str,
    pack_provider: Optional[str] = None,
    pack_model: Optional[str] = None,
) -> Dict[str, Any]:
    from engine.context import build_prompt, compile_system_prompt
    from engine.context.roster_labels import user_character_label_for_prompt
    from engine.engine_openai_compat import _build_messages
    from engine.llm_router.structured_output import narrator_structured_kwargs
    from engine.narration_pacing import narration_uses_json_schema, resolve_narrator_output_mode
    from engine.narration_panels.few_shot import resolve_narrator_few_shot
    from engine.pipeline.dpr import resolve_dpr
    from engine.pipeline.turn import TurnContextState

    tc = TurnContextState(user_input=user_input, context=ctx, tier=tier)
    dpr = resolve_dpr(tc)
    ctx["_dpr_mode"] = dpr.get("mode")
    ctx.setdefault("diagnostics", {})["dpr"] = dpr
    ctx["_narration_output_mode"] = resolve_narrator_output_mode(ctx)

    te_before = dict(ctx.get("token_economy") or {})
    user_label = user_character_label_for_prompt(ctx)
    system_before_pack = compile_system_prompt(tier, user_label, ctx, te_before)

    import engine.model_context as model_context

    _orig_pack = model_context.apply_context_window_pack
    if pack_provider or pack_model:
        def _pack_with_route(context, **kw):
            if pack_provider:
                kw["provider"] = pack_provider
            if pack_model:
                kw["model"] = pack_model
            return _orig_pack(context, **kw)

        model_context.apply_context_window_pack = _pack_with_route
    try:
        user_prompt = build_prompt(ctx, user_input, npc_decisions="", tier=tier)
    finally:
        model_context.apply_context_window_pack = _orig_pack
    te = ctx.get("token_economy") or {}
    system_final = compile_system_prompt(tier, user_label, ctx, te)

    inf = ctx.get("inference") or {}
    nar_temp = float(inf.get("narration_temperature", 0.75))
    model_s = str(model or inf.get("model") or "openai/gpt-oss-20b").strip()

    nar_kw: Dict[str, Any] = {"temperature": nar_temp, "model": model_s}
    few_shot = None
    light = bool(te.get("light_dialogue_contract")) or bool(te.get("compact_narration_system"))
    compact = bool(te.get("compact_narration_system"))
    if not te.get("skip_narration_few_shot"):
        custom_opening = bool(str(ctx.get("starting_scenario") or "").strip())
        few_shot = resolve_narrator_few_shot(
            None,
            tier=tier,
            roster=ctx.get("characters") or [],
            force_reprime=False,
            custom_starting_scenario=custom_opening,
            structured_json=narration_uses_json_schema(ctx),
            light=light,
        )
        if few_shot:
            few_shot = {k: v for k, v in few_shot.items() if not str(k).startswith("_")}

    if narration_uses_json_schema(ctx):
        nar_kw.update(narrator_structured_kwargs(ctx.get("characters") or [], context=ctx))

    messages = _build_messages(user_prompt, system_final, few_shot)
    payload: Dict[str, Any] = {
        "model": model_s,
        "messages": messages,
        "temperature": nar_temp,
    }
    if nar_kw.get("json_schema"):
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": nar_kw["json_schema"],
        }
    elif nar_kw.get("response_format"):
        payload["response_format"] = nar_kw["response_format"]

    pack_meta = te.get("_context_pack") if isinstance(te.get("_context_pack"), dict) else {}
    return {
        "meta": {
            "session_id": ctx.get("memory_session_id"),
            "user_character": ctx.get("user_character"),
            "world": ctx.get("world_name"),
            "dpr_mode": ctx.get("_dpr_mode"),
            "light": light,
            "compact": compact,
            "provider": provider,
            "model": model_s,
            "system_chars_before_pack": len(system_before_pack),
            "system_chars_final": len(system_final),
            "user_chars": len(user_prompt),
            "few_shot_in": (few_shot or {}).get("input") if few_shot else None,
            "response_format_type": payload.get("response_format", {}).get("type"),
            "narration_min_length": _schema_min_length(payload),
            "note": (
                "system_final is compiled after build_prompt (context pack). "
                "First turn of a session may compile system before pack on the live path; "
                "this dump matches a mid-session narrator call."
            ),
        },
        "payload": payload,
        "system_before_pack": system_before_pack,
        "user_prompt": user_prompt,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Dump verbatim narrator Groq/OpenAI payload")
    ap.add_argument("--session-id", help="Session in saves/engine.db")
    ap.add_argument(
        "--user-input",
        default=(
            '*I raise an eyebrow, lowering my voice so only Kim hears.* '
            '"Really? Does he do that?" '
            '*I ask, intrigued. She does know Scott the best, probably.*'
        ),
    )
    ap.add_argument("--tier", default="tier3")
    ap.add_argument("--provider", default="groq")
    ap.add_argument("--model", default="openai/gpt-oss-20b")
    ap.add_argument(
        "--pack-provider",
        help="Force context-window pack routing (e.g. groq for 8k compact system)",
    )
    ap.add_argument("--pack-model", help="Force pack model id (e.g. openai/gpt-oss-20b)")
    ap.add_argument(
        "--out",
        default=str(ROOT / "logs" / "narrator_prompt_verbatim.json"),
    )
    args = ap.parse_args()

    sid = args.session_id or _latest_session_id()
    if not sid:
        raise SystemExit("No session-id and no saves/engine.db sessions found")
    ctx = _load_context(sid)
    dump = _build_wire(
        ctx,
        args.user_input,
        tier=args.tier,
        provider=args.provider,
        model=args.model,
        pack_provider=args.pack_provider,
        pack_model=args.pack_model,
    )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(dump, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_txt_sidecars(out, dump)
    print(f"Wrote {out} ({out.stat().st_size} bytes)")
    m = dump["meta"]
    print(
        f"session={m.get('session_id')} player={m.get('user_character')} "
        f"dpr={m.get('dpr_mode')} compact={m.get('compact')} light={m.get('light')}"
    )
    print(
        f"system {m.get('system_chars_final')} chars | user {m.get('user_chars')} chars | "
        f"minLength={m.get('narration_min_length')} temp in payload={dump['payload'].get('temperature')}"
    )


if __name__ == "__main__":
    main()
