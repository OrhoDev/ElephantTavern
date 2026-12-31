"""Per op-type validate handlers for the analyst commit phase."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Set

from engine.analyst.attributes import (
    inventory_precondition_conflict,
    is_allowed_analyst_attribute,
    is_location_value_sane,
    prepare_mood_attribute_extraction,
    snap_inventory_key,
)
from engine.analyst.extract import get_confidence_tier, names_overlap, resolve_entity
from engine.analyst.op_dispatch import (
    DEFAULT_OP_TYPE,
    OP_ATTRIBUTE,
    OP_COMBAT_STATE,
    OP_COMPLETE_AGENDA,
    OP_DESPAWN_ENTITY,
    OP_ITINERARY,
    OP_LORE_INVALIDATE,
    OP_MILESTONE,
    OP_RELATION,
    OP_SECRET_DISCOVER,
    OP_SECRET_INVENT,
    OP_SPAWN_ENTITY,
    OP_STORYLINE,
    OP_TIME_SKIP,
    OP_VITALS_DELTA,
    OpRegistry,
)
from engine.analyst.time_skip import (
    _explicit_time_skip_already_applied,
    time_skip_op_matches_applied,
)
from engine.analyst.validate import (
    _attribute_is_restated,
    _firewall_blocks,
    _firewall_blocks_extra_character,
    _location_extract_is_interior,
    _location_extract_ungrounded,
    knowledge_claims_absent_person_at_scene,
    _relation_is_restated,
    _spawn_is_scheduled,
    milestone_is_trivial_scene_beat,
)
from engine.memory_store import get_entity_id_by_name

VALIDATE_REGISTRY = OpRegistry[Callable[["ValidateCtx"], None]](name="validate")


@dataclass
class ValidateCtx:
    ext: Dict[str, Any]
    idx: int
    results: List[Dict[str, Any]]
    context: Dict[str, Any]
    persist_changes: bool
    dm_firewall: Any
    world_id: str
    agenda_allowlist: Set[Any]
    char_entities: Dict[int, str]
    session_id: Optional[int]
    turn_number: Optional[int]
    turn_witnesses: Optional[List[str]]
    validation_status_for: Callable[[int, Dict[str, Any]], str]
    message: str
    target_entities: Dict[int, str]
    db_state: Dict[str, Any]
    place_names: Set[str]
    resolve_offcast_arrival_location: Callable[..., Optional[int]]


def _confidence(ctx: ValidateCtx) -> float:
    return float(ctx.ext.get("confidence", 1.0))


def _sandbox_if_needed(ctx: ValidateCtx) -> None:
    if not ctx.persist_changes:
        ctx.ext["flag"] = "sandbox_only"


@VALIDATE_REGISTRY.register(OP_COMBAT_STATE)
def _validate_combat_state(ctx: ValidateCtx) -> None:
    ext = ctx.ext
    if _confidence(ctx) < 0.60:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_SPAWN_ENTITY)
def _validate_spawn_entity(ctx: ValidateCtx) -> None:
    from engine.presence import is_entity_in_active_scene, resolve_world_entity_key

    ext = ctx.ext
    entity_ref = str(ext.get("entity_id") or "").strip()
    if not entity_ref:
        return
    if _confidence(ctx) < 0.65:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    world_key = resolve_world_entity_key(entity_ref, ctx.context)
    if not world_key:
        ext["committed"] = False
        ext["flag"] = "entity_not_in_world"
        ctx.results.append(ext)
        return
    sm_char = ctx.context.get("state_manager")
    display = entity_ref
    if sm_char is not None:
        data = sm_char.get_character(world_key)
        if isinstance(data, dict):
            display = str(data.get("name") or world_key)
    if ctx.dm_firewall is not None and _firewall_blocks(display, ctx.dm_firewall):
        ext["committed"] = False
        ext["flag"] = "firewalled"
        ctx.results.append(ext)
        return
    if is_entity_in_active_scene(world_key, ctx.context):
        ext["committed"] = False
        ext["flag"] = "already_in_scene"
        ctx.results.append(ext)
        return
    if not _spawn_is_scheduled(world_key, display, ctx.context):
        ext["committed"] = False
        ext["flag"] = "spawn_not_scheduled"
        ctx.results.append(ext)
        return
    ext["entity_id"] = world_key
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_DESPAWN_ENTITY)
def _validate_despawn_entity(ctx: ValidateCtx) -> None:
    from engine.context import get_active_character, is_session_player
    from engine.presence import resolve_world_entity_key

    ext = ctx.ext
    entity_ref = str(ext.get("entity_id") or "").strip()
    if not entity_ref:
        return
    if _confidence(ctx) < 0.65:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    world_key = resolve_world_entity_key(entity_ref, ctx.context)
    target_char = None
    if world_key:
        sm_char = ctx.context.get("state_manager")
        if sm_char is not None:
            data = sm_char.get_character(world_key)
            if isinstance(data, dict):
                target_char = get_active_character(
                    ctx.context, str(data.get("name") or world_key)
                )
    if target_char is None:
        target_char = get_active_character(ctx.context, entity_ref)
    if target_char is None:
        ext["committed"] = False
        ext["flag"] = "not_in_scene"
        ctx.results.append(ext)
        return
    if is_session_player(target_char, ctx.context):
        ext["committed"] = False
        ext["flag"] = "protected_player"
        ctx.results.append(ext)
        return
    if ext.pop("_not_shown", False):
        ext["committed"] = False
        ext["flag"] = "not_in_narration"
        ctx.results.append(ext)
        return
    display = str(target_char.get("name") or entity_ref)
    if ctx.dm_firewall is not None and _firewall_blocks(display, ctx.dm_firewall):
        ext["committed"] = False
        ext["flag"] = "firewalled"
        ctx.results.append(ext)
        return
    ext["entity_id"] = world_key or entity_ref
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_MILESTONE)
def _validate_milestone(ctx: ValidateCtx) -> None:
    ext = ctx.ext
    content = ext.get("content")
    if not content:
        return
    if milestone_is_trivial_scene_beat(str(content)):
        ext["committed"] = False
        ext["flag"] = "milestone_scene_chatter"
        ctx.results.append(ext)
        return
    if _confidence(ctx) < 0.72:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_ITINERARY)
def _validate_itinerary(ctx: ValidateCtx) -> None:
    from engine.session_itinerary import validate_itinerary_change

    ext = ctx.ext
    if _confidence(ctx) < 0.65:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    err = validate_itinerary_change(ext)
    if err:
        ext["committed"] = False
        ext["flag"] = err
        ctx.results.append(ext)
        return
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_COMPLETE_AGENDA)
def _validate_complete_agenda(ctx: ValidateCtx) -> None:
    ext = ctx.ext
    entity_name = str(ext.get("entity") or "").strip()
    agenda_key = str(ext.get("agenda_key") or "").strip().lower()
    if not entity_name or not agenda_key:
        return
    if _confidence(ctx) < 0.65:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    if (entity_name.lower(), agenda_key) not in ctx.agenda_allowlist:
        ext["committed"] = False
        ext["flag"] = "unknown_agenda_key"
        ctx.results.append(ext)
        return
    eid = get_entity_id_by_name(entity_name, world_id=ctx.world_id)
    if not eid:
        ext["committed"] = False
        ext["flag"] = "entity_not_found"
        ctx.results.append(ext)
        return
    ext["_entity_id"] = eid
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_STORYLINE)
def _validate_storyline(ctx: ValidateCtx) -> None:
    from engine.storylines.scene import refusal
    from engine.storylines.telling import list_for_player

    ext = ctx.ext
    flag = "uncertain" if _confidence(ctx) < 0.65 else refusal(ctx.context, ext)
    ext["committed"] = not flag
    if flag:
        ext["flag"] = flag
    else:
        ext["label"] = next((row["title"] for row in list_for_player(ctx.context)["storylines"] if row["id"] == ext.get("storyline")), "")
        _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_SECRET_DISCOVER)
def _validate_secret_discover(ctx: ValidateCtx) -> None:
    from engine.analyst.epistemic_context import authored_secret_id_map

    ext = ctx.ext
    entity_name = str(ext.get("entity") or "").strip()
    raw_sid = str(ext.get("secret_id") or "").strip()
    id_map = authored_secret_id_map(ctx.context)
    canon_sid = id_map.get(raw_sid.lower()) if raw_sid else None
    if not entity_name or not canon_sid:
        ext["committed"] = False
        ext["flag"] = "unknown_secret_id"
        ctx.results.append(ext)
        return
    if _confidence(ctx) < 0.65:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    eid = resolve_entity(entity_name, ctx.char_entities)
    if not eid:
        ext["committed"] = False
        ext["flag"] = "entity_not_found"
        ctx.results.append(ext)
        return
    from engine.secrets import secret_was_shown

    if not secret_was_shown(
        ctx.context, canon_sid, ctx.message, ctx.context.get("_turn_user_input"), ctx.context.get("_turn_narration")
    ):
        # A guess: nobody in this scene could have said it, the narrator was never given it.
        ext["committed"] = False
        ext["flag"] = "secret_not_shown"
        ctx.results.append(ext)
        return
    ext["secret_id"] = canon_sid
    ext["_entity_id"] = eid
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_SECRET_INVENT)
def _validate_secret_invent(ctx: ValidateCtx) -> None:
    import copy

    from engine.secrets import (
        SECRET_DISCOVERIES_KEY,
        SESSION_SECRETS_KEY,
        scrub_invented_secret_extraction,
        store_invented_secret,
    )

    ext = ctx.ext
    try:
        if _confidence(ctx) < 0.65:
            ext["committed"] = False
            ext["flag"] = "uncertain"
            return
        # Same gates as the store, on a private copy. The pipeline context
        # stays unchanged until the apply handler writes it.
        probe = dict(ctx.context)
        discoveries = probe.get(SECRET_DISCOVERIES_KEY)
        if isinstance(discoveries, dict):
            probe[SECRET_DISCOVERIES_KEY] = copy.deepcopy(discoveries)
        session_rows = probe.get(SESSION_SECRETS_KEY)
        if isinstance(session_rows, list):
            probe[SESSION_SECRETS_KEY] = copy.deepcopy(session_rows)
        result = store_invented_secret(
            probe,
            body=ext.get("body"),
            about=ext.get("about"),
            audiences=ext.get("audiences"),
        )
        if not result.get("ok"):
            ext["committed"] = False
            ext["flag"] = str(result.get("flag") or "rejected")
            return
        ext["secret_id"] = str(result.get("id") or "")
        ext["committed"] = True
        _sandbox_if_needed(ctx)
    finally:
        if not ext.get("committed"):
            scrub_invented_secret_extraction(ext)
        ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_LORE_INVALIDATE)
def _validate_lore_invalidate(ctx: ValidateCtx) -> None:
    from engine.analyst.epistemic_context import nce_enabled_entry_id_set
    from engine.nce.session_overrides import resolve_lore_mentions

    ext = ctx.ext
    enabled_ids = nce_enabled_entry_id_set(ctx.context)
    if not enabled_ids:
        ext["committed"] = False
        ext["flag"] = "no_nce_catalog"
        ctx.results.append(ext)
        return
    if _confidence(ctx) < 0.65:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    mentions = ext.get("mentions") or []
    entry_ids = [str(x).strip() for x in (ext.get("entry_ids") or []) if str(x).strip()]
    sm = ctx.context.get("state_manager")
    nce = getattr(sm, "nce", None) if sm is not None else None
    if entry_ids:
        unknown = [eid for eid in entry_ids if eid not in enabled_ids]
        if unknown:
            ext["committed"] = False
            ext["flag"] = "unknown_lore_id"
            ext["unknown_entry_ids"] = unknown
            ctx.results.append(ext)
            return
    elif nce is not None:
        entry_ids = resolve_lore_mentions(
            nce,
            mentions,
            strict=True,
            max_per_mention=2,
        )
        entry_ids = [eid for eid in entry_ids if eid in enabled_ids]
    if not entry_ids:
        ext["committed"] = False
        ext["flag"] = "no_matching_lore"
        ctx.results.append(ext)
        return
    ext["entry_ids"] = list(entry_ids)
    ext["muted_entry_ids"] = list(entry_ids)
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


_BOND_PRONOUNS = frozenset({
    "her", "him", "them", "you", "me", "us", "it",
    "someone", "somebody", "myself", "herself", "himself",
})
_BOND_PARTY_RES = {
    "fear": re.compile(
        r"(?i)\b(?:afraid\s+of|fear(?:s|ed|ing)?)\s+((?:the\s+)?[A-Za-z][\w'’-]+)"
    ),
    "owe": re.compile(
        r"(?i)\b(?:owe(?:s|d|ing)?|debts?\s+to)\s+((?:the\s+)?[A-Za-z][\w'’-]+)"
    ),
    "trust": re.compile(r"(?i)\btrust(?:s|ed|ing)?\s+((?:the\s+)?[A-Za-z][\w'’-]+)"),
}


def _relation_predicate_stem(predicate: str) -> str:
    """``trusts`` → trust, ``wary_of`` → wary, ``owes`` → owe."""
    word = str(predicate or "").strip().lower().replace("-", " ").replace("_", " ")
    token = word.split()[0] if word.split() else ""
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _party_named_in_sentence(name: str, sentence: str) -> bool:
    folded = re.sub(r"\s+", " ", str(sentence or "").casefold())
    raw = str(name or "").strip()
    if not raw or not folded:
        return False
    if re.search(rf"(?<![a-z0-9]){re.escape(raw.casefold())}(?![a-z0-9])", folded):
        return True
    for part in raw.split():
        token = part.casefold()
        if len(token) < 3:
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", folded):
            return True
    return False


# likes → like, then like/likes/liked. Not a prefix: likely, Owen, trustee.
_PREDICATE_INFLECTION = r"(?:ing|ed|es|s|d)?"


def _relation_established_in_message(ext: Dict[str, Any], message: str) -> bool:
    """True when one sentence names both people and the predicate as a whole word.

    A single-word predicate may inflect (``likes`` / ``liked``). A compound
    predicate must appear as its own phrase. The first token alone is not
    enough: ``kesh_market_behavior`` is not earned just because someone said
    ``Kesh``.
    """
    predicate = str(ext.get("predicate") or "").strip()
    phrase = re.sub(r"[\s_\-]+", " ", predicate.casefold()).strip()
    subject = str(ext.get("subject") or "").strip()
    other = str(ext.get("object") or "").strip()
    if not phrase or not subject or not other:
        return False
    parts = phrase.split()
    if len(parts) == 1:
        stem = _relation_predicate_stem(predicate)
        if not stem:
            return False
        pred_re = re.compile(
            rf"(?i)(?<![a-z0-9]){re.escape(stem)}{_PREDICATE_INFLECTION}(?![a-z0-9])"
        )
    else:
        pred_re = re.compile(
            rf"(?i)(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])"
        )
    for sentence in re.findall(r"[^.!?]+(?:[.!?]+|$)", str(message or "")):
        if not sentence.strip() or not pred_re.search(sentence):
            continue
        if _party_named_in_sentence(subject, sentence) and _party_named_in_sentence(other, sentence):
            return True
    return False


def _inventory_named_in_text(attribute: str, message: str) -> bool:
    """True when the turn text names this inventory id on a word boundary.

    ``inventory.lantern`` needs ``lantern``. A multi-word id needs its longest
    token (``inventory.red_wool_scarf`` needs ``scarf``) or the whole phrase.
    """
    key = str(attribute or "").strip().lower()
    if not key.startswith("inventory."):
        return True
    # A minted id is ``session-rusted-key``. Nobody says ``session``.
    token = re.sub(r"^session[\s_\-]+", "", key.split(".", 1)[1].strip())
    text = re.sub(r"\s+", " ", str(message or "").casefold())
    text = f"{text} {text.replace(chr(39), '').replace(chr(0x2019), '')}"
    if not token or not text.strip():
        return False
    phrase = re.sub(r"[\s_\-]+", " ", token).strip()
    if phrase and re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text):
        return True
    if re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", text):
        return True
    parts = [part for part in re.split(r"[\s_\-]+", token) if part]
    if not parts:
        return False
    longest = max(len(part) for part in parts)
    if longest < 3:
        return False
    return any(
        re.search(rf"(?<![a-z0-9]){re.escape(part)}(?![a-z0-9])", text)
        for part in parts
        if len(part) == longest
    )


def _pocket_agrees(context: Any, holder: str, attribute: str, new_value: Any) -> bool:
    """False when the live pocket differs, so a stale saved row blocks nothing."""
    if not attribute.lower().startswith("inventory.") or not isinstance(context, dict):
        return True
    from engine.context import get_active_character
    from engine.ese.attributes import _possession_target_qty
    from engine.inventory import pocket_row

    char = get_active_character(context, holder) if context.get("characters") else None
    if not isinstance((char or {}).get("state"), dict) or "inventory" not in char["state"]:
        return True
    row = pocket_row(char, attribute.split(".", 1)[1])
    have = int(row.get("qty", 1) or 0) if row else 0
    return _possession_target_qty(new_value, have) == have


def _new_item_was_received(ctx: ValidateCtx, attribute: str, holder: str, new_value: Any) -> bool:
    """A thing not yet on file reaches a pocket only when the turn shows it
    changing hands, and for the player character, changing hands to them.

    Mentioning a towel someone else picked up does not give it to anyone.
    """
    from engine.ese.attributes import _possession_target_qty
    from engine.narration_panels.ledger_coverage import changes_hands
    from engine.secrets import session_player_character
    from engine.session_items import inventory_emergent_enabled
    from engine.story_objects import bare_mint_token

    context = ctx.context if isinstance(ctx.context, dict) else {}
    token = attribute.split(".", 1)[1].strip()
    if (
        _possession_target_qty(new_value, 0) <= 0
        or bare_mint_token(token)
        or not inventory_emergent_enabled(context)
        or attribute in ((ctx.db_state or {}).get(holder) or {})
    ):
        return True
    user = str(context.get("_turn_user_input") or "")
    narration = str(context.get("_turn_narration") or "")
    if not (user or narration):
        narration = str(ctx.message or "")
    player = str((session_player_character(context) or {}).get("name") or "").strip()
    is_player = bool(player) and _same_party(holder, player)
    # The ledger line already names who receives it. Analyst extracts still
    # have to show the hand-over reaching the player.
    involve = player if is_player and not ctx.ext.get("_ledger_asserted") else ""
    return changes_hands(
        re.sub(r"[_\-]+", " ", token), user, narration, player=involve
    )


def _bond_stem(predicate: str) -> str:
    word = str(predicate or "").strip().lower()
    if word == "afraid" or word.startswith("fear"):
        return "fear"
    if word.startswith("trust"):
        return "trust"
    if word.startswith("owe") or word.startswith("debt") or word == "indebted":
        return "owe"
    return ""


def _same_party(left: str, right: str) -> bool:
    a = str(left or "").strip().lower()
    b = str(right or "").strip().lower()
    return bool(a and b) and (a == b or names_overlap(a, b))


_PLAYER_CLAUSE_RE = re.compile(r"\b(?:I(?:['’](?:m|ve|d))?|my)((?:\s+[a-z]+){0,2})\s*$", re.IGNORECASE)
_NOT_THE_PLAYERS_BOND = frozenset({
    "not", "never", "no", "longer", "hardly", "barely", "cannot", "if",
    "he", "she", "they", "we", "you", "it", "who", "that",
})


def _player_says_it(before: str) -> bool:
    """The words up to the verb are ``I``, ``I still``, ``my old``: not a denial, not somebody else."""
    clause = _PLAYER_CLAUSE_RE.search(before)
    return bool(clause) and not (set(clause.group(1).lower().split()) & _NOT_THE_PLAYERS_BOND)


def outsider_bond_notes(user_text: str, roster_names: List[str]) -> List[tuple]:
    """Bonds the player stated toward someone who is not on the roster.

    One note per stem. Pronouns and roster names are not notes.
    """
    notes: List[tuple] = []
    seen: set = set()
    roster = [str(name or "").strip() for name in roster_names or [] if str(name or "").strip()]
    for stem, pattern in _BOND_PARTY_RES.items():
        if stem in seen:
            continue
        text = str(user_text or "")
        for match in pattern.finditer(text):
            name = str(match.group(1) or "").strip()
            token = name.lower()
            if not _player_says_it(text[:match.start()]):
                continue
            # ``trust that you slept`` names nobody.
            if not name[:1].isupper() and not token.startswith("the "):
                continue
            if not name or token in _BOND_PRONOUNS or token.removeprefix("the ").strip() in _BOND_PRONOUNS:
                continue
            if any(_same_party(name, roster_name) for roster_name in roster):
                continue
            notes.append((stem, name))
            seen.add(stem)
            break
    return notes


def _player_named_someone_else(ctx: ValidateCtx, stem: str, object_name: str) -> bool:
    """True when the beat names a party who is not this relation's object."""
    pattern = _BOND_PARTY_RES.get(stem)
    if pattern is None:
        return False
    user = ""
    if isinstance(ctx.context, dict):
        user = str(ctx.context.get("_turn_user_input") or "")
    text = f"{user}\n{ctx.message or ''}"
    for match in pattern.finditer(text):
        name = str(match.group(1) or "").strip()
        if not name or name.lower() in _BOND_PRONOUNS:
            continue
        # ``trusts your word`` and ``fear in her eyes`` name nobody.
        if not name.lower().startswith("the ") and not name[:1].isupper():
            continue
        if _same_party(name, object_name):
            continue
        return True
    return False


def _store_outsider_bond(ctx: ValidateCtx, subject_name: str, stem: str, object_name: str) -> None:
    """A trust, fear, or debt toward someone off the roster is a note on the subject."""
    ext = ctx.ext
    ext["type"] = OP_ATTRIBUTE
    ext["entity"] = subject_name
    ext["attribute"] = f"knowledge.{stem}"
    ext["new_value"] = str(object_name or "").strip()
    ext["confidence"] = 1.0
    _validate_attribute(ctx)


def _existing_ties(ctx: ValidateCtx, subject_name: str, object_name: str) -> list:
    from engine.memory_store import get_active_relations
    from engine.relation_steps import roster_cards, ties_for_pair

    try:
        live = get_active_relations(
            ctx.session_id,
            ctx.context if isinstance(ctx.context, dict) else None,
        )
    except Exception:
        live = []
    return ties_for_pair(
        live or [],
        roster_cards(ctx.context if isinstance(ctx.context, dict) else None),
        subject_name,
        object_name,
    )


def _roster_entity_id(ctx: ValidateCtx, name: str) -> Optional[int]:
    """A roster character who is off stage can still carry a changed tie."""
    from engine.memory_store import create_entity
    from engine.relation_steps import roster_cards

    folded = str(name or "").strip().casefold()
    if not folded:
        return None
    display = ""
    for card in roster_cards(ctx.context if isinstance(ctx.context, dict) else None):
        label = str(card.get("name") or "").strip()
        if label.casefold() == folded:
            display = label
            break
    if not display:
        return None
    found = get_entity_id_by_name(display, world_id=ctx.world_id)
    if found:
        return int(found)
    try:
        return int(create_entity(display, "character", world_id=ctx.world_id))
    except Exception:
        return None


@VALIDATE_REGISTRY.register(OP_RELATION)
def _validate_relation(ctx: ValidateCtx) -> None:
    from engine.director.stage import ILLEGAL_MARKS

    ext = ctx.ext
    subject_name = ext.get("subject")
    predicate = ext.get("predicate")
    object_name = ext.get("object")

    if not subject_name or not predicate or not object_name:
        return

    pred_key = str(predicate or "").strip().lower()
    if pred_key == "holds":
        ext["committed"] = False
        ext["flag"] = "holds_is_pocket"
        ctx.results.append(ext)
        return

    _LONG_TERM = frozenset({
        "dating", "date", "dates", "boyfriend", "girlfriend", "lover",
        "spouse", "married", "marriage", "partner", "together",
        "friend", "friends", "friendship",
        "enemy", "enemies", "rival",
    })
    from engine.relation_steps import judge_label_step, quiet_below_from_context, replaces_pair

    decision = judge_label_step(
        _existing_ties(ctx, str(subject_name), str(object_name)),
        predicate,
        quiet_below=quiet_below_from_context(ctx.context if isinstance(ctx.context, dict) else None),
    )
    if decision in {"heat", "step"}:
        ext["committed"] = False
        ext["flag"] = "relation_heat" if decision == "heat" else "relation_step"
        ctx.results.append(ext)
        return
    if decision == "none" and (
        pred_key in _LONG_TERM or pred_key in {m.lower() for m in ILLEGAL_MARKS}
    ):
        ext["committed"] = False
        ext["flag"] = "social_stage_veto"
        ctx.results.append(ext)
        return

    subj_id = resolve_entity(subject_name, ctx.char_entities)
    obj_id = resolve_entity(object_name, ctx.char_entities)
    if decision in {"same", "recast", "quiet", "proposed"}:
        subj_id = subj_id or _roster_entity_id(ctx, str(subject_name))
        obj_id = obj_id or _roster_entity_id(ctx, str(object_name))
    if replaces_pair(decision):
        ext["_replace_pair"] = True

    if ctx.dm_firewall is not None and (
        _firewall_blocks_extra_character(subject_name, ctx.dm_firewall, place_names=ctx.place_names)
        or _firewall_blocks_extra_character(object_name, ctx.dm_firewall, place_names=ctx.place_names)
    ):
        ext["committed"] = False
        ext["flag"] = "firewalled"
        ctx.results.append(ext)
        return

    stem = _bond_stem(pred_key)
    if subj_id and not obj_id and stem:
        _store_outsider_bond(ctx, str(subject_name), stem, str(object_name))
        return

    if subj_id and obj_id and stem and _player_named_someone_else(ctx, stem, str(object_name)):
        ext["committed"] = False
        ext["flag"] = "relation_retarget"
        ctx.results.append(ext)
        return

    if not subj_id or not obj_id:
        ext["committed"] = False
        ext["flag"] = "entity_not_in_scene"
        ctx.results.append(ext)
        return

    validation_status = ctx.validation_status_for(ctx.idx, ext)
    ext["validation_status"] = validation_status

    if validation_status != "clean":
        ext["committed"] = False
        ext["flag"] = validation_status or "ambiguous"
        ctx.results.append(ext)
        return

    if _confidence(ctx) < 0.60:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return

    if _relation_is_restated(ext, ctx.context, ctx.session_id, pending=ctx.results):
        ext["committed"] = False
        ext["flag"] = "relation_restated"
        ctx.results.append(ext)
        return

    if not ext.get("_ledger_asserted") and not _relation_established_in_message(
        ext, str(ctx.message or "")
    ):
        ext["committed"] = False
        ext["flag"] = "relation_unearned"
        ctx.results.append(ext)
        return

    ext["_subject_id"] = subj_id
    ext["_object_id"] = obj_id
    ext["committed"] = True

    tier = get_confidence_tier(_confidence(ctx))
    if tier == "flag":
        ext["flag"] = "commit_with_warning"
    _sandbox_if_needed(ctx)

    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_VITALS_DELTA)
def _validate_vitals_delta(ctx: ValidateCtx) -> None:
    from engine.context import get_active_character

    ext = ctx.ext
    entity_name = ext.get("entity")
    if not entity_name:
        return

    if ctx.dm_firewall is not None and _firewall_blocks_extra_character(
        entity_name, ctx.dm_firewall, place_names=ctx.place_names
    ):
        ext["committed"] = False
        ext["flag"] = "firewalled"
        ctx.results.append(ext)
        return

    if _confidence(ctx) < 0.60:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return

    target_char = get_active_character(ctx.context, entity_name)
    if not target_char:
        ext["committed"] = False
        ext["flag"] = "entity_not_in_scene"
        ctx.results.append(ext)
        return

    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_TIME_SKIP)
def _validate_time_skip(ctx: ValidateCtx) -> None:
    from engine.chrono.bands import lookup_chrono_band
    from engine.chrono.plan import resolve_analyst_time_skip_plan
    from engine.session_locks import is_time_locked

    ext = ctx.ext
    band = lookup_chrono_band(str(ext.get("band") or ""))
    if band is None or resolve_analyst_time_skip_plan(ext, ctx.context) is None:
        ext["committed"] = False
        ext["flag"] = "invalid_time_skip"
        ctx.results.append(ext)
        return
    if _explicit_time_skip_already_applied(ctx.context) and time_skip_op_matches_applied(
        ctx.context, ext
    ):
        ext["committed"] = False
        ext["flag"] = "already_applied_inline"
        ctx.results.append(ext)
        return
    if is_time_locked(ctx.context):
        ext["committed"] = False
        ext["flag"] = "time_locked"
        ctx.results.append(ext)
        return
    if _confidence(ctx) < 0.60:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return
    ext["band"] = band.id
    ext["committed"] = True
    _sandbox_if_needed(ctx)
    ctx.results.append(ext)


@VALIDATE_REGISTRY.register(OP_ATTRIBUTE)
def _validate_attribute(ctx: ValidateCtx) -> None:
    from engine.story_objects import (
        bare_mint_token,
        is_story_object_attribute,
        resolve_story_object_target,
        retarget_knowledge_to_card,
    )

    ext = ctx.ext
    entity_name = ext.get("entity")
    attribute = ext.get("attribute")
    new_val = ext.get("new_value")

    if not entity_name or not attribute:
        return

    # A ledger line says whose fact it is. Only the Analyst's guess is rerouted.
    routed = None if ext.get("_ledger_asserted") else retarget_knowledge_to_card(
        str(attribute), new_val, ctx.context
    )
    if routed:
        ext["attribute"] = routed["attribute"]
        ext["new_value"] = routed["new_value"]
        ext["entity"] = routed["entity"]
        ext["_entity_id"] = routed["entity_id"]
        ext["routed_from"] = attribute
        attribute = routed["attribute"]
        entity_name = routed["entity"]
        new_val = routed["new_value"]

    from engine.memory.entity_aliases import (
        alias_value_flag,
        is_alias_attribute,
        resolve_alias_host,
    )
    from engine.story_objects import alias_attribute_key

    if str(attribute).strip().lower() in {"knowledge.alias", "alias"}:
        key = alias_attribute_key(str(new_val or ""))
        if not key:
            ext["committed"] = False
            ext["flag"] = "alias_unusable"
            ctx.results.append(ext)
            return
        ext["routed_from"] = attribute
        ext["attribute"] = key
        attribute = key

    if is_alias_attribute(str(attribute)):
        host = resolve_alias_host(str(entity_name), ctx.context)
        if host:
            flag = alias_value_flag(new_val, ctx.context, host["name"])
            if flag:
                ext["committed"] = False
                ext["flag"] = flag
                ctx.results.append(ext)
                return
            if ctx.dm_firewall is not None and _firewall_blocks_extra_character(
                host["name"], ctx.dm_firewall, place_names=ctx.place_names
            ):
                ext["committed"] = False
                ext["flag"] = "firewalled"
                ctx.results.append(ext)
                return
            if _confidence(ctx) < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                ctx.results.append(ext)
                return
            ext["entity"] = host["name"]
            ext["_entity_id"] = host["entity_id"]
            ext["committed"] = True
            _sandbox_if_needed(ctx)
            ctx.results.append(ext)
            return

    if is_story_object_attribute(str(attribute)):
        card_id, card_flag = resolve_story_object_target(str(entity_name), ctx.context)
        if not card_id and ext.get("_entity_id") and card_flag != "other_session":
            card_id = int(ext["_entity_id"])
            card_flag = ""
        if not card_id and card_flag != "other_session" and not bare_mint_token(str(entity_name)):
            ext["_ensure_card_label"] = str(entity_name).strip()
            if _confidence(ctx) < 0.60:
                ext["committed"] = False
                ext["flag"] = "uncertain"
                ctx.results.append(ext)
                return
            ext["committed"] = True
            _sandbox_if_needed(ctx)
            ctx.results.append(ext)
            return
        if not card_id:
            ext["committed"] = False
            ext["flag"] = card_flag or "entity_not_in_session"
            ctx.results.append(ext)
            return
        if _confidence(ctx) < 0.60:
            ext["committed"] = False
            ext["flag"] = "uncertain"
            ctx.results.append(ext)
            return
        ext["_entity_id"] = card_id
        ext["committed"] = True
        _sandbox_if_needed(ctx)
        ctx.results.append(ext)
        return

    entity_state = ctx.db_state.get(str(entity_name)) or {}
    snapped = snap_inventory_key(str(attribute), entity_state.keys())
    if snapped != attribute:
        ext["attribute_as_extracted"] = attribute
        ext["attribute"] = snapped
        attribute = snapped

    conflict = inventory_precondition_conflict(
        str(attribute), ext.get("old_value"), entity_state.get(attribute), new_val
    )
    if conflict:
        ext["committed"] = False
        ext["flag"] = "contradiction"
        ext["validation_status"] = "contradiction"
        ext["contradiction_reason"] = conflict
        ctx.results.append(ext)
        return

    if not is_allowed_analyst_attribute(attribute):
        ext["committed"] = False
        ext["flag"] = "disallowed_key"
        ctx.results.append(ext)
        return

    if knowledge_claims_absent_person_at_scene(str(attribute), new_val, ctx.context):
        ext["committed"] = False
        ext["flag"] = "absent_whereabouts"
        ctx.results.append(ext)
        return

    if str(attribute).startswith("location.") and not is_location_value_sane(new_val):
        ext["committed"] = False
        ext["flag"] = "invalid_location"
        ctx.results.append(ext)
        return

    prepare_mood_attribute_extraction(ext, entity_state)

    if _attribute_is_restated(ext, entity_state) and _pocket_agrees(
        ctx.context, str(entity_name), str(attribute), new_val
    ):
        ext["committed"] = False
        ext["flag"] = "attr_restated"
        ctx.results.append(ext)
        return

    if str(ext.get("attribute") or "").strip() == "location.current":
        from engine.session_locks import is_location_locked

        if is_location_locked(ctx.context):
            ext["committed"] = False
            ext["flag"] = "location_locked"
            ctx.results.append(ext)
            return
        try:
            move_turn = int(ctx.context.get("_explicit_location_move_turn"))
            turn_no = int(ctx.context.get("turn_count") or 0)
        except (TypeError, ValueError):
            move_turn = None
            turn_no = -1
        from engine.location import same_location_label

        new_loc = str(ext.get("new_value") or "").strip()
        if (
            move_turn is not None
            and move_turn == turn_no
            and same_location_label(ctx.context.get("scene"), new_loc)
        ):
            ext["committed"] = False
            ext["flag"] = "scene_already_committed"
            ctx.results.append(ext)
            return

    if _location_extract_is_interior(ext, ctx.context):
        ext["committed"] = False
        ext["flag"] = "location_interior"
        ctx.results.append(ext)
        return

    if _location_extract_ungrounded(ext, ctx.context, ctx.message):
        ext["committed"] = False
        ext["flag"] = "location_not_in_turn"
        ctx.results.append(ext)
        return

    eid = resolve_entity(entity_name, ctx.target_entities)

    if ctx.dm_firewall is not None and _firewall_blocks_extra_character(
        entity_name, ctx.dm_firewall, place_names=ctx.place_names
    ):
        ext["committed"] = False
        ext["flag"] = "firewalled"
        ctx.results.append(ext)
        return

    if not eid:
        eid = ctx.resolve_offcast_arrival_location(
            ext,
            context=ctx.context,
            message=ctx.message,
            world_id=ctx.world_id,
        )
    if not eid:
        ext["committed"] = False
        ext["flag"] = "entity_not_in_scene"
        ctx.results.append(ext)
        return

    validation_status = ctx.validation_status_for(ctx.idx, ext)
    ext["validation_status"] = validation_status

    if validation_status != "clean":
        ext["committed"] = False
        ext["flag"] = validation_status or "ambiguous"
        ctx.results.append(ext)
        return

    if _confidence(ctx) < 0.60:
        ext["committed"] = False
        ext["flag"] = "uncertain"
        ctx.results.append(ext)
        return

    # The ledger commit already checked its item lines against the turn.
    unchecked_item = (
        str(attribute).lower().startswith("inventory.") and not ext.get("_grounded_item")
    )
    if unchecked_item and not _inventory_named_in_text(
        str(attribute), str(ctx.message or "")
    ):
        ext["committed"] = False
        ext["flag"] = "item_unearned"
        ctx.results.append(ext)
        return

    if unchecked_item and not _new_item_was_received(
        ctx, str(attribute), str(entity_name), ext.get("new_value")
    ):
        ext["committed"] = False
        ext["flag"] = "item_not_handed"
        ctx.results.append(ext)
        return

    ext["_entity_id"] = eid
    ext["committed"] = True

    tier = get_confidence_tier(_confidence(ctx))
    if tier == "flag":
        ext["flag"] = "commit_with_warning"
    _sandbox_if_needed(ctx)

    ctx.results.append(ext)


_PHYSICAL_ACT_RE = re.compile(
    r"(?i)\b(?:leap(?:s|ed|ing)?|sprint(?:s|ed|ing)?|kick(?:s|ed|ing)?|attack(?:s|ed|ing)?)\b"
)


def _sheet_number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _character_incapacitated(state: Dict[str, Any]) -> bool:
    hp = _sheet_number(state.get("vitals.hp"))
    if hp is not None and hp <= 0:
        return True
    condition = str(state.get("status.condition") or state.get("status.conditions") or "").lower()
    return "unconscious" in condition


def _name_in_line(name: str, text: str) -> bool:
    token = str(name or "").strip()
    if not token:
        return False
    return re.search(rf"(?i)\b{re.escape(token)}\b", text) is not None


def sheet_contradiction_notes(message: str, db_state: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Facts the sheet already proves the line cannot do.

    The notes are not committed. They do not change the stored value.
    """
    text = str(message or "")
    notes: List[Dict[str, Any]] = []
    for name, state in (db_state or {}).items():
        if not isinstance(state, dict) or not _name_in_line(str(name), text):
            continue
        who = str(name).strip()
        if _character_incapacitated(state) and _PHYSICAL_ACT_RE.search(text):
            notes.append({
                "type": "attribute",
                "entity": who,
                "attribute": "status.condition",
                "committed": False,
                "flag": "contradiction",
                "contradiction_reason": f"{who} is incapacitated and cannot act",
            })
        for key, value in state.items():
            attr = str(key or "")
            if not attr.lower().startswith("inventory."):
                continue
            have = _sheet_number(value)
            if have is None:
                continue
            noun = attr.split(".", 1)[1].replace("_", " ").strip()
            if not noun:
                continue
            pattern = re.compile(
                rf"(?i)\b(\d+)\s+(?:[\w']+\s+){{0,3}}{re.escape(noun)}\b"
            )
            for match in pattern.finditer(text):
                asked = int(match.group(1))
                if asked > have:
                    notes.append({
                        "type": "attribute",
                        "entity": who,
                        "attribute": attr,
                        "committed": False,
                        "flag": "contradiction",
                        "contradiction_reason": (
                            f"{who} cannot spend {asked:g} {noun}; the sheet has {have:g}"
                        ),
                    })
                    break
    return notes


def dispatch_validate(ctx: ValidateCtx, ext_type: str) -> None:
    handler = VALIDATE_REGISTRY.get(ext_type)
    if handler is not None:
        handler(ctx)


__all__ = [
    "DEFAULT_OP_TYPE",
    "VALIDATE_REGISTRY",
    "ValidateCtx",
    "dispatch_validate",
    "sheet_contradiction_notes",
]