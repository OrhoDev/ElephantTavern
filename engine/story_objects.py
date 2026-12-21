"""Story-object cards on the existing entity ledger.

One prop is one ``item`` entity (a promise is a ``concept``). Display name,
material, and aliases are session-scoped attributes. ``set_attribute`` keeps
the previous value. The pocket list stays on the character; inventory apply
writes the ``holds`` relation in the same step. One card has one holder.

Entity names are ``s{session}:{slug}`` because ``entities`` names are unique
per world. Two saves must not share one necklace.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

CARD_TYPES = frozenset({"item", "concept"})
PLAIN_KEYS = frozenset({"label", "material", "catalog_id"})
ALIAS_PREFIX = "alias."
HOLDS = "holds"
RECENT_TURNS = 4
MAX_CARDS = 6

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_ALIAS_KEY_RE = re.compile(r"^alias\.[a-z0-9][a-z0-9_-]{0,40}$")
DETAIL_PREFIX = "detail."
MAX_DETAILS = 3
_DETAIL_KEY_RE = re.compile(r"^detail\.[a-z0-9][a-z0-9_-]{0,40}$")


def is_story_object_attribute(key: str) -> bool:
    k = str(key or "").strip()
    if k in PLAIN_KEYS:
        return True
    return bool(_ALIAS_KEY_RE.match(k) or _DETAIL_KEY_RE.match(k))


def _slug(token: str) -> str:
    raw = _SLUG_RE.sub("-", str(token or "").strip().lower()).strip("-")
    return (raw[:48] or "item")


def _session_id(context: Optional[dict]) -> Optional[int]:
    from engine.memory.identity import resolve_memory_event_id

    try:
        sid = resolve_memory_event_id(context)
    except Exception:
        return None
    return int(sid) if sid else None


def _world_id(context: Optional[dict]) -> Optional[str]:
    from engine.memory.identity import world_id_from_context

    try:
        return world_id_from_context(context)
    except Exception:
        return None


def internal_name(session_id: int, slug: str) -> str:
    return f"s{int(session_id)}:{_slug(slug)}"


def _belongs(name: str, session_id: int) -> bool:
    return str(name or "").startswith(f"s{int(session_id)}:")


def entity_belongs_to_session(entity_id: int, session_id: int) -> bool:
    from engine.memory.identity import get_entity_name

    name = get_entity_name(int(entity_id))
    return bool(name and _belongs(name, session_id))


def _phrase_in(haystack: str, phrase: str) -> bool:
    needle = str(phrase or "").strip()
    if len(needle) < 2:
        return False
    return re.search(
        r"(?<!\w)" + re.escape(needle) + r"(?!\w)",
        haystack or "",
        flags=re.IGNORECASE,
    ) is not None


def _connect():
    from engine.memory.schema import _connect as connect

    return connect()


def _current_attrs(entity_id: int, session_id: int) -> Dict[str, Dict[str, Any]]:
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT key, value, turn_number
            FROM attributes
            WHERE entity_id = ? AND session_id = ? AND superseded_by IS NULL
            """,
            (int(entity_id), int(session_id)),
        ).fetchall()
    finally:
        conn.close()
    out: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        out[str(row["key"])] = {
            "value": str(row["value"] or ""),
            "turn_number": row["turn_number"],
        }
    return out


def _previous_value(entity_id: int, session_id: int, key: str) -> Optional[str]:
    conn = _connect()
    try:
        row = conn.execute(
            """
            SELECT value FROM attributes
            WHERE entity_id = ? AND session_id = ? AND key = ? AND superseded_by IS NOT NULL
            ORDER BY id DESC LIMIT 1
            """,
            (int(entity_id), int(session_id), key),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    text = str(row["value"] or "").strip()
    return text or None


def _entity_type(entity_id: int) -> str:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT type FROM entities WHERE id = ?",
            (int(entity_id),),
        ).fetchone()
    finally:
        conn.close()
    return str(row["type"] or "").strip().lower() if row else ""


def find_card_by_catalog(context: dict, catalog_id: str) -> Optional[int]:
    sid = _session_id(context)
    if not sid or not str(catalog_id or "").strip():
        return None
    conn = _connect()
    try:
        row = conn.execute(
            """
            SELECT a.entity_id
            FROM attributes a
            JOIN entities e ON e.id = a.entity_id
            WHERE a.session_id = ? AND a.key = 'catalog_id' AND a.value = ?
              AND a.superseded_by IS NULL AND lower(e.type) = 'item'
            ORDER BY a.id DESC LIMIT 1
            """,
            (sid, str(catalog_id).strip()),
        ).fetchone()
    finally:
        conn.close()
    return int(row["entity_id"]) if row else None


def ensure_item_card(
    context: dict,
    *,
    slug: str,
    label: str,
    catalog_id: str = "",
    kind: str = "item",
    turn_number: int = 0,
) -> Optional[int]:
    """Create or reuse this session's card. Does not mint from an unknown phrase."""
    sid = _session_id(context)
    world = _world_id(context)
    if not sid or not world:
        return None
    card_kind = kind if kind in CARD_TYPES else "item"
    if catalog_id:
        existing = find_card_by_catalog(context, catalog_id)
        if existing:
            return existing
    from engine.memory.attributes import set_attribute
    from engine.memory.identity import create_entity, get_entity_id_by_name

    name = internal_name(sid, slug or label or catalog_id)
    eid = get_entity_id_by_name(name, world_id=world)
    if eid is None:
        eid = create_entity(name, card_kind, world_id=world)
    elif _entity_type(eid) not in CARD_TYPES:
        return None
    shown = str(label or slug or catalog_id).strip()
    if shown and not _current_attrs(eid, sid).get("label"):
        set_attribute(
            eid, "label", shown, "text", source="system",
            session_id=sid, turn_number=int(turn_number or 0),
        )
    cat = str(catalog_id or "").strip()
    if cat and not _current_attrs(eid, sid).get("catalog_id"):
        set_attribute(
            eid, "catalog_id", cat, "text", source="system",
            session_id=sid, turn_number=int(turn_number or 0),
        )
    return int(eid)


def set_card_fact(
    context: dict,
    entity_id: int,
    key: str,
    value: Any,
    *,
    turn_number: int = 0,
    source: str = "analyst",
    confidence: float = 1.0,
) -> bool:
    sid = _session_id(context)
    if not sid or not is_story_object_attribute(key):
        return False
    if not entity_belongs_to_session(entity_id, sid):
        return False
    if _entity_type(entity_id) not in CARD_TYPES:
        return False
    from engine.memory.attributes import set_attribute

    set_attribute(
        int(entity_id),
        str(key).strip(),
        value,
        "text",
        confidence=float(confidence or 1.0),
        source=source,
        session_id=sid,
        turn_number=int(turn_number or 0),
    )
    return True


def resolve_story_object_target(entity_name: str, context: dict) -> tuple[Optional[int], str]:
    """Return (entity id, flag). Flag is empty when the card is in this session."""
    sid = _session_id(context)
    world = _world_id(context)
    name = str(entity_name or "").strip()
    if not sid or not world or not name:
        return None, "entity_not_in_session"
    from engine.memory.identity import get_entity_id_by_name

    internal = get_entity_id_by_name(name, world_id=world)
    if internal and _belongs(name, sid) and _entity_type(internal) in CARD_TYPES:
        return int(internal), ""
    if internal and name.startswith("s") and ":" in name and not _belongs(name, sid):
        return None, "other_session"
    conn = _connect()
    try:
        row = conn.execute(
            """
            SELECT e.id
            FROM attributes a
            JOIN entities e ON e.id = a.entity_id
            WHERE a.session_id = ? AND a.superseded_by IS NULL
              AND lower(e.type) IN ('item', 'concept')
              AND (
                (a.key = 'label' AND lower(a.value) = lower(?))
                OR (a.key LIKE 'alias.%' AND lower(a.value) = lower(?))
              )
            ORDER BY a.id DESC LIMIT 1
            """,
            (sid, name, name),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None, "entity_not_in_session"
    return int(row["id"]), ""


def _holder_entity(context: dict, char: dict) -> Optional[int]:
    name = str((char or {}).get("name") or "").strip()
    world = _world_id(context)
    if not name or not world:
        return None
    from engine.memory.identity import create_entity, get_entity_id_by_name

    eid = get_entity_id_by_name(name, world_id=world)
    if eid:
        return int(eid)
    return int(create_entity(name, "character", world_id=world))


_BARE_MINT = frozenset({"pay", "take", "key", "ring", "item", "this"})


def bare_mint_token(token: str) -> bool:
    """Words that are not an object. They must not become a card or a pocket row."""
    raw = str(token or "").strip().lower().replace("_", " ").replace("-", " ")
    raw = " ".join(raw.split())
    return raw in _BARE_MINT


def retarget_knowledge_to_card(
    attribute: str,
    new_value: Any,
    context: Optional[dict],
) -> Optional[Dict[str, Any]]:
    """Move a knowledge claim that names a card onto that card.

    Object identity does not stay on the character. Facts that do not name a
    card in this session stay ``knowledge.*``.
    """
    key = str(attribute or "").strip()
    if not key.lower().startswith("knowledge.") or not isinstance(context, dict):
        return None
    topic = key.split(".", 1)[1].strip()
    if not topic:
        return None
    value = str(new_value if new_value is not None else "").strip()
    cards = load_cards(context)

    def _match(text: str) -> Optional[Dict[str, Any]]:
        needle = str(text or "").strip().lower()
        if len(needle) < 2:
            return None
        for card in cards:
            if needle == str(card.get("label") or "").strip().lower():
                return card
            for alias in card.get("aliases") or []:
                if needle == str(alias or "").strip().lower():
                    return card
            cat = str(card.get("catalog_id") or "").strip().lower()
            if cat and needle == cat:
                return card
        return None

    by_topic = _match(topic.replace("_", " "))
    by_value = _match(value)
    card = by_topic or by_value
    if not card:
        return None
    topic_l = topic.lower()
    if topic_l in PLAIN_KEYS or _ALIAS_KEY_RE.match(topic_l):
        card_key = topic_l
        card_value = value
    elif by_topic and not by_value:
        slug = _slug(value)
        if not slug or bare_mint_token(slug):
            return None
        card_key = f"{ALIAS_PREFIX}{slug[:40]}"
        card_value = value
    else:
        slug = _slug(topic)
        if not slug or bare_mint_token(slug):
            return None
        card_key = f"{ALIAS_PREFIX}{slug[:40]}"
        card_value = topic.replace("_", " ")
    if not is_story_object_attribute(card_key):
        return None
    return {
        "entity_id": int(card["id"]),
        "entity": str(card.get("label") or ""),
        "attribute": card_key,
        "new_value": card_value,
    }


def _close_holds(
    session_id: int,
    object_id: int,
    *,
    subject_id: Optional[int] = None,
    keep_subject: Optional[int] = None,
) -> None:
    """Supersede current ``holds`` rows so a release is not a live edge.

    The closing row points at itself. Rewind deletes that row and restores
    the previous holder. An open promise stays untouched: this only closes
    ``holds``.
    """
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        sql = """
            SELECT id, subject_id FROM relations
            WHERE session_id = ? AND predicate = ? AND object_id = ?
              AND superseded_by IS NULL
        """
        params: List[Any] = [int(session_id), HOLDS, int(object_id)]
        if subject_id is not None:
            sql += " AND subject_id = ?"
            params.append(int(subject_id))
        if keep_subject is not None:
            sql += " AND subject_id != ?"
            params.append(int(keep_subject))
        rows = conn.execute(sql, params).fetchall()
        from datetime import datetime

        now = int(datetime.now().timestamp())
        for row in rows:
            cur = conn.execute(
                """
                INSERT INTO relations (
                    subject_id, predicate, object_id, strength, valence,
                    visibility, source, session_id, created_at
                ) VALUES (?, ?, ?, 0, 'neutral', 'public', 'system', ?, ?)
                """,
                (int(row["subject_id"]), HOLDS, int(object_id), int(session_id), now),
            )
            closing = int(cur.lastrowid)
            conn.execute(
                "UPDATE relations SET superseded_by = ? WHERE id = ?",
                (closing, int(row["id"])),
            )
            conn.execute(
                "UPDATE relations SET superseded_by = ? WHERE id = ?",
                (closing, closing),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def sync_pocket_card(
    context: dict,
    *,
    holder: dict,
    catalog_id: str,
    label: str,
    held: bool,
    turn_number: int = 0,
) -> None:
    """Point the card's holds relation at the pocket change.

    Creates this session's card for a catalog or session id that does not
    have one yet. Does not invent an id from a phrase; the caller already
    resolved ``catalog_id``. A gain is the only current holder. A loss
    removes that holder's edge.
    """
    try:
        sid = _session_id(context)
        if not sid or not catalog_id:
            return
        eid = ensure_item_card(
            context,
            slug=catalog_id,
            label=label or catalog_id,
            catalog_id=catalog_id,
            turn_number=turn_number,
        )
        subject = _holder_entity(context, holder)
        if not eid or not subject:
            return
        if held:
            from engine.memory.attributes import set_relation

            set_relation(
                subject,
                HOLDS,
                eid,
                strength=1.0,
                valence="neutral",
                source="system",
                session_id=sid,
            )
            _close_holds(sid, eid, keep_subject=subject)
        else:
            _close_holds(sid, eid, subject_id=subject)
    except Exception as ex:
        logger.warning("story-object pocket sync skipped: %s", ex)


def _holders(session_id: int) -> Dict[int, str]:
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT r.object_id, s.name, r.strength
            FROM relations r
            JOIN entities s ON s.id = r.subject_id
            WHERE r.session_id = ? AND r.predicate = ? AND r.superseded_by IS NULL
            """,
            (int(session_id), HOLDS),
        ).fetchall()
    finally:
        conn.close()
    out: Dict[int, str] = {}
    for row in rows:
        try:
            strength = float(row["strength"] or 0)
        except (TypeError, ValueError):
            strength = 0.0
        if strength <= 0:
            continue
        out[int(row["object_id"])] = str(row["name"] or "")
    return out


def _fact_public(session_id: int, turn_number: Any, scene_names: Sequence[str]) -> bool:
    """A fact is visible when the turn that wrote it is scene-public.

    No turn row means the fact was written beside the pocket, not a whisper.
    """
    if turn_number is None:
        return True
    try:
        turn = int(turn_number)
    except (TypeError, ValueError):
        return True
    conn = _connect()
    try:
        row = conn.execute(
            """
            SELECT witnesses_json FROM events
            WHERE session_id = ? AND turn_number = ? AND type = 'turn'
            ORDER BY id DESC LIMIT 1
            """,
            (int(session_id), turn),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return True
    from engine.witness_utils import event_is_scene_public

    return event_is_scene_public(row["witnesses_json"], scene_names)


def _visible_material(
    entity_id: int,
    session_id: int,
    scene_names: Sequence[str],
    key: str = "material",
) -> tuple[str, Optional[int], str]:
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT value, turn_number, superseded_by
            FROM attributes
            WHERE entity_id = ? AND session_id = ? AND key = ?
            ORDER BY id DESC
            """,
            (int(entity_id), int(session_id), str(key)),
        ).fetchall()
    finally:
        conn.close()
    visible: List[Any] = []
    for row in rows:
        if _fact_public(session_id, row["turn_number"], scene_names):
            visible.append(row)
    if not visible:
        return "", None, ""
    current = str(visible[0]["value"] or "").strip()
    turn = visible[0]["turn_number"]
    previous = ""
    if len(visible) > 1:
        previous = str(visible[1]["value"] or "").strip()
    return current, turn, previous


def load_cards(context: dict) -> List[Dict[str, Any]]:
    sid = _session_id(context)
    if not sid:
        return []
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT DISTINCT e.id, e.type, e.name
            FROM entities e
            JOIN attributes a ON a.entity_id = e.id
            WHERE a.session_id = ? AND a.superseded_by IS NULL
              AND lower(e.type) IN ('item', 'concept')
              AND e.name LIKE ?
            """,
            (sid, f"s{sid}:%"),
        ).fetchall()
    finally:
        conn.close()
    holders = _holders(sid)
    cards: List[Dict[str, Any]] = []
    for row in rows:
        eid = int(row["id"])
        attrs = _current_attrs(eid, sid)
        label = str((attrs.get("label") or {}).get("value") or "").strip()
        if not label:
            continue
        aliases = [
            str(info.get("value") or "").strip()
            for key, info in attrs.items()
            if key.startswith(ALIAS_PREFIX) and str(info.get("value") or "").strip()
        ]
        turns = [
            int(info["turn_number"])
            for info in attrs.values()
            if info.get("turn_number") is not None
        ]
        cards.append({
            "id": eid,
            "type": str(row["type"] or ""),
            "label": label,
            "aliases": aliases,
            "catalog_id": str((attrs.get("catalog_id") or {}).get("value") or ""),
            "holder": holders.get(eid, ""),
            "latest_turn": max(turns) if turns else 0,
            "attrs": attrs,
        })
    return cards


def visible_material_for_item(context: Optional[dict], item_id: str = "", item_name: str = "") -> str:
    """Scene-visible material for a pocket row, when a card holds that prop."""
    if not isinstance(context, dict):
        return ""
    ident = str(item_id or "").strip().lower()
    name = str(item_name or "").strip().lower()
    if not ident and not name:
        return ""
    scene = [
        str(c.get("name") or "").strip()
        for c in (context.get("characters") or [])
        if isinstance(c, dict) and str(c.get("name") or "").strip()
    ]
    sid = _session_id(context)
    if not sid:
        return ""
    for card in load_cards(context):
        keys = {
            str(card.get("catalog_id") or "").strip().lower(),
            str(card.get("label") or "").strip().lower(),
        }
        keys.discard("")
        if ident not in keys and name not in keys:
            continue
        material, _, _ = _visible_material(int(card["id"]), sid, scene)
        return material
    return ""


def expand_query_with_aliases(query: str, context: Optional[dict]) -> str:
    """Append a card's label and visible material when the line uses its alias.

    Unmatched pronouns add nothing.
    """
    text = str(query or "").strip()
    if not text or not isinstance(context, dict):
        return text
    scene = [
        str(c.get("name") or "").strip()
        for c in (context.get("characters") or [])
        if isinstance(c, dict) and str(c.get("name") or "").strip()
    ]
    sid = _session_id(context)
    extras: List[str] = []
    for card in load_cards(context):
        phrases = [card["label"], *card["aliases"]]
        if not any(_phrase_in(text, phrase) for phrase in phrases):
            continue
        extras.append(card["label"])
        if sid:
            material, _, _ = _visible_material(card["id"], sid, scene)
            if material:
                extras.append(material)
    if not extras:
        return text
    return text + " " + " ".join(dict.fromkeys(extras))


def render_story_objects_block(
    context: dict,
    query: str = "",
    *,
    scene_names: Optional[Sequence[str]] = None,
    current_turn: Optional[int] = None,
) -> str:
    """Python-rendered card lines. A private correction stays off the block."""
    sid = _session_id(context)
    if not sid:
        return ""
    if scene_names is None:
        scene_names = [
            str(c.get("name") or "").strip()
            for c in (context.get("characters") or [])
            if isinstance(c, dict) and str(c.get("name") or "").strip()
        ]
    try:
        turn = int(current_turn if current_turn is not None else context.get("turn_count") or 0)
    except (TypeError, ValueError):
        turn = 0
    text = str(query or "")
    present = {str(n).strip().lower() for n in scene_names if str(n).strip()}
    ranked: List[tuple[int, Dict[str, Any]]] = []
    for card in load_cards(context):
        named = any(_phrase_in(text, phrase) for phrase in [card["label"], *card["aliases"]])
        recent = turn <= 0 or int(card["latest_turn"] or 0) >= max(1, turn - RECENT_TURNS)
        # A prop in the pocket of someone in the room, or an open promise, stays
        # in view even when nobody has touched it for a while.
        carried_here = str(card["holder"] or "").strip().lower() in present
        open_promise = str(card["type"] or "").lower() == "concept"
        if named:
            rank = 0
        elif recent:
            rank = 1
        elif carried_here:
            rank = 2
        elif open_promise:
            rank = 3
        else:
            continue
        ranked.append((rank, card))
    ranked.sort(key=lambda pair: (pair[0], -int(pair[1]["latest_turn"] or 0)))
    lines: List[str] = []
    for _rank, card in ranked:
        material, mat_turn, previous = _visible_material(card["id"], sid, scene_names)
        bits = [card["label"]]
        if material:
            when = f" since turn {int(mat_turn)}" if mat_turn else ""
            was = f" ({previous} before that)" if previous and previous != material else ""
            bits.append(f"{material}{when}{was}")
        details = sorted(k for k in card["attrs"] if k.startswith(DETAIL_PREFIX))
        for key in details[:MAX_DETAILS]:
            value, _turn, _previous = _visible_material(card["id"], sid, scene_names, key)
            if value:
                topic = key[len(DETAIL_PREFIX):].replace("_", " ")
                bits.append(f"{topic}: {value}")
        if card["holder"]:
            bits.append(f"carried by {card['holder']}")
        lines.append("- " + ", ".join(bits))
        if len(lines) >= MAX_CARDS:
            break
    if not lines:
        return ""
    body = "\n".join(lines)
    if len(body) > 800:
        body = body[:797].rstrip() + "..."
    return f"<story_objects>\n{body}\n</story_objects>\n"


def analyst_card_hint(context: Optional[dict]) -> str:
    if not isinstance(context, dict):
        return ""
    labels = [c["label"] for c in load_cards(context)]
    if not labels:
        return ""
    shown = ", ".join(labels[:MAX_CARDS])
    return (
        "\nSTORY OBJECTS: label, material, alias.<word> on the prop. "
        f"Not knowledge.*. Cards: {shown}.\n"
    )
