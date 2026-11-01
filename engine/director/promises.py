"""Session-scoped social promises. Live context is truth; save JSON carries them."""

from __future__ import annotations

import copy
import re
from typing import Any, Dict, List, Optional

_MAX_PROMISES = 8
_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,79}$")
_STATUSES = frozenset({"open", "reminded", "broken", "kept"})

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
        if not open_:
            delete_relation(who_id, "promised", other_id)
            return
        sid = resolve_memory_event_id(context)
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
        )
    except Exception:
        return


def _face_name(context: Dict[str, Any]) -> str:
    from engine.context.runtime import is_session_player

    for char in context.get("characters") or []:
        if not isinstance(char, dict):
            continue
        if is_session_player(char, context):
            continue
        if char.get("present") is False:
            continue
        name = str(char.get("name") or "").strip()
        if name:
            return name
    return "them"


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
        if row["status"] not in {"broken", "kept"}
    ]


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
    who = _face_name(context)
    other = _player_name(context)
    if take == "offer_promise":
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
