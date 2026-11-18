"""Role-tagged turn history, POV-safe ingestion, and narration repetition detection."""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Union

from engine.message_format import neutralize_prompt_markup, prefix_player_content_for_prompt

ROLE_PLAYER = "player"
ROLE_NARRATOR = "narrator"

HistoryEntry = Union[str, Dict[str, Any]]

PACING_DIRECTIVES = [
    "[SYSTEM_DIRECTIVE: Narration is looping. Break the loop with a new story beat — "
    "answer the player's last line, change who speaks, or advance a decision. "
    "Do not pad with room inventory (clocks, floorboards, air, furniture).]",
    "[SYSTEM_DIRECTIVE: The last few turns repeated staging. Prefer dialogue and "
    "consequence over another tour of the space. One grounding detail max.]",
    "[SYSTEM_DIRECTIVE: Re-anchor on the player's question or action. Advance "
    "relationships or information; skip redundant posture/prop choreography.]",
]


def ingest_player_turn(user_input: str) -> Dict[str, str]:
    """Tag player input verbatim — no pronoun rewriting."""
    text = str(user_input or "").strip()
    return {"role": ROLE_PLAYER, "content": text}


def ingest_narrator_turn(narration: str) -> Dict[str, str]:
    """Tag narrator output for role-structured history."""
    from engine.narration_prose_lint import lint_narrator_prose

    cleaned, _diag = lint_narrator_prose(str(narration or "").strip())
    return {"role": ROLE_NARRATOR, "content": cleaned}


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


def history_narration_as_tagged_prose(text: str) -> str:
    """Replay leftover ``[[Name]]`` beats as ``<Name>words</>`` for the live contract."""
    raw = str(text or "").strip()
    if not raw:
        return raw
    from engine.narration_panels.speaker_lines import (
        speaker_lines_to_tagged_prose,
        text_has_speaker_lines,
    )

    if text_has_speaker_lines(raw):
        return speaker_lines_to_tagged_prose(raw)
    return raw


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
        # not instructions. Player rows arrive pre-escaped from the segment formatter,
        # but legacy plain rows do not, so both sides are neutralized here.
        if norm["role"] == ROLE_NARRATOR:
            if align_structured:
                content = history_narration_as_output_shape(content)
            else:
                content = history_narration_as_tagged_prose(content)
            blocks.append(
                f"<narrator_response>{neutralize_prompt_markup(content)}</narrator_response>"
            )
        else:
            line = prefix_player_content_for_prompt(content, label) if label else content
            blocks.append(f"<player_action>{neutralize_prompt_markup(line)}</player_action>")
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
