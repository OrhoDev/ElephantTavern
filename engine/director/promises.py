"""Session-scoped social promises. Live context is truth; save JSON carries them."""

from __future__ import annotations

import copy
import re
from typing import Any, Dict, List, Optional

_MAX_PROMISES = 24
_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,79}$")
# "dropped": called off, or replaced by a new plan. Nobody failed anybody.
CLOSED = frozenset({"kept", "broken", "dropped"})
_STATUSES = frozenset({"open", "reminded"}) | CLOSED

# Player-line cues that may make offer_promise legal. Not a discourse parser.
_OFFER_RE = re.compile(
    r"(?ix)\b("
    r"i\s+promise|we(?:'ll| will)|see\s+you|"
    r"let'?s\s+(?:meet|do)|i(?:'ll| will)\s+(?:be\s+there|come|show)|"
    r"tomorrow|tonight|thursday|friday|saturday|sunday|"
    r"monday|tuesday|wednesday|next\s+week"
    r")\b"
)
_HEDGE_RE = re.compile(
    r"(?ix)\b("
    r"don'?t\s+know|not\s+sure|maybe|might\s+not|can'?t\s+do|"
    r"forgot|not\s+coming|can'?t\s+make|rain\s+check|later"
    r")\b"
)
_WEEKDAY_RE = re.compile(
    r"(?ix)\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"tomorrow|tonight|next\s+week)\b"
)


def session_commitments_list(context: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows = (context or {}).get("session_commitments")
    if not isinstance(rows, list):
        return []
    out: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        cid = str(row.get("id") or "").strip().lower()
        what = str(row.get("what") or "").strip()
        who = str(row.get("who") or "").strip()
        if not cid or not what or not _ID_RE.match(cid):
            continue
        status = str(row.get("status") or "open").strip().lower()
        if status not in _STATUSES:
            status = "open"
        other = str(row.get("with") or "").strip()
        out.append({
            "id": cid,
            "who": who,
            "with": other,
            "what": what[:160],
            "status": status,
        })
    return out[:_MAX_PROMISES]


def snapshot_commitments(context: Dict[str, Any]) -> None:
    """Once per originating turn, so regen can rewind a discarded take."""
    if context.get("_social_commitments_snapshot") is not None:
        return
    context["_social_commitments_snapshot"] = copy.deepcopy(
        session_commitments_list(context)
    )


def restore_commitment_snapshot(context: Dict[str, Any]) -> None:
    snap = context.get("_social_commitments_snapshot")
    if isinstance(snap, list):
        context["session_commitments"] = copy.deepcopy(snap)


def _slug(label: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", str(label or "").strip().lower())
    base = re.sub(r"_+", "_", base).strip("_")
    if not base:
        base = "promise"
    if not base[0].isalpha():
        base = f"p_{base}"
    return base[:80]


def _player_name(context: Dict[str, Any]) -> str:
    from engine.context.roster_labels import user_character_label_for_prompt

    return str(user_character_label_for_prompt(context) or "").strip()


def _note_promise_relation(
    context: Dict[str, Any],
    who: str,
    other: str,
    what: str,
    *,
    open_: bool,
) -> None:
    """A note on the two people. It does not move how strong the bond is."""
    if not who or not other or who.lower() == other.lower():
        return
    try:
        from engine.memory.attributes import delete_relation, set_relation
        from engine.memory.identity import resolve_memory_event_id, world_id_from_context
        from engine.memory_store import get_entity_id_by_name

        wid = world_id_from_context(context)
        who_id = get_entity_id_by_name(who, world_id=wid)
        other_id = get_entity_id_by_name(other, world_id=wid)
        if not who_id or not other_id:
            return
        sid = resolve_memory_event_id(context)
        if not open_:
            if sid:
                delete_relation(
                    who_id,
                    "promised",
                    other_id,
                    session_id=sid,
                    world_id=wid,
                )
            return
        try:
            source_turn = int(context.get("turn_count") or 0) or None
        except (TypeError, ValueError):
            source_turn = None
        set_relation(
            who_id,
            "promised",
            other_id,
            strength=0.0,
            valence="neutral",
            memo=f"open promise: {what}",
            source="social_stage",
            session_id=sid,
            visibility="acknowledged",
            source_turn=source_turn,
        )
    except Exception:
        return


def sync_promise_bonds(context: Dict[str, Any]) -> None:
    """Every open promise keeps its note between the two people.

    The promise lives in the context and the note in SQLite. Replacing a turn's
    rows removes notes written that turn, whichever take is being restored.
    """
    from engine.memory.identity import resolve_memory_event_id
    from engine.memory_store import get_active_relations

    try:
        sid = resolve_memory_event_id(context)
        noted = {
            (str(r.get("subject") or "").lower(), str(r.get("object") or "").lower())
            for r in (get_active_relations(sid) if sid else [])
            if str(r.get("predicate") or "").lower() == "promised"
        }
    except Exception:
        return
    for row in open_commitments(context):
        if (row["who"].lower(), row["with"].lower()) not in noted:
            _note_promise_relation(context, row["who"], row["with"], row["what"], open_=True)


def _present_npc_names(context: Dict[str, Any]) -> List[str]:
    from engine.context.runtime import is_session_player

    names: List[str] = []
    for char in context.get("characters") or []:
        if not isinstance(char, dict):
            continue
        if is_session_player(char, context):
            continue
        if char.get("present") is False:
            continue
        name = str(char.get("name") or "").strip()
        if name:
            names.append(name)
    return names


def _named_in_line(name: str, text: str) -> bool:
    import re

    token = re.escape(name.strip())
    if not token:
        return False
    return re.search(rf"(?<!\w){token}(?!\w)", text, re.IGNORECASE) is not None


def _face_name(context: Dict[str, Any], user_input: str = "") -> str:
    """The NPC this line is talking to.

    One present NPC is that person. Several present NPCs bind only when the
    line names exactly one of them. Otherwise there is no addressee.
    """
    present = _present_npc_names(context)
    if len(present) == 1:
        return present[0]
    named = [name for name in present if _named_in_line(name, user_input)]
    if len(named) == 1:
        return named[0]
    return ""


def player_line_offers_promise(user_input: str) -> Optional[str]:
    text = str(user_input or "").strip()
    if not text or not _OFFER_RE.search(text):
        return None
    day = _WEEKDAY_RE.search(text)
    if day:
        return day.group(1).lower().replace(" ", "_")
    return "soon"


def player_line_hedges(user_input: str) -> bool:
    return bool(_HEDGE_RE.search(str(user_input or "")))


def open_commitments(context: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        row
        for row in session_commitments_list(context)
        if row["status"] not in CLOSED
    ]


def _what_words(text: str) -> set:
    from engine.narration_panels.ledger_coverage import words

    return set(words(text))


def _between(row: Dict[str, Any], who: str, other: str) -> bool:
    return (
        str(row.get("who") or "").lower() == who.lower()
        and str(row.get("with") or "").lower() == other.lower()
    )


def _same_promise(row: Dict[str, Any], who: str, other: str, what: str) -> bool:
    if not _between(row, who, other):
        return False
    have, new = _what_words(row.get("what")), _what_words(what)
    if not have or not new:
        return False
    # A bare day from the social take is the same promise as its fuller wording.
    # Sharing most words is not enough: bringing back the lantern is not bringing
    # back the compass.
    return have <= new or new <= have


def _promise_being_closed(
    live: List[Dict[str, Any]], who: str, other: str, what: str
) -> Optional[Dict[str, Any]]:
    """The open promise a closing line means. Looser wording is fine here,
    as long as one promise fits better than the rest."""
    mine = [row for row in live if _between(row, who, other)]
    exact = [r for r in mine if str(r["what"]).strip().lower() == what.strip().lower()]
    if exact:
        return exact[0]
    new = _what_words(what)
    scored = sorted(
        ((len(_what_words(row["what"]) & new), row) for row in mine),
        key=lambda pair: pair[0],
        reverse=True,
    )
    if not scored or not scored[0][0]:
        return None
    best, row = scored[0]
    if len(scored) > 1 and scored[1][0] == best:
        return None
    if _same_promise(row, who, other, what):
        return row
    return row if best * 2 > min(len(_what_words(row["what"])), len(new)) else None


def record_ledger_promise(
    context: Dict[str, Any],
    *,
    who: str,
    other: str,
    what: str,
    status: str = "open",
) -> bool:
    """Open, keep, break, or drop a promise the narrator wrote down with its words."""
    what = str(what or "").strip()[:160]
    if not who or not other or not what:
        return False
    rows = session_commitments_list(context)
    live = [r for r in rows if r["status"] not in CLOSED]
    if status in CLOSED:
        match = _promise_being_closed(live, who, other, what)
        if not match:
            return False
        match["status"] = status
        context["session_commitments"] = rows
        _note_promise_relation(context, who, other, match["what"], open_=False)
        for row in live:
            if row is not match and row["who"] == who and row["with"] == other:
                _note_promise_relation(context, who, other, row["what"], open_=True)
        return True
    match = next((r for r in live if _same_promise(r, who, other, what)), None)
    if match:
        if len(_what_words(what)) <= len(_what_words(match["what"])):
            return False
        match["what"] = what
    else:
        base = _slug(what)[:70]
        cid, n = base, 1
        while any(r["id"] == cid for r in rows):
            n += 1
            cid = f"{base}_{n}"
        rows.append({"id": cid, "who": who, "with": other, "what": what, "status": "open"})
        while len(rows) > _MAX_PROMISES:
            closed = next((r for r in rows if r["status"] in CLOSED), rows[0])
            rows.remove(closed)
    context["session_commitments"] = rows
    _note_promise_relation(context, who, other, what, open_=True)
    return True


def apply_social_take(
    context: Dict[str, Any],
    take: str,
    *,
    user_input: str = "",
) -> Optional[Dict[str, Any]]:
    """Mutate session_commitments for a vetoed legal take. Returns the change or None."""
    take = str(take or "none").strip().lower()
    if take in {"", "none"}:
        return None
    rows = session_commitments_list(context)
    who = _face_name(context, user_input)
    other = _player_name(context)
    if take == "offer_promise":
        if not who:
            return None
        label = player_line_offers_promise(user_input) or "soon"
        cid = _slug(label)
        if any(r["id"] == cid and r["status"] not in {"broken", "kept"} for r in rows):
            return None
        what = label.replace("_", " ")
        rows.append({
            "id": cid,
            "who": who,
            "with": other,
            "what": what,
            "status": "open",
        })
        context["session_commitments"] = rows[:_MAX_PROMISES]
        _note_promise_relation(context, who, other, what, open_=True)
        return {"op": "offer_promise", "id": cid, "what": what, "with": other}
    live = next((r for r in rows if r["status"] not in {"broken", "kept"}), None)
    if not live:
        return None
    if take == "remind":
        live["status"] = "reminded"
    elif take == "let_slide":
        live["status"] = "open"
    elif take == "break":
        live["status"] = "broken"
        _note_promise_relation(
            context,
            str(live.get("who") or who),
            str(live.get("with") or other),
            str(live.get("what") or ""),
            open_=False,
        )
    else:
        return None
    context["session_commitments"] = rows
    return {"op": take, "id": live["id"], "what": live["what"], "status": live["status"]}
