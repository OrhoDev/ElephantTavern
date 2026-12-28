"""Spoken titles and former names for people and places.

Authored card and location aliases, plus this save's session ``alias.*``
attributes, are mention phrases. Query expansion appends the canonical
person or place name. People stay character entities. Places stay location
entities. Another save and Character DM do not share the session rows.
A unique pairing in this beat can bind a title even when the ledger skips it.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any, Dict, List, Optional, Set, Tuple

from engine.memory.schema import _connect, ensure_schema

_SENTENCE_RE = re.compile(r"(?<=[.!?;\u2026])[\"'\u201d\u2019)]*\s+|\n+")
_TAG_RE = re.compile(r"<[^>]*>")
_TITLE_RE = (
    r"(?:(?:a|an|the)\s+)?"
    r"([A-Za-z][A-Za-z'-]*(?:\s+[A-Za-z][A-Za-z'-]*){0,3})"
)
_TITLE_STOP = frozenset({
    "on", "in", "at", "of", "for", "with", "from", "by", "to", "and",
    "or", "who", "that", "this", "here", "there", "now", "today",
})

_PRONOUNS = frozenset({
    "this", "that", "these", "those", "it", "he", "she", "they",
    "him", "her", "them", "me", "you", "i", "we", "us",
})


def is_alias_attribute(key: str) -> bool:
    from engine.story_objects import ALIAS_PREFIX, _ALIAS_KEY_RE

    token = str(key or "").strip()
    return token.startswith(ALIAS_PREFIX) and bool(_ALIAS_KEY_RE.match(token))


def _session_id(context: Optional[dict]) -> Optional[int]:
    if not isinstance(context, dict):
        return None
    if not str(context.get("memory_session_id") or "").strip() and context.get("memory_event_id") is None:
        return None
    try:
        from engine.memory.identity import resolve_memory_event_id

        sid = resolve_memory_event_id(context)
        return int(sid) if sid else None
    except Exception:
        return None


def _world_id(context: Optional[dict]) -> str:
    try:
        from engine.memory.identity import world_id_from_context

        return world_id_from_context(context)
    except Exception:
        return ""


def _alias_list(raw: Any) -> List[str]:
    if isinstance(raw, str):
        text = raw.strip()
        return [text] if text else []
    if not isinstance(raw, (list, tuple)):
        return []
    out: List[str] = []
    for item in raw:
        text = str(item or "").strip()
        if text:
            out.append(text)
    return out


def roster_names(context: Optional[dict]) -> List[str]:
    names: List[str] = []
    seen: Set[str] = set()

    def _add(raw: Any) -> None:
        name = str(raw or "").strip()
        key = name.casefold()
        if not name or key in seen:
            return
        seen.add(key)
        names.append(name)

    ctx = context if isinstance(context, dict) else {}
    for char in ctx.get("characters") or []:
        if isinstance(char, dict):
            _add(char.get("name"))
        else:
            _add(char)
    sm = ctx.get("state_manager")
    chars = getattr(sm, "characters", None) if sm is not None else None
    if isinstance(chars, dict):
        for key, row in chars.items():
            _add(key)
            if isinstance(row, dict):
                _add(row.get("name"))
    elif isinstance(chars, list):
        for row in chars:
            if isinstance(row, dict):
                _add(row.get("name"))
    return names


def _character_records(context: Optional[dict]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    ctx = context if isinstance(context, dict) else {}
    for char in ctx.get("characters") or []:
        if isinstance(char, dict):
            rows.append(char)
    sm = ctx.get("state_manager")
    chars = getattr(sm, "characters", None) if sm is not None else None
    if isinstance(chars, dict):
        for key, row in chars.items():
            if isinstance(row, dict):
                copied = dict(row)
                copied.setdefault("name", row.get("name") or key)
                rows.append(copied)
    elif isinstance(chars, list):
        for row in chars:
            if isinstance(row, dict):
                rows.append(row)
    return rows


def _location_records(context: Optional[dict]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    ctx = context if isinstance(context, dict) else {}
    sm = ctx.get("state_manager")
    authored = getattr(sm, "locations", None) if sm is not None else None
    if not authored and isinstance(ctx.get("locations"), list):
        authored = ctx.get("locations")
    for row in authored or []:
        if isinstance(row, dict):
            rows.append(row)
        elif str(row or "").strip():
            rows.append({"name": str(row).strip()})
    for row in ctx.get("session_locations") or []:
        if isinstance(row, dict):
            rows.append(row)
        elif str(row or "").strip():
            rows.append({"name": str(row).strip()})
    scene = str(ctx.get("scene") or "").strip()
    if scene:
        rows.append({"name": scene})
    return rows


def known_place_name(context: Optional[dict], subject: str) -> str:
    """Canonical place name when ``subject`` is a known location in this save."""
    wanted = str(subject or "").strip()
    if not wanted:
        return ""
    try:
        from engine.location.tree import location_index_from_context, resolve_location_node

        node = resolve_location_node(wanted, location_index_from_context(context))
        if node:
            return str(node.get("name") or node.get("id") or wanted).strip()
    except Exception:
        pass
    folded = wanted.casefold()
    for row in _location_records(context):
        name = str(row.get("name") or row.get("id") or "").strip()
        if name and name.casefold() == folded:
            return name
        loc_id = str(row.get("id") or "").strip()
        if loc_id and loc_id.casefold() == folded:
            return name or loc_id
    return ""


def roster_character_name(context: Optional[dict], subject: str) -> str:
    wanted = str(subject or "").strip().casefold()
    if not wanted:
        return ""
    for name in roster_names(context):
        if name.casefold() == wanted:
            return name
    return ""


def alias_value_flag(value: Any, context: Optional[dict], subject: str = "") -> str:
    """Empty when the alias may bind. Otherwise a refuse flag."""
    from engine.story_objects import alias_attribute_key, bare_mint_token

    phrase = " ".join(str(value or "").strip().split())
    if not phrase:
        return "alias_unusable"
    folded = phrase.casefold()
    if folded in _PRONOUNS or bare_mint_token(phrase):
        return "alias_unusable"
    if not alias_attribute_key(phrase):
        return "alias_unusable"
    host = str(subject or "").strip().casefold()
    for name in roster_names(context):
        if name.casefold() == folded and name.casefold() != host:
            return "alias_roster_collision"
    return ""


def _authored_bindings(context: Optional[dict]) -> List[Tuple[str, str, str]]:
    """``(kind, canonical, alias)`` from character cards and location records."""
    out: List[Tuple[str, str, str]] = []
    seen: Set[Tuple[str, str, str]] = set()

    def _add(kind: str, canonical: str, alias: str) -> None:
        name = str(canonical or "").strip()
        phrase = str(alias or "").strip()
        if not name or not phrase or phrase.casefold() == name.casefold():
            return
        key = (kind, name.casefold(), phrase.casefold())
        if key in seen:
            return
        seen.add(key)
        out.append((kind, name, phrase))

    for row in _character_records(context):
        name = str(row.get("name") or "").strip()
        for alias in _alias_list(row.get("aliases")):
            _add("character", name, alias)
    for row in _location_records(context):
        name = str(row.get("name") or row.get("id") or "").strip()
        for alias in _alias_list(row.get("aliases")):
            _add("location", name, alias)
    return out


def _session_bindings(
    context: Optional[dict],
    *,
    conn: Optional[sqlite3.Connection] = None,
) -> List[Tuple[str, str, str]]:
    sid = _session_id(context)
    if not sid:
        return []
    world = _world_id(context)
    own = conn is None
    db = conn or _connect()
    out: List[Tuple[str, str, str]] = []
    try:
        ensure_schema()
        sql = """
            SELECT e.name, e.type, a.value
            FROM attributes a
            JOIN entities e ON e.id = a.entity_id
            WHERE a.session_id = ? AND a.superseded_by IS NULL
              AND lower(e.type) IN ('character', 'location')
              AND a.key LIKE 'alias.%'
        """
        params: List[Any] = [int(sid)]
        if world:
            sql += " AND e.world_id = ?"
            params.append(world)
        rows = db.execute(sql, params).fetchall()
        for row in rows:
            name = str(row["name"] if isinstance(row, sqlite3.Row) else row[0] or "").strip()
            kind = str(row["type"] if isinstance(row, sqlite3.Row) else row[1] or "").strip().lower()
            phrase = str(row["value"] if isinstance(row, sqlite3.Row) else row[2] or "").strip()
            if name.startswith("s") and ":" in name:
                continue
            if name and phrase:
                out.append((kind or "character", name, phrase))
    except sqlite3.OperationalError:
        return []
    finally:
        if own:
            db.close()
    return out


def entity_alias_bindings(
    context: Optional[dict],
    *,
    conn: Optional[sqlite3.Connection] = None,
) -> List[Tuple[str, str, str]]:
    """Authored plus this save's session aliases for people and places."""
    return _authored_bindings(context) + _session_bindings(context, conn=conn)


def collect_entity_alias_phrases(
    context: Optional[dict],
    *,
    conn: Optional[sqlite3.Connection] = None,
) -> List[str]:
    phrases: List[str] = []
    seen: Set[str] = set()
    for _kind, _name, alias in entity_alias_bindings(context, conn=conn):
        key = " ".join(alias.strip().lower().split())
        if len(key) < 3 or key in seen:
            continue
        seen.add(key)
        phrases.append(alias)
    return phrases


def expand_query_with_entity_aliases(query: str, context: Optional[dict]) -> str:
    """Append the canonical person or place when the line uses a stored alias."""
    from engine.story_objects import _alias_in

    text = str(query or "").strip()
    if not text or not isinstance(context, dict):
        return text
    extras: List[str] = []
    seen: Set[str] = set()
    for _kind, canonical, alias in entity_alias_bindings(context):
        if not _alias_in(text, alias):
            continue
        key = canonical.casefold()
        if key in seen or _alias_in(text, canonical):
            continue
        seen.add(key)
        extras.append(canonical)
    if not extras:
        return text
    return " ".join([text, *extras]).strip()


def resolve_alias_host(
    subject: str,
    context: Optional[dict],
) -> Optional[Dict[str, Any]]:
    """Existing person or place that may carry a session alias. Does not mint a card."""
    if not isinstance(context, dict):
        return None
    world = _world_id(context)
    if not world:
        return None
    from engine.memory.identity import create_entity, get_entity_id_by_name

    character = roster_character_name(context, subject)
    if character:
        eid = get_entity_id_by_name(character, world_id=world)
        if not eid:
            try:
                eid = create_entity(character, "character", world_id=world)
            except Exception:
                return None
        return {"entity_id": int(eid), "kind": "character", "name": character}

    place = known_place_name(context, subject)
    if not place:
        return None
    eid = get_entity_id_by_name(place, world_id=world)
    if eid:
        from engine.story_objects import _entity_type

        kind = _entity_type(int(eid))
        if kind and kind != "location":
            return None
    if not eid:
        try:
            eid = create_entity(place, "location", world_id=world)
        except Exception:
            return None
    return {"entity_id": int(eid), "kind": "location", "name": place}


def _turn_blob(context: Optional[dict]) -> str:
    ctx = context if isinstance(context, dict) else {}
    pending = ctx.get("_pending_turn") if isinstance(ctx.get("_pending_turn"), dict) else {}
    return " ".join(
        str(part or "")
        for part in (
            ctx.get("_turn_user_input"),
            ctx.get("_turn_narration"),
            pending.get("user_input"),
            pending.get("narration"),
        )
    )


def _phrase_in_sentence(sentence: str, phrase: str) -> bool:
    needle = " ".join(str(phrase or "").strip().split())
    if len(needle) < 2:
        return False
    return re.search(
        r"(?<!\w)" + re.escape(needle) + r"(?!\w)",
        sentence or "",
        flags=re.IGNORECASE,
    ) is not None


def _clean_title(raw: str) -> str:
    words = [w for w in str(raw or "").strip().split() if w]
    kept: List[str] = []
    stop = _TITLE_STOP | {"a", "an", "the", "who", "that", "which"}
    for index, word in enumerate(words):
        token = word.casefold().strip(".,;:!?")
        if index > 0 and token in stop:
            break
        if index == 0 and token in stop:
            continue
        kept.append(word.strip(".,;:!?"))
    return " ".join(kept).strip()


def _host_phrases(context: Optional[dict]) -> List[Tuple[str, str, str]]:
    """``(phrase, canonical, kind)`` longest phrase first."""
    found: List[Tuple[str, str, str]] = []
    seen: Set[Tuple[str, str]] = set()

    def _add(phrase: str, canonical: str, kind: str) -> None:
        text = " ".join(str(phrase or "").strip().split())
        name = str(canonical or "").strip()
        if len(text) < 2 or not name:
            return
        key = (text.casefold(), name.casefold())
        if key in seen:
            return
        seen.add(key)
        found.append((text, name, kind))

    names: List[str] = []
    seen_names: Set[str] = set()
    for row in _character_records(context):
        name = str(row.get("name") or "").strip()
        key = name.casefold()
        if not name or key in seen_names:
            continue
        seen_names.add(key)
        names.append(name)
    if not names:
        names = roster_names(context)
    first_counts: Dict[str, int] = {}
    for name in names:
        first = name.split()[0] if name.split() else ""
        if first:
            first_counts[first.casefold()] = first_counts.get(first.casefold(), 0) + 1
        _add(name, name, "character")
    for name in names:
        first = name.split()[0] if name.split() else ""
        if first and first_counts.get(first.casefold()) == 1 and first.casefold() != name.casefold():
            _add(first, name, "character")
    for kind, canonical, alias in entity_alias_bindings(context):
        _add(alias, canonical, kind)
        _add(canonical, canonical, kind)
    for row in _location_records(context):
        name = str(row.get("name") or "").strip()
        loc_id = str(row.get("id") or "").strip()
        if name:
            _add(name, name, "location")
        if loc_id:
            _add(loc_id, name or loc_id, "location")
    found.sort(key=lambda row: len(row[0]), reverse=True)
    return found


def _hosts_in_sentence(sentence: str, context: Optional[dict]) -> List[Tuple[str, str]]:
    hits: List[Tuple[str, str]] = []
    seen: Set[str] = set()
    for phrase, canonical, kind in _host_phrases(context):
        if not _phrase_in_sentence(sentence, phrase):
            continue
        key = f"{kind}:{canonical.casefold()}"
        if key in seen:
            continue
        seen.add(key)
        hits.append((canonical, kind))
    return hits


def _titles_for_host(sentence: str, host_phrase: str) -> List[str]:
    host = re.escape(host_phrase)
    patterns = (
        # ``is the locksmith``. ``is not here`` and ``is tired`` are not titles.
        rf"(?i){host}\s+is\s+(?:a|an|the)\s+([A-Za-z][A-Za-z'-]*(?:\s+[A-Za-z][A-Za-z'-]*){{0,3}})",
        rf"(?i){host},\s+(?:a|an|the)\s+([A-Za-z][A-Za-z'-]*(?:\s+[A-Za-z][A-Za-z'-]*){{0,3}})",
        rf"(?i)(?:a|an|the)\s+([A-Za-z][A-Za-z'-]*(?:\s+[A-Za-z][A-Za-z'-]*){{0,3}}),\s+{host}",
        # ``Ren called the guards`` is not a title either.
        rf"(?i)(?:\b(?:is|was|are|were|be|been|being|also|once|formerly|now)\s+called|\bknown\s+as)\s+{_TITLE_RE}",
    )
    titles: List[str] = []
    seen: Set[str] = set()
    for pattern in patterns:
        for match in re.finditer(pattern, sentence or ""):
            title = _clean_title(match.group(1))
            key = title.casefold()
            if not title or key in seen:
                continue
            seen.add(key)
            titles.append(title)
    return titles


def _alias_bound_elsewhere(
    context: Optional[dict],
    host_name: str,
    phrase: str,
) -> bool:
    wanted = " ".join(str(phrase or "").strip().lower().split())
    host = str(host_name or "").strip().casefold()
    if not wanted:
        return False
    for _kind, canonical, alias in entity_alias_bindings(context):
        if " ".join(alias.strip().lower().split()) != wanted:
            continue
        if canonical.casefold() != host:
            return True
    return False


def _job_held_elsewhere(
    context: Optional[dict],
    host_name: str,
    job: str,
    *,
    conn: Optional[sqlite3.Connection] = None,
) -> bool:
    wanted = " ".join(str(job or "").strip().lower().split())
    host = str(host_name or "").strip().casefold()
    if not wanted:
        return False
    world = _world_id(context)
    sid = _session_id(context)
    if not world or not sid:
        return False
    from engine.memory.identity import get_entity_id_by_name

    own = conn is None
    db = conn or _connect()
    try:
        for name in roster_names(context):
            if name.casefold() == host:
                continue
            eid = get_entity_id_by_name(name, world_id=world, conn=db)
            if not eid:
                continue
            row = db.execute(
                """
                SELECT value FROM attributes
                WHERE entity_id = ? AND key = 'knowledge.job'
                  AND superseded_by IS NULL
                  AND (session_id = ? OR session_id IS NULL)
                ORDER BY CASE WHEN session_id IS NULL THEN 0 ELSE 1 END, id DESC
                LIMIT 1
                """,
                (int(eid), int(sid)),
            ).fetchone()
            if not row:
                continue
            held = " ".join(str(row["value"] if isinstance(row, sqlite3.Row) else row[0] or "").strip().lower().split())
            if held == wanted:
                return True
    except sqlite3.OperationalError:
        return True
    finally:
        if own:
            db.close()
    return _alias_bound_elsewhere(context, host_name, job) or _alias_bound_elsewhere(
        context, host_name, f"the {job}"
    )


def write_entity_alias(
    context: Optional[dict],
    host_name: str,
    phrase: str,
    *,
    turn_number: int = 0,
    source: str = "system",
) -> bool:
    """Write one session alias onto an existing person or place."""
    if not isinstance(context, dict):
        return False
    sid = _session_id(context)
    if not sid:
        return False
    host = resolve_alias_host(host_name, context)
    if not host:
        return False
    shown = " ".join(str(phrase or "").strip().split())
    if alias_value_flag(shown, context, host["name"]):
        return False
    if _alias_bound_elsewhere(context, host["name"], shown):
        return False
    from engine.story_objects import alias_attribute_key
    from engine.memory.attributes import set_attribute

    key = alias_attribute_key(shown)
    if not key:
        return False
    try:
        from engine.memory_store import get_active_attributes

        current = get_active_attributes(int(host["entity_id"]), session_id=sid)
        existing = str((current or {}).get(key) or "").strip()
        if existing:
            return False
    except Exception:
        pass
    set_attribute(
        int(host["entity_id"]),
        key,
        shown,
        "text",
        source=source,
        session_id=sid,
        turn_number=int(turn_number or 0),
    )
    try:
        from engine.memory.mentions import backfill_phrase_mentions

        backfill_phrase_mentions(sid, shown, context=context)
    except Exception:
        pass
    return True


def job_alias_spec(
    context: Optional[dict],
    host_name: str,
    job: Any,
    *,
    entity_id: Optional[int] = None,
    session_id: Optional[int] = None,
    turn_number: int = 0,
    source: str = "system",
    conn: Optional[sqlite3.Connection] = None,
) -> Optional[Dict[str, Any]]:
    """Alias row for a unique job, or None when another person already holds it."""
    if not isinstance(context, dict):
        return None
    host = resolve_alias_host(host_name, context)
    if not host and entity_id:
        host = named_entity_alias_host(int(entity_id), context)
    if not host or host.get("kind") != "character":
        return None
    shown = " ".join(str(job or "").strip().split())
    if not shown:
        return None
    phrase = shown if shown.casefold().startswith(("a ", "an ", "the ")) else f"the {shown}"
    if alias_value_flag(phrase, context, host["name"]):
        phrase = shown
    if alias_value_flag(phrase, context, host["name"]):
        return None
    if _job_held_elsewhere(context, host["name"], shown, conn=conn):
        return None
    from engine.story_objects import alias_attribute_key

    key = alias_attribute_key(phrase)
    sid = session_id if session_id is not None else _session_id(context)
    if not key or not sid:
        return None
    return {
        "entity_id": int(host["entity_id"]),
        "key": key,
        "value": phrase,
        "value_type": "text",
        "confidence": 1.0,
        "source": source,
        "session_id": int(sid),
        "turn_number": int(turn_number or 0),
    }


def bind_beat_entity_aliases(context: Optional[dict], *, turn_number: int = 0) -> bool:
    """Bind a unique person or place title from this beat.

    The ledger can close as ``none`` on the beat that first uses the title.
    Python still records the alias when one sentence names exactly one host
    and one usable title.
    """
    if not isinstance(context, dict) or not _session_id(context):
        return False
    blob = _TAG_RE.sub(" ", _turn_blob(context))
    wrote = False
    hosts = _host_phrases(context)
    for sentence in _SENTENCE_RE.split(blob):
        text = " ".join(str(sentence or "").split())
        if not text:
            continue
        named = _hosts_in_sentence(text, context)
        if len(named) != 1:
            continue
        canonical, _kind = named[0]
        titles: List[str] = []
        seen_titles: Set[str] = set()
        for phrase, host_name, _host_kind in hosts:
            if host_name.casefold() != canonical.casefold():
                continue
            if not _phrase_in_sentence(text, phrase):
                continue
            for title in _titles_for_host(text, phrase):
                key = title.casefold()
                if key in seen_titles:
                    continue
                seen_titles.add(key)
                titles.append(title)
        if len(titles) != 1:
            continue
        if write_entity_alias(
            context, canonical, titles[0], turn_number=turn_number, source="system"
        ):
            wrote = True
    return wrote


def named_entity_alias_host(
    entity_id: int,
    context: Optional[dict] = None,
) -> Optional[Dict[str, Any]]:
    """Character or location row for an already resolved entity id."""
    if not entity_id:
        return None
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT id, name, type, world_id FROM entities WHERE id = ?",
            (int(entity_id),),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    kind = str(row["type"] or "").strip().lower()
    if kind not in {"character", "location"}:
        return None
    world = _world_id(context)
    if world and str(row["world_id"] or "").strip() != world:
        return None
    name = str(row["name"] or "").strip()
    if name.startswith("s") and ":" in name:
        return None
    return {"entity_id": int(row["id"]), "kind": kind, "name": name}
