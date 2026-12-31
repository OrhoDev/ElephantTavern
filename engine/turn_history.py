"""Role-tagged turn history, POV-safe ingestion, and narration repetition detection."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Union

from engine.message_format import neutralize_prompt_markup, prefix_player_content_for_prompt

ROLE_PLAYER = "player"
ROLE_NARRATOR = "narrator"

HistoryEntry = Union[str, Dict[str, Any]]

PACING_DIRECTIVES = [
    "Pacing note: break the recent pattern with a fresh beat that answers the player's last line, shifts who speaks, or moves a decision forward.\n",
    "Pacing note: recent turns repeated staging, so lean on direct dialogue and clear consequence with at most one concrete detail from the room.\n",
    "Pacing note: refocus tightly on the player's action or question to advance relationships or reveal new information.\n",
]


def ingest_player_turn(user_input: str) -> Dict[str, str]:
    """Tag player input verbatim — no pronoun rewriting."""
    text = str(user_input or "").strip()
    return {"role": ROLE_PLAYER, "content": text}


def ingest_narrator_turn(narration: str) -> Dict[str, str]:
    """Tag narrator output for role-structured history, as the model wrote it."""
    text = str(narration or "").strip()
    return {"role": ROLE_NARRATOR, "content": text}


def _coerce_role(entry: HistoryEntry, index: int) -> str:
    if isinstance(entry, dict):
        role = str(entry.get("role") or "").strip().lower()
        if role in {ROLE_PLAYER, ROLE_NARRATOR}:
            return role
    return ROLE_PLAYER if index % 2 == 0 else ROLE_NARRATOR


def history_entry_content(entry: HistoryEntry, *, index: int = 0) -> str:
    """Plain text from a history row (legacy string or role-tagged dict)."""
    if isinstance(entry, dict):
        return str(entry.get("content") or "").strip()
    return str(entry or "").strip()


def history_entry_role(entry: HistoryEntry, *, index: int = 0) -> str:
    return _coerce_role(entry, index)


def normalize_history_entry(entry: HistoryEntry, *, index: int = 0) -> Dict[str, str]:
    role = history_entry_role(entry, index=index)
    content = history_entry_content(entry, index=index)
    return {"role": role, "content": content}


def _split_inline_screenplay(text: str) -> str:
    """Put ``Name: \"…\"`` onto its own line so the legacy normalizer can see it."""
    import re

    raw = str(text or "")
    # Collapsed regen / memory snippets keep screenplay mid-paragraph. Isolate
    # each Name: "quote" onto its own line (prose before/after on neighbors).
    return re.sub(
        r'(?<!\n)\s*([A-Za-z][A-Za-zÀ-ÿ\'\-]+(?:\s+[A-Za-z][A-Za-zÀ-ÿ\'\-]+){0,3}):\s*'
        r'(["“«])(.+?)(["”»])',
        r"\n\1: \2\3\4\n",
        raw,
    ).strip()


def history_narration_as_tagged_prose(text: str, active_roster: Optional[list] = None) -> str:
    """Replay leftover ``[[Name]]`` beats as roster speech tags for the live contract."""
    raw = str(text or "").strip()
    if not raw:
        return raw
    from engine.narration_panels.speaker_lines import (
        speaker_lines_to_tagged_prose,
        text_has_speaker_lines,
    )

    if text_has_speaker_lines(raw):
        return speaker_lines_to_tagged_prose(raw, active_roster)
    return raw


# Prompt structure. A prior reply may contain these words, and they must stay
# escaped. Speech tags are any other closed element.
_PROMPT_STRUCTURE_TAGS = frozenset({
    "narration",
    "scene_update",
    "present",
    "world_update",
    "analysis",
    "player_action",
    "narrator_response",
    "user_action",
    "turn_frame",
    "output_contract",
    "social_take",
    "social_stage",
    "ledger",
    "kernel_logic",
    "history",
    "now",
    "active_entities",
    "player_dialogue",
    "player_narration",
    "player_prose",
    "player_thought",
    "canon",
    "world_narrator_orders",
    "style_constraints",
    "protocol",
    "memory",
    "memory_context",
    "resolved_npc_actions",
    "voice_reference",
    "system",
    "assistant",
    "user",
    "thinking",
})

_SPEECH_SPAN_RE = re.compile(
    r"<\s*([^<>/][^<>]{0,80}?)\s*>(.*?)(?:</\s*\1\s*>|&?</\s*>)",
    re.IGNORECASE | re.DOTALL,
)

_SPEECH_LABEL_RE = re.compile(r"^[^\W\d_][^<>_/\"&=:;{}\[\]\n]{0,78}$")


# Wire tags the narrator must copy. Park them before speech reveal so they are
# not escaped like hostile prompt markup.
_WIRE_HISTORY_RE = re.compile(
    r"<\s*(ledger|scene_update|present)\b[^>]*>(.*?)</\s*\1\s*>",
    re.IGNORECASE | re.DOTALL,
)


def reveal_speech_tags_for_prompt(text: str) -> str:
    """Show roster speech tags and wire tags; escape every other angle bracket.

    Stored beats often close with ``</>``. The prompt shows ``</Display Name>``
    so the next reply copies the same close as scene, present, and ledger tags.
    Inner text is escaped, so a speech or ledger tag cannot carry a forged
    prompt tag. Closed ``<ledger>`` / ``<scene_update>`` / ``<present>`` blocks
    stay real tags so the model can imitate them.
    """
    raw = str(text or "")
    if "<" not in raw and ">" not in raw:
        return neutralize_prompt_markup(raw)
    held: List[str] = []

    def _park_wire(match: re.Match) -> str:
        tag = str(match.group(1) or "").strip().lower()
        inner = neutralize_prompt_markup(match.group(2))
        held.append(f"<{tag}>{inner}</{tag}>")
        return f"\0WIRE{len(held) - 1}\0"

    parked = _WIRE_HISTORY_RE.sub(_park_wire, raw)
    pieces: List[str] = []
    pos = 0
    for match in _SPEECH_SPAN_RE.finditer(parked):
        label = match.group(1).strip()
        if (
            not label
            or label.lower() in _PROMPT_STRUCTURE_TAGS
            or not _SPEECH_LABEL_RE.match(label)
        ):
            continue
        pieces.append(neutralize_prompt_markup(parked[pos : match.start()]))
        inner = neutralize_prompt_markup(match.group(2))
        pieces.append(f"<{label}>{inner}</{label}>")
        pos = match.end()
    pieces.append(neutralize_prompt_markup(parked[pos:]))
    shown = "".join(pieces)
    for index, block in enumerate(held):
        shown = shown.replace(f"\0WIRE{index}\0", block)
    return shown


_SPEECH_OPEN_RE = re.compile(r"<\s*([^<>/\n]{1,80}?)\s*>\s*")
_SPEECH_CLOSE_RE = re.compile(r"\s*(?:</[^<>\n]{0,80}>|&?</\s*>)")


def speech_tags_as_quotes(text: str) -> str:
    """``<Name>words</>`` as ``Name: "words"``, for a scene that is quoted as something past.

    Escaped, the tags read ``&lt;Name&gt;…&lt;/&gt;``, and a model copies that shape into its reply.
    A quote cut out of a scene may hold only one half of the pair.
    """

    def _open(match: re.Match) -> str:
        label = match.group(1)
        known = label.lower() in _PROMPT_STRUCTURE_TAGS or not _SPEECH_LABEL_RE.match(label)
        return match.group(0) if known else f'{label}: "'

    return _SPEECH_CLOSE_RE.sub(
        lambda m: '"' if m.group(0).strip().strip("&</>").strip().lower() not in _PROMPT_STRUCTURE_TAGS else m.group(0),
        _SPEECH_OPEN_RE.sub(_open, _WIRE_HISTORY_RE.sub("", str(text or ""))),
    )


def _player_history_for_prompt(content: str, label: str) -> str:
    """Replay a player row in the same tags as the current <user_action>.

    Quote and asterisk markers are already parsed. Leaving them in history
    teaches the narrator to write NPC speech as quotation marks.
    """
    from engine.user_input_segments import (
        format_segments_for_prompt,
        parse_user_input_segments,
        segments_have_markup,
    )

    body = str(content or "").strip()
    segments = parse_user_input_segments(body)
    if segments_have_markup(segments, body):
        who = neutralize_prompt_markup(label) if label else "You"
        return format_segments_for_prompt(who, segments)
    line = prefix_player_content_for_prompt(body, label) if label else body
    return neutralize_prompt_markup(line)


def history_narration_as_output_shape(text: str) -> str:
    """Show a stored screenplay turn as the marker JSON the narrator must emit next.

    History is written as ``Name: \"words\"`` for display and search. Replaying that
    shape teaches the model the format the output contract forbids. Structured
    prompts get the same ``narration`` + ``dialogue`` object instead.
    """
    import json

    raw = str(text or "").strip()
    if not raw or (raw.startswith("{") and '"narration"' in raw[:120]):
        return raw
    from engine.narration_panels.normalize_document import (
        narration_contains_legacy_dialogue_lines,
        normalize_structured_narration_document,
    )

    candidate = _split_inline_screenplay(raw)
    if not narration_contains_legacy_dialogue_lines(candidate):
        return raw
    doc = normalize_structured_narration_document({"narration": candidate, "dialogue": []})
    if not doc.get("dialogue"):
        return raw
    return json.dumps(
        {"narration": doc.get("narration") or "", "dialogue": doc.get("dialogue") or []},
        ensure_ascii=False,
        separators=(",", ":"),
    )


def history_epoch_keep_rows(cap: int, current: int) -> int:
    """Newest rows to keep after an epoch compact. Even, about half the cap."""
    try:
        cap_i = int(cap)
        cur = int(current)
    except (TypeError, ValueError):
        return 0
    if cap_i < 2 or cur <= cap_i:
        return cur
    half = max(2, cap_i // 2)
    keep = max(2, half - (half % 2))
    if keep >= cur:
        keep = max(2, cur - 2)
        keep = keep - (keep % 2)
        keep = max(2, keep)
    return keep


def compact_live_history(context: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Drop a chunk of oldest live history when over ``max_his_size``.

    Append-only between compacts so a byte-prefix cache can reuse the
    transcript. Dropped rows are not summarized; episodic SQLite still
    has them if they were committed. No-op when the list fits the cap.
    """
    if not isinstance(context, dict):
        return {"compacted": False, "reason": "no_context"}
    hist = context.get("history")
    if not isinstance(hist, list):
        return {"compacted": False, "reason": "no_history"}
    try:
        cap = int(context.get("max_his_size") or 0)
    except (TypeError, ValueError):
        cap = 0
    rows = len(hist)
    if cap < 2 or rows <= cap:
        debug = {"compacted": False, "rows": rows, "cap": cap, "reason": "within_cap"}
        context["_history_compact"] = debug
        return debug
    keep = history_epoch_keep_rows(cap, rows)
    if (
        history_entry_role(hist[-keep], index=rows - keep) == ROLE_NARRATOR
        and history_entry_role(hist[-keep - 1], index=rows - keep - 1) == ROLE_PLAYER
    ):
        keep += 1  # An opening or a Continue shifts the pairs. Keep the line with its reply.
    dropped = rows - keep
    context["history"] = hist[-keep:]
    # Starting-scenario oil lasts until history pushes the early session out.
    if str(context.get("starting_scenario") or "").strip():
        context["starting_scenario"] = ""
        context["starting_scenario_active"] = False
    debug = {
        "compacted": True,
        "dropped_rows": dropped,
        "kept_rows": keep,
        "cap": cap,
        "reason": "epoch",
    }
    context["_history_compact"] = debug
    return debug


def format_role_tagged_history(
    history: List[HistoryEntry],
    *,
    max_entries: Optional[int] = None,
    player_label: str = "",
    align_structured: bool = False,
    active_roster: Optional[list] = None,
) -> str:
    """Render history as alternating <player_action> / <narrator_response> blocks."""
    rows = list(history or [])
    if max_entries is not None and max_entries > 0:
        rows = rows[-max_entries:]

    if not rows:
        return "No previous actions."

    start = len(history or []) - len(rows)
    label = str(player_label or "").strip()
    blocks: List[str] = []
    for offset, raw in enumerate(rows):
        norm = normalize_history_entry(raw, index=start + offset)
        content = norm["content"]
        if not content:
            continue
        # Prior narration is model output replayed into a tagged block: untrusted data,
        # not instructions. Speech tags stay visible so the next reply can copy them.
        # Every other bracket is escaped, including inside a speech tag.
        if norm["role"] == ROLE_NARRATOR:
            if align_structured:
                content = history_narration_as_output_shape(content)
                shown = neutralize_prompt_markup(content)
            else:
                content = history_narration_as_tagged_prose(content, active_roster)
                if active_roster:
                    from engine.narration_panels.tagged_prose_repair import (
                        repair_tagged_narrator_raw,
                    )

                    content, _diag = repair_tagged_narrator_raw(content, list(active_roster))
                shown = reveal_speech_tags_for_prompt(content)
            blocks.append(f"<narrator_response>{shown}</narrator_response>")
        else:
            blocks.append(
                f"<player_action>{_player_history_for_prompt(content, label)}</player_action>"
            )
    return "\n".join(blocks) if blocks else "No previous actions."


def check_narration_repetition(
    history_list: List[HistoryEntry],
    *,
    window: int = 4,
    threshold: float = 0.6,
) -> bool:
    """True when consecutive narrator turns are highly similar (loop detection)."""
    narrator_turns = [
        history_entry_content(t, index=i)
        for i, t in enumerate(history_list or [])
        if history_entry_role(t, index=i) == ROLE_NARRATOR
    ][-window:]
    if len(narrator_turns) < 3:
        return False

    similarities = [
        SequenceMatcher(None, narrator_turns[i - 1], narrator_turns[i]).ratio()
        for i in range(1, len(narrator_turns))
    ]
    if not similarities:
        return False
    avg_similarity = sum(similarities) / len(similarities)
    return avg_similarity > threshold


def select_pacing_directive(context: Optional[dict] = None) -> str:
    """Rotate pacing directives so the model does not memorize one fixed string."""
    ctx = context or {}
    turn = int(ctx.get("turn_count") or 0)
    idx = turn % len(PACING_DIRECTIVES)
    return PACING_DIRECTIVES[idx]


def history_lines_for_budget(history: List[HistoryEntry]) -> List[str]:
    """Flatten role-tagged history for char-budget estimators."""
    return [
        history_entry_content(h, index=i)
        for i, h in enumerate(history or [])
        if history_entry_content(h, index=i)
    ]
