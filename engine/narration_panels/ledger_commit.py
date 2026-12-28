"""Apply a peeled narrator ledger through the existing Analyst validators.

The narrator proposes. Python refuses bare junk (a character name as an item, a
one-word token like ``key`` alone) and applies tagged lines. A player-named
metal prop such as ``silver necklace`` still binds a card when the ledger
closes empty. Diagnostics count refusals and do not keep the source line.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from engine.analyst.attributes import cap_extractions
from engine.analyst.op_dispatch import DEFAULT_OP_TYPE
from engine.analyst.validate import _build_dm_firewall
from engine.analyst.validate_ops import ValidateCtx, dispatch_validate
from engine.narration_panels.ledger_coverage import changes_hands, line_clues, words as _words
from engine.narration_panels.ledger_tail import ledger_changes

MAX_PROMISE_LINES = 2
# The contract allows six lines. A hand-over alone takes two of them.
MAX_ATTRIBUTE_LINES = 6
_PLAYER_PRONOUN_RE = re.compile(r"(?i)\b(?:i|me|my)\b")


def _player_name(context: Dict[str, Any]) -> str:
    from engine.secrets import session_player_character

    return str((session_player_character(context) or {}).get("name") or "").strip()


def _heard_words(turn_text: str, player_name: str = "") -> set:
    """Content words this beat used. The player's name may stand in for I, me, or my."""
    heard = set(_words(turn_text))
    if player_name and _PLAYER_PRONOUN_RE.search(str(turn_text or "")):
        heard.update(_words(player_name))
    return heard


def _fully_named_in_turn(phrase: str, turn_text: str, player_name: str = "") -> bool:
    """Every content word of the phrase appears in this turn."""
    wanted = set(_words(phrase))
    return bool(wanted) and wanted <= _heard_words(turn_text, player_name)


def _item_label(row: Dict[str, Any]) -> str:
    name = str(row.get("name") or "").strip()
    if name:
        return name
    token = str(row.get("item_id") or "").strip()
    if token.startswith("session-"):
        token = token[len("session-"):]
    return re.sub(r"[-_]+", " ", token).strip()


def _holder_has_item(context: Dict[str, Any], holder: str, row: Dict[str, Any]) -> bool:
    wanted = {
        str(row.get("item_id") or "").strip().lower(),
        _item_label(row).lower(),
    }
    wanted.discard("")
    for char in context.get("characters") or []:
        if not isinstance(char, dict):
            continue
        if str(char.get("name") or "").strip().lower() != str(holder or "").strip().lower():
            continue
        for item in (char.get("state") or {}).get("inventory") or []:
            if not isinstance(item, dict):
                continue
            ids = {
                str(item.get("id") or "").strip().lower(),
                str(item.get("library_id") or "").strip().lower(),
                str(item.get("name") or "").strip().lower(),
            }
            if wanted & ids:
                return True
    return False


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


def _new_item_allowed(
    context: Dict[str, Any],
    row: Dict[str, Any],
    turn_text: str,
    *,
    user_input: str,
    narration: str,
) -> bool:
    """A quoted name becomes a prop when this turn named it and it changed hands."""
    from engine.session_items import inventory_emergent_enabled
    from engine.story_objects import bare_mint_token

    name = _item_label(row)
    if not name or row.get("op") != "take" or bare_mint_token(name):
        return False
    if _is_character_name(context, name) or not inventory_emergent_enabled(context):
        return False
    if not _fully_named_in_turn(name, turn_text, _player_name(context)):
        return False
    return changes_hands(name, user_input, narration)


def _is_character_name(context: Dict[str, Any], name: str) -> bool:
    from engine.memory.identity import get_entity_id_by_name, world_id_from_context
    from engine.story_objects import _entity_type

    wanted = str(name or "").strip().lower()
    for char in context.get("characters") or []:
        if isinstance(char, dict) and str(char.get("name") or "").strip().lower() == wanted:
            return True
    try:
        eid = get_entity_id_by_name(name, world_id=world_id_from_context(context))
    except Exception:
        return False
    return bool(eid) and _entity_type(eid) == "character"


def _fact_allowed(
    context: Dict[str, Any],
    row: Dict[str, Any],
    turn_text: str,
    *,
    take_labels: Optional[set] = None,
) -> bool:
    """Object facts apply when this turn named that subject.

    Alias lines do not mint a new card. They bind to a card already in this
    save when this beat named the subject or the alias phrase, or to a prop
    this same ledger is taking under that name. A person or place alias
    binds to that existing entity under the same naming rule.
    """
    from engine.memory.entity_aliases import alias_value_flag, known_place_name
    from engine.story_objects import bare_mint_token, resolve_story_object_target

    subject = str(row.get("subject") or "")
    topic = str(row.get("topic") or "").strip().lower()
    player = _player_name(context)
    named = _fully_named_in_turn(subject, turn_text, player)
    alias_named = _fully_named_in_turn(str(row.get("value") or ""), turn_text, player)
    if topic == "alias":
        if alias_value_flag(row.get("value"), context, subject):
            return False
        if row.get("character") or _is_character_name(context, subject) or known_place_name(context, subject):
            return bool(named or alias_named)
    elif row.get("character"):
        return True
    if bare_mint_token(subject) or _is_character_name(context, subject):
        return False
    if topic == "alias":
        card_id, _flag = resolve_story_object_target(subject, context)
        if card_id:
            return bool(named or alias_named)
        labels = {str(x or "").strip().lower() for x in (take_labels or set())}
        return bool(named and subject.strip().lower() in labels)
    return named


def _take_allowed(
    context: Dict[str, Any],
    row: Dict[str, Any],
    turn_text: str,
    *,
    user_input: str,
    narration: str,
    resolved: str,
) -> bool:
    """A take needs this turn's whole object name, and a hand-over unless already held."""
    holder = str(row.get("entity") or "")
    if _holder_has_item(context, holder, row):
        return True
    label = _item_label(row)
    if not label or not _fully_named_in_turn(label, turn_text, _player_name(context)):
        return False
    if not changes_hands(label, user_input, narration):
        return False
    if resolved:
        return True
    return _new_item_allowed(
        context, row, turn_text, user_input=user_input, narration=narration
    )


def _prepare_rows(
    context: Dict[str, Any],
    rows: List[Dict[str, Any]],
    turn_text: str,
    *,
    user_input: str,
    narration: str,
) -> tuple[List[Dict[str, Any]], int, int, int]:
    """Returns kept, refused_takes, untracked_drops, refused_other."""
    kept: List[Dict[str, Any]] = []
    refused_takes = 0
    refused_other = 0
    untracked_drops = 0
    take_labels = {
        _item_label(row).strip().lower()
        for row in (rows or [])
        if row.get("kind") == "item" and str(row.get("op") or "take") == "take"
    }
    take_labels.discard("")
    for row in rows or []:
        kind = row.get("kind")
        if kind == "fact":
            if _fact_allowed(context, row, turn_text, take_labels=take_labels):
                kept.append(row)
            else:
                refused_other += 1
            continue
        if kind != "item":
            kept.append(row)
            continue
        copied = dict(row)
        resolved = _resolved_item_id(
            context, str(row.get("item_id") or row.get("name") or "")
        )
        if resolved:
            copied["item_id"] = resolved
        if row.get("op") == "drop":
            if resolved or _holder_has_item(context, str(row.get("entity") or ""), copied):
                kept.append(copied)
            else:
                untracked_drops += 1
            continue
        if not _take_allowed(
            context,
            copied,
            turn_text,
            user_input=user_input,
            narration=narration,
            resolved=resolved,
        ):
            refused_takes += 1
            continue
        kept.append(copied)
    return kept, refused_takes, untracked_drops, refused_other


def _record_promises(
    context: Dict[str, Any],
    rows: List[Dict[str, Any]],
    turn_text: str,
) -> tuple[List[Dict[str, Any]], int, List[str]]:
    """Open, keep, or break promises. These are director state, not ESE ops.

    The third value is the wording of every promise now on file, including one
    repeated from earlier. Opening a promise needs every content word of the
    quote in this beat. The player's name may stand in for I, me, or my.
    Keeping or breaking one already on file uses that same open line.
    """
    from engine.director.promises import record_ledger_promise, session_commitments_list

    heard = _heard_words(turn_text, _player_name(context))
    recorded: List[Dict[str, Any]] = []
    known: List[str] = []
    refused = 0
    for index, row in enumerate(rows):
        status = str(row.get("status") or "open")
        wanted = set(_words(row["what"]))
        grounded = bool(wanted) and wanted <= heard
        if not grounded and status in {"kept", "broken"}:
            grounded = _open_promise_on_file(context, row, session_commitments_list)
        written = (
            index < MAX_PROMISE_LINES
            and grounded
            and record_ledger_promise(
                context, who=row["who"], other=row["to"], what=row["what"], status=status
            )
        )
        if written:
            recorded.append({"type": "promise", "predicate": status, "attribute": None})
        else:
            refused += 1
        if written or (status == "open" and grounded and index < MAX_PROMISE_LINES):
            known.append(row["what"])
    return recorded, refused, known


def _open_promise_on_file(context: Dict[str, Any], row: Dict[str, Any], listed) -> bool:
    """True when this kept or broken line names a promise already open."""
    who = str(row.get("who") or "").strip().lower()
    other = str(row.get("to") or "").strip().lower()
    what = str(row.get("what") or "").strip().lower()
    if not who or not other or not what:
        return False
    for existing in listed(context):
        if str(existing.get("status") or "") in {"broken", "kept"}:
            continue
        if (
            str(existing.get("who") or "").strip().lower() == who
            and str(existing.get("with") or "").strip().lower() == other
            and str(existing.get("what") or "").strip().lower() == what
        ):
            return True
    return False


def commit_narrator_ledger(context: Dict[str, Any], ledger: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and apply a closed ledger. Never calls the Analyst model."""
    narration = str(context.get("_turn_narration") or "")
    user_input = str(context.get("_turn_user_input") or "")
    turn_text = f"{user_input}\n{narration}"
    all_rows = list(ledger.get("rows") or [])
    promise_rows = [r for r in all_rows if r.get("kind") == "promise"]
    rows, refused_takes, untracked_drops, refused_other = _prepare_rows(
        context,
        [r for r in all_rows if r.get("kind") != "promise"],
        turn_text,
        user_input=user_input,
        narration=narration,
    )
    changes = ledger_changes(rows)
    # The Analyst's cap of four attributes guards against a model inventing
    # changes. Item and fact lines from the ledger are already asserted.
    attributes = [c for c in changes if c.get("type") == "attribute"]
    kept = attributes[:MAX_ATTRIBUTE_LINES] + cap_extractions(
        [c for c in changes if c.get("type") != "attribute"]
    )
    overflow = len(changes) - len(kept)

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

    def _validation_status(_idx: int, ext: Dict[str, Any]) -> str:
        """Ledger-asserted rows are clean. Other types keep the extractor split."""
        from engine.analyst.validate import _physical_validator_bypass, _skip_validator_llm

        if ext.get("_ledger_asserted") or _physical_validator_bypass(ext):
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
                message=turn_text if ext.get("_ledger_asserted") else narration,
                target_entities=dict(char_entities),
                db_state=db_state,
                place_names=place_names,
                resolve_offcast_arrival_location=lambda *a, **k: None,
            ),
            str(ext.get("type") or DEFAULT_OP_TYPE),
        )

    committed = [row for row in results if row.get("committed")]
    applied_ops: List[Dict[str, Any]] = []
    if committed:
        ese_out = apply_ese_ops(
            committed,
            context,
            session_id=session_id,
            turn_number=turn_number,
            persist_changes=bool(session_id),
            char_entities=char_entities,
            turn_witnesses=list(context.get("_turn_witnesses") or chars),
            social_mode=str(context.get("_dpr_mode") or "").strip().lower() == "social",
        )
        applied_ops = [
            dict(op) for op in (ese_out or {}).get("applied_ops") or [] if op.get("committed")
        ]

    # Apply can still turn a row down (no such holder, not a card of this save).
    committed = [
        row for row in committed
        if row.get("committed") and row.get("flag") not in {"item_not_material", "not_in_scene"}
    ]
    promises, refused_promises, known_promises = _record_promises(
        context, promise_rows, turn_text
    )
    on_file = committed + [
        row for row in results if str(row.get("flag") or "").endswith("restated")
    ]
    written = [
        {
            "type": row.get("type"),
            "predicate": row.get("predicate"),
            "attribute": row.get("attribute"),
        }
        for row in committed
    ] + promises

    refused = (
        refused_takes
        + refused_other
        + refused_promises
        + untracked_drops
        + overflow
        + sum(1 for row in results if row not in committed)
    )
    # A restated fact is already on file. Any other fact Python did not save is a miss.
    lost_facts = refused_other + sum(
        1
        for row in results
        if row not in committed
        and not str(row.get("flag") or "").endswith("restated")
        and str(row.get("type") or "") == "attribute"
        and not str(row.get("attribute") or "").startswith("inventory.")
    )
    # Analyst callback: a take, promise, or fact the narrator wrote and Python
    # refused, or the grammar did. An embellished fact the engine kept does not
    # pay for a second model. A clean closed block with nothing refused skips it.
    lost = (
        refused_takes
        + refused_promises
        - (len(known_promises) - len(promises))
        + lost_facts
        + int(ledger.get("rejected_form") or 0)
    )
    if ledger.get("explicit_none") and not written:
        status = "none"
    elif written:
        status = "applied"
    else:
        status = "dropped"
    from engine.memory.entity_aliases import bind_beat_entity_aliases
    from engine.story_objects import bind_beat_props

    bind_beat_props(context, turn_number=turn_number)
    bind_beat_entity_aliases(context, turn_number=turn_number)
    return {
        "status": status,
        "applied": len(written),
        "refused": refused,
        "rejected_form": int(ledger.get("rejected_form") or 0),
        "lost": max(0, lost),
        "committed": written,
        # For the missed-change check. It is not written to diagnostics.
        "clues": line_clues(on_file, known_promises, chars),
        # Replayed when a draft switch, failed regenerate, or rewind rebuilds this turn.
        "ops": applied_ops,
    }
