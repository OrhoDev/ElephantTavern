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
    return f"{ENGINE_USER_PROMPT_FORMAT}:{mtime}"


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
    """Re-split hop-capped narrator prompt for provider prefix caching."""
    name = str(task or "").strip().lower()
    if name != "narrator":
        return {}
    from engine.prompt_budget import split_narrator_prompt_at_turn_frame

    stable, volatile, dbg = split_narrator_prompt_at_turn_frame(hop_prompt)
    out: dict = {"enable_prefix_cache": bool(enable_prefix_cache)}
    if dbg.get("found"):
        out["prompt_stable"] = stable
        out["prompt_volatile"] = volatile
    return out


def openai_usage_cache_fields(usage) -> dict:
    if not usage:
        return {}
    details = getattr(usage, "prompt_tokens_details", None)
    if not details:
        return {}
    cached = getattr(details, "cached_tokens", None)
    if cached is None:
        return {}
    try:
        n = int(cached)
    except (TypeError, ValueError):
        return {}
    if n <= 0:
        return {}
    return {"cache_read_tokens": n}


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
