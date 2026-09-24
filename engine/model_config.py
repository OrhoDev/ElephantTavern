"""
Model routing configuration - single source of truth for which provider/model
handles each pipeline task.  DB rows override defaults; missing tasks fall through
to DEFAULT_ROUTING.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, asdict, field
from typing import Literal, Optional

logger = logging.getLogger(__name__)

from engine.openai_compat_config import (
    FAST_MODELS,
    FREE_TIER_DEFAULT_MODELS,
    FREE_TIER_FAST_MODELS,
    FREE_TIER_PROVIDER_PRIORITY,
    OPENAI_COMPAT_PROVIDERS,
    READY_PROVIDER_PRIORITY,
    STORY_MODELS,
)

Provider = Literal[
    "anthropic",
    "openai",
    "groq",
    "gemini",
    "ollama",
    "cerebras",
    "sambanova",
    "openrouter",
    "mistral",
    "github_models",
    "cohere",
]

TASKS = Literal[
    "classifier",   # binary state-relevance check
    "analyst",      # structured fact extraction
    "referee",      # rule and validity checking
    "intent",       # NPC decision making (JSON)
    "narrator",     # main creative narration
    "architect",    # seed-to-character/world extraction
    "summarizer",   # chronicle and memo generation
    "embedder",     # vector embeddings (Ollama / OpenAI / Gemini via engine.embedding)
]


@dataclass
class ModelAssignment:
    provider: Provider
    model: str          # exact model string for the provider's API
    max_tokens: int     # hard cap for this task
    temperature: float  # appropriate for task type


@dataclass
class FallbackChain:
    """
    Ordered list of model assignments for a task.
    First entry is primary; if it fails or is unconfigured the system tries the next.
    """
    assignments: list[ModelAssignment]

    def primary(self) -> ModelAssignment:
        return self.assignments[0]

    def fallback(self) -> Optional[ModelAssignment]:
        return self.assignments[1] if len(self.assignments) > 1 else None


# Default routing - users override via the settings UI (stored in engine.db)

# Retired provider model IDs → current replacements (applied on load + defaults).
RETIRED_CHAT_MODELS: dict[tuple[str, str], str] = {
    # Groq Llama storytelling models are gone; gpt-oss-120b was a poor creative stand-in.
    # Utility Groq slots fall back to the smaller oss model (not used as narrator default).
    ("groq", "llama-3.3-70b-versatile"): "openai/gpt-oss-20b",
    ("groq", "openai/gpt-oss-120b"): "openai/gpt-oss-20b",
    ("groq", "qwen/qwen3.6-27b"): "openai/gpt-oss-20b",
    ("groq", "llama-3.1-8b-instant"): "openai/gpt-oss-20b",
    ("gemini", "gemini-2.0-flash"): "gemini-3.5-flash",
    ("gemini", "gemini-2.0-flash-001"): "gemini-3.5-flash",
    ("gemini", "gemini-2.0-flash-lite"): "gemini-3.5-flash-lite",
    ("gemini", "gemini-2.0-flash-lite-001"): "gemini-3.5-flash-lite",
    # 3.6 needs a newer SDK + no thinking_budget; keep analyst on proven 3.5 Flash.
    ("gemini", "gemini-3.6-flash"): "gemini-3.5-flash",
}


def normalize_chat_model_id(provider: str, model: str) -> str:
    """Map retired chat model IDs to current provider replacements."""
    p = str(provider or "").strip().lower()
    m = str(model or "").strip()
    if not m:
        return m
    return RETIRED_CHAT_MODELS.get((p, m), m)


# Groq no longer hosts a strong storytelling model for free/dev; these IDs were
# used as creative stand-ins and should not remain on the narrator chain.
_GROQ_UTILITY_MODELS = frozenset({
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.6-27b",
})


def _chain_uses_groq_utility_creative(chain: FallbackChain) -> bool:
    return any(
        str(a.provider or "").strip().lower() == "groq"
        and str(a.model or "").strip() in _GROQ_UTILITY_MODELS
        for a in (chain.assignments or [])
    )


DEFAULT_ROUTING: dict[str, FallbackChain] = {
    "classifier": FallbackChain([
        ModelAssignment("ollama", "llama3.2:3b", max_tokens=256, temperature=0.0),
        ModelAssignment("groq", "openai/gpt-oss-20b", max_tokens=256, temperature=0.0),
        ModelAssignment("anthropic", "claude-haiku-4-5-20251001", max_tokens=256, temperature=0.0),
    ]),

    "analyst": FallbackChain([
        ModelAssignment("gemini", "gemini-3.5-flash", max_tokens=800, temperature=0.1),
        ModelAssignment("groq", "openai/gpt-oss-20b", max_tokens=800, temperature=0.1),
        ModelAssignment("ollama", "llama3.1:8b", max_tokens=800, temperature=0.1),
        ModelAssignment("anthropic", "claude-haiku-4-5-20251001", max_tokens=800, temperature=0.1),
    ]),

    "referee": FallbackChain([
        ModelAssignment("ollama", "llama3.2:3b", max_tokens=384, temperature=0.0),
        ModelAssignment("groq", "openai/gpt-oss-20b", max_tokens=384, temperature=0.0),
        ModelAssignment("anthropic", "claude-haiku-4-5-20251001", max_tokens=384, temperature=0.0),
    ]),

    "intent": FallbackChain([
        ModelAssignment("ollama", "llama3.1:8b", max_tokens=300, temperature=0.2),
        ModelAssignment("groq", "openai/gpt-oss-20b", max_tokens=300, temperature=0.2),
        ModelAssignment("anthropic", "claude-haiku-4-5-20251001", max_tokens=300, temperature=0.2),
    ]),

    "narrator": FallbackChain([
        ModelAssignment("anthropic", "claude-sonnet-4-6", max_tokens=1000, temperature=0.8),
        ModelAssignment("openai", "gpt-4o", max_tokens=1000, temperature=0.8),
        ModelAssignment("gemini", "gemini-3.5-flash", max_tokens=1000, temperature=0.8),
        ModelAssignment("sambanova", "Meta-Llama-3.3-70B-Instruct", max_tokens=1000, temperature=0.8),
        ModelAssignment("ollama", "llama3.1:8b", max_tokens=1000, temperature=0.8),
    ]),

    "architect": FallbackChain([
        ModelAssignment("anthropic", "claude-haiku-4-5-20251001", max_tokens=800, temperature=0.3),
        ModelAssignment("gemini", "gemini-3.5-flash", max_tokens=800, temperature=0.3),
        ModelAssignment("groq", "openai/gpt-oss-20b", max_tokens=800, temperature=0.3),
        ModelAssignment("ollama", "llama3.1:8b", max_tokens=800, temperature=0.3),
    ]),

    "summarizer": FallbackChain([
        ModelAssignment("anthropic", "claude-haiku-4-5-20251001", max_tokens=400, temperature=0.3),
        ModelAssignment("gemini", "gemini-3.5-flash", max_tokens=400, temperature=0.3),
        ModelAssignment("groq", "openai/gpt-oss-20b", max_tokens=400, temperature=0.3),
        ModelAssignment("ollama", "llama3.1:8b", max_tokens=400, temperature=0.3),
    ]),

    "embedder": FallbackChain([
        # Display/settings only; runtime embeds use engine.embedding (auto + runtime fallback).
        ModelAssignment("openai", "text-embedding-3-small", max_tokens=0, temperature=0.0),
        ModelAssignment("gemini", "gemini-embedding-001", max_tokens=0, temperature=0.0),
        ModelAssignment("ollama", "nomic-embed-text", max_tokens=0, temperature=0.0),
    ]),
}


def _provider_env_key(provider: str) -> str | None:
    p = str(provider or "").strip().lower()
    if p == "ollama":
        return None
    if p in OPENAI_COMPAT_PROVIDERS:
        return OPENAI_COMPAT_PROVIDERS[p].env_key
    mapping = {
        "openai": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "groq": "GROQ_API_KEY",
        "gemini": "GEMINI_API_KEY",
    }
    return mapping.get(p)


def configured_chat_providers(*, ollama_ok: bool | None = None) -> list[str]:
    """Providers that can actually serve a turn right now (key set, or Ollama up)."""
    from engine.keys import get_key

    out: list[str] = []
    for provider in READY_PROVIDER_PRIORITY:
        if provider == "ollama":
            if ollama_ok is None:
                from engine.local_backends import probe_ollama

                ollama_ok = bool(probe_ollama(timeout_s=0.45).get("ok"))
            if ollama_ok:
                out.append("ollama")
            continue
        env_key = _provider_env_key(provider)
        if env_key and get_key(env_key):
            out.append(provider)
    return out


def ready_provider_priority(
    *,
    prefer: str | None = None,
    base: tuple[str, ...] | None = None,
    ollama_ok: bool | None = None,
) -> list[str]:
    """Configured providers first (optional prefer), then the rest of ``base``."""
    order = list(base or READY_PROVIDER_PRIORITY)
    configured = set(configured_chat_providers(ollama_ok=ollama_ok))
    seen: set[str] = set()
    out: list[str] = []

    def _add(name: str) -> None:
        p = str(name or "").strip().lower()
        if not p or p in seen:
            return
        seen.add(p)
        out.append(p)

    _add(str(prefer or "").strip().lower())
    for p in order:
        if p in configured:
            _add(p)
    for p in order:
        _add(p)
    return out


def _chain_assignments(
    *,
    model_map: dict[str, str],
    max_tokens: int,
    temperature: float,
    priority: list[str] | tuple[str, ...] | None = None,
) -> list[ModelAssignment]:
    out: list[ModelAssignment] = []
    for provider in priority or FREE_TIER_PROVIDER_PRIORITY:
        model = str(model_map.get(provider) or "").strip()
        if not model:
            continue
        out.append(
            ModelAssignment(
                provider,  # type: ignore[arg-type]
                model,
                max_tokens=max_tokens,
                temperature=temperature,
            )
        )
    return out


def _routing_from_priority(
    priority: list[str],
    *,
    story_map: dict[str, str],
    fast_map: dict[str, str],
) -> dict[str, FallbackChain]:
    utility = _chain_assignments(
        model_map=fast_map, max_tokens=200, temperature=0.0, priority=priority,
    )
    structured = _chain_assignments(
        model_map=story_map, max_tokens=800, temperature=0.1, priority=priority,
    )
    creative = _chain_assignments(
        model_map=story_map, max_tokens=1000, temperature=0.8, priority=priority,
    )
    memo = _chain_assignments(
        model_map=story_map, max_tokens=400, temperature=0.3, priority=priority,
    )
    intent = _chain_assignments(
        model_map=fast_map, max_tokens=300, temperature=0.2, priority=priority,
    )
    return {
        "classifier": FallbackChain(utility[:6] or utility),
        "referee": FallbackChain(utility[:6] or utility),
        "intent": FallbackChain(intent[:7] or intent),
        "analyst": FallbackChain(structured),
        "narrator": FallbackChain(creative),
        "architect": FallbackChain(memo),
        "summarizer": FallbackChain(memo),
        "embedder": DEFAULT_ROUTING["embedder"],
    }


def build_free_tier_routing(*, prefer: str | None = None) -> dict[str, FallbackChain]:
    """Cheap-provider chains. Configured keys jump to the front of the free-tier list."""
    priority = ready_provider_priority(prefer=prefer, base=FREE_TIER_PROVIDER_PRIORITY)
    return _routing_from_priority(
        priority, story_map=FREE_TIER_DEFAULT_MODELS, fast_map=FREE_TIER_FAST_MODELS,
    )


def _with_installed_ollama_models(routing: dict[str, FallbackChain]) -> dict[str, FallbackChain]:
    """If Ollama is up, use installed tags instead of guessed llama3.1:8b."""
    from engine.local_backends import probe_ollama

    tags = [
        str(t).strip()
        for t in (probe_ollama(timeout_s=0.55).get("models") or [])
        if str(t).strip()
    ]
    if not tags:
        return routing
    story = STORY_MODELS.get("ollama") if STORY_MODELS.get("ollama") in tags else tags[0]
    fast_default = FAST_MODELS.get("ollama")
    fast = fast_default if fast_default in tags else (tags[1] if len(tags) > 1 else tags[0])
    out: dict[str, FallbackChain] = {}
    for task, chain in routing.items():
        if task == "embedder":
            out[task] = chain
            continue
        want = story if task == "narrator" else fast
        rewritten = []
        for a in chain.assignments:
            if str(a.provider).lower() == "ollama":
                rewritten.append(
                    ModelAssignment(
                        "ollama",
                        want,
                        max_tokens=a.max_tokens,
                        temperature=a.temperature,
                    )
                )
            else:
                rewritten.append(a)
        out[task] = FallbackChain(rewritten)
    return out


def build_ready_routing(*, prefer: str | None = None) -> dict[str, FallbackChain]:
    """First-run chains: the working provider is hop 0, then other configured keys."""
    priority = ready_provider_priority(prefer=prefer, base=READY_PROVIDER_PRIORITY)
    routing = _routing_from_priority(priority, story_map=STORY_MODELS, fast_map=FAST_MODELS)
    if "ollama" in priority:
        routing = _with_installed_ollama_models(routing)
    return routing


def apply_free_tier_routing_preset(*, prefer: str | None = None) -> list[str]:
    """Persist free-tier routing for all pipeline tasks. Returns updated task names."""
    updated: list[str] = []
    for task, chain in build_free_tier_routing(prefer=prefer).items():
        save_task_config(task, chain)
        updated.append(task)
    return updated


def apply_ready_routing_preset(*, prefer: str | None = None) -> list[str]:
    """Persist first-run routing with configured providers first."""
    updated: list[str] = []
    for task, chain in build_ready_routing(prefer=prefer).items():
        save_task_config(task, chain)
        updated.append(task)
    return updated


def apply_simple_role(role: str, provider: str, model: str) -> list[str]:
    """Replace the primary assignment for Story (narrator) or Fast jobs."""
    kind = str(role or "").strip().lower()
    prov = str(provider or "").strip().lower()
    model_id = str(model or "").strip()
    if kind not in {"story", "fast"}:
        raise ValueError("role must be 'story' or 'fast'")
    if prov not in set(READY_PROVIDER_PRIORITY):
        raise ValueError(f"unknown provider '{prov}'")
    if not model_id:
        raise ValueError("model is required")
    if kind == "story":
        tasks = ("narrator",)
    else:
        tasks = ("classifier", "referee", "intent", "analyst", "architect", "summarizer")
    stored = get_stored_routing_config()
    updated: list[str] = []
    for task in tasks:
        chain = stored.get(task) or DEFAULT_ROUTING.get(task)
        if chain is None:
            continue
        primary = chain.primary()
        new_primary = ModelAssignment(
            prov,  # type: ignore[arg-type]
            model_id,
            max_tokens=primary.max_tokens,
            temperature=primary.temperature,
        )
        rest = [
            a
            for a in chain.assignments
            if str(a.provider).lower() != prov or str(a.model) != model_id
        ]
        save_task_config(task, FallbackChain([new_primary, *rest]))
        updated.append(task)
    return updated


ROUTING_MODE_CLOUD = "cloud"
ROUTING_MODE_LOCAL = "local"
ROUTING_MODE_TASK = "routing_mode"
_ROUTING_META_TASKS = frozenset(
    {"budget", "embedding", "gemini_safety", ROUTING_MODE_TASK, "prose_markers"}
)

LOCAL_NARRATOR_MODEL = "llama3.1:8b"
LOCAL_UTILITY_MODEL = "llama3.2:3b"
LOCAL_EMBED_MODEL = "nomic-embed-text"


def build_local_routing() -> dict[str, FallbackChain]:
    """Ollama-only chains. Does not persist; used as a live overlay in local mode."""
    narrator = FallbackChain([
        ModelAssignment("ollama", LOCAL_NARRATOR_MODEL, max_tokens=1000, temperature=0.8),
    ])
    utility = FallbackChain([
        ModelAssignment("ollama", LOCAL_UTILITY_MODEL, max_tokens=256, temperature=0.0),
    ])
    intent = FallbackChain([
        ModelAssignment("ollama", LOCAL_NARRATOR_MODEL, max_tokens=300, temperature=0.2),
    ])
    structured = FallbackChain([
        ModelAssignment("ollama", LOCAL_NARRATOR_MODEL, max_tokens=800, temperature=0.1),
    ])
    memo = FallbackChain([
        ModelAssignment("ollama", LOCAL_NARRATOR_MODEL, max_tokens=400, temperature=0.3),
    ])
    return {
        "classifier": utility,
        "referee": utility,
        "intent": intent,
        "analyst": structured,
        "narrator": narrator,
        "architect": memo,
        "summarizer": memo,
        "embedder": FallbackChain([
            ModelAssignment("ollama", LOCAL_EMBED_MODEL, max_tokens=0, temperature=0.0),
        ]),
    }


def load_routing_mode() -> str:
    """cloud (saved chains) or local (Ollama overlay). Stored assignments are not rewritten."""
    try:
        _ensure_model_config_table()
        conn = _get_db()
        try:
            row = conn.execute(
                "SELECT config_json FROM model_config WHERE task = ?",
                (ROUTING_MODE_TASK,),
            ).fetchone()
        finally:
            conn.close()
        if not row:
            return ROUTING_MODE_CLOUD
        data = json.loads(row["config_json"] or "{}")
        mode = str(data.get("mode") or ROUTING_MODE_CLOUD).strip().lower()
        if mode == ROUTING_MODE_LOCAL:
            return ROUTING_MODE_LOCAL
    except Exception as e:
        logger.warning("[model_config] Could not load routing mode: %s", e)
    return ROUTING_MODE_CLOUD


def save_routing_mode(mode: str) -> str:
    raw = str(mode or "").strip().lower()
    if raw not in (ROUTING_MODE_CLOUD, ROUTING_MODE_LOCAL):
        raise ValueError("routing mode must be 'cloud' or 'local'")
    _ensure_model_config_table()
    payload = json.dumps({"mode": raw})
    conn = _get_db()
    try:
        conn.execute(
            """
            INSERT INTO model_config (task, config_json, updated_at)
            VALUES (?, ?, unixepoch())
            ON CONFLICT(task) DO UPDATE SET
                config_json = excluded.config_json,
                updated_at  = excluded.updated_at
            """,
            (ROUTING_MODE_TASK, payload),
        )
        conn.commit()
    finally:
        conn.close()
    return raw


def _apply_local_overlay(stored: dict[str, FallbackChain]) -> dict[str, FallbackChain]:
    out = dict(stored)
    out.update(build_local_routing())
    return out


@dataclass
class TokenBudgetConfig:
    history_turns: int = 10
    rag_max_tokens: int = 600
    rag_min_score: float = 0.3
    inject_inactive_memos: bool = False
    max_active_entities: int = 5
    # Waterfall budget - chars are used as a tokens*4 v1 proxy. The total cap
    # bounds tier1+tier2+tier3 retriever output; remaining char share is split
    # between techniques, NCE, and session memory.
    # Defaults target paid APIs. Window packing in engine/model_context.py
    # shrinks the same shares for small local models without skipping stages.
    prompt_total_max_chars: int = 24000
    waterfall_dialogue_chars: int = 800
    waterfall_tier1_history_chars: int = 2000
    waterfall_technique_share: float = 0.15
    waterfall_nce_share: float = 0.70
    waterfall_memory_share: float = 0.30


DEFAULT_BUDGET = TokenBudgetConfig()

# Embedding provider config (global default - worlds may override via config.json rag)

EMBEDDING_PROVIDERS = ("auto", "ollama", "openai", "gemini")


@dataclass
class EmbeddingConfig:
    embedding_provider: str = "auto"
    embedding_model: str = ""
    embedding_dimensions: int = 768


DEFAULT_EMBEDDING = EmbeddingConfig()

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


def _is_ollama_embed_model(model: str) -> bool:
    low = str(model or "").strip().lower()
    return bool(low) and low in OLLAMA_EMBED_MODELS


def _normalize_embedding_provider_model(provider: str, model: str) -> tuple[str, str]:
    """Ensure provider/model pairs are compatible before save/load."""
    p = str(provider or "auto").strip().lower()
    m = str(model or "").strip()
    if _is_ollama_embed_model(m):
        if p == "gemini":
            return "gemini", _normalize_saved_embedding_model("gemini", "") or "gemini-embedding-001"
        if p == "openai":
            return "openai", "text-embedding-3-small"
        return p, m
    if p == "gemini":
        return "gemini", _normalize_saved_embedding_model("gemini", m or "gemini-embedding-001")
    if p == "openai":
        return "openai", m or "text-embedding-3-small"
    if p == "ollama":
        return "ollama", m or "nomic-embed-text"
    return p, m


def _normalize_saved_embedding_model(provider: str, model: str) -> str:
    m = str(model or "").strip()
    if str(provider or "").strip().lower() != "gemini":
        return m
    if _is_ollama_embed_model(m):
        return ""
    bare = m.split("/", 1)[-1] if m.startswith("models/") else m
    if bare in _LEGACY_GEMINI_EMBED_MODELS or m in _LEGACY_GEMINI_EMBED_MODELS:
        return "gemini-embedding-001"
    return m


def load_embedding_config() -> EmbeddingConfig:
    """Load global embedding settings from DB (task='embedding')."""
    try:
        _ensure_model_config_table()
        conn = _get_db()
        try:
            row = conn.execute(
                "SELECT config_json FROM model_config WHERE task = 'embedding'"
            ).fetchone()
        finally:
            conn.close()
        if row:
            data = json.loads(row["config_json"])
            provider = str(data.get("embedding_provider") or "auto").strip().lower()
            if provider not in EMBEDDING_PROVIDERS:
                provider = "auto"
            raw_model = str(data.get("embedding_model") or "").strip()
            provider, model = _normalize_embedding_provider_model(provider, raw_model)
            model = _normalize_saved_embedding_model(provider, model)
            dim = int(data.get("embedding_dimensions") or 768)
            saved = EmbeddingConfig(provider, model, dim)
            if raw_model != model or str(data.get("embedding_provider") or "").strip().lower() != provider:
                try:
                    save_embedding_config(saved)
                except Exception:
                    pass
            return saved
    except Exception as e:
        logger.warning(f"[model_config] Could not load embedding config: {e}")
    return EmbeddingConfig()


def effective_embedding_config() -> EmbeddingConfig:
    """Live embedder settings. Local mode forces Ollama without rewriting saved config."""
    if load_routing_mode() == ROUTING_MODE_LOCAL:
        return EmbeddingConfig("ollama", LOCAL_EMBED_MODEL, 768)
    return load_embedding_config()


def save_embedding_config(embedding: EmbeddingConfig) -> None:
    """Persist global embedding settings under task='embedding'."""
    provider = str(embedding.embedding_provider or "auto").strip().lower()
    if provider not in EMBEDDING_PROVIDERS:
        raise ValueError(f"embedding_provider must be one of: {', '.join(EMBEDDING_PROVIDERS)}")
    dim = int(embedding.embedding_dimensions or 768)
    if dim < 1 or dim > 4096:
        raise ValueError("embedding_dimensions must be between 1 and 4096")
    provider, model = _normalize_embedding_provider_model(
        provider, str(embedding.embedding_model or "").strip()
    )
    model = _normalize_saved_embedding_model(provider, model)
    _ensure_model_config_table()
    payload = json.dumps({
        "embedding_provider": provider,
        "embedding_model": model,
        "embedding_dimensions": dim,
    })
    conn = _get_db()
    try:
        conn.execute("""
            INSERT INTO model_config (task, config_json, updated_at)
            VALUES ('embedding', ?, unixepoch())
            ON CONFLICT(task) DO UPDATE SET
                config_json = excluded.config_json,
                updated_at  = excluded.updated_at
        """, (payload,))
        conn.commit()
    finally:
        conn.close()


# DB loaders - lazy import to avoid circular deps at module level

def _get_db():
    from engine.memory_store import get_db_connection
    return get_db_connection()


def _ensure_model_config_table() -> None:
    """Create model_config table if it doesn't exist yet (idempotent)."""
    conn = _get_db()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS model_config (
                id          INTEGER PRIMARY KEY,
                task        TEXT NOT NULL UNIQUE,
                config_json TEXT NOT NULL,
                updated_at  INTEGER NOT NULL
            )
        """)
        conn.commit()
    finally:
        conn.close()


def _load_stored_routing_config() -> dict[str, FallbackChain]:
    """DB overrides over DEFAULT_ROUTING. Never applies the local-mode overlay."""
    try:
        _ensure_model_config_table()
        conn = _get_db()
        try:
            rows = conn.execute(
                "SELECT task, config_json FROM model_config"
            ).fetchall()
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"[model_config] Could not load DB overrides: {e}")
        return dict(DEFAULT_ROUTING)

    config = dict(DEFAULT_ROUTING)
    for row in rows:
        task = row["task"]
        if task in _ROUTING_META_TASKS or task not in DEFAULT_ROUTING:
            continue
        try:
            data = json.loads(row["config_json"])
            assignments = [ModelAssignment(**a) for a in data["assignments"]]
            migrated: list[ModelAssignment] = []
            changed = False
            for a in assignments:
                new_model = normalize_chat_model_id(a.provider, a.model)
                if new_model != a.model:
                    changed = True
                    migrated.append(
                        ModelAssignment(
                            a.provider,
                            new_model,
                            max_tokens=a.max_tokens,
                            temperature=a.temperature,
                        )
                    )
                else:
                    migrated.append(a)
            chain = FallbackChain(migrated)
            if task in ("narrator", "analyst") and _chain_uses_groq_utility_creative(chain):
                chain = DEFAULT_ROUTING[task]
                changed = True
            config[task] = chain
            if changed:
                try:
                    save_task_config(task, chain)
                    logger.info("[model_config] Migrated retired models for task '%s'", task)
                except Exception as persist_ex:
                    logger.warning(
                        "[model_config] Could not persist migrated models for '%s': %s",
                        task,
                        persist_ex,
                    )
        except Exception as e:
            logger.warning(f"[model_config] Bad config for task '{task}': {e}")
    return config


def get_stored_routing_config() -> dict[str, FallbackChain]:
    """Saved task chains without the local-mode overlay."""
    return _load_stored_routing_config()


def get_routing_config() -> dict[str, FallbackChain]:
    """
    Live routing. DB overrides take precedence over defaults; local mode overlays
    Ollama-only chains without rewriting saved assignments.
    """
    stored = _load_stored_routing_config()
    if load_routing_mode() == ROUTING_MODE_LOCAL:
        return _apply_local_overlay(stored)
    return stored


def save_task_config(task: str, chain: FallbackChain) -> None:
    """Persist a user's model assignment for a task."""
    _ensure_model_config_table()
    payload = json.dumps({
        "assignments": [
            {
                "provider": a.provider,
                "model": a.model,
                "max_tokens": a.max_tokens,
                "temperature": a.temperature,
            }
            for a in chain.assignments
        ]
    })
    conn = _get_db()
    try:
        conn.execute("""
            INSERT INTO model_config (task, config_json, updated_at)
            VALUES (?, ?, unixepoch())
            ON CONFLICT(task) DO UPDATE SET
                config_json = excluded.config_json,
                updated_at  = excluded.updated_at
        """, (task, payload))
        conn.commit()
    finally:
        conn.close()


def load_budget_config() -> TokenBudgetConfig:
    """Load token budget from DB (stored as task='budget'). Falls back to defaults."""
    try:
        _ensure_model_config_table()
        conn = _get_db()
        try:
            row = conn.execute(
                "SELECT config_json FROM model_config WHERE task = 'budget'"
            ).fetchone()
        finally:
            conn.close()
        if row:
            data = json.loads(row["config_json"])
            return TokenBudgetConfig(**{k: v for k, v in data.items() if hasattr(TokenBudgetConfig, k)})
    except Exception as e:
        logger.warning(f"[model_config] Could not load budget config: {e}")
    return TokenBudgetConfig()


def save_budget_config(budget: TokenBudgetConfig) -> None:
    """Persist token budget config under task='budget'."""
    _ensure_model_config_table()
    payload = json.dumps({
        "history_turns": budget.history_turns,
        "rag_max_tokens": budget.rag_max_tokens,
        "rag_min_score": budget.rag_min_score,
        "inject_inactive_memos": budget.inject_inactive_memos,
        "max_active_entities": budget.max_active_entities,
        "prompt_total_max_chars": budget.prompt_total_max_chars,
        "waterfall_dialogue_chars": budget.waterfall_dialogue_chars,
        "waterfall_tier1_history_chars": budget.waterfall_tier1_history_chars,
        "waterfall_technique_share": budget.waterfall_technique_share,
        "waterfall_nce_share": budget.waterfall_nce_share,
        "waterfall_memory_share": budget.waterfall_memory_share,
    })
    conn = _get_db()
    try:
        conn.execute("""
            INSERT INTO model_config (task, config_json, updated_at)
            VALUES ('budget', ?, unixepoch())
            ON CONFLICT(task) DO UPDATE SET
                config_json = excluded.config_json,
                updated_at  = excluded.updated_at
        """, (payload,))
        conn.commit()
    finally:
        conn.close()
