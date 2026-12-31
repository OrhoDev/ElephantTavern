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


def _character(context: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    wanted = str(name or "").strip().lower()
    for char in context.get("characters") or []:
        if isinstance(char, dict) and str(char.get("name") or "").strip().lower() == wanted:
            return char
    return None


def _held_row(context: Dict[str, Any], holder: str, row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    from engine.inventory import pocket_row

    char = _character(context, holder)
    if char is None:
        from engine.presence.carried import absent_pockets

        char = absent_pockets(context).get(str(holder or "").strip().lower())
    return pocket_row(char, row.get("item_id")) or pocket_row(char, _item_label(row))


def _holder_has_item(context: Dict[str, Any], holder: str, row: Dict[str, Any]) -> bool:
    return _held_row(context, holder, row) is not None


def _dropped_row(context: Dict[str, Any], row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The pocket row a drop line means, also by a short name or a corrected metal.

    ``compass`` is the silver compass, and ``gold necklace`` is the silver one,
    when the holder carries nothing else it could be.
    """
    from engine.story_objects import _identity_phrase

    holder = str(row.get("entity") or "")
    held = _held_row(context, holder, row)
    if held:
        return held
    label = " ".join(re.findall(r"[^\W_]+", _item_label(row).casefold()))
    plain = _identity_phrase(label)
    if not label:
        return None
    char = _character(context, holder)
    hits = []
    for item in ((char or {}).get("state") or {}).get("inventory") or []:
        name = " ".join(re.findall(r"[^\W_]+", _item_label(
            {"name": item.get("name"), "item_id": item.get("id")}
        ).casefold())) if isinstance(item, dict) else ""
        if name and (name.endswith(f" {label}") or (plain and _identity_phrase(name) == plain)):
            hits.append(item)
    return hits[0] if len(hits) == 1 else None


_POINTS_AT_IT_RE = re.compile(r"(?i)\b(?:it|them|this|that|these|those)\b")
_GIVING = (
    r"(?:giv(?:e[sn]?|ing)|gave|hand(?:s|ed|ing)?|pass(?:es|ed|ing)?|toss(?:es|ed|ing)?|"
    r"slid(?:e[s]?|ing)?|lend[s]?|lent|sell[s]?|sold|return(?:s|ed|ing)?|offer(?:s|ed|ing)?|"
    r"press(?:es|ed|ing)?|trad(?:e[sd]?|ing)|throw[sn]?|threw)"
)
_COUNT_WORDS = {
    word: n
    for n, word in enumerate(
        "one two three four five six seven eight nine ten eleven twelve".split(), start=1
    )
}
_COUNT_WORDS.update({"a": 1, "an": 1, "another": 1, "single": 1, "both": 2})


def _turn_points_at(label: str, user_input: str, turn_text: str) -> bool:
    """The beat says the thing itself (``compass``), or the player says ``it``."""
    head = _words(label)[-1:]
    return bool(head and head[0] in _words(turn_text)) or bool(
        _POINTS_AT_IT_RE.search(user_input)
    )


def _units_moved(label: str, turn_text: str, have: int) -> int:
    """How many of a stack this turn moves. ``a vial`` is one, ``the vials`` is all."""
    if have <= 1:
        return max(have, 1)
    text = str(turn_text or "").casefold()
    head = re.findall(r"[^\W_]+", label.casefold())[-1:]
    if not head:
        return have
    stem = re.escape(head[0][:-1] if head[0].endswith("s") else head[0])
    counts = "|".join(sorted(_COUNT_WORDS, key=len, reverse=True))
    said = re.search(
        rf"\b(\d+|all|every|{counts})\s+(?:of\s+)?(?:[\w'\u2019-]+\s+){{0,3}}?{stem}(?:e?s)?\b", text
    )
    if said:
        word = said.group(1)
        if word in {"all", "every"}:
            return have
        return max(1, min(have, int(word) if word.isdigit() else _COUNT_WORDS[word]))
    if head[0].endswith("s") or re.search(rf"\b{stem}e?s\b", text):
        return have
    return 1


def _gave_it(context: Dict[str, Any], giver: str, user_input: str, narration: str) -> bool:
    names = [re.escape(part) for part in giver.split() if len(part) > 2]
    if names and re.search(
        rf"(?i)\b(?:{'|'.join(names)})\b[^.!?\n]{{0,40}}?\b{_GIVING}\b", f"{user_input}\n{narration}"
    ):
        return True
    return giver.strip().lower() == _player_name(context).lower() and bool(
        re.search(rf"(?i)\bi\b[^.!?\n]{{0,40}}?\b{_GIVING}\b", user_input)
    )


def _sole_other_holder(context: Dict[str, Any], taker: str, row: Dict[str, Any]) -> str:
    """The one other person carrying this. A prop of this story may be with somebody away."""
    from engine.presence.carried import absent_pockets

    away = str(row.get("item_id") or "").lower().startswith("session-")
    holders = [
        str(char.get("name") or "")
        for char in [
            *(context.get("characters") or []),
            *(absent_pockets(context).values() if away else ()),
        ]
        if isinstance(char, dict)
        and str(char.get("name") or "").strip().lower() != taker.strip().lower()
        and _held_row(context, str(char.get("name") or ""), row)
    ]
    return holders[0] if len(holders) == 1 else ""


def _resolved_item_id(context: Dict[str, Any], row: Dict[str, Any]) -> str:
    from engine.session_items import known_item_id

    holder = _character(context, str(row.get("entity") or ""))
    return known_item_id(context, str(row.get("item_id") or ""), holder=holder) or known_item_id(
        context, _item_label(row), holder=holder
    )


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


def _band_now(context: Dict[str, Any]) -> str:
    from engine.chrono.bands import CHRONO_BANDS, band_index_for_minutes

    chrono = context.get("chrono") if isinstance(context.get("chrono"), dict) else {}
    return CHRONO_BANDS[band_index_for_minutes(chrono.get("minutes") or 0)].id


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

    def _qty(name: str, row: Dict[str, Any]) -> int:
        held = _held_row(context, name, row)
        try:
            return max(0, int(held.get("qty", 1))) if held else 0
        except (TypeError, ValueError):
            return 1

    # What each drop line takes out of a pocket. A take of the same thing in the
    # same block is the other half of that hand-over, however it was worded.
    drops: Dict[int, Dict[str, Any]] = {}
    for index, row in enumerate(rows or []):
        if row.get("kind") != "item" or row.get("op") != "drop":
            continue
        held = _dropped_row(context, row)
        if not held:
            continue
        copied = {**row, "item_id": str(held.get("id") or ""), "_grounded_item": True}
        have = _qty(str(row.get("entity") or ""), copied)
        name = str(held.get("name") or _item_label(row))
        units = _units_moved(name, turn_text, have)
        if have > units:
            copied["count"] = have - units
        drops[index] = {
            "row": copied, "units": units, "label": _item_label(row).lower(),
            "spoken": _turn_points_at(_item_label(row), user_input, turn_text)
            or _turn_points_at(name, user_input, turn_text),
        }

    def _receive(row: Dict[str, Any], units: int) -> None:
        total = _qty(str(row.get("entity") or ""), row) + units
        row["_grounded_item"] = True
        if total > 1:
            row["count"] = total
        kept.append(row)

    for index, row in enumerate(rows or []):
        kind = row.get("kind")
        if kind == "fact":
            if _fact_allowed(context, row, turn_text, take_labels=take_labels):
                kept.append(row)
            else:
                refused_other += 1
            continue
        if kind == "time" and not row.get("days") and row.get("band") == _band_now(context):
            continue  # it already is that part of the day
        if kind != "item":
            kept.append(row)
            continue
        copied = dict(row)
        resolved = _resolved_item_id(context, row)
        if resolved:
            copied["item_id"] = resolved
        taker = str(row.get("entity") or "")
        if row.get("op") == "drop":
            if index in drops:
                if drops[index]["spoken"]:
                    kept.append(drops[index]["row"])
                else:
                    refused_other += 1
            elif resolved:
                kept.append({**copied, "_grounded_item": True})
            else:
                untracked_drops += 1
            continue
        given = next(
            (
                drop for drop in drops.values()
                if drop["spoken"]
                and str(drop["row"].get("entity") or "").lower() != taker.lower()
                and (
                    drop["label"] == _item_label(row).lower()
                    or drop["row"]["item_id"] == copied["item_id"]
                )
            ),
            None,
        )
        if given:
            copied["item_id"] = given["row"]["item_id"]
            _receive(copied, given["units"])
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
        # Only the take was written. One thing is not in two pockets.
        giver = "" if not resolved or _holder_has_item(context, taker, copied) else (
            _sole_other_holder(context, taker, copied)
        )
        if giver and (
            resolved.lower().startswith("session-")
            or _gave_it(context, giver, user_input, narration)
        ):
            have = _qty(giver, copied)
            units = _units_moved(_item_label(copied), turn_text, have)
            _receive(copied, units)
            release = {
                "kind": "item", "entity": giver, "item_id": resolved, "op": "drop",
                "_grounded_item": True, "_implied": True,
            }
            if have > units:
                release["count"] = have - units
            kept.append(release)
            continue
        kept.append({**copied, "_grounded_item": True})
    return kept, refused_takes, untracked_drops, refused_other


def _record_promises(
    context: Dict[str, Any],
    rows: List[Dict[str, Any]],
    turn_text: str,
) -> tuple[List[Dict[str, Any]], int, List[str]]:
    """Open, keep, break, or drop promises. These are director state, not ESE ops.

    The third value is the wording of every promise now on file, including one
    repeated from earlier. Opening a promise needs every content word of the
    quote in this beat. The player's name may stand in for I, me, or my.
    Closing one already on file uses that same open line.
    """
    from engine.director.promises import CLOSED, record_ledger_promise, session_commitments_list

    heard = _heard_words(turn_text, _player_name(context))
    recorded: List[Dict[str, Any]] = []
    known: List[str] = []
    refused = opened = 0
    for row in rows:
        status = str(row.get("status") or "open")
        opened += status not in CLOSED
        # Closing old promises never uses up the room for new ones.
        room = status in CLOSED or opened <= MAX_PROMISE_LINES
        wanted = set(_words(row["what"]))
        grounded = bool(wanted) and wanted <= heard
        if not grounded and status in CLOSED:
            grounded = _open_promise_on_file(context, row, session_commitments_list)
        written = (
            room
            and grounded
            and record_ledger_promise(
                context, who=row["who"], other=row["to"], what=row["what"], status=status
            )
        )
        if written:
            recorded.append({"type": "promise", "predicate": status, "attribute": None})
        else:
            refused += 1
        if written or (status == "open" and grounded and room):
            known.append(row["what"])
    return recorded, refused, known


def _open_promise_on_file(context: Dict[str, Any], row: Dict[str, Any], listed) -> bool:
    """True when this closing line names a promise already open."""
    who = str(row.get("who") or "").strip().lower()
    other = str(row.get("to") or "").strip().lower()
    what = str(row.get("what") or "").strip().lower()
    if not who or not other or not what:
        return False
    from engine.director.promises import CLOSED

    for existing in listed(context):
        if str(existing.get("status") or "") in CLOSED:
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
    # Pockets first, so the cap cannot keep half of a hand-over.
    attributes.sort(key=lambda c: not str(c.get("attribute") or "").startswith("inventory."))
    limit = MAX_ATTRIBUTE_LINES + sum(1 for r in rows if r.get("_implied"))
    kept = attributes[:limit] + cap_extractions(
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

    # Somebody away who just lost a thing to a person here.
    target_entities = dict(char_entities)
    for row in rows:
        name = str(row.get("entity") or "") if row.get("_implied") else ""
        if name and not _character(context, name):
            eid = get_entity_id_by_name(name, world_id=world_id)
            if eid:
                target_entities[int(eid)] = name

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
                target_entities=target_entities,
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
        and (
            row.get("flag") == "relation_retarget"
            or (
                str(row.get("type") or "") == "attribute"
                and not str(row.get("attribute") or "").startswith("inventory.")
            )
        )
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
