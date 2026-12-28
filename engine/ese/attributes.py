"""ESE submodule."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

def _possession_target_qty(new_value: Any, current_qty: int) -> int:
    """Units the character should hold after an ``inventory.<id>`` flag change."""
    if isinstance(new_value, bool):
        return max(current_qty, 1) if new_value else 0
    if isinstance(new_value, (int, float)):
        return max(0, int(new_value))
    text = str(new_value or "").strip().lower()
    if text in ("false", "no", "none", "null", "gone", "lost", "dropped", "0", ""):
        return 0
    try:
        return max(0, int(float(text)))
    except ValueError:
        return max(current_qty, 1)


def _existing_inventory_attribute(
    change: Dict[str, Any],
    context: Dict[str, Any],
    attribute: str,
) -> bool:
    """True when this entity already has ``inventory.<token>`` stored.

    A loss of that row is a real change. It is not a mint and it does not
    require a catalog id.

    The lookup uses the save id already on the op context (``memory_event_id``,
    otherwise ``memory_session_id``). Another save's row does not count. A
    context with neither id stays unscoped, the same read as before.
    """
    from engine.memory.attributes import get_active_attributes
    from engine.memory.identity import get_entity_id_by_name, world_id_from_context

    eid = change.get("_entity_id") or change.get("entity_id")
    if not eid:
        try:
            world_id = world_id_from_context(context)
        except ValueError:
            return False
        eid = get_entity_id_by_name(str(change.get("entity") or ""), world_id=world_id)
    if not eid:
        return False
    key = str(attribute or "").strip().lower()
    session_ref = None
    if isinstance(context, dict):
        event_id = context.get("memory_event_id")
        if event_id is not None and str(event_id).strip() != "":
            session_ref = event_id
        else:
            raw_session = context.get("memory_session_id")
            if raw_session is not None and str(raw_session).strip() != "":
                session_ref = raw_session
    if session_ref is None:
        attrs = get_active_attributes(int(eid))
    else:
        attrs = get_active_attributes(int(eid), session_id=session_ref)
    return any(str(name).strip().lower() == key for name in attrs)


def _apply_inventory_attribute(
    change: Dict[str, Any],
    attribute: str,
    context: Dict[str, Any],
    turn_events: Optional[List[Dict[str, Any]]],
    *,
    turn_number: int = 0,
) -> bool:
    """Route an analyst ``inventory.<id>`` flag into the pocket and the card.

    A concrete id the Analyst named is registered as a session row when it is
    not already in the catalog. ``pay``, ``take``, ``key``, and ``ring`` alone
    do not mint. The card and the pocket are the same apply.
    """
    from engine.context import get_active_character
    from engine.inventory import (
        add_item,
        item_qty,
        pocket_row,
        remove_item,
        resolve_catalog_item_key,
    )
    from engine.session_items import (
        adopt_pocket_item,
        effective_items_catalog,
        inventory_emergent_enabled,
        known_item_id,
        register_session_item,
    )
    from engine.story_objects import bare_mint_token

    token = attribute.split(".", 1)[1].strip() if "." in attribute else ""
    if not token:
        return False

    entity_name = str(change.get("entity") or "")
    target = get_active_character(context, entity_name)
    absent_body = None
    if target is None:
        from engine.presence.carried import edit_absent_pocket

        absent_body = edit_absent_pocket(context, entity_name)
        target = absent_body

    item_id = known_item_id(context, token, holder=target)
    catalog = effective_items_catalog(context)
    if item_id and not resolve_catalog_item_key(catalog, item_id):
        # Carried, but in no catalog: ``/give``, or a mint that aged out.
        for char in [target, *(context.get("characters") or [])]:
            row = pocket_row(char, item_id) if isinstance(char, dict) else None
            if row:
                adopt_pocket_item(context, row, turn_number=turn_number)
                catalog = effective_items_catalog(context)
                break
    if target:
        current = item_qty(target, item_id) if item_id else item_qty(target, token)
    else:
        current = 0

    wanted = _possession_target_qty(change.get("new_value"), current if item_id else 0)

    if not item_id:
        sm = context.get("state_manager")
        base = getattr(sm, "items_catalog", None) or {}
        if isinstance(base, dict) and resolve_catalog_item_key(base, token):
            item_id = resolve_catalog_item_key(base, token)
        elif wanted <= 0:
            if _existing_inventory_attribute(change, context, attribute):
                return True
            return False
        elif bare_mint_token(token) or not inventory_emergent_enabled(context):
            change["flag"] = "item_not_material"
            return False
        else:
            row = register_session_item(
                context, token, turn_number=turn_number,
                display_name=str(change.get("_item_name") or ""),
            )
            if not row:
                change["flag"] = "item_not_material"
                return False
            item_id = str(row.get("id") or "")
            catalog = effective_items_catalog(context)
            change["session_minted"] = True
    if item_id:
        change["item_id"] = item_id

    if not item_id:
        return False

    if not target:
        change["flag"] = "not_in_scene"
        return False

    current = item_qty(target, item_id)
    wanted = _possession_target_qty(change.get("new_value"), current)
    if wanted == current:
        return True

    entry = catalog.get(item_id) if isinstance(catalog, dict) else None
    label = str((entry or {}).get("name") or item_id)
    who = str(target.get("name") or change.get("entity") or "Someone")

    if wanted > current:
        add_item(target, {"id": item_id, "qty": wanted - current}, catalog=catalog)
        text = f"{who} obtained {label}."
    else:
        remove_item(target, item_id, current - wanted)
        text = f"{who} no longer carries {label}."
    from engine.story_objects import sync_pocket_card

    # Giving some of a stack away does not make the giver its holder again.
    if wanted > current or wanted <= 0:
        sync_pocket_card(
            context,
            holder=target,
            catalog_id=item_id,
            label=label,
            held=wanted > 0,
            turn_number=turn_number,
        )
    if absent_body is not None:
        from engine.presence.carried import commit_absent_pocket

        commit_absent_pocket(context, absent_body)
    if turn_events is not None:
        turn_events.append({"type": "system", "text": text})
    return True


def _resolve_catalog_technique_id(context: Dict[str, Any], token: str) -> Optional[str]:
    from engine.technique_mechanics import lookup_technique_entry

    sm = context.get("state_manager")
    catalog = getattr(sm, "techniques_catalog", None) if sm is not None else None
    entry = lookup_technique_entry(token, catalog if isinstance(catalog, dict) else None)
    if not entry:
        return None
    tid = str(entry.get("id") or token).strip()
    return tid or None


def _character_known_techniques(char: Dict[str, Any]) -> set:
    known = set()
    for t in char.get("base_techniques") or []:
        s = str(t or "").strip()
        if s:
            known.add(s.lower())
    st = char.get("state") or {}
    for t in st.get("unlocked_techniques") or []:
        s = str(t or "").strip()
        if s:
            known.add(s.lower())
    return known


def _character_base_techniques(char: Dict[str, Any]) -> set:
    out = set()
    for t in char.get("base_techniques") or []:
        s = str(t or "").strip().lower()
        if s:
            out.add(s)
    return out


def _technique_unlock_is_revoke(new_value: Any) -> bool:
    if new_value is None:
        return False
    if isinstance(new_value, bool):
        return not new_value
    if isinstance(new_value, (int, float)):
        return int(new_value) <= 0
    text = str(new_value or "").strip().lower()
    return text in ("false", "no", "none", "null", "gone", "lost", "dropped", "0", "")


def _apply_technique_unlock_attribute(
    change: Dict[str, Any],
    attribute: str,
    context: Dict[str, Any],
    turn_events: Optional[List[Dict[str, Any]]],
) -> bool:
    from engine.analyst.attributes import is_technique_unlock_key
    from engine.context import get_active_character

    if not is_technique_unlock_key(attribute):
        return True

    systems = context.get("systems") or {}
    if not systems.get("techniques", True):
        change["flag"] = "techniques_disabled"
        return False

    parts = attribute.split(".")
    token = parts[1].strip() if len(parts) >= 2 else ""
    if not token:
        return False

    revoke = _technique_unlock_is_revoke(change.get("new_value"))
    if not revoke and not change.get("new_value") and change.get("new_value") is not False:
        return True

    tech_id = _resolve_catalog_technique_id(context, token)
    if not tech_id:
        return False

    target = get_active_character(context, str(change.get("entity") or ""))
    if not target:
        change["technique_id"] = tech_id
        return True

    from engine.catalog_patches import technique_label_for_prompt

    sm = context.get("state_manager")
    catalog = getattr(sm, "techniques_catalog", None) if sm is not None else None
    label = technique_label_for_prompt(tech_id, catalog if isinstance(catalog, dict) else None)
    who = str(target.get("name") or change.get("entity") or "Someone")
    st = target.setdefault("state", {})
    unlocked = [str(u).strip() for u in (st.get("unlocked_techniques") or []) if str(u).strip()]
    tech_low = tech_id.lower()
    base = _character_base_techniques(target)

    if revoke:
        in_unlocked = any(u.lower() == tech_low for u in unlocked)
        if in_unlocked:
            st["unlocked_techniques"] = [u for u in unlocked if u.lower() != tech_low]
            change["technique_id"] = tech_id
            if turn_events is not None:
                turn_events.append(
                    {"type": "system", "text": f"{who} no longer has {label} unlocked."}
                )
            return True
        if tech_low in base:
            change["flag"] = "technique_base_loadout"
            return True
        change["flag"] = "technique_not_unlocked"
        return True

    known = _character_known_techniques(target)
    if tech_low in known:
        change["flag"] = "technique_already_known"
        return True

    unlocked.append(tech_id)
    st["unlocked_techniques"] = unlocked
    change["technique_id"] = tech_id
    if turn_events is not None:
        turn_events.append({"type": "system", "text": f"{who} learned {label}."})
    return True


def _known_status_value(raw: Any) -> Optional[str]:
    """Keep catalogued/legacy status tokens; drop invented labels."""
    from engine.status_mechanics import status_is_known

    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    parts = [p.strip() for p in str(raw).split(",") if str(p).strip()]
    if not parts:
        return None
    known = [p for p in parts if status_is_known(p)]
    if not known:
        return None
    return ", ".join(known)

