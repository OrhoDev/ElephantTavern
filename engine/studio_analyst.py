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


def _ask_architect(
    system: str,
    user: str,
    *,
    max_tokens: int = 1024,
    api_key_override: Optional[str] = None,
    json_schema: Optional[Dict[str, Any]] = None,
    json_schema_name: str = "architect_response",
    json_schema_strict: bool = True,
) -> str:
    """Studio extraction via Settings → Architect model routing."""
    from engine.llm_router import ask_sync

    kwargs: Dict[str, Any] = {"max_tokens": int(max_tokens), "temperature": 0.25}
    if api_key_override:
        kwargs["api_key"] = api_key_override
        kwargs["api_key_override"] = api_key_override
    if json_schema:
        kwargs["json_schema"] = json_schema
        kwargs["json_schema_name"] = json_schema_name
        kwargs["json_schema_strict"] = json_schema_strict
    content, _, _, _ = ask_sync("architect", user, system=system, **kwargs)
    text = str(content or "").strip()
    if text.startswith("[All providers failed") or text.startswith("API Error:"):
        return ""
    return text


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
        "suggested_techniques": [],
        "suggested_items": [],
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
  "suggested_techniques": [
    {{
      "name": "Shadow Step",
      "root_concept": "Short-range reposition.",
      "mechanism": "Bends light through CE.",
      "output": "Instant 3m blink.",
      "limitation": "10 Energy; needs line of sight.",
      "cost": "10 Energy",
      "requirements": "Unobstructed path",
      "tags": ["mobility"]
    }}
  ],
  "suggested_items": [
    {{
      "name": "Rope coil",
      "slot": "gear",
      "prompt_blurb": "Worn hemp rope on the belt.",
      "description": "Standard climbing rope.",
      "effects": "Utility climbing",
      "tags": ["utility"],
      "stackable": false,
      "default_qty": 1
    }}
  ]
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
- For first_message: mixed plain prose and quoted spoken lines only (no *asterisk* action wrappers). Never wrap the entire first_message in outer quotation marks.
- suggested_techniques / suggested_items: structured library-ready objects (not bare name strings). Backend compiles technique ROOT/MECHANISM fields on provision - do not bake flat description strings.'''

    system_b = "Extract character fields as JSON only. Be concise."
    user_b = user_a[:8000]

    from engine.studio.character_analyst_schema import (
        CHARACTER_ANALYST_RESPONSE_SCHEMA,
        CHARACTER_ANALYST_SCHEMA_NAME,
    )

    raw = ""
    if tier in ("A", "B"):
        raw = _ask_architect(
            system_a if tier == "A" else system_b,
            user_a if tier == "A" else user_b,
            max_tokens=2048 if tier == "A" else 900,
            api_key_override=api_key_override,
            json_schema=CHARACTER_ANALYST_RESPONSE_SCHEMA,
            json_schema_name=CHARACTER_ANALYST_SCHEMA_NAME,
            json_schema_strict=False,
        )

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
    out["suggested_techniques"] = _coerce_suggested_techniques_list((parsed or {}).get("suggested_techniques"))
    out["suggested_items"] = _coerce_suggested_items_list((parsed or {}).get("suggested_items"))

    legacy_inv = _sanitize_string_list((parsed or {}).get("inventory"))
    legacy_tech = _sanitize_string_list((parsed or {}).get("base_techniques"))
    if not out["suggested_items"]:
        out["inventory"] = legacy_inv or _extract_seed_list(seed_clean, ["inventory", "items", "gear"])
    else:
        out["inventory"] = legacy_inv
    if not out["suggested_techniques"]:
        out["base_techniques"] = legacy_tech or _extract_seed_list(seed_clean, ["techniques", "abilities", "powers"])
    else:
        out["base_techniques"] = legacy_tech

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


# Keys mirrored in LoreSectionsEditor + frontend worldImport PRESET_LORE_KEYS.
PRESET_LORE_SECTION_KEYS = (
    "setting",
    "factions",
    "physics",
    "physics_and_combat",
    "combat",
    "locations",
    "items_and_inventory",
)

# Not preset lore section ids - fold prose into physics / rules sections instead.
_DISALLOWED_LORE_SECTION_KEYS = frozenset({"subspace", "the_glow"})


def _sanitize_lore_sections(rows: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Merge disallowed section keys (e.g. from example prose) into physics."""
    extras: List[str] = []
    cleaned: List[Dict[str, str]] = []
    for row in rows:
        k = row.get("key") or ""
        if k in _DISALLOWED_LORE_SECTION_KEYS:
            text = str(row.get("text") or "").strip()
            if text:
                extras.append(text)
        else:
            cleaned.append(row)
    if not extras:
        return cleaned
    merged = "\n\n".join(extras)
    for i, row in enumerate(cleaned):
        if row.get("key") in ("physics", "physics_and_combat", "combat"):
            body = str(row.get("text") or "").strip()
            cleaned[i] = {"key": row["key"], "text": f"{body}\n\n{merged}".strip() if body else merged}
            return cleaned
    cleaned.append({"key": "physics", "text": merged})
    return cleaned


def _normalize_lore_section_key(key: str) -> str:
    k = str(key or "").strip().lower().replace(" ", "_").replace("-", "_")
    return "".join(ch for ch in k if ch.isalnum() or ch == "_")


def _coerce_lore_sections(parsed: Dict[str, Any]) -> List[Dict[str, str]]:
    """Prefer keyed lore_sections; fall back to plain lore_chunks with preset keys."""
    rows: List[Dict[str, str]] = []
    seen: set[str] = set()

    def _add(key: str, text: str) -> None:
        k = _normalize_lore_section_key(key)
        body = str(text or "").strip()
        if not k or not body or k in seen:
            return
        seen.add(k)
        rows.append({"key": k, "text": body})

    raw_sections = parsed.get("lore_sections")
    if isinstance(raw_sections, dict):
        for key, text in raw_sections.items():
            _add(str(key), str(text))
    elif isinstance(raw_sections, list):
        for it in raw_sections:
            if isinstance(it, dict):
                _add(str(it.get("key") or it.get("id") or ""), str(it.get("text") or it.get("body") or ""))
            elif isinstance(it, str) and it.strip():
                _add(f"section_{len(rows)}", it)

    if rows:
        return _sanitize_lore_sections(rows)

    chunks = parsed.get("lore_chunks")
    if not isinstance(chunks, list):
        return rows
    for i, chunk in enumerate(chunks):
        if isinstance(chunk, dict):
            _add(str(chunk.get("key") or chunk.get("id") or ""), str(chunk.get("text") or chunk.get("body") or ""))
            continue
        text = str(chunk or "").strip()
        if not text:
            continue
        preset = PRESET_LORE_SECTION_KEYS[i] if i < len(PRESET_LORE_SECTION_KEYS) else f"section_{i}"
        _add(preset, text)
    return _sanitize_lore_sections(rows)


def _coerce_ability_tiers(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    for t in raw:
        if not isinstance(t, dict):
            continue
        triggers = t.get("triggers")
        if isinstance(triggers, str):
            triggers = [x.strip() for x in triggers.split(",") if x.strip()]
        elif not isinstance(triggers, list):
            triggers = [""]
        out.append({
            "name": str(t.get("name") or "Standard").strip() or "Standard",
            "triggers": [str(x) for x in triggers],
            "cost": int(t.get("cost") or 10),
            "cooldown": int(t.get("cooldown") or 0),
        })
    return out


def _extract_seed_world_name(seed: str) -> str:
    explicit = _extract_named_field(
        seed,
        ["world name", "world", "setting name", "title", "name"],
        max_len=120,
    )
    if explicit:
        return explicit
    lines = [ln.strip() for ln in seed.splitlines() if ln.strip()]
    if lines and len(lines[0]) <= 80:
        return _title_case_words(lines[0], max_len=120)
    return ""


def _fallback_world_lore_sections(seed: str) -> List[Dict[str, str]]:
    """Split free-form prose into lore sections when the model omits them."""
    seed_clean = str(seed or "").strip()
    if not seed_clean:
        return []
    parts = re.split(r"\n\s*---\s*\n|\n{2,}", seed_clean)
    parts = [p.strip() for p in parts if p.strip()]
    if not parts:
        return [{"key": "setting", "text": _sentence_case(seed_clean, max_len=8000)}]
    rows: List[Dict[str, str]] = []
    for i, part in enumerate(parts[:12]):
        key = PRESET_LORE_SECTION_KEYS[i] if i < len(PRESET_LORE_SECTION_KEYS) else f"section_{i}"
        rows.append({"key": key, "text": _sentence_case(part, max_len=8000)})
    return _sanitize_lore_sections(rows)


def _fallback_world_draft(seed: str) -> Dict[str, Any]:
    """Minimal simulation draft from unstructured prose."""
    seed_clean = str(seed or "").strip()
    if not seed_clean:
        return {}
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", seed_clean) if p.strip()]
    first_para = paragraphs[0] if paragraphs else seed_clean
    setting_blob = _sentence_case(first_para, max_len=1200)
    name = _extract_seed_world_name(seed_clean)
    intro = _sentence_case(_clean_text(first_para, max_len=220), max_len=220)
    return {
        "suggested_world_name": name,
        "intro_message": intro,
        "system_directive": _sentence_case(
            _clean_text(seed_clean[:900], max_len=900),
            max_len=900,
        ),
        "narrator_style": "Match the tone and genre of the source prose; keep pacing vivid but clear.",
        "forbidden_words": [],
        "terminology": {
            "magic_system": "",
            "ultimate_move": "",
            "energy": "",
        },
        "mechanics": True,
        "lore": True,
        "system_math": {
            "health_stat": "HP",
            "energy_stat": "Energy",
            "base_max_health": 100,
            "base_max_energy": 100,
            "ability_tiers": [],
        },
        "_setting_blob": setting_blob,
    }


def _merge_world_draft(primary: Dict[str, Any], fallback: Dict[str, Any]) -> Dict[str, Any]:
    if not fallback:
        return primary
    if not primary:
        return dict(fallback)
    out = dict(primary)
    for key in ("suggested_world_name", "intro_message", "system_directive", "narrator_style"):
        if not str(out.get(key) or "").strip() and str(fallback.get(key) or "").strip():
            out[key] = fallback[key]
    if not out.get("forbidden_words") and fallback.get("forbidden_words"):
        out["forbidden_words"] = fallback["forbidden_words"]
    term = out.get("terminology") if isinstance(out.get("terminology"), dict) else {}
    fb_term = fallback.get("terminology") if isinstance(fallback.get("terminology"), dict) else {}
    merged_term = dict(term)
    for k, v in fb_term.items():
        if not str(merged_term.get(k) or "").strip() and str(v or "").strip():
            merged_term[k] = v
    out["terminology"] = merged_term
    sm = out.get("system_math") if isinstance(out.get("system_math"), dict) else {}
    fb_sm = fallback.get("system_math") if isinstance(fallback.get("system_math"), dict) else {}
    merged_sm = dict(sm)
    for k in ("health_stat", "energy_stat", "base_max_health", "base_max_energy"):
        if not merged_sm.get(k) and fb_sm.get(k):
            merged_sm[k] = fb_sm[k]
    if not merged_sm.get("ability_tiers") and fb_sm.get("ability_tiers"):
        merged_sm["ability_tiers"] = fb_sm["ability_tiers"]
    out["system_math"] = merged_sm
    return out


def _coerce_world_draft(parsed: Dict[str, Any]) -> Dict[str, Any]:
    """Simulation + intro fields inferred from prose (may be absent in source text)."""
    raw = parsed.get("world_draft")
    if not isinstance(raw, dict):
        raw = parsed

    term = raw.get("terminology") if isinstance(raw.get("terminology"), dict) else {}
    sm = raw.get("system_math") if isinstance(raw.get("system_math"), dict) else {}

    forbidden = raw.get("forbidden_words")
    if isinstance(forbidden, str):
        forbidden = [x.strip() for x in forbidden.split("\n") if x.strip()]
    elif not isinstance(forbidden, list):
        forbidden = []

    tiers = _coerce_ability_tiers(sm.get("ability_tiers"))

    return {
        "suggested_world_name": str(raw.get("suggested_world_name") or raw.get("world_name") or "").strip(),
        "intro_message": str(raw.get("intro_message") or "").strip(),
        "system_directive": str(raw.get("system_directive") or "").strip(),
        "narrator_style": str(raw.get("narrator_style") or "").strip(),
        "forbidden_words": [str(x).strip() for x in forbidden if str(x).strip()],
        "terminology": {
            "magic_system": str(term.get("magic_system") or "").strip(),
            "ultimate_move": str(term.get("ultimate_move") or "").strip(),
            "energy": str(term.get("energy") or "").strip(),
        },
        "mechanics": bool(raw.get("mechanics", True)),
        "lore": bool(raw.get("lore", True)),
        "system_math": {
            "health_stat": str(sm.get("health_stat") or "HP").strip() or "HP",
            "energy_stat": str(sm.get("energy_stat") or "Willpower").strip() or "Willpower",
            "base_max_health": int(sm.get("base_max_health") or 100),
            "base_max_energy": int(sm.get("base_max_energy") or 100),
            "ability_tiers": tiers,
        },
    }


def _coerce_string_tags(value: Any) -> List[str]:
    if isinstance(value, list):
        out: List[str] = []
        seen: set[str] = set()
        for item in value:
            for part in _split_compound_entry(str(item or "")):
                k = part.lower()
                if k and k not in seen:
                    seen.add(k)
                    out.append(part)
        return out[:16]
    if isinstance(value, str) and value.strip():
        return _split_compound_entry(value)[:16]
    return []


def _coerce_suggested_technique(raw: Any) -> Optional[Dict[str, Any]]:
    if isinstance(raw, str):
        name = _title_case_words(raw.strip(), max_len=120)
        if not name:
            return None
        return {
            "id": "",
            "name": name,
            "root_concept": "",
            "mechanism": "",
            "output": "",
            "limitation": "",
            "description": "",
            "cost": "",
            "requirements": "",
            "tags": [],
        }
    if not isinstance(raw, dict):
        return None
    name = _title_case_words(str(raw.get("name") or raw.get("id") or "").strip(), max_len=120)
    if not name:
        return None
    return {
        "id": str(raw.get("id") or "").strip(),
        "name": name,
        "root_concept": str(raw.get("root_concept") or "").strip(),
        "mechanism": str(raw.get("mechanism") or "").strip(),
        "output": str(raw.get("output") or "").strip(),
        "limitation": str(raw.get("limitation") or "").strip(),
        "description": str(raw.get("description") or "").strip(),
        "cost": str(raw.get("cost") or "").strip(),
        "requirements": str(raw.get("requirements") or "").strip(),
        "tags": _coerce_string_tags(raw.get("tags")),
    }


def _coerce_suggested_item(raw: Any) -> Optional[Dict[str, Any]]:
    if isinstance(raw, str):
        name = _title_case_words(raw.strip(), max_len=120)
        if not name:
            return None
        return {
            "id": "",
            "name": name,
            "description": "",
            "prompt_blurb": "",
            "slot": "",
            "effects": "",
            "tags": [],
            "stackable": True,
            "default_qty": 1,
        }
    if not isinstance(raw, dict):
        return None
    name = _title_case_words(str(raw.get("name") or raw.get("id") or "").strip(), max_len=120)
    if not name:
        return None
    stackable = raw.get("stackable")
    if stackable is None:
        stackable = True
    try:
        default_qty = max(1, int(raw.get("default_qty") or 1))
    except (TypeError, ValueError):
        default_qty = 1
    return {
        "id": str(raw.get("id") or "").strip(),
        "name": name,
        "description": str(raw.get("description") or "").strip(),
        "prompt_blurb": str(raw.get("prompt_blurb") or raw.get("ai_hint") or "").strip(),
        "slot": str(raw.get("slot") or "").strip(),
        "effects": str(raw.get("effects") or "").strip(),
        "tags": _coerce_string_tags(raw.get("tags")),
        "stackable": bool(stackable),
        "default_qty": default_qty,
    }


def _coerce_suggested_techniques_list(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for it in raw:
        row = _coerce_suggested_technique(it)
        if not row:
            continue
        key = row["name"].lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def _coerce_suggested_items_list(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for it in raw:
        row = _coerce_suggested_item(it)
        if not row:
            continue
        key = row["name"].lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def description_needs_root(desc: str) -> bool:
    body = str(desc or "").strip()
    if not body:
        return True
    upper = body.upper()
    return "ROOT." not in upper and "MECHANISM:" not in upper


def technique_has_structured_fields(row: Dict[str, Any]) -> bool:
    if not isinstance(row, dict):
        return False
    return any(str(row.get(k) or "").strip() for k in ("root_concept", "mechanism", "output", "limitation"))


def compile_technique_description(row: Dict[str, Any]) -> str:
    """Deterministic ROOT/MECHANISM/OUTPUT/LIMITATION assembly - no LLM."""
    name = str(row.get("name") or "").strip()
    existing = str(row.get("description") or "").strip()
    if existing and not description_needs_root(existing):
        return existing

    root = str(row.get("root_concept") or "").strip()
    mechanism = str(row.get("mechanism") or "").strip()
    output = str(row.get("output") or "").strip()
    limitation = str(row.get("limitation") or "").strip()
    cost = str(row.get("cost") or "").strip()

    if root or mechanism or output or limitation:
        parts: List[str] = []
        if root:
            parts.append(f"ROOT. {root}")
        else:
            parts.append(f"ROOT. {_title_case_words(name, max_len=120) or 'Technique'}.")
        if mechanism:
            parts.append(f"MECHANISM: {mechanism}")
        if output:
            parts.append(f"OUTPUT: {output}")
        lim = limitation or (f"{cost}." if cost else "")
        if lim:
            if lim.upper().startswith("LIMITATION:"):
                parts.append(lim)
            else:
                parts.append(f"LIMITATION: {lim}")
        return _sentence_case(" ".join(parts), max_len=2000)

    return ensure_root_description(name, existing, cost=cost)


def ensure_root_description(name: str, description: str, *, cost: str = "") -> str:
    desc = str(description or "").strip()
    if desc and not description_needs_root(desc):
        return desc
    label = _title_case_words(name, max_len=120) or "Technique"
    mech = desc or "Activated under standard combat conditions."
    limitation = f" LIMITATION: {cost.strip()}." if str(cost or "").strip() else ""
    return _sentence_case(f"ROOT. {label}. MECHANISM: {mech}.{limitation}", max_len=2000)


def technique_needs_enrichment(row: Dict[str, Any]) -> bool:
    """True only when provision would need a follow-up LLM (legacy enrich path)."""
    if not row:
        return True
    if technique_has_structured_fields(row):
        return False
    if not description_needs_root(str(row.get("description") or "")):
        return False
    return True


def item_needs_enrichment(row: Dict[str, Any]) -> bool:
    """True only when provision would need a follow-up LLM (legacy enrich path)."""
    if not row:
        return True
    if str(row.get("prompt_blurb") or "").strip() and str(row.get("slot") or "").strip():
        return False
    return not str(row.get("description") or "").strip()


def merge_technique_suggestion(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for key in ("name", "description", "cost", "requirements"):
        if not str(out.get(key) or "").strip() and str(patch.get(key) or "").strip():
            out[key] = str(patch[key]).strip()
    if not out.get("tags") and patch.get("tags"):
        out["tags"] = list(patch.get("tags") or [])
    return out


def merge_item_suggestion(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for key in ("name", "description", "prompt_blurb", "slot", "effects"):
        if not str(out.get(key) or "").strip() and str(patch.get(key) or "").strip():
            out[key] = str(patch[key]).strip()
    if not out.get("tags") and patch.get("tags"):
        out["tags"] = list(patch.get("tags") or [])
    return out


def run_world_analyst(seed: str, world_id: str, *, api_key_override: Optional[str] = None) -> Dict[str, Any]:
    tier = resolve_studio_tier(api_key_override)
    empty: Dict[str, Any] = {
        "world_draft": {},
        "lore_sections": [],
        "lore_chunks": [],
        "suggested_schema_fields": [],
        "suggested_techniques": [],
        "suggested_items": [],
    }
    if tier == "C":
        return empty

    preset_keys = ", ".join(PRESET_LORE_SECTION_KEYS)

    system = """You are a world-building extraction system for a tabletop / narrative RPG engine.
Return JSON only, no markdown fences, no commentary.
Infer simulation tone from prose even when not stated explicitly."""

    user = f'''Given this world description:
"{(seed or "")[:14000]}"

Extract a full world package. Return JSON only:
{{
  "world_draft": {{
    "suggested_world_name": "Short display title for the world",
    "intro_message": "One-sentence session opener in second person or neutral.",
    "system_directive": "What the engine simulates and must track (combat math, stats, tone).",
    "narrator_style": "How the narrator should write (genre, pacing, SFX, cynicism).",
    "forbidden_words": ["magic", "mana"],
    "terminology": {{
      "magic_system": "In-world label for powers (e.g. Video Game Physics)",
      "ultimate_move": "Label for big attacks (e.g. Special Attack)",
      "energy": "Label for resource stat (e.g. Willpower)"
    }},
    "mechanics": true,
    "lore": true,
    "system_math": {{
      "health_stat": "HP",
      "energy_stat": "Willpower",
      "base_max_health": 100,
      "base_max_energy": 100,
      "ability_tiers": [
        {{ "name": "Basic Move", "triggers": ["strike", "block"], "cost": 5, "cooldown": 0 }},
        {{ "name": "Special Attack", "triggers": ["glowing sword", "summon"], "cost": 40, "cooldown": 3 }}
      ]
    }}
  }},
  "lore_sections": [
    {{ "key": "setting", "text": "..." }},
    {{ "key": "factions", "text": "..." }},
    {{ "key": "physics_and_combat", "text": "..." }},
    {{ "key": "locations", "text": "..." }}
  ],
  "suggested_schema_fields": [{{ "name": "level", "type": "number", "values": [] }}],
  "suggested_techniques": [
    {{
      "id": "ember-lance",
      "name": "Ember Lance",
      "root_concept": "Short-range ash-rite strike.",
      "mechanism": "Channels ember-salt along a blade edge.",
      "output": "Piercing heat in a 2m line.",
      "limitation": "15 Stamina; fails without ember-salt.",
      "cost": "15 Stamina",
      "requirements": "Ember-salt on person",
      "tags": ["offensive", "ash-rite"]
    }}
  ],
  "suggested_items": [
    {{
      "id": "ember-salt-vial",
      "name": "Ember-salt vial",
      "description": "Refined volcanic salt; fuel for ash-rites.",
      "prompt_blurb": "Glass vial of glowing red salt.",
      "slot": "consumable",
      "effects": "Fuel for ash-rite techniques",
      "tags": ["reagent"],
      "stackable": true,
      "default_qty": 1
    }}
  ]
}}

Rules:
- world_draft: INFER everything - suggested_world_name, directive, narrator voice, terminology labels, stat names, ability_tiers, and forbidden_words from tone even when the prose never names them explicitly. forbidden_words: genre clichés that break the tone (e.g. "magic", "mana" in a video-game-logic modern city).
- lore_sections: split prose into RAG-ready sections. ALWAYS try these keys first when supported: {preset_keys}. snake_case only. Add other custom keys when needed. Never use subspace or the_glow as section keys - fold that content into physics, setting, or factions. Each text = 1–2 dense paragraphs.
- Do NOT return lore_chunks; use lore_sections only.
- suggested_schema_fields: per-character mechanical fields (level, band_affiliation), not pure flavor.
- suggested_techniques: structured objects (not bare strings). REQUIRED per entry: name, root_concept, mechanism, output, limitation, cost, requirements. Optional: id (kebab-case), tags. Do NOT bake a flat description string - the backend compiles ROOT/MECHANISM/OUTPUT/LIMITATION deterministically from those fields.
- suggested_items: structured objects. REQUIRED: name, slot, prompt_blurb (one clear sentence under 15 words), description (lore), effects. Optional: id, tags, stackable, default_qty.'''

    from engine.studio.world_analyst_schema import (
        WORLD_ANALYST_RESPONSE_SCHEMA,
        WORLD_ANALYST_SCHEMA_NAME,
    )

    max_tok = 6000 if tier == "A" else 3000
    parsed: Optional[Dict[str, Any]] = None
    for attempt in range(2):
        raw = _ask_architect(
            system,
            user[:12000],
            max_tokens=max_tok,
            api_key_override=api_key_override,
            json_schema=WORLD_ANALYST_RESPONSE_SCHEMA,
            json_schema_name=WORLD_ANALYST_SCHEMA_NAME,
            json_schema_strict=False,
        )
        parsed = _parse_json_response(raw)
        if parsed:
            break
        if attempt == 0:
            user = user + "\n\nYour previous reply was not valid JSON. Return ONLY the JSON object, complete and closed."

    seed_clean = str(seed or "").strip()
    fallback_draft = _coerce_world_draft(_fallback_world_draft(seed_clean)) if seed_clean else {}
    fallback_sections = _fallback_world_lore_sections(seed_clean) if seed_clean else []

    if not parsed:
        empty["world_draft"] = fallback_draft
        empty["lore_sections"] = fallback_sections
        empty["lore_chunks"] = [s["text"] for s in fallback_sections]
        return empty

    draft = _merge_world_draft(_coerce_world_draft(parsed), fallback_draft)
    empty["world_draft"] = draft
    sections = _coerce_lore_sections(parsed)
    if not sections:
        sections = fallback_sections
    elif fallback_sections and len(sections) == 1 and sections[0].get("key") == "setting":
        fb_setting = next((s for s in fallback_sections if s.get("key") == "setting"), None)
        if fb_setting and len(str(fb_setting.get("text") or "")) > len(str(sections[0].get("text") or "")):
            sections[0] = fb_setting
    empty["lore_sections"] = sections
    empty["lore_chunks"] = [s["text"] for s in sections]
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
    empty["suggested_techniques"] = _coerce_suggested_techniques_list(parsed.get("suggested_techniques"))
    empty["suggested_items"] = _coerce_suggested_items_list(parsed.get("suggested_items"))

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

    raw = _ask_architect(
        system,
        user[:4000],
        max_tokens=512 if tier == "A" else 400,
        api_key_override=api_key_override,
    )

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
    desc = parsed.get("description")
    if desc is not None and str(desc).strip():
        out["description"] = str(desc).strip()
    return out


def run_item_analyst(description: str, *, api_key_override: Optional[str] = None) -> Dict[str, Any]:
    """Extract structured item fields from a free-text description."""
    tier = resolve_studio_tier(api_key_override)
    empty: Dict[str, Any] = {
        "name": "",
        "description": "",
        "prompt_blurb": "",
        "slot": "",
        "effects": "",
        "tags": [],
    }
    if tier == "C":
        return empty

    system = """You are an item extraction system for a roleplay engine.
Return JSON only, no markdown fences, no commentary."""

    user = f'''Given this item description:
"{(description or "")[:6000]}"

Extract item data. Return JSON only:
{{
  "name": "...",
  "description": "...",
  "prompt_blurb": "One-line narrator hint when carried",
  "slot": "weapon|consumable|armor|key|passive|vehicle|...",
  "effects": "Mechanical notes",
  "tags": ["..."]
}}'''

    raw = _ask_architect(
        system,
        user[:4000],
        max_tokens=512 if tier == "A" else 400,
        api_key_override=api_key_override,
    )

    parsed = _parse_json_response(raw)
    if not parsed:
        return empty

    out = dict(empty)
    for k in ("name", "description", "prompt_blurb", "slot", "effects"):
        v = parsed.get(k)
        if v is not None and str(v).strip():
            out[k] = str(v).strip()
    out["tags"] = _coerce_string_tags(parsed.get("tags"))
    return out
