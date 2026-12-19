"""Closed <ledger> tail on a narrator completion.

The block is a proposal. It is peeled before history is stored so a bad
example cannot teach the next reply. Repair is mechanical. A line that is
still not the grammar is wiped and is not quoted back.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

_LEDGER_CLOSED_RE = re.compile(
    r"<\s*ledger\b[^>]*>(.*?)</\s*ledger\s*>",
    re.DOTALL | re.IGNORECASE,
)
_LEDGER_OPEN_RE = re.compile(
    r"<\s*ledger\b[^>]*>.*",
    re.DOTALL | re.IGNORECASE,
)
_TOKEN_RE = re.compile(r'"([^"]*)"|\'([^\']*)\'|(\S+)')
_KEYWORDS = frozenset({"rel", "relation", "item", "secret", "agenda", "none"})
_PREDICATE_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")
_DIGIT_ID_RE = re.compile(r"^[0-9]+$")


def _repair_line(line: str) -> str:
    text = str(line or "").strip()
    text = re.sub(r"\s+", " ", text)
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
        text = re.sub(r"\s+", " ", text)
    return text


def _tokens(line: str) -> List[str]:
    out: List[str] = []
    for match in _TOKEN_RE.finditer(line):
        token = next(group for group in match.groups() if group is not None)
        token = token.strip()
        if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'":
            token = token[1:-1].strip()
        if token:
            out.append(token)
    return out


def _roster_names(roster: Optional[List[Any]]) -> List[str]:
    """Longest display names first so 'Jordan Reed' wins over 'Jordan'."""
    found: List[str] = []
    for row in roster or []:
        if isinstance(row, dict):
            name = str(row.get("name") or "").strip()
        else:
            name = str(row or "").strip()
        if name and name.lower() != "narrator":
            found.append(name)
    seen = set()
    ordered: List[str] = []
    for name in sorted(found, key=len, reverse=True):
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        ordered.append(name)
    return ordered


def _match_roster_name(text: str, names: List[str]) -> Optional[Tuple[str, str]]:
    """Match one roster name at the start of ``text``. Return (name, rest)."""
    body = str(text or "").lstrip()
    if not body:
        return None
    if body[0] in "\"'":
        quote = body[0]
        end = body.find(quote, 1)
        if end <= 1:
            return None
        inner = body[1:end].strip()
        for name in names:
            if name.lower() == inner.lower():
                return name, body[end + 1 :]
        return None
    lower = body.lower()
    for name in names:
        if not lower.startswith(name.lower()):
            continue
        if len(body) == len(name) or body[len(name)].isspace():
            return name, body[len(name) :]
    return None


def _parse_rel_roster(repaired: str, names: List[str]) -> Optional[Dict[str, Any]]:
    """Bind subject and object to roster names. The next word is the predicate.

    Words after that predicate are discarded. They are not stored.
    """
    if not names:
        return None
    rest = re.sub(r"^(?:rel|relation)\b", "", repaired, count=1, flags=re.IGNORECASE).strip()
    subject = _match_roster_name(rest, names)
    if not subject:
        return None
    obj = _match_roster_name(subject[1], names)
    if not obj:
        return None
    pred = _tokens(obj[1].strip())
    if not pred or not _PREDICATE_RE.match(pred[0]):
        return None
    return {
        "kind": "rel",
        "subject": subject[0],
        "object": obj[0],
        "predicate": pred[0],
    }


def _id_and_op(rest: str, ops: Optional[frozenset] = None) -> Optional[Tuple[str, str]]:
    """One id token, plus take|drop when ``ops`` is set. Extra words stay illegal."""
    parts = _tokens(str(rest or "").strip())
    if ops is None:
        if len(parts) != 1 or not _ID_RE.match(parts[0]) or _DIGIT_ID_RE.match(parts[0]):
            return None
        return parts[0], ""
    if (
        len(parts) != 2
        or not _ID_RE.match(parts[0])
        or _DIGIT_ID_RE.match(parts[0])
        or parts[1].lower() not in ops
    ):
        return None
    return parts[0], parts[1].lower()


def _parse_named_fact(
    repaired: str,
    names: List[str],
    keyword: str,
    *,
    ops: Optional[frozenset] = None,
) -> Optional[Tuple[str, str, str]]:
    """Bind the entity to a roster name. The rest must be one id, and an op when required."""
    if not names:
        return None
    rest = re.sub(rf"^(?:{keyword})\b", "", repaired, count=1, flags=re.IGNORECASE).strip()
    matched = _match_roster_name(rest, names)
    if not matched:
        return None
    parsed = _id_and_op(matched[1], ops)
    if not parsed:
        return None
    return matched[0], parsed[0], parsed[1]


def _parse_line(raw: str, names: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    """Return a grammar row, or None when the line is not the grammar."""
    repaired = _repair_line(raw)
    if not repaired:
        return None
    parts = _tokens(repaired)
    if not parts:
        return None
    key = parts[0].lower()
    if key not in _KEYWORDS:
        return None
    if key == "none":
        if len(parts) != 1:
            return None
        return {"kind": "none"}
    if key in {"rel", "relation"}:
        roster_names = list(names or [])
        if roster_names:
            return _parse_rel_roster(repaired, roster_names)
        if len(parts) != 4 or not _PREDICATE_RE.match(parts[3]):
            return None
        return {
            "kind": "rel",
            "subject": parts[1],
            "object": parts[2],
            "predicate": parts[3],
        }
    if key == "item":
        roster_names = list(names or [])
        if roster_names:
            parsed = _parse_named_fact(
                repaired, roster_names, "item", ops=frozenset({"take", "drop"})
            )
            if not parsed:
                return None
            return {
                "kind": "item",
                "entity": parsed[0],
                "item_id": parsed[1],
                "op": parsed[2],
            }
        if len(parts) != 4 or parts[3].lower() not in {"take", "drop"}:
            return None
        if not _ID_RE.match(parts[2]) or _DIGIT_ID_RE.match(parts[2]):
            return None
        return {
            "kind": "item",
            "entity": parts[1],
            "item_id": parts[2],
            "op": parts[3].lower(),
        }
    if key == "secret":
        roster_names = list(names or [])
        if roster_names:
            parsed = _parse_named_fact(repaired, roster_names, "secret")
            if not parsed:
                return None
            return {"kind": "secret", "entity": parsed[0], "secret_id": parsed[1]}
        if len(parts) != 3 or not _ID_RE.match(parts[2]):
            return None
        return {"kind": "secret", "entity": parts[1], "secret_id": parts[2]}
    if key == "agenda":
        roster_names = list(names or [])
        if roster_names:
            parsed = _parse_named_fact(repaired, roster_names, "agenda")
            if not parsed:
                return None
            return {"kind": "agenda", "entity": parsed[0], "agenda_key": parsed[1]}
        if len(parts) != 3 or not _ID_RE.match(parts[2]):
            return None
        return {"kind": "agenda", "entity": parts[1], "agenda_key": parts[2]}
    return None


def peel_ledger_tail(
    raw: str,
    roster: Optional[List[Any]] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Remove every ledger block from ``raw``.

    ``closed`` is true when a closed block contained ``none`` or at least one
    grammar line. A closed block of only bad lines sets ``force_callback``.
    The returned prose never contains the tag or its lines. The result does
    not keep the rejected source text.
    """
    text = str(raw or "")
    rejected_form = 0
    rows: List[Dict[str, Any]] = []
    explicit_none = False
    saw_closed = False

    def _consume(body: str) -> str:
        nonlocal rejected_form, explicit_none, saw_closed
        saw_closed = True
        names = _roster_names(roster)
        for line in str(body or "").splitlines():
            repaired = _repair_line(line)
            if not repaired:
                continue
            parsed = _parse_line(repaired, names)
            if parsed is None:
                rejected_form += 1
                continue
            if parsed.get("kind") == "none":
                explicit_none = True
                continue
            rows.append(parsed)
        return ""

    prose = _LEDGER_CLOSED_RE.sub(lambda match: _consume(match.group(1)), text)
    unclosed = False
    if _LEDGER_OPEN_RE.search(prose):
        unclosed = True
        prose = _LEDGER_OPEN_RE.sub("", prose)
    prose = re.sub(r"\n{3,}", "\n\n", prose).strip()

    legal = len(rows)
    if unclosed:
        rows.clear()
        closed = False
        force_callback = True
    else:
        # Empty closed block is an explicit look with nothing to write.
        closed = bool(saw_closed and (explicit_none or legal or rejected_form == 0))
        force_callback = bool(saw_closed and not closed)
    return prose, {
        "closed": closed,
        "force_callback": force_callback,
        "explicit_none": bool(
            closed and legal == 0 and (explicit_none or rejected_form == 0)
        ),
        "rows": rows,
        "rejected_form": rejected_form,
    }


def ledger_analyst_gate(ledger: Optional[Dict[str, Any]], analyst_reason: str = "") -> str:
    """How a peeled tail changes the Analyst callback.

    ``suppress`` — a closed block was present. Commit it, then
    ``ledger_needs_analyst`` may still call for a cue the lines did not cover.
    ``force`` — the tag was missing a close, or every line failed the grammar.
    ``keep`` — no tag, or the ledger is frozen / this was a command.
    """
    block = ledger if isinstance(ledger, dict) else {}
    reason = str(analyst_reason or "")
    if block.get("closed") and reason != "ledger_frozen":
        return "suppress"
    if block.get("force_callback") and reason not in {"ledger_frozen", "command_mode"}:
        return "force"
    return "keep"


def _cue_stem(token: str) -> str:
    word = str(token or "").strip().lower()
    if word == "afraid" or word.startswith("fear"):
        return "fear"
    if word.startswith("trust"):
        return "trust"
    if word.startswith("owe") or word.startswith("debt") or word == "indebted":
        return "owe"
    return ""


def committed_cue_covers(rows: Optional[List[Dict[str, Any]]]) -> set:
    """Cue classes a committed ledger actually accounted for.

    ``wary`` covers nothing. A trust line covers ``trust``. An inventory
    line covers ``item``. ``knowledge.fear`` covers ``fear``.
    """
    covered: set = set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        kind = str(row.get("type") or "")
        if kind == "relation":
            stem = _cue_stem(str(row.get("predicate") or ""))
            if stem:
                covered.add(stem)
            continue
        attr = str(row.get("attribute") or "")
        if kind == "attribute" and attr.startswith("inventory."):
            covered.add("item")
        elif kind == "attribute" and attr.startswith("knowledge."):
            stem = _cue_stem(attr.split(".", 1)[1] if "." in attr else "")
            if stem:
                covered.add(stem)
    return covered


def ledger_needs_analyst(
    ledger: Optional[Dict[str, Any]],
    summary: Optional[Dict[str, Any]],
    cues: Optional[set] = None,
) -> bool:
    """True when a closed ledger left a real cue unrecorded.

    ``none`` and an all-refused block cover nothing. With no cue, the
    Analyst stays off. A repeated bond does not cover a different cue.
    """
    block = ledger if isinstance(ledger, dict) else {}
    if not block.get("closed"):
        return False
    report = summary if isinstance(summary, dict) else {}
    if report.get("error") and cues:
        return True
    uncovered = set(cues or []) - committed_cue_covers(report.get("committed"))
    return bool(uncovered)


def ledger_changes(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Map grammar rows to analyst change dicts. Ids are not checked here."""
    changes: List[Dict[str, Any]] = []
    for row in rows or []:
        kind = row.get("kind")
        if kind == "rel":
            changes.append(
                {
                    "type": "relation",
                    "subject": row["subject"],
                    "object": row["object"],
                    "predicate": row["predicate"],
                    "strength": 0.5,
                    "valence": "neutral",
                    "confidence": 1.0,
                }
            )
        elif kind == "item":
            changes.append(
                {
                    "type": "attribute",
                    "entity": row["entity"],
                    "attribute": f"inventory.{row['item_id']}",
                    "new_value": row.get("op") != "drop",
                    "confidence": 1.0,
                }
            )
        elif kind == "secret":
            changes.append(
                {
                    "type": "secret_discover",
                    "entity": row["entity"],
                    "secret_id": row["secret_id"],
                    "confidence": 1.0,
                }
            )
        elif kind == "agenda":
            changes.append(
                {
                    "type": "complete_agenda",
                    "entity": row["entity"],
                    "agenda_key": row["agenda_key"],
                    "confidence": 1.0,
                }
            )
    return changes
