"""Authored secrets with audiences — intent-only by default.

Witnesses mean who was on the roster. Secrets mean who is allowed to know a body
of text. Session discoveries are a small ledger on context and rewind with checkpoints.

Session-invented secrets live on ``context["_session_secrets"]``. They are not
written back to ``worlds/<id>/secrets.json``. The same audience firewall applies:
the shared narrator gets a hide-brief until the player is an audience.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, Iterable, List, Optional

SECRET_DISCOVERIES_KEY = "_secret_discoveries"
SESSION_SECRETS_KEY = "_session_secrets"
# ``{id, who}`` for the one secret somebody tells in this reply. See ``engine/secret_telling.py``.
TELLING_NOW_KEY = "_secret_told_now"
SESSION_SECRET_PREFIX = "sess_"
MAX_LIVE_SESSION_SECRETS = 3
_SESSION_BODY_MIN = 12
_SESSION_BODY_MAX = 280
_SESSION_BODY_MAX_WORDS = 32
WORLD_AUDIENCE = "world"
_SENTENCE_END_RE = re.compile(r"[.!?]+(?:\s+|$)")


def session_secret_key(text: Any) -> str:
    """Punctuation-insensitive key so a spoken cipher matches its restatement."""
    folded = " ".join(str(text or "").casefold().split())
    return "".join(ch for ch in folded if ch.isalnum())


def normalize_audience_token(raw: Any) -> str:
    return str(raw or "").strip()


def normalize_audiences(raw: Any) -> List[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = [p.strip() for p in raw.replace(";", ",").split(",")]
        tokens = parts
    elif isinstance(raw, (list, tuple)):
        tokens = list(raw)
    else:
        tokens = [raw]
    seen: set[str] = set()
    out: List[str] = []
    for token in tokens:
        name = normalize_audience_token(token)
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(name)
    return out


def normalize_reveal(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict) or not raw:
        return None
    out: Dict[str, Any] = {}
    flags = raw.get("flags")
    if isinstance(flags, str):
        flags = [p.strip() for p in flags.split(",") if p.strip()]
    if isinstance(flags, list):
        cleaned = [str(f).strip() for f in flags if str(f).strip()]
        if cleaned:
            out["flags"] = cleaned
    visited = raw.get("visited")
    if isinstance(visited, str):
        visited = [visited]
    if isinstance(visited, list):
        cleaned = [str(v).strip() for v in visited if str(v).strip()]
        if cleaned:
            out["visited"] = cleaned
    trust = raw.get("trust")
    if isinstance(trust, dict):
        target = str(trust.get("target") or trust.get("entity") or "").strip()
        try:
            minimum = float(trust.get("min") if trust.get("min") is not None else trust.get("minimum") or 0)
        except (TypeError, ValueError):
            minimum = 0.0
        if target:
            out["trust"] = {"target": target, "min": minimum}
    return out or None


def normalize_secret(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    sid = str(raw.get("id") or raw.get("secret_id") or "").strip()
    body = str(raw.get("body") or raw.get("text") or raw.get("content") or "").strip()
    if not sid or not body:
        return None
    secret: Dict[str, Any] = {
        "id": sid,
        "body": body,
        "audiences": normalize_audiences(raw.get("audiences") or raw.get("audience")),
    }
    reveal = normalize_reveal(raw.get("reveal"))
    if reveal:
        secret["reveal"] = reveal
    return secret


def normalize_secrets_list(raw: Any) -> List[Dict[str, Any]]:
    if isinstance(raw, dict) and isinstance(raw.get("secrets"), list):
        raw = raw["secrets"]
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for row in raw:
        secret = normalize_secret(row)
        if not secret:
            continue
        key = secret["id"].lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(secret)
    return out


def discoveries_from_context(context: Optional[dict]) -> Dict[str, List[str]]:
    if not isinstance(context, dict):
        return {}
    raw = context.get(SECRET_DISCOVERIES_KEY)
    if not isinstance(raw, dict):
        return {}
    out: Dict[str, List[str]] = {}
    for sid, audiences in raw.items():
        key = str(sid or "").strip()
        if not key:
            continue
        names = normalize_audiences(audiences)
        if names:
            out[key] = names
    return out


def set_discoveries(context: dict, discoveries: Dict[str, List[str]]) -> None:
    context[SECRET_DISCOVERIES_KEY] = {
        str(sid): list(audiences)
        for sid, audiences in (discoveries or {}).items()
        if str(sid).strip()
    }


def record_discovery(context: dict, secret_id: str, audience: str) -> bool:
    sid = str(secret_id or "").strip()
    token = normalize_audience_token(audience)
    if not sid or not token:
        return False
    discoveries = discoveries_from_context(context)
    current = list(discoveries.get(sid) or [])
    if any(a.lower() == token.lower() for a in current):
        return False
    current.append(token)
    discoveries[sid] = current
    set_discoveries(context, discoveries)
    return True


def revoke_discovery(context: dict, secret_id: str, audience: str = "") -> bool:
    """Remove a session discovery (optionally for one audience)."""
    sid = str(secret_id or "").strip()
    if not sid or not isinstance(context, dict):
        return False
    discoveries = discoveries_from_context(context)
    if sid not in discoveries:
        return False
    token = normalize_audience_token(audience)
    if not token:
        discoveries.pop(sid, None)
        set_discoveries(context, discoveries)
        return True
    current = [a for a in (discoveries.get(sid) or []) if str(a).strip().lower() != token.lower()]
    if not current:
        discoveries.pop(sid, None)
    else:
        discoveries[sid] = current
    set_discoveries(context, discoveries)
    return True


def _character_tokens(character: Optional[dict]) -> List[str]:
    if not isinstance(character, dict):
        return []
    tokens = [
        character.get("character_id"),
        character.get("char_key"),
        character.get("name"),
    ]
    return [str(t).strip() for t in tokens if str(t or "").strip()]


def token_matches_character(token: str, character: Optional[dict]) -> bool:
    needle = normalize_audience_token(token).lower()
    if not needle or needle == WORLD_AUDIENCE:
        return False
    return any(cand.lower() == needle for cand in _character_tokens(character))


def effective_audiences(secret: Dict[str, Any], discoveries: Dict[str, List[str]]) -> List[str]:
    authored = list(secret.get("audiences") or [])
    extra = list(discoveries.get(str(secret.get("id") or "")) or [])
    return normalize_audiences(authored + extra)


def is_world_audience(audiences: Iterable[str]) -> bool:
    return any(str(a).strip().lower() == WORLD_AUDIENCE for a in audiences or [])


def character_is_audience(
    secret: Dict[str, Any],
    character: Optional[dict],
    *,
    discoveries: Optional[Dict[str, List[str]]] = None,
) -> bool:
    audiences = effective_audiences(secret, discoveries or {})
    if is_world_audience(audiences):
        return True
    return any(token_matches_character(token, character) for token in audiences)


def authored_secrets(context: Optional[dict]) -> List[Dict[str, Any]]:
    if not isinstance(context, dict):
        return []
    sm = context.get("state_manager")
    rows: List[Dict[str, Any]] = []
    seen: set[str] = set()

    def _add(raw: Any) -> None:
        for secret in normalize_secrets_list(raw):
            key = secret["id"].lower()
            if key in seen:
                continue
            seen.add(key)
            rows.append(secret)

    _add(getattr(sm, "secrets", None) if sm is not None else None)
    chars = getattr(sm, "characters", None) if sm is not None else None
    if isinstance(chars, dict):
        for data in chars.values():
            if isinstance(data, dict):
                _add(data.get("secrets"))
    for char in context.get("characters") or []:
        if isinstance(char, dict):
            _add(char.get("secrets"))
    from engine.factions import expand_audiences

    for secret in rows:
        secret["audiences"] = expand_audiences(context, secret["audiences"])
    return rows


def session_secrets(context: Optional[dict]) -> List[Dict[str, Any]]:
    """Invented secrets stored on this chat. Authored ids are ignored."""
    if not isinstance(context, dict):
        return []
    raw = context.get(SESSION_SECRETS_KEY)
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for row in raw:
        secret = normalize_secret(row)
        if not secret:
            continue
        sid = str(secret.get("id") or "")
        if not sid.lower().startswith(SESSION_SECRET_PREFIX):
            continue
        key = sid.lower()
        if key in seen:
            continue
        seen.add(key)
        about = str((row or {}).get("about") or "").strip() if isinstance(row, dict) else ""
        if about:
            secret["about"] = about
        secret.pop("reveal", None)
        out.append(secret)
        if len(out) >= MAX_LIVE_SESSION_SECRETS:
            break
    return out


def set_session_secrets(context: dict, rows: List[Dict[str, Any]]) -> None:
    context[SESSION_SECRETS_KEY] = session_secrets({SESSION_SECRETS_KEY: list(rows or [])})


def live_secrets(context: Optional[dict]) -> List[Dict[str, Any]]:
    """Authored secrets plus this chat's invented ones. Authored ids win."""
    rows = authored_secrets(context)
    seen = {str(secret.get("id") or "").lower() for secret in rows}
    for secret in session_secrets(context):
        key = str(secret.get("id") or "").lower()
        if not key or key in seen:
            continue
        seen.add(key)
        rows.append(secret)
    return rows


def _clean_secret_body(raw: Any) -> str:
    return " ".join(str(raw or "").split())


def session_secret_body_is_dialogue(text: Any) -> bool:
    """True when the body is a spoken paragraph rather than one secret fact."""
    cleaned = _clean_secret_body(text)
    if len(cleaned.split()) > _SESSION_BODY_MAX_WORDS:
        return True
    return len(_SENTENCE_END_RE.findall(cleaned)) > 1


def _is_player_character(context: dict, char: Optional[dict]) -> bool:
    if not isinstance(char, dict):
        return False
    from engine.context.runtime import is_session_player

    return bool(is_session_player(char, context))


def _character_for_token(context: dict, token: str) -> Optional[dict]:
    for char in context.get("characters") or []:
        if isinstance(char, dict) and token_matches_character(token, char):
            return char
    # A secret can be about someone who is not in the present cast.
    sm = context.get("state_manager")
    roster = getattr(sm, "characters", None) if sm is not None else None
    if not isinstance(roster, dict):
        return None
    needle = normalize_audience_token(token).lower()
    if not needle or needle == WORLD_AUDIENCE:
        return None
    for key, record in roster.items():
        if not isinstance(record, dict):
            continue
        row = dict(record)
        if not str(row.get("character_id") or "").strip():
            row["character_id"] = str(key or "").strip()
        if str(key or "").strip().lower() == needle or token_matches_character(token, row):
            if not str(row.get("name") or "").strip():
                row["name"] = str(key or "").strip()
            return row
    return None


def _is_player_token(context: dict, token: str) -> bool:
    raw = normalize_audience_token(token)
    if not raw:
        return False
    if raw.lower() in {"player", "user", "pc"}:
        return True
    if token_matches_character(raw, session_player_character(context)):
        return True
    found = _character_for_token(context, raw)
    return bool(found and _is_player_character(context, found))


def _body_rewrites_player(body: str, context: dict) -> bool:
    """True when the fact leads with the player — backstory or motive, not a world fact."""
    player = session_player_character(context)
    low = body.casefold()
    for token in _character_tokens(player):
        name = token.casefold()
        if len(name) < 2:
            continue
        if low.startswith(name + " ") or low.startswith(name + "'") or low.startswith(name + "’"):
            return True
    return False


def _mint_session_secret_id(body: str, about: str, taken: set[str]) -> str:
    digest = hashlib.sha256(f"{about.casefold()}\n{body.casefold()}".encode("utf-8")).hexdigest()[:10]
    base = f"{SESSION_SECRET_PREFIX}{digest}"
    sid = base
    n = 2
    while sid.casefold() in taken:
        sid = f"{base}_{n}"
        n += 1
    return sid


def store_invented_secret(
    context: dict,
    *,
    body: Any,
    about: Any,
    audiences: Any = None,
) -> Dict[str, Any]:
    """Store one Analyst proposal. Rejects player backstory and growth past the cap.

    The player is never a stored audience. Naming them records a discovery
    (they were told). Otherwise the fact stays on its NPC holders.
    """
    if not isinstance(context, dict):
        return {"ok": False, "flag": "no_context"}
    text = _clean_secret_body(body)
    if len(text) < _SESSION_BODY_MIN:
        return {"ok": False, "flag": "body_too_short"}
    if len(text) > _SESSION_BODY_MAX:
        return {"ok": False, "flag": "body_too_long"}
    if _body_rewrites_player(text, context):
        return {"ok": False, "flag": "player_subject"}

    raw_about = str(about or "").strip()
    about_char: Optional[dict] = None
    if not raw_about:
        return {"ok": False, "flag": "unknown_subject"}
    if raw_about.casefold() == WORLD_AUDIENCE:
        about_canon = WORLD_AUDIENCE
    elif _is_player_token(context, raw_about):
        return {"ok": False, "flag": "player_subject"}
    else:
        about_char = _character_for_token(context, raw_about)
        if about_char is None or _is_player_character(context, about_char):
            return {"ok": False, "flag": "unknown_subject" if about_char is None else "player_subject"}
        about_canon = str(about_char.get("name") or "").strip()
        if not about_canon:
            return {"ok": False, "flag": "unknown_subject"}

    text_key = session_secret_key(text)
    for secret in authored_secrets(context):
        authored = str(secret.get("body") or "")
        if authored.casefold() == text.casefold() or (
            len(text_key) >= 12 and session_secret_key(authored) == text_key
        ):
            return {"ok": False, "flag": "already_authored"}

    reveal_player = False
    holders: List[str] = []
    seen_holders: set[str] = set()
    for token in normalize_audiences(audiences):
        if token.casefold() == WORLD_AUDIENCE:
            continue
        if _is_player_token(context, token):
            reveal_player = True
            continue
        char = _character_for_token(context, token)
        if char is None:
            continue
        if _is_player_character(context, char):
            reveal_player = True
            continue
        name = str(char.get("name") or "").strip()
        if not name or name.casefold() in seen_holders:
            continue
        seen_holders.add(name.casefold())
        holders.append(name)
    if not holders and about_char is not None:
        holders.append(about_canon)
    if not holders and not reveal_player:
        return {"ok": False, "flag": "no_holder"}

    existing = next(
        (
            row
            for row in session_secrets(context)
            if str(row.get("body") or "").casefold() == text.casefold()
            or (len(text_key) >= 12 and session_secret_key(row.get("body")) == text_key)
        ),
        None,
    )
    if existing is not None:
        sid = str(existing.get("id") or "")
        if reveal_player:
            player_name = str((session_player_character(context) or {}).get("name") or "").strip()
            if player_name:
                record_discovery(context, sid, player_name)
        return {"ok": True, "id": sid, "created": False}

    if session_secret_body_is_dialogue(text):
        return {"ok": False, "flag": "dialogue_body"}

    if len(session_secrets(context)) >= MAX_LIVE_SESSION_SECRETS:
        return {"ok": False, "flag": "session_secret_cap"}

    taken = {str(row.get("id") or "").casefold() for row in authored_secrets(context)}
    taken.update(str(row.get("id") or "").casefold() for row in session_secrets(context))
    sid = _mint_session_secret_id(text, about_canon, taken)
    stored = {
        "id": sid,
        "body": text,
        "audiences": list(holders),
        "about": about_canon,
    }
    set_session_secrets(context, session_secrets(context) + [stored])
    if reveal_player:
        player_name = str((session_player_character(context) or {}).get("name") or "").strip()
        if player_name:
            record_discovery(context, sid, player_name)
    return {"ok": True, "id": sid, "created": True}


def scrub_invented_secret_extraction(ext: Any) -> None:
    """Drop invented-secret prose from an extraction row before it is logged or returned."""
    if not isinstance(ext, dict):
        return
    if str(ext.get("type") or "").strip().lower() != "secret_invent":
        return
    for key in ("body", "text", "content", "secret", "about", "audiences", "audience"):
        ext.pop(key, None)


_JSON_BODY_FIELD = re.compile(r'("body"\s*:\s*")((?:\\.|[^"\\])*)(")')


def redact_invent_bodies_in_text(text: str) -> str:
    """Blank JSON ``body`` fields in an analyst debug preview."""
    return _JSON_BODY_FIELD.sub(r"\1\3", str(text or ""))


def seal_invented_secret_leaks(
    context: Optional[dict],
    results: Optional[List[Any]] = None,
    debug: Optional[dict] = None,
) -> None:
    """Strip invented bodies from pipeline rows and analyst debug text."""
    batches: List[List[Any]] = []
    if isinstance(results, list):
        batches.append(results)
    if isinstance(context, dict):
        last = context.get("_last_analyst_extractions")
        if isinstance(last, list):
            batches.append(last)
    if isinstance(debug, dict):
        overflow = debug.get("archive_overflow")
        if isinstance(overflow, list):
            batches.append(overflow)
        for key in ("raw_response_preview", "raw_response_preview_before_retry"):
            raw = debug.get(key)
            if isinstance(raw, str) and raw:
                debug[key] = redact_invent_bodies_in_text(raw)
    for batch in batches:
        for row in batch:
            scrub_invented_secret_extraction(row)


def secrets_for_character(
    context: Optional[dict],
    character: Optional[dict],
) -> List[Dict[str, Any]]:
    discoveries = discoveries_from_context(context)
    return [
        secret
        for secret in live_secrets(context)
        if character_is_audience(secret, character, discoveries=discoveries)
    ]


def session_player_character(context: Optional[dict]) -> Optional[dict]:
    if not isinstance(context, dict):
        return None
    from engine.context.runtime import is_session_player

    for char in context.get("characters") or []:
        if isinstance(char, dict) and is_session_player(char, context):
            return char
    return None


_REDACT_MIN_BODY = 12


def redact_secret_bodies(text: str, context: Optional[dict]) -> str:
    """Strip authored secret bodies from narrator-facing card text.

    Intent keeps the holder's copy. Exact body match only — paraphrases in
    psychology are authoring, not a second secrets table.
    """
    raw = str(text or "")
    if not raw or not isinstance(context, dict):
        return raw
    out = raw
    for secret in live_secrets(context):
        body = str(secret.get("body") or "").strip()
        if len(body) < _REDACT_MIN_BODY:
            continue
        pattern = re.compile(re.escape(body), re.IGNORECASE)
        out = pattern.sub("", out)
    return re.sub(r"[ \t]{2,}", " ", out).strip()


def match_secret_id_from_text(context: Optional[dict], text: str) -> Optional[str]:
    """Clerk match: one authored body inside the quote/narration."""
    blob = str(text or "").lower()
    if len(blob) < _REDACT_MIN_BODY or not isinstance(context, dict):
        return None
    hits: List[str] = []
    for secret in authored_secrets(context):
        body = str(secret.get("body") or "").strip().lower()
        sid = str(secret.get("id") or "").strip()
        if not sid or len(body) < _REDACT_MIN_BODY:
            continue
        if body in blob:
            hits.append(sid)
    if len(hits) == 1:
        return hits[0]
    return None


def overheard_secrets(context: Optional[dict]) -> List[Dict[str, Any]]:
    """Secrets the player knows and somebody on stage does not: the only ones a reply can pass on.

    The narrator is never shown the others, so nothing in its prose can reveal them.
    ``apply_intent_discloses``, trust and flags open those before the reply is written.
    """
    from engine.context.runtime import is_session_player

    player = session_player_character(context)
    if not player or not isinstance(context, dict):
        return []
    discoveries = discoveries_from_context(context)
    others = [c for c in context.get("characters") or [] if isinstance(c, dict) and not is_session_player(c, context)]
    return [
        secret
        for secret in live_secrets(context)
        if not is_world_audience(effective_audiences(secret, discoveries))
        and character_is_audience(secret, player, discoveries=discoveries)
        and any(not character_is_audience(secret, char, discoveries=discoveries) for char in others)
    ]


def secret_was_shown(context: Optional[dict], secret_id: str, *texts: str) -> bool:
    """Whether this turn could have told somebody the secret: the player knows it, or its words were used."""
    sid = str(secret_id or "").strip()
    if not sid or not isinstance(context, dict):
        return False
    secret = next((row for row in live_secrets(context) if str(row.get("id") or "") == sid), None)
    if secret is None:
        return False
    body = str(secret.get("body") or "").strip().casefold()
    if len(body) >= _REDACT_MIN_BODY and body in "\n".join(str(t or "") for t in texts).casefold():
        return True
    discoveries = discoveries_from_context(context)
    return is_world_audience(effective_audiences(secret, discoveries)) or character_is_audience(
        secret, session_player_character(context), discoveries=discoveries
    )


def format_secret_lines(
    secrets: List[Dict[str, Any]],
    *,
    heading: str,
    token_by_id: Optional[Dict[str, str]] = None,
    note_by_id: Optional[Dict[str, str]] = None,
) -> str:
    lines = []
    tokens = token_by_id or {}
    notes = note_by_id or {}
    for secret in secrets:
        body = str(secret.get("body") or "").strip().replace("\n", " ")
        if not body:
            continue
        sid = str(secret.get("id") or "").strip()
        token = str(tokens.get(sid) or "").strip()
        prefix = f"[{token}] " if token else ""
        note = str(notes.get(sid) or "").strip()
        lines.append(f"- {prefix}{body}{f' ({note})' if note else ''}")
    if not lines:
        return ""
    return f"**{heading}:**\n" + "\n".join(lines)


def intent_secret_lines_for_npc(context: dict, npc: Optional[dict]) -> str:
    secrets = secrets_for_character(context, npc)
    return format_secret_lines(secrets, heading="Private knowledge")


def _join_person_names(names: List[str]) -> str:
    cleaned = [str(n).strip() for n in names if str(n or "").strip()]
    if not cleaned:
        return "Someone"
    if len(cleaned) == 1:
        return cleaned[0]
    if len(cleaned) == 2:
        return f"{cleaned[0]} and {cleaned[1]}"
    return f"{', '.join(cleaned[:-1])}, and {cleaned[-1]}"


def _who_knows_note(
    secret: Dict[str, Any],
    context: dict,
    player: Optional[dict],
    discoveries: Dict[str, List[str]],
) -> str:
    """Who on stage was told a secret the player knows, and who was not."""
    from engine.context.runtime import is_session_player

    told = [str((player or {}).get("name") or "").strip()]
    not_told: List[str] = []
    for char in context.get("characters") or []:
        if not isinstance(char, dict) or is_session_player(char, context):
            continue
        name = str(char.get("name") or "").strip()
        if not name or name in told or name in not_told:
            continue
        knows = character_is_audience(secret, char, discoveries=discoveries)
        (told if knows else not_told).append(name)
    told = [name for name in told if name]
    parts = [f"known here to {_join_person_names(told)}"] if told else []
    if not_told:
        parts.append(f"{_join_person_names(not_told)} must not know or mention it")
    return "; ".join(parts)


def narrator_secret_lines(context: dict) -> str:
    """Known bodies plus a hide-brief grouped by who shares each locked fact.

    Player or ``world`` audience bodies stay under Known secrets. Each one says
    who on stage knows it and who does not, unless the whole world does. Several
    scene NPCs can share one secret; the brief names that group, not one
    holder per line. No bodies.
    """
    from engine.context.runtime import is_session_player

    player = session_player_character(context)
    discoveries = discoveries_from_context(context)
    known: List[Dict[str, Any]] = []
    known_notes: Dict[str, str] = {}
    # One brief per in-scene holder set (several secrets, same people → one line).
    holder_groups: Dict[frozenset, List[str]] = {}
    now = context.get(TELLING_NOW_KEY) if isinstance(context.get(TELLING_NOW_KEY), dict) else {}
    told_now = ""
    for secret in live_secrets(context):
        if now and secret["id"] == now.get("id"):
            told_now = " ".join(str(secret["body"]).split())
            continue
        audiences = effective_audiences(secret, discoveries)
        player_knows = is_world_audience(audiences) or character_is_audience(
            secret, player, discoveries=discoveries
        )
        if player_knows:
            known.append(secret)
            if not is_world_audience(audiences):
                known_notes[str(secret.get("id") or "").strip()] = _who_knows_note(
                    secret, context, player, discoveries
                )
            continue
        holders: List[str] = []
        seen_names: set[str] = set()
        for char in context.get("characters") or []:
            if not isinstance(char, dict) or is_session_player(char, context):
                continue
            if not character_is_audience(secret, char, discoveries=discoveries):
                continue
            name = str(char.get("name") or "").strip()
            if not name or name.lower() in seen_names:
                continue
            seen_names.add(name.lower())
            holders.append(name)
        if not holders:
            continue
        key = frozenset(seen_names)
        holder_groups.setdefault(key, holders)
    parts: List[str] = []
    if told_now:
        listener = str((player or {}).get("name") or "the player").strip()
        parts.append(
            f"**Told in this reply:**\n- {now['who']} tells {listener} this, now: {told_now}\n"
            f"- Write {now['who']} saying it, in their own voice and manner. They may be slow or unwilling about it, "
            f"but by the end of this reply {listener} has heard the fact itself. {now['who']} adds nothing they could not know."
        )
    known_text = format_secret_lines(known, heading="Known secrets", note_by_id=known_notes)
    if known_text:
        parts.append(known_text)
    if holder_groups:
        lines = ["**Guarded secrets:**"]
        for holders in holder_groups.values():
            who = _join_person_names(holders)
            if len(holders) == 1:
                lines.append(
                    f"- {who} knows {'another' if told_now and who == now.get('who') else 'a'} private fact the player does not."
                )
            else:
                lines.append(
                    f"- {who} share a private fact the player does not."
                )
            lines.append(
                "- They may deflect, stall, or get sharp to keep it. "
                "Do not state, hint at, or confirm the fact itself. "
                "Do not let anyone not named here act as if they know it exists."
            )
        parts.append("\n".join(lines))
    return "\n".join(parts)


def scene_has_unrevealed_holder_secret(context: Optional[dict]) -> bool:
    """True when a scene NPC holds a secret the player does not."""
    if not isinstance(context, dict):
        return False
    from engine.context.runtime import is_session_player

    player = session_player_character(context)
    discoveries = discoveries_from_context(context)
    for secret in live_secrets(context):
        audiences = effective_audiences(secret, discoveries)
        player_knows = is_world_audience(audiences) or character_is_audience(
            secret, player, discoveries=discoveries
        )
        if player_knows:
            continue
        for char in context.get("characters") or []:
            if not isinstance(char, dict) or is_session_player(char, context):
                continue
            if character_is_audience(secret, char, discoveries=discoveries):
                return True
    return False


def apply_intent_discloses(context: dict, parsed: Optional[dict]) -> List[str]:
    """Stamp the player as audience when a holder discloses a token this turn.

    Returns unlocked secret ids. Call before narrator prompt assembly so
    ``narrator_secret_lines`` can carry the body on the same tick.
    """
    if not isinstance(context, dict) or not isinstance(parsed, dict):
        return []
    player = session_player_character(context)
    player_name = str((player or {}).get("name") or "").strip()
    if not player_name:
        return []
    from engine.analyst.epistemic_context import authored_secret_id_map

    id_map = authored_secret_id_map(context)
    rows = parsed.get("actions")
    if not isinstance(rows, list):
        rows = [
            dec
            for key, dec in parsed.items()
            if key != "environment_event" and isinstance(dec, dict)
        ]
    unlocked: List[str] = []
    for dec in rows:
        if not isinstance(dec, dict):
            continue
        raw = str(dec.get("disclose") or "").strip()
        if not raw:
            continue
        canon = id_map.get(raw.lower())
        if not canon:
            continue
        actor = _character_for_intent_row(context, dec)
        if actor is None:
            continue
        secret = next(
            (row for row in live_secrets(context) if str(row.get("id") or "") == canon),
            None,
        )
        if not secret:
            continue
        if not character_is_audience(
            secret, actor, discoveries=discoveries_from_context(context)
        ):
            continue
        record_discovery(context, canon, player_name)
        if canon not in unlocked:
            unlocked.append(canon)
    return unlocked


def _character_for_intent_row(context: dict, dec: Dict[str, Any]) -> Optional[dict]:
    actor_id = str(dec.get("actor_id") or "").strip()
    actor_name = str(dec.get("actor_name") or "").strip()
    for char in context.get("characters") or []:
        if not isinstance(char, dict):
            continue
        if actor_id and token_matches_character(actor_id, char):
            return char
        if actor_name and token_matches_character(actor_name, char):
            return char
    return None


def visible_secrets_for_client(context: Optional[dict], character: Optional[dict]) -> List[Dict[str, str]]:
    """Secret bodies the player may see on this character detail sheet."""
    player = session_player_character(context)
    if not player or not isinstance(character, dict):
        return []
    discoveries = discoveries_from_context(context)
    player_sheet = any(token_matches_character(tok, character) for tok in _character_tokens(player))
    out: List[Dict[str, str]] = []
    for secret in live_secrets(context):
        if not character_is_audience(secret, player, discoveries=discoveries):
            continue
        audiences = effective_audiences(secret, discoveries)
        show_on_this_sheet = player_sheet or character_is_audience(
            secret, character, discoveries=discoveries
        )
        if is_world_audience(audiences) and not player_sheet:
            show_on_this_sheet = False
        if not show_on_this_sheet:
            continue
        out.append({"id": str(secret["id"]), "body": str(secret["body"])})
    return out


def record_knowledge_discovery(context: dict, attribute: str, entity: Any) -> bool:
    attr = str(attribute or "").strip()
    if not attr.lower().startswith("knowledge."):
        return False
    topic = attr.split(".", 1)[1].strip()
    if not topic:
        return False
    entity_name = str(entity or "").strip()
    if not entity_name:
        return False
    for secret in authored_secrets(context):
        if secret["id"].lower() == topic.lower():
            return record_discovery(context, secret["id"], entity_name)
    return False


def _context_flag_set(context: dict) -> set:
    flags = set()
    raw = context.get("flags")
    if isinstance(raw, dict):
        flags.update(str(k).strip().lower() for k, v in raw.items() if v and str(k).strip())
    elif isinstance(raw, (list, tuple)):
        flags.update(str(v).strip().lower() for v in raw if str(v).strip())
    world_state = str(context.get("world_state") or "").lower()
    if world_state:
        flags.add(world_state)
    return flags


def _tie_can_be_trust(rel: dict) -> bool:
    """A strong tie is not trust when it is hate, fear, suspicion, or nothing in particular."""
    from engine.relation_steps import QUIET_PREDICATE, predicate_is_hostile
    from engine.world_events.blocks import _pole

    kind = str(rel.get("predicate") or "").strip().lower()
    if kind == QUIET_PREDICATE or predicate_is_hostile(kind) or _pole(rel.get("valence")) == "neg":
        return False
    return not re.search(r"\b(?:dis|mis)trust|\bwary\b", kind.replace("_", " "))


def _reveal_conditions_met(secret: dict, context: dict) -> bool:
    reveal = secret.get("reveal")
    if not isinstance(reveal, dict) or not reveal:
        return False
    flags = reveal.get("flags") or []
    if flags:
        have = _context_flag_set(context)
        if any(str(f).strip().lower() in have for f in flags):
            return True
    visited = reveal.get("visited") or []
    if visited:
        scene = str(context.get("scene") or "").strip().lower()
        if any(str(v).strip().lower() == scene for v in visited):
            return True
    trust = reveal.get("trust")
    if isinstance(trust, dict) and trust.get("target"):
        player = session_player_character(context)
        subject = str((player or {}).get("name") or "").strip()
        target = str(trust.get("target") or "").strip()
        try:
            minimum = float(trust.get("min") or 0)
        except (TypeError, ValueError):
            minimum = 0.0
        if subject and target:
            try:
                from engine.memory_store import get_active_relations, resolve_memory_event_id

                sid = resolve_memory_event_id(context)
                for rel in get_active_relations(sid, context) or []:
                    if str(rel.get("subject") or "").strip().lower() != subject.lower():
                        continue
                    if str(rel.get("object") or "").strip().lower() != target.lower():
                        continue
                    if _tie_can_be_trust(rel) and float(rel.get("strength") or 0) >= minimum:
                        return True
            except Exception:
                return False
    return False


def tick_secret_reveals(context: dict) -> List[str]:
    if not isinstance(context, dict):
        return []
    player = session_player_character(context)
    player_name = str((player or {}).get("name") or "").strip()
    if not player_name:
        return []
    unlocked: List[str] = []
    for secret in live_secrets(context):
        if not _reveal_conditions_met(secret, context):
            continue
        if record_discovery(context, secret["id"], player_name):
            unlocked.append(str(secret["id"]))
    return unlocked
