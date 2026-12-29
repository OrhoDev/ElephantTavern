"""Named-person packets for narrator recall.

Saying an off-scene name copies a short Studio card into the prompt:
appearance, personality, background, and that person's own public
relationships. Other people's cards stay out. The lines are derived.
They are not a second ledger.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence

from engine.relationship_context import names_match_fuzzy

logger = logging.getLogger("engine.memory.campaign_facts")

IDENTITY_CLIP = 240
RELATION_CAP = 6
PERSON_CAP = 2
FACT_TEXT_MAX_CHARS = 500

_PRONOUN_RE = re.compile(
    r"\b(?:he|she|they|him|her|his|hers|them|their)\b",
    re.IGNORECASE,
)
def roster_names(characters: Any) -> List[str]:
    """Display names from a world roster dict or a list of character cards."""
    if isinstance(characters, dict):
        rows = list(characters.values())
    elif isinstance(characters, list):
        rows = characters
    else:
        rows = []
    names: List[str] = []
    seen: set[str] = set()
    for card in rows:
        if not isinstance(card, dict):
            continue
        name = str(card.get("name") or "").strip()
        key = name.lower()
        if not name or key in seen:
            continue
        seen.add(key)
        names.append(name)
    names.sort(key=len, reverse=True)
    return names


def _whole_word(name: str, text: str) -> bool:
    try:
        return bool(re.search(rf"\b{re.escape(name)}\b", text, flags=re.IGNORECASE))
    except re.error:
        return False


def names_in_text(text: str, names: Sequence[str]) -> List[str]:
    """Roster hits in ``text``.

    A full name wins. A single name-part also counts when only one roster
    entry owns that part, so "Mira" binds to Mira Ashford.
    """
    blob = str(text or "")
    if not blob or not names:
        return []
    found: List[str] = []
    claimed: set[str] = set()
    for name in names:
        if _whole_word(name, blob):
            found.append(name)
            claimed.add(name.lower())
    part_owners: Dict[str, List[str]] = {}
    for name in names:
        if name.lower() in claimed:
            continue
        given = str(name).split()
        if not given:
            continue
        # Only the given name. A surname like Wells matches ordinary words
        # ("wheel wells") and pulls in the wrong person.
        part = given[0]
        if len(part) < 3:
            continue
        if _whole_word(part, blob):
            part_owners.setdefault(part.lower(), []).append(name)
    for owners in part_owners.values():
        pending = [name for name in owners if name.lower() not in claimed]
        if len(pending) != 1:
            continue
        found.append(pending[0])
        claimed.add(pending[0].lower())
    return found


def resolve_fact_subjects(
    player_line: str,
    last_narration: str,
    roster: Sequence[str],
    scene_names: Sequence[str],
    previous_player_line: str = "",
) -> List[str]:
    """Who this line is about.

    A name in the player line is the subject. If that line also names someone
    who is not in the room, only the off-scene name is used. A pronoun with
    no name stays with the off-scene person the previous player line named.
    Only if that line named nobody do we use off-scene names from the
    narration.
    """
    named = names_in_text(player_line, roster)
    scene = {str(name or "").strip().lower() for name in scene_names if str(name or "").strip()}
    offstage = [name for name in named if name.lower() not in scene]
    # The person being asked is already on the prompt. When the line also
    # names someone who is not in the room, that off-scene name is the subject.
    if offstage:
        return offstage
    if named:
        return named
    if not _PRONOUN_RE.search(str(player_line or "")):
        return []

    def _offstage(text: str) -> List[str]:
        found: List[str] = []
        for name in names_in_text(text, roster):
            if name.lower() in scene:
                continue
            found.append(name)
        return found

    prior = _offstage(previous_player_line)
    if prior:
        return prior
    return _offstage(last_narration)


def last_player_line(history: Sequence[Any]) -> str:
    """The previous player line, not the one being answered right now."""
    from engine.turn_history import ROLE_PLAYER, history_entry_content, history_entry_role

    rows = list(history or [])
    for index in range(len(rows) - 1, -1, -1):
        entry = rows[index]
        if history_entry_role(entry, index=index) != ROLE_PLAYER:
            continue
        return str(history_entry_content(entry, index=index) or "")
    return ""


def packet_subjects_for_turn(
    resolved: Sequence[str],
    remembered: Sequence[str] | None = None,
    *,
    continuation: bool = False,
) -> List[str]:
    """A continuation keeps the people the beat already named. A new nameless line does not."""
    if resolved:
        return [str(name).strip() for name in resolved if str(name).strip()]
    if not continuation:
        return []
    return [str(name).strip() for name in (remembered or []) if str(name).strip()]


def build_subject_query(player_line: str, subjects: Sequence[str]) -> str:
    """Player line plus the people it means but does not name.

    Scene prose stays out of this string, and so does the rest of a name the player
    already used: "my mare, Ren? Ren Carver" finds what Ren said, not the mare.
    """
    line = " ".join(str(player_line or "").split())
    extras: List[str] = []
    lowered = line.lower()
    for name in subjects:
        token = str(name or "").strip()
        if not token:
            continue
        if token.lower() in lowered or names_in_text(line, [token]):
            continue
        extras.append(token)
    return " ".join(part for part in [line, *extras] if part).strip()


def _pair_matches(left: Dict[str, Any], right: Dict[str, Any]) -> bool:
    return names_match_fuzzy(
        str(left.get("subject") or ""), str(right.get("subject") or "")
    ) and names_match_fuzzy(
        str(left.get("object") or ""), str(right.get("object") or "")
    )


def _clean(text: str) -> str:
    return " ".join(str(text or "").split())


def _ledger_facts(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    facts: List[Dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        subject = str(row.get("subject") or "").strip()
        obj = str(row.get("object") or "").strip()
        predicate = str(row.get("predicate") or "").strip()
        if not subject or not obj or not predicate:
            continue
        memo = _clean(row.get("memo") or "")
        text = f"{subject} → {obj}: {predicate}."
        if memo:
            text = f"{text} {memo}"
        facts.append({
            "kind": "ledger",
            "subject": subject,
            "object": obj,
            "text": text,
        })
    return facts


def _iter_cards(characters: Any) -> List[Dict[str, Any]]:
    if isinstance(characters, dict):
        rows = list(characters.values())
    elif isinstance(characters, list):
        rows = list(characters)
    else:
        rows = []
    return [
        card for card in rows
        if isinstance(card, dict) and str(card.get("name") or "").strip()
    ]


def _find_card(characters: Any, name: str) -> Optional[Dict[str, Any]]:
    for card in _iter_cards(characters):
        if names_match_fuzzy(str(card.get("name") or ""), name):
            return card
    return None


def _visible_ledger(
    rows: Iterable[Dict[str, Any]],
    context: Optional[dict],
) -> List[Dict[str, Any]]:
    from engine.relation_visibility import shared_prompt_relations

    return _ledger_facts(shared_prompt_relations(list(rows or []), context))


def _ledger_for(ledger: Sequence[Dict[str, Any]], subject: str, obj: str) -> Optional[Dict[str, Any]]:
    probe = {"subject": subject, "object": obj}
    for row in ledger:
        if _pair_matches(probe, row):
            return row
    return None


def _relation_row(subject: str, obj: str, predicate: str, note: str, kind: str) -> Dict[str, Any]:
    return {
        "kind": kind,
        "subject": subject,
        "object": obj,
        "text": _rel_text(subject, obj, predicate, note),
    }


def _rel_text(subject: str, obj: str, predicate: str, note: str) -> str:
    text = f"{subject} → {obj}: {predicate}."
    cleaned = _clean(note)
    if cleaned:
        text = f"{text} {cleaned}"
    return text


def _identity_rows(card: Dict[str, Any]) -> List[Dict[str, Any]]:
    name = str(card.get("name") or "").strip()
    rows: List[Dict[str, Any]] = []
    for label, key in (
        ("Appearance", "appearance"),
        ("Personality", "personality"),
        ("Background", "background"),
    ):
        text = _clean(card.get(key) or "")
        if not text:
            continue
        rows.append({
            "kind": "identity",
            "subject": name,
            "object": "",
            "text": f"{name} — {label}: {clip_fact_text(text, IDENTITY_CLIP)}",
        })
    return rows


def _own_relationship_rows(
    card: Optional[Dict[str, Any]],
    display: str,
    ledger: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    seen: List[Dict[str, Any]] = []
    triples = card.get("relationship_triples") if isinstance(card, dict) else None
    for triple in triples or []:
        if not isinstance(triple, dict):
            continue
        obj = str(triple.get("object") or "").strip()
        predicate = str(triple.get("predicate") or "").strip()
        if not obj or not predicate:
            continue
        led = _ledger_for(ledger, display, obj)
        if led is not None:
            row = dict(led)
        else:
            row = _relation_row(
                display,
                obj,
                predicate,
                str(triple.get("context") or triple.get("memo") or ""),
                "card",
            )
        rows.append(row)
        seen.append(row)
        if len(rows) >= RELATION_CAP:
            return rows
    for led in ledger:
        if not names_match_fuzzy(str(led.get("subject") or ""), display):
            continue
        if any(_pair_matches(led, prev) for prev in seen):
            continue
        rows.append(dict(led))
        if len(rows) >= RELATION_CAP:
            break
    return rows


def _room_ties(
    characters: Any,
    display: str,
    scene_names: Sequence[str],
    ledger: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    scene = {str(name or "").strip().lower() for name in scene_names if str(name or "").strip()}
    rows: List[Dict[str, Any]] = []
    for card in _iter_cards(characters):
        name = str(card.get("name") or "").strip()
        if name.lower() not in scene or names_match_fuzzy(name, display):
            continue
        triples = card.get("relationship_triples")
        if not isinstance(triples, list):
            continue
        for triple in triples:
            if not isinstance(triple, dict):
                continue
            obj = str(triple.get("object") or "").strip()
            predicate = str(triple.get("predicate") or "").strip()
            if not obj or not predicate or not names_match_fuzzy(obj, display):
                continue
            led = _ledger_for(ledger, name, display)
            if led is not None:
                rows.append(dict(led))
            else:
                rows.append(_relation_row(
                    name,
                    obj,
                    predicate,
                    str(triple.get("context") or triple.get("memo") or ""),
                    "card",
                ))
    return rows


def build_named_packets(
    *,
    characters: Any,
    ledger_rows: Iterable[Dict[str, Any]],
    context: Optional[dict],
    subjects: Sequence[str],
    scene_names: Sequence[str],
    places: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """Short card for each named off-scene person, where they are, and in-room ties to them."""
    scene = {str(name or "").strip().lower() for name in scene_names if str(name or "").strip()}
    chosen: List[str] = []
    for name in subjects:
        token = str(name or "").strip()
        if not token or token.lower() in scene:
            continue
        if any(names_match_fuzzy(token, prev) for prev in chosen):
            continue
        chosen.append(token)
        if len(chosen) >= PERSON_CAP:
            break
    ledger = _visible_ledger(ledger_rows, context)
    packets: List[Dict[str, Any]] = []
    for name in chosen:
        card = _find_card(characters, name)
        display = str((card or {}).get("name") or name).strip()
        place = _clean((places or {}).get(display) or "")
        if place:
            packets.append({"text": f"{display} — Not in this scene. Last known place: {place}"})
        if isinstance(card, dict):
            packets.extend(_identity_rows(card))
        packets.extend(_own_relationship_rows(card, display, ledger))
        packets.extend(_room_ties(characters, display, scene_names, ledger))
    return packets


def load_session_ledger(context: Optional[dict]) -> List[Dict[str, Any]]:
    """Relations for this memory session only. No session means no ledger lines."""
    if not isinstance(context, dict):
        return []
    session_id = str(context.get("memory_session_id") or "").strip()
    if not session_id:
        return []
    from engine.memory.attributes import get_active_relations

    try:
        return list(get_active_relations(session_id, context) or [])
    except Exception as exc:
        logger.warning("Campaign fact ledger skipped: %s", exc)
        return []


def facts_for_prompt(
    context: Optional[dict],
    subject_query: str,
    subjects: Sequence[str],
) -> List[Dict[str, Any]]:
    """Packet for each off-scene name this beat already touched."""
    if not isinstance(context, dict) or not subjects:
        return []
    if not str(subject_query or "").strip():
        return []
    state = context.get("state_manager")
    characters = getattr(state, "characters", None) if state is not None else None
    if not isinstance(characters, (dict, list)):
        characters = {}
    scene_names = [
        str(c.get("name") or "").strip()
        for c in (context.get("characters") or [])
        if isinstance(c, dict) and str(c.get("name") or "").strip()
    ]
    return build_named_packets(
        characters=characters,
        ledger_rows=load_session_ledger(context),
        context=context,
        subjects=subjects,
        scene_names=scene_names,
        places=_known_places(state, context),
    )


def _known_places(state: Any, context: dict) -> Dict[str, str]:
    """Where each character was last put, so somebody left waiting can be found there."""
    from engine.location import build_roster_location_map

    try:
        return build_roster_location_map(state, context)
    except Exception as exc:
        logger.warning("Last known places skipped: %s", exc)
        return {}


def clip_fact_text(text: str, limit: int = FACT_TEXT_MAX_CHARS) -> str:
    blob = _clean(text)
    if len(blob) <= limit:
        return blob
    head = blob[: max(0, limit - 1)].rstrip()
    if " " in head:
        head = head.rsplit(" ", 1)[0]
    return head.rstrip(".,;:-") + "…"
