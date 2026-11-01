"""Loopback discovery by response shape.

An open port is not a server. 1234 and 5001 belong to other programs often
enough that only a model-list body counts. Cloud base URLs are never requested
from this path.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import requests

OLLAMA_PRESETS = ("http://127.0.0.1:11434",)
OPENAI_PRESETS = (
    ("lmstudio", "LM Studio", "http://127.0.0.1:1234"),
    ("kobold", "KoboldCpp", "http://127.0.0.1:5001"),
)


def is_loopback_url(url: str) -> bool:
    try:
        host = (urlparse(str(url or "").strip()).hostname or "").lower()
    except Exception:
        return False
    return host in {"127.0.0.1", "localhost", "::1"}


def _get_json(url: str, *, timeout_s: float) -> Any:
    try:
        response = requests.get(url, timeout=(0.25, max(0.25, float(timeout_s))))
    except Exception:
        return None
    if not response.ok:
        return None
    try:
        return response.json()
    except Exception:
        return None


def ollama_tags(base_url: str, *, timeout_s: float = 0.6) -> list[str]:
    """Names from an Ollama ``/api/tags`` body. Any other JSON is a miss."""
    data = _get_json(str(base_url).rstrip("/") + "/api/tags", timeout_s=timeout_s)
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        return []
    names: list[str] = []
    for row in data["models"]:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or row.get("model") or "").strip()
        if name and name not in names:
            names.append(name)
    return names


def ollama_alive(base_url: str, *, timeout_s: float = 0.6) -> bool:
    data = _get_json(str(base_url).rstrip("/") + "/api/tags", timeout_s=timeout_s)
    return isinstance(data, dict) and isinstance(data.get("models"), list)


def openai_model_ids(base_url: str, *, timeout_s: float = 0.6) -> list[str]:
    """Ids from an OpenAI ``/v1/models`` body. A listening port with other JSON is a miss."""
    root = str(base_url or "").rstrip("/")
    if root.endswith("/v1"):
        url = root + "/models"
    else:
        url = root + "/v1/models"
    data = _get_json(url, timeout_s=timeout_s)
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        return []
    names: list[str] = []
    for row in data["data"]:
        if not isinstance(row, dict):
            continue
        name = str(row.get("id") or "").strip()
        if name and name not in names:
            names.append(name)
    return names


def openai_v1_answers(base_url: str, *, timeout_s: float = 0.6) -> bool:
    """True when this host serves the OpenAI model list. Native Kobold is not required then."""
    root = str(base_url or "").rstrip("/")
    url = root + "/models" if root.endswith("/v1") else root + "/v1/models"
    data = _get_json(url, timeout_s=timeout_s)
    return isinstance(data, dict) and isinstance(data.get("data"), list)


def _server(server_id: str, label: str, kind: str, base_url: str, models: list[str]) -> dict[str, Any]:
    return {
        "id": server_id,
        "label": label,
        "kind": kind,
        "base_url": base_url.rstrip("/"),
        "models": list(models),
    }


def discover_local_servers(*, timeout_s: float = 0.6) -> list[dict[str, Any]]:
    """Every loopback server with a recognized body. Empty and loaded servers both stay."""
    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(row: dict[str, Any]) -> None:
        key = str(row.get("base_url") or "")
        if not key or key in seen:
            return
        seen.add(key)
        found.append(row)

    try:
        from engine.ollama_supervisor import reclaim_child

        child = reclaim_child(timeout_s=timeout_s)
    except Exception:
        child = None
    if child:
        base = str(child.get("base_url") or "")
        add(_server(
            "ollama-app",
            "ElephantTavern Ollama",
            "ollama",
            base,
            ollama_tags(base, timeout_s=timeout_s),
        ))

    for base in OLLAMA_PRESETS:
        if base.rstrip("/") in seen:
            continue
        if ollama_alive(base, timeout_s=timeout_s):
            add(_server("ollama", "Ollama", "ollama", base, ollama_tags(base, timeout_s=timeout_s)))

    for server_id, label, base in OPENAI_PRESETS:
        models = openai_model_ids(base, timeout_s=timeout_s)
        if models or openai_v1_answers(base, timeout_s=timeout_s):
            add(_server(server_id, label, "openai", base, models))

    from engine.local_state import custom_local_url, kobold_child_record

    custom = custom_local_url()
    if custom and is_loopback_url(custom):
        models = openai_model_ids(custom, timeout_s=timeout_s)
        if models or openai_v1_answers(custom, timeout_s=timeout_s):
            add(_server("custom", "Local OpenAI", "openai", custom, models))

    kobold = kobold_child_record()
    kobold_base = str(kobold.get("base_url") or "")
    if kobold_base and is_loopback_url(kobold_base):
        models = openai_model_ids(kobold_base, timeout_s=timeout_s)
        if models or openai_v1_answers(kobold_base, timeout_s=timeout_s):
            add(_server("kobold-app", "ElephantTavern KoboldCpp", "openai", kobold_base, models))
    return found


def server_by_id(server_id: str, servers: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    rows = servers if servers is not None else discover_local_servers()
    want = str(server_id or "").strip()
    for row in rows:
        if row.get("id") == want:
            return row
    return None
