"""Persisted local-server choices: child process, custom URL, smoke cache, acceptance.

Smoke cache keys are model digest plus prompt/schema version. A prompt rewrite
bumps ``SMOKE_SCHEMA_VERSION`` and old passes stop counting.
"""

from __future__ import annotations

import json
from typing import Any

from engine.paths import data_root

# 2: the recall check starts at the cap when the server reports no window.
SMOKE_SCHEMA_VERSION = 2
PLANTED_FACT = "et-smoke-lantern-17"


def _path(name: str):
    root = data_root()
    root.mkdir(parents=True, exist_ok=True)
    return root / name


def _read(name: str) -> dict[str, Any]:
    try:
        raw = json.loads(_path(name).read_text(encoding="utf-8"))
    except Exception:
        return {}
    return raw if isinstance(raw, dict) else {}


def _write(name: str, payload: dict[str, Any]) -> None:
    path = _path(name)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def child_record() -> dict[str, Any]:
    return _read("ollama_child.json")


def kobold_child_record() -> dict[str, Any]:
    return _read("kobold_child.json")


def save_kobold_child_record(payload: dict[str, Any]) -> None:
    _write("kobold_child.json", payload)


def clear_kobold_child_record() -> None:
    _write("kobold_child.json", {})


def save_child_record(payload: dict[str, Any]) -> None:
    _write("ollama_child.json", payload)


def clear_child_record() -> None:
    try:
        _path("ollama_child.json").unlink()
    except OSError:
        pass


def custom_local_url() -> str:
    return str(_read("local_openai_url.json").get("base_url") or "").strip()


def save_custom_local_url(base_url: str) -> None:
    _write("local_openai_url.json", {"base_url": str(base_url or "").strip()})


def acceptance() -> dict[str, Any]:
    return _read("local_acceptance.json")


def accepted_ollama_urls() -> list[str]:
    """Where the model chosen in Setup answers. The server the app starts itself is not on the usual port."""
    row = acceptance()
    pairs = (("provider", "base_url"), ("utility_provider", "utility_base_url"))
    urls = [str(row.get(url) or "").rstrip("/") for who, url in pairs if row.get(who) == "ollama"]
    return list(dict.fromkeys(filter(None, urls))) if row.get("ready") else []


def save_acceptance(payload: dict[str, Any]) -> None:
    _write("local_acceptance.json", payload)


def clear_acceptance() -> None:
    try:
        _path("local_acceptance.json").unlink()
    except OSError:
        pass


def local_ready() -> bool:
    """Composer gate for a local choice. A cloud key is checked separately."""
    row = acceptance()
    if not row.get("ready"):
        return False
    if row.get("schema_ok") or row.get("degraded_structured"):
        return True
    return bool(row.get("prose_ok") and row.get("structured_home"))


def recorded_context_tokens(provider: str, model: str) -> int:
    row = acceptance()
    if not row.get("ready"):
        return 0
    if str(row.get("provider") or "").strip().lower() != str(provider or "").strip().lower():
        return 0
    if str(row.get("model") or "").strip().lower() != str(model or "").strip().lower():
        return 0
    if (
        str(provider or "").strip().lower() == "local_openai"
        and int(row.get("smoke_version") or 1) < 2
    ):
        # v0.9.0 guessed 2048 for these servers and recorded the guess as a limit.
        return 0
    try:
        return max(0, int(row.get("context_tokens") or 0))
    except (TypeError, ValueError):
        return 0


def smoke_cache_key(*, digest: str, model: str) -> str:
    token = str(digest or model or "").strip()
    return f"{token}|v{SMOKE_SCHEMA_VERSION}"


def cached_smoke(key: str) -> dict[str, Any] | None:
    row = _read("local_smoke_cache.json").get(key)
    return row if isinstance(row, dict) else None


def store_smoke(key: str, payload: dict[str, Any]) -> None:
    blob = _read("local_smoke_cache.json")
    blob[key] = payload
    _write("local_smoke_cache.json", blob)
