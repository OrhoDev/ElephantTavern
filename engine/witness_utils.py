"""Epistemic isolation helpers — scene witnesses and analyst extraction gating."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Optional


def names_match_fuzzy(a: str, b: str) -> bool:
    """Whole words only: ``Ren`` is ``Ren Carver``, ``Ann`` is not ``Joanna``."""
    from engine.analyst.extract import names_overlap

    return names_overlap(a, b)


def normalize_witness_names(names: Optional[List[str]]) -> List[str]:
    seen: set[str] = set()
    out: List[str] = []
    for raw in names or []:
        name = str(raw or "").strip()
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(name)
    return sorted(out, key=str.lower)


def live_roster_witnesses(context: Optional[dict]) -> List[str]:
    """Names currently on the live cast — ignores any mid-turn witness pin."""
    if not isinstance(context, dict):
        return []
    names: List[str] = []
    for char in context.get("characters") or []:
        if not isinstance(char, dict):
            continue
        name = str(char.get("name") or "").strip()
        if name:
            names.append(name)
    return normalize_witness_names(names)


def witnesses_from_context(context: Optional[dict]) -> List[str]:
    """Mid-turn witness pin when set; otherwise the live cast.

    Persist / spawn / despawn must call ``live_roster_witnesses`` so a prior
    turn's pin cannot latch onto every later row.
    """
    if not isinstance(context, dict):
        return []
    cached = context.get("_turn_witnesses")
    if isinstance(cached, list) and cached:
        return normalize_witness_names(cached)
    return live_roster_witnesses(context)


def _witness_set(witnesses: Optional[List[str]]) -> set[str]:
    return {w.lower() for w in normalize_witness_names(witnesses)}


def _entity_in_witnesses(entity: str, witnesses: set[str]) -> bool:
    ent = str(entity or "").strip()
    if not ent or not witnesses:
        return False
    ent_lower = ent.lower()
    if ent_lower in witnesses:
        return True
    return any(names_match_fuzzy(ent, w) for w in witnesses)


# Session/world-level extraction types — not tied to a single witness entity.
_WITNESS_EXEMPT_TYPES = frozenset({
    "combat_state",
    "milestone",
    "lore_invalidate",
    "spawn_entity",
    "despawn_entity",
})


def _relation_changes_existing_tie(ext: Dict[str, Any], context: Optional[dict]) -> bool:
    """A label step on a tie that already exists does not need this turn's witnesses."""
    if not isinstance(context, dict):
        return False
    subject = str(ext.get("subject") or "").strip()
    obj = str(ext.get("object") or "").strip()
    predicate = str(ext.get("predicate") or "").strip()
    if not subject or not obj or not predicate:
        return False
    try:
        from engine.memory.identity import resolve_memory_event_id
        from engine.memory_store import get_active_relations
        from engine.relation_steps import (
            judge_label_step,
            quiet_below_from_context,
            roster_cards,
            ties_for_pair,
        )

        session_id = resolve_memory_event_id(context)
        live = get_active_relations(session_id, context) if session_id else []
    except Exception:
        return False
    decision = judge_label_step(
        ties_for_pair(live or [], roster_cards(context), subject, obj),
        predicate,
        quiet_below=quiet_below_from_context(context),
    )
    return decision != "none"


def filter_extractions_by_witnesses(
    extractions: List[Dict[str, Any]],
    witnesses: Optional[List[str]],
    exempt_entities: Optional[Iterable[str]] = None,
    context: Optional[dict] = None,
) -> List[Dict[str, Any]]:
    """
    Drop or flag extractions that would update off-screen characters' state.
    Relations may reference off-screen objects when the subject is a witness.

    Witness gating is about people who were not present. `exempt_entities` are
    non-character targets (places, objects) that have no notion of witnessing a
    scene, so they are never blocked on that basis.
    """
    witness_names = normalize_witness_names(witnesses)
    if not witness_names:
        return list(extractions or [])

    wset = _witness_set(witness_names)
    exempt = {
        str(n).strip().lower() for n in (exempt_entities or []) if str(n or "").strip()
    }
    out: List[Dict[str, Any]] = []

    for ext in extractions or []:
        if not isinstance(ext, dict):
            continue
        ext_type = str(ext.get("type") or "attribute").strip().lower()
        if ext_type in _WITNESS_EXEMPT_TYPES:
            out.append(ext)
            continue

        blocked = False
        if ext_type in {"attribute", "vitals_delta", "secret_discover"}:
            entity = str(ext.get("entity") or "").strip()
            if entity and entity.lower() not in exempt and not _entity_in_witnesses(entity, wset):
                blocked = True
        elif ext_type == "relation":
            subject = str(ext.get("subject") or "").strip()
            if subject and not _entity_in_witnesses(subject, wset):
                blocked = not _relation_changes_existing_tie(ext, context)

        if blocked:
            flagged = dict(ext)
            flagged["committed"] = False
            flagged["flag"] = "witness_blocked"
            out.append(flagged)
        else:
            out.append(ext)

    return out


def coerce_witnesses_field(raw: Any) -> Optional[List[str]]:
    """Parse ``events.witnesses_json``.

    ``None`` means legacy public (SQL NULL). An empty list means nobody.
    """
    if raw is None:
        return None
    if isinstance(raw, list):
        return normalize_witness_names([str(x) for x in raw])
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = raw.decode("utf-8")
        except Exception:
            return []
    if isinstance(raw, str):
        text = raw.strip()
        if not text or text.lower() == "null":
            return None
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError, json.JSONDecodeError):
            return []
        if parsed is None:
            return None
        if not isinstance(parsed, list):
            return []
        return normalize_witness_names([str(x) for x in parsed])
    return []


def event_is_witnessed_by(witnesses_json: Any, witness_name: str) -> bool:
    """True when a single NPC may retrieve this row (Lane B witnessed path).

    NULL witnesses are legacy public. ``[]`` is nobody. Otherwise the name must
    appear in the list (case-insensitive trim), matching the SQL witness filter.
    """
    name = str(witness_name or "").strip().lower()
    if not name:
        return False
    parsed = coerce_witnesses_field(witnesses_json)
    if parsed is None:
        return True
    if not parsed:
        return False
    return any(str(w or "").strip().lower() == name for w in parsed)


def event_is_scene_public(witnesses_json: Any, scene_names: Optional[Iterable[str]]) -> bool:
    """True when an episodic row may appear in omniscient narrator Lane B.

    NULL witnesses are legacy public. ``[]`` is nobody (private).

    - Everyone now on stage was there (``scene ⊆ witnesses``) → public, even if
      a bystander has since left.

    Otherwise every witness must still be on stage (``witnesses ⊆ scene``) and it
    must not be a solo aside with extras present:

    - Multi-person beat among people still present (``len(witnesses) >= 2``) →
      public even if a later arrival joined (Jordan+Ren plant survives Mira).
    - Solo witness while others are on stage → private (Ren-only aside).
    - Solo witness alone on stage → public.

    Once someone who was not there is on stage, a scene with an absent witness
    stays out of shared Lane B; NPCs still recall it via
    ``retrieve_witnessed_episodic``.
    """
    parsed = coerce_witnesses_field(witnesses_json)
    if parsed is None:
        return True
    if not parsed:
        return False
    scene = normalize_witness_names(list(scene_names or []))
    if not scene:
        return True
    witness_set = {w.lower() for w in parsed}
    scene_set = {w.lower() for w in scene}
    if all(_entity_in_witnesses(name, witness_set) for name in scene):
        return True
    if not all(_entity_in_witnesses(w, scene_set) for w in parsed):
        return False
    # Shared multi-person beat among people still here (cast may have grown).
    if len(witness_set) >= 2:
        return True
    # Solo aside while extras are on stage stays private.
    return len(scene_set) <= 1



_IN_CONFIDENCE_RE = re.compile(
    r"\b(?:whisper\w*|murmur\w* (?:in|into) \w+ ear|nobody else (?:hears|can hear)|no ?one else (?:hears|can hear)|"
    r"in private|privately|out of earshot|just between|between us)\b",
    re.IGNORECASE,
)


def told_in_confidence(content: Any, context: Optional[dict]) -> bool:
    """True when a beat holds a secret or asks for silence."""
    from engine.analyst.extract import _SECRECY_CUE_RE
    from engine.secrets import live_secrets, session_secret_key

    text = str(content or "")
    if _IN_CONFIDENCE_RE.search(text) or _SECRECY_CUE_RE.search(text):
        return True
    folded = session_secret_key(text)
    return any(
        len(key) >= 12 and key in folded
        for key in (session_secret_key(s.get("body")) for s in live_secrets(context))
    )


def event_shared_with_present(
    witnesses_json: Any,
    scene_names: Optional[Iterable[str]],
    *,
    player: str,
) -> bool:
    """The player was there with somebody who is still here.

    Somebody new on stage does not make those two forget it. The caller has to say
    next to the quote who was not there.
    """
    parsed = coerce_witnesses_field(witnesses_json)
    if not parsed or not str(player or "").strip():
        return False
    was_there = _witness_set(parsed)
    if not _entity_in_witnesses(player, was_there):
        return False
    me = _witness_set([player])
    return any(
        _entity_in_witnesses(name, was_there) and not _entity_in_witnesses(name, me)
        for name in normalize_witness_names(list(scene_names or []))
    )


def absent_from_event(witnesses_json: Any, scene_names: Optional[Iterable[str]]) -> List[str]:
    """People on stage now who were not at that beat."""
    parsed = coerce_witnesses_field(witnesses_json)
    if parsed is None:
        return []
    was_there = _witness_set(parsed)
    return [n for n in normalize_witness_names(list(scene_names or [])) if not _entity_in_witnesses(n, was_there)]


def event_shared_with_absent(
    witnesses_json: Any,
    scene_names: Optional[Iterable[str]],
    *,
    player: str,
    asked_about: Optional[Iterable[str]],
) -> bool:
    """The player was there with somebody who is away now and whom the player just named.

    The player remembers that scene. The people on stage do not, so the caller has to
    say so next to the quote.
    """
    parsed = coerce_witnesses_field(witnesses_json)
    if not parsed or not str(player or "").strip():
        return False
    was_there = _witness_set(parsed)
    on_stage = _witness_set(list(scene_names or []))
    return _entity_in_witnesses(player, was_there) and any(
        _entity_in_witnesses(name, was_there) and not _entity_in_witnesses(name, on_stage)
        for name in asked_about or []
        if str(name or "").strip()
    )
