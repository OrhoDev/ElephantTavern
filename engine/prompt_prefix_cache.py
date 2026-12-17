"""Provider prefix-cache fingerprints and Gemini CachedContent registry."""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from engine.prompt_budget import estimate_tokens

logger = logging.getLogger(__name__)

# Gemini context caching minimum varies by model; conservative default.
_GEMINI_MIN_CACHE_TOKENS = 2048
_REGISTRY_TTL_S = 3300  # ~55 minutes (under typical provider TTL)


@dataclass
class _GeminiCacheEntry:
    name: str
    fingerprint: str
    created_at: float


_gemini_registry: Dict[Tuple[str, str], _GeminiCacheEntry] = {}


def prompt_library_version() -> str:
    from pathlib import Path

    from engine.context.prompt_system import ENGINE_USER_PROMPT_FORMAT

    lib_path = Path(__file__).resolve().parent.parent / "prompts" / "library.yaml"
    try:
        mtime = int(lib_path.stat().st_mtime)
    except OSError:
        mtime = 0
    from engine.prompt_overrides import overrides_fingerprint

    return f"{ENGINE_USER_PROMPT_FORMAT}:{mtime}:{overrides_fingerprint()}"


def prefix_cache_fingerprint(
    *,
    provider: str,
    model: str,
    system: str,
    stable_prefix: str,
) -> str:
    blob = "|".join(
        [
            str(provider or "").strip().lower(),
            str(model or "").strip().lower(),
            prompt_library_version(),
            str(system or ""),
            str(stable_prefix or ""),
        ]
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def stable_prefix_large_enough(stable_prefix: str, *, min_tokens: int = _GEMINI_MIN_CACHE_TOKENS) -> tuple[bool, int]:
    est = estimate_tokens(stable_prefix)
    return est >= int(min_tokens), est


def should_use_prefix_cache(
    *,
    enabled: bool,
    stable: str,
    volatile: str,
    few_shot: Any = None,
) -> bool:
    if not enabled:
        return False
    if few_shot:
        return False
    if not str(stable or "").strip() or not str(volatile or "").strip():
        return False
    return True


def combine_prompt_parts(stable: str, volatile: str) -> str:
    return f"{stable or ''}{volatile or ''}"


def narrator_prefix_kwargs_for_hop(
    task: str,
    hop_prompt: str,
    *,
    enable_prefix_cache: bool = True,
) -> dict:
    """Re-split hop-capped narrator or analyst prompt for provider prefix caching."""
    name = str(task or "").strip().lower()
    if name not in {"narrator", "analyst"}:
        return {}
    from engine.prompt_budget import split_task_prompt_for_prefix_cache

    stable, volatile, dbg = split_task_prompt_for_prefix_cache(name, hop_prompt)
    out: dict = {"enable_prefix_cache": bool(enable_prefix_cache)}
    if dbg.get("found"):
        out["prompt_stable"] = stable
        out["prompt_volatile"] = volatile
    return out


def merge_analyst_cache_into_diagnostics(
    diagnostics: Optional[Dict[str, Any]],
    analyst_out: Optional[Dict[str, Any]],
) -> None:
    """Copy extractor cache telemetry onto turn diagnostics without clobbering narrator hits."""
    if not isinstance(diagnostics, dict) or not isinstance(analyst_out, dict):
        return
    debug = analyst_out.get("extract_debug")
    cache = debug.get("cache_telemetry") if isinstance(debug, dict) else None
    if not isinstance(cache, dict) or not cache:
        return
    tel = diagnostics.get("cache_telemetry")
    merged = dict(tel) if isinstance(tel, dict) else {}
    for key, value in cache.items():
        dest = key if str(key).startswith("analyst_") else f"analyst_{key}"
        merged[dest] = value
    diagnostics["cache_telemetry"] = merged


def _usage_attr(usage, name: str):
    if isinstance(usage, dict):
        return usage.get(name)
    return getattr(usage, name, None)


def _usage_int(usage, *names: str) -> int | None:
    for name in names:
        raw = _usage_attr(usage, name)
        if raw is None or isinstance(raw, bool):
            continue
        if not isinstance(raw, (int, float, str)):
            continue
        try:
            n = int(raw)
        except (TypeError, ValueError):
            continue
        if n >= 0:
            return n
    return None


def openai_usage_cache_fields(usage) -> dict:
    if not usage:
        return {}
    out: dict = {}
    hit = _usage_int(usage, "prompt_cache_hit_tokens", "cache_hit_tokens")
    miss = _usage_int(usage, "prompt_cache_miss_tokens", "cache_miss_tokens")
    details = _usage_attr(usage, "prompt_tokens_details")
    cached = None
    if details is not None:
        cached = _usage_attr(details, "cached_tokens")
        try:
            cached = int(cached) if cached is not None else None
        except (TypeError, ValueError):
            cached = None
    if hit is None and cached is not None and cached > 0:
        hit = cached
    if hit is not None and hit > 0:
        out["cache_read_tokens"] = hit
        out["cache_hit_tokens"] = hit
    if miss is not None:
        out["cache_miss_tokens"] = miss
    return out


def status_with_length_finish(status: str, finish_reason: str | None) -> str:
    """Keep cache telemetry and record when the provider stopped on the token cap."""
    import json

    reason = str(finish_reason or "").strip().lower()
    if "." in reason:
        reason = reason.rsplit(".", 1)[-1]
    if reason in {"max_tokens", "length"}:
        reason = "length"
    else:
        return str(status or "")
    raw = str(status or "").strip()
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
        except Exception:
            data = None
        if isinstance(data, dict):
            data["finish_reason"] = "length"
            return json.dumps(data)
    return "length"


def openai_cache_status_json(usage) -> str:
    import json

    payload = openai_usage_cache_fields(usage)
    if not payload:
        return ""
    return json.dumps(payload)


def parse_cache_status(status: str) -> dict:
    if not status or not str(status).strip().startswith("{"):
        return {}
    try:
        import json

        data = json.loads(status)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def merge_cache_telemetry(*status_strings: str) -> dict:
    out: dict = {}
    for st in status_strings:
        data = parse_cache_status(st)
        if not data:
            continue
        for key in (
            "cache_creation_tokens",
            "cache_read_tokens",
            "cache_hit_tokens",
            "cache_miss_tokens",
            "cached_content_tokens",
            "cache_hit",
            "prefix_cache_skipped",
        ):
            if key in data and data[key] is not None:
                out[key] = data[key]
    return out


def gemini_cached_content_name(
    client,
    *,
    model_id: str,
    system: str,
    stable_prefix: str,
    fingerprint: str,
) -> tuple[Optional[str], dict]:
    """
    Return CachedContent resource name for (model, stable prefix), creating if needed.
    """
    debug: dict = {"path": "gemini_cached_content", "fingerprint": fingerprint[:16]}
    ok, est = stable_prefix_large_enough(stable_prefix)
    debug["stable_estimated_tokens"] = est
    if not ok:
        debug["prefix_cache_skipped"] = "below_min_tokens"
        return None, debug

    key = (str(model_id or "").strip(), fingerprint)
    now = time.monotonic()
    entry = _gemini_registry.get(key)
    if entry and (now - entry.created_at) < _REGISTRY_TTL_S:
        debug["cache_hit"] = True
        debug["cached_content"] = entry.name
        return entry.name, debug

    try:
        from google.genai import types

        config = types.CreateCachedContentConfig(
            display_name=f"et-narrator-{fingerprint[:12]}",
            system_instruction=str(system or "") or None,
            contents=[
                types.Content(
                    role="user",
                    parts=[types.Part(text=str(stable_prefix))],
                )
            ],
            ttl=f"{_REGISTRY_TTL_S}s",
        )
        cache = client.caches.create(model=model_id, config=config)
        name = str(getattr(cache, "name", "") or "").strip()
        if not name:
            debug["prefix_cache_skipped"] = "create_empty_name"
            return None, debug
        _gemini_registry[key] = _GeminiCacheEntry(name=name, fingerprint=fingerprint, created_at=now)
        debug["cache_hit"] = False
        debug["cached_content"] = name
        return name, debug
    except Exception as ex:
        logger.debug("[prefix_cache] Gemini create failed: %s", ex)
        debug["prefix_cache_skipped"] = str(ex)[:120]
        return None, debug


def gemini_usage_cache_fields(usage) -> dict:
    if not usage:
        return {}
    out: dict = {}
    for attr, key in (
        ("cached_content_token_count", "cached_content_tokens"),
        ("cache_tokens_details", "cache_tokens_details"),
    ):
        val = getattr(usage, attr, None)
        if val is not None:
            out[key] = val
    return out


def clear_gemini_registry_for_tests() -> None:
    _gemini_registry.clear()
