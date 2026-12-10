"""Seed starting relation rows from authored triples toward {{user}}.

The card keeps the token. Session start binds it to the deployed persona and
writes each missing edge once. Later play owns the live row.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

PLAYER_OBJECT = "{{user}}"
_PLAYER_TOKENS = {PLAYER_OBJECT, "{user}", "user"}


def is_player_token(value: Any) -> bool:
    return str(value or "").strip().lower() in _PLAYER_TOKENS


def _strength(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return max(0.0, min(1.0, number))


def _valence(predicate: str, strength: float, authored: Any = None) -> str:
    raw = str(authored or "").strip().lower()
    if raw in {"positive", "friendly", "warm", "good"}:
        return "friendly"
    if raw in {"negative", "hostile", "bad"}:
        return "hostile"
    if raw == "neutral":
        return "neutral"
    from engine.relation_steps import predicate_is_hostile

    if predicate_is_hostile(predicate):
        return "hostile"
    if strength >= 0.67:
        return "friendly"
    return "neutral"


def player_bind_name(context: Dict[str, Any]) -> str:
    from engine.context.roster_labels import get_active_character

    token = str(context.get("user_character") or "").strip()
    pc = get_active_character(context, token) if token else None
    if isinstance(pc, dict):
        name = str(pc.get("name") or "").strip()
        if name:
            return name
    return str(context.get("user_character_label") or "").strip()


def _edge_exists(rows: List[Dict[str, Any]], subject: str, obj: str, predicate: str) -> bool:
    sub = subject.strip().lower()
    other = obj.strip().lower()
    pred = predicate.strip().lower()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("subject") or "").strip().lower() != sub:
            continue
        if str(row.get("object") or "").strip().lower() != other:
            continue
        if str(row.get("predicate") or "").strip().lower() == pred:
            return True
    return False


def _rewrite_token(character: Dict[str, Any], player_name: str) -> None:
    state = character.get("state")
    if isinstance(state, dict) and isinstance(state.get("relationships"), dict):
        rewritten: Dict[str, Any] = {}
        for obj, pred in state["relationships"].items():
            key = player_name if is_player_token(obj) else str(obj)
            if key:
                rewritten[key] = pred
        state["relationships"] = rewritten
    triples = character.get("relationship_triples")
    if not isinstance(triples, list):
        return
    copied: List[Dict[str, Any]] = []
    for triple in triples:
        if not isinstance(triple, dict):
            continue
        row = dict(triple)
        if is_player_token(row.get("object")):
            row["object"] = player_name
        copied.append(row)
    character["relationship_triples"] = copied


def seed_player_attitudes(context: Dict[str, Any]) -> int:
    """Bind {{user}} and write missing session relation rows. Returns rows written."""
    if not isinstance(context, dict):
        return 0
    player = player_bind_name(context)
    characters = [c for c in (context.get("characters") or []) if isinstance(c, dict)]
    if not player:
        return 0
    for character in characters:
        _rewrite_token(character, player)

    from engine.memory.identity import world_id_from_context
    from engine.memory_store import (
        create_entity,
        ensure_memory_event_id,
        get_active_relations,
        set_relation,
    )

    try:
        world_id = world_id_from_context(context)
    except ValueError:
        return 0
    session_id = ensure_memory_event_id(context)
    if not session_id:
        return 0
    existing = get_active_relations(session_id, context) or []
    written = 0
    for character in characters:
        subject = str(character.get("name") or "").strip()
        if not subject or subject.lower() == player.lower():
            continue
        triples = character.get("relationship_triples")
        if not isinstance(triples, list):
            continue
        for triple in triples:
            if not isinstance(triple, dict):
                continue
            if str(triple.get("object") or "").strip().lower() != player.lower():
                continue
            predicate = str(triple.get("predicate") or "").strip() or "trusts"
            strength = _strength(triple.get("strength"))
            if strength is None:
                strength = 0.5
            if _edge_exists(existing, subject, player, predicate):
                continue
            memo = str(triple.get("context") or triple.get("memo") or "").strip() or None
            sub_id = create_entity(subject, "character", world_id=world_id)
            obj_id = create_entity(player, "character", is_player=True, world_id=world_id)
            set_relation(
                sub_id,
                predicate,
                obj_id,
                strength=strength,
                valence=_valence(predicate, strength, triple.get("valence")),
                memo=memo,
                source="system",
                session_id=session_id,
            )
            existing.append({
                "subject": subject,
                "object": player,
                "predicate": predicate,
                "strength": strength,
            })
            written += 1
    return written
