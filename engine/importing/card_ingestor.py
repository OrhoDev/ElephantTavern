"""SillyTavern card mapping, lorebook write, preview, and world scaffold helpers.

Persistence goes through ``engine.studio.studio_character_import`` (Studio library).
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Union

from engine.authoring import (
    WORLDS_DIR,
    create_world_bundle,
    slugify,
    validate_world_slug,
)
from engine.text_format import normalize_opening_message
from engine.card_parser import (
    PNG_SIGNATURE,
    merge_description_to_appearance_background,
    parse_card_source,
    preview_card as parser_preview_keys,
)

def _import_json_object(text: str) -> Optional[dict]:
    if not text:
        return None
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start : i + 1])
                except json.JSONDecodeError:
                    return None
    return None


def _provenance_from_envelope(envelope: Dict[str, Any], raw_card: Dict[str, Any]) -> str:
    spec = envelope.get("spec") or raw_card.get("spec")
    ver = envelope.get("spec_version") or raw_card.get("spec_version")
    if spec and ver:
        return f"{spec}_{ver}"
    if spec:
        return str(spec)
    if not envelope and "data" not in raw_card and (raw_card.get("name") or "").strip():
        return "character_card_v1"
    return "character_card_unknown"


_BRACKET_RE = re.compile(r"\[([^\[\]]+)\]", re.S)
_START_RE = re.compile(r"<\s*START\s*>", re.I)
_WPP_RE = re.compile(r"(?im)^\s*([A-Za-z][A-Za-z0-9 _'\-]{0,40})\(\s*([^)\n]{1,800})\)\s*$")
_QUOTE_RE = re.compile(r'"([^"]+)"|\'([^\']+)\'')

_PERSONALITY = ("personality", "persona", "traits", "temperament", "mind")
_BODY = ("body", "appearance", "looks", "features", "face", "hair", "eyes")
_CLOTHES = ("clothes", "clothing", "outfit", "wear", "dress")
_SPEECH = ("speech", "voice", "speaking", "dialogue")
_SCENARIO = ("scenario", "setting", "situation", "premise")


_STATED_RE = re.compile(r"(?im)^[\s\-*\[{]*(gender|sex|pronouns?)[\s*]*[:=(]+[\s*\"'(]*([^\n\"')\]}*;,+|.]{1,40})")


def stated_pronouns(description: str) -> Dict[str, str]:
    """``Gender: nonbinary`` or ``Pronouns("they/them")`` when the card has such a line.

    The narrator does not get the background, where the rest of a description goes.
    """
    found: Dict[str, str] = {}
    for label, value in _STATED_RE.findall(str(description or "")):
        key = "pronouns" if label.lower().startswith("pronoun") else "gender"
        if value.strip():
            found.setdefault(key, value.strip())
    return found


def empty_et_fields(char: Dict[str, Any]) -> List[str]:
    """Card fields that should have landed and are still blank.

    Speech, combat, and goals are not on a character card. A blank there
    is not a failed import.
    """
    missing: List[str] = []
    for key in ("appearance", "personality"):
        if not str(char.get(key) or "").strip():
            missing.append(key)
    return missing


def _label_key(label: str) -> str:
    key = re.sub(r"^[^a-z]+", "", str(label or "").strip().lower())
    key = re.sub(r"^.*'s\s+", "", key)
    return key.strip(" .:-")


def _bucket(label: str) -> str:
    key = _label_key(label)
    if not key:
        return ""
    if key == "genre" or key.startswith("genre"):
        return "genre"
    if key == "tags" or key == "tag" or key.startswith("tag"):
        return "tags"
    if "personality" in key or key in _PERSONALITY:
        return "personality"
    if any(word in key for word in _CLOTHES):
        return "clothes"
    if any(word in key for word in _BODY):
        return "appearance"
    if any(word in key for word in _SPEECH):
        return "speech"
    if key in _SCENARIO or any(word in key for word in _SCENARIO):
        return "scenario"
    return ""


def _items(raw: str) -> List[str]:
    text = str(raw or "").strip()
    quoted = [a or b for a, b in _QUOTE_RE.findall(text)]
    parts = quoted if quoted else re.split(r"\s*[+,;|]\s*", text)
    out: List[str] = []
    for part in parts:
        piece = re.sub(r"\s+", " ", part.strip().strip("\"'")).strip()
        if piece and piece.lower() not in {"and", "or", "+"}:
            out.append(piece)
    return out


def _sentence(items: List[str]) -> str:
    cleaned: List[str] = []
    seen = set()
    for item in items:
        piece = item.strip().rstrip(".")
        if not piece:
            continue
        key = piece.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(piece)
    if not cleaned:
        return ""
    first = cleaned[0]
    if first[0].islower():
        cleaned[0] = first[0].upper() + first[1:]
    return ", ".join(cleaned) + "."


def _unique_tags(tags: List[str]) -> List[str]:
    out: List[str] = []
    seen = set()
    for tag in tags:
        piece = str(tag or "").strip()
        if not piece:
            continue
        key = piece.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(piece)
    return out[:50]


def _parse_trailer(inner: str) -> Dict[str, Any]:
    genre: List[str] = []
    tags: List[str] = []
    scenario = ""
    for bit in (part.strip() for part in inner.split(";")):
        match = re.match(r"(?i)^(genre|tags?|scenario)\s*:\s*(.+)$", bit)
        if not match:
            continue
        kind = match.group(1).lower()
        value = match.group(2).strip()
        if kind == "genre":
            genre.extend(_items(value))
        elif kind.startswith("tag"):
            tags.extend(_items(value))
        else:
            scenario = value
    return {"genre": genre, "tags": tags, "scenario": scenario}


def unpack_card_description(description: str) -> Dict[str, Any]:
    """Pull personality, looks, sample talk, and the opening situation out of a description.

    SillyTavern cards often leave the dedicated fields empty and pack a
    Pygmalion / W++ sheet, a ``<START>`` sample, and a Genre/Tags/Scenario
    trailer into ``description``.
    """
    text = str(description or "").replace("\r\n", "\n").strip()
    empty: Dict[str, Any] = {
        "structured": False,
        "personality": "",
        "appearance": "",
        "speech": "",
        "scenario": "",
        "background": "",
        "example": "",
        "tags": [],
    }
    if not text:
        return empty

    chunks = _START_RE.split(text)
    head = chunks[0]
    examples = [chunk.strip() for chunk in chunks[1:] if chunk.strip()]
    buckets: Dict[str, List[str]] = {
        "personality": [],
        "appearance": [],
        "clothes": [],
        "speech": [],
    }
    tags: List[str] = []
    scenario_bits: List[str] = []
    consumed = False

    def take_bracket(inner: str) -> bool:
        nonlocal consumed
        body = inner.strip()
        if re.search(r"(?i)\bscenario\s*:", body) and (
            ";" in body or re.search(r"(?i)\b(genre|tags?)\s*:", body)
        ):
            trailer = _parse_trailer(body)
            tags.extend(trailer["genre"])
            tags.extend(trailer["tags"])
            if trailer["scenario"]:
                scenario_bits.append(trailer["scenario"])
            consumed = True
            return True
        match = re.match(r"([^:=]{1,80}?)\s*[=:]\s*(.+)", body, re.S)
        if not match:
            return False
        kind = _bucket(match.group(1))
        if not kind:
            return False
        value = match.group(2).strip()
        items = _items(value)
        if kind == "genre":
            tags.extend(items)
        elif kind == "tags":
            tags.extend(items)
        elif kind == "scenario":
            scenario_bits.append(value.strip("\"'"))
        else:
            buckets[kind].extend(items)
        consumed = True
        return True

    def strip_brackets(src: str) -> str:
        return _BRACKET_RE.sub(
            lambda match: " " if take_bracket(match.group(1)) else match.group(0),
            src,
        )

    head = strip_brackets(head)
    if examples:
        examples[-1] = strip_brackets(examples[-1]).strip()
        examples = [piece for piece in examples if piece]

    kept: List[str] = []
    for line in head.split("\n"):
        match = _WPP_RE.match(line.strip())
        kind = _bucket(match.group(1)) if match else ""
        wrapper = _label_key(match.group(1)) in {"character", "char"} if match else False
        if match and (kind or wrapper):
            consumed = True
            value = match.group(2).strip()
            items = _items(value.replace("+", ","))
            if kind == "genre":
                tags.extend(items)
            elif kind == "tags":
                tags.extend(items)
            elif kind == "scenario":
                scenario_bits.append(value.strip("\"'"))
            elif kind:
                buckets[kind].extend(items)
            continue
        kept.append(line)

    if examples:
        consumed = True
    if not consumed:
        return empty

    leftover = re.sub(r"[{}\[\]()]", " ", "\n".join(kept))
    leftover = re.sub(r"\s+", " ", leftover).strip(" .,")
    if len(leftover) < 12:
        leftover = ""

    scenario = " ".join(bit.strip() for bit in scenario_bits if bit.strip())
    if scenario and scenario[-1] not in ".!?":
        scenario += "."
    appearance = _sentence(buckets["appearance"] + buckets["clothes"])
    return {
        "structured": True,
        "personality": _sentence(buckets["personality"]),
        "appearance": appearance,
        "speech": _sentence(buckets["speech"]),
        "scenario": scenario,
        "background": leftover or scenario,
        "example": "\n\n".join(examples).strip(),
        "tags": _unique_tags(tags),
    }


def map_card_to_engine_character(norm: Dict[str, Any], warnings: List[str]) -> Dict[str, Any]:
    """Build ElephantTavern characters.json entry from normalized card fields."""
    envelope = norm.get("_envelope") or {}
    raw_card = norm.get("_raw_card") or {}

    name = (norm.get("name") or "").strip()
    description = norm.get("description") or ""
    personality = (norm.get("personality") or "").strip()
    scenario = (norm.get("scenario") or "").strip()
    first_mes = norm.get("first_mes") or norm.get("first_message") or ""
    mes_example = str(norm.get("mes_example") or "").strip()
    system_prompt = (norm.get("system_prompt") or "").strip()
    phi = (norm.get("post_history_instructions") or "").strip()
    tags = norm.get("tags") if isinstance(norm.get("tags"), list) else []
    creator = (norm.get("creator") or "").strip()
    char_ver = (norm.get("character_version") or "").strip()
    mined = unpack_card_description(description)
    speech_style = ""
    extra_tags: List[str] = []
    if mined["structured"]:
        appearance = mined["appearance"]
        background = (mined["background"] or "").strip()
        if not personality:
            personality = mined["personality"]
        # Leave scenario alone. A Genre/Tags/Scenario trailer is the
        # situation (kept on background). The scenario string is shown
        # as an opening line, and this card already has first_mes.
        if not mes_example:
            mes_example = mined["example"]
        speech_style = mined["speech"]
        extra_tags = list(mined["tags"])
    else:
        appearance, background_extra = merge_description_to_appearance_background(description)
        background = (background_extra or description or "").strip()

    imported_from = _provenance_from_envelope(envelope, raw_card)

    char: Dict[str, Any] = {
        "name": name,
        **stated_pronouns(description),
        "appearance": appearance,
        "background": background,
        "personality": personality,
        "speech_style": speech_style,
        "combat_behavior": "",
        "scenario": scenario,
        "first_message": normalize_opening_message(str(first_mes).strip()),
        "example_dialogue": mes_example,
        "mes_example": mes_example,
        "system_prompt": system_prompt,
        "post_history_instructions": phi,
        "tags": _unique_tags([str(t) for t in tags] + extra_tags),
        "creator": creator,
        "character_version": char_ver,
        "goals": [],
        "enemies": [],
        "base_techniques": [],
        "inventory": [],
        "imported_from": imported_from,
        "original_card": raw_card,
        "has_lorebook": False,
        "state": {
            "form": "base",
            "conditions": [],
            "unlocked_techniques": [],
            "relationships": {},
        },
    }

    alts = norm.get("alternate_greetings")
    starting_scenarios: List[Dict[str, str]] = []
    if isinstance(alts, list):
        for i, alt in enumerate(alts):
            text = str(alt or "").strip()
            if not text:
                continue
            starting_scenarios.append({"title": f"Greeting {i + 1}", "scenario": text})
    if starting_scenarios:
        char["starting_scenarios"] = starting_scenarios

    if char_ver:
        char["card_version"] = char_ver

    return char


def _parse_character_book_entries(character_book: Any, warnings: List[str]) -> List[Dict[str, Any]]:
    """
    Translate ST `character_book.entries` into our on-disk lorebook shape,
    preserving the ST activation knobs the NCE engine consumes: `constant`,
    `insertion_order` (camelCase tolerated), `group`, `comment`, and a stable
    `id` so authors editing a card don't churn NCE chunk identities.
    """
    if not character_book:
        return []
    if not isinstance(character_book, dict):
        warnings.append("character_book ignored (not an object)")
        return []
    entries_in = character_book.get("entries")
    if not isinstance(entries_in, list):
        warnings.append("character_book ignored (missing entries array)")
        return []
    out: List[Dict[str, Any]] = []
    for i, ent in enumerate(entries_in):
        if not isinstance(ent, dict):
            continue
        keys = ent.get("keys")
        if keys is None and ent.get("key") is not None:
            keys = [ent["key"]]
        if not isinstance(keys, list):
            keys = []
        keys = [str(k).strip() for k in keys if str(k).strip()]
        content = (ent.get("content") or "").strip()
        # Don't fall back to `comment` for content - comment is a title, not
        # body text; using it as content corrupts the NCE chunker.
        if not content:
            continue
        enabled = bool(ent.get("enabled", True))
        constant = bool(ent.get("constant", False))
        insertion_order_raw = ent.get("insertion_order")
        if insertion_order_raw is None:
            insertion_order_raw = ent.get("insertionOrder")
        try:
            insertion_order = int(insertion_order_raw) if insertion_order_raw is not None else 100
        except (TypeError, ValueError):
            insertion_order = 100
        out.append({
            "id": str(ent.get("id") or "").strip() or None,
            "keys": keys,
            "content": content,
            "enabled": enabled,
            "constant": constant,
            "insertion_order": insertion_order,
            "group": str(ent.get("group") or "").strip(),
            "comment": str(ent.get("comment") or "").strip(),
        })
    # Drop the optional id when missing so the NCE compiler can synthesise one.
    for o in out:
        if not o.get("id"):
            o.pop("id", None)
    return out


def _write_lorebook(world_id: str, char_id: str, entries: List[Dict[str, Any]]) -> None:
    world_dir = WORLDS_DIR / world_id
    lb_dir = world_dir / "lorebooks"
    lb_dir.mkdir(parents=True, exist_ok=True)
    from engine.atomic_io import write_json_atomic

    write_json_atomic(
        lb_dir / f"{char_id}.json", {"character_key": char_id, "entries": entries}
    )
    _recompile_nce_index(world_id)


def _recompile_nce_index(world_id: str) -> None:
    """Force NCE to rebuild its compiled index after a lorebook change so the
    next StateManager load sees the new entries without restarting the engine."""
    try:
        from engine.nce import NceEngine

        world_dir = WORLDS_DIR / world_id
        if not world_dir.is_dir():
            return
        NceEngine.persist_compiled_index(world_dir)
    except Exception:
        # Recompile is best-effort - fall through silently and let the next
        # StateManager load lazily rebuild via `is_stale`.
        pass


def _ensure_world_scaffold(world_id: str) -> None:
    world_dir = WORLDS_DIR / world_id
    if world_dir.is_dir() and (world_dir / "config.json").is_file():
        return
    if not validate_world_slug(world_id):
        raise ValueError(f"Invalid world_id slug: {world_id!r}")
    create_world_bundle(
        world_id,
        display_name=world_id.replace("-", " ").title(),
        system_directive=f"You are a narrative roleplay engine for {world_id}.",
        narrator_style="You are a clear, scene-focused narrator.",
        setting_blob=f"Setting for imported world `{world_id}`. Add world rules here.",
        world_json_key="setting",
    )


def preview_card(source: Union[bytes, str, dict], world_id: Optional[str] = None) -> Dict[str, Any]:
    """Parse and return preview dict without writing files."""
    summary = parser_preview_keys(source)
    norm = parse_card_source(source)
    warnings: List[str] = []
    mapped = map_card_to_engine_character(norm, warnings)
    cb = norm.get("character_book")
    lore_count = 0
    if isinstance(cb, dict) and isinstance(cb.get("entries"), list):
        lore_count = len([e for e in cb["entries"] if isinstance(e, dict)])
    alts = norm.get("alternate_greetings")
    alt_count = len(alts) if isinstance(alts, list) else 0
    png = isinstance(source, bytes) and source.startswith(PNG_SIGNATURE)
    planned_id = slugify((norm.get("name") or "").strip()) or "character"
    collision = False
    if world_id:
        from engine.studio.studio_character_import import _used_char_keys_world

        collision = planned_id in _used_char_keys_world(world_id)
    data_preview = {
        "name": norm.get("name"),
        "appearance_hint": (norm.get("description") or "")[:300],
        "personality": (norm.get("personality") or "")[:400],
        "scenario": (norm.get("scenario") or "")[:400],
        "first_mes": (norm.get("first_mes") or mapped.get("first_message") or "")[:400],
        "tags": norm.get("tags") or [],
        "has_character_book": bool(norm.get("character_book")),
        "lore_count": lore_count,
        "alternate_greeting_count": alt_count,
        "has_portrait": png,
        "spec": summary.get("spec"),
        "spec_version": summary.get("spec_version"),
        "planned_char_id": planned_id,
        "collision": collision,
        "empty_et_fields": empty_et_fields(mapped),
        "mapped_appearance": (mapped.get("appearance") or "")[:240],
        "mapped_background": (mapped.get("background") or "")[:240],
        "warnings": warnings,
    }
    raw = norm.get("_raw_card")
    if isinstance(raw, dict) and len(json.dumps(raw)) > 24000:
        data_preview["original_card_truncated"] = True
    return {"preview": data_preview, "envelope": norm.get("_envelope") or {}, "original_card": raw}
