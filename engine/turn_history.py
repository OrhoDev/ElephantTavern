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
    return {"role": ROLE_NARRATOR, "content": str(narration or "").strip()}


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


def format_role_tagged_history(
    history: List[HistoryEntry],
    *,
    max_entries: Optional[int] = None,
    player_label: str = "",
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
