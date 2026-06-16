"""
Pluggable text embeddings: Ollama, OpenAI, Gemini, or auto (first available).

All callers should use embed_text() / probe_embedder() - never block the turn pipeline.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import httpx

from engine.keys import get_key, get_ollama_base_url, ollama_url

logger = logging.getLogger(__name__)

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
SQLITE_VEC_DIM = 768  # event_vec virtual table dimension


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
    from engine.model_config import load_embedding_config

    global_emb = load_embedding_config()
    world_rag = _rag(config)
    merged: Dict[str, Any] = {
        "embedding_provider": global_emb.embedding_provider,
        "embedding_model": global_emb.embedding_model,
        "embedding_dimensions": global_emb.embedding_dimensions,
    }
    for key in ("embed_timeout_sec", "ollama_url"):
        if key in world_rag and world_rag[key] not in (None, ""):
            merged[key] = world_rag[key]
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


def resolve_embedding_settings(config: Optional[dict] = None) -> EmbeddingSettings:
    rag = _effective_rag(config)
    timeout = float(rag.get("embed_timeout_sec") or DEFAULT_TIMEOUT)
    ollama = str(rag.get("ollama_url") or get_ollama_base_url()).strip().rstrip("/")
    model = str(rag.get("embedding_model") or "").strip()
    dim = int(rag.get("embedding_dimensions") or SQLITE_VEC_DIM)
    explicit = str(rag.get("embedding_provider") or "auto").strip().lower()

    # Ollama-local models must never be sent to cloud embedding APIs.
    if _is_ollama_embed_model(model):
        return EmbeddingSettings("ollama", model or DEFAULT_OLLAMA_MODEL, timeout, ollama, dim)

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

    if explicit == "auto" or not explicit:
        if get_key("OPENAI_API_KEY"):
            use_model = model if _is_openai_embed_model(model) else DEFAULT_OPENAI_MODEL
            return EmbeddingSettings("openai", use_model, timeout, ollama, dim)
        if get_key("GEMINI_API_KEY"):
            return EmbeddingSettings(
                "gemini",
                _normalize_gemini_embed_model(model or DEFAULT_GEMINI_MODEL),
                timeout,
                ollama,
                dim,
            )

    return EmbeddingSettings("ollama", model or DEFAULT_OLLAMA_MODEL, timeout, ollama, dim)


def probe_embedder(config: Optional[dict] = None) -> bool:
    """Fast check whether any configured embedding provider is likely available."""
    settings = resolve_embedding_settings(config)
    if settings.provider == "openai":
        return bool(get_key("OPENAI_API_KEY"))
    if settings.provider == "gemini":
        return bool(get_key("GEMINI_API_KEY"))
    try:
        from engine.memory_embedding import probe_ollama_embed

        return probe_ollama_embed(settings.ollama_url)
    except Exception:
        return False


def _embed_ollama(text: str, settings: EmbeddingSettings) -> Optional[List[float]]:
    from engine.memory_embedding import embed_text

    vec = embed_text(text, settings.model, settings.ollama_url, timeout=settings.timeout)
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


def embed_text(text: str, config: Optional[dict] = None) -> Optional[List[float]]:
    """
    Generate an embedding vector. Returns None on empty input or any failure.
    """
    blob = (text or "").strip()
    if not blob:
        return None
    settings = resolve_embedding_settings(config)
    if settings.provider == "openai":
        return _embed_openai(blob, settings)
    if settings.provider == "gemini":
        return _embed_gemini(blob, settings)
    return _embed_ollama(blob, settings)


def embed_text_with_meta(text: str, config: Optional[dict] = None) -> Tuple[Optional[List[float]], str]:
    """Return (vector, model_key) for storage / diagnostics."""
    settings = resolve_embedding_settings(config)
    if settings.provider == "openai":
        vec = _embed_openai((text or "").strip(), settings)
    elif settings.provider == "gemini":
        vec = _embed_gemini((text or "").strip(), settings)
    else:
        vec = _embed_ollama((text or "").strip(), settings)
    return vec, settings.model_key


def vec_dim_ok(vec: Optional[List[float]], expected: int = SQLITE_VEC_DIM) -> bool:
    return bool(vec) and len(vec) == expected
