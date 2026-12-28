"""Shared RP message conventions for prompts and ingest."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional

from engine.user_input_segments import (
    DEFAULT_PROSE_MARKERS,
    _escape_xml_text,
    compose_prose_markers_prompt_block,
    format_segments_for_prompt,
    neutralize_prompt_markup,
    normalize_prose_markers,
    parse_user_input_segments,
    prose_markers_fingerprint,
    segments_have_markup,
    user_body_for_play,
)

logger = logging.getLogger(__name__)

PROSE_MARKERS_TASK = "prose_markers"

# Generated from app-wide markers; kept as a name tests/docs may still import.
MESSAGE_FORMAT_PROMPT_BLOCK = compose_prose_markers_prompt_block(DEFAULT_PROSE_MARKERS)

PROSE_FORMATS = ("asterisk", "novel", "script")
DEFAULT_PROSE_FORMAT = "asterisk"


def normalize_prose_format(raw: Any) -> str:
    v = str(raw or "").strip().lower()
    if v in PROSE_FORMATS:
        return v
    return DEFAULT_PROSE_FORMAT


def prefix_player_content_for_prompt(content: str, player_label: str) -> str:
    """Prefix player history/action with display label; strip legacy ``User:`` tags."""
    text = str(content or "").strip()
    if not text:
        return ""
    label = str(player_label or "").strip()
    if not label:
        return text
    if text.lower().startswith("user:"):
        text = text[5:].lstrip()
    label_prefix = f"{label}:"
    if text.lower().startswith(label_prefix.lower()):
        return text
    return f"{label}: {text}"


_LEDGER_BLOCK_RE = re.compile(r"\s*<ledger>.*?</ledger>", re.DOTALL | re.IGNORECASE)


def without_ledger_block(text: str) -> str:
    """``<history>`` keeps each closed ledger as a format example. A quote must not:
    its rows are what was true that turn, and the live ledger may say otherwise."""
    return _LEDGER_BLOCK_RE.sub("", str(text or ""))


def format_episodic_turn_content(player_label: str, user_input: str, narration: str) -> str:
    """Role-tagged episodic line for memory retrieval (display label, not ``User``)."""
    user = str(user_input or "").strip()
    narr = without_ledger_block(narration).strip()
    if user:
        player_line = prefix_player_content_for_prompt(user, player_label)
        return f"{player_line}\nNarrator: {narr}" if narr else player_line
    return f"Narrator: {narr}" if narr else ""


def format_analyst_turn_message(
    player_label: str,
    user_input: str,
    narration: str,
    *,
    intent_plan: str = "",
    context: Optional[Dict[str, Any]] = None,
    diagnostics: Optional[Dict[str, Any]] = None,
) -> str:
    """Analyst ingest — enriched with canonical frame when ``context`` is provided."""
    if context is not None:
        from engine.analyst.context import assemble_analyst_turn_message

        return assemble_analyst_turn_message(
            player_label,
            user_input,
            narration,
            intent_plan=intent_plan,
            context=context,
            diagnostics=diagnostics,
        )
    user = str(user_input or "").strip()
    narr = str(narration or "").strip()
    intent = str(intent_plan or "").strip()
    lines: list[str] = []
    if user:
        lines.append(prefix_player_content_for_prompt(user, player_label))
    if intent:
        lines.append(f"Intent: {intent}")
    if narr:
        lines.append(f"Narrator: {narr}")
    return "\n".join(lines)


def load_prose_markers() -> Dict[str, str]:
    """App-wide wrappers (SQLite ``model_config``), defaulting to ST-style signs."""
    try:
        from engine.model_config import _ensure_model_config_table, _get_db

        _ensure_model_config_table()
        conn = _get_db()
        try:
            row = conn.execute(
                "SELECT config_json FROM model_config WHERE task = ?",
                (PROSE_MARKERS_TASK,),
            ).fetchone()
        finally:
            conn.close()
        if row:
            data = json.loads(row["config_json"] or "{}")
            markers = normalize_prose_markers(data)
            from engine.user_input_segments import _LEGACY_DEFAULT_PROSE_MARKERS

            if markers == _LEGACY_DEFAULT_PROSE_MARKERS:
                return dict(DEFAULT_PROSE_MARKERS)
            return markers
    except Exception as exc:
        logger.warning("[prose_markers] Could not load: %s", exc)
    return dict(DEFAULT_PROSE_MARKERS)


def save_prose_markers(raw: Any) -> Dict[str, str]:
    """Persist app-wide wrappers and drop the narrator system-prompt cache."""
    markers = normalize_prose_markers(raw)
    payload = json.dumps(markers, ensure_ascii=False)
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
            (PROSE_MARKERS_TASK, payload),
        )
        conn.commit()
    finally:
        conn.close()
    try:
        from engine.context.runtime import _SYSTEM_PROMPT_CACHE

        _SYSTEM_PROMPT_CACHE.clear()
    except Exception:
        pass
    return markers


def format_user_action_for_prompt(
    speaker: str,
    raw: str,
    *,
    markers: Optional[Dict[str, str]] = None,
) -> str:
    """Embed the player's IC message; structured tags when markup is present.

    OOC is stripped here defensively; the pipeline also extracts it into
    ``context["_player_ooc"]`` for ``<player_directive>``.
    """
    from engine.ooc import format_ooc_user_action_placeholder, split_player_ooc

    table = normalize_prose_markers(markers if markers is not None else load_prose_markers())
    who = (speaker or "Player").strip() or "Player"
    ic, ooc = split_player_ooc(raw)
    body = user_body_for_play(ic, who, markers=table)
    if not body:
        if ooc:
            return format_ooc_user_action_placeholder(who)
        return f"{who}: (no input)"

    segments = parse_user_input_segments(body, table)
    if segments_have_markup(segments, body, table):
        return format_segments_for_prompt(who, segments, markers=table)
    return f"{who}: {_escape_xml_text(body)}"


_OPENING_QUOTE_RE = re.compile(
    r'[\u0022\u201c\u00ab]([^"\u201d\u00bb]*)[\u0022\u201d\u00bb]'
)
_WRAPPED_ASTERISK_RE = re.compile(r"\*([^*]+)\*")
_LONE_ASTERISK_LINE_RE = re.compile(r"(?m)^\s*\*\s*$")


def strip_orphan_asterisks(text: str) -> str:
    """Unwrap matched *pairs* and drop leftover orphan asterisks."""
    s = _LONE_ASTERISK_LINE_RE.sub("", str(text or ""))
    s = _WRAPPED_ASTERISK_RE.sub(r"\1", s)
    s = s.replace("*", "")
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def opening_message_to_panels(text: str, speaker: str) -> List[Dict[str, Any]]:
    """Split an ST/Chub first_mes blob into narration and dialogue panels.

    Quoted speech becomes dialogue (quote interior only). Attribution and
    asterisk action stay narration. ``subtype: opening`` is set on the first
    panel only.
    """
    raw = str(text or "").strip()
    if not raw:
        return []
    who = str(speaker or "Character").strip() or "Character"
    panels: List[Dict[str, Any]] = []
    pos = 0
    for match in _OPENING_QUOTE_RE.finditer(raw):
        before = strip_orphan_asterisks(raw[pos:match.start()])
        if before:
            panels.append({"type": "narration", "text": before})
        quote = str(match.group(1) or "").strip()
        if quote:
            panels.append({"type": "dialogue", "speaker": who, "text": quote})
        pos = match.end()
    rest = strip_orphan_asterisks(raw[pos:])
    if rest:
        panels.append({"type": "narration", "text": rest})
    if not panels:
        cleaned = strip_orphan_asterisks(raw)
        if cleaned:
            panels.append({"type": "narration", "text": cleaned})
    if panels:
        panels[0]["subtype"] = "opening"
    return panels

