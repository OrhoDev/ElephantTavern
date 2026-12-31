import json
import logging
import os
import re
from typing import Any, Callable, Dict, List, Optional

from engine.analyst.attributes import (
    split_capped_extractions,
    is_allowed_analyst_attribute,
    is_location_value_sane,
)
from engine.context.runtime import (
    get_analyst_extractor_system_prompt,
    get_prompt_library_section,
)
from engine.analyst.schema import (
    analyst_structured_kwargs,
)
from engine.analyst.types import (
    _clean_json,
    _contains_placeholder_entity,
    _milestone_uses_template_names,
    _normalize_change_item,
    _validate_change_item,
    spread_change_item,
)

# Live analyst key grammar. Settings shows this string; the extractor prompt uses it.
ANALYST_ATTRIBUTE_KEYS = (
    "status.condition, status.form, location.current, "
    "inventory.<item_id> bool (true gain / false|0 loss), label, material, alias.<word> "
    "(also a spoken title on a person or place), "
    "resources.<bar_id> integer (attached bars only; out of range is clamped), "
    "knowledge.<topic> (not a prop and not a secret id — use secret_discover), "
    "technique.<id>.level, technique.<id>.unlock (true grant / false revoke unlocked only)"
)


_BOND_KEY = re.compile(r"^[A-Za-z0-9_-]+$")
_NOT_A_BOND = frozenset({
    "label", "material", "alias", "name", "status", "mood", "form",
    "condition", "conditions", "location", "inventory", "knowledge",
    "resources", "note", "notes", "description", "text", "value",
})


_SPOKEN_TOKEN_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)+", re.IGNORECASE)
_DASH_FOLD = str.maketrans({
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2212": "-",
})


def _fold_spoken(text: Any) -> str:
    return " ".join(str(text or "").translate(_DASH_FOLD).casefold().split())


def _turn_speech_blob(context: Optional[Dict[str, Any]]) -> str:
    if not isinstance(context, dict):
        return ""
    return _fold_spoken(
        f"{context.get('_turn_user_input') or ''} {context.get('_turn_narration') or ''}"
    )


# Apostrophes in contractions are not quote marks. A single-quoted secret has
# a non-letter on both sides of the quotes.
_DOUBLE_QUOTED_SECRET_RE = re.compile(r"[\"“«]([^\"“«»”]{12,240})[\"”»]")
_SINGLE_QUOTED_SECRET_RE = re.compile(
    r"(?<![A-Za-z0-9])['‘]([^'’]{12,80})['’](?![A-Za-z0-9])"
)


def _quoted_secret_spans(text: str) -> List[str]:
    found: List[str] = []
    for cre in (_DOUBLE_QUOTED_SECRET_RE, _SINGLE_QUOTED_SECRET_RE):
        for match in cre.finditer(text):
            found.append(match.group(1))
    return found


def _cipher_tokens(text: str) -> List[str]:
    """Hyphenated codes. A two-part color word is ordinary description."""
    found: List[str] = []
    for token in _SPOKEN_TOKEN_RE.findall(str(text or "").translate(_DASH_FOLD)):
        parts = token.split("-")
        if any(ch.isdigit() for ch in token) or len(parts) >= 3:
            found.append(token)
    return found


def _unique_secret_candidates(items: List[str]) -> List[str]:
    found: List[str] = []
    seen: set[str] = set()
    for text in items:
        cleaned = " ".join(str(text or "").split())
        key = cleaned.casefold()
        if len(cleaned) < 12 or key in seen:
            continue
        seen.add(key)
        found.append(cleaned)
    return found


_SECRECY_CUE_RE = re.compile(
    r"\b(?:secret\w*|pass(?:word|phrase|code)|cipher|watchword|countersign|codeword|"
    r"code (?:word|phrase)|the code|combination|confide\w*|between us|(?:don['’]?t|do not|never) tell|"
    r"tell (?:no ?one|nobody)|keep (?:it|this) quiet)\b",
    re.IGNORECASE,
)
# "Tell no one." is how to treat the secret, not a part of it.
_HUSH_SENTENCE_RE = re.compile(
    r"(?:please,? |and )?(?:tell (?:no ?one|nobody)|(?:don['’]?t|do not|never) (?:tell|repeat|share|breathe)|"
    r"keep (?:it|this|that)|(?:this|that) stays|between us|not a word|swear)\b[^.!?]{0,40}[.!?,]*",
    re.IGNORECASE,
)


def _secret_part(span: str) -> str:
    """The spoken line without the sentences that only ask for silence."""
    kept = [
        part
        for part in re.split(r"(?<=[.!?])\s+", " ".join(span.split()))
        if part and not _HUSH_SENTENCE_RE.fullmatch(part)
    ]
    coded = [part for part in kept if _cipher_tokens(part)]
    return " ".join(coded if len(coded) == 1 else kept)


def _player_secret(user: str) -> str:
    """The one phrase the player quoted in a line with a code or a plea for secrecy."""
    # Players put ordinary speech in quotes. "Good morning" is not a secret.
    if not _cipher_tokens(user) and not _SECRECY_CUE_RE.search(user):
        return ""
    said = _unique_secret_candidates([_secret_part(span) for span in _quoted_secret_spans(user)])
    outer = [s for s in said if not any(s != other and s in other for other in said)]
    if len(outer) > 1:
        outer = [s for s in outer if _cipher_tokens(s) or _SECRECY_CUE_RE.search(s)]
    return outer[0] if len(outer) == 1 else ""


def spoken_secret_body(context: Optional[Dict[str, Any]]) -> str:
    """One cipher, password, or quoted secret spoken this turn, else empty.

    A single phrase the player quoted wins when the line has a code in it or asks for
    secrecy. A quote inside that phrase is a part of it. Otherwise the turn has to contain
    exactly one cipher-like token or quoted phrase. Contractions and two-part
    description hyphens are not a second secret.
    """
    if not isinstance(context, dict):
        return ""
    user = str(context.get("_turn_user_input") or "")
    narr = str(context.get("_turn_narration") or "")
    own = _player_secret(user)
    if own:
        return own
    combined = f"{user} {narr}"
    said = _quoted_secret_spans(narr) if _cipher_tokens(narr) or _SECRECY_CUE_RE.search(narr) else []
    found = _unique_secret_candidates(said + _cipher_tokens(combined))
    if len(found) == 1:
        return found[0]
    return ""


def _secret_key(text: Any) -> str:
    from engine.secrets import session_secret_key

    return session_secret_key(text)


def _speech_mentions(blob: str, text: str) -> bool:
    needle = _fold_spoken(text)
    if not blob or not needle:
        return False
    if needle in blob:
        return True
    for token in _SPOKEN_TOKEN_RE.findall(needle):
        if len(token) >= 12 and token.casefold() in blob:
            return True
    return False


def maybe_inject_player_quoted_secret(
    extractions: Optional[List[Dict[str, Any]]],
    context: Optional[Dict[str, Any]],
    known_entities: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Store a cipher the player quoted to one named NPC when the extract missed it."""
    rows = [row for row in (extractions or []) if isinstance(row, dict)]
    if not isinstance(context, dict):
        return rows
    # Whoever says a secret aloud knows it. Otherwise the narrator is told that the
    # listener is hiding it from the player who just shared it.
    player = _player_display_name(context)
    spoken = _fold_spoken(context.get("_turn_user_input") or "")
    for row in rows:
        if str(row.get("type") or "") != "secret_invent" or not _speech_mentions(spoken, str(row.get("body") or "")):
            continue
        heard = [str(name) for name in row.get("audiences") or []]
        if player and heard and player.casefold() not in {name.casefold() for name in heard}:
            row["audiences"] = [*heard, player]
    body = _player_secret(str(context.get("_turn_user_input") or ""))
    key = _secret_key(body)
    if len(key) < 12:
        return rows
    for row in rows:
        if str(row.get("type") or "") == "secret_invent" and _secret_key(row.get("body")) == key:
            return rows
    from engine.secrets import session_secrets

    if any(_secret_key(secret.get("body")) == key for secret in session_secrets(context)):
        return rows
    known_display: Dict[str, str] = {}
    names = list(known_entities or [])
    for char in context.get("characters") or []:
        if isinstance(char, dict) and str(char.get("name") or "").strip():
            names.append(str(char.get("name")).strip())
    for raw_name in names:
        text = str(raw_name or "").strip()
        if text:
            known_display.setdefault(text.lower(), text)
    named = _named_turn_npc(context, known_display)
    if not named:
        return rows
    rows.append(
        {
            "type": "secret_invent",
            "about": "world",
            "body": body,
            "audiences": [named, _player_display_name(context)],
            "confidence": 1.0,
        }
    )
    return rows


def _named_turn_npc(context: Optional[Dict[str, Any]], known_display: Dict[str, str]) -> str:
    if not isinstance(context, dict):
        return ""
    player = _player_display_name(context).casefold()
    user = _fold_spoken(context.get("_turn_user_input") or "")
    named = [
        name
        for key, name in known_display.items()
        if key and key != player and key in user
    ]
    if len(named) == 1:
        return named[0]
    return ""


def _coerce_spoken_secret_item(
    item: Any,
    context: Optional[Dict[str, Any]],
    known_display: Dict[str, str],
) -> Any:
    """A loose secret proposal becomes secret_invent when its body was spoken."""
    if not isinstance(item, dict) or not isinstance(context, dict):
        return item
    if _normalize_change_item(item):
        return item
    from engine.analyst.types import _secret_payload_body

    body = " ".join(_secret_payload_body(item).split())
    if not body:
        return item
    spoken = spoken_secret_body(context)
    blob = _turn_speech_blob(context)
    if len(body) < 12 or not _speech_mentions(blob, body):
        if spoken and len(body) < 12:
            body = spoken
        else:
            return item
    audiences = item.get("audiences") or item.get("audience") or item.get("heard_by") or item.get("who")
    if isinstance(audiences, str):
        audience_list = [part.strip() for part in audiences.replace(";", ",").split(",") if part.strip()]
    elif isinstance(audiences, (list, tuple)):
        audience_list = [str(part).strip() for part in audiences if str(part).strip()]
    else:
        audience_list = []
    entity = str(item.get("entity") or item.get("about") or "").strip()
    if entity and entity.casefold() != "world" and entity not in audience_list:
        audience_list.append(entity)
    if not audience_list:
        named = _named_turn_npc(context, known_display)
        if named:
            audience_list.append(named)
    if not audience_list:
        return item
    about = str(item.get("about") or "").strip() or "world"
    return {
        "type": "secret_invent",
        "about": about,
        "body": body,
        "audiences": audience_list,
        "confidence": item.get("confidence", 1.0),
    }


def _player_display_name(context: Optional[Dict[str, Any]]) -> str:
    if not isinstance(context, dict):
        return ""
    try:
        from engine.context.roster_labels import user_character_label_for_prompt

        return str(user_character_label_for_prompt(context) or "").strip()
    except Exception:
        return str(context.get("user_character_label") or context.get("user_character") or "").strip()


def _invent_from_unknown_discover(
    norm: Dict[str, Any],
    context: Optional[Dict[str, Any]],
    known_display: Dict[str, str],
) -> Optional[Dict[str, Any]]:
    """A new spoken secret filed as secret_discover is stored as secret_invent.

    Catalog tokens stay discoveries. The body has to have been spoken this turn.
    """
    if not isinstance(context, dict) or str(norm.get("type") or "") != "secret_discover":
        return None
    from engine.analyst.epistemic_context import authored_secret_id_map

    sid = str(norm.get("secret_id") or "").strip()
    if sid and authored_secret_id_map(context).get(sid.lower()):
        return None
    body = str(norm.get("body") or norm.get("secret") or norm.get("text") or sid).strip()
    body = " ".join(body.split())
    blob = _turn_speech_blob(context)
    if len(body) < 12 or not _speech_mentions(blob, body):
        if sid and sid != body and _speech_mentions(blob, sid) and len(sid) >= 12:
            body = sid
        else:
            return None
    player = _player_display_name(context).casefold()
    entity = str(norm.get("entity") or norm.get("about") or "").strip()
    if entity.casefold() == player:
        entity = ""
    if not entity:
        user = _fold_spoken(context.get("_turn_user_input") or "")
        named = [
            name
            for key, name in known_display.items()
            if key and key != player and key in user
        ]
        if len(named) == 1:
            entity = named[0]
    about_raw = str(norm.get("about") or "").strip()
    if about_raw.casefold() == "world":
        about = "world"
    elif about_raw and about_raw.casefold() != player:
        about = known_display.get(about_raw.casefold(), about_raw)
    elif entity:
        about = entity
    else:
        about = "world"
    audiences = norm.get("audiences")
    if isinstance(audiences, str):
        audience_list = [part.strip() for part in audiences.replace(";", ",").split(",") if part.strip()]
    elif isinstance(audiences, (list, tuple)):
        audience_list = [str(part).strip() for part in audiences if str(part).strip()]
    else:
        audience_list = []
    if entity and entity not in audience_list:
        audience_list.append(entity)
    player_name = _player_display_name(context)
    if player_name and player_name not in audience_list:
        audience_list.append(player_name)
    if not audience_list:
        return None
    return {
        "type": "secret_invent",
        "about": about,
        "body": body,
        "audiences": audience_list,
        "confidence": norm.get("confidence", 1.0),
    }


def _known_display_name(raw: Any, known_display: Dict[str, str]) -> Optional[str]:
    text = str(raw or "").strip()
    if not text:
        return None
    return known_display.get(text.lower())


def _relation_from_bond_attribute(
    row: Dict[str, Any],
    known_display: Dict[str, str],
) -> Optional[Dict[str, Any]]:
    """A disallowed attribute that names two roster people is a relation.

    The key is the predicate. ``new_value`` is the other person. A phrase,
    a boolean, or an invented inventory slug stays dropped.
    """
    key = str(row.get("attribute") or "").strip()
    predicate = ""
    lower = key.lower()
    if _BOND_KEY.match(key):
        predicate = key
    else:
        for prefix in ("relationship.", "relation."):
            if lower.startswith(prefix):
                rest = key[len(prefix):]
                if rest and _BOND_KEY.match(rest):
                    predicate = rest
                break
    if not predicate or predicate.lower() in _NOT_A_BOND:
        return None
    subject = _known_display_name(row.get("entity"), known_display)
    other = row.get("new_value")
    if not isinstance(other, str):
        return None
    obj = _known_display_name(other, known_display)
    if not subject or not obj or subject.lower() == obj.lower():
        return None
    try:
        confidence = float(row.get("confidence") if row.get("confidence") is not None else 1.0)
    except (TypeError, ValueError):
        confidence = 1.0
    return {
        "type": "relation",
        "subject": subject,
        "predicate": predicate,
        "object": obj,
        "confidence": confidence,
    }


def parse_analyst_extraction(
    response: str,
    known_entities: Optional[List[str]] = None,
    db_state: Optional[Dict[str, Any]] = None,
    *,
    social_mode: bool = False,
    context: Optional[Dict[str, Any]] = None,
    overflow_out: Optional[List[Dict[str, Any]]] = None,
    drop_reasons_out: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Parse extractor JSON with alias normalization; keep valid items only.

    `known_entities` are the real names in play this turn; they exempt a name
    from the template-placeholder blocklist.

    A well-formed ``{"changes": []}`` is success (nothing durable changed), not
    a validation failure.
    """
    def _empty() -> List[Dict[str, Any]]:
        if overflow_out is not None:
            overflow_out.clear()
        if drop_reasons_out is not None:
            drop_reasons_out.clear()
        return []

    def _drop(reason: str, tip: Any = None) -> None:
        if drop_reasons_out is None:
            return
        row: Dict[str, Any] = {"reason": reason}
        if isinstance(tip, dict):
            kind = tip.get("type") or tip.get("attribute")
            if kind:
                row["type"] = kind
            elif reason == "normalize_failed":
                row["keys"] = sorted(str(key) for key in tip.keys())[:12]
        drop_reasons_out.append(row)

    try:
        raw = json.loads(_clean_json(response))
    except (json.JSONDecodeError, ValueError):
        return _empty()

    changes = raw.get("changes", []) if isinstance(raw, dict) else []
    if not isinstance(changes, list):
        return _empty()

    known_display: Dict[str, str] = {}
    for raw_name in known_entities or []:
        text = str(raw_name or "").strip()
        if text:
            known_display.setdefault(text.lower(), text)
    known = frozenset(known_display)

    parsed: List[Dict[str, Any]] = []
    for item in (row for change in changes for row in spread_change_item(change)):
        item = _coerce_spoken_secret_item(item, context, known_display)
        norm = _normalize_change_item(item)
        if not norm:
            _drop("normalize_failed", item if isinstance(item, dict) else None)
            continue
        invented = _invent_from_unknown_discover(norm, context, known_display)
        if invented is not None:
            norm = invented
        if norm.get("type") == "relation" and _contains_placeholder_entity(
            norm.get("subject"), norm.get("object"), known=known
        ):
            _drop("placeholder_entity", norm)
            continue
        if norm.get("type") == "attribute" and _contains_placeholder_entity(
            norm.get("entity"), known=known
        ):
            _drop("placeholder_entity", norm)
            continue
        if norm.get("type") in {"attribute", "vitals_delta"} and not str(
            norm.get("entity") or ""
        ).strip():
            if len(known_display) == 1:
                norm["entity"] = next(iter(known_display.values()))
        if norm.get("type") == "attribute":
            from engine.analyst.attributes import is_mood_attribute

            if is_mood_attribute(str(norm.get("attribute") or "")):
                _drop("mood_not_stored", norm)
                continue
        if norm.get("type") == "vitals_delta" and _contains_placeholder_entity(
            norm.get("entity"), known=known
        ):
            _drop("placeholder_entity", norm)
            continue
        if norm.get("type") in {"spawn_entity", "despawn_entity"} and _contains_placeholder_entity(
            norm.get("entity_id"), known=known
        ):
            _drop("placeholder_entity", norm)
            continue
        if norm.get("type") == "milestone" and _milestone_uses_template_names(str(norm.get("content") or "")):
            _drop("template_milestone", norm)
            continue
        if norm.get("type") == "complete_agenda" and _contains_placeholder_entity(
            norm.get("entity"), known=known
        ):
            _drop("placeholder_entity", norm)
            continue
        if norm.get("type") == "promise":
            if not (
                isinstance(context, dict)
                and str(context.get("_ledger_callback") or "").strip()
            ):
                _drop("promise_without_callback", norm)
                continue
            if _contains_placeholder_entity(norm.get("who"), norm.get("with"), known=known):
                _drop("placeholder_entity", norm)
                continue
        if norm.get("type") == "secret_discover" and _contains_placeholder_entity(
            norm.get("entity"), known=known
        ):
            _drop("placeholder_entity", norm)
            continue
        if norm.get("type") == "secret_invent":
            body = " ".join(str(norm.get("body") or "").split())
            spoken = spoken_secret_body(context)
            if spoken and _secret_key(spoken) != _secret_key(body):
                norm["body"] = spoken
                body = spoken
            blob = _turn_speech_blob(context)
            # No turn speech means this hop cannot tell whether the body was said.
            if blob and body:
                spoken_here = _speech_mentions(blob, body)
                cipher_here = bool(spoken) and _secret_key(spoken) == _secret_key(body)
                if not spoken_here and not cipher_here:
                    _drop("unspoken_secret", norm)
                    continue
            from engine.secrets import session_secret_body_is_dialogue

            if session_secret_body_is_dialogue(body):
                _drop("dialogue_secret", norm)
                continue
            # A spoken sentence is not a session secret. The turn has to have
            # spoken one cipher or quoted secret, and the body has to be that.
            if blob and (not spoken or _secret_key(body) != _secret_key(spoken)):
                _drop("not_spoken_cipher", norm)
                continue
            audience_names = norm.get("audiences") if isinstance(norm.get("audiences"), list) else []
            if not audience_names:
                named = _named_turn_npc(context, known_display)
                if named:
                    norm["audiences"] = [named]
                    audience_names = [named]
            about = str(norm.get("about") or "").strip()
            if about.lower() != "world" and _contains_placeholder_entity(about, known=known):
                _drop("placeholder_entity", norm)
                continue
            if _contains_placeholder_entity(*audience_names, known=known):
                _drop("placeholder_entity", norm)
                continue
        validated = _validate_change_item(norm)
        if validated is None:
            _drop("validate_failed", norm)
            continue
        row = validated.model_dump(by_alias=True)
        if row.get("type") == "attribute":
            attr_key = str(row.get("attribute") or "").strip()
            if attr_key.startswith("location.") and attr_key not in (
                "location.current",
                "location",
            ):
                _drop("location_subkey", row)
                continue
            if attr_key in ("location.current", "location"):
                loc_val = str(row.get("new_value") or "").strip()
                if not loc_val or not is_location_value_sane(loc_val):
                    _drop("location_insane", row)
                    continue
            if social_mode and _social_player_mood(row, context):
                _drop("social_player_mood", row)
                continue
            if not is_allowed_analyst_attribute(attr_key):
                relation = _relation_from_bond_attribute(row, known_display)
                if relation is not None:
                    rel_val = _validate_change_item(relation)
                    if rel_val is not None:
                        parsed.append(rel_val.model_dump())
                        continue
                _drop("disallowed_attribute", row)
                continue
            if attr_key.lower().startswith("knowledge.") and context:
                from engine.analyst.epistemic_context import authored_secret_id_map

                slug = attr_key.split(".", 1)[1].strip() if "." in attr_key else ""
                canon_sid = authored_secret_id_map(context).get(slug.lower()) if slug else None
                if canon_sid:
                    sd_norm = {
                        "type": "secret_discover",
                        "entity": row.get("entity"),
                        "secret_id": canon_sid,
                        "confidence": row.get("confidence", 1.0),
                    }
                    sd_val = _validate_change_item(sd_norm)
                    if sd_val is not None:
                        parsed.append(sd_val.model_dump())
                    else:
                        _drop("secret_discover_validate_failed", sd_norm)
                    continue
        if row.get("type") == "vitals_delta":
            sev = str(row.get("impact_severity") or "none").strip().lower()
            if sev == "none" and int(row.get("ce_delta") or 0) == 0:
                ca = str(row.get("condition_applied") or "none").strip().lower()
                cr = str(row.get("condition_removed") or "none").strip().lower()
                if ca in ("none", "", "null") and cr in ("none", "", "null"):
                    stated = None
                    try:
                        from engine.vitals_apply import stated_hp_delta

                        stated_ctx = dict(context) if isinstance(context, dict) else {}
                        stated = stated_hp_delta(
                            stated_ctx, {"name": row.get("entity")}
                        )
                    except Exception:
                        stated = None
                    hp_delta = 0
                    try:
                        hp_delta = int(norm.get("hp_delta") or 0)
                    except (TypeError, ValueError):
                        hp_delta = 0
                    if stated is None and hp_delta == 0:
                        _drop("vitals_noop", row)
                        continue
        parsed.append(row)
    if db_state:
        from engine.analyst.attributes import fill_attribute_baselines

        fill_attribute_baselines(parsed, db_state)
    kept, overflow = split_capped_extractions(parsed)
    if overflow_out is not None:
        overflow_out.clear()
        overflow_out.extend(overflow)
    return kept


def _social_player_mood(row: Dict[str, Any], context: Optional[Dict[str, Any]]) -> bool:
    """Drop mood writes that target the session player. NPC mood stays."""
    from engine.analyst.attributes import is_mood_attribute

    attr_key = str(row.get("attribute") or "").strip()
    if not is_mood_attribute(attr_key):
        return False
    if not isinstance(context, dict):
        return False
    from engine.analyst.validate import _is_player_owned_mood

    return _is_player_owned_mood(row, context)


_NO_DELTA_PROSE = frozenset({
    "no durable state changes",
    "no durable changes",
    "no state changes",
    "there are no durable state changes",
    "there are no durable changes",
    "extractor returned no durable changes",
    "extractor returned no durable state changes",
    "no changes",
})


def _response_is_no_delta_prose(response: str) -> bool:
    """True only when the whole reply is a known 'nothing changed' sentence.

    Groq sometimes answers the analyst with that prose instead of ``{"changes":[]}``.
    A longer paragraph is still invalid JSON.
    """
    text = str(response or "").replace("\u2026", "...").strip()
    text = text.strip("\"'`")
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"(?:\.\.\.|[.!?])+$", "", text).strip()
    return text.lower() in _NO_DELTA_PROSE


def _analyst_raw_claimed_changes(response: str) -> Optional[int]:
    """Return how many change objects the model claimed, or None if unparseable."""
    try:
        raw = json.loads(_clean_json(response))
    except (json.JSONDecodeError, ValueError, TypeError):
        return None
    if not isinstance(raw, dict):
        return None
    changes = raw.get("changes", [])
    if not isinstance(changes, list):
        return None
    return len(changes)


_LEADING_ARTICLE = re.compile(r"^(the|a|an)\s+", re.IGNORECASE)


def _entity_named_in_text(name: str, text_lower: str) -> bool:
    """Whether prose refers to an entity, tolerating articles and modifiers.

    "The Vault" must match "the heavy vault door", so the bare noun is matched
    on word boundaries rather than requiring the full display name verbatim.
    """
    candidate = _LEADING_ARTICLE.sub("", str(name or "").strip()).strip().lower()
    if len(candidate) < 3:
        return False
    return re.search(rf"\b{re.escape(candidate)}\b", text_lower) is not None


def resolve_entity(name: str, char_entities: Dict[int, str]) -> Optional[int]:
    """The exact name first, then the one person whose name shares whole words.

    ``Ren`` is Ren Carver and never Renata. Two people it could equally be is
    nobody: a missing fact can be said again, one on the wrong person cannot.
    """
    if not name:
        return None
    wanted = " ".join(str(name).split()).casefold()
    for eid, cname in char_entities.items():
        if " ".join(str(cname).split()).casefold() == wanted:
            return eid
    hits = [eid for eid, cname in char_entities.items() if names_overlap(name, cname)]
    return hits[0] if len(hits) == 1 else None


def names_overlap(left: str, right: str) -> bool:
    """One name is a run of whole words inside the other."""
    a, b = (
        " " + " ".join(re.findall(r"[^\W_]+", str(text or "").casefold())) + " "
        for text in (left, right)
    )
    return bool(a.strip() and b.strip()) and (a in b or b in a)

def is_valid_attribute_key(key: str) -> bool:
    """Validates if a key follows the category.attribute convention."""
    return bool(re.match(r'^[a-zA-Z0-9_]+\.[a-zA-Z0-9_]+$', str(key)))

def get_confidence_tier(confidence: float) -> str:
    """Returns the routing tier for a given confidence score."""
    if confidence >= 0.85:
        return 'auto_commit'
    elif confidence >= 0.60:
        return 'flag'
    else:
        return 'reject'

def calculate_relation_valence(trust_score: float) -> str:
    """Maps a numeric trust score [-1.0, 1.0] to a valence label."""
    if trust_score > 0.5:
        return 'friendly'
    elif trust_score < -0.5:
        return 'hostile'
    else:
        return 'neutral'


def material_empty_retry_feedback(material: Optional[Dict[str, Any]]) -> str:
    """One-shot prompt when a material turn extracted no changes."""
    reason = str((material or {}).get("reason") or "material").strip() or "material"
    return (
        f"MATERIAL TURN ({reason}): the prior extract returned no usable changes. "
        "Look once more and emit up to 3 durable facts from <narrator_response> this turn only "
        "(inventory change, new/moved relation, "
        "location.current for a macro-site move, or time_skip with band). "
        "A newly spoken cipher, password, watchword, or secret is secret_invent: "
        "about is world or the NPC it concerns, body is the spoken fact, "
        "audiences are who heard it. secret_discover is only for a catalog token already listed. "
        "A spoken debt is a relation or a knowledge note. "
        "No milestones for arrivals, parties, or mild tension. "
        "If nothing durable changed after all, return {\"changes\":[]}."
    )


def _relation_step_rule(extract_context: Optional[Dict[str, Any]]) -> str:
    from engine.relation_steps import quiet_below_from_context

    line = quiet_below_from_context(extract_context)
    return (
        "RELATION STEPS: a new predicate replaces an existing tie for the same pair, except that "
        f"a hostile tie (hate, enemy, rival, fear) cools to neutral only once its strength drops below {line:.2f} "
        "(until then, keep the hostile predicate and lower its strength). Record ties only when the turn establishes them.\n"
    )


def _witnessed_prompt_block(extract_context: Optional[Dict[str, Any]]) -> str:
    """Recent off-screen beats. The model may propose a new label. Python checks it."""
    if not isinstance(extract_context, dict):
        return ""
    try:
        from engine.memory.identity import resolve_memory_event_id
        from engine.world_events.recall import recent_world_events

        session_id = resolve_memory_event_id(extract_context)
        rows = recent_world_events(int(session_id), limit=2) if session_id else []
    except Exception:
        return ""
    lines: List[str] = []
    for row in rows or []:
        content = " ".join(str((row or {}).get("content") or "").split())
        if content:
            lines.append(f"- {content}")
    if not lines:
        return ""
    return (
        "WITNESSED BEATS (a proposal may rename an existing tie; do not add a person or a wound):\n"
        + "\n".join(lines)
        + "\n"
    )


def _active_relations_prompt_block(extract_context: Optional[Dict[str, Any]]) -> str:
    if not isinstance(extract_context, dict):
        return ""
    try:
        from engine.memory_store import get_active_relations

        live = get_active_relations(
            extract_context.get("memory_session_id"),
            extract_context,
        )
    except Exception:
        return ""
    lines: List[str] = []
    for row in live or []:
        if not isinstance(row, dict):
            continue
        sub = str(row.get("subject") or "").strip()
        pred = str(row.get("predicate") or "").strip()
        obj = str(row.get("object") or "").strip()
        if not sub or not pred or not obj:
            continue
        try:
            strength = float(row.get("strength") if row.get("strength") not in (None, "") else 0.5)
        except (TypeError, ValueError):
            strength = 0.5
        valence = str(row.get("valence") or "neutral").strip() or "neutral"
        visibility = str(row.get("visibility") or "public").strip() or "public"
        lines.append(
            f"- {sub} {pred} {obj} (strength {strength:.2f}, {valence}, visibility {visibility})"
        )
    if not lines:
        return ""
    return "\nACTIVE RELATIONS (omit unchanged edges):\n" + "\n".join(lines) + "\n"


def _travel_already_applied_hint(extract_context: Optional[Dict[str, Any]]) -> str:
    if not isinstance(extract_context, dict):
        return ""
    try:
        from engine.location.resolve import scene_committed_this_turn

        if not scene_committed_this_turn(extract_context):
            return ""
    except Exception:
        return ""
    return (
        "Player macro location was already applied this turn — omit redundant location.current.\n"
    )


def build_extractor_prompt(
    message: str,
    relevant_db_state: str,
    *,
    roster: Optional[List[str]] = None,
    witnesses: Optional[List[str]] = None,
    intent_plan: str = "",
    extraction_mode: str = "combat",
    world_roster: Optional[List[str]] = None,
    scene_objects: Optional[List[str]] = None,
    retry_feedback: str = "",
    active_agendas: Optional[List[Dict[str, str]]] = None,
    user_input: str = "",
    narration: str = "",
    extract_context: Optional[Dict[str, Any]] = None,
) -> tuple[str, str, dict]:
    """Assemble analyst extract system + user prompts (same text sent to the LLM)."""
    system = get_analyst_extractor_system_prompt()
    db_data: Dict[str, Any] = {}
    
    try:
        from engine.analyst.attributes import is_mood_attribute

        db_data = json.loads(relevant_db_state)
        schema_info = ""
        for ent, attrs in db_data.items():
            if not isinstance(attrs, dict):
                continue
            other_keys: List[str] = []
            for key in sorted(attrs.keys()):
                k = str(key)
                if is_mood_attribute(k):
                    continue
                other_keys.append(k)
            line = f"- {ent}:"
            if other_keys:
                line += f" keys: {', '.join(other_keys)}"
            else:
                line += " (no attrs)"
            schema_info += line + "\n"
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
        schema_info = "No existing schema keys provided."

    roster_line = ""
    if roster:
        roster_line = f"\nSCENE ROSTER: {', '.join(roster)}.\n"

    world_line = ""
    if world_roster:
        world_line = (
            f"\nOFF-SCREEN: {', '.join(world_roster)}. "
            "Relations or knowledge only if this turn supports it.\n"
        )

    object_line = ""
    if scene_objects:
        object_line = (
            f"\nSCENE OBJECTS: {', '.join(scene_objects)}. "
            "Extract status.condition when prose alters them (in addition to character changes).\n"
        )

    witness_line = ""
    if witnesses:
        witness_line = f"\nWITNESSES: {', '.join(witnesses)}. They saw this turn. Anybody else learns nothing from it.\n"

    agenda_line = ""
    if active_agendas:
        lines = [
            f"- {row.get('entity')}: {row.get('agenda_key')}  -  {row.get('goal')}"
            for row in active_agendas
            if row.get("entity") and row.get("agenda_key")
        ]
        if lines:
            agenda_line = (
                "\nACTIVE AGENDA KEYS (complete_agenda only when narration clearly finishes the goal; "
                "use roster entity name + key verbatim):\n"
                + "\n".join(lines)
                + "\n"
            )

    intent_block = ""
    if (intent_plan or "").strip():
        intent_block = f"\nIntent plan (validate prose against this):\n{intent_plan.strip()}\n"

    retry_block = ""
    feedback = (retry_feedback or "").strip()
    if feedback:
        if feedback.startswith("MATERIAL TURN"):
            retry_block = f"\n{feedback}\n"
        else:
            retry_block = (
                "\nCORRECTIVE RETRY  -  prior extract rejected. Fix contradicted items; do not repeat bad deltas.\n"
                f"{feedback}\n"
            )

    mode = str(extraction_mode or "combat").strip().lower()
    social_turn = mode == "social"

    epistemic_block = ""
    if isinstance(extract_context, dict):
        from engine.analyst.epistemic_context import (
            build_nce_lore_prompt_block,
            build_secrets_prompt_block,
        )

        epistemic_block = build_secrets_prompt_block(extract_context) + build_nce_lore_prompt_block(
            extract_context
        )

    mood_rule = get_prompt_library_section(
        "analyst_mood_base",
        default=(
            "Do not emit status.mood or emotional_state. Still extract inventory, "
            "location, and techniques when the narration shows them. "
            "Milestones only for irreversible climaxes — not arrivals or party beats."
        ),
    )
    if social_turn:
        material = (
            extract_context.get("_analyst_material")
            if isinstance(extract_context, dict)
            else None
        )
        if isinstance(material, dict) and material.get("hit"):
            example_note = (
                "This turn looks like it changed something durable. Emit up to 3 changes the text supports, "
                "with real roster names, or {\"changes\":[]} if it did not."
            )
        else:
            example_note = ""
    else:
        addon = get_prompt_library_section("analyst_mood_combat_addon", default="")
        if addon.strip():
            mood_rule = f"{mood_rule}\n{addon.strip()}"
        example_note = ""

    from engine.storylines.telling import analyst_block

    storyline_block = analyst_block(extract_context)

    ledger_hint = ""
    if isinstance(extract_context, dict) and str(extract_context.get("_ledger_callback") or "").strip():
        ledger_hint = (
            "\nNARRATOR LEDGER missed part of this turn. "
            "Record this beat's durable facts, including a spoken job or home on the roster person. "
            "A spoken promise the ledger missed may be proposed as a promise. "
            "For a spoken bond involving someone off the roster, emit knowledge.<predicate> on the "
            "subject with that party as the value rather than redirecting the bond onto a scene character.\n"
        )

    relations_block = _active_relations_prompt_block(extract_context)
    from engine.story_objects import analyst_card_hint

    relations_block = relations_block + _relation_step_rule(extract_context) + analyst_card_hint(extract_context)
    witnessed_hint = _witnessed_prompt_block(extract_context)
    travel_hint = _travel_already_applied_hint(extract_context)
    vitals_hint = ""
    committed = (
        extract_context.get("_turn_vitals_committed")
        if isinstance(extract_context, dict)
        else None
    )
    if isinstance(committed, dict) and committed and not social_turn:
        vitals_hint = (
            "\nPYTHON VITALS: Combat math already committed this turn for "
            f"{committed}. Emit vitals_delta for those entity/kind pairs only for "
            "additional prose injury beyond combat resolution.\n"
        )

    # A note with the wrong pronoun would come back to the narrator as a memory.
    from engine.pronouns import pronoun_line

    pronoun_hint = pronoun_line(extract_context, message, extra=roster or [])
    pronoun_hint = f"\n{pronoun_hint} Use these in every value you write.\n" if pronoun_hint else ""

    # Bytes before ``Message:`` are the prefix-cache head. Per-turn hints
    # and the material empty-extract nudge stay in the volatile tail.
    # Types, keys, and time_skip shape live in the JSON schema, not here.
    prompt = f"""Extract durable world-state deltas as {{"changes":[...]}}.
{mood_rule}
{relations_block}{epistemic_block}{roster_line}{world_line}{object_line}{witness_line}{agenda_line}{storyline_block}
Known Schema:
{schema_info}
Message: {message}
{pronoun_hint}{ledger_hint}{witnessed_hint}{travel_hint}{vitals_hint}{intent_block}{retry_block}
{example_note}"""

    from engine.model_context import fit_task_user_prompt

    prompt, _fit = fit_task_user_prompt(prompt, "analyst", system_text=system)
    return system, prompt, _fit if isinstance(_fit, dict) else {}


def _extraction_was_cut(status: str, completion_tokens: Any, cap: int) -> bool:
    """True when the provider stopped because the completion budget ran out."""
    text = str(status or "")
    if text == "length" or '"finish_reason": "length"' in text or '"finish_reason":"length"' in text:
        return True
    try:
        used = int(completion_tokens or 0)
        ceiling = int(cap)
    except (TypeError, ValueError):
        return False
    return ceiling > 0 and used >= ceiling


def run_extractor(
    message: str,
    relevant_db_state: str,
    ask_fn: Callable,
    *,
    roster: Optional[List[str]] = None,
    witnesses: Optional[List[str]] = None,
    intent_plan: str = "",
    extraction_mode: str = "combat",
    world_roster: Optional[List[str]] = None,
    scene_objects: Optional[List[str]] = None,
    retry_feedback: str = "",
    extract_debug: Optional[Dict[str, Any]] = None,
    active_agendas: Optional[List[Dict[str, str]]] = None,
    schema_context: Optional[Any] = None,
    user_input: str = "",
    narration: str = "",
    extract_context: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    system, prompt, _fit = build_extractor_prompt(
        message,
        relevant_db_state,
        roster=roster,
        witnesses=witnesses,
        intent_plan=intent_plan,
        extraction_mode=extraction_mode,
        world_roster=world_roster,
        scene_objects=scene_objects,
        retry_feedback=retry_feedback,
        active_agendas=active_agendas,
        user_input=user_input,
        narration=narration,
        extract_context=extract_context,
    )
    mode = str(extraction_mode or "combat").strip().lower()

    from engine.analyst.schema_context import analyst_extraction_schema_for_turn

    extract_schema = analyst_extraction_schema_for_turn(
        extraction_mode=mode,
        schema_context=schema_context,
    )
    db_data: Dict[str, Any] = {}
    try:
        db_data = json.loads(relevant_db_state)
    except (json.JSONDecodeError, TypeError, ValueError):
        db_data = {}
    from engine.llm_router import ANALYST_COMPLETION_WHEN_UNCAPPED

    known_entities = [
        *(roster or []),
        *(world_roster or []),
        *(witnesses or []),
        *(scene_objects or []),
    ]
    try:
        known_entities.extend(json.loads(relevant_db_state).keys())
    except (json.JSONDecodeError, ValueError, AttributeError, TypeError):
        pass
    overflow: List[Dict[str, Any]] = []
    drop_reasons: List[Dict[str, Any]] = []
    response = ""
    status = ""
    parsed = None
    claimed = None
    json_only_retry = (
        "Return one JSON object only. No prose, no commentary, no markdown fences."
    )
    for attempt in (1, 2):
        attempt_feedback = retry_feedback
        if attempt == 2:
            prior = str(retry_feedback or "").strip()
            attempt_feedback = f"{prior}\n{json_only_retry}".strip() if prior else json_only_retry
            system, prompt, _fit = build_extractor_prompt(
                message,
                relevant_db_state,
                roster=roster,
                witnesses=witnesses,
                intent_plan=intent_plan,
                extraction_mode=extraction_mode,
                world_roster=world_roster,
                scene_objects=scene_objects,
                retry_feedback=attempt_feedback,
                active_agendas=active_agendas,
                user_input=user_input,
                narration=narration,
                extract_context=extract_context,
            )
        ask_kw = analyst_structured_kwargs(extraction_mode=mode, schema=extract_schema)
        if attempt == 2:
            ask_kw = {
                key: value
                for key, value in ask_kw.items()
                if key not in ("json_schema", "json_schema_name", "json_schema_strict")
            }
        response, _p_tok, c_tok, status = ask_fn(
            prompt,
            system,
            temperature=0.2,
            **ask_kw,
        )
        overflow = []
        drop_reasons = []
        parse_ctx = dict(extract_context) if isinstance(extract_context, dict) else {}
        if not str(parse_ctx.get("_analyst_message") or "").strip():
            parse_ctx["_analyst_message"] = str(message or "")
        parsed = parse_analyst_extraction(
            response,
            known_entities=known_entities,
            db_state=db_data if isinstance(db_data, dict) else None,
            social_mode=(mode == "social"),
            context=parse_ctx,
            overflow_out=overflow,
            drop_reasons_out=drop_reasons,
        )
        claimed = _analyst_raw_claimed_changes(response)
        cut = _extraction_was_cut(status, c_tok, ANALYST_COMPLETION_WHEN_UNCAPPED)
        # parse_analyst_extraction returns [] for both empty success and bad
        # JSON, so usable success is: items kept, claimed 0, or intentional
        # no-delta prose. Truncated mid-object has claimed=None.
        usable = bool(parsed) or claimed == 0 or (
            claimed is None and _response_is_no_delta_prose(response)
        )
        # Some providers omit finish_reason=length but still stop at the cap;
        # near-cap + unusable JSON is the same class of failure.
        near_cap = False
        try:
            near_cap = int(c_tok or 0) >= int(ANALYST_COMPLETION_WHEN_UNCAPPED * 0.95)
        except (TypeError, ValueError):
            near_cap = False
        truncated = cut or ((not usable) and near_cap)
        unparseable = claimed is None and not _response_is_no_delta_prose(response)
        if usable or attempt == 2:
            break
        # Valid JSON whose changes were all rejected is not a parse failure.
        if not truncated and not unparseable:
            break
        logging.getLogger(__name__).info(
            "Analyst extraction was unusable%s; retrying once as JSON only",
            " at the completion cap" if truncated else "",
        )
    if parsed:
        parse_kind = "ok"
    elif claimed is None and _response_is_no_delta_prose(response):
        parse_kind = "empty"
        claimed = 0
    elif claimed is None:
        parse_kind = "invalid_json"
    elif claimed == 0:
        parse_kind = "empty"
    else:
        parse_kind = "rejected"
    if extract_debug is not None:
        extract_debug["parse"] = parse_kind
        extract_debug["claimed"] = claimed
        extract_debug["archive_overflow"] = overflow
        extract_debug["drop_reasons"] = drop_reasons
        extract_debug["analyst_prompt_pack"] = _fit
        extract_debug["schema_mode"] = mode
        extract_debug["schema_dynamic"] = schema_context is not None
        try:
            from engine.prompt_prefix_cache import parse_cache_status

            cache = parse_cache_status(str(status or ""))
            if cache:
                extract_debug["cache_telemetry"] = cache
        except Exception:
            pass
        if str(os.environ.get("ANALYST_LOG_RAW") or "").strip() in ("1", "true", "yes"):
            from engine.secrets import redact_invent_bodies_in_text

            raw = redact_invent_bodies_in_text(str(response or ""))
            extract_debug["raw_response_preview"] = raw[:8000]
    if not parsed:
        if parse_kind == "invalid_json":
            logging.getLogger(__name__).warning(
                "Extraction validation failed: analyst response was not valid JSON"
            )
        elif parse_kind == "rejected":
            logging.getLogger(__name__).warning(
                "Extraction normalization rejected %d proposed change(s) "
                "(not applied — status will report rejected, not empty)",
                claimed,
            )
        # empty ? intentional {"changes": []}; stay quiet
    return parsed
