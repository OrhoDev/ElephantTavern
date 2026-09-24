"""Reachability probes for local inference (Ollama, LM Studio)."""

from __future__ import annotations

from typing import Any, Dict, List

import requests

LMSTUDIO_MODELS_URL = "http://127.0.0.1:1234/v1/models"


def probe_ollama(*, timeout_s: float = 0.8) -> Dict[str, Any]:
    """GET Ollama /api/tags. Never raises."""
    from engine.keys import get_ollama_base_url, ollama_url

    url = ollama_url("/api/tags")
    out: Dict[str, Any] = {
        "ok": False,
        "url": get_ollama_base_url(),
        "models": [],
    }
    try:
        r = requests.get(url, timeout=(0.25, max(0.25, float(timeout_s))))
        if not r.ok:
            out["error"] = f"HTTP {r.status_code}"
            return out
        data = r.json() if r.content else {}
        names: List[str] = []
        for row in (data.get("models") or []) if isinstance(data, dict) else []:
            if not isinstance(row, dict):
                continue
            name = str(row.get("name") or row.get("model") or "").strip()
            if name and name not in names:
                names.append(name)
        out["ok"] = True
        out["models"] = names
        return out
    except Exception as ex:
        out["error"] = str(ex)[:160]
        return out


def probe_lmstudio(*, timeout_s: float = 0.8) -> Dict[str, Any]:
    """GET LM Studio OpenAI-compat /v1/models. Informational; we do not route to it."""
    out: Dict[str, Any] = {
        "ok": False,
        "url": "http://127.0.0.1:1234",
        "models": [],
    }
    try:
        r = requests.get(LMSTUDIO_MODELS_URL, timeout=(0.25, max(0.25, float(timeout_s))))
        if not r.ok:
            out["error"] = f"HTTP {r.status_code}"
            return out
        data = r.json() if r.content else {}
        names: List[str] = []
        rows = data.get("data") if isinstance(data, dict) else None
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            name = str(row.get("id") or "").strip()
            if name and name not in names:
                names.append(name)
        out["ok"] = True
        out["models"] = names
        return out
    except Exception as ex:
        out["error"] = str(ex)[:160]
        return out


def local_backends_payload() -> Dict[str, Any]:
    ollama = probe_ollama()
    lmstudio = probe_lmstudio()
    return {
        "ollama": ollama,
        "lmstudio": lmstudio,
        "has_local": bool(ollama.get("ok")),
    }
