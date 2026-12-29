"""Inject scene arrivals when the analyst places an off-cast NPC in the live scene.

Occupancy covers player travel to a site's locals. This covers the inverse:
the analyst sets ``location.current`` to the live scene while the player stays
put, and the turn names that person. Arrival verbs do not spawn anyone.

The analyst may also report who arrived or left in a ``cast`` row. It counts only
when its quote is in the finished narration, so the player's line alone never puts
anybody on stage.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set

from engine.analyst.extract import _entity_named_in_text
from engine.location import same_location_label
from engine.presence.roster import is_entity_in_active_scene, resolve_world_entity_key


def _allow_spawn(context: Dict[str, Any], *tokens: Any) -> None:
    allowed = context.setdefault("_turn_allowed_spawns", [])
    if not isinstance(allowed, list):
        return
    for raw in tokens:
        low = str(raw or "").strip().lower()
        if low and low not in allowed:
            allowed.append(low)


_SPEECH_BLOCK_RE = re.compile(r"<([^<>/\n]{1,80})>(.*?)</[^<>]*>", re.S)
_TAG_RE = re.compile(r"<[^<>]*>")
_QUOTED_RE = re.compile(r"\"[^\"]*\"|“[^”]*”")
_WORD_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
# Follows the person's name or pronoun: "Ren turned and walked off", "she was gone".
_LEAVES = (
    r"(?:\W+[\w'’-]+){0,6}?\W+(?:left(?!\s+(?:hand|palm|arm|foot|leg|shoulder|side|eye|knee|his|her|their|it)\b)|leaves|"
    r"(?:was|is|were|are) gone|vanish(?:ed|es)|disappear(?:ed|s)|depart(?:ed|s)|"
    r"(?:walk|stride|strode|slip|head|wander|hurr|limp|storm|stalk|rode|ride|ran|run|melt)\w*\s+(?:away|off|out))\b"
)
_MIN_QUOTE_WORDS = 3


def _words(text: str) -> str:
    return " " + " ".join(w.lower().replace("’", "'") for w in _WORD_RE.findall(text)) + " "


def _prose(narration: str) -> str:
    """The narration without anybody's speech."""
    return _QUOTED_RE.sub(" ", _TAG_RE.sub(" ", _SPEECH_BLOCK_RE.sub(" ", narration)))


def _own_speech(narration: str, name: str) -> str:
    low = name.strip().lower()
    return " ".join(
        said for who, said in _SPEECH_BLOCK_RE.findall(narration) if who.strip().lower() == low
    )


def _name_forms(name: str) -> Set[str]:
    """Full name, a two-part name's first name, and the last word of any."""
    parts = name.split()
    return {name, parts[-1], *(parts[:1] if len(parts) == 2 else [])} if parts else {name}


def _named(name: str, text: str) -> bool:
    return any(_entity_named_in_text(form, text) for form in _name_forms(name))


def _roster_display(world_key: str, context: Dict[str, Any], fallback: str) -> str:
    sm = context.get("state_manager")
    data = sm.get_character(world_key) if sm is not None else None
    return str((data or {}).get("name") or fallback) if isinstance(data, dict) else fallback


def keep_shown_cast_changes(
    extractions: List[Dict[str, Any]],
    context: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Approve only the arrivals and departures the finished narration shows.

    What somebody says about a person is not that person's arrival or departure.
    A person speaking in the scene is here.
    """
    from engine.dm_sandbox import is_character_dm_session
    from engine.presence.narrator_cast import kept_out_by_player

    out: List[Dict[str, Any]] = []
    narration = str(context.get("_turn_narration") or "")
    turn_text = f"{context.get('_turn_user_input') or ''} {narration}".lower()  # speaker tags name people
    for row in extractions or []:
        kind = str(row.get("type") or "") if isinstance(row, dict) else ""
        if kind not in {"spawn_entity", "despawn_entity"} or row.get("source"):
            out.append(row)
            continue
        name = str(row.get("entity_id") or "").strip()
        world_key = resolve_world_entity_key(name, context)
        shown = _roster_display(world_key, context, name) if world_key else name
        seen = _prose(narration)
        if kind == "spawn_entity":
            seen += " " + _own_speech(narration, shown)
            if world_key and kept_out_by_player(context, world_key, shown):
                out.append(dict(row, _not_shown=True))
                continue
        quote = _words(_TAG_RE.sub(" ", str(row.get("evidence") or "")))
        if (
            len(quote.split()) < _MIN_QUOTE_WORDS
            or quote not in _words(seen)
            or not (_named(shown, turn_text) or _named(name, turn_text))
            or is_character_dm_session(context)
        ):
            # Kept so the Memory panel can show the refusal. Validation refuses an
            # arrival nobody scheduled by itself; a departure needs the mark.
            out.append(row if kind == "spawn_entity" else dict(row, _not_shown=True))
            continue
        kept = dict(row, source="analyst_cast")
        if kind == "spawn_entity" and world_key:
            _allow_spawn(context, world_key, shown)
        out.append(kept)
    return out


def cast_in_doubt(context: Optional[Dict[str, Any]], user_input: str, narration: str) -> bool:
    """True when this beat may have changed who is here, so the analyst should read it.

    Either somebody off stage was named, or the prose has a person on stage leaving.
    """
    if not isinstance(context, dict) or not str(narration or "").strip():
        return False
    from engine.context import is_session_player
    from engine.presence.narrator_cast import roster_names_mentioned_in_text

    for name in roster_names_mentioned_in_text(context, f"{user_input}\n{narration}"):
        key = resolve_world_entity_key(name, context)
        if key and not is_entity_in_active_scene(key, context):
            return True
    present = [
        str(c.get("name") or "").strip()
        for c in context.get("characters") or []
        if isinstance(c, dict) and not is_session_player(c, context)
    ]
    if not present:
        return False
    who = "|".join(re.escape(form) for name in present if name for form in _name_forms(name))
    return any(
        re.search(rf"(?i)\b(?:{who}|he|she|they){_LEAVES}", sentence)
        for sentence in re.split(r"(?<=[.!?;])\s+", _prose(narration))
    )


def _spawn_op(world_key: str, *, evidence: str) -> Dict[str, Any]:
    return {
        "type": "spawn_entity",
        "entity_id": world_key,
        "confidence": 0.9,
        "evidence": evidence,
        "source": "python_heuristic",
    }


def _arrivals_from_location_extracts(
    extractions: List[Dict[str, Any]],
    context: Dict[str, Any],
    message: str,
) -> List[Dict[str, Any]]:
    """Analyst ``location.current`` → live scene for an off-cast world NPC."""
    scene = context.get("scene")
    if not scene:
        return []
    from engine.presence.narrator_cast import kept_out_by_player

    lower = str(message or "").lower()
    ops: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for ext in extractions or []:
        if not isinstance(ext, dict):
            continue
        if str(ext.get("type") or "").strip() != "attribute":
            continue
        if str(ext.get("attribute") or "").strip() != "location.current":
            continue
        new_loc = str(ext.get("new_value") or "").strip()
        if not new_loc or not same_location_label(scene, new_loc):
            continue
        entity_name = str(ext.get("entity") or "").strip()
        if not entity_name:
            continue
        world_key = resolve_world_entity_key(entity_name, context)
        if not world_key or is_entity_in_active_scene(world_key, context):
            continue
        if not _entity_named_in_text(entity_name, lower):
            # Allow world-key / display alias match via resolve; still require
            # the turn text to name the person so milestones alone do not summon.
            display = entity_name
            sm = context.get("state_manager")
            if sm is not None:
                data = sm.get_character(world_key)
                if isinstance(data, dict):
                    display = str(data.get("name") or entity_name)
            if not _entity_named_in_text(display, lower):
                continue
        low = world_key.lower()
        if low in seen or kept_out_by_player(context, world_key, entity_name):
            continue
        seen.add(low)
        _allow_spawn(context, world_key, entity_name)
        # Arriving *into* the witnessed scene — not an off-screen mood stamp.
        if ext.get("flag") == "witness_blocked":
            ext.pop("flag", None)
            ext.pop("committed", None)
        ops.append(_spawn_op(world_key, evidence="analyst_location_arrival"))
    return ops


def maybe_inject_scene_arrival(
    message: str,
    extractions: List[Dict[str, Any]],
    context: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    rows = list(extractions or [])
    if not isinstance(context, dict):
        return rows
    existing = {
        str(e.get("entity_id") or "").strip().lower()
        for e in rows
        if isinstance(e, dict) and str(e.get("type") or "") == "spawn_entity"
    }
    for op in _arrivals_from_location_extracts(rows, context, message):
        eid = str(op.get("entity_id") or "").strip().lower()
        if not eid or eid in existing:
            continue
        rows.append(op)
        existing.add(eid)
    return rows
