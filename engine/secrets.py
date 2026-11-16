"""Authored secrets with audiences — intent-only by default.

Witnesses mean who was on the roster. Secrets mean who is allowed to know a body
of text. Session discoveries are a small ledger on context and rewind with checkpoints.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

SECRET_DISCOVERIES_KEY = "_secret_discoveries"
WORLD_AUDIENCE = "world"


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
    return rows


def secrets_for_character(
    context: Optional[dict],
    character: Optional[dict],
) -> List[Dict[str, Any]]:
    discoveries = discoveries_from_context(context)
    return [
        secret
        for secret in authored_secrets(context)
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
    for secret in authored_secrets(context):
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


def format_secret_lines(
    secrets: List[Dict[str, Any]],
    *,
    heading: str,
    token_by_id: Optional[Dict[str, str]] = None,
) -> str:
    lines = []
    tokens = token_by_id or {}
    for secret in secrets:
        body = str(secret.get("body") or "").strip().replace("\n", " ")
        if not body:
            continue
        sid = str(secret.get("id") or "").strip()
        token = str(tokens.get(sid) or "").strip()
        prefix = f"[{token}] " if token else ""
        lines.append(f"- {prefix}{body}")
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


def narrator_secret_lines(context: dict) -> str:
    """Known bodies plus a hide-brief grouped by who shares each locked fact.

    Player or ``world`` audience bodies stay under Known secrets. Several
    scene NPCs can share one secret; the brief names that group, not one
    holder per line. No bodies.
    """
    from engine.context.runtime import is_session_player

    player = session_player_character(context)
    discoveries = discoveries_from_context(context)
    known: List[Dict[str, Any]] = []
    # One brief per in-scene holder set (several secrets, same people → one line).
    holder_groups: Dict[frozenset, List[str]] = {}
    for secret in authored_secrets(context):
        audiences = effective_audiences(secret, discoveries)
        player_knows = is_world_audience(audiences) or character_is_audience(
            secret, player, discoveries=discoveries
        )
        if player_knows:
            known.append(secret)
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
    known_text = format_secret_lines(known, heading="Known secrets")
    if known_text:
        parts.append(known_text)
    if holder_groups:
        lines = ["**Guarded secrets:**"]
        for holders in holder_groups.values():
            who = _join_person_names(holders)
            if len(holders) == 1:
                lines.append(
                    f"- {who} knows a private fact the player does not."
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
    for secret in authored_secrets(context):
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
            (row for row in authored_secrets(context) if str(row.get("id") or "") == canon),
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
    for secret in authored_secrets(context):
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
                    if float(rel.get("strength") or 0) >= minimum:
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
    for secret in authored_secrets(context):
        if not _reveal_conditions_met(secret, context):
            continue
        if record_discovery(context, secret["id"], player_name):
            unlocked.append(str(secret["id"]))
    return unlocked
