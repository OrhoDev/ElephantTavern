"""Record a spoken promise the ledger callback proposed.

Ordinary analyst turns drop promise rows. The narrator ledger remains the
primary writer. On a ledger callback, Python records a proposal only when the
same wording ground the ledger already uses still holds.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from engine.analyst.attributes import MAX_PROMISE_CHANGES_PER_TURN
from engine.analyst.extract import resolve_entity
from engine.director.promises import record_ledger_promise, session_commitments_list
from engine.narration_panels.ledger_commit import (
    _heard_words,
    _open_promise_on_file,
    _player_name,
)
from engine.narration_panels.ledger_coverage import words as _words

_STATUSES = frozenset({"open", "kept", "broken"})


def ledger_callback_open(context: Optional[Dict[str, Any]]) -> bool:
    return bool(isinstance(context, dict) and str(context.get("_ledger_callback") or "").strip())


def live_roster_display_name(context: Optional[Dict[str, Any]], name: str) -> str:
    """Live roster display name for ``name``, or empty when it does not resolve."""
    wanted = str(name or "").strip()
    if not wanted or not isinstance(context, dict):
        return ""
    chars = [c for c in (context.get("characters") or []) if isinstance(c, dict)]
    display_by_id: Dict[int, str] = {}
    for index, char in enumerate(chars):
        display = str(char.get("name") or "").strip()
        if not display:
            continue
        display_by_id[index] = display
        if display.lower() == wanted.lower():
            return display
    resolved = resolve_entity(wanted, display_by_id)
    if resolved is None:
        return ""
    return str(display_by_id.get(int(resolved)) or "")


def _promise_row(item: Dict[str, Any]) -> Dict[str, Any]:
    status = str(item.get("status") or "open").strip().lower()
    if status not in _STATUSES:
        status = "open"
    return {
        "who": str(item.get("who") or "").strip(),
        "to": str(item.get("with") or item.get("other") or item.get("to") or "").strip(),
        "what": " ".join(str(item.get("what") or "").split()),
        "status": status,
    }


def _grounded(context: Dict[str, Any], row: Dict[str, Any]) -> bool:
    narration = str(context.get("_turn_narration") or "")
    user_input = str(context.get("_turn_user_input") or "")
    turn_text = f"{user_input}\n{narration}"
    heard = _heard_words(turn_text, _player_name(context))
    wanted = set(_words(row.get("what")))
    if wanted and wanted <= heard:
        return True
    if str(row.get("status") or "open") in {"kept", "broken"}:
        return _open_promise_on_file(context, row, session_commitments_list)
    return False


def record_callback_promises(
    context: Optional[Dict[str, Any]],
    rows: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Record grounded callback promises. Returns counts and the rows that landed."""
    diag: Dict[str, Any] = {"recorded": 0, "refused": 0, "rows": []}
    if not isinstance(context, dict):
        diag["refused"] = len([row for row in rows or [] if isinstance(row, dict)])
        return diag
    if not ledger_callback_open(context):
        diag["refused"] = len([row for row in rows or [] if isinstance(row, dict)])
        return diag
    recorded_rows: List[Dict[str, Any]] = []
    refused = 0
    for index, item in enumerate(rows or []):
        if not isinstance(item, dict):
            refused += 1
            continue
        row = _promise_row(item)
        who = live_roster_display_name(context, row["who"])
        other = live_roster_display_name(context, row["to"])
        row["who"] = who
        row["to"] = other
        grounded = bool(who and other and who.lower() != other.lower() and row["what"])
        grounded = grounded and _grounded(context, row)
        written = (
            index < MAX_PROMISE_CHANGES_PER_TURN
            and grounded
            and record_ledger_promise(
                context,
                who=who,
                other=other,
                what=row["what"],
                status=row["status"],
            )
        )
        if written:
            recorded_rows.append(
                {
                    "type": "promise",
                    "who": who,
                    "with": other,
                    "what": row["what"],
                    "status": row["status"],
                    "committed": True,
                    "predicate": row["status"],
                }
            )
        else:
            refused += 1
    diag["recorded"] = len(recorded_rows)
    diag["refused"] = refused
    diag["rows"] = recorded_rows
    return diag


def peel_promise_rows(
    extractions: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    promises: List[Dict[str, Any]] = []
    rest: List[Dict[str, Any]] = []
    for row in extractions or []:
        if isinstance(row, dict) and str(row.get("type") or "") == "promise":
            promises.append(row)
        else:
            rest.append(row)
    return rest, promises
