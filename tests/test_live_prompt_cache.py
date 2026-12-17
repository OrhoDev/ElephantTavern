"""Live prefix-cache probe on a real narrator prompt, then two Play turns on DeepSeek.

RUN_LIVE_LLM=1. Does not write host routing. Cursor primary is turned off for this test
so the Play turns actually hit DeepSeek.
"""

from __future__ import annotations

import json
import os
import time

import pytest

from engine.chat import process_play_turn
from engine.context import build_prompt, compile_system_prompt
from engine.keys import load_keys
from engine.model_config import FallbackChain, ModelAssignment, save_task_config
from engine.prompt_budget import estimate_tokens
from engine.prompt_prefix_cache import combine_prompt_parts, parse_cache_status
from tests.helpers.live_host import host_has_narrator as _host_has_narrator
from tests.helpers.live_host import report as _report
from tests.helpers.live_host import talk_ctx as _talk_ctx

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("RUN_LIVE_LLM") != "1",
        reason="live LLM; set RUN_LIVE_LLM=1",
    ),
    pytest.mark.skipif(not _host_has_narrator(), reason="no narrator key"),
]


def _compile(ctx, line: str) -> tuple[str, str, str]:
    ctx["_narration_output_mode"] = "tagged_prose"
    ctx["system"] = compile_system_prompt("standard", "Jordan Reed", ctx, ctx.get("token_economy") or {})
    build_prompt(ctx, line)
    parts = ctx.get("_narrator_prompt_parts") or {}
    return (
        str(ctx.get("system") or ""),
        str(parts.get("stable") or ""),
        str(parts.get("volatile") or ""),
    )


def _common_prefix(a: str, b: str) -> int:
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


def _snip(text: str, at: int) -> str:
    return text[max(0, at - 48) : at + 48].replace("\n", "\\n")


def _call(label: str, fn) -> dict:
    t0 = time.monotonic()
    content, p_tok, c_tok, status = fn()
    ms = int((time.monotonic() - t0) * 1000)
    text = str(content or "")
    ok = bool(text) and not text.startswith("API Error:")
    cache = parse_cache_status(str(status or ""))
    row = {
        "ok": ok,
        "p": int(p_tok or 0),
        "c": int(c_tok or 0),
        "ms": ms,
        "cache": cache,
        "status": str(status or "")[:240],
        "preview": text.replace("\n", " ")[:100],
        "error": "" if ok else text[:240],
    }
    print(f"  {label}: ok={ok} {row['p']}P/{row['c']}C {ms}ms cache={cache or row['status'] or row['error']}")
    print(f"    {row['preview']}")
    return row


def test_real_narrator_prompt_caches_then_play_loop(monkeypatch):
    load_keys()
    monkeypatch.setattr("engine.dev_cursor_llm.cursor_dev_primary", lambda: False)

    ctx = _talk_ctx()
    system, stable_a, vol_a = _compile(ctx, "See you Thursday?")
    ctx_b = _talk_ctx()
    _system_b, stable_b, vol_b = _compile(ctx_b, "I don't know if I can do Thursday.")

    shared = _common_prefix(stable_a, stable_b)
    print("\n=== REAL NARRATOR PREFIX ===")
    print(f"system_tokens {estimate_tokens(system)}")
    print(f"stable_tokens {estimate_tokens(stable_a)} chars {len(stable_a)}")
    print(f"volatile_tokens {estimate_tokens(vol_a)} chars {len(vol_a)}")
    print(f"stable_equal {stable_a == stable_b}")
    print(f"shared_stable_chars {shared} of {len(stable_a)}")
    if stable_a != stable_b:
        print(f"diverge_a {_snip(stable_a, shared)!r}")
        print(f"diverge_b {_snip(stable_b, shared)!r}")

    from engine.providers import gemini, groq, openai_compat

    def deepseek(volatile: str):
        return lambda: openai_compat.ask(
            "ignored",
            system,
            provider="deepseek",
            model="deepseek-flash",
            max_tokens=32,
            temperature=0.3,
            prompt_stable=stable_a,
            prompt_volatile=volatile,
            enable_prefix_cache=True,
        )

    def gemini_call(volatile: str):
        return lambda: gemini.ask(
            combine_prompt_parts(stable_a, volatile),
            system,
            model="gemini-3.5-flash",
            max_tokens=32,
            temperature=0.3,
            prompt_stable=stable_a,
            prompt_volatile=volatile,
            enable_prefix_cache=True,
        )

    def openrouter_call(volatile: str):
        return lambda: openai_compat.ask(
            "ignored",
            system,
            provider="openrouter",
            model="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
            max_tokens=256,
            temperature=0.3,
            prompt_stable=stable_a,
            prompt_volatile=volatile,
            enable_prefix_cache=True,
        )

    def groq_call(volatile: str):
        return lambda: groq.ask(
            combine_prompt_parts(stable_a, volatile),
            system,
            model="openai/gpt-oss-20b",
            max_tokens=32,
            temperature=0.3,
        )

    probes = [
        ("deepseek-flash", deepseek, 6),
        ("gemini-3.5-flash", gemini_call, 2),
        ("openrouter/nemotron-free", openrouter_call, 1),
        ("groq/gpt-oss-20b", groq_call, 1),
    ]
    results: dict[str, list[dict]] = {}
    for name, factory, pause in probes:
        print(f"\n=== {name} ===")
        try:
            first = _call("call1", factory(vol_a))
        except Exception as exc:
            print(f"  call1 exception {type(exc).__name__}: {exc}")
            results[name] = []
            continue
        time.sleep(pause)
        try:
            second = _call("call2", factory(vol_b if stable_a == stable_b else vol_a[:-1] + "x"))
        except Exception as exc:
            print(f"  call2 exception {type(exc).__name__}: {exc}")
            second = {}
        results[name] = [first, second]

    print("\n=== PLAY LOOP on deepseek-flash (cursor primary off) ===")
    save_task_config(
        "narrator",
        FallbackChain([
            ModelAssignment("deepseek", "deepseek-flash", max_tokens=0, temperature=0.7),
        ]),
    )
    play = _talk_ctx()
    lines = ("See you Thursday?", "I don't know if I can do Thursday.")
    for label, line in zip(("offer", "hedge"), lines):
        result = process_play_turn(line, play)
        assert "error" not in result, result.get("error")
        diag = result.get("diagnostics") or {}
        routes = diag.get("llm_routes") or diag.get("routes") or {}
        cache = diag.get("cache_telemetry") or {}
        tokens = diag.get("token_totals_this_turn") or {}
        print(f"\nroute {json.dumps(routes, default=str)[:500]}")
        print(f"tokens {tokens}")
        print(f"cache_telemetry {cache}")
        _report(label, line, result, play)

    deep = results.get("deepseek-flash") or []
    assert deep and deep[0].get("ok"), deep[0].get("error") if deep else "no deepseek call"
    hit = int((deep[1].get("cache") or {}).get("cache_hit_tokens") or 0) if len(deep) > 1 else 0
    print(f"\nDEEPSEEK_SECOND_CALL_CACHE_HIT_TOKENS {hit}")
    assert hit > 0, "DeepSeek did not cache the real narrator prefix on the second call"
