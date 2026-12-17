"""Live DeepSeek Play spend: six social beats, write token/cache/USD metrics.

RUN_LIVE_LLM=1. Isolated memory DB only. Pins narrator and analyst to
deepseek-flash so host Story/Fast chains are not rewritten.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from engine.chat import process_play_turn
from engine.keys import get_key, load_keys
from engine.model_config import FallbackChain, ModelAssignment, save_task_config
from engine.prompt_budget import estimate_tokens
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

# Official deepseek-flash rates, USD per 1M tokens.
# https://api-docs.deepseek.com/quick_start/pricing  (checked 2026-11-01)
# Peak: Mon–Fri 01:00–04:00 and 06:00–10:00 UTC, not Chinese public holidays.
_RATES = {
    "off_peak": {"hit": 0.003, "miss": 0.15, "output": 0.60},
    "peak": {"hit": 0.006, "miss": 0.30, "output": 1.20},
}

_BEATS = (
    ("offer", "See you Thursday?"),
    ("hedge", "I don't know if I can do Thursday."),
    ("commit", "Fine. Thursday. Don't be late."),
    ("coffee", "Want coffee after practice?"),
    ("usual", "I'll bring the usual."),
    ("secret", "Don't tell Mira."),
)

_METRICS_PATH = Path(__file__).resolve().parent.parent / "docs" / "qa" / "deepseek_live_spend.json"


def _deepseek_only() -> FallbackChain:
    return FallbackChain([
        ModelAssignment("deepseek", "deepseek-flash", max_tokens=0, temperature=0.7),
    ])


def _is_peak(now: datetime) -> bool:
    if now.weekday() >= 5:
        return False
    minutes = now.hour * 60 + now.minute
    return (60 <= minutes < 240) or (360 <= minutes < 600)


def _usd(hit: int, miss: int, out: int, rates: dict) -> float:
    return (hit * rates["hit"] + miss * rates["miss"] + out * rates["output"]) / 1_000_000.0


def _route_row(diag: dict) -> dict:
    routes = diag.get("llm_routes") or []
    narrator = next((r for r in routes if str(r.get("stage") or "") == "narrator"), None)
    if narrator is None and routes:
        narrator = routes[0]
    return narrator or {}


def _cache_pair(cache: dict, prompt: int) -> tuple[int, int]:
    hit = int(cache.get("cache_hit_tokens") or cache.get("cache_read_tokens") or 0)
    miss = cache.get("cache_miss_tokens")
    if miss is None:
        miss = max(0, int(prompt) - hit)
    return hit, int(miss)


def test_live_deepseek_six_beat_spend(monkeypatch):
    load_keys()
    if not get_key("DEEPSEEK_API_KEY"):
        pytest.skip("DEEPSEEK_API_KEY missing")
    monkeypatch.setattr("engine.dev_cursor_llm.cursor_dev_primary", lambda: False)
    save_task_config("narrator", _deepseek_only())
    save_task_config("analyst", _deepseek_only())

    ctx = _talk_ctx()
    started = datetime.now(timezone.utc)
    peak = _is_peak(started)
    window = "peak" if peak else "off_peak"
    rows: list[dict] = []

    for label, line in _BEATS:
        t0 = datetime.now(timezone.utc)
        result = process_play_turn(line, ctx)
        ms = int((datetime.now(timezone.utc) - t0).total_seconds() * 1000)
        assert "error" not in result, result.get("error")
        diag = result.get("diagnostics") or {}
        tokens = diag.get("token_totals_this_turn") or {}
        prompt = int(tokens.get("prompt") or 0)
        completion = int(tokens.get("completion") or 0)
        cache = dict(diag.get("cache_telemetry") or {})
        hit, miss = _cache_pair(cache, prompt)
        parts = ctx.get("_narrator_prompt_parts") or {}
        route = _route_row(diag)
        skip = diag.get("analyst_skip") or {}
        usd_now = _usd(hit, miss, completion, _RATES[window])
        usd_off = _usd(hit, miss, completion, _RATES["off_peak"])
        usd_peak = _usd(hit, miss, completion, _RATES["peak"])
        row = {
            "label": label,
            "line": line,
            "ms": ms,
            "provider": str(route.get("provider") or ""),
            "model": str(route.get("model") or ""),
            "fallback_used": bool(route.get("fallback_used")),
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "cache_hit_tokens": hit,
            "cache_miss_tokens": miss,
            "hit_share": round(hit / prompt, 4) if prompt else 0.0,
            "stable_tokens": estimate_tokens(str(parts.get("stable") or "")),
            "volatile_tokens": estimate_tokens(str(parts.get("volatile") or "")),
            "analyst_skip": str(skip.get("reason") or skip.get("code") or ""),
            "usd_this_window": round(usd_now, 8),
            "usd_off_peak": round(usd_off, 8),
            "usd_peak": round(usd_peak, 8),
            "narration_preview": str(
                result.get("narration_text") or result.get("narration") or ""
            ).replace("\n", " ")[:160],
        }
        rows.append(row)
        print(
            f"  {label}: {row['provider']}/{row['model']} "
            f"{prompt}P/{completion}C hit={hit} miss={miss} "
            f"{ms}ms ${usd_now:.6f} ({window})"
        )
        _report(label, line, result, ctx)
        assert row["provider"] == "deepseek", row

    hit_sum = sum(r["cache_hit_tokens"] for r in rows)
    miss_sum = sum(r["cache_miss_tokens"] for r in rows)
    out_sum = sum(r["completion_tokens"] for r in rows)
    prompt_sum = sum(r["prompt_tokens"] for r in rows)
    usd_now = _usd(hit_sum, miss_sum, out_sum, _RATES[window])
    usd_off = _usd(hit_sum, miss_sum, out_sum, _RATES["off_peak"])
    usd_peak = _usd(hit_sum, miss_sum, out_sum, _RATES["peak"])
    per_turn = usd_now / len(rows) if rows else 0.0
    payload = {
        "recorded_at_utc": started.isoformat(),
        "source": "tests/test_live_deepseek_spend.py",
        "pricing_source": "https://api-docs.deepseek.com/quick_start/pricing",
        "pricing_checked": "2026-11-01",
        "model": "deepseek-flash",
        "fixture": "Talk / Jordan Reed / Ren Carver / Apartment / social / memory off",
        "beats": len(rows),
        "window": window,
        "weekday_utc": started.strftime("%A"),
        "rates_usd_per_1m": _RATES,
        "totals": {
            "prompt_tokens": prompt_sum,
            "completion_tokens": out_sum,
            "cache_hit_tokens": hit_sum,
            "cache_miss_tokens": miss_sum,
            "hit_share": round(hit_sum / prompt_sum, 4) if prompt_sum else 0.0,
            "wall_ms": sum(r["ms"] for r in rows),
            "usd_this_window": round(usd_now, 8),
            "usd_off_peak": round(usd_off, 8),
            "usd_peak": round(usd_peak, 8),
            "usd_per_turn_this_window": round(per_turn, 8),
            "turns_per_dollar_this_window": int(1.0 / per_turn) if per_turn else None,
            "turns_in_two_dollars_this_window": int(2.0 / per_turn) if per_turn else None,
        },
        "turns": rows,
        "notes": [
            "Host Story chain was not rewritten; isolated memory DB only.",
            "Analyst pinned to deepseek-flash; social beats usually skip it.",
            "Cache hit/miss from diagnostics.cache_telemetry (DeepSeek usage fields).",
            "If miss tokens were absent, miss = prompt - hit.",
        ],
    }
    _METRICS_PATH.parent.mkdir(parents=True, exist_ok=True)
    _METRICS_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"\nWROTE {_METRICS_PATH}")
    print(json.dumps(payload["totals"], indent=2))
    assert all(r["provider"] == "deepseek" for r in rows)
    assert prompt_sum > 0
    assert out_sum > 0
