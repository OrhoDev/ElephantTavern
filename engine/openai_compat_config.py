"""OpenAI-compatible free-tier provider endpoints and default models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass(frozen=True)
class OpenAICompatProvider:
    provider_id: str
    env_key: str
    base_url: str
    default_model: str
    label: str
    prefix: str = ""
    extra_headers: Dict[str, str] = field(default_factory=dict)


OPENAI_COMPAT_PROVIDERS: Dict[str, OpenAICompatProvider] = {
    "cerebras": OpenAICompatProvider(
        provider_id="cerebras",
        env_key="CEREBRAS_API_KEY",
        base_url="https://api.cerebras.ai/v1",
        default_model="gpt-oss-120b",
        label="Cerebras",
        prefix="csk-",
    ),
    "sambanova": OpenAICompatProvider(
        provider_id="sambanova",
        env_key="SAMBANOVA_API_KEY",
        base_url="https://api.sambanova.ai/v1",
        default_model="Meta-Llama-3.3-70B-Instruct",
        label="SambaNova",
    ),
    "openrouter": OpenAICompatProvider(
        provider_id="openrouter",
        env_key="OPENROUTER_API_KEY",
        base_url="https://openrouter.ai/api/v1",
        # Prefer a fixed free chat model. openrouter/free can land on safety/classifier
        # models that emit "User Safety: safe" instead of narration.
        default_model="google/gemma-4-31b-it:free",
        label="OpenRouter",
        prefix="sk-or-",
        extra_headers={
            "HTTP-Referer": "https://github.com/ElephantTavern",
            "X-Title": "ElephantTavern",
        },
    ),
    "mistral": OpenAICompatProvider(
        provider_id="mistral",
        env_key="MISTRAL_API_KEY",
        base_url="https://api.mistral.ai/v1",
        default_model="mistral-small-latest",
        label="Mistral",
    ),
    "github_models": OpenAICompatProvider(
        provider_id="github_models",
        env_key="GITHUB_MODELS_TOKEN",
        base_url="https://models.github.ai/inference",
        default_model="openai/gpt-4o-mini",
        label="GitHub Models",
        prefix="github_pat_",
    ),
    "cohere": OpenAICompatProvider(
        provider_id="cohere",
        env_key="COHERE_API_KEY",
        base_url="https://api.cohere.ai/compatibility/v1",
        default_model="command-a-plus-05-2026",
        label="Cohere",
    ),
}

# Suggested router priority for free-tier narration / analyst fallbacks.
FREE_TIER_PROVIDER_PRIORITY = (
    "cerebras",
    "groq",
    "sambanova",
    "openrouter",
    "mistral",
    "github_models",
    "cohere",
    "gemini",
    "ollama",
)

FREE_TIER_DEFAULT_MODELS: Dict[str, str] = {
    "cerebras": "gpt-oss-120b",
    "groq": "openai/gpt-oss-20b",
    "sambanova": "Meta-Llama-3.3-70B-Instruct",
    "openrouter": "google/gemma-4-31b-it:free",
    "mistral": "mistral-small-latest",
    "github_models": "openai/gpt-4o-mini",
    "cohere": "command-a-plus-05-2026",
    "gemini": "gemini-3.5-flash",
    "ollama": "llama3.1:8b",
}

FREE_TIER_FAST_MODELS: Dict[str, str] = {
    "cerebras": "gpt-oss-120b",
    "groq": "openai/gpt-oss-20b",
    "sambanova": "Meta-Llama-3.3-70B-Instruct",
    "openrouter": "google/gemma-4-26b-a4b-it:free",
    "mistral": "mistral-small-latest",
    "github_models": "openai/gpt-4o-mini",
    "cohere": "command-a-plus-05-2026",
    "gemini": "gemini-3.1-flash-lite",
    "ollama": "llama3.2:3b",
}

# First-run / ready routing: configured providers jump to the front of this list.
# Cerebras/SambaNova sit late — keys are often present but unpaid / invalid.
READY_PROVIDER_PRIORITY = (
    "openrouter",
    "gemini",  # better creative fallback than Groq oss utility models
    "openai",
    "anthropic",
    "groq",
    "mistral",
    "cohere",
    "github_models",
    "cerebras",
    "sambanova",
    "ollama",
)

# Structured JSON jobs (analyst / intent / referee / classifier): prefer providers
# with reliable json_object / json_schema before free OpenRouter chat models.
STRUCTURED_PROVIDER_PRIORITY = (
    "groq",
    "gemini",
    "openai",
    "anthropic",
    "mistral",
    "cohere",
    "openrouter",
    "github_models",
    "cerebras",
    "sambanova",
    "ollama",
)

STORY_MODELS: Dict[str, str] = {
    **FREE_TIER_DEFAULT_MODELS,
    "openai": "gpt-4o",
    "anthropic": "claude-sonnet-4-6",
}

FAST_MODELS: Dict[str, str] = {
    **FREE_TIER_FAST_MODELS,
    "openai": "gpt-4o-mini",
    "anthropic": "claude-haiku-4-5-20251001",
}


def get_openai_compat_provider(provider: str) -> Optional[OpenAICompatProvider]:
    return OPENAI_COMPAT_PROVIDERS.get(str(provider or "").strip().lower())


LEGACY_CHAT_PROVIDERS = frozenset({"anthropic", "openai", "groq", "gemini", "ollama"})


def all_chat_providers() -> frozenset[str]:
    """Providers accepted by model-assignment save API and the router."""
    return LEGACY_CHAT_PROVIDERS | frozenset(OPENAI_COMPAT_PROVIDERS.keys())
