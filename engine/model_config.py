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
    FREE_TIER_DEFAULT_MODELS,
    FREE_TIER_FAST_MODELS,
    FREE_TIER_PROVIDER_PRIORITY,
    OPENAI_COMPAT_PROVIDERS,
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
    ("groq", "llama-3.3-70b-versatile"): "openai/gpt-oss-120b",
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


DEFAULT_ROUTING: dict[str, FallbackChain] = {
    "classifier": FallbackChain([
        ModelAssignment("ollama", "llama3.2:3b", max_tokens=100, temperature=0.0),
        ModelAssignment("groq", "openai/gpt-oss-20b", max_tokens=100, temperature=0.0),
        ModelAssignment("anthropic", "claude-haiku-4-5-20251001", max_tokens=100, temperature=0.0),
    ]),

    "analyst": FallbackChain([
        ModelAssignment("groq", "openai/gpt-oss-120b", max_tokens=800, temperature=0.1),
        ModelAssignment("gemini", "gemini-3.5-flash", max_tokens=800, temperature=0.1),
        ModelAssignment("ollama", "llama3.1:8b", max_tokens=800, temperature=0.1),
        ModelAssignment("anthropic", "claude-haiku-4-5-20251001", max_tokens=800, temperature=0.1),
    ]),

    "referee": FallbackChain([
        ModelAssignment("ollama", "llama3.2:3b", max_tokens=200, temperature=0.0),
        ModelAssignment("groq", "openai/gpt-oss-20b", max_tokens=200, temperature=0.0),
        ModelAssignment("anthropic", "claude-haiku-4-5-20251001", max_tokens=200, temperature=0.0),
    ]),

    "intent": FallbackChain([
        ModelAssignment("ollama", "llama3.1:8b", max_tokens=300, temperature=0.2),
        ModelAssignment("groq", "openai/gpt-oss-20b", max_tokens=300, temperature=0.2),
        ModelAssignment("anthropic", "claude-haiku-4-5-20251001", max_tokens=300, temperature=0.2),
    ]),

    "narrator": FallbackChain([
        ModelAssignment("anthropic", "claude-sonnet-4-6", max_tokens=1000, temperature=0.8),
        ModelAssignment("openai", "gpt-4o", max_tokens=1000, temperature=0.8),
        ModelAssignment("groq", "openai/gpt-oss-120b", max_tokens=1000, temperature=0.8),
        ModelAssignment("gemini", "gemini-3.5-flash", max_tokens=1000, temperature=0.8),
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


def _free_tier_assignments(
    *,
    model_map: dict[str, str],
    max_tokens: int,
    temperature: float,
) -> list[ModelAssignment]:
    out: list[ModelAssignment] = []
    for provider in FREE_TIER_PROVIDER_PRIORITY:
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


def build_free_tier_routing() -> dict[str, FallbackChain]:
    """Build task routing chains using the ElephantTavern free-tier provider priority."""
    utility = _free_tier_assignments(
        model_map=FREE_TIER_FAST_MODELS,
        max_tokens=200,
        temperature=0.0,
    )
    structured = _free_tier_assignments(
        model_map=FREE_TIER_DEFAULT_MODELS,
        max_tokens=800,
        temperature=0.1,
    )
    creative = _free_tier_assignments(
        model_map=FREE_TIER_DEFAULT_MODELS,
        max_tokens=1000,
        temperature=0.8,
    )
    memo = _free_tier_assignments(
        model_map=FREE_TIER_DEFAULT_MODELS,
        max_tokens=400,
        temperature=0.3,
    )
    return {
        "classifier": FallbackChain(utility[:6] or utility),
        "referee": FallbackChain(utility[:6] or utility),
        "intent": FallbackChain(
            _free_tier_assignments(
                model_map=FREE_TIER_FAST_MODELS,
                max_tokens=300,
                temperature=0.2,
            )[:7]
        ),
        "analyst": FallbackChain(structured),
        "narrator": FallbackChain(creative),
        "architect": FallbackChain(memo),
        "summarizer": FallbackChain(memo),
        "embedder": DEFAULT_ROUTING["embedder"],
    }


def apply_free_tier_routing_preset() -> list[str]:
    """Persist free-tier routing for all pipeline tasks. Returns updated task names."""
    updated: list[str] = []
    for task, chain in build_free_tier_routing().items():
        save_task_config(task, chain)
        updated.append(task)
    return updated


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
    # Defaults target paid APIs / local models. Use token_economy preset
    # moderate|aggressive (Deploy) for Groq free-tier TPM limits.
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


def get_routing_config() -> dict[str, FallbackChain]:
    """
    Load the active routing config.
    DB overrides take precedence over defaults.  Missing tasks fall back to DEFAULT_ROUTING.
    Retired provider model IDs are rewritten to current replacements and persisted.
    """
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
        # Budget settings share this table but use a different JSON shape.
        if task in ("budget", "embedding") or task not in DEFAULT_ROUTING:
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
