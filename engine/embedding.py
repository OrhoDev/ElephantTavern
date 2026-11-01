"""
Pluggable text embeddings: bundled ONNX, Ollama, OpenAI, Gemini, or auto.

All callers should use embed_text() / probe_embedder() - never block the turn pipeline.
Auto tries the in-app Nomic model first when its file is present, then Ollama,
then OpenAI, then Gemini.
"""

from __future__ import annotations

import json
import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Optional, Tuple

import httpx
import requests

from engine.embedding_bundled import BUNDLED_MODEL_ID, bundled_model_ready, embed_bundled
from engine.keys import get_key, get_ollama_base_url, ollama_url

logger = logging.getLogger(__name__)


def _ollama_http_embed(text: str, model: str, url: str, timeout: float = 8.0) -> List[float]:
    """Low-level Ollama embedding HTTP (used by Lane B / auto-fallback)."""
    text = (text or "").strip()
    if not text:
        return []
    payload = {"model": model, "prompt": text}
    try:
        r = requests.post(f"{url.rstrip('/')}/api/embeddings", json=payload, timeout=timeout)
        if r.ok:
            data = r.json()
            emb = data.get("embedding")
            if isinstance(emb, list):
                return emb
    except Exception:
        pass
    try:
        r = requests.post(
            f"{url.rstrip('/')}/api/embed",
            json={"model": model, "input": text},
            timeout=timeout,
        )
        if r.ok:
            data = r.json()
            arr = data.get("embeddings")
            if isinstance(arr, list) and arr and isinstance(arr[0], list):
                return arr[0]
    except Exception:
        pass
    return []


def cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0 or nb <= 0:
        return 0.0
    return dot / (na ** 0.5 * (nb ** 0.5))


def probe_ollama_embed(url: str, timeout: float = 0.6) -> bool:
    try:
        r = requests.get(f"{url.rstrip('/')}/api/tags", timeout=timeout)
        return bool(r.ok)
    except Exception:
        return False


def embedding_json(vec: List[float]) -> Optional[str]:
    if not vec:
        return None
    return json.dumps(vec)

DEFAULT_OLLAMA_MODEL = "nomic-embed-text"
DEFAULT_OPENAI_MODEL = "text-embedding-3-small"
DEFAULT_GEMINI_MODEL = "gemini-embedding-001"
_LEGACY_GEMINI_EMBED_MODELS = frozenset({
    "text-embedding-004",
    "embedding-001",
    "models/text-embedding-004",
    "models/embedding-001",
})
OLLAMA_EMBED_MODELS = frozenset({
    "nomic-embed-text",
    "mxbai-embed-large",
    "all-minilm",
    "snowflake-arctic-embed",
})
OPENAI_EMBED_MODEL_PREFIXES = ("text-embedding-", "text-embedding-ada-")
GEMINI_EMBED_MODEL_PREFIXES = ("gemini-embedding", "embedding-")
DEFAULT_TIMEOUT = 5.0
PROBE_TEXT = "embedding availability check"
SQLITE_VEC_DIM = 768  # event_vec virtual table dimension

_ollama_probe_ok = False
_ollama_probe_until = 0.0
_embed_probe_ok = False
_embed_probe_until = 0.0
_embed_probe_cache_key = ""


def _cached_ollama_reachable(url: str) -> bool:
    """Cheap /api/tags probe; cached so auto-fallback does not hit Ollama every embed."""
    global _ollama_probe_ok, _ollama_probe_until
    now = time.monotonic()
    if now < _ollama_probe_until:
        return _ollama_probe_ok
    try:
        _ollama_probe_ok = bool(probe_ollama_embed(url, timeout=0.4))
    except Exception:
        _ollama_probe_ok = False
    _ollama_probe_until = now + (20.0 if _ollama_probe_ok else 5.0)
    return _ollama_probe_ok


@dataclass(frozen=True)
class EmbeddingSettings:
    provider: str
    model: str
    timeout: float
    ollama_url: str
    dimensions: int

    @property
    def model_key(self) -> str:
        return f"{self.provider}:{self.model}"


def _rag(config: Optional[dict]) -> dict:
    cfg = config or {}
    raw = cfg.get("rag")
    return raw if isinstance(raw, dict) else {}


def _effective_rag(config: Optional[dict]) -> dict:
    """Merge global Settings embedding defaults with per-world config.json rag overrides."""
    from engine.model_config import (
        LOCAL_EMBED_MODEL,
        ROUTING_MODE_LOCAL,
        effective_embedding_config,
        load_routing_mode,
    )

    global_emb = effective_embedding_config()
    world_rag = _rag(config)
    merged: Dict[str, Any] = {
        "embedding_provider": global_emb.embedding_provider,
        "embedding_model": global_emb.embedding_model,
        "embedding_dimensions": global_emb.embedding_dimensions,
    }
    for key in ("embed_timeout_sec", "ollama_url"):
        if key in world_rag and world_rag[key] not in (None, ""):
            merged[key] = world_rag[key]
    if load_routing_mode() == ROUTING_MODE_LOCAL:
        if bundled_model_ready():
            merged["embedding_provider"] = "bundled"
            merged["embedding_model"] = BUNDLED_MODEL_ID
        else:
            merged["embedding_provider"] = "ollama"
            merged["embedding_model"] = LOCAL_EMBED_MODEL
        return merged
    if str(world_rag.get("embedding_provider") or "").strip():
        merged["embedding_provider"] = world_rag["embedding_provider"]
    if str(world_rag.get("embedding_model") or "").strip():
        merged["embedding_model"] = world_rag["embedding_model"]
    if world_rag.get("embedding_dimensions") not in (None, ""):
        merged["embedding_dimensions"] = world_rag["embedding_dimensions"]
    return merged


def _normalize_gemini_embed_model(model: str) -> str:
    raw = str(model or "").strip()
    if not raw:
        return DEFAULT_GEMINI_MODEL
    bare = raw.split("/", 1)[-1] if raw.startswith("models/") else raw
    if bare in _LEGACY_GEMINI_EMBED_MODELS or raw in _LEGACY_GEMINI_EMBED_MODELS:
        return DEFAULT_GEMINI_MODEL
    if _is_ollama_embed_model(bare):
        return DEFAULT_GEMINI_MODEL
    if bare.lower().startswith(GEMINI_EMBED_MODEL_PREFIXES):
        return bare
    # Unknown model id with Gemini provider — use a known-good default.
    if not any(bare.lower().startswith(p) for p in OPENAI_EMBED_MODEL_PREFIXES):
        return DEFAULT_GEMINI_MODEL
    return bare


def _is_ollama_embed_model(model: str) -> bool:
    bare = str(model or "").strip()
    if not bare:
        return False
    low = bare.lower()
    if low in OLLAMA_EMBED_MODELS:
        return True
    # Ollama tags like llama3.1:8b are not embedding models; exclude OpenAI/Gemini ids.
    if any(low.startswith(p) for p in OPENAI_EMBED_MODEL_PREFIXES):
        return False
    if any(low.startswith(p) for p in GEMINI_EMBED_MODEL_PREFIXES):
        return False
    if low in _LEGACY_GEMINI_EMBED_MODELS:
        return False
    return ":" in bare


def _is_openai_embed_model(model: str) -> bool:
    low = str(model or "").strip().lower()
    return bool(low) and any(low.startswith(p) for p in OPENAI_EMBED_MODEL_PREFIXES)


def _settings_for_provider(provider: str, rag: dict) -> Optional[EmbeddingSettings]:
    """Build settings for one provider; None when that provider is not configured."""
    timeout = float(rag.get("embed_timeout_sec") or DEFAULT_TIMEOUT)
    ollama = str(rag.get("ollama_url") or get_ollama_base_url()).strip().rstrip("/")
    model = str(rag.get("embedding_model") or "").strip()
    dim = int(rag.get("embedding_dimensions") or SQLITE_VEC_DIM)
    p = str(provider or "").strip().lower()

    if p == "openai" and get_key("OPENAI_API_KEY"):
        use_model = model if _is_openai_embed_model(model) else DEFAULT_OPENAI_MODEL
        return EmbeddingSettings("openai", use_model, timeout, ollama, dim)
    if p == "gemini" and get_key("GEMINI_API_KEY"):
        return EmbeddingSettings(
            "gemini",
            _normalize_gemini_embed_model(model or DEFAULT_GEMINI_MODEL),
            timeout,
            ollama,
            dim,
        )
    if p == "ollama":
        use_model = model if model and _is_ollama_embed_model(model) else DEFAULT_OLLAMA_MODEL
        return EmbeddingSettings("ollama", use_model, timeout, ollama, dim)
    if p == "bundled":
        return EmbeddingSettings("bundled", BUNDLED_MODEL_ID, timeout, ollama, SQLITE_VEC_DIM)
    return None


def _auto_provider_order(ollama_url: str) -> list[str]:
    """Preferred auto order: bundled ONNX, then Ollama when up, then cloud, then Ollama retry."""
    order: list[str] = []
    if bundled_model_ready():
        order.append("bundled")
    if _cached_ollama_reachable(ollama_url):
        order.append("ollama")
    if get_key("OPENAI_API_KEY"):
        order.append("openai")
    if get_key("GEMINI_API_KEY"):
        order.append("gemini")
    if "ollama" not in order:
        order.append("ollama")
    return order


def _dedupe_embedding_settings(chain: list[EmbeddingSettings]) -> list[EmbeddingSettings]:
    seen: set[str] = set()
    out: list[EmbeddingSettings] = []
    for settings in chain:
        key = settings.model_key
        if key in seen:
            continue
        seen.add(key)
        out.append(settings)
    return out


def embedding_attempt_chain(config: Optional[dict] = None) -> list[EmbeddingSettings]:
    """
    Ordered providers to try for one embed call.

    ``resolve_embedding_settings`` picks the primary; this list adds runtime fallbacks
    when the primary returns no vector (429, timeout, Ollama down mid-session, etc.).
    """
    rag = _effective_rag(config)
    explicit = str(rag.get("embedding_provider") or "auto").strip().lower()
    primary = _resolve_primary_embedding_settings(config)
    fallbacks: list[EmbeddingSettings] = []
    for provider in _auto_provider_order(primary.ollama_url):
        settings = _settings_for_provider(provider, rag)
        if settings is not None:
            fallbacks.append(settings)
    if explicit == "auto":
        return _dedupe_embedding_settings(fallbacks)
    chain = [primary]
    for settings in fallbacks:
        if settings.provider != primary.provider:
            chain.append(settings)
    return _dedupe_embedding_settings(chain)


def _resolve_primary_embedding_settings(config: Optional[dict] = None) -> EmbeddingSettings:
    """Pick the configured primary provider (no runtime fallback)."""
    rag = _effective_rag(config)
    timeout = float(rag.get("embed_timeout_sec") or DEFAULT_TIMEOUT)
    ollama = str(rag.get("ollama_url") or get_ollama_base_url()).strip().rstrip("/")
    model = str(rag.get("embedding_model") or "").strip()
    dim = int(rag.get("embedding_dimensions") or SQLITE_VEC_DIM)
    explicit = str(rag.get("embedding_provider") or "auto").strip().lower()

    if explicit == "openai" and get_key("OPENAI_API_KEY"):
        use_model = model if _is_openai_embed_model(model) else DEFAULT_OPENAI_MODEL
        return EmbeddingSettings("openai", use_model, timeout, ollama, dim)
    if explicit == "gemini" and get_key("GEMINI_API_KEY"):
        return EmbeddingSettings(
            "gemini",
            _normalize_gemini_embed_model(model or DEFAULT_GEMINI_MODEL),
            timeout,
            ollama,
            dim,
        )
    if explicit == "ollama":
        return EmbeddingSettings("ollama", model or DEFAULT_OLLAMA_MODEL, timeout, ollama, dim)
    if explicit == "bundled":
        return EmbeddingSettings("bundled", BUNDLED_MODEL_ID, timeout, ollama, SQLITE_VEC_DIM)

    if explicit == "auto" or not explicit:
        for provider in _auto_provider_order(ollama):
            settings = _settings_for_provider(provider, rag)
            if settings is not None:
                return settings

    return EmbeddingSettings("ollama", model or DEFAULT_OLLAMA_MODEL, timeout, ollama, dim)


def resolve_embedding_settings(config: Optional[dict] = None) -> EmbeddingSettings:
    """Primary embedding provider for this config (first entry in the attempt chain)."""
    chain = embedding_attempt_chain(config)
    if chain:
        return chain[0]
    return _resolve_primary_embedding_settings(config)


def _probe_cache_key(config: Optional[dict]) -> str:
    chain = embedding_attempt_chain(config)
    if not chain:
        return "empty"
    dim = chain[0].dimensions
    return f"{dim}|" + "|".join(s.model_key for s in chain)


def reset_embed_probe_cache() -> None:
    """Test helper: clear cached probe_embedder result."""
    global _embed_probe_ok, _embed_probe_until, _embed_probe_cache_key
    _embed_probe_ok = False
    _embed_probe_until = 0.0
    _embed_probe_cache_key = ""


def probe_embedder(config: Optional[dict] = None) -> bool:
    """
    Live check: run a tiny embed through the fallback chain.

    Cached briefly so referenced-entity and settings probes do not hammer APIs.
    A configured API key alone is not enough — 429/timeouts return False.
    """
    global _embed_probe_ok, _embed_probe_until, _embed_probe_cache_key
    cache_key = _probe_cache_key(config)
    now = time.monotonic()
    if now < _embed_probe_until and cache_key == _embed_probe_cache_key:
        return _embed_probe_ok

    chain = embedding_attempt_chain(config)
    if not chain:
        _embed_probe_ok = False
        _embed_probe_until = now + 5.0
        _embed_probe_cache_key = cache_key
        return False

    expected_dim = chain[0].dimensions
    vec, _model_key = embed_text_with_meta(PROBE_TEXT, config)
    ok = vec_dim_ok(vec, expected_dim)
    _embed_probe_ok = ok
    _embed_probe_until = now + (20.0 if ok else 5.0)
    _embed_probe_cache_key = cache_key
    if not ok:
        logger.info("Embedding probe failed for chain %s", cache_key)
    return ok


def _embed_with_settings(
    text: str,
    settings: EmbeddingSettings,
    *,
    purpose: str = "query",
) -> Optional[List[float]]:
    if settings.provider == "bundled":
        vec = embed_bundled(text, purpose=purpose)
        return vec if vec_dim_ok(vec, settings.dimensions) else None
    if settings.provider == "openai":
        return _embed_openai(text, settings)
    if settings.provider == "gemini":
        return _embed_gemini(text, settings)
    vec = _embed_ollama(text, settings)
    if vec is None and settings.provider == "ollama":
        global _ollama_probe_ok, _ollama_probe_until
        _ollama_probe_ok = False
        _ollama_probe_until = 0.0
    return vec


def _embed_ollama(text: str, settings: EmbeddingSettings) -> Optional[List[float]]:
    vec = _ollama_http_embed(text, settings.model, settings.ollama_url, timeout=settings.timeout)
    return vec if vec else None


def _embed_openai(text: str, settings: EmbeddingSettings) -> Optional[List[float]]:
    api_key = get_key("OPENAI_API_KEY")
    if not api_key:
        return None
    payload: Dict[str, Any] = {
        "model": settings.model,
        "input": text,
    }
    if settings.dimensions > 0:
        payload["dimensions"] = settings.dimensions
    try:
        resp = httpx.post(
            "https://api.openai.com/v1/embeddings",
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
            timeout=settings.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        rows = data.get("data") or []
        if not rows:
            return None
        emb = rows[0].get("embedding")
        return emb if isinstance(emb, list) and emb else None
    except Exception as ex:
        logger.warning("OpenAI embedding failed: %s", ex)
        return None


def _embed_gemini(text: str, settings: EmbeddingSettings) -> Optional[List[float]]:
    api_key = get_key("GEMINI_API_KEY")
    if not api_key:
        return None
    model_name = _normalize_gemini_embed_model(settings.model)
    model = model_name if model_name.startswith("models/") else f"models/{model_name}"
    url = f"https://generativelanguage.googleapis.com/v1beta/{model}:embedContent"
    body: Dict[str, Any] = {
        "model": model,
        "content": {"parts": [{"text": text}]},
    }
    if settings.dimensions > 0:
        body["outputDimensionality"] = settings.dimensions
    try:
        resp = httpx.post(
            url,
            params={"key": api_key},
            json=body,
            timeout=settings.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        emb = (data.get("embedding") or {}).get("values")
        return emb if isinstance(emb, list) and emb else None
    except Exception as ex:
        logger.warning("Gemini embedding failed: %s", ex)
        return None


def cached_embedding(text: str, config: Optional[dict] = None) -> Optional[List[float]]:
    """Return a query vector already stored for this prompt build, or None.

    Does not call the embedder. Narration retrieval uses this so a cold query
    cannot block the first token.
    """
    blob = (text or "").strip()
    if not blob:
        return None
    settings = resolve_embedding_settings(config)
    cache = _scoped_embed_cache.get()
    if cache is None:
        return None
    hit = cache.get((settings.model_key, "query", blob))
    if not hit:
        return None
    vec, _key = hit
    return list(vec)


def embed_text(
    text: str,
    config: Optional[dict] = None,
    *,
    purpose: str = "query",
) -> Optional[List[float]]:
    """
    Generate an embedding vector. Returns None on empty input or any failure.

    ``purpose`` is ``query`` for a lookup and ``document`` for a stored turn.
    Only the bundled Nomic model uses that split (search_query / search_document).
    """
    vec, _key = embed_text_with_meta(text, config, purpose=purpose)
    return vec


_scoped_embed_cache: ContextVar[Optional[Dict[Tuple[str, str, str], Tuple[List[float], str]]]] = ContextVar(
    "scoped_embed_cache", default=None
)


@contextmanager
def scoped_embedding_cache() -> Iterator[None]:
    """Reuse identical query embeddings within one prompt build (e.g. per-NPC intent recall)."""
    token = _scoped_embed_cache.set({})
    try:
        yield
    finally:
        _scoped_embed_cache.reset(token)


def embed_text_with_meta(
    text: str,
    config: Optional[dict] = None,
    *,
    purpose: str = "query",
) -> Tuple[Optional[List[float]], str]:
    """Return (vector, model_key) for storage / diagnostics."""
    blob = (text or "").strip()
    role = "document" if purpose == "document" else "query"
    settings = resolve_embedding_settings(config)
    if not blob:
        return None, settings.model_key
    cache = _scoped_embed_cache.get()
    cache_key = (settings.model_key, role, blob)
    if cache is not None and cache_key in cache:
        vec, key = cache[cache_key]
        return list(vec), key
    last_key = settings.model_key
    for attempt in embedding_attempt_chain(config):
        last_key = attempt.model_key
        vec = _embed_with_settings(blob, attempt, purpose=role)
        if vec:
            if attempt.model_key != settings.model_key:
                logger.info(
                    "Embedding fallback: %s failed; used %s",
                    settings.model_key,
                    attempt.model_key,
                )
            if cache is not None:
                cache[cache_key] = (list(vec), attempt.model_key)
            return vec, attempt.model_key
    return None, last_key


def vec_dim_ok(vec: Optional[List[float]], expected: int = SQLITE_VEC_DIM) -> bool:
    return bool(vec) and len(vec) == expected
