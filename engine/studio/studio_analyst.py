"""
Studio LLM extraction: character / world seeds → JSON.
Tier A: Groq (API key). Tier B: Ollama local. Tier C: empty structure, no error.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Tuple

ArchitectProgressFn = Optional[Callable[[Dict[str, Any]], None]]

_EXTRACT_PROGRESS_MESSAGES = (
    "Assembling world…",
    "Extracting locations…",
    "Drafting characters…",
    "Cataloging items and techniques…",
    "Writing lore sections…",
)


from engine.card_ingestor import _import_json_object
from engine.pronouns import pronouns_of
from engine.text_format import normalize_opening_message

def resolve_studio_tier(api_key_override: Optional[str] = None) -> str:
    """A: a hosted model, B: one on this machine (short prompt), C: nobody to ask.

    Follows the model the player picked for Architect, whichever provider that is.
    """
    from engine.llm_router import _provider_configured, get_routing_config
    from engine.llm_router.cooldowns import is_local_provider

    chain = get_routing_config().get("architect")
    for choice in chain.assignments if chain else []:
        if _provider_configured(choice.provider, {"api_key": api_key_override}):
            return "B" if is_local_provider(choice.provider) else "A"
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
    return explicit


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


def _resolve_architect_seed(seed: str) -> Tuple[str, str]:
    """Expand https links. A failed fetch returns an error and must not reach the model."""
    from engine.studio.seed_fetch import expand_seed_urls, extract_seed_urls

    raw = str(seed or "")
    if not extract_seed_urls(raw):
        return raw, ""
    expanded = expand_seed_urls(raw)
    if expanded.get("blocked") or not expanded.get("fetched_any"):
        fetches = expanded.get("fetches") or []
        errs = [str(row.get("error") or "").strip() for row in fetches if not row.get("ok")]
        msg = " ".join(err for err in errs if err) or "Could not fetch. Paste the page."
        return "", msg
    return str(expanded.get("seed") or ""), ""


def run_character_analyst(
    seed: str,
    world_id: Optional[str],
    schema_fields: List[str],
    *,
    api_key_override: Optional[str] = None,
) -> Dict[str, Any]:
    seed, seed_error = _resolve_architect_seed(seed)
    tier = resolve_studio_tier(api_key_override)
    empty = {
        "name": "",
        "pronouns": "",
        "appearance": "",
        "personality": "",
        "speaking_style": "",
        "background": "",
        "first_message": "",
        "example_dialogue": "",
        "world_fields": {},
        "suggested_relationships": [],
    }
    if seed_error:
        empty["seed_error"] = seed_error
        return empty

    schema_fmt = ", ".join(schema_fields) if schema_fields else "(none)"
    from engine.context.prompt_system import get_prose_craft_authoring_prompt

    craft = get_prose_craft_authoring_prompt().strip()
    system_a = (
        "You turn an author's description into a character an author could have written by hand.\n"
        "Return JSON only, no markdown fences, no commentary.\n"
        "You may write any character field the author could write.\n"
        "Keep their facts. Add only what follows from what they wrote.\n\n"
        f"{craft}"
    )

    user_a = f'''Given this character description:
"{(seed or "")[:14000]}"

Extract a character definition (identity, voice, appearance, relationships only — no inventory, techniques, goals, or enemies). Return JSON only:
{{
  "name": "...",
  "pronouns": "she/her, he/him, they/them or others, as the description uses them. Empty when it does not.",
  "appearance": "Physical look: build, clothing, hair, scars, gear visible on the body.",
  "personality": "...",
  "speaking_style": "...",
  "background": "...",
  "first_message": "opening message the character sends",
  "example_dialogue": "<START>\\n{{{{user}}}}: hi\\n{{{{char}}}}: [response]",
  "world_fields": {{ }},
  "suggested_relationships": [{{ "predicate": "...", "object": "..." }}]
}}

World schema fields to extract (only if clearly present in the description; omit unknown keys in world_fields):
{schema_fmt}

Grounding rules:
- Fill every field an author could fill for this character: name, appearance, personality, speaking style, background, an opening line, world fields that are present, and relationships that are stated.
- Do not add a past, a relationship, a place, or a trait the description does not contain or directly imply.
- Do not extract inventory, items, techniques, abilities, goals, or enemies — those are authored separately.
- Use concise, concrete relationship labels for suggested_relationships (examples: "Begrudging Girlfriend", "Older Brother", "Sworn Rival"), not sentence fragments.
- Only include suggested_relationships when a relationship is stated or unmistakable from the description.
- Only include example_dialogue when sample dialogue is present in the description.
- If first_message is not written out, write an in-character opener from the traits that are present, with brief action prose and speech.
- For first_message: mixed plain prose and quoted spoken lines only (no *asterisk* action wrappers). Never wrap the entire first_message in outer quotation marks.
- When writing first_message or example_dialogue, follow PROSE CRAFT above.'''

    system_b = (
        "Extract character fields as JSON only. Be concise.\n\n" + craft
    )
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
        "pronouns",
        "appearance",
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

    out["name"] = _title_case_words(out["name"], max_len=120)
    out["pronouns"] = pronouns_of(out)
    out["appearance"] = _sentence_case(out["appearance"], max_len=2000)
    out["personality"] = _sentence_case(out["personality"], max_len=1200)
    out["speaking_style"] = _sentence_case(out["speaking_style"], max_len=800)
    out["background"] = _sentence_case(out["background"], max_len=3000)
    out["first_message"] = normalize_opening_message(out["first_message"], max_len=420)

    return out


# Keys mirrored in LoreSectionsEditor + frontend worldImport PRESET_LORE_KEYS.
PRESET_LORE_SECTION_KEYS = (
    "setting",
    "factions",
    "physics",
    "physics_and_combat",
    "combat",
)

# Not preset lore section ids - fold prose into physics / rules sections instead.
_DISALLOWED_LORE_SECTION_KEYS = frozenset({"subspace", "the_glow"})
# Structured elsewhere (locations.json, item catalog) — never prose lore sections.
_DEPRECATED_LORE_SECTION_KEYS = frozenset({"locations", "items_and_inventory"})


def _author_notes_fallback(seed: str) -> bool:
    """Short notes can backfill a draft. A fetched article must not be pasted into lore."""
    text = str(seed or "").strip()
    return bool(text) and len(text) <= 1800


def _locations_from_prose(text: str) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    for line in str(text or "").splitlines():
        cleaned = re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", line).strip()
        if not cleaned:
            continue
        parts = re.split(r"\s+(?:—|–|:)\s+|\s+-\s+", cleaned, maxsplit=1)
        name = parts[0].strip()
        desc = parts[1].strip() if len(parts) > 1 else ""
        if not name or len(name) > 120:
            continue
        rows.append({"name": name, "parent": "", "description": desc[:500]})
    return rows


def _architect_progress(on_progress: ArchitectProgressFn, event: Dict[str, Any]) -> None:
    if not on_progress:
        return
    try:
        on_progress(event)
    except Exception:
        pass


def _dedupe_location_names(rows: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Drop shorter names contained in a longer place (New Vegas vs New Vegas Strip)."""
    ordered = sorted(rows, key=lambda row: len(str(row.get("name") or "")), reverse=True)
    kept: List[Dict[str, str]] = []
    kept_names: List[str] = []
    for row in ordered:
        name = str(row.get("name") or "").strip()
        folded = name.casefold()
        if not folded:
            continue
        if any(folded != other and folded in other for other in kept_names):
            continue
        replace = [other for other in kept_names if other != folded and other in folded]
        if replace:
            kept = [r for r in kept if str(r.get("name") or "").strip().casefold() not in replace]
            kept_names = [str(r.get("name") or "").strip().casefold() for r in kept]
        kept.append(row)
        kept_names.append(folded)
        if len(kept) >= 12:
            break
    return kept


def _collapse_physics_lore_sections(sections: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """One combat/rules block — not physics, combat, and physics_and_combat together."""
    by_key = {str(row.get("key") or ""): row for row in sections if str(row.get("key") or "")}
    if "physics_and_combat" in by_key:
        return [row for row in sections if str(row.get("key") or "") not in ("physics", "combat")]
    if "physics" in by_key and "combat" in by_key:
        merged = "\n\n".join(
            part for part in (
                str(by_key["physics"].get("text") or "").strip(),
                str(by_key["combat"].get("text") or "").strip(),
            ) if part
        )
        out = [row for row in sections if str(row.get("key") or "") not in ("physics", "combat")]
        out.append({"key": "physics_and_combat", "text": merged})
        return out
    return sections


def _coerce_suggested_locations(parsed: Dict[str, Any]) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    raw = parsed.get("suggested_locations")
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                name = item.strip()
                if name:
                    rows.append({"name": name[:120], "parent": "", "description": ""})
                continue
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            rows.append({
                "name": name[:120],
                "parent": str(item.get("parent") or "").strip()[:120],
                "description": str(item.get("description") or "").strip()[:500],
            })
    for section in parsed.get("lore_sections") or []:
        if isinstance(section, dict) and str(section.get("key") or "").strip() == "locations":
            rows.extend(_locations_from_prose(section.get("text") or ""))
    seen = set()
    unique: List[Dict[str, str]] = []
    for row in rows:
        key = row["name"].lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return _dedupe_location_names(unique)


def _coerce_suggested_characters(raw: Any) -> List[Dict[str, str]]:
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, str]] = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        out.append({
            "name": name[:120],
            "pronouns": pronouns_of(item),
            "appearance": str(item.get("appearance") or "").strip()[:600],
            "personality": str(item.get("personality") or "").strip()[:400],
            "speaking_style": str(item.get("speaking_style") or "").strip()[:300],
            "background": str(item.get("background") or "").strip()[:800],
        })
        if len(out) >= 8:
            break
    return out


def _sanitize_lore_sections(rows: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Merge disallowed section keys (e.g. from example prose) into physics."""
    extras: List[str] = []
    cleaned: List[Dict[str, str]] = []
    for row in rows:
        k = row.get("key") or ""
        if k in _DEPRECATED_LORE_SECTION_KEYS:
            continue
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
        if not k or not body or k in seen or k in _DEPRECATED_LORE_SECTION_KEYS:
            return
        if k not in PRESET_LORE_SECTION_KEYS and k not in _DISALLOWED_LORE_SECTION_KEYS:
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
        return _collapse_physics_lore_sections(_sanitize_lore_sections(rows))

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
    return _collapse_physics_lore_sections(_sanitize_lore_sections(rows))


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
        "narrator_style": "",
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


def item_needs_enrichment(row: Dict[str, Any]) -> bool:
    """True only when provision would need a follow-up LLM (legacy enrich path)."""
    if not row:
        return True
    if str(row.get("prompt_blurb") or "").strip() and str(row.get("slot") or "").strip():
        return False
    return not str(row.get("description") or "").strip()


def merge_technique_suggestion(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for key in ("name", "description", "cost", "requirements", "root_concept", "mechanism", "output", "limitation"):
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


def _page_batches(pages: List[Dict[str, str]], *, max_chars: int = 10000) -> List[List[Dict[str, str]]]:
    batches: List[List[Dict[str, str]]] = []
    current: List[Dict[str, str]] = []
    size = 0
    for page in pages:
        text = str(page.get("text") or "")
        if current and size + len(text) > max_chars:
            batches.append(current)
            current = []
            size = 0
        current.append(page)
        size += len(text)
    if current:
        batches.append(current)
    return batches


def _join_pages(pages: List[Dict[str, str]]) -> str:
    blocks = []
    for page in pages:
        title = str(page.get("title") or "").strip()
        text = str(page.get("text") or "").strip()
        if not text:
            continue
        blocks.append(f"## {title}\n\n{text}" if title else text)
    return "\n\n".join(blocks)


_MULTI_NAME_RE = re.compile(r"\b[A-Z][a-zA-Z'’\-]+(?:\s+[A-Z][a-zA-Z'’\-]+){1,3}")
_SINGLE_NAME_RE = re.compile(r"\b[A-Z][a-zA-Z'’\-]+\b")
_NAME_STOP = frozenset({
    "The", "A", "An", "Of", "And", "In", "On", "For", "To", "From", "With", "By",
})
_NAME_ALLOW = frozenset({"hp", "mp", "energy", "stamina", "mana"})
# Ordinary sentence words. Invented proper names such as Eldoria are not in this set.
_COMMON_CAPS = frozenset({
    "After", "Before", "During", "When", "While", "Where", "Then", "There",
    "These", "Those", "This", "That", "They", "Their", "She", "Her", "His",
    "Him", "He", "It", "Its", "We", "You", "Your", "Our", "But", "Or", "If",
    "So", "As", "At", "Into", "Over", "Under", "Across", "Through", "Without",
    "Within", "Upon", "About", "Above", "Below", "Between", "Among", "Because",
    "Since", "Until", "Although", "Though", "However", "Meanwhile", "Later",
    "Once", "Here", "Now", "People", "Magic", "Mages", "Mage", "Spell", "Spells",
    "World", "Power", "Powers", "Battle", "Combat", "War", "Time", "Years",
    "Most", "Many", "Some", "Other", "Another", "Every", "Each", "Both", "All",
    "One", "Two", "First", "Last", "New", "Old", "Great", "Long", "Young",
    "Ancient", "Northern", "Southern", "Eastern", "Western",
})


def _corpus_blob(pages: List[Dict[str, str]]) -> str:
    parts = []
    for page in pages:
        parts.append(str(page.get("title") or ""))
        parts.append(str(page.get("text") or ""))
    return "\n".join(parts).casefold()


def _name_attested(name: str, corpus: str) -> bool:
    token = str(name or "").strip()
    if len(token) < 2:
        return False
    return token.casefold() in corpus


def _unattested_names(text: str, corpus: str) -> List[str]:
    """Proper names the crawl never contained.

    Multi-word titles (Arcane Pulse, Era Meteor Shower) and uncommon single
    capitals (Eldoria) count. Ordinary sentence words do not, so a paragraph
    that only uses names from the crawl is kept.
    """
    raw = str(text or "")
    bad: List[str] = []
    seen: set[str] = set()
    covered: List[Tuple[int, int]] = []

    def _keep(token: str) -> None:
        folded = token.casefold()
        if folded in seen or folded in corpus or folded in _NAME_ALLOW:
            return
        seen.add(folded)
        bad.append(token)

    for match in _MULTI_NAME_RE.finditer(raw):
        covered.append(match.span())
        token = " ".join(part for part in match.group().split() if part not in _NAME_STOP).strip()
        if len(token) < 4:
            continue
        _keep(token)
    for match in _SINGLE_NAME_RE.finditer(raw):
        if any(start <= match.start() < end for start, end in covered):
            continue
        token = match.group()
        if len(token) < 4 or token in _NAME_STOP or token in _COMMON_CAPS:
            continue
        _keep(token)
    return bad


# Wiki category labels and gear buckets. A page can mention them without them being a thing.
_GENERIC_ENTITY_NAMES = frozenset({
    "apparel", "chem", "chems", "implant", "implants", "armor", "armour",
    "weapon", "weapons", "ammo", "ammunition", "consumable", "consumables",
    "companion", "companions", "perk", "perks", "quest", "quests",
    "skill book", "skill books", "aid", "junk", "misc", "miscellaneous",
    "item", "items", "ability", "abilities",
    "object", "developer", "publisher", "platform", "genre", "system",
    "edition", "feature", "expansion", "scenario", "game", "designer",
    "composer", "engine", "series", "director", "writer", "producer",
    "programmer", "artist", "release date", "release", "modes", "mode",
    "distributor", "based on", "media type",
})
_META_PHRASES = (
    "you are a world builder",
    "extracting lore",
    "world-building extraction",
    "players can",
    "the player",
    "player can",
    "prototype build",
    "cut content",
    "this article",
    "this page",
)
_PROSE_STOP = frozenset({
    "that", "this", "with", "from", "have", "been", "were", "they", "their",
    "which", "when", "where", "what", "into", "over", "under", "also", "such",
    "than", "then", "them", "some", "more", "most", "only", "just", "like",
    "used", "using", "does", "each", "other", "about", "after", "before",
    "still", "very", "your", "there", "here", "would", "could", "should",
    "while", "because", "through", "between", "against", "within", "without",
})
_SUPPORT_RATIO = 0.6


def _content_tokens(text: str) -> List[str]:
    return [
        token for token in re.findall(r"[a-z0-9']+", str(text or "").casefold())
        if len(token) > 3 and token not in _PROSE_STOP
    ]


def _has_meta_phrase(text: str) -> bool:
    folded = str(text or "").casefold()
    return any(phrase in folded for phrase in _META_PHRASES)


def _best_page_text(name: str, pages: List[Dict[str, str]]) -> str:
    """The page that is about this name, else the page that mentions it most."""
    folded = str(name or "").strip().casefold()
    if not folded:
        return ""
    titled = ""
    mention = ""
    mention_count = 0
    for page in pages:
        title = str(page.get("title") or "")
        text = str(page.get("text") or "")
        blob = f"{title}\n{text}"
        if folded in title.casefold():
            if len(blob) > len(titled):
                titled = blob
            continue
        count = text.casefold().count(folded)
        if count > mention_count:
            mention_count = count
            mention = blob
    return titled or mention


def _prose_supported(prose: str, support: str) -> bool:
    """True when this sentence is carried by one page, not by words gathered from the whole crawl."""
    raw = str(prose or "").strip()
    if not raw:
        return True
    if _has_meta_phrase(raw):
        return False
    body = str(support or "")
    if not body:
        return False
    if _unattested_names(raw, body.casefold()):
        return False
    tokens = _content_tokens(raw)
    if not tokens:
        return raw.casefold() in body.casefold()
    folded = body.casefold()
    hits = sum(1 for token in tokens if token in folded)
    return (hits / len(tokens)) >= _SUPPORT_RATIO


def _clear_unsupported_fields(row: Dict[str, Any], keys: Tuple[str, ...], support: str) -> Dict[str, Any]:
    out = dict(row)
    for key in keys:
        if not _prose_supported(str(out.get(key) or ""), support):
            out[key] = ""
    return out


def _is_generic_entity_name(name: str) -> bool:
    return str(name or "").strip().casefold() in _GENERIC_ENTITY_NAMES


def _relocate_companion_items(package: Dict[str, Any]) -> None:
    """A companion is a character. The item list is for carried objects."""
    items: List[Dict[str, Any]] = []
    characters = [dict(row) for row in (package.get("suggested_characters") or []) if isinstance(row, dict)]
    known = {str(row.get("name") or "").strip().casefold() for row in characters}
    for row in package.get("suggested_items") or []:
        if not isinstance(row, dict):
            continue
        slot = str(row.get("slot") or "").strip().casefold()
        if slot != "companion":
            items.append(row)
            continue
        name = str(row.get("name") or "").strip()
        if name and name.casefold() not in known:
            characters.append({
                "name": name,
                "appearance": "",
                "personality": "",
                "speaking_style": "",
                "background": str(row.get("description") or row.get("prompt_blurb") or "").strip(),
            })
            known.add(name.casefold())
    package["suggested_items"] = items
    package["suggested_characters"] = characters


def _supported_sentences(text: str, pages: List[Dict[str, str]]) -> str:
    kept: List[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", str(text or "").strip()):
        sentence = sentence.strip()
        if not sentence:
            continue
        if any(_prose_supported(sentence, f"{page.get('title') or ''}\n{page.get('text') or ''}") for page in pages):
            kept.append(sentence)
    return " ".join(kept).strip()


def _ground_world_package(package: Dict[str, Any], pages: List[Dict[str, str]]) -> Dict[str, Any]:
    """Drop names the crawl never contained, and prose a single page does not support."""
    corpus = _corpus_blob(pages)
    draft = package.get("world_draft") if isinstance(package.get("world_draft"), dict) else {}
    for key in ("suggested_world_name", "intro_message", "system_directive", "narrator_style"):
        value = str(draft.get(key) or "")
        if _unattested_names(value, corpus) or not any(
            _prose_supported(value, f"{page.get('title') or ''}\n{page.get('text') or ''}")
            for page in pages
        ):
            draft[key] = ""
    package["world_draft"] = draft
    package["suggested_techniques"] = [
        row for row in (package.get("suggested_techniques") or [])
        if _name_attested(str(row.get("name") or ""), corpus)
        and not _is_generic_entity_name(str(row.get("name") or ""))
    ]
    package["suggested_items"] = [
        row for row in (package.get("suggested_items") or [])
        if _name_attested(str(row.get("name") or ""), corpus)
        and not _is_generic_entity_name(str(row.get("name") or ""))
    ]
    package["suggested_locations"] = [
        row for row in (package.get("suggested_locations") or [])
        if _name_attested(str(row.get("name") or ""), corpus)
        and not _is_generic_entity_name(str(row.get("name") or ""))
    ]
    package["suggested_characters"] = [
        row for row in (package.get("suggested_characters") or [])
        if _name_attested(str(row.get("name") or ""), corpus)
        and not _is_generic_entity_name(str(row.get("name") or ""))
    ]
    package["suggested_schema_fields"] = [
        row for row in (package.get("suggested_schema_fields") or [])
        if _name_attested(str(row.get("name") or ""), corpus)
        and not _is_generic_entity_name(str(row.get("name") or ""))
    ]
    _relocate_companion_items(package)
    technique_keys = (
        "description", "root_concept", "mechanism", "output", "limitation", "cost", "requirements",
    )
    package["suggested_techniques"] = [
        _clear_unsupported_fields(row, technique_keys, _best_page_text(str(row.get("name") or ""), pages))
        for row in package["suggested_techniques"]
        if isinstance(row, dict)
    ]
    package["suggested_items"] = [
        _clear_unsupported_fields(
            row,
            ("description", "prompt_blurb", "effects", "slot"),
            _best_page_text(str(row.get("name") or ""), pages),
        )
        for row in package["suggested_items"]
        if isinstance(row, dict)
    ]
    package["suggested_locations"] = [
        _clear_unsupported_fields(
            row,
            ("description", "parent"),
            _best_page_text(str(row.get("name") or ""), pages),
        )
        for row in package["suggested_locations"]
        if isinstance(row, dict)
    ]
    package["suggested_characters"] = [
        _clear_unsupported_fields(
            row,
            ("appearance", "personality", "speaking_style", "background"),
            _best_page_text(str(row.get("name") or ""), pages),
        )
        for row in package["suggested_characters"]
        if isinstance(row, dict)
    ]
    sections = []
    for section in package.get("lore_sections") or []:
        if not isinstance(section, dict):
            continue
        text = _supported_sentences(str(section.get("text") or ""), pages)
        if not text or _unattested_names(text, corpus):
            continue
        sections.append({"key": section.get("key") or "", "text": text})
    package["lore_sections"] = sections
    package["lore_chunks"] = [str(section.get("text") or "") for section in sections]
    return package


def _merge_world_packages(packages: List[Dict[str, Any]]) -> Dict[str, Any]:
    merged: Dict[str, Any] = {
        "world_draft": {},
        "lore_sections": [],
        "lore_chunks": [],
        "suggested_schema_fields": [],
        "suggested_techniques": [],
        "suggested_items": [],
        "suggested_locations": [],
        "suggested_characters": [],
    }
    draft: Dict[str, Any] = {}
    lore: Dict[str, str] = {}
    for package in packages:
        incoming = package.get("world_draft") if isinstance(package.get("world_draft"), dict) else {}
        for key, value in incoming.items():
            if key not in draft or draft.get(key) in ("", [], {}, None):
                draft[key] = value
        for section in package.get("lore_sections") or []:
            key = str(section.get("key") or "")
            text = str(section.get("text") or "")
            if key and len(text) > len(lore.get(key) or ""):
                lore[key] = text
        for field in (
            "suggested_schema_fields",
            "suggested_techniques",
            "suggested_items",
            "suggested_locations",
            "suggested_characters",
        ):
            merged[field].extend(package.get(field) or [])
    merged["world_draft"] = draft
    merged["lore_sections"] = [{"key": key, "text": text} for key, text in lore.items()]
    merged["lore_chunks"] = [text for text in lore.values()]
    merged["suggested_techniques"] = _coerce_suggested_techniques_list(merged["suggested_techniques"])
    merged["suggested_items"] = _coerce_suggested_items_list(merged["suggested_items"])
    merged["suggested_locations"] = _coerce_suggested_locations({"suggested_locations": merged["suggested_locations"]})
    merged["suggested_characters"] = _coerce_suggested_characters(merged["suggested_characters"])
    merged["suggested_schema_fields"] = _coerce_schema_fields(merged["suggested_schema_fields"])
    merged["lore_sections"] = _collapse_physics_lore_sections(merged["lore_sections"])
    merged["lore_chunks"] = [str(section.get("text") or "") for section in merged["lore_sections"]]
    return merged


def _coerce_schema_fields(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    clean: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for it in raw:
        if not isinstance(it, dict):
            continue
        nm = str(it.get("name") or "").strip()
        if not nm or _is_generic_entity_name(nm):
            continue
        key = nm.casefold()
        if key in seen:
            continue
        seen.add(key)
        typ = str(it.get("type") or "text").strip().lower()
        if typ not in ("text", "number", "enum", "list"):
            typ = "text"
        vals = it.get("values")
        if not isinstance(vals, list):
            vals = []
        clean.append({"name": nm, "type": typ, "values": [str(x) for x in vals if str(x).strip()]})
    return clean


def _package_from_parsed(parsed: Dict[str, Any]) -> Dict[str, Any]:
    sections = _coerce_lore_sections(parsed)
    return {
        "world_draft": _coerce_world_draft(parsed),
        "lore_sections": sections,
        "lore_chunks": [str(section.get("text") or "") for section in sections],
        "suggested_schema_fields": _coerce_schema_fields(parsed.get("suggested_schema_fields")),
        "suggested_techniques": _coerce_suggested_techniques_list(parsed.get("suggested_techniques")),
        "suggested_items": _coerce_suggested_items_list(parsed.get("suggested_items")),
        "suggested_locations": _coerce_suggested_locations(parsed),
        "suggested_characters": _coerce_suggested_characters(parsed.get("suggested_characters")),
    }


def _seed_author_guidance(seed: str) -> str:
    """Non-URL text the author typed beside a link (scope, era, focus)."""
    from engine.studio.seed_fetch import extract_seed_urls

    text = str(seed or "")
    for url in extract_seed_urls(text):
        text = text.replace(url, " ")
    return re.sub(r"\s+", " ", text).strip()


def _ask_world_json(
    source: str,
    system: str,
    preset_keys: str,
    max_tok: int,
    api_key_override: Optional[str],
    *,
    guidance: str = "",
) -> Optional[Dict[str, Any]]:
    from engine.studio.world_analyst_schema import (
        WORLD_ANALYST_RESPONSE_SCHEMA,
        WORLD_ANALYST_SCHEMA_NAME,
    )

    guide = str(guidance or "").strip()
    guide_block = ""
    if guide:
        guide_block = f'''AUTHOR GUIDANCE (scope and emphasis only; not a source of names):
"""
{guide[:2000]}
"""

'''
    user = f'''{guide_block}SOURCE MATERIAL (only names that appear here are allowed):
"""
{(source or "")[:12000]}
"""

Return JSON only. Extract what this excerpt actually states. Leave a field empty rather than guess.
Rules:
- Prefer people, places, and eras the AUTHOR GUIDANCE asks for when those names appear in the source.
- Every technique, item, location, and character name must appear in the source. Guidance must not invent names. If this excerpt has none, return empty arrays.
- Do not emit a category label or a wiki infobox label as a thing. Apparel, Chem, Genre, Publisher, Developer, Platform, Edition, Expansion, and Scenario are not schema fields, items, or techniques.
- suggested_schema_fields are in-world stats a character would have, such as a skill or a faction. Never publication data.
- People, robots that travel with someone, and other companions are suggested_characters, never suggested_items.
- A description may only restate the page that is about that name. Do not borrow a place, person, or event from a different page. Do not mention prototypes, cut content, or what the player does.
- lore_sections keys ONLY: {preset_keys}. Each sentence must be true of one page in the excerpt. Drop a section rather than stitch pages together.
- suggested_techniques: fill name, description, cost, root_concept, mechanism, output, limitation, and requirements strictly from what that page explicitly states; leave unstated fields empty.
- intro_message, narrator_style, and system_directive: fill only when the source states them in-world; otherwise leave empty.
- suggested_items: concrete carried objects named in the source (keep people, companions, physical traits, and category labels out of items).
- suggested_locations and suggested_characters are only people and places named in the source.
'''
    for attempt in range(2):
        raw = _ask_architect(
            system,
            user,
            max_tokens=max_tok,
            api_key_override=api_key_override,
            json_schema=WORLD_ANALYST_RESPONSE_SCHEMA,
            json_schema_name=WORLD_ANALYST_SCHEMA_NAME,
            json_schema_strict=False,
        )
        parsed = _parse_json_response(raw)
        if parsed:
            return parsed
        if attempt == 0:
            user += "\n\nYour previous reply was not valid JSON. Return ONLY the JSON object."
    return None


def run_world_analyst(
    seed: str,
    world_id: Optional[str] = None,
    *,
    api_key_override: Optional[str] = None,
    on_progress: ArchitectProgressFn = None,
) -> Dict[str, Any]:
    # world_id is optional context for Studio callers; extraction is seed-driven.
    from engine.studio.seed_fetch import crawl_url, extract_seed_urls

    tier = resolve_studio_tier(api_key_override)
    empty: Dict[str, Any] = {
        "world_draft": {},
        "lore_sections": [],
        "lore_chunks": [],
        "suggested_schema_fields": [],
        "suggested_techniques": [],
        "suggested_items": [],
        "suggested_locations": [],
        "suggested_characters": [],
    }
    crawled_pages: List[Dict[str, str]] = []
    urls = extract_seed_urls(seed)
    guidance = _seed_author_guidance(seed) if urls else ""
    _architect_progress(on_progress, {"phase": "start", "message": "Starting Architect…"})
    if urls:
        errors: List[str] = []
        for url in urls:
            _architect_progress(on_progress, {"phase": "crawl", "message": "Crawling wiki…", "url": url})
            crawled = crawl_url(url, on_progress=on_progress, guidance=guidance)
            if not crawled.get("ok"):
                errors.append(str(crawled.get("error") or "Could not fetch. Paste the page."))
            else:
                crawled_pages.extend(crawled.get("pages") or [])
        if errors or not crawled_pages:
            empty["seed_error"] = " ".join(err for err in errors if err) or "Could not fetch. Paste the page."
            return empty
    else:
        seed, seed_error = _resolve_architect_seed(seed)
        if seed_error:
            empty["seed_error"] = seed_error
            return empty
    if tier == "C":
        return empty
    sources = [_join_pages(batch) for batch in _page_batches(crawled_pages)] if crawled_pages else [seed]

    from engine.context.prompt_system import get_prose_craft_authoring_prompt

    preset_keys = ", ".join(PRESET_LORE_SECTION_KEYS)
    if crawled_pages:
        system = (
            "You extract a world package from source pages. Return JSON only, no markdown fences.\n"
            "Copy facts the pages state. Do not invent a description, a cost, or a relationship.\n"
            "Leave a field empty rather than guess. Stay close to the page's own wording.\n"
            "Do not write a narrator role about extracting, world-building, or the player.\n"
        )
    else:
        craft = get_prose_craft_authoring_prompt().strip()
        system = (
            "You turn an author's description into a playable world package.\n"
            "Return JSON only, no markdown fences, no commentary.\n"
            "You may write any field the author could write.\n"
            "Keep their names, places, and facts. Do not invent a different setting.\n"
            "Add only what follows from what they wrote.\n\n"
            f"{craft}"
        )

    if crawled_pages:
        max_tok = 8000 if tier == "A" else 4000
        packages = []
        total_batches = len(sources)
        for index, batch_text in enumerate(sources):
            _architect_progress(on_progress, {
                "phase": "extract",
                "message": _EXTRACT_PROGRESS_MESSAGES[index % len(_EXTRACT_PROGRESS_MESSAGES)],
                "batch": index + 1,
                "total": total_batches,
            })
            parsed_batch = _ask_world_json(
                batch_text,
                system,
                preset_keys,
                max_tok,
                api_key_override,
                guidance=guidance,
            )
            if parsed_batch:
                packages.append(_package_from_parsed(parsed_batch))
        if not packages:
            return empty
        _architect_progress(on_progress, {"phase": "ground", "message": "Checking names against source…"})
        return _ground_world_package(_merge_world_packages(packages), crawled_pages)

    source = (seed or "")[:12000]
    user = f'''SOURCE MATERIAL (authoritative; convert it, do not paste it back):
"""
{source}
"""

Extract a playable world package from the SOURCE MATERIAL only. Return JSON only:
{{
  "world_draft": {{
    "suggested_world_name": "Short display title taken from the source when possible",
    "intro_message": "One-sentence session opener in second person or neutral.",
    "system_directive": "Narrator orders: what the engine simulates and must track, plus how to write (genre, pacing, voice).",
    "narrator_style": "",
    "forbidden_words": [],
    "terminology": {{
      "magic_system": "In-world label for powers if the source has one; else empty",
      "ultimate_move": "Label for big attacks if the source has one; else empty",
      "energy": "Label for resource stat if the source has one; else empty"
    }},
    "mechanics": true,
    "lore": true,
    "system_math": {{
      "health_stat": "HP",
      "energy_stat": "Energy",
      "base_max_health": 100,
      "base_max_energy": 100,
      "ability_tiers": []
    }}
  }},
  "lore_sections": [
    {{ "key": "setting", "text": "..." }},
    {{ "key": "factions", "text": "..." }},
    {{ "key": "physics_and_combat", "text": "..." }}
  ],
  "suggested_schema_fields": [],
  "suggested_techniques": [
    {{
      "name": "Ability name copied from the source",
      "description": "What it is, how it is used, the effect, and the limit.",
      "root_concept": "The move in this world's own terms.",
      "mechanism": "How it is performed.",
      "output": "The concrete effect.",
      "limitation": "Cost, range, or condition.",
      "cost": "Resource amount",
      "requirements": "What must be true to use it",
      "tags": []
    }}
  ],
  "suggested_items": [],
  "suggested_locations": [
    {{ "name": "Place name from the source", "parent": "Containing place or empty", "description": "What a person finds there." }}
  ],
  "suggested_characters": [
    {{ "name": "Person from the source", "pronouns": "as the source uses them, or empty", "appearance": "", "personality": "", "speaking_style": "", "background": "Playable history, not the whole article." }}
  ]
}}

Rules:
- You may fill every field an author can fill: world name, opening line, narrator orders, narrator style, forbidden words, terminology, stat names, lore, schema fields, techniques, items, locations, and characters.
- The source is the world. Do not replace it with a different setting, and do not add a proper name the source did not give you.
- Write what logic requires. If the source names a power but not its cost, state the cost in that world's own terms. If a person is named with a manner, write their voice. If a city burns its dead, the lore can say fire is the burial rite. Leave a field empty when nothing in the source decides it.
- Do not invent a second culture, a surprise villain, or a place that exists only to fill a list.
- Cover the source. Every named place, person, power, and object that matters should appear, with the fields an author would fill for it.
- When writing system_directive or narrator_style, follow PROSE CRAFT above so the narrator brief uses direct, positive craft language.
- lore_sections: ONLY these keys: {preset_keys}. No other keys. Never use locations, items, character traits, appearance, or title notes as section keys — those belong in locations, items, and characters. Each text is 1–2 dense paragraphs. Forbidden words are only clichés that would break THIS source.
- Do NOT return lore_chunks.
- suggested_locations: every distinct place the source names that someone could travel to. Fill the description from the source and from what that place must be, given the rest.
- suggested_characters: the named people. Fill appearance, personality, speaking style, and a short background from the source and from what those traits imply.
- suggested_schema_fields: stats and labels a character would track in this world. Not publication data, and not flavor notes.
- suggested_techniques: one full card per named ability. Fill description, root_concept, mechanism, output, limitation, cost, and requirements when the source or plain logic decides them. Do not invent a new ability name. Optional: id (kebab-case), tags.
- suggested_items: objects the source names. Fill slot, prompt_blurb, description, and effects the same way. Never emit hair, eyes, clothing-as-flavor, or personality as an item.'''

    from engine.studio.world_analyst_schema import (
        WORLD_ANALYST_RESPONSE_SCHEMA,
        WORLD_ANALYST_SCHEMA_NAME,
    )

    max_tok = 8000 if tier == "A" else 4000
    _architect_progress(on_progress, {"phase": "extract", "message": "Assembling world…", "batch": 1, "total": 1})
    parsed: Optional[Dict[str, Any]] = None
    for attempt in range(2):
        raw = _ask_architect(
            system,
            user,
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
    notes = _author_notes_fallback(seed_clean)
    fallback_draft = _coerce_world_draft(_fallback_world_draft(seed_clean)) if notes else {}
    fallback_sections = _fallback_world_lore_sections(seed_clean) if notes else []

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
    empty["suggested_schema_fields"] = _coerce_schema_fields(parsed.get("suggested_schema_fields"))
    empty["suggested_techniques"] = _coerce_suggested_techniques_list(parsed.get("suggested_techniques"))
    empty["suggested_items"] = _coerce_suggested_items_list(parsed.get("suggested_items"))
    empty["suggested_locations"] = _coerce_suggested_locations(parsed)
    empty["suggested_characters"] = _coerce_suggested_characters(parsed.get("suggested_characters"))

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


def run_status_analyst(description: str, *, api_key_override: Optional[str] = None) -> Dict[str, Any]:
    """Extract structured status-effect fields from a free-text description."""
    tier = resolve_studio_tier(api_key_override)
    empty: Dict[str, Any] = {
        "name": "",
        "description": "",
        "tags": [],
    }
    if tier == "C":
        return empty

    system = """You are a status-effect extraction system for a roleplay engine.
Return JSON only, no markdown fences, no commentary.
Keep description short (flavor for hover tips), not a full character bio."""

    user = f'''Given this status effect description:
"{(description or "")[:6000]}"

Extract status data. Return JSON only:
{{
  "name": "...",
  "description": "Short flavor of how it feels / looks in play",
  "tags": ["..."]
}}'''

    raw = _ask_architect(
        system,
        user[:4000],
        max_tokens=400 if tier == "A" else 320,
        api_key_override=api_key_override,
    )

    parsed = _parse_json_response(raw)
    if not parsed:
        return empty

    out = dict(empty)
    for k in ("name", "description"):
        v = parsed.get(k)
        if v is not None and str(v).strip():
            out[k] = str(v).strip()
    out["tags"] = _coerce_string_tags(parsed.get("tags"))
    return out
