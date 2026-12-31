"""Tuning sets: the player's own prompts, numbers and switches.

The shipped text stays the default. A stored string replaces that section, and a
stored empty string omits it. Format tails (reply tags, intent JSON, analyst
attribute keys) are not stored here; compilers append them. Numbers and switches
are listed in ``engine.tuning``.

The main set applies everywhere. More sets can be made, and a world, or all Talk
chats together, can use one of them instead. A set can be saved as a file.
"""

from __future__ import annotations

import hashlib
import copy
import json
import logging
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

PROMPT_OVERRIDES_TASK = "prompt_overrides"

# (group id, group label, (section id, label, tail id))
PROMPT_SECTION_GROUPS: Tuple[Tuple[str, str, Tuple[Tuple[str, str, str], ...]], ...] = (
    (
        "narrator",
        "Narrator",
        (
            ("kernel", "Kernel", "reply_tags"),
            ("style", "Style", "reply_tags"),
            ("combat", "Combat", "reply_tags"),
            ("dramatic", "Dramatic", "reply_tags"),
            ("social", "Social", "reply_tags"),
        ),
    ),
    (
        "planner",
        "Planner",
        (("decision", "Decision", "intent_json"),),
    ),
    (
        "analyst",
        "Analyst",
        (
            ("analyst_extractor", "Extractor", "attribute_keys"),
            ("analyst_mood_base", "Mood", "attribute_keys"),
            ("analyst_mood_combat_addon", "Combat mood", "attribute_keys"),
            ("analyst_validator", "Validator", ""),
        ),
    ),
    (
        "studio",
        "Studio",
        (
            ("prose_craft_authoring", "Prose craft", ""),
            ("rule_compiler", "World rules", ""),
        ),
    ),
    (
        "clock",
        "Clock",
        (("time_elapsed_classifier", "Time skip", ""),),
    ),
    (
        "memory",
        "Memory",
        (
            ("turn_notes", "Notes", ""),
            ("lasting_facts", "Lasting facts", ""),
            ("needed_facts", "Facts for a reply", ""),
            ("check_reply", "Is this right?", ""),
        ),
    ),
    (
        "world",
        "World",
        (
            ("goal_moves", "Goals over time", ""),
            ("storylines", "Storylines over time", ""),
            ("storyline_start", "New storylines", ""),
            ("world_event", "Off-screen events", ""),
            ("story_people", "New people", ""),
            ("secret_telling", "Who tells a secret", ""),
            ("skill_rolls", "When to roll dice", ""),
        ),
    ),
    (
        "player",
        "Writing help",
        (
            ("ask_narrator", "Ask the narrator", ""),
            ("suggest", "Suggested lines", ""),
            ("suggest_examples", "Suggestion examples", ""),
            ("liked_style", "Style from likes", ""),
        ),
    ),
)

# Prompts of single jobs live beside the job. Everything else is in library.yaml.
_IN_CODE = {
    "rule_compiler": "engine.rule_compiler:_COMPILE_SYSTEM",
    "turn_notes": "engine.memory.turn_notes:_SYSTEM",
    "lasting_facts": "engine.memory.lasting_facts:_SYSTEM",
    "needed_facts": "engine.memory.lasting_facts:_PICK_SYSTEM",
    "check_reply": "engine.memory.check_reply:_SYSTEM",
    "goal_moves": "engine.goal_moves:_SYSTEM",
    "storylines": "engine.storylines.moves:_SYSTEM",
    "storyline_start": "engine.storylines.moves:_START_SYSTEM",
    "world_event": "engine.world_events.run:_SYSTEM",
    "story_people": "engine.story_people:_SYSTEM",
    "secret_telling": "engine.secret_telling:_SYSTEM",
    "skill_rolls": "engine.skill_rolls:_SYSTEM",
    "ask_narrator": "engine.ask_narrator:_SYSTEM",
    "suggest": "engine.player_suggest:_SUGGEST_GUIDE",
    "suggest_examples": "engine.player_suggest:_SUGGEST_EXAMPLES",
    "liked_style": "engine.style_steering:SUMMARIZER_SYSTEM",
}

# Studio works on a world, not in one, so it always follows the main set.
_MAIN_ONLY = frozenset({"prose_craft_authoring", "rule_compiler"})

MAIN = ""
TALK = "talk"
FILE_FORMAT = "elephanttavern-tuning"
_MAX_TEXT = 20000
_MAX_SETS = 30

SECTION_IDS = tuple(
    section_id
    for _group_id, _group_label, sections in PROMPT_SECTION_GROUPS
    for section_id, _label, _tail in sections
)

TAIL_LABELS = {
    "reply_tags": "Reply tags",
    "intent_json": "Intent JSON",
    "attribute_keys": "Attribute keys",
}

NARRATOR_REPLY_TAGS = (
    "<prompt_tags>\n"
    "user_action, player_dialogue, player_narration, player_prose, player_thought, "
    "resolved_npc_actions, history\n"
    "</prompt_tags>"
)

# (cache token, document). Token is None when no row is stored.
_DOC_CACHE: Optional[Tuple[Optional[Tuple[Any, str]], Dict[str, Any]]] = None


# Which world is being played: "talk" for a Talk chat, "" for none. The API sets this.
_world_source: Callable[[], str] = lambda: ""


def set_world_source(source: Callable[[], str]) -> None:
    global _world_source
    _world_source = source


def _empty_document() -> Dict[str, Any]:
    return {"revision": 0, "sections": {}, "knobs": {}, "based": {}, "sets": {}, "worlds": {}}


def _text_hash(text: str) -> str:
    return hashlib.sha256(str(text).strip().encode("utf-8")).hexdigest()[:12]


def _clean_knobs(raw: Any) -> Dict[str, Any]:
    from engine.tuning import clean

    out = {}
    for key, value in (raw.items() if isinstance(raw, dict) else ()):
        try:
            out[str(key)] = clean(key, value)
        except ValueError:
            continue
    return out


def _clean_set(raw: Any) -> Dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    sections = data.get("sections") if isinstance(data.get("sections"), dict) else {}
    based = data.get("based") if isinstance(data.get("based"), dict) else {}
    kept = {k: v.strip() for k, v in sections.items() if k in SECTION_IDS and isinstance(v, str)}
    return {
        "sections": kept,
        "knobs": _clean_knobs(data.get("knobs")),
        "based": {k: str(v) for k, v in based.items() if k in kept},
    }


def _normalize_document(raw: Any) -> Dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    try:
        revision = max(0, int(data.get("revision") or 0))
    except (TypeError, ValueError):
        revision = 0
    sets = {
        str(key): {"name": str(row.get("name") or key)[:60], **_clean_set(row)}
        for key, row in (data.get("sets") if isinstance(data.get("sets"), dict) else {}).items()
        if isinstance(row, dict) and str(key)
    }
    worlds = data.get("worlds") if isinstance(data.get("worlds"), dict) else {}
    return {
        "revision": revision,
        **_clean_set(data),
        "sets": sets,
        "worlds": {str(w): str(k) for w, k in worlds.items() if str(k) in sets},
    }


def load_document() -> Dict[str, Any]:
    """Stored overrides. Missing row means every section uses the shipped prose."""
    global _DOC_CACHE
    try:
        from engine.model_config import _ensure_model_config_table, _get_db

        _ensure_model_config_table()
        conn = _get_db()
        try:
            row = conn.execute(
                "SELECT config_json, updated_at FROM model_config WHERE task = ?",
                (PROMPT_OVERRIDES_TASK,),
            ).fetchone()
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("[prompt_overrides] Could not load: %s", exc)
        return _empty_document()

    token: Optional[Tuple[Any, str]]
    if row is None:
        token = None
    else:
        token = (row["updated_at"], str(row["config_json"] or ""))
    if _DOC_CACHE is not None and _DOC_CACHE[0] == token:
        return _DOC_CACHE[1]
    if token is None:
        doc = _empty_document()
    else:
        try:
            doc = _normalize_document(json.loads(token[1] or "{}"))
        except json.JSONDecodeError:
            doc = _empty_document()
    _DOC_CACHE = (token, doc)
    return doc


def _set_in(doc: Dict[str, Any], set_id: str) -> Dict[str, Any]:
    if not set_id:
        return doc
    if set_id not in doc["sets"]:
        raise ValueError("That set does not exist any more.")
    return doc["sets"][set_id]


def active_set() -> Dict[str, Any]:
    """The set of the world being played, else the main one."""
    doc = load_document()
    if not doc["worlds"]:
        return doc
    try:
        world = str(_world_source() or "")
    except Exception:
        world = ""
    return doc["sets"].get(doc["worlds"].get(world, ""), doc)


def overrides_fingerprint() -> str:
    """Revision plus section hash, so a replaced database cannot reuse a cache entry."""
    blob = json.dumps(active_set()["sections"], sort_keys=True, ensure_ascii=False)
    return f"{int(load_document()['revision'])}:{hashlib.sha256(blob.encode('utf-8')).hexdigest()[:12]}"


def section_is_customized(name: str) -> bool:
    return name in active_set()["sections"]


def shipped_section(name: str) -> str:
    if name in _IN_CODE:
        from importlib import import_module

        module, _, attr = _IN_CODE[name].partition(":")
        return str(getattr(import_module(module), attr)).strip()
    from engine.context.prompts.system import _load_prompt_library

    lib = _load_prompt_library()
    block = lib.get(name) or {}
    if isinstance(block, dict):
        return str(block.get("content") or "").strip()
    return str(block or "").strip()


def resolve_section(name: str, shipped: str) -> str:
    """Effective prose. Unknown ids and missing keys keep ``shipped``."""
    if name not in SECTION_IDS:
        return shipped
    stored = (load_document() if name in _MAIN_ONLY else active_set())["sections"]
    if name not in stored:
        return shipped
    return str(stored[name])


def _clear_compiled_prompts() -> None:
    try:
        from engine.context.prompts.system import _SYSTEM_PROMPT_CACHE

        _SYSTEM_PROMPT_CACHE.clear()
    except Exception:
        pass


def _write(doc: Dict[str, Any], previous: Dict[str, Any]) -> Dict[str, Any]:
    global _DOC_CACHE
    if doc == previous:
        return previous
    doc = {**doc, "revision": int(previous["revision"]) + 1}
    payload = json.dumps(doc, ensure_ascii=False)
    from engine.model_config import _ensure_model_config_table, _get_db

    _ensure_model_config_table()
    conn = _get_db()
    try:
        conn.execute(
            """
            INSERT INTO model_config (task, config_json, updated_at)
            VALUES (?, ?, unixepoch())
            ON CONFLICT(task) DO UPDATE SET
                config_json = excluded.config_json,
                updated_at  = excluded.updated_at
            """,
            (PROMPT_OVERRIDES_TASK, payload),
        )
        conn.commit()
        row = conn.execute(
            "SELECT updated_at FROM model_config WHERE task = ?",
            (PROMPT_OVERRIDES_TASK,),
        ).fetchone()
    finally:
        conn.close()
    updated = row["updated_at"] if row is not None else None
    _DOC_CACHE = ((updated, payload), doc)
    _clear_compiled_prompts()
    return doc


def _change(change: Callable[[Dict[str, Any]], None]) -> Dict[str, Any]:
    previous = load_document()
    doc = copy.deepcopy(previous)
    change(doc)
    return _write(doc, previous)


def _put_section(row: Dict[str, Any], name: str, text: Optional[str]) -> None:
    shipped = shipped_section(name)
    row["sections"].pop(name, None)
    row["based"].pop(name, None)
    # A job without instructions is no use, so there an empty text means the shipped one.
    if text is None or text == shipped or (not text and name in _IN_CODE):
        return
    row["sections"][name] = text
    row["based"][name] = _text_hash(shipped)


def save_section(name: str, text: Any, set_id: str = MAIN) -> Dict[str, Any]:
    if name not in SECTION_IDS:
        raise ValueError("Unknown section")
    if not isinstance(text, str):
        raise ValueError("text must be a string")
    if len(text) > _MAX_TEXT:
        raise ValueError(f"That prompt is too long. {_MAX_TEXT} characters is the limit.")
    return _change(lambda doc: _put_section(_set_in(doc, set_id), name, text.strip()))


def reset_section(name: str, set_id: str = MAIN) -> Dict[str, Any]:
    if name not in SECTION_IDS:
        raise ValueError("Unknown section")
    return _change(lambda doc: _put_section(_set_in(doc, set_id), name, None))


def save_knob(knob_id: str, value: Any, set_id: str = MAIN) -> Dict[str, Any]:
    """``None`` goes back to the shipped value."""
    from engine.tuning import KNOBS, clean

    if knob_id not in {row.id for row in KNOBS}:
        raise ValueError("Unknown setting")
    kept = None if value is None else clean(knob_id, value)

    def change(doc: Dict[str, Any]) -> None:
        knobs = _set_in(doc, set_id)["knobs"]
        knobs.pop(knob_id, None)
        if kept is not None and kept != next(row.default for row in KNOBS if row.id == knob_id):
            knobs[knob_id] = kept

    return _change(change)


def _add_set(name: Any, content: Dict[str, Any]) -> str:
    label = " ".join(str(name or "").split())[:60]
    if not label:
        raise ValueError("Give the set a name.")
    made = ""

    def change(doc: Dict[str, Any]) -> None:
        nonlocal made
        if len(doc["sets"]) >= _MAX_SETS:
            raise ValueError(f"{_MAX_SETS} sets is the limit. Delete one first.")
        taken = {row["name"].lower() for row in doc["sets"].values()} | {"main"}
        final, n = label, 2
        while final.lower() in taken:
            final, n = f"{label} {n}", n + 1
        made = str(max([0, *(int(k) for k in doc["sets"] if k.isdigit())]) + 1)
        doc["sets"][made] = {"name": final, **copy.deepcopy(content)}

    _change(change)
    return made


def create_set(name: Any, copy_of: str = MAIN) -> str:
    """A new set that starts as a copy. Returns its id."""
    source = _set_in(load_document(), copy_of)
    return _add_set(name, {key: source[key] for key in ("sections", "knobs", "based")})


def rename_set(set_id: str, name: Any) -> None:
    label = " ".join(str(name or "").split())[:60]
    if not set_id or not label:
        raise ValueError("Give the set a name.")

    def change(doc: Dict[str, Any]) -> None:
        _set_in(doc, set_id)["name"] = label

    _change(change)


def delete_set(set_id: str) -> None:
    """Its worlds go back to the main set."""

    def change(doc: Dict[str, Any]) -> None:
        _set_in(doc, set_id)
        if not set_id:
            raise ValueError("The main set stays. Reset it instead.")
        del doc["sets"][set_id]
        doc["worlds"] = {w: k for w, k in doc["worlds"].items() if k != set_id}

    _change(change)


def clear_set(set_id: str = MAIN) -> None:
    """Everything back to the shipped texts and numbers."""

    def change(doc: Dict[str, Any]) -> None:
        _set_in(doc, set_id).update(sections={}, knobs={}, based={})

    _change(change)


def use_set(world_id: str, set_id: str) -> None:
    world = str(world_id or "").strip().lower()
    if not world:
        raise ValueError("Pick a world.")

    def change(doc: Dict[str, Any]) -> None:
        _set_in(doc, set_id)
        doc["worlds"].pop(world, None)
        if set_id:
            doc["worlds"][world] = set_id

    _change(change)


_TOKEN = re.compile(r"</?[A-Za-z_][\w:.-]*(?:\s[^<>]*)?>|\{[a-z_]+\}")


def export_set(set_id: str = MAIN) -> Dict[str, Any]:
    row = _set_in(load_document(), set_id)
    return {
        "format": FILE_FORMAT, "version": 1, "name": row.get("name") or "Main",
        "sections": row["sections"], "knobs": row["knobs"],
    }


def import_set(raw: Any) -> Tuple[str, List[str]]:
    """A file becomes a new set, never a change to one in use. Returns (id, prompts left out)."""
    if not isinstance(raw, dict) or raw.get("format") != FILE_FORMAT:
        raise ValueError("That is not a tuning file from ElephantTavern.")
    labels = {sid: f"{group}: {label}" for _g, group, rows in PROMPT_SECTION_GROUPS for sid, label, _t in rows}
    row = {"sections": {}, "knobs": _clean_knobs(raw.get("knobs")), "based": {}}
    left_out = []
    sections = raw.get("sections") if isinstance(raw.get("sections"), dict) else {}
    for name, text in sections.items():
        if name not in SECTION_IDS or not isinstance(text, str) or len(text) > _MAX_TEXT:
            left_out.append(labels.get(name, str(name)[:40]))
        elif text.strip() and _TOKEN.findall(text) != _TOKEN.findall(shipped_section(name)):
            left_out.append(labels[name])  # made for another version: the engine would miss a tag it needs
        else:
            _put_section(row, name, text.strip())
    return _add_set(raw.get("name") or "Loaded set", row), left_out


def format_tail(tail_id: str) -> Tuple[str, str]:
    """Return (label, text) for a locked contract. Empty when the section has none."""
    if not tail_id:
        return "", ""
    label = TAIL_LABELS.get(tail_id, "")
    if tail_id == "reply_tags":
        return label, NARRATOR_REPLY_TAGS
    if tail_id == "intent_json":
        from engine.intent_plan import intent_json_template_v2

        return label, intent_json_template_v2(()).strip()
    if tail_id == "attribute_keys":
        from engine.analyst.extract import ANALYST_ATTRIBUTE_KEYS

        return label, ANALYST_ATTRIBUTE_KEYS
    return "", ""


def public_payload(set_id: str = MAIN) -> Dict[str, Any]:
    from engine.tuning import public_knobs

    doc = load_document()
    row = _set_in(doc, set_id)
    stored = row["sections"]
    sections: List[Dict[str, Any]] = []
    for group_id, group_label, rows in PROMPT_SECTION_GROUPS:
        for section_id, label, tail_id in rows:
            if set_id and section_id in _MAIN_ONLY:
                continue
            tail_label, tail_text = format_tail(tail_id)
            shipped = shipped_section(section_id)
            based = row["based"].get(section_id)
            sections.append(
                {
                    "id": section_id,
                    "label": label,
                    "group": group_label,
                    "group_id": group_id,
                    "text": stored.get(section_id, shipped),
                    "shipped": shipped,
                    "customized": section_id in stored,
                    "original_changed": bool(section_id in stored and based and based != _text_hash(shipped)),
                    "format_tail": tail_text,
                    "format_tail_label": tail_label,
                }
            )
    return {
        "revision": int(doc["revision"]),
        "sections": sections,
        "knobs": public_knobs(row["knobs"]),
        "set": set_id,
        "sets": [{"id": MAIN, "name": "Main"}] + [{"id": key, "name": r["name"]} for key, r in doc["sets"].items()],
        "worlds": dict(doc["worlds"]),
    }
