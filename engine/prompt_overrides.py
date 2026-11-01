"""Host-local prose overrides for engine/prompts/library.yaml.

Shipped YAML stays the default. A stored string replaces that section, and a
stored empty string omits it. Format tails (reply tags, intent JSON, analyst
attribute keys) are not stored here; compilers append them.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, Dict, List, Optional, Tuple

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
        (("prose_craft_authoring", "Prose craft", ""),),
    ),
    (
        "clock",
        "Clock",
        (("time_elapsed_classifier", "Time skip", ""),),
    ),
)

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


def _empty_document() -> Dict[str, Any]:
    return {"revision": 0, "sections": {}}


def _normalize_document(raw: Any) -> Dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    sections_raw = data.get("sections") if isinstance(data.get("sections"), dict) else {}
    sections: Dict[str, str] = {}
    for key, value in sections_raw.items():
        if key in SECTION_IDS and isinstance(value, str):
            sections[key] = value.strip()
    try:
        revision = int(data.get("revision") or 0)
    except (TypeError, ValueError):
        revision = 0
    if revision < 0:
        revision = 0
    return {"revision": revision, "sections": sections}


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


def overrides_fingerprint() -> str:
    """Revision plus section hash, so a replaced database cannot reuse a cache entry."""
    doc = load_document()
    blob = json.dumps(doc["sections"], sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]
    return f"{int(doc['revision'])}:{digest}"


def section_is_customized(name: str) -> bool:
    return name in load_document()["sections"]


def shipped_section(name: str) -> str:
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
    stored = load_document()["sections"]
    if name not in stored:
        return shipped
    return str(stored[name])


def _clear_compiled_prompts() -> None:
    try:
        from engine.context.prompts.system import _SYSTEM_PROMPT_CACHE

        _SYSTEM_PROMPT_CACHE.clear()
    except Exception:
        pass


def _write(sections: Dict[str, str], previous: Dict[str, Any]) -> Dict[str, Any]:
    global _DOC_CACHE
    if sections == previous["sections"]:
        return previous
    revision = int(previous["revision"]) + 1
    doc = {"revision": revision, "sections": sections}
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


def save_section(name: str, text: Any) -> Dict[str, Any]:
    if name not in SECTION_IDS:
        raise ValueError("Unknown section")
    if not isinstance(text, str):
        raise ValueError("text must be a string")
    previous = load_document()
    incoming = text.strip()
    sections = dict(previous["sections"])
    if incoming == shipped_section(name).strip():
        sections.pop(name, None)
    else:
        sections[name] = incoming
    return _write(sections, previous)


def reset_section(name: str) -> Dict[str, Any]:
    if name not in SECTION_IDS:
        raise ValueError("Unknown section")
    previous = load_document()
    sections = dict(previous["sections"])
    sections.pop(name, None)
    return _write(sections, previous)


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


def public_payload() -> Dict[str, Any]:
    doc = load_document()
    stored = doc["sections"]
    sections: List[Dict[str, Any]] = []
    for group_id, group_label, rows in PROMPT_SECTION_GROUPS:
        for section_id, label, tail_id in rows:
            tail_label, tail_text = format_tail(tail_id)
            if section_id in stored:
                text = stored[section_id]
                customized = True
            else:
                text = shipped_section(section_id)
                customized = False
            sections.append(
                {
                    "id": section_id,
                    "label": label,
                    "group": group_label,
                    "group_id": group_id,
                    "text": text,
                    "customized": customized,
                    "format_tail": tail_text,
                    "format_tail_label": tail_label,
                }
            )
    return {"revision": int(doc["revision"]), "sections": sections}
