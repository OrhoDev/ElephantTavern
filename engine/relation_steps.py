"""When a session may replace a relationship label.

The analyst proposes the word. Python accepts it only as a step from a tie
that already exists. A hostile label becomes ``neutral`` only when every
hostile row on that directed pair is under the player's line (default 0.35).
A rising word, such as crush to lover, is stored as proposed. The card file
is never edited.
A live row for the pair is the tie; the card is the tie only until then.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

from engine.relationship_context import names_match_fuzzy

QUIET_PREDICATE = "neutral"
QUIET_BELOW = 0.35

# Same hostile and fear words the off-screen beat uses. The beat also
# requires strength of at least 0.35 before those words open a scene.
# The step recognizes the word below that line, so a cooled rivalry can
# be renamed.
_STEMS = {
    "hate": "hate",
    "hates": "hate",
    "hated": "hate",
    "loathe": "hate",
    "loathes": "hate",
    "despise": "hate",
    "despised": "hate",
    "enemy": "enemy",
    "enemies": "enemy",
    "rival": "rival",
    "rivals": "rival",
    "rivalry": "rival",
    "fear": "fear",
    "fears": "fear",
    "feared": "fear",
    "afraid": "fear",
    "terrified": "fear",
    "hostile": "hostile",
}


def _words(predicate: Any) -> set:
    return set(re.findall(r"[a-z]+", str(predicate or "").lower().replace("_", " ")))


def hostile_stems(predicate: Any) -> set:
    return {_STEMS[word] for word in _words(predicate) if word in _STEMS}


def predicate_is_hostile(predicate: Any) -> bool:
    return bool(hostile_stems(predicate))


def _strength(row: Dict[str, Any]) -> Optional[float]:
    raw = row.get("strength")
    if raw is None or raw == "":
        return None
    try:
        number = float(raw)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return max(0.0, min(1.0, number))


def clamp_quiet_below(value: Any) -> float:
    """Player line for a hostile rename. Missing or junk stays at 0.35."""
    if value is None or value == "":
        return QUIET_BELOW
    try:
        number = float(value)
    except (TypeError, ValueError):
        return QUIET_BELOW
    if number != number:
        return QUIET_BELOW
    return max(0.0, min(1.0, round(number, 2)))


def quiet_below_from_context(context: Optional[dict]) -> float:
    prefs = context.get("session_prefs") if isinstance(context, dict) else None
    if not isinstance(prefs, dict) or "relation_neutral_below" not in prefs:
        return QUIET_BELOW
    return clamp_quiet_below(prefs.get("relation_neutral_below"))


def _cooled(rows: Iterable[Dict[str, Any]], quiet_below: float) -> bool:
    found = False
    for row in rows:
        found = True
        number = _strength(row)
        if number is None or number >= quiet_below:
            return False
    return found


def judge_label_step(
    rows: Iterable[Dict[str, Any]],
    new_predicate: Any,
    quiet_below: float = QUIET_BELOW,
) -> str:
    """How this proposal sits on the directed pair.

    ``none`` is a pair with no tie. ``same`` repeats a predicate.
    ``recast`` shortens a hostile phrase without leaving the kind.
    ``quiet`` is the one step to neutral. ``proposed`` is any other
    word on a tie that is not hostile. ``heat`` is a hostile tie that
    is still at the player's line or above, or has no number. ``step``
    is a cooled hostile tie being sent somewhere other than neutral.
    """
    held = [
        row for row in rows or []
        if isinstance(row, dict) and str(row.get("predicate") or "").strip()
    ]
    if not held:
        return "none"
    new_key = str(new_predicate or "").strip().casefold()
    if any(str(row.get("predicate") or "").strip().casefold() == new_key for row in held):
        return "same"
    new_stems = hostile_stems(new_predicate)
    old_stems: set = set()
    for row in held:
        old_stems |= hostile_stems(row.get("predicate"))
    if new_stems and new_stems <= old_stems:
        return "recast"
    hostile = [row for row in held if predicate_is_hostile(row.get("predicate"))]
    if not hostile:
        return "proposed"
    line = clamp_quiet_below(quiet_below)
    if _cooled(hostile, line) and new_key == QUIET_PREDICATE:
        return "quiet"
    if not _cooled(hostile, line):
        return "heat"
    return "step"


def replaces_pair(decision: str) -> bool:
    """A new word retires the other predicates. A repeated word does not."""
    return decision in {"recast", "quiet", "proposed"}


def roster_cards(context: Optional[dict]) -> List[Dict[str, Any]]:
    if not isinstance(context, dict):
        return []
    found: List[Dict[str, Any]] = []
    state = context.get("state_manager")
    raw = getattr(state, "characters", None) if state is not None else None
    if isinstance(raw, dict):
        found.extend(card for card in raw.values() if isinstance(card, dict))
    elif isinstance(raw, list):
        found.extend(card for card in raw if isinstance(card, dict))
    for card in context.get("characters") or []:
        if isinstance(card, dict):
            found.append(card)
    return found


def _directed(row: Dict[str, Any], subject: str, obj: str) -> bool:
    return names_match_fuzzy(str(row.get("subject") or ""), subject) and names_match_fuzzy(
        str(row.get("object") or ""), obj
    )


def ties_for_pair(
    live_rows: Iterable[Dict[str, Any]],
    cards: Iterable[Dict[str, Any]],
    subject: str,
    obj: str,
) -> List[Dict[str, Any]]:
    """Live directed rows win. The card is read only when the save has none."""
    live = [
        {
            "predicate": str(row.get("predicate") or "").strip(),
            "strength": _strength(row),
            "source": "live",
        }
        for row in live_rows or []
        if isinstance(row, dict) and _directed(row, subject, obj) and str(row.get("predicate") or "").strip()
    ]
    if live:
        return live
    card_rows: List[Dict[str, Any]] = []
    for card in cards or []:
        if not isinstance(card, dict):
            continue
        if not names_match_fuzzy(str(card.get("name") or ""), subject):
            continue
        triples = card.get("relationship_triples")
        if not isinstance(triples, list):
            continue
        for triple in triples:
            if not isinstance(triple, dict):
                continue
            other = str(triple.get("object") or "").strip()
            predicate = str(triple.get("predicate") or "").strip()
            if not other or not predicate or not names_match_fuzzy(other, obj):
                continue
            card_rows.append({
                "predicate": predicate,
                "strength": _strength(triple),
                "source": "card",
            })
    return card_rows


def pair_covered(rows: Iterable[Dict[str, Any]], left: str, right: str) -> bool:
    """True when a visible live row already speaks for this pair, either way."""
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if _directed(row, left, right) or _directed(row, right, left):
            return True
    return False
