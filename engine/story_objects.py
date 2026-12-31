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
    from engine.inventory import ascii_slug

    return ascii_slug(token) or "item"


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


def _alias_content_words(phrase: str) -> List[str]:
    """Alias words that can wake the card. Articles drop; short tokens stay out."""
    return [
        word
        for word in re.findall(r"[^\W_]+", str(phrase or "").casefold())
        if word not in _ALIAS_ARTICLES and len(word) >= 3
    ]


def _alias_in(haystack: str, phrase: str) -> bool:
    """True when the line uses the alias, or every content word of that alias.

    ``the gift`` matches ``it's a gift``. A bare pronoun still matches nothing.
    """
    if _phrase_in(haystack, phrase):
        return True
    words = _alias_content_words(phrase)
    return bool(words) and all(_phrase_in(haystack, word) for word in words)


def _card_named_in(text: str, card: Dict[str, Any]) -> bool:
    if _phrase_in(text, str(card.get("label") or "")):
        return True
    return any(_alias_in(text, alias) for alias in (card.get("aliases") or []))


def _card_match_phrases(card: Dict[str, Any]) -> List[str]:
    phrases = [str(card.get("label") or "").strip()]
    phrases.extend(str(alias or "").strip() for alias in (card.get("aliases") or []))
    return [phrase for phrase in phrases if phrase]


def _identity_phrase(name: str) -> str:
    """Drop metal and cloth words so ``gold necklace`` still names the necklace."""
    words = [
        word
        for word in re.findall(r"[^\W_]+", str(name or "").casefold())
        if word not in _ALIAS_ARTICLES and word not in _MATERIAL_WORDS
    ]
    return " ".join(words)


def _unique_card_for_phrase(
    name: str,
    cards: List[Dict[str, Any]],
    *,
    identity: bool = True,
) -> Optional[Dict[str, Any]]:
    """``necklace`` names ``silver necklace`` when that is the only matching card."""
    needle = str(name or "").strip()
    if len(needle) < 3:
        return None
    hits = [
        card for card in cards
        if any(
            _phrase_in(phrase, needle) or _phrase_in(needle, phrase)
            for phrase in _card_match_phrases(card)
        )
    ]
    if len(hits) == 1:
        return hits[0]
    if hits or not identity:
        return None
    ident = _identity_phrase(needle)
    if ident and ident != needle.casefold():
        return _unique_card_for_phrase(ident, cards, identity=False)
    return None


def _named_card_ids(text: str, cards: List[Dict[str, Any]]) -> set:
    """Cards this line named, including a unique shorter phrase of one label."""
    named = {
        int(card["id"])
        for card in cards
        if _card_named_in(text, card)
    }
    unique = _unique_card_for_phrase(text, cards)
    if unique:
        named.add(int(unique["id"]))
    for word in _alias_content_words(text):
        unique = _unique_card_for_phrase(word, cards)
        if unique:
            named.add(int(unique["id"]))
    return named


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
    shown_label = str(label or slug or catalog_id).strip()
    if shown_label:
        found, flag = resolve_story_object_target(shown_label, context)
        filed = str(
            (_current_attrs(found, sid).get("catalog_id") or {}).get("value") or ""
        ) if found else ""
        # A letter opener is not the letter: a card already filed under another
        # item keeps that item.
        if found and flag == "" and not (catalog_id and filed and filed != str(catalog_id).strip()):
            if catalog_id and not filed:
                from engine.memory.attributes import set_attribute

                set_attribute(
                    found, "catalog_id", str(catalog_id).strip(), "text",
                    source="system", session_id=sid, turn_number=int(turn_number or 0),
                )
            return int(found)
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
    try:
        from engine.memory.mentions import backfill_phrase_mentions

        if shown:
            backfill_phrase_mentions(sid, shown, context=context)
        if catalog_id:
            backfill_phrase_mentions(sid, str(catalog_id), context=context)
    except Exception:
        pass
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
    if str(key).strip() in {"label", "catalog_id"} or str(key).startswith(ALIAS_PREFIX):
        try:
            from engine.memory.mentions import backfill_phrase_mentions

            backfill_phrase_mentions(sid, str(value or ""), context=context)
        except Exception:
            pass
    if str(key).strip() == "material":
        follow_label_to_material(
            context, int(entity_id), str(value or ""),
            turn_number=int(turn_number or 0), source=source,
        )
    return True


def _label_with_material(label: str, material: str) -> str:
    """``silver necklace`` becomes ``gold necklace`` when the metal changes."""
    shown = str(label or "").strip()
    metal = str(material or "").strip().lower()
    if not shown or metal not in _MATERIAL_WORDS:
        return shown
    changed = False

    def _swap(match: re.Match) -> str:
        nonlocal changed
        word = match.group(0)
        if word.casefold() not in _MATERIAL_WORDS or word.casefold() == metal:
            return word
        changed = True
        if word.isupper():
            return metal.upper()
        if word[:1].isupper():
            return metal[:1].upper() + metal[1:]
        return metal

    rewritten = re.sub(r"[^\W\d_]+", _swap, shown)
    return rewritten if changed else shown


def follow_label_to_material(
    context: dict,
    entity_id: int,
    material: str,
    *,
    turn_number: int = 0,
    source: str = "system",
) -> None:
    """Keep the display name with the metal, and keep the old name as an alias."""
    sid = _session_id(context)
    if not sid:
        return
    current = str((_current_attrs(int(entity_id), sid).get("label") or {}).get("value") or "").strip()
    nxt = _label_with_material(current, material)
    if not current or not nxt or nxt.casefold() == current.casefold():
        return
    alias_key = alias_attribute_key(current)
    if alias_key:
        set_card_fact(
            context, int(entity_id), alias_key, current,
            turn_number=turn_number, source=source,
        )
    set_card_fact(
        context, int(entity_id), "label", nxt,
        turn_number=turn_number, source=source,
    )


_MATERIAL_WORDS = frozenset({
    "gold", "silver", "brass", "iron", "bone", "wooden", "wood", "glass",
    "copper", "steel", "bronze", "leather", "cloth", "stone", "ivory",
})
# "a strip of cloth and": the word after the material is not always a thing.
_NOT_A_PROP = frozenset(
    "and but nor yet then than while when where was were are has had have that this these those there "
    "from with into onto over under for off out about against along around before after again still "
    "his her its their our your who which can could will would should may might must not all too very "
    "just only now here down away back".split()
)
_GIFT_ALIAS_RE = re.compile(r"(?i)\bgift(?:s|ed|ing)?\b")
_METALS = "|".join(sorted(_MATERIAL_WORDS, key=len, reverse=True))
_MATERIAL_PROP_RE = re.compile(
    r"(?i)\b(" + _METALS + r")\s+([^\W\d_]{3,})\b"
)
_NOT_THIS_METAL_RE = re.compile(
    r"(?i)\b(?:not|never|no\s+longer|rather\s+than|instead\s+of|\w+n['\u2019]t)\s+(?:\w+\s+){0,3}?"
    r"(?:" + _METALS + r")\b(?:\s+(?:or|nor)\s+(?:" + _METALS + r")\b)*"
)
_MATERIAL_CORRECTION_RE = re.compile(
    r"(?i)\b(?:turn(?:s|ed)?\s+out|actually|isn['\u2019]?t|is\s+not)\b"
)


def material_from_colour(value: Any) -> str:
    """``gold`` from a colour fact that is naming the prop's metal."""
    words = re.findall(r"[a-z0-9]+", str(value or "").strip().lower())
    if words and words[0] in _MATERIAL_WORDS:
        return words[0]
    return ""


def _turn_blob(context: dict) -> str:
    pending = context.get("_pending_turn") if isinstance(context.get("_pending_turn"), dict) else {}
    return " ".join(
        str(part or "")
        for part in (
            context.get("_turn_user_input"),
            context.get("_turn_narration"),
            pending.get("user_input"),
            pending.get("narration"),
        )
    )


def _material_prop_labels(text: str) -> List[tuple[str, str]]:
    """``silver necklace`` in the player line is a named prop, not a colour."""
    found: List[tuple[str, str]] = []
    seen = set()
    for match in _MATERIAL_PROP_RE.finditer(str(text or "")):
        material = match.group(1).lower()
        noun = match.group(2).lower()
        if noun in _NOT_A_PROP or noun in _MATERIAL_WORDS or noun in _ALIAS_ARTICLES or bare_mint_token(noun):
            continue
        label = f"{material} {noun}"
        if label in seen or bare_mint_token(label):
            continue
        seen.add(label)
        found.append((label, material))
    return found


def bind_beat_props(context: dict, *, turn_number: int = 0) -> bool:
    """Bind a player-named metal prop, and a later metal correction, onto one card.

    The narrator ledger can close as ``none`` on the beat that first shows the
    prop. Python still records the card from the player line. A later
    ``gold necklace`` reuses ``silver necklace`` because the metal is material.
    """
    if not isinstance(context, dict) or not _session_id(context):
        return False
    user = str(context.get("_turn_user_input") or "")
    narration = str(context.get("_turn_narration") or "")
    wrote = False
    sid = _session_id(context)
    # The ledger already said what these are made of this turn. It read the
    # whole beat, so this word match does not overrule it.
    settled = {
        int(card["id"])
        for card in load_cards(context)
        if turn_number
        and (card["attrs"].get("material") or {}).get("turn_number") == int(turn_number)
    }
    for label, material in _material_prop_labels(_NOT_THIS_METAL_RE.sub(" ", user)):
        if not _phrase_in(narration, label):
            continue
        eid = ensure_item_card(
            context, slug=label, label=label, turn_number=turn_number,
        )
        if not eid or int(eid) in settled:
            continue
        current = str((_current_attrs(int(eid), sid).get("material") or {}).get("value") or "")
        if current.casefold() != material and set_card_fact(
            context, int(eid), "material", material,
            turn_number=turn_number, source="system",
        ):
            wrote = True
    materials = [
        word
        for word in re.findall(r"[^\W\d_]+", _NOT_THIS_METAL_RE.sub(" ", user).casefold())
        if word in _MATERIAL_WORDS
    ]
    if not materials or not _MATERIAL_CORRECTION_RE.search(user):
        return wrote
    cards = load_cards(context)
    named = _named_card_ids(f"{user}\n{narration}", cards)
    if len(named) != 1:
        return wrote
    eid = next(iter(named))
    if int(eid) in settled:
        return wrote
    current = str((_current_attrs(int(eid), sid).get("material") or {}).get("value") or "")
    # The metal it already has is the one being corrected, not the correction.
    changed = {word for word in materials if word != current.casefold()}
    if len(changed) != 1:
        return wrote
    if set_card_fact(
        context, int(eid), "material", changed.pop(),
        turn_number=turn_number, source="system",
    ):
        wrote = True
    return wrote


def _bind_gift_alias(context: dict, entity_id: int, *, turn_number: int = 0) -> None:
    """A gift handover names the card that just changed hands ``the gift``."""
    if not _GIFT_ALIAS_RE.search(_turn_blob(context)):
        return
    sid = _session_id(context)
    if not sid:
        return
    current = _current_attrs(int(entity_id), sid)
    if str((current.get("alias.gift") or {}).get("value") or "").strip():
        return
    set_card_fact(
        context, int(entity_id), "alias.gift", "the gift",
        turn_number=turn_number, source="system",
    )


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
    if row:
        return int(row["id"]), ""
    unique = _unique_card_for_phrase(name, load_cards(context))
    if unique:
        return int(unique["id"]), ""
    return None, "entity_not_in_session"


def catalog_id_for_name(context: Optional[dict], name: str) -> str:
    """The catalog id behind a card's current name, or one of its aliases."""
    if not isinstance(context, dict):
        return ""
    from engine.inventory import item_key

    def _key(text: str) -> str:
        return item_key(re.sub(r"(?i)^(?:the|an?)\s+", "", str(text or "").strip()))

    needle = _key(name)
    if not needle:
        return ""
    found = {
        card["catalog_id"]
        for card in load_cards(context)
        if card["catalog_id"] and needle in {_key(phrase) for phrase in _card_match_phrases(card)}
    }
    return found.pop() if len(found) == 1 else ""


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
_ALIAS_ARTICLES = frozenset({"a", "an", "the"})
MAX_ALIAS_WORDS = 5


def bare_mint_token(token: str) -> bool:
    """Words that are not an object. They must not become a card or a pocket row."""
    raw = str(token or "").strip().lower().replace("_", " ").replace("-", " ")
    raw = " ".join(raw.split())
    return raw in _BARE_MINT


def alias_attribute_key(phrase: str) -> str:
    """``the gift`` -> ``alias.gift``. Empty when the phrase is not a usable alias."""
    from engine.inventory import ascii_slug

    words = [w for w in str(phrase or "").strip().lower().split() if w not in _ALIAS_ARTICLES]
    if len(words) > MAX_ALIAS_WORDS or re.search(r"[;:!?]|[.,]\s", str(phrase or "").strip()):
        return ""  # a sentence about the thing, not a name for it
    slug = ascii_slug(" ".join(words), limit=40)
    key = f"{ALIAS_PREFIX}{slug}" if slug else ""
    if not key or not _ALIAS_KEY_RE.match(key) or bare_mint_token(slug.replace("-", " ")):
        return ""
    return key


def retarget_knowledge_to_card(
    attribute: str,
    new_value: Any,
    context: Optional[dict],
) -> Optional[Dict[str, Any]]:
    """Move a knowledge claim that names a card onto that card.

    Object identity does not stay on the character. Facts that do not name a
    card in this session stay ``knowledge.*``. The whole topic or value has to be
    the card's name: a map maker is not the map.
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
    turn_number: Optional[int] = None,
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
                    visibility, source, session_id, created_at, source_turn
                ) VALUES (?, ?, ?, 0, 'neutral', 'public', 'system', ?, ?, ?)
                """,
                (int(row["subject_id"]), HOLDS, int(object_id), int(session_id), now, turn_number),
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
        # Dated, so a rewind or a new take knows which hand-overs to undo.
        turn = int(turn_number or 0) or None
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
                source_turn=turn,
            )
            _close_holds(sid, eid, keep_subject=subject, turn_number=turn)
            _bind_gift_alias(context, eid, turn_number=turn_number)
        else:
            _close_holds(sid, eid, subject_id=subject, turn_number=turn)
    except Exception as ex:
        logger.warning("story-object pocket sync skipped: %s", ex)


def _names_a_person_or_place(context: dict, name: str) -> bool:
    from engine.context import get_active_character
    from engine.memory.identity import get_entity_id_by_name

    if get_active_character(context, name):
        return True
    eid = get_entity_id_by_name(name, world_id=_world_id(context)) if name else None
    return bool(eid) and _entity_type(int(eid)) not in CARD_TYPES


def restore_turn_cards(context: dict, ops: Sequence[dict], *, turn_number: int = 0) -> None:
    """Rebuild the cards a turn wrote, from its applied ops and its text.

    Applying an op writes the card as a side effect, so replaying stored ops into
    SQLite leaves the pocket right and the card missing. The pocket in ``context``
    already reflects the turn; it decides who holds what.
    """
    from engine.context import get_active_character
    from engine.inventory import item_qty
    from engine.session_items import effective_items_catalog

    catalog = effective_items_catalog(context)
    for op in ops:
        if not isinstance(op, dict) or op.get("type") != "attribute":
            continue
        key = str(op.get("attribute") or op.get("key") or "").strip()
        entity = str(op.get("entity") or "").strip()
        item_id = str(op.get("item_id") or "").strip()
        if key.lower().startswith("inventory.") and item_id and entity:
            holder = get_active_character(context, entity)
            row = catalog.get(item_id) if isinstance(catalog, dict) else None
            sync_pocket_card(
                context,
                holder=holder or {"name": entity},
                catalog_id=item_id,
                label=str((row or {}).get("name") or item_id),
                held=bool(item_qty(holder, item_id) if holder else op.get("new_value")),
                turn_number=turn_number,
            )
        elif is_story_object_attribute(key):
            if _names_a_person_or_place(context, entity):
                continue  # A nickname. It is already on file with the person.
            label = str(op.get("_ensure_card_label") or entity).strip()
            card = ensure_item_card(context, slug=label, label=label, turn_number=turn_number) if label else None
            if card:
                set_card_fact(context, card, key, op.get("new_value"), turn_number=turn_number)
    from engine.memory.entity_aliases import bind_beat_entity_aliases

    bind_beat_props(context, turn_number=turn_number)
    bind_beat_entity_aliases(context, turn_number=turn_number)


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
    from engine.memory.schema import one_read_connection

    with one_read_connection():
        return _load_cards(context)


def _load_cards(context: dict) -> List[Dict[str, Any]]:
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
    """Append a card's label, catalog name, aliases, and visible material.

    A stored alias matches its exact phrase or every content word, so
    ``it's a gift`` wakes ``the gift``. A shorter phrase such as
    ``necklace`` wakes ``silver necklace`` when that is the only match.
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
    cards = load_cards(context)
    named_ids = _named_card_ids(text, cards)
    for card in cards:
        if int(card["id"]) not in named_ids:
            continue
        label = card["label"]
        if sid:
            visible_label, _, _ = _visible_material(card["id"], sid, scene, "label")
            if visible_label:
                label = visible_label
        extras.append(label)
        catalog = str(card.get("catalog_id") or "").strip()
        if catalog:
            extras.append(catalog.replace("_", " "))
            extras.append(catalog)
        for alias in card.get("aliases") or []:
            alias_text = str(alias or "").strip()
            if alias_text:
                extras.append(alias_text)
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
    cards = load_cards(context)
    named_ids = _named_card_ids(text, cards)
    ranked: List[tuple[int, Dict[str, Any]]] = []
    for card in cards:
        named = int(card["id"]) in named_ids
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
    from engine.story_people import is_person, people_block, person_line

    lines: List[str] = []
    people: List[str] = []
    for _rank, card in ranked:
        if is_person(card):
            line = person_line(card, present, lambda key, eid=card["id"]: _visible_material(eid, sid, scene_names, key)[0])
            if line:
                people.append(line)
            continue
        if len(lines) >= MAX_CARDS:
            continue
        material, mat_turn, previous = _visible_material(card["id"], sid, scene_names)
        label, _, _ = _visible_material(card["id"], sid, scene_names, "label")
        bits = [label or card["label"]]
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
    about_people = people_block(people)
    if not lines:
        return about_people
    body = "\n".join(lines)
    if len(body) > 800:
        body = body[:797].rstrip() + "..."
    return f"<story_objects>\n{body}\n</story_objects>\n{about_people}"


def analyst_card_hint(context: Optional[dict]) -> str:
    if not isinstance(context, dict):
        return ""
    labels = [c["label"] for c in load_cards(context)]
    if not labels:
        return ""
    shown = ", ".join(labels[:MAX_CARDS])
    return (
        "\nSTORY OBJECTS: label, material, alias.<word> on the prop. "
        "A gift handover writes alias.gift. A metal colour is material. "
        f"Not knowledge.*. Cards: {shown}.\n"
    )
