"""Epistemic isolation helpers — scene witnesses and analyst extraction gating."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional


def names_match_fuzzy(a: str, b: str) -> bool:
    x = str(a or "").strip().lower()
    y = str(b or "").strip().lower()
    if not x or not y:
        return False
    if x == y:
        return True
    return x in y or y in x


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


def witnesses_from_context(context: Optional[dict]) -> List[str]:
    if not isinstance(context, dict):
        return []
    cached = context.get("_turn_witnesses")
    if isinstance(cached, list) and cached:
        return normalize_witness_names(cached)
    names: List[str] = []
    for char in context.get("characters") or []:
        if not isinstance(char, dict):
            continue
        name = str(char.get("name") or "").strip()
        if name:
            names.append(name)
    return normalize_witness_names(names)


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


def filter_extractions_by_witnesses(
    extractions: List[Dict[str, Any]],
    witnesses: Optional[List[str]],
    exempt_entities: Optional[Iterable[str]] = None,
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
        if ext_type in {"attribute", "vitals_delta"}:
            entity = str(ext.get("entity") or "").strip()
            if entity and entity.lower() not in exempt and not _entity_in_witnesses(entity, wset):
                blocked = True
        elif ext_type == "relation":
            subject = str(ext.get("subject") or "").strip()
            if subject and not _entity_in_witnesses(subject, wset):
                blocked = True

        if blocked:
            flagged = dict(ext)
            flagged["committed"] = False
            flagged["flag"] = "witness_blocked"
            out.append(flagged)
        else:
            out.append(ext)

    return out
