"""Ask the narrator for a ledger close when the first reply missed one.

The prose the player already saw stays. This hop writes only a ``<ledger>``.
Python still peels, validates, and applies. A written ``none`` or a closed
grammatical block is trusted. Repair runs only when the close is missing or cut.
Restated on-file rows that the draft did not write are stripped. An empty
remainder closes as ``none``.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple

from engine.narration_panels.ledger_commit import (
    _fully_named_in_turn,
    _holder_has_item,
    _item_label,
    _player_name,
)
from engine.narration_panels.ledger_tail import _format_ledger_row, item_slug, peel_ledger_tail

REPAIR_TEMPERATURE = 0.2
REPAIR_MAX_TOKENS = 220


def _roster_names(roster: Optional[Iterable[Any]]) -> List[str]:
    names: List[str] = []
    for row in roster or []:
        if isinstance(row, dict):
            name = str(row.get("name") or "").strip()
        else:
            name = str(row or "").strip()
        if name and name.lower() != "narrator":
            names.append(name)
    return names


def ledger_repair_reason(
    ledger: Optional[Dict[str, Any]],
    user_input: str = "",
    *,
    roster: Optional[Iterable[Any]] = None,
    memory_enabled: bool = True,
    command_mode: bool = False,
    ledger_frozen: bool = False,
    display_rollback: bool = False,
) -> str:
    """Why this turn should ask for a ledger close, or empty when it should not."""
    _ = user_input, roster
    if not memory_enabled or command_mode or ledger_frozen or display_rollback:
        return ""
    block = ledger if isinstance(ledger, dict) else {}
    if not block.get("closed") or block.get("force_callback"):
        return "absent"
    return ""


def draft_ledger_lines(ledger: Optional[Dict[str, Any]]) -> List[str]:
    lines: List[str] = []
    for row in (ledger or {}).get("rows") or []:
        if not isinstance(row, dict):
            continue
        line = _format_ledger_row(row)
        if line:
            lines.append(line)
    return lines


def repair_prompt(
    *,
    user_input: str,
    narration: str,
    roster: Optional[Iterable[Any]] = None,
    ledger: Optional[Dict[str, Any]] = None,
) -> Tuple[str, str]:
    """System + user text for a ledger-only close."""
    names = _roster_names(roster)
    name_line = ", ".join(names) if names else "the live roster"
    draft = draft_ledger_lines(ledger)
    draft_block = "\n".join(draft) if draft else "(none yet)"
    # People who are not in the story: a copied example then names nobody on the
    # roster and is refused, instead of becoming a promise between two real people.
    giver, receiver = "Person One", "Person Two"
    system = (
        "Write only one closed <ledger> for this beat. "
        "The block is this beat's lasting changes, at most six lines. "
        "A beat that only stages the room or continues talk ends with the single word none. "
        "Roster names are written exactly. Quoted words are words this beat already used."
    )
    prompt = f"""The scene is already written. Record this beat's lasting changes.

Roster: {name_line}
Player: {str(user_input or "").strip()}
Prose:
{str(narration or "").strip()}

Draft lines already written:
{draft_block}

The lines below only show the form. Person One, Person Two and their things are not in this story.
Hand-over — take for who receives it, drop for who gives it:
item {receiver} "silver compass" take
item {giver} "silver compass" drop
Promise — first name does it, second is owed:
promise {giver} {receiver} "bring back the brass lantern"
Corrected or learned detail (kind is one word: material, colour, origin, condition, job, home, alias):
fact "spare key" material "bone"
fact "spare key" alias "the bone key"
A spoken job or home uses the roster name, then job or home, then the words this beat used.
Bond the scene map does not show yet (one unquoted word: trusts, fears, owes):
rel {receiver} {giver} trusts

Keep every draft line. Add any lasting change this beat still needs.
<ledger>
none
</ledger>
"""
    return system, prompt


def _row_keys(ledger: Optional[Dict[str, Any]]) -> set:
    return {line for line in draft_ledger_lines(ledger)}


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def _same_text(left: Any, right: Any) -> bool:
    return _norm(left) == _norm(right) and bool(_norm(left))


def _fact_attr_key(row: Dict[str, Any]) -> str:
    topic = item_slug(row.get("topic") or "detail")
    if row.get("character"):
        return f"knowledge.{topic}"
    if topic == "material":
        return "material"
    if topic == "colour":
        from engine.story_objects import material_from_colour

        return "material" if material_from_colour(row.get("value")) else "detail.colour"
    if topic == "alias":
        from engine.story_objects import alias_attribute_key

        return alias_attribute_key(row.get("value") or "") or "alias.unknown"
    return f"detail.{topic}"


def _promise_on_file(context: Dict[str, Any], row: Dict[str, Any]) -> bool:
    from engine.director.promises import session_commitments_list

    who = _norm(row.get("who"))
    other = _norm(row.get("to"))
    what = _norm(row.get("what"))
    status = _norm(row.get("status") or "open")
    if not who or not other or not what:
        return False
    for existing in session_commitments_list(context):
        if (
            _norm(existing.get("who")) != who
            or _norm(existing.get("with")) != other
            or _norm(existing.get("what")) != what
        ):
            continue
        held = _norm(existing.get("status") or "open")
        if status in {"kept", "broken"}:
            return held == status
        return held not in {"kept", "broken"}
    return False


def _item_on_file(context: Dict[str, Any], row: Dict[str, Any]) -> bool:
    holder = str(row.get("entity") or "")
    held = _holder_has_item(context, holder, row)
    if str(row.get("op") or "take") == "drop":
        return not held
    return held


def _rel_on_file(context: Dict[str, Any], row: Dict[str, Any]) -> bool:
    from engine.memory_store import get_active_relations, resolve_memory_event_id

    subject = _norm(row.get("subject"))
    obj = _norm(row.get("object"))
    pred = _norm(row.get("predicate"))
    if not subject or not obj or not pred:
        return False
    session_id = None
    if str(context.get("memory_session_id") or "").strip():
        try:
            session_id = resolve_memory_event_id(context)
        except Exception:
            session_id = None
    try:
        live = get_active_relations(session_id, context)
    except Exception:
        return False
    for edge in live or []:
        if not isinstance(edge, dict):
            continue
        if (
            _norm(edge.get("subject")) == subject
            and _norm(edge.get("object")) == obj
            and _norm(edge.get("predicate")) == pred
        ):
            return True
    return False


def _fact_on_file(context: Dict[str, Any], row: Dict[str, Any]) -> bool:
    subject = str(row.get("subject") or "").strip()
    value = row.get("value")
    key = _fact_attr_key(row)
    if not subject or not key:
        return False
    if row.get("character"):
        from engine.memory_store import (
            get_active_attributes,
            get_entity_id_by_name,
            resolve_memory_event_id,
            world_id_from_context,
        )

        try:
            world_id = world_id_from_context(context)
            eid = get_entity_id_by_name(subject, world_id=world_id)
        except Exception:
            return False
        if not eid:
            return False
        session_id = None
        if str(context.get("memory_session_id") or "").strip():
            try:
                session_id = resolve_memory_event_id(context)
            except Exception:
                session_id = None
        try:
            attrs = get_active_attributes(int(eid), session_id=session_id)
        except Exception:
            return False
        return _same_text((attrs or {}).get(key), value)
    try:
        from engine.story_objects import load_cards
    except Exception:
        return False
    try:
        cards = load_cards(context)
    except Exception:
        return False
    wanted = {_norm(subject), _norm(_item_label({"name": subject, "item_id": subject}))}
    wanted.discard("")
    for card in cards or []:
        labels = {_norm(card.get("label")), _norm(card.get("catalog_id"))}
        labels.update(_norm(alias) for alias in (card.get("aliases") or []))
        if not (wanted & labels):
            continue
        attrs = card.get("attrs") if isinstance(card.get("attrs"), dict) else {}
        current = (attrs.get(key) or {}).get("value") if isinstance(attrs.get(key), dict) else attrs.get(key)
        return _same_text(current, value)
    return False


def _row_already_on_file(context: Dict[str, Any], row: Dict[str, Any]) -> bool:
    """True when this grammar row only restates session state already saved."""
    kind = str((row or {}).get("kind") or "")
    try:
        if kind == "item":
            return _item_on_file(context, row)
        if kind == "promise":
            return _promise_on_file(context, row)
        if kind == "rel":
            return _rel_on_file(context, row)
        if kind == "fact":
            return _fact_on_file(context, row)
    except Exception:
        return False
    return False


def _closed_none_ledger() -> Dict[str, Any]:
    return {
        "closed": True,
        "force_callback": False,
        "explicit_none": True,
        "rows": [],
        "rejected_form": 0,
        "from_repair": True,
    }


def _repair_turn_text(context: Optional[Dict[str, Any]]) -> str:
    if not isinstance(context, dict):
        return ""
    return (
        f"{context.get('_turn_user_input') or ''}\n"
        f"{context.get('_turn_narration') or ''}"
    )


def _repair_character_fact_said(context: Optional[Dict[str, Any]], row: Dict[str, Any]) -> bool:
    """A repair may keep a character fact only when this beat used its value words.

    First-reply character facts stay trusted once tagged. Repair is shown the
    grammar examples, and a quiet beat must not inherit a value the prose never
    said. No turn text means this hop cannot tell, so the row stays.
    """
    if not row.get("character"):
        return True
    turn_text = _repair_turn_text(context)
    if not turn_text.strip():
        return True
    player = _player_name(context) if isinstance(context, dict) else ""
    return _fully_named_in_turn(str(row.get("value") or ""), turn_text, player)


def _repair_thing_named(context: Optional[Dict[str, Any]], row: Dict[str, Any]) -> bool:
    """A repair may only record a thing this beat named."""
    kind = str(row.get("kind") or "")
    if kind == "item":
        label = _item_label(row)
    elif kind == "fact" and not row.get("character"):
        label = str(row.get("subject") or "")
    else:
        return True
    turn_text = _repair_turn_text(context)
    if not turn_text.strip():
        return True
    return _fully_named_in_turn(label, turn_text, _player_name(context) if isinstance(context, dict) else "")


def prepare_repaired_ledger(
    draft: Optional[Dict[str, Any]],
    repaired: Optional[Dict[str, Any]],
    context: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Return the closed ledger this repair may commit, or None to reject it.

    Repair still has to close and keep every draft row. Rows already on file
    that the draft did not write are restatements and are stripped. A remainder
    of new or draft rows is kept. An empty remainder closes as ``none``.
    Matching uses session state, not cue words from the player line.
    """
    block = repaired if isinstance(repaired, dict) else {}
    if not block.get("closed"):
        return None
    held = _row_keys(draft)
    if held and not (held <= _row_keys(block)):
        return None
    kept: List[Dict[str, Any]] = []
    for row in block.get("rows") or []:
        if not isinstance(row, dict):
            continue
        line = _format_ledger_row(row)
        if line and line in held:
            kept.append(row)
            continue
        if isinstance(context, dict) and _row_already_on_file(context, row):
            continue
        if str(row.get("kind") or "") == "fact" and not _repair_character_fact_said(context, row):
            continue
        if not _repair_thing_named(context, row):
            continue
        kept.append(row)
    if kept:
        out = dict(block)
        out["rows"] = kept
        out["closed"] = True
        out["force_callback"] = False
        out["explicit_none"] = False
        out["from_repair"] = True
        return out
    if block.get("explicit_none") or not (block.get("rows") or []):
        out = dict(block)
        out["rows"] = []
        out["closed"] = True
        out["force_callback"] = False
        out["explicit_none"] = True
        out["from_repair"] = True
        return out
    none = _closed_none_ledger()
    none["from_repair"] = True
    return none


def accept_repaired_ledger(
    draft: Optional[Dict[str, Any]],
    repaired: Optional[Dict[str, Any]],
    context: Optional[Dict[str, Any]] = None,
) -> bool:
    """True when ``prepare_repaired_ledger`` returns a closed block to commit."""
    return prepare_repaired_ledger(draft, repaired, context) is not None


def peel_repair_reply(
    raw: str,
    roster: Optional[Iterable[Any]] = None,
) -> Dict[str, Any]:
    _prose, ledger = peel_ledger_tail(str(raw or ""), roster=list(roster or []))
    return ledger
