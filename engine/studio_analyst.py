"""
Studio LLM extraction: character / world seeds → JSON.
Tier A: Groq (API key). Tier B: Ollama local. Tier C: empty structure, no error.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

import requests

from engine.card_ingestor import _import_json_object
from engine.text_format import normalize_opening_message, strip_outer_wrapping_quotes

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


def _clean_text(s: str, *, max_len: int) -> str:
    out = re.sub(r"\s+", " ", str(s or "")).strip()
    return out[:max_len]


def _title_case_words(s: str, *, max_len: int = 160) -> str:
    raw = _clean_text(s, max_len=max_len)
    if not raw:
        return ""
    return " ".join(part[:1].upper() + part[1:] if part else "" for part in raw.split(" "))


def _sentence_case(s: str, *, max_len: int = 2000) -> str:
    raw = _clean_text(s, max_len=max_len)
    if not raw:
        return ""
    chars = list(raw)
    for i, ch in enumerate(chars):
        if ch.isalpha():
            chars[i] = ch.upper()
            break
    return "".join(chars)


def _split_compound_entry(text: str) -> List[str]:
    chunks = re.split(r"[\n,;•|]+|\s(?:and|&)\s", str(text or ""))
    out: List[str] = []
    for chunk in chunks:
        v = _clean_text(chunk, max_len=180)
        if v:
            out.append(v)
    return out


def _extract_named_field(seed: str, labels: List[str], *, max_len: int = 800) -> str:
    for label in labels:
        m = re.search(rf"(?im)^\s*{re.escape(label)}\s*:\s*(.+)$", seed)
        if m:
            return _clean_text(m.group(1), max_len=max_len)
    return ""


def _extract_seed_name(seed: str) -> str:
    explicit = _extract_named_field(seed, ["name", "character name"], max_len=120)
    if explicit:
        return explicit
    m = re.search(r'(?i)\b(?:name is|named)\s+["\']?([a-z][\w \-]{1,40})["\']?', seed)
    if m:
        return _clean_text(m.group(1), max_len=120)
    return ""


def _extract_seed_background(seed: str) -> str:
    explicit = _extract_named_field(
        seed,
        ["background", "backstory", "description", "bio", "summary", "scenario"],
        max_len=3000,
    )
    if explicit:
        return explicit
    lines = [ln.strip() for ln in seed.splitlines() if ln.strip()]
    if not lines:
        return ""
    return _clean_text(" ".join(lines[:8]), max_len=3000)


def _extract_seed_personality(seed: str) -> str:
    explicit = _extract_named_field(seed, ["personality", "temperament", "traits"], max_len=1200)
    if explicit:
        return explicit
    m = re.search(r"(?i)\b(personality|traits?)\b[^:\n]*:\s*(.+)", seed)
    if m:
        return _clean_text(m.group(2), max_len=1200)
    return ""


def _extract_seed_speaking_style(seed: str) -> str:
    explicit = _extract_named_field(
        seed,
        ["speaking style", "speech style", "voice", "tone", "way of speaking"],
        max_len=800,
    )
    if explicit:
        return explicit
    m = re.search(r"(?i)\bspeaks?\s+([^.!\n]{5,180})", seed)
    if m:
        return _clean_text(m.group(1), max_len=800)
    return ""


def _extract_seed_first_message(seed: str) -> str:
    explicit = _extract_named_field(
        seed,
        ["first message", "opening message", "first line", "opening line", "greeting"],
        max_len=1600,
    )
    return strip_outer_wrapping_quotes(explicit) if explicit else ""


def _seed_has_explicit_dialogue(seed: str) -> bool:
    if re.search(r"(?i)\b(example dialogue|sample dialogue|mes_example|<start>|{{char}}|{{user}})\b", seed):
        return True
    skip_labels = {
        "name",
        "character name",
        "personality",
        "background",
        "description",
        "bio",
        "summary",
        "scenario",
        "goals",
        "goal",
        "inventory",
        "items",
        "gear",
        "techniques",
        "abilities",
        "powers",
        "relationships",
        "relationship",
        "first message",
        "opening message",
        "first line",
        "opening line",
        "greeting",
    }
    dialogue_lines: List[str] = []
    for ln in seed.splitlines():
        m = re.match(r"^\s*([A-Za-z0-9_ \-]{1,32})\s*:\s+(.+)$", ln.strip())
        if not m:
            continue
        speaker = _clean_text(m.group(1), max_len=64).lower()
        text = _clean_text(m.group(2), max_len=220)
        if speaker in skip_labels:
            continue
        if len(text.split()) < 2:
            continue
        dialogue_lines.append(ln)
    return len(dialogue_lines) >= 2


def _fallback_first_message(seed: str, name: str, personality: str, speaking_style: str) -> str:
    explicit = _extract_seed_first_message(seed)
    if explicit:
        return explicit
    opening = '"Hey."'
    prose = "He stepped closer, studying you for a moment."
    if re.search(r"(?i)\b(formal|polite|noble|royal)\b", speaking_style):
        opening = '"Greetings. State your business."'
        prose = "He adjusted his posture, calm and composed."
    elif re.search(r"(?i)\b(cold|stoic|quiet|reserved)\b", personality):
        opening = '"...Speak."'
        prose = "He remained still, expression unreadable."
    elif re.search(r"(?i)\b(playful|teasing|cheerful|warm)\b", personality):
        opening = '"Hey there. You made it."'
        prose = "He flashed a quick, disarming smile."
    who = (name or "I").strip()
    line = _clean_text(f"{prose} {opening} I'm {who}.", max_len=420)
    return _sentence_case(line, max_len=420)


def _fallback_example_dialogue(
    seed: str,
    name: str,
    speaking_style: str,
    first_message: str,
) -> str:
    if not _seed_has_explicit_dialogue(seed):
        return ""
    display = _title_case_words(name or "Character", max_len=80) or "Character"
    char_line = _clean_text(first_message or '"Hey."', max_len=220) or '"Hey."'
    user_line = '"I need your help with this."'
    reply = '"Then stay close and follow my lead."'
    if re.search(r"(?i)\b(formal|noble|polite)\b", speaking_style):
        reply = '"Very well. Explain everything from the beginning."'
    elif re.search(r"(?i)\b(cold|stoic|quiet|reserved)\b", speaking_style):
        reply = '"Make it quick. I am listening."'
    return (
        "<START>\n"
        f"{{{{char}}}}: *{display} watches you in silence, then exhales slowly.* {char_line}\n"
        f"{{{{user}}}}: {user_line}\n"
        f"{{{{char}}}}: *A slight nod.* {reply}"
    )


def _extract_seed_list(seed: str, labels: List[str]) -> List[str]:
    out: List[str] = []
    lines = seed.splitlines()
    for i, ln in enumerate(lines):
        for label in labels:
            if re.match(rf"(?i)^\s*{re.escape(label)}\s*:", ln.strip()):
                tail = ln.split(":", 1)[1].strip()
                if tail:
                    for part in re.split(r"[;,]", tail):
                        v = _clean_text(part, max_len=180)
                        if v:
                            out.append(v)
                j = i + 1
                while j < len(lines):
                    cur = lines[j].strip()
                    if not cur:
                        break
                    if re.match(r"^[-*]\s+", cur):
                        v = _clean_text(re.sub(r"^[-*]\s+", "", cur), max_len=180)
                        if v:
                            out.append(v)
                        j += 1
                        continue
                    break
    dedup: List[str] = []
    seen = set()
    for v in out:
        k = v.lower()
        if k in seen:
            continue
        seen.add(k)
        dedup.append(v)
    return dedup[:16]


def _sanitize_string_list(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    out: List[str] = []
    seen = set()
    for item in value:
        vals: List[str] = []
        if isinstance(item, dict):
            vals = _split_compound_entry(str(item.get("name") or item.get("id") or ""))
        else:
            vals = _split_compound_entry(str(item or ""))
        for v in vals:
            if not v:
                continue
            k = v.lower()
            if k in seen:
                continue
            seen.add(k)
            out.append(v)
    return out[:16]


def _sanitize_world_fields(wf: Any, schema_fields: List[str], seed: str) -> Dict[str, Any]:
    if not isinstance(wf, dict):
        return {}
    allowed = {str(s).strip().lower(): str(s).strip() for s in schema_fields if str(s).strip()}
    out: Dict[str, Any] = {}
    seed_l = seed.lower()
    for k, v in wf.items():
        key_l = str(k).strip().lower()
        if not key_l:
            continue
        if allowed and key_l not in allowed:
            continue
        if key_l not in seed_l and f"{key_l}:" not in seed_l:
            continue
        out[allowed.get(key_l, str(k).strip())] = v
    return out


def _sanitize_relationships(rel: Any, seed: str) -> List[Dict[str, str]]:
    if not isinstance(rel, list):
        return []
    seed_l = seed.lower()
    explicit_rel = bool(re.search(r"(?i)\b(relationship|relations?|ally|enemy|friend|rival|mentor|sibling)\b", seed))
    if not explicit_rel:
        return []
    out: List[Dict[str, str]] = []
    for it in rel:
        if not isinstance(it, dict):
            continue
        p = _clean_text(it.get("predicate") or "", max_len=120)
        # Prefer concrete relationship labels over sentence fragments.
        p = re.sub(r"(?i)\b(has|have|is|are|was|were|in|a|an|the|relationship|relations?|with|to|toward|towards|between|of)\b", " ", p)
        p = _clean_text(re.sub(r"\s+", " ", p), max_len=80)
        o = _title_case_words(it.get("object") or "", max_len=160)
        if not p or not o:
            continue
        if o.lower() not in seed_l:
            continue
        out.append({"predicate": _title_case_words(p, max_len=80), "object": o})
    return out[:12]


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
        "goals": [],
        "enemies": [],
        "inventory": [],
        "base_techniques": [],
    }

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
  "suggested_relationships": [{{ "predicate": "...", "object": "..." }}],
  "goals": ["..."],
  "enemies": ["..."],
  "inventory": ["..."],
  "base_techniques": ["..."]
}}

World schema fields to extract (only if clearly present in the description; omit unknown keys in world_fields):
{schema_fmt}

Grounding rules:
- Fill as many fields as possible from the seed text.
- Do not invent facts not present in the seed.
- Use concise, concrete relationship labels for suggested_relationships (examples: "Begrudging Girlfriend", "Older Brother", "Sworn Rival"), not sentence fragments.
- Only include suggested_relationships when relationships are explicitly stated in the seed.
- Only include example_dialogue when sample dialogue is explicitly present in the seed.
- If first_message is not explicit, infer an in-character opener with brief action prose + speech from provided traits only.
- For first_message: mixed plain prose and quoted spoken lines only (no *asterisk* action wrappers). Never wrap the entire first_message in outer quotation marks.'''

    system_b = "Extract character fields as JSON only. Be concise."
    user_b = user_a[:8000]

    raw = ""
    if tier == "A":
        raw = _ask_groq(system_a, user_a, max_tokens=2048, api_key_override=api_key_override)
    elif tier == "B":
        raw = _ask_ollama(system_b, user_b, max_tokens=900)

    parsed = _parse_json_response(raw)
    out = dict(empty)
    for k in (
        "name",
        "personality",
        "speaking_style",
        "background",
        "first_message",
        "example_dialogue",
    ):
        v = (parsed or {}).get(k)
        if v is not None and str(v).strip():
            out[k] = str(v).strip()

    seed_clean = str(seed or "").strip()
    if not out["name"]:
        out["name"] = _extract_seed_name(seed_clean)
    if not out["background"]:
        out["background"] = _extract_seed_background(seed_clean)
    if not out["personality"]:
        out["personality"] = _extract_seed_personality(seed_clean)
    if not out["speaking_style"]:
        out["speaking_style"] = _extract_seed_speaking_style(seed_clean)
    if not out["first_message"] and seed_clean:
        out["first_message"] = _fallback_first_message(
            seed_clean,
            out["name"],
            out["personality"],
            out["speaking_style"],
        )
    if not out["example_dialogue"]:
        out["example_dialogue"] = _fallback_example_dialogue(
            seed_clean,
            out["name"],
            out["speaking_style"],
            out["first_message"],
        )

    if not _seed_has_explicit_dialogue(seed_clean):
        out["example_dialogue"] = ""

    out["world_fields"] = _sanitize_world_fields(
        (parsed or {}).get("world_fields"),
        schema_fields,
        seed_clean,
    )
    out["suggested_relationships"] = _sanitize_relationships(
        (parsed or {}).get("suggested_relationships"),
        seed_clean,
    )

    out["goals"] = _sanitize_string_list((parsed or {}).get("goals")) or _extract_seed_list(seed_clean, ["goals", "goal"])
    out["enemies"] = _sanitize_string_list((parsed or {}).get("enemies")) or _extract_seed_list(seed_clean, ["enemies", "enemy"])
    out["inventory"] = _sanitize_string_list((parsed or {}).get("inventory")) or _extract_seed_list(seed_clean, ["inventory", "items", "gear"])
    out["base_techniques"] = _sanitize_string_list((parsed or {}).get("base_techniques")) or _extract_seed_list(seed_clean, ["techniques", "abilities", "powers"])

    out["name"] = _title_case_words(out["name"], max_len=120)
    out["personality"] = _sentence_case(out["personality"], max_len=1200)
    out["speaking_style"] = _sentence_case(out["speaking_style"], max_len=800)
    out["background"] = _sentence_case(out["background"], max_len=3000)
    out["first_message"] = normalize_opening_message(out["first_message"], max_len=420)
    out["goals"] = [_sentence_case(x, max_len=180) for x in out["goals"]]
    out["enemies"] = [_title_case_words(x, max_len=120) for x in out["enemies"]]
    out["inventory"] = [_title_case_words(x, max_len=120) for x in out["inventory"]]
    out["base_techniques"] = [_title_case_words(x, max_len=120) for x in out["base_techniques"]]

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
