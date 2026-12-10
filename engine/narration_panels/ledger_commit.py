"""Apply a peeled narrator ledger through the existing Analyst validators.

Unknown catalog ids are refused here so this path never mints a session item.
Diagnostics count refusals and do not keep the source line.
"""

from __future__ import annotations

from typing import Any, Dict, List

from engine.analyst.attributes import cap_extractions
from engine.analyst.op_dispatch import DEFAULT_OP_TYPE
from engine.analyst.validate import _build_dm_firewall
from engine.analyst.validate_ops import ValidateCtx, dispatch_validate
from engine.narration_panels.ledger_tail import ledger_changes


def _resolved_item_id(context: Dict[str, Any], token: str) -> str:
    from engine.inventory import resolve_catalog_item_key
    from engine.session_items import effective_items_catalog

    catalog = effective_items_catalog(context)
    found = ""
    if isinstance(catalog, dict):
        found = str(resolve_catalog_item_key(catalog, token) or "")
    if found:
        return found
    sm = context.get("state_manager")
    base = getattr(sm, "items_catalog", None) or {}
    if isinstance(base, dict):
        return str(resolve_catalog_item_key(base, token) or "")
    return ""


def _prepare_rows(context: Dict[str, Any], rows: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], int]:
    kept: List[Dict[str, Any]] = []
    refused = 0
    for row in rows or []:
        if row.get("kind") != "item":
            kept.append(row)
            continue
        resolved = _resolved_item_id(context, str(row.get("item_id") or ""))
        if not resolved:
            refused += 1
            continue
        copied = dict(row)
        copied["item_id"] = resolved
        kept.append(copied)
    return kept, refused


def commit_narrator_ledger(context: Dict[str, Any], ledger: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and apply a closed ledger. Never calls the Analyst model."""
    rows, refused_ids = _prepare_rows(context, list(ledger.get("rows") or []))
    changes = ledger_changes(rows)
    kept = cap_extractions(changes)
    overflow = max(0, len(changes) - len(kept))

    from engine.ese_apply import apply_ese_ops
    from engine.memory_store import (
        get_entity_id_by_name,
        get_non_character_entities,
        resolve_entity_attributes_for_context,
        resolve_memory_event_id,
        world_id_from_context,
    )

    try:
        world_id = world_id_from_context(context)
    except ValueError:
        world_id = "isolated"
    session_id = None
    if str(context.get("memory_session_id") or "").strip():
        try:
            session_id = resolve_memory_event_id(context)
        except Exception:
            session_id = None
    try:
        turn_number = int(context.get("turn_count") or 0)
    except (TypeError, ValueError):
        turn_number = 0

    chars = [
        str(c.get("name") or "").strip()
        for c in (context.get("characters") or [])
        if isinstance(c, dict) and str(c.get("name") or "").strip()
    ]
    char_entities: Dict[int, str] = {}
    for name in chars:
        try:
            eid = get_entity_id_by_name(name, world_id=world_id)
        except Exception:
            eid = None
        if eid:
            char_entities[int(eid)] = name

    db_state: Dict[str, Any] = {}
    if char_entities:
        try:
            bulk = resolve_entity_attributes_for_context(list(char_entities.keys()), context)
        except Exception:
            bulk = {}
        for eid, name in char_entities.items():
            db_state[name] = bulk.get(eid, {}) if isinstance(bulk, dict) else {}

    place_names = set()
    scene = str(context.get("scene") or "").strip()
    if scene:
        place_names.add(scene.lower())
    try:
        for obj_name in (get_non_character_entities(world_id=world_id) or {}):
            if str(obj_name).strip():
                place_names.add(str(obj_name).strip().lower())
    except Exception:
        pass

    agenda_allowlist: set = set()
    if session_id:
        try:
            from engine.agenda_manager import complete_agenda_allowlist

            agenda_allowlist = complete_agenda_allowlist(int(session_id), world_id, chars)
        except Exception:
            agenda_allowlist = set()

    dm_firewall = _build_dm_firewall(context)
    results: List[Dict[str, Any]] = []
    message = str(context.get("_turn_narration") or "")

    def _validation_status(_idx: int, ext: Dict[str, Any]) -> str:
        """Same clean/ambiguous split the extractor uses, without a validator LLM.

        Physical rows and high-confidence skips are clean. Everything else stays
        ambiguous, so a ledger line cannot skip a gate the extractor would hit.
        """
        from engine.analyst.validate import _physical_validator_bypass, _skip_validator_llm

        if _physical_validator_bypass(ext):
            return "clean"
        social_mode = str(context.get("_dpr_mode") or "").strip().lower() == "social"
        if _skip_validator_llm(ext, dm_firewall, social_mode=social_mode):
            return "clean"
        return "ambiguous"

    for idx, ext in enumerate(kept):
        dispatch_validate(
            ValidateCtx(
                ext=ext,
                idx=idx,
                results=results,
                context=context,
                persist_changes=bool(session_id),
                dm_firewall=dm_firewall,
                world_id=world_id,
                agenda_allowlist=agenda_allowlist,
                char_entities=char_entities,
                session_id=session_id,
                turn_number=turn_number,
                turn_witnesses=list(context.get("_turn_witnesses") or chars),
                validation_status_for=_validation_status,
                message=message,
                target_entities=dict(char_entities),
                db_state=db_state,
                place_names=place_names,
                resolve_offcast_arrival_location=lambda *a, **k: None,
            ),
            str(ext.get("type") or DEFAULT_OP_TYPE),
        )

    committed = [row for row in results if row.get("committed")]
    if committed:
        apply_ese_ops(
            committed,
            context,
            session_id=session_id,
            turn_number=turn_number,
            persist_changes=bool(session_id),
            char_entities=char_entities,
            turn_witnesses=list(context.get("_turn_witnesses") or chars),
            social_mode=str(context.get("_dpr_mode") or "").strip().lower() == "social",
        )

    refused = refused_ids + overflow + sum(1 for row in results if not row.get("committed"))
    if ledger.get("explicit_none") and not committed:
        status = "none"
    elif committed:
        status = "applied"
    else:
        status = "dropped"
    return {
        "status": status,
        "applied": len(committed),
        "refused": refused,
        "rejected_form": int(ledger.get("rejected_form") or 0),
        "committed": [
            {
                "type": row.get("type"),
                "predicate": row.get("predicate"),
                "attribute": row.get("attribute"),
            }
            for row in committed
        ],
    }
