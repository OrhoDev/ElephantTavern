"""Apply combat HP/energy from turn signals (Python math) before analyst extract."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set, Tuple

from engine.technique_mechanics import (
    NPC_TECHNIQUE_ABORT_ACTION,
    lookup_technique_entry,
)


def _combat_turn_active(tc: Any) -> bool:
    if bool((tc.diagnostics or {}).get("command_mode")):
        return False
    systems = (tc.context or {}).get("systems") or {}
    if systems.get("techniques") is False:
        return False
    dpr = (tc.diagnostics or {}).get("dpr") or {}
    if str(dpr.get("mode") or "").lower() == "combat":
        return True
    if bool((tc.context or {}).get("combat_active")):
        return True
    if bool(getattr(tc, "is_combat", False)):
        return True
    return False


def _technique_severity(tech_key: str, catalog: Optional[Dict[str, Any]]) -> str:
    """The authored damage level, or ``""`` when the technique has none."""
    entry = lookup_technique_entry(tech_key, catalog)
    raw = entry.get("mechanics") if isinstance(entry, dict) else None
    mech = raw if isinstance(raw, dict) else {}
    sev = str(mech.get("impact_severity") or mech.get("damage_tier") or "").strip().lower()
    if sev in ("minor", "medium", "major", "fatal", "none"):
        return sev
    return ""


def _resolve_character(context: Dict[str, Any], spec: str) -> Optional[Dict[str, Any]]:
    from engine.combat_state import is_defeated
    from engine.context import get_active_character, is_session_player

    needle = str(spec or "").strip()
    if not needle:
        return None
    char = get_active_character(context, needle)
    if char and not is_session_player(char, context) and not is_defeated(char):
        return char
    if char and is_session_player(char, context) and not is_defeated(char):
        return char
    low = needle.lower()
    for row in context.get("characters") or []:
        if not isinstance(row, dict):
            continue
        cid = str(row.get("character_id") or row.get("char_key") or "").strip().lower()
        name = str(row.get("name") or "").strip().lower()
        if low in (cid, name) or (name and low in name):
            if not is_defeated(row):
                return row
    return None


def _name_mentioned_in_user(name: str, user_lower: str) -> bool:
    """True when the full display name or a first name (>=3 chars) appears in the line."""
    import re

    full = str(name or "").strip()
    if not full:
        return False
    low = full.lower()
    if low in user_lower:
        return True
    parts = full.split()
    if len(parts) >= 2:
        first = parts[0]
        if len(first) >= 3 and re.search(
            rf"(?i)(?<!\w){re.escape(first)}(?!\w)", user_lower
        ):
            return True
    return False


def _directed_order_victim(tc: Any, directive: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Someone the order names besides the NPC who was told to act.

    Roster order is not a target. The acting NPC is not their own victim.
    """
    from engine.combat_state import is_defeated

    context = tc.context or {}
    user = str(getattr(tc, "user_input", "") or "").lower()
    actor_name = str(directive.get("npc") or "").strip().lower()
    actor_id = str(directive.get("character_id") or "").strip().lower()
    for row in context.get("characters") or []:
        if not isinstance(row, dict) or is_defeated(row):
            continue
        name = str(row.get("name") or "").strip()
        cid = str(row.get("character_id") or row.get("char_key") or "").strip().lower()
        if actor_name and name.lower() == actor_name:
            continue
        if actor_id and cid and cid == actor_id:
            continue
        if name and _name_mentioned_in_user(name, user):
            return row
    return None


def _infer_player_attack_target(tc: Any) -> Optional[Dict[str, Any]]:
    """NPC the player line names.

    Roster order is not a target. An omitted name deals no HP, even when
    only one living NPC is present.
    """
    from engine.combat_state import is_defeated
    from engine.context import is_session_player

    context = tc.context or {}
    user = str(tc.user_input or "").lower()
    for row in context.get("characters") or []:
        if not isinstance(row, dict) or is_session_player(row, context):
            continue
        if is_defeated(row):
            continue
        name = str(row.get("name") or "").strip()
        if name and _name_mentioned_in_user(name, user):
            return row
    return None


def _technique_named_in_action(
    action: str,
    catalog: Optional[Dict[str, Any]],
) -> Optional[str]:
    """Catalog id when an NPC action names a technique in this turn's catalog."""
    if not isinstance(catalog, dict) or not catalog:
        return None
    import re

    from engine.technique_mechanics import claimed_named_technique

    labels: List[Tuple[str, str]] = []
    for tid, entry in catalog.items():
        key = str(tid or "").strip()
        if not key:
            continue
        labels.append((key, key))
        if isinstance(entry, dict):
            name = str(entry.get("name") or "").strip()
            if name and name.lower() != key.lower():
                labels.append((key, name))
    claimed = claimed_named_technique(action)
    if claimed:
        needle = claimed.strip().lower()
        for tid, label in labels:
            if label.strip().lower() == needle:
                return tid
    hay = re.sub(r"[*.,!?]", "", str(action or "").lower())
    for tid, label in sorted(labels, key=lambda pair: len(pair[1]), reverse=True):
        lab = label.strip().lower()
        if len(lab) < 3 and lab.isascii():
            continue
        if lab and re.search(rf"(?<![a-z0-9]){re.escape(lab)}(?![a-z0-9])", hay):
            return tid
    return None


def _iter_intent_rows(tc: Any) -> List[Dict[str, Any]]:
    parsed = getattr(tc, "parsed_decisions", None)
    rows: List[Dict[str, Any]] = []
    if not isinstance(parsed, dict):
        return rows
    actions = parsed.get("actions")
    if isinstance(actions, list):
        for item in actions:
            if isinstance(item, dict):
                rows.append(item)
        return rows
    for key, val in parsed.items():
        if key in ("environment", "environment_event", "env"):
            continue
        if isinstance(val, dict):
            rows.append({"actor_name": key, **val})
    return rows


def _apply_vitals_row(
    character: Dict[str, Any],
    severity: str,
    context: Dict[str, Any],
    turn_events: Optional[List[Dict[str, Any]]],
    vitals_applied: Dict[str, Set[str]],
) -> bool:
    from engine.vitals_apply import apply_vitals_delta

    if severity in ("", "none"):
        return False
    delta = {
        "entity": str(character.get("name") or ""),
        "impact_severity": severity,
        "ce_delta": 0,
        "condition_applied": "none",
        "condition_removed": "none",
        "confidence": 1.0,
    }
    changed, kinds = apply_vitals_delta(character, delta, context, turn_events)
    if not changed or not kinds:
        return False
    key = str(character.get("name") or "").strip().lower()
    vitals_applied.setdefault(key, set()).update(kinds)
    return True


def resolve_and_apply_combat_vitals(tc: Any) -> Dict[str, Any]:
    """Apply named-technique and NPC-intent vitals in memory. Returns diagnostics payload.

    A technique with a damage level rolls inside that level's range, whoever uses it.
    One without a level only hurts through ``/use``: naming it in a sentence is not a hit.
    """
    out: Dict[str, Any] = {"applied": [], "skipped": "not_combat"}
    if not _combat_turn_active(tc):
        return out

    context = tc.context or {}
    catalog = getattr(tc.state, "techniques_catalog", None) if getattr(tc, "state", None) else None
    vitals_applied: Dict[str, Set[str]] = {}
    turn_events = getattr(tc, "turn_events", None)
    applied_entities: Set[str] = set()

    if getattr(tc, "is_combat", False) and getattr(tc, "tech_name", ""):
        target = _infer_player_attack_target(tc)
        if target:
            sev = _technique_severity(str(tc.tech_name), catalog)
            if not sev and getattr(tc, "tech_by_command", False):
                sev = "medium"
            name_key = str(target.get("name") or "").strip().lower()
            if name_key and name_key not in applied_entities:
                if _apply_vitals_row(target, sev, context, turn_events, vitals_applied):
                    applied_entities.add(name_key)
                    out["applied"].append(
                        {"entity": target.get("name"), "severity": sev, "source": "player_technique"}
                    )

    directive = {}
    diag = getattr(tc, "diagnostics", None)
    if isinstance(diag, dict) and isinstance(diag.get("technique_directive"), dict):
        directive = diag["technique_directive"]
    if directive.get("committed") and str(directive.get("tech") or "").strip():
        victim = _directed_order_victim(tc, directive)
        if victim:
            sev = _technique_severity(str(directive.get("tech") or ""), catalog)
            name_key = str(victim.get("name") or "").strip().lower()
            if name_key and name_key not in applied_entities:
                if _apply_vitals_row(victim, sev, context, turn_events, vitals_applied):
                    applied_entities.add(name_key)
                    out["applied"].append(
                        {
                            "entity": victim.get("name"),
                            "severity": sev,
                            "source": "npc_directive",
                            "actor": directive.get("npc"),
                        }
                    )

    for row in _iter_intent_rows(tc):
        action = str(row.get("action") or row.get("do") or "").strip()
        if not action or NPC_TECHNIQUE_ABORT_ACTION in action:
            continue
        target_spec = str(row.get("target") or row.get("target_id") or row.get("at") or "").strip()
        if not target_spec:
            continue
        victim = _resolve_character(context, target_spec)
        if not victim:
            continue
        actor_name = str(row.get("actor_name") or row.get("who") or row.get("actor_id") or "").strip()
        from engine.context import is_session_player

        actor = _resolve_character(context, actor_name) if actor_name else None
        if actor and is_session_player(actor, context):
            continue
        name_key = str(victim.get("name") or "").strip().lower()
        if not name_key or name_key in applied_entities:
            continue
        tech_key = _technique_named_in_action(action, catalog)
        severity = _technique_severity(tech_key, catalog) if tech_key else ""
        if _apply_vitals_row(victim, severity, context, turn_events, vitals_applied):
            applied_entities.add(name_key)
            out["applied"].append(
                {
                    "entity": victim.get("name"),
                    "severity": severity,
                    "source": "npc_intent",
                    "actor": actor_name,
                }
            )

    if vitals_applied:
        from engine.combat_state import sync_incapacitation_from_hp

        for char in context.get("characters") or []:
            if isinstance(char, dict):
                sync_incapacitation_from_hp(char)
        committed = {k: sorted(v) for k, v in vitals_applied.items()}
        context["_turn_vitals_committed"] = committed
        tc.diagnostics["python_vitals"] = out
        tc.diagnostics["vitals_applied"] = committed
        out["skipped"] = None
        out["vitals_applied"] = committed
    else:
        out["skipped"] = "no_targets"
    return out
