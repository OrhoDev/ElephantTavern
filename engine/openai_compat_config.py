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
    base_url_env: str = ""
    model_env: str = ""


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
        # Gemma's shared pool returns 429; this slug still returns text.
        default_model="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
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
    # Paid story hop. Not on the free-tier preset; Settings / simple pickers only.
    "deepseek": OpenAICompatProvider(
        provider_id="deepseek",
        env_key="DEEPSEEK_API_KEY",
        base_url="https://api.deepseek.com",
        default_model="deepseek-flash",
        label="DeepSeek",
        prefix="sk-",
        base_url_env="DEEPSEEK_BASE_URL",
        model_env="DEEPSEEK_MODEL",
    ),
    # Alibaba Cloud Model Studio. Key and base URL must be the same region.
    "qwen": OpenAICompatProvider(
        provider_id="qwen",
        env_key="QWEN_API_KEY",
        base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        default_model="qwen3.7-flash",
        label="Qwen",
        prefix="sk-",
        base_url_env="QWEN_BASE_URL",
        model_env="QWEN_MODEL",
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
    "openrouter": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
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
    "openrouter": "liquid/lfm-3-1.7b:free",
    "mistral": "mistral-small-latest",
    "github_models": "openai/gpt-4o-mini",
    "cohere": "command-a-plus-05-2026",
    "gemini": "gemini-3.1-flash-lite",
    "ollama": "llama3.2:3b",
}

# Gemma's shared free pool returns 429 while these slugs still answer.
# Tried in the same OpenRouter request, after the assignment's own model.
OPENROUTER_FREE_FALLBACKS = (
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
    "liquid/lfm-3-1.7b:free",
)

# First-run / ready routing: configured providers jump to the front of this list.
# Gemini sits in front of Groq: it is a better creative narrator than Groq's
# oss default. OpenRouter's working free slug is a slow reasoning model, so it
# follows keys that answer on their own quota.
# Mistral, Cerebras, and SambaNova sit late — a saved key is often unpaid or invalid.
READY_PROVIDER_PRIORITY = (
    "gemini",
    "openai",
    "anthropic",
    "groq",
    "deepseek",
    "qwen",
    "cohere",
    "github_models",
    "openrouter",
    "mistral",
    "cerebras",
    "sambanova",
    "ollama",
    "local_openai",
)

# Structured JSON jobs (analyst / intent / referee / classifier): prefer providers
# with reliable json_object / json_schema before free OpenRouter chat models.
STRUCTURED_PROVIDER_PRIORITY = (
    "groq",
    "gemini",
    "openai",
    "anthropic",
    "cohere",
    "openrouter",
    "github_models",
    "deepseek",
    "qwen",
    "mistral",
    "cerebras",
    "sambanova",
    "ollama",
    "local_openai",
)

STORY_MODELS: Dict[str, str] = {
    **FREE_TIER_DEFAULT_MODELS,
    "openai": "gpt-4o",
    "anthropic": "claude-sonnet-4-6",
    "deepseek": "deepseek-flash",
    "qwen": "qwen3.7-flash",
}

FAST_MODELS: Dict[str, str] = {
    **FREE_TIER_FAST_MODELS,
    "openai": "gpt-4o-mini",
    "anthropic": "claude-haiku-4-5-20251001",
    "deepseek": "deepseek-flash",
    "qwen": "qwen3.7-flash",
}


def get_openai_compat_provider(provider: str) -> Optional[OpenAICompatProvider]:
    return OPENAI_COMPAT_PROVIDERS.get(str(provider or "").strip().lower())


def resolve_openai_compat_base_url(spec: OpenAICompatProvider) -> str:
    """Catalog default, or ``base_url_env`` when that variable is set."""
    if spec.base_url_env:
        from engine.keys import get_key

        override = (get_key(spec.base_url_env) or "").strip()
        if override:
            return override.rstrip("/")
    return str(spec.base_url or "").rstrip("/")


def resolve_openai_compat_model(spec: OpenAICompatProvider, model: str = "") -> str:
    """Assignment model, then ``model_env``, then catalog default."""
    mid = str(model or "").strip()
    if mid:
        return mid
    model_env = getattr(spec, "model_env", "")
    if model_env:
        from engine.keys import get_key

        env_model = (get_key(model_env) or "").strip()
        if env_model:
            return env_model
    return str(spec.default_model or "").strip()


LEGACY_CHAT_PROVIDERS = frozenset({
    "anthropic",
    "openai",
    "groq",
    "gemini",
    "ollama",
    "local_openai",
})


def all_chat_providers() -> frozenset[str]:
    """Providers accepted by model-assignment save API and the router."""
    return LEGACY_CHAT_PROVIDERS | frozenset(OPENAI_COMPAT_PROVIDERS.keys())
