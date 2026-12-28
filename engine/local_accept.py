"""Turn a smoked model into routing, and remember where structured jobs go."""

from __future__ import annotations

from typing import Any

from engine.local_catalog import load_tiers
from engine.local_state import SMOKE_SCHEMA_VERSION, acceptance, save_acceptance
from engine.model_config import (
    TASKS,
    FallbackChain,
    ModelAssignment,
    get_stored_routing_config,
    save_task_config,
)

_CHAT = (
    "classifier",
    "analyst",
    "referee",
    "intent",
    "narrator",
    "architect",
    "style_steering",
    "world_event",
)
_UTILITY = (
    "classifier",
    "referee",
    "intent",
    "analyst",
    "architect",
    "style_steering",
    "world_event",
)


def _assign(task: str, provider: str, model: str) -> None:
    stored = get_stored_routing_config()
    chain = stored.get(task)
    from engine.model_config import DEFAULT_ROUTING

    if chain is None:
        chain = DEFAULT_ROUTING.get(task)
    if chain is None:
        return
    primary = chain.primary()
    new_primary = ModelAssignment(
        provider,  # type: ignore[arg-type]
        model,
        max_tokens=primary.max_tokens,
        temperature=primary.temperature,
    )
    rest = [
        row
        for row in chain.assignments
        if str(row.provider).lower() != provider or str(row.model) != model
    ]
    save_task_config(task, FallbackChain([new_primary, *rest]))


def base_url_for(provider: str, model: str) -> str:
    row = acceptance()
    prov = str(provider or "").strip().lower()
    name = str(model or "").strip()
    if str(row.get("provider") or "") == prov and str(row.get("model") or "") == name:
        return str(row.get("base_url") or "")
    if str(row.get("utility_provider") or "") == prov and str(row.get("utility_model") or "") == name:
        return str(row.get("utility_base_url") or "")
    return ""


def certified_small_tag() -> str:
    for row in load_tiers():
        if row.get("id") == "small" and row.get("certified_structured"):
            return str(row["tag"])
    return ""


def accept_model(
    *,
    server: dict[str, Any],
    model: str,
    smoke: dict[str, Any],
    structured: str,
) -> dict[str, Any]:
    """structured is same, cloud, small, or degraded."""
    choice = str(structured or "same").strip().lower()
    if choice not in {"same", "cloud", "small", "degraded"}:
        raise ValueError("structured must be same, cloud, small, or degraded")
    if not smoke.get("prose_ok"):
        raise ValueError("This model did not answer the smoke test.")
    if choice == "same" and not smoke.get("schema_ok"):
        raise ValueError("Structured jobs need a model that passed the schema check, a key, a small model, or the degraded path.")
    kind = str(server.get("kind") or "")
    provider = "ollama" if kind == "ollama" else "local_openai"
    model_id = str(model or "").strip()
    base = str(server.get("base_url") or "").rstrip("/")
    utility_provider = ""
    utility_model = ""
    utility_base = ""
    structured_home = "model"
    degraded = False
    if choice == "same":
        for task in _CHAT:
            _assign(task, provider, model_id)
    elif choice == "cloud":
        from engine.model_config import configured_chat_providers
        from engine.openai_compat_config import FAST_MODELS

        cloud = [name for name in configured_chat_providers() if name not in {"ollama", "local_openai"}]
        if not cloud:
            raise ValueError("Add a key first. Structured jobs need one.")
        fast = str(FAST_MODELS.get(cloud[0]) or "").strip()
        if not fast:
            raise ValueError("Add a key first. Structured jobs need one.")
        for task in _UTILITY:
            _assign(task, cloud[0], fast)
        _assign("narrator", provider, model_id)
        structured_home = "cloud"
    elif choice == "small":
        tag = certified_small_tag()
        if not tag:
            raise ValueError("No certified small model is in the catalog. Use a key, or the degraded path.")
        _assign("narrator", provider, model_id)
        for task in _UTILITY:
            _assign(task, "ollama", tag)
        utility_provider = "ollama"
        utility_model = tag
        from engine.ollama_supervisor import child_record

        child = child_record()
        utility_base = str(child.get("base_url") or "http://127.0.0.1:11434")
        structured_home = "small"
    else:
        for task in _CHAT:
            _assign(task, provider, model_id)
        degraded = True
        structured_home = "degraded"
    record = {
        "ready": True,
        "provider": provider,
        "model": model_id,
        "base_url": base,
        "server_id": server.get("id"),
        "prose_ok": True,
        "schema_ok": bool(smoke.get("schema_ok")),
        "schema_mode": smoke.get("schema_mode") or "prompt_only",
        "streaming": True,
        "context_tokens": int(smoke.get("context_tokens") or 0),
        "smoke_version": SMOKE_SCHEMA_VERSION,
        "digest": smoke.get("digest") or "",
        "degraded_structured": degraded,
        "structured_home": structured_home,
        "utility_provider": utility_provider,
        "utility_model": utility_model,
        "utility_base_url": utility_base,
        "separate_folder": bool(server.get("id") == "ollama-app"),
    }
    save_acceptance(record)
    return record


# TASKS is imported so a typo against the routing union fails at edit time.
_ = TASKS
