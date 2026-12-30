"""
API key management via .env file.
Keys are read from environment variables (loaded from .env at startup).
Writing keys updates the .env file directly.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

from engine.paths import env_path


class _EnvPathProxy:
    """Path-like proxy so ENV_PATH always resolves to the current data dir."""

    def _path(self) -> Path:
        return env_path()

    def __fspath__(self) -> str:
        return str(self._path())

    def __str__(self) -> str:
        return str(self._path())

    def __repr__(self) -> str:
        return f"ENV_PATH({self._path()!r})"

    def __getattr__(self, name: str):
        return getattr(self._path(), name)


# Writable .env (AppData when packaged; repo root in dev). Always re-resolves.
ENV_PATH = _EnvPathProxy()

# The canonical set of keys ElephantTavern manages (UI list order follows KEY_ORDER in ModelSettings).
MANAGED_KEYS: dict[str, dict[str, str]] = {
    "OPENAI_API_KEY": {"provider": "openai", "label": "OpenAI", "prefix": "sk-"},
    "ANTHROPIC_API_KEY": {"provider": "anthropic", "label": "Anthropic", "prefix": "sk-ant-"},
    "GEMINI_API_KEY": {"provider": "gemini", "label": "Google AI Studio", "prefix": "AI"},
    "OPENROUTER_API_KEY": {"provider": "openrouter", "label": "OpenRouter", "prefix": "sk-or-"},
    "GROQ_API_KEY": {"provider": "groq", "label": "Groq", "prefix": "gsk_"},
    "MISTRAL_API_KEY": {"provider": "mistral", "label": "Mistral", "prefix": ""},
    "CEREBRAS_API_KEY": {"provider": "cerebras", "label": "Cerebras", "prefix": "csk-"},
    "SAMBANOVA_API_KEY": {"provider": "sambanova", "label": "SambaNova", "prefix": ""},
    "COHERE_API_KEY": {"provider": "cohere", "label": "Cohere", "prefix": ""},
    "DEEPSEEK_API_KEY": {"provider": "deepseek", "label": "DeepSeek", "prefix": "sk-"},
    "QWEN_API_KEY": {"provider": "qwen", "label": "Qwen", "prefix": "sk-"},
    "QWEN_BASE_URL": {"provider": "qwen_endpoint", "label": "Qwen base URL", "prefix": "http"},
    "GITHUB_MODELS_TOKEN": {"provider": "github_models", "label": "GitHub Models", "prefix": "github_pat_"},
    "ELEVENLABS_API_KEY": {"provider": "elevenlabs", "label": "ElevenLabs", "prefix": ""},
    "OLLAMA_BASE_URL": {"provider": "ollama", "label": "Ollama URL", "prefix": "http"},
}

DEFAULT_VALUES = {
    "OLLAMA_BASE_URL": "http://localhost:11434",
    "QWEN_BASE_URL": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
}

_URL_DISPLAY_KEYS = frozenset({"OLLAMA_BASE_URL", "QWEN_BASE_URL"})


def load_keys() -> None:
    """Load .env into environment. Call once at startup."""
    path = env_path()
    if path.exists():
        from engine.secret_files import restrict_secret_file

        restrict_secret_file(path)
        load_dotenv(path, override=True)


def get_key(key_name: str) -> str | None:
    """Get a key from the environment. Returns None if not set or empty."""
    value = os.environ.get(key_name, "").strip()
    return value if value else None


def get_ollama_base_url() -> str:
    """Normalized Ollama base URL (no trailing slash)."""
    from engine.local_state import accepted_ollama_urls

    chosen = accepted_ollama_urls()
    raw = get_key("OLLAMA_BASE_URL") or (chosen[0] if chosen else DEFAULT_VALUES["OLLAMA_BASE_URL"])
    return str(raw).strip().rstrip("/")


def ollama_url(path: str) -> str:
    """Build a full Ollama API URL from a path like /api/tags."""
    p = path if path.startswith("/") else f"/{path}"
    return f"{get_ollama_base_url()}{p}"


def _provider_skip_status(provider: str) -> tuple[str, str]:
    """Why this provider is being skipped, if it is. Empty when it is eligible."""
    from engine.llm_router.cooldowns import cooldown_skip_reason

    prov = str(provider or "").strip().lower()
    if prov == "qwen_endpoint":
        prov = "qwen"
    if not prov or prov == "elevenlabs":
        return "", ""
    reason = cooldown_skip_reason(prov) or ""
    if reason == "invalid key":
        return reason, "Invalid key"
    if reason == "billing":
        return reason, "No subscription"
    return reason, reason


def get_all_key_status() -> dict:
    """
    Return status of all managed keys for the frontend.
    Never returns actual key values - only masked previews.
    """
    result: dict = {}
    for env_var, meta in MANAGED_KEYS.items():
        if env_var in _URL_DISPLAY_KEYS:
            raw = get_key(env_var)
            display = raw or DEFAULT_VALUES.get(env_var) or ""
            result[env_var] = {
                "provider": meta["provider"],
                "label": meta["label"],
                "set": raw is not None,
                "preview": display,
            }
            continue
        value = get_key(env_var)
        skip, skip_label = _provider_skip_status(meta["provider"]) if value else ("", "")
        result[env_var] = {
            "provider": meta["provider"],
            "label": meta["label"],
            "set": value is not None,
            "preview": _mask_key(value) if value else None,
            "skip": skip,
            "skip_label": skip_label,
        }
    return result


def set_key(key_name: str, value: str) -> None:
    """
    Write or update a key in the .env file.
    Also updates the current process environment immediately.
    """
    if key_name not in MANAGED_KEYS:
        raise ValueError(f"Unknown key: {key_name}")

    value = value.strip()
    path = env_path()

    existing: dict = {}
    if path.exists():
        existing = {k: v for k, v in dotenv_values(path).items() if v is not None}

    existing[key_name] = value
    _write_env_file(existing)
    os.environ[key_name] = value
    _release_provider_cooldown(key_name)


def clear_key(key_name: str) -> None:
    """Remove a key from the .env file and current environment."""
    if key_name not in MANAGED_KEYS:
        raise ValueError(f"Unknown key: {key_name}")

    path = env_path()
    existing: dict = {}
    if path.exists():
        existing = {k: v for k, v in dotenv_values(path).items() if v is not None}

    existing.pop(key_name, None)
    _write_env_file(existing)
    os.environ.pop(key_name, None)
    _release_provider_cooldown(key_name)


def _release_provider_cooldown(key_name: str) -> None:
    """A new or removed key is not the key the provider already rejected."""
    meta = MANAGED_KEYS.get(key_name) or {}
    provider = str(meta.get("provider") or "").strip().lower()
    if provider == "qwen_endpoint":
        provider = "qwen"
    if not provider or provider == "elevenlabs":
        return
    from engine.llm_router.cooldowns import clear_provider_cooldown

    clear_provider_cooldown(provider)


def _write_env_file(data: dict) -> None:
    """Write a dict of key=value pairs to the .env file."""
    path = env_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for key, value in data.items():
        safe_value = str(value).replace('"', '\\"')
        lines.append(f'{key}="{safe_value}"')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    from engine.secret_files import restrict_secret_file

    restrict_secret_file(path)


def _mask_key(value: str) -> str:
    """Return a masked preview: first 8 chars + dots + last 4 chars."""
    if len(value) <= 12:
        return "•" * len(value)
    return value[:8] + "••••••••" + value[-4:]
