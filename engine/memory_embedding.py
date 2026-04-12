"""
Optional text embeddings via the same Ollama endpoints as HybridRetriever.
"""

from __future__ import annotations

import json
from typing import List, Optional

import requests


def embed_text(text: str, model: str, url: str, timeout: float = 8.0) -> List[float]:
    text = (text or "").strip()
    if not text:
        return []
    payload = {"model": model, "prompt": text}
    try:
        r = requests.post(f"{url.rstrip('/')}/api/embeddings", json=payload, timeout=timeout)
        if r.ok:
            data = r.json()
            emb = data.get("embedding")
            if isinstance(emb, list):
                return emb
    except Exception:
        pass
    try:
        r = requests.post(
            f"{url.rstrip('/')}/api/embed",
            json={"model": model, "input": text},
            timeout=timeout,
        )
        if r.ok:
            data = r.json()
            arr = data.get("embeddings")
            if isinstance(arr, list) and arr and isinstance(arr[0], list):
                return arr[0]
    except Exception:
        pass
    return []


def cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0 or nb <= 0:
        return 0.0
    return dot / (na ** 0.5 * (nb ** 0.5))


def probe_ollama_embed(url: str, timeout: float = 0.6) -> bool:
    try:
        r = requests.get(f"{url.rstrip('/')}/api/tags", timeout=timeout)
        return bool(r.ok)
    except Exception:
        return False


def embedding_json(vec: List[float]) -> Optional[str]:
    if not vec:
        return None
    return json.dumps(vec)
