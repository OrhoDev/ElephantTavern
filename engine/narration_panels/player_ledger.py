"""Clear player lines that mean a memory change without waiting on the narrator.

The narrator still writes the <ledger> when it can. These closed forms cover the
beats that always mean the same thing: a promise, a hand-over, a correction, or
a stated bond. They are rows in the same grammar the commit path already applies.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from engine.narration_panels.ledger_coverage import words
from engine.narration_panels.ledger_tail import item_slug

_PROMISE_RE = re.compile(
    r"(?is)\bi\s+promise(?:\s+(?P<to>[A-Z][\w'-]+(?:\s+[A-Z][\w'-]+)?))?\s+"
    r"(?:that\s+|to\s+)?(?P<what>.+?)(?:[.!?]|$)"
)
_WILL_RE = re.compile(
    r"(?is)\bi(?:'ll|\s+will)\s+(?P<what>(?:bring|come|return|give|keep|find|fix|get)\b.+?)"
    r"(?:[.!?]|$)"
)
_GIFT_NAMED_RE = re.compile(
    r"(?ix)\bthis\s+(?P<item>[^.!?]{2,40}?)\s+is\s+a\s+gift"
)
_TAKE_THIS_RE = re.compile(
    r"(?ix)\btake\s+this(?:\s+(?P<item>[a-z][\w' -]{1,40}?))?(?=[,.!?]|$)"
)
_CORRECTION_RE = re.compile(
    r"(?ix)\bturns?\s+out\b.{0,80}?\b(?:the\s+)?(?P<sub>[a-z][\w' -]{1,40}?)"
    r"\s+is\s+(?P<val>[a-z][\w'-]{1,40})"
)
_TRUST_RE = re.compile(r"(?i)\bi\s+trust\s+you\b")
# A task aimed at the addressee, not a one-word aside like "Wait."
_IMPERATIVE_RE = re.compile(
    r"(?ix)\b(?P<what>(?:keep|lock|hold|watch|stay|guard|protect)\b\s+[^.!?]{3,80})"
)


def _player(context: Dict[str, Any]) -> str:
    from engine.secrets import session_player_character

    return str((session_player_character(context) or {}).get("name") or "").strip()


def _face(context: Dict[str, Any], user_input: str) -> str:
    from engine.director.promises import _face_name

    return str(_face_name(context, user_input) or "").strip()


def _covered(rows: List[Dict[str, Any]], kind: str, *keys: str) -> bool:
    want = {k.casefold() for k in keys if k}
    for row in rows:
        if row.get("kind") != kind:
            continue
        have = {
            str(row.get(k) or "").casefold()
            for k in ("subject", "entity", "who", "what", "name", "item_id", "predicate")
        }
        if want and want <= have:
            return True
        if kind == "item" and any(
            str(row.get("name") or row.get("item_id") or "").casefold() == w for w in want
        ):
            return True
        if kind == "promise" and any(
            len(set(words(row.get("what"))) & set(words(w))) >= 2 for w in keys if w
        ):
            return True
        if kind == "fact" and any(
            str(row.get("subject") or "").casefold() == w for w in want
        ):
            return True
        if kind == "rel" and row.get("predicate"):
            return True
    return False


def _gift_item(user_input: str) -> str:
    match = _GIFT_NAMED_RE.search(user_input) or _TAKE_THIS_RE.search(user_input)
    if not match:
        return ""
    raw = str(match.groupdict().get("item") or "").strip(" .,")
    raw = re.sub(r"^(?:the|a|an)\s+", "", raw, flags=re.I)
    if not raw or len(words(raw)) > 4:
        return ""
    return raw


def rows_from_player_line(
    context: Dict[str, Any],
    user_input: str,
    existing: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Grammar rows implied by the player's line. Skips ones the narrator already wrote."""
    text = str(user_input or "").strip()
    if not text:
        return []
    have = list(existing or [])
    out: List[Dict[str, Any]] = []
    player = _player(context)
    face = _face(context, text)
    if not player:
        return []

    promise = _PROMISE_RE.search(text) or _WILL_RE.search(text)
    if promise and player:
        what = str(promise.group("what") or "").strip(" .,")
        to = ""
        if "to" in promise.groupdict() and promise.group("to"):
            to = str(promise.group("to") or "").strip()
        to = to or face
        if what and to and not _covered(have + out, "promise", what):
            out.append(
                {
                    "kind": "promise",
                    "who": player,
                    "to": to,
                    "what": what[:160],
                    "status": "open",
                    "_from_player": True,
                }
            )

    imperative = _IMPERATIVE_RE.search(text)
    if imperative and face and player:
        what = str(imperative.group("what") or "").strip(" .,")
        if what and not _covered(have + out, "promise", what):
            # "Keep the door locked while I am gone" — Ren must do it.
            out.append(
                {
                    "kind": "promise",
                    "who": face,
                    "to": player,
                    "what": what[:160],
                    "status": "open",
                    "_from_player": True,
                }
            )

    item = _gift_item(text)
    if item and face and not _covered(have + out, "item", item, item_slug(item)):
        out.append(
            {
                "kind": "item",
                "entity": face,
                "item_id": item_slug(item),
                "name": item,
                "op": "take",
                "_from_player": True,
            }
        )
        out.append(
            {
                "kind": "item",
                "entity": player,
                "item_id": item_slug(item),
                "name": item,
                "op": "drop",
                "_from_player": True,
            }
        )

    corr = _CORRECTION_RE.search(text)
    if corr:
        subject = str(corr.group("sub") or "").strip()
        value = str(corr.group("val") or "").strip()
        subject = re.sub(r"^(?:the|a|an)\s+", "", subject, flags=re.I)
        if subject and value and not _covered(have + out, "fact", subject):
            out.append(
                {
                    "kind": "fact",
                    "subject": subject,
                    "topic": "material",
                    "value": value,
                    "character": False,
                    "_from_player": True,
                }
            )

    if _TRUST_RE.search(text) and face and not _covered(have + out, "rel"):
        out.append(
            {
                "kind": "rel",
                "subject": player,
                "object": face,
                "predicate": "trusts",
                "_from_player": True,
            }
        )

    return out


def merge_player_rows(
    context: Dict[str, Any],
    rows: List[Dict[str, Any]],
    user_input: str,
) -> List[Dict[str, Any]]:
    """Append player-line rows the narrator did not already cover."""
    base = list(rows or [])
    return base + rows_from_player_line(context, user_input, existing=base)
