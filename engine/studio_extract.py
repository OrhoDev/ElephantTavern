"""
LLM extraction: prose → flat string key/value fields for Studio right pane.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from engine.card_ingestor import _import_json_object


def extract_fields_from_prose(
    prose: str,
    entity_type: str = "character",
    *,
    api_key: Optional[str] = None,
) -> Dict[str, str]:
    from engine import engine_groq

    text = (prose or "").strip()
    if not text:
        return {}

    system = """You extract structured facts from roleplay / game design prose.
Output ONLY a single JSON object (no markdown fences, no commentary).
Keys: short labels in Title Case when possible (e.g. Species, HP, Weakness, Notes).
Values: JSON strings, numbers, or booleans only — no nested objects or arrays (if you need structure, use a string).
Omit keys you cannot justify from the prose."""

    user = f"Entity type: {(entity_type or 'entity').strip()}\n\n---\n{text[:12000]}"
    content, *_ = engine_groq.ask(
        user,
        system=system,
        temperature=0.15,
        max_tokens=2048,
        api_key=api_key,
    )
    if not isinstance(content, str):
        return {}
    raw = _import_json_object(content)
    if not isinstance(raw, dict):
        return {}

    out: Dict[str, str] = {}
    for k, v in raw.items():
        ks = str(k).strip()
        if not ks:
            continue
        if isinstance(v, (dict, list)):
            out[ks] = json.dumps(v, ensure_ascii=False)
        elif v is None:
            continue
        else:
            out[ks] = str(v)
    return out
