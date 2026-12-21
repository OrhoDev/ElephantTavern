"""Apply a peeled narrator ledger through the existing Analyst validators.

The narrator proposes. Python still refuses bare junk (a character name as an
item, a one-word token like ``key`` alone). It does not demand that every quoted
word already appear in the prose — that choked good lines. Clear player lines
(promise, gift, correction, trust) are merged in before apply. Diagnostics count
refusals and do not keep the source line.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from engine.analyst.attributes import cap_extractions
from engine.analyst.op_dispatch import DEFAULT_OP_TYPE
from engine.analyst.validate import _build_dm_firewall
from engine.analyst.validate_ops import ValidateCtx, dispatch_validate
from engine.narration_panels.ledger_coverage import line_clues, words as _words
from engine.narration_panels.ledger_tail import ledger_changes
from engine.narration_panels.player_ledger import merge_player_rows

MAX_PROMISE_LINES = 2
# The contract allows six lines. A hand-over alone takes two of them.
MAX_ATTRIBUTE_LINES = 6

_IMPERATIVE_DOER = re.compile(
    r"(?i)\b(?:keep|lock|hold|watch|stay|guard|protect|wait)\b"
)
_PLAYER_OWES = re.compile(r"(?i)\bi\s+(?:promise|will|'ll)\b")


def _named_in_turn(phrase: str, turn_text: str) -> bool:
    """At least one content word of the phrase appears in this turn."""
    wanted = set(_words(phrase))
    return bool(wanted) and bool(wanted & set(_words(turn_text)))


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


def _new_item_allowed(context: Dict[str, Any], row: Dict[str, Any], turn_text: str) -> bool:
    """A quoted name becomes a prop when this turn named it. No hand-over regex."""
    from engine.session_items import inventory_emergent_enabled
    from engine.story_objects import bare_mint_token

    name = str(row.get("name") or "")
    if not name or row.get("op") != "take" or bare_mint_token(name):
        return False
    if _is_character_name(context, name) or not inventory_emergent_enabled(context):
        return False
    return _named_in_turn(name, turn_text)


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


def _fact_allowed(context: Dict[str, Any], row: Dict[str, Any], turn_text: str) -> bool:
    """Narrator-tagged facts: the subject has to belong to this turn or the cards.

    The value is not word-matched. That check was rejecting real corrections the
    narrator slightly rephrased.
    """
    from engine.story_objects import bare_mint_token, resolve_story_object_target

    if row.get("character"):
        return True
    subject = str(row.get("subject") or "")
    if bare_mint_token(subject) or _is_character_name(context, subject):
        return False
    if resolve_story_object_target(subject, context)[0]:
        return True
    return _named_in_turn(subject, turn_text)


def _prepare_rows(
    context: Dict[str, Any],
    rows: List[Dict[str, Any]],
    turn_text: str,
) -> tuple[List[Dict[str, Any]], int, int, int]:
    """Returns kept, refused_takes, untracked_drops, refused_other."""
    kept: List[Dict[str, Any]] = []
    refused_takes = 0
    refused_other = 0
    untracked_drops = 0
    for row in rows or []:
        kind = row.get("kind")
        if kind == "fact":
            if _fact_allowed(context, row, turn_text):
                kept.append(row)
            else:
                refused_other += 1
            continue
        if kind != "item":
            kept.append(row)
            continue
        copied = dict(row)
        resolved = _resolved_item_id(context, str(row.get("item_id") or ""))
        if resolved:
            copied["item_id"] = resolved
        elif not _new_item_allowed(context, row, turn_text):
            if row.get("op") == "drop":
                untracked_drops += 1
            else:
                refused_takes += 1
            continue
        kept.append(copied)
    return kept, refused_takes, untracked_drops, refused_other


def _fix_promise_parties(
    context: Dict[str, Any], row: Dict[str, Any], user_input: str
) -> Dict[str, Any]:
    """Flip a backwards promise when the player's line makes the doer clear."""
    from engine.director.promises import _face_name
    from engine.secrets import session_player_character

    player = str((session_player_character(context) or {}).get("name") or "").strip()
    face = str(_face_name(context, user_input) or "").strip()
    if not player or not face:
        return row
    who = str(row.get("who") or "").strip()
    other = str(row.get("to") or "").strip()
    what = str(row.get("what") or "")
    # "Keep the door locked while I am gone" — addressee must do it.
    if (
        _IMPERATIVE_DOER.search(what)
        and not _PLAYER_OWES.search(user_input)
        and who.casefold() == player.casefold()
    ):
        return {**row, "who": face, "to": player}
    # "I promise Ren I will…" — player must do it.
    if _PLAYER_OWES.search(user_input) and who.casefold() == face.casefold():
        return {**row, "who": player, "to": face if other.casefold() == player.casefold() else other}
    return row


def _record_promises(
    context: Dict[str, Any],
    rows: List[Dict[str, Any]],
    turn_text: str,
) -> tuple[List[Dict[str, Any]], int, List[str]]:
    """Open, keep, or break promises. These are director state, not ESE ops.

    The third value is the wording of every promise now on file, including one
    repeated from earlier. Wording only needs one shared content word.
    """
    from engine.director.promises import record_ledger_promise

    user_input = str(context.get("_turn_user_input") or "")
    heard = set(_words(turn_text))
    recorded: List[Dict[str, Any]] = []
    known: List[str] = []
    refused = 0
    for index, row in enumerate(rows):
        row = _fix_promise_parties(context, row, user_input)
        status = str(row.get("status") or "open")
        wanted = set(_words(row["what"]))
        grounded = bool(wanted & heard) if wanted else False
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


def commit_narrator_ledger(context: Dict[str, Any], ledger: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and apply a closed ledger. Never calls the Analyst model."""
    narration = str(context.get("_turn_narration") or "")
    user_input = str(context.get("_turn_user_input") or "")
    turn_text = f"{user_input}\n{narration}"
    all_rows = merge_player_rows(context, list(ledger.get("rows") or []), user_input)
    promise_rows = [r for r in all_rows if r.get("kind") == "promise"]
    rows, refused_takes, untracked_drops, refused_other = _prepare_rows(
        context, [r for r in all_rows if r.get("kind") != "promise"], turn_text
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
    # Analyst callback: only when a take or a promise failed, or the grammar did.
    # An embellished fact the engine passed on does not pay for a second model.
    lost = (
        refused_takes
        + refused_promises
        - (len(known_promises) - len(promises))
        + int(ledger.get("rejected_form") or 0)
    )
    if ledger.get("explicit_none") and not written:
        status = "none"
    elif written:
        status = "applied"
    else:
        status = "dropped"
    return {
        "status": status,
        "applied": len(written),
        "refused": refused,
        "rejected_form": int(ledger.get("rejected_form") or 0),
        "lost": max(0, lost),
        "committed": written,
        # For the missed-change check. It is not written to diagnostics.
        "clues": line_clues(on_file, known_promises, chars),
    }
