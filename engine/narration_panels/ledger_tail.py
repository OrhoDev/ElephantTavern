"""Closed <ledger> tail on a narrator completion.

The block is a proposal. It is peeled for commit and for the play UI. A closed
grammar block is put back on the history row so the next reply can copy it.
Repair is mechanical. A line that is still not the grammar is wiped and is not
quoted back.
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
_KEYWORDS = frozenset(
    {"rel", "relation", "item", "promise", "fact", "secret", "agenda", "time", "none"}
)
_TIME_TAIL_RE = re.compile(r'(?i)^"?([a-z]+(?:[ _]night)?)"?(?:\s+\+?(\d{1,3})(?:\s+days?)?)?$')
_SENTENCE_RE = re.compile(r"(?<=[.!?…。！？])\s*|\n+|(?=</?[A-Z])")
_PREDICATE_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")
_DIGIT_ID_RE = re.compile(r"^[0-9]+$")
_CURLY_QUOTES = str.maketrans({"\u201c": '"', "\u201d": '"', "\u00ab": '"', "\u00bb": '"'})
_QUOTED = r'"([^"]{1,160})"'
_QUOTED_ITEM_RE = re.compile(rf"^\s*{_QUOTED}\s+(take|drop)\s*$", re.IGNORECASE)
_PROMISE_TAIL_RE = re.compile(rf"^\s*{_QUOTED}(?:\s+(open|kept|broken|dropped))?\s*$", re.IGNORECASE)
_FACT_TAIL_RE = re.compile(
    rf'^\s*([A-Za-z][A-Za-z0-9_-]{{0,40}})\s+(?:{_QUOTED}|([^\s"]{{1,60}}))\s*$'
)


def item_slug(name: str) -> str:
    """``silver compass`` -> ``silver_compass``, the id shape the Analyst emits."""
    from engine.inventory import ascii_slug

    return ascii_slug(name, sep="_", limit=60)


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
    # ``Ren`` for Ren Carver, when only one person here has that first name.
    first = re.match(r"[^\s\"]+(?=\s|$)", body)
    short = [name for name in names if " " in name and first and name.split()[0] == first.group(0)]
    if len(short) == 1 and first.group(0)[:1].isupper() and len(first.group(0)) > 2:
        return short[0], body[first.end() :]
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


def _parse_quoted_item(repaired: str, names: List[str]) -> Optional[Dict[str, Any]]:
    """``item Ren "silver compass" take``. Only a quoted name may be a new prop."""
    rest = re.sub(r"^item\b", "", repaired, count=1, flags=re.IGNORECASE).strip()
    matched = _match_roster_name(rest, names)
    if not matched:
        return None
    tail = _QUOTED_ITEM_RE.match(matched[1])
    if not tail:
        return None
    label = " ".join(tail.group(1).split())
    slug = item_slug(label)
    if not slug or _DIGIT_ID_RE.match(slug):
        return None
    return {
        "kind": "item",
        "entity": matched[0],
        "item_id": slug,
        "name": label,
        "op": tail.group(2).lower(),
    }


def _parse_promise(repaired: str, names: List[str]) -> Optional[Dict[str, Any]]:
    """``promise Jordan Ren "bring back the lantern" [kept|broken|dropped]``."""
    rest = re.sub(r"^promise\b", "", repaired, count=1, flags=re.IGNORECASE).strip()
    who = _match_roster_name(rest, names)
    if not who:
        return None
    # Live models also write ``Jordan to Ren`` and ``Jordan ToRen``.
    other = _match_roster_name(who[1], names) or _match_roster_name(
        re.sub(r"^\s*(?:->|to)\s*", "", who[1], flags=re.IGNORECASE), names
    )
    if not other or other[0].lower() == who[0].lower():
        return None
    tail = _PROMISE_TAIL_RE.match(other[1])
    if not tail:
        return None
    what = " ".join(tail.group(1).split())
    if not what:
        return None
    return {
        "kind": "promise",
        "who": who[0],
        "to": other[0],
        "what": what,
        "status": (tail.group(2) or "open").lower(),
    }


def _parse_fact(repaired: str, names: List[str]) -> Optional[Dict[str, Any]]:
    """``fact "spare key" material "bone"``. The subject is a person or a thing."""
    rest = re.sub(r"^fact\b", "", repaired, count=1, flags=re.IGNORECASE).strip()
    is_character = False
    matched = _match_roster_name(rest, names)
    if matched:
        subject, tail_text = matched
        is_character = True
    else:
        head = re.match(rf'^(?:{_QUOTED}|([^\s"]{{1,40}}))(\s.*)$', rest)
        if not head:
            return None
        subject, tail_text = (head.group(1) or head.group(2)), head.group(3)
    tail = _FACT_TAIL_RE.match(tail_text)
    if not tail:
        return None
    subject = " ".join(str(subject).split())
    value = " ".join(str(tail.group(2) or tail.group(3) or "").split())
    if not subject or not value:
        return None
    return {
        "kind": "fact",
        "subject": subject,
        "topic": tail.group(1).lower(),
        "value": value,
        "character": is_character,
    }


def _parse_time(repaired: str) -> Optional[Dict[str, Any]]:
    """``time evening``, or ``time morning 2`` for two days later."""
    from engine.chrono.bands import lookup_chrono_band

    tail = _TIME_TAIL_RE.match(repaired[len("time"):].strip())
    band = lookup_chrono_band(tail.group(1)) if tail else None
    return {"kind": "time", "band": band.id, "days": int(tail.group(2) or 0)} if band else None


def _parse_line(raw: str, names: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    """Return a grammar row, or None when the line is not the grammar."""
    repaired = _repair_line(str(raw or "").translate(_CURLY_QUOTES))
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
    if key == "promise":
        return _parse_promise(repaired, list(names or []))
    if key == "time":
        return _parse_time(repaired)
    if key == "fact":
        return _parse_fact(repaired, list(names or []))
    if key == "item":
        roster_names = list(names or [])
        if roster_names:
            quoted = _parse_quoted_item(repaired, roster_names)
            if quoted:
                return quoted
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


def _without_replays(text: str) -> str:
    """Drop what follows the first ledger when it only tells the same scene again.

    Some models do not stop after their closing block and start over, up to the token limit.
    """
    first = _LEDGER_CLOSED_RE.search(text)
    if not first:
        return text
    told = {_plain(part) for part in _SENTENCE_RE.split(text[: first.start()])}
    after = [_plain(part) for part in _SENTENCE_RE.split(text[first.end() :])]
    after = [part for part in after if len(part) >= 20]
    again = sum(part in told for part in after)
    return text[: first.end()] if after and again * 2 >= len(after) else text


def _plain(sentence: str) -> str:
    return " ".join(re.sub(r"<[^>]*>|[^\w\s]", " ", sentence).lower().split())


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
    text = _without_replays(str(raw or ""))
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


def _format_ledger_row(row: Dict[str, Any]) -> str:
    """Rebuild one grammar line from a peeled row."""
    kind = str((row or {}).get("kind") or "")
    if kind == "rel":
        return f"rel {row['subject']} {row['object']} {row['predicate']}"
    if kind == "item":
        if row.get("name"):
            return f"item {row['entity']} \"{row['name']}\" {row.get('op') or 'take'}"
        return f"item {row['entity']} {row.get('item_id') or ''} {row.get('op') or 'take'}"
    if kind == "promise":
        status = str(row.get("status") or "open")
        tail = f" {status}" if status != "open" else ""
        return f"promise {row['who']} {row['to']} \"{row['what']}\"{tail}"
    if kind == "fact":
        subject = row.get("subject") or ""
        head = str(subject) if row.get("character") else f"\"{subject}\""
        return f"fact {head} {row.get('topic') or 'detail'} \"{row.get('value') or ''}\""
    if kind == "secret":
        return f"secret {row['entity']} {row['secret_id']}"
    if kind == "agenda":
        return f"agenda {row['entity']} {row['agenda_key']}"
    return ""


def format_closed_ledger(ledger: Optional[Dict[str, Any]]) -> str:
    """Canonical <ledger> for history so the next turn can copy a real close.

    Only a closed block is replayed. Bad or cut tags stay out of history.
    """
    block = ledger if isinstance(ledger, dict) else {}
    if not block.get("closed"):
        return ""
    lines: List[str] = []
    rows = block.get("rows") or []
    for row in rows:
        line = _format_ledger_row(row)
        if line:
            lines.append(line)
    # A time line is not replayed: copied into the next reply, it would move the clock again.
    if not lines and (block.get("explicit_none") or any(row.get("kind") == "time" for row in rows)):
        lines.append("none")
    if not lines:
        return ""
    return "<ledger>\n" + "\n".join(lines) + "\n</ledger>"


def ledger_analyst_gate(ledger: Optional[Dict[str, Any]], analyst_reason: str = "") -> str:
    """How a peeled tail changes the Analyst callback.

    ``suppress`` — a closed block was present. Commit it. Cue sentences do
    not reopen the Analyst after that close.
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
                    "_ledger_asserted": True,
                }
            )
        elif kind == "item":
            token = str(row["item_id"])
            if token.lower().startswith("session-"):
                # The key the item was first saved under.
                token = token[len("session-"):].replace("-", "_")
            change = {
                "type": "attribute",
                "entity": row["entity"],
                "attribute": f"inventory.{token}",
                "new_value": row["count"] if "count" in row else row.get("op") != "drop",
                "confidence": 1.0,
                "_ledger_asserted": True,
                "_grounded_fact": True,
            }
            if row.get("name"):
                change["_item_name"] = row["name"]
            if row.get("_grounded_item"):
                change["_grounded_item"] = True
            changes.append(change)
        elif kind == "fact":
            topic = item_slug(row["topic"])
            if topic == "alias":
                from engine.story_objects import alias_attribute_key

                attribute = alias_attribute_key(row["value"])
                if not attribute:
                    continue
            elif row.get("character"):
                attribute = f"knowledge.{topic}"
            elif topic == "material":
                attribute = "material"
            elif topic == "colour":
                from engine.story_objects import material_from_colour

                attribute = "material" if material_from_colour(row["value"]) else "detail.colour"
            else:
                attribute = f"detail.{topic}"
            changes.append(
                {
                    "type": "attribute",
                    "entity": row["subject"],
                    "attribute": attribute,
                    "new_value": row["value"],
                    "confidence": 1.0,
                    "_grounded_fact": True,
                    "_ledger_asserted": True,
                }
            )
        elif kind == "secret":
            changes.append(
                {
                    "type": "secret_discover",
                    "entity": row["entity"],
                    "secret_id": row["secret_id"],
                    "confidence": 1.0,
                    "_ledger_asserted": True,
                }
            )
        elif kind == "time":
            changes.append(
                {
                    "type": "time_skip",
                    "band": row["band"],
                    "day_delta": row["days"],
                    "confidence": 1.0,
                    "source": "narrator_ledger",
                    "_ledger_asserted": True,
                }
            )
        elif kind == "agenda":
            changes.append(
                {
                    "type": "complete_agenda",
                    "entity": row["entity"],
                    "agenda_key": row["agenda_key"],
                    "confidence": 1.0,
                    "_ledger_asserted": True,
                }
            )
    return changes
