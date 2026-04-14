"""
Studio LLM extraction: character / world seeds → JSON.
Tier A: Groq (API key). Tier B: Ollama local. Tier C: empty structure, no error.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Tuple

import requests

from engine.card_ingestor import _import_json_object

_OLLAMA_GEN = "http://127.0.0.1:11434/api/generate"


def _groq_available(api_key_override: Optional[str] = None) -> bool:
    key = (api_key_override or "").strip() or (os.getenv("GROQ_API_KEY") or "").strip()
    return bool(key)


def _ollama_available() -> bool:
    try:
        r = requests.get("http://127.0.0.1:11434/api/tags", timeout=2.0)
        return bool(r.ok)
    except Exception:
        return False


def resolve_studio_tier(api_key_override: Optional[str] = None) -> str:
    if _groq_available(api_key_override):
        return "A"
    if _ollama_available():
        return "B"
    return "C"


def _ask_groq(system: str, user: str, *, max_tokens: int = 2048, api_key_override: Optional[str] = None) -> str:
    from engine import engine_groq

    raw, *_ = engine_groq.ask(
        user,
        system=system,
        temperature=0.25,
        max_tokens=max_tokens,
        api_key=api_key_override,
    )
    return raw if isinstance(raw, str) else ""


def _ask_ollama(system: str, user: str, *, max_tokens: int = 1024) -> str:
    try:
        r = requests.post(
            _OLLAMA_GEN,
            json={
                "model": "qwen2.5:7b",
                "system": system,
                "prompt": user,
                "stream": False,
                "options": {"temperature": 0.2, "num_predict": int(max_tokens)},
            },
            timeout=120,
        )
        r.raise_for_status()
        data = r.json()
        return str(data.get("response") or "")
    except Exception:
        return ""


def _parse_json_response(raw: str) -> Optional[Dict[str, Any]]:
    if not raw or "error" in raw.lower()[:40]:
        return None
    obj = _import_json_object(raw)
    return obj if isinstance(obj, dict) else None


def run_character_analyst(
    seed: str,
    world_id: Optional[str],
    schema_fields: List[str],
    *,
    api_key_override: Optional[str] = None,
) -> Dict[str, Any]:
    tier = resolve_studio_tier(api_key_override)
    empty = {
        "name": "",
        "personality": "",
        "speaking_style": "",
        "background": "",
        "first_message": "",
        "example_dialogue": "",
        "world_fields": {},
        "suggested_relationships": [],
    }
    if tier == "C":
        return empty

    schema_fmt = ", ".join(schema_fields) if schema_fields else "(none)"
    system_a = """You are a character extraction system for a roleplay engine.
Return JSON only, no markdown fences, no commentary."""

    user_a = f'''Given this character description:
"{(seed or "")[:14000]}"

Extract a character definition. Return JSON only:
{{
  "name": "...",
  "personality": "...",
  "speaking_style": "...",
  "background": "...",
  "first_message": "opening message the character sends",
  "example_dialogue": "<START>\\n{{{{user}}}}: hi\\n{{{{char}}}}: [response]",
  "world_fields": {{ }},
  "suggested_relationships": [{{ "predicate": "...", "object": "..." }}]
}}

World schema fields to extract (only if clearly present in the description; omit unknown keys in world_fields):
{schema_fmt}'''

    system_b = "Extract character fields as JSON only. Be concise."
    user_b = user_a[:8000]

    raw = ""
    if tier == "A":
        raw = _ask_groq(system_a, user_a, max_tokens=2048, api_key_override=api_key_override)
    else:
        raw = _ask_ollama(system_b, user_b, max_tokens=900)

    parsed = _parse_json_response(raw)
    if not parsed:
        return empty

    out = dict(empty)
    for k in (
        "name",
        "personality",
        "speaking_style",
        "background",
        "first_message",
        "example_dialogue",
    ):
        v = parsed.get(k)
        if v is not None and str(v).strip():
            out[k] = str(v).strip()

    wf = parsed.get("world_fields")
    if isinstance(wf, dict):
        out["world_fields"] = {str(a): b for a, b in wf.items() if str(a).strip()}

    rel = parsed.get("suggested_relationships")
    if isinstance(rel, list):
        rows = []
        for it in rel:
            if not isinstance(it, dict):
                continue
            p = str(it.get("predicate") or "").strip()
            o = str(it.get("object") or "").strip()
            if p and o:
                rows.append({"predicate": p, "object": o})
        out["suggested_relationships"] = rows

    return out


def run_world_analyst(seed: str, world_id: str, *, api_key_override: Optional[str] = None) -> Dict[str, Any]:
    tier = resolve_studio_tier(api_key_override)
    empty: Dict[str, Any] = {
        "lore_chunks": [],
        "suggested_schema_fields": [],
        "suggested_techniques": [],
    }
    if tier == "C":
        return empty

    system = """You are a world-building extraction system.
Return JSON only, no markdown fences, no commentary."""

    user = f'''Given this world description:
"{(seed or "")[:14000]}"

Extract world data. Return JSON only:
{{
  "lore_chunks": ["paragraph 1", "paragraph 2"],
  "suggested_schema_fields": [{{ "name": "field_name", "type": "text|number|enum|list", "values": [] }}],
  "suggested_techniques": [{{ "name": "...", "description": "..." }}]
}}

Rules:
- lore_chunks: 2-5 self-contained paragraphs for RAG.
- suggested_schema_fields: mechanical / game stats only, not pure narrative flavor.
- suggested_techniques: named abilities with short descriptions.'''

    raw = ""
    if tier == "A":
        raw = _ask_groq(system, user, max_tokens=2500, api_key_override=api_key_override)
    else:
        raw = _ask_ollama(system, user[:8000], max_tokens=1200)

    parsed = _parse_json_response(raw)
    if not parsed:
        return empty

    chunks = parsed.get("lore_chunks")
    if isinstance(chunks, list):
        empty["lore_chunks"] = [str(c).strip() for c in chunks if str(c).strip()]
    sch = parsed.get("suggested_schema_fields")
    if isinstance(sch, list):
        clean = []
        for it in sch:
            if not isinstance(it, dict):
                continue
            nm = str(it.get("name") or "").strip()
            if not nm:
                continue
            typ = str(it.get("type") or "text").strip().lower()
            if typ not in ("text", "number", "enum", "list"):
                typ = "text"
            vals = it.get("values")
            if not isinstance(vals, list):
                vals = []
            clean.append({"name": nm, "type": typ, "values": [str(x) for x in vals if str(x).strip()]})
        empty["suggested_schema_fields"] = clean
    tech = parsed.get("suggested_techniques")
    if isinstance(tech, list):
        trows = []
        for it in tech:
            if not isinstance(it, dict):
                continue
            nm = str(it.get("name") or "").strip()
            if not nm:
                continue
            trows.append({"name": nm, "description": str(it.get("description") or "").strip()})
        empty["suggested_techniques"] = trows

    return empty


def run_technique_analyst(description: str, *, api_key_override: Optional[str] = None) -> Dict[str, Any]:
    """Extract structured technique fields from a free-text description."""
    tier = resolve_studio_tier(api_key_override)
    empty: Dict[str, Any] = {"name": "", "cost": "", "requirements": "", "tags": []}
    if tier == "C":
        return empty

    system = """You are a technique extraction system for a roleplay engine.
Return JSON only, no markdown fences, no commentary."""

    user = f'''Given this technique description:
"{(description or "")[:6000]}"

Extract technique data. Return JSON only:
{{
  "name": "...",
  "cost": "...",
  "requirements": "...",
  "tags": ["..."]
}}'''

    raw = ""
    if tier == "A":
        raw = _ask_groq(system, user, max_tokens=512, api_key_override=api_key_override)
    else:
        raw = _ask_ollama(system, user[:4000], max_tokens=400)

    parsed = _parse_json_response(raw)
    if not parsed:
        return empty

    out = dict(empty)
    for k in ("name", "cost", "requirements"):
        v = parsed.get(k)
        if v is not None and str(v).strip():
            out[k] = str(v).strip()
    tags = parsed.get("tags")
    if isinstance(tags, list):
        out["tags"] = [str(t).strip() for t in tags if str(t).strip()]
    return out
