"""Spawn roster characters the narrator named as present.

The narrator proposes names. Python resolves them against the world roster
and applies ``spawn_entity``. Unknown roles are dropped. People the tag
omits stay where they are.

When a place commits and the player line already named a roster person,
Python attaches them the same way even if the narrator forgot ``<present>``.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from engine.presence.arrival import _allow_spawn
from engine.presence.roster import is_entity_in_active_scene, resolve_world_entity_key


def _mention_is_negated(token: str, blob: str) -> bool:
    """True for leave-behind / without / no / not-about framing of a name."""
    esc = re.escape(token)
    return bool(
        re.search(
            rf"(?ix)\b(?:"
            rf"not(?:\s+\w+){{0,3}}\s+{esc}"
            rf"|without\s+{esc}"
            rf"|no\s+{esc}"
            rf"|(?:leave|leaving|left)(?:\s+behind)?\s+{esc}"
            rf"|{esc}\s+stays?"
            rf")\b",
            blob,
        )
    )


def roster_names_mentioned_in_text(
    context: Dict[str, Any],
    text: str,
) -> List[str]:
    """World-roster display names that appear in ``text`` (full or first name)."""
    if not isinstance(context, dict):
        return []
    blob = str(text or "")
    if not blob.strip():
        return []
    sm = context.get("state_manager")
    chars = getattr(sm, "characters", None) or {}
    if not isinstance(chars, dict) or not chars:
        return []
    player = str(context.get("user_character") or "").strip().lower()
    candidates: List[str] = []
    for key, data in chars.items():
        if not isinstance(data, dict):
            continue
        name = str(data.get("name") or "").strip()
        if not name:
            continue
        low = name.lower()
        key_low = str(key or "").strip().lower()
        if player and (low == player or key_low == player):
            continue
        candidates.append(name)
    candidates.sort(key=len, reverse=True)
    found: List[str] = []
    claimed: set[str] = set()
    for name in candidates:
        low = name.lower()
        if low in claimed:
            continue
        if re.search(rf"(?i)(?<!\w){re.escape(name)}(?!\w)", blob):
            if not _mention_is_negated(name, blob):
                found.append(name)
                claimed.add(low)
            continue
        parts = name.split()
        if len(parts) >= 2:
            first = parts[0]
            if len(first) >= 3 and re.search(
                rf"(?i)(?<!\w){re.escape(first)}(?!\w)", blob
            ):
                if _mention_is_negated(first, blob) or _mention_is_negated(name, blob):
                    continue
                found.append(name)
                claimed.add(low)
    return found


def apply_narrator_present(
    context: Dict[str, Any],
    names: List[str],
    *,
    evidence: str = "narrator_present",
) -> Dict[str, Any]:
    """Allowlist and spawn each resolved name that is not already in the scene."""
    if not isinstance(context, dict):
        return {"spawned": [], "dropped": [], "already": [], "left": []}
    spawned: List[str] = []
    dropped: List[Dict[str, str]] = []
    already: List[str] = []
    seen: set[str] = set()
    for raw in names or []:
        name = " ".join(str(raw or "").split())
        if not name or name.lower() == "none":
            continue
        key = resolve_world_entity_key(name, context)
        if not key:
            dropped.append({"name": name, "flag": "entity_not_in_scene"})
            continue
        low = key.lower()
        if low in seen:
            continue
        seen.add(low)
        if is_entity_in_active_scene(key, context):
            already.append(name)
            continue
        _allow_spawn(context, key, name)
        from engine.ese_apply import apply_ese_ops

        ledger = apply_ese_ops(
            [
                {
                    "type": "spawn_entity",
                    "entity_id": key,
                    "evidence": evidence,
                    "confidence": 0.9,
                    "committed": True,
                }
            ],
            context,
            persist_changes=False,
        )
        ops = ledger.get("applied_ops") if isinstance(ledger, dict) else None
        committed = any(
            isinstance(op, dict)
            and op.get("type") == "spawn_entity"
            and op.get("committed") is not False
            for op in (ops or [])
        )
        if committed or is_entity_in_active_scene(key, context):
            spawned.append(str((ops or [{}])[0].get("spawned_name") or name) if ops else name)
        else:
            dropped.append({"name": name, "flag": "entity_not_in_scene"})
    return {"spawned": spawned, "dropped": dropped, "already": already, "left": []}


def apply_narrator_remain(
    context: Dict[str, Any],
    names: List[str],
    *,
    evidence: str = "narrator_remain",
) -> Dict[str, Any]:
    """Party-split cast: ``names`` are who stays with the player.

    Spawns missing allowlisted roster names, then despawns scene NPCs not listed.
    Never removes the session player.
    """
    from engine.context import is_session_player
    from engine.presence.roster import remove_entity_from_active_scene

    cast = apply_narrator_present(context, names, evidence=evidence)
    remain_keys: set[str] = set()
    for raw in names or []:
        name = " ".join(str(raw or "").split())
        if not name or name.lower() == "none":
            continue
        key = resolve_world_entity_key(name, context)
        if key:
            remain_keys.add(key.lower())
    left: List[str] = []
    for row in list(context.get("characters") or []):
        if not isinstance(row, dict) or is_session_player(row, context):
            continue
        shown = str(row.get("name") or "").strip()
        if not shown:
            continue
        key = resolve_world_entity_key(shown, context) or shown
        if key.lower() in remain_keys:
            continue
        ok, removed = remove_entity_from_active_scene(key, context)
        if ok and removed:
            left.append(str(removed))
    cast["left"] = left
    return cast


def attach_roster_named_in_turn(
    context: Dict[str, Any],
    text: str,
    *,
    evidence: str = "player_named_on_place",
) -> Dict[str, Any]:
    """Spawn roster people the player already named when a place commits."""
    return apply_narrator_present(
        context,
        roster_names_mentioned_in_text(context, text),
        evidence=evidence,
    )
