"""NPC intent wire format: small fixed JSON, with legacy and line fallbacks.

Canonical in-memory plan stays
``{environment_event, "<Name>": {action, beat, target}}`` so technique
charging, narrator injection, and NCE prefetch do not change.

The model-facing contract is lighter than name-keyed nested objects:

    {"env":"","acts":[{"who":"Ren Carver","do":"dives","beat":"panic","at":"crate"}]}
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

_PLACEHOLDERS = frozenset({"", "...", "…", "none", "n/a", "null"})
_RESERVED = frozenset({"env", "environment_event", "acts", "plan", "npcs"})

_ENV_LINE = re.compile(r"^\s*ENV:\s*(.*)$", re.IGNORECASE)
_DO_LINE = re.compile(
    r"^\s*(?:-\s*)?(?P<who>.+?):\s*"
    r"(?:DO\s+(?P<do>.*?))?"
    r"(?:\s*\|\s*BEAT\s+(?P<beat>.*?))?"
    r"(?:\s*\|\s*AT\s+(?P<at>.*?))?"
    r"\s*$",
    re.IGNORECASE,
)
_PIPE_LINE = re.compile(
    r"^\s*(?P<who>[^|]+)\s*\|\s*(?P<do>[^|]*)"
    r"(?:\s*\|\s*(?P<beat>[^|]*))?"
    r"(?:\s*\|\s*(?P<at>[^|]*))?"
    r"\s*$"
)


def acting_npc_names(context: Optional[dict]) -> List[str]:
    from engine.combat_state import is_defeated
    from engine.context.runtime import is_session_player

    names: List[str] = []
    for char in (context or {}).get("characters") or []:
        if not isinstance(char, dict):
            continue
        if is_session_player(char, context):
            continue
        if is_defeated(char):
            continue
        name = str(char.get("name") or "").strip()
        if name:
            names.append(name)
    return names


def intent_schema(acting_names: Iterable[str]) -> Dict[str, Any]:
    """Fixed-shape JSON Schema. ``who`` is an enum of acting NPCs when known."""
    names = [str(n).strip() for n in acting_names if str(n or "").strip()]
    who_schema: Dict[str, Any] = {"type": "string"}
    if names:
        who_schema["enum"] = names
    act_item = {
        "type": "object",
        "properties": {
            "who": who_schema,
            "do": {"type": "string"},
            "beat": {"type": "string"},
            "at": {"type": "string"},
        },
        "required": ["who", "do", "beat", "at"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "env": {"type": "string"},
            "acts": {"type": "array", "items": act_item},
        },
        "required": ["env", "acts"],
        "additionalProperties": False,
    }


def intent_structured_kwargs(acting_names: Iterable[str]) -> Dict[str, Any]:
    return {
        "json_schema": intent_schema(acting_names),
        "json_schema_name": "npc_intent_plan",
        "json_schema_strict": True,
    }


def intent_json_template(acting_names: Iterable[str]) -> str:
    names = [str(n).strip() for n in acting_names if str(n or "").strip()]
    acting = ", ".join(names) if names else "(none — env only)"
    return (
        '{"env":"","acts":[{"who":"<acting name>","do":"...","beat":"...","at":"..."}]}\n'
        f"Acting (one row each; defeated NPCs cannot act): {acting}"
    )


def _blank(value: Any) -> bool:
    text = str(value or "").strip()
    return text.lower() in _PLACEHOLDERS


def _clean(value: Any) -> str:
    text = str(value or "").strip()
    return "" if _blank(text) else text


def _match_acting(name: str, acting_names: List[str]) -> Optional[str]:
    raw = str(name or "").strip()
    if not raw:
        return None
    if not acting_names:
        return raw
    low = raw.lower()
    for candidate in acting_names:
        if candidate.lower() == low:
            return candidate
    return None


def _row(action: str = "", beat: str = "", target: str = "") -> Dict[str, str]:
    return {
        "action": _clean(action),
        "beat": _clean(beat),
        "target": _clean(target),
    }


def _canonical(
    env: str,
    rows: Dict[str, Dict[str, str]],
) -> Dict[str, Any]:
    plan: Dict[str, Any] = {"environment_event": _clean(env)}
    for name, dec in rows.items():
        if not any(dec.get(k) for k in ("action", "beat", "target")):
            continue
        plan[name] = dec
    return plan


def _from_act_item(item: Any, acting_names: List[str]) -> Optional[Tuple[str, Dict[str, str]]]:
    if isinstance(item, dict):
        who = item.get("who") or item.get("name") or item.get("npc") or ""
        action = item.get("do") or item.get("action") or ""
        beat = item.get("beat") or ""
        target = item.get("at") or item.get("target") or ""
    elif isinstance(item, (list, tuple)) and item:
        who = item[0] if len(item) > 0 else ""
        action = item[1] if len(item) > 1 else ""
        beat = item[2] if len(item) > 2 else ""
        target = item[3] if len(item) > 3 else ""
    else:
        return None
    matched = _match_acting(str(who), acting_names)
    if not matched:
        return None
    return matched, _row(str(action), str(beat), str(target))


def _from_light_dict(parsed: dict, acting_names: List[str]) -> Optional[Dict[str, Any]]:
    env = parsed.get("env")
    if env is None:
        env = parsed.get("environment_event")
    acts = parsed.get("acts")
    if acts is None:
        acts = parsed.get("plan")
    if not isinstance(acts, list):
        return None
    rows: Dict[str, Dict[str, str]] = {}
    for item in acts:
        got = _from_act_item(item, acting_names)
        if not got:
            continue
        name, dec = got
        rows[name] = dec
    return _canonical(str(env or ""), rows)


def _from_legacy_dict(parsed: dict, acting_names: List[str]) -> Optional[Dict[str, Any]]:
    env = parsed.get("environment_event")
    if env is None:
        env = parsed.get("env", "")
    rows: Dict[str, Dict[str, str]] = {}
    nested = False
    for key, val in parsed.items():
        if str(key) in ("environment_event", "env", "acts", "plan"):
            continue
        if not isinstance(val, dict):
            continue
        nested = True
        matched = _match_acting(str(key), acting_names)
        if not matched:
            continue
        rows[matched] = _row(
            str(val.get("action") or val.get("do") or ""),
            str(val.get("beat") or ""),
            str(val.get("target") or val.get("at") or ""),
        )
    if not nested:
        extra = [k for k in parsed if str(k).lower() not in _RESERVED]
        if extra:
            return None
        if "environment_event" in parsed or "env" in parsed:
            return _canonical(str(env or ""), {})
        return None
    return _canonical(str(env or ""), rows)


def _from_name_map(parsed: dict, acting_names: List[str]) -> Optional[Dict[str, Any]]:
    """Ultra-light ``{"env":"","Ren Carver":"dives for cover"}``."""
    env = parsed.get("env")
    if env is None:
        env = parsed.get("environment_event", "")
    rows: Dict[str, Dict[str, str]] = {}
    mapped = False
    for key, val in parsed.items():
        if str(key).lower() in _RESERVED:
            continue
        if isinstance(val, dict):
            return None
        matched = _match_acting(str(key), acting_names)
        if not matched:
            continue
        mapped = True
        rows[matched] = _row(str(val or ""), "", "")
    if not mapped:
        return None
    return _canonical(str(env or ""), rows)


def _from_lines(raw: str, acting_names: List[str]) -> Optional[Dict[str, Any]]:
    env = ""
    rows: Dict[str, Dict[str, str]] = {}
    found = False
    for line in str(raw or "").splitlines():
        text = line.strip().strip("`").strip()
        if not text or text.startswith("{") or text.startswith("["):
            continue
        env_m = _ENV_LINE.match(text)
        if env_m:
            env = env_m.group(1).strip()
            found = True
            continue
        do_m = _DO_LINE.match(text)
        if do_m and ("DO" in text.upper() or "BEAT" in text.upper() or "AT" in text.upper()):
            matched = _match_acting(do_m.group("who"), acting_names)
            if matched:
                rows[matched] = _row(
                    do_m.group("do") or "",
                    do_m.group("beat") or "",
                    do_m.group("at") or "",
                )
                found = True
            continue
        pipe_m = _PIPE_LINE.match(text)
        if pipe_m and "|" in text:
            matched = _match_acting(pipe_m.group("who"), acting_names)
            if matched:
                rows[matched] = _row(
                    pipe_m.group("do") or "",
                    pipe_m.group("beat") or "",
                    pipe_m.group("at") or "",
                )
                found = True
    if not found:
        return None
    return _canonical(env, rows)


def parse_intent_output(
    raw: Any,
    *,
    acting_names: Optional[Iterable[str]] = None,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Parse model output into the canonical plan.

    Returns ``(plan, kind)``. ``kind`` is ``light``, ``legacy``, ``map``,
    ``lines``, or ``failed``.
    """
    from engine.chat import clean_json_output
    from engine.context.runtime import normalize_intent_plan

    names = [str(n).strip() for n in (acting_names or []) if str(n or "").strip()]
    text = raw if isinstance(raw, str) else json.dumps(raw) if raw is not None else ""

    parsed_json: Any = None
    if isinstance(raw, (dict, list)):
        parsed_json = raw
    else:
        try:
            parsed_json = clean_json_output(text)
        except Exception:
            parsed_json = None

    plan: Optional[Dict[str, Any]] = None
    kind = "failed"

    if isinstance(parsed_json, list):
        wrapped = {"env": "", "acts": parsed_json}
        plan = _from_light_dict(wrapped, names)
        kind = "light" if plan is not None else "failed"
    elif isinstance(parsed_json, dict):
        plan = _from_light_dict(parsed_json, names)
        if plan is not None:
            kind = "light"
        else:
            plan = _from_legacy_dict(parsed_json, names)
            if plan is not None:
                kind = "legacy"
            else:
                plan = _from_name_map(parsed_json, names)
                kind = "map" if plan is not None else "failed"

    if plan is None:
        plan = _from_lines(text, names)
        if plan is not None:
            kind = "lines"

    if not isinstance(plan, dict):
        return None, "failed"
    normalize_intent_plan(plan)
    return plan, kind


# v2 is the only model-facing format.  The functions above remain solely to
# parse the name-keyed output produced by installations before this change.
def _actor_id(character: dict, slot: int, used: set[str]) -> str:
    """Use an authored key, falling back deterministically for incomplete cards."""
    for key in ("character_id", "char_key", "id"):
        candidate = str(character.get(key) or "").strip()
        if candidate and candidate.lower() not in used:
            used.add(candidate.lower())
            return candidate
    candidate = f"npc_{slot}"
    used.add(candidate)
    return candidate


def acting_npc_specs(context: Optional[dict]) -> List[Dict[str, str]]:
    """Public, unambiguous actor IDs for NPCs eligible to act this turn."""
    from engine.combat_state import is_defeated
    from engine.context.runtime import is_session_player

    result: List[Dict[str, str]] = []
    used: set[str] = set()
    for slot, character in enumerate((context or {}).get("characters") or [], start=1):
        if (
            not isinstance(character, dict)
            or is_session_player(character, context)
            or is_defeated(character)
        ):
            continue
        name = str(character.get("name") or "").strip()
        if name:
            result.append(
                {"actor_id": _actor_id(character, slot, used), "name": name}
            )
    return result


def intent_schema_v2(actors: Iterable[Dict[str, str]]) -> Dict[str, Any]:
    """Schema for the public one-turn ensemble coordination proposal."""
    actor_ids = [
        str(actor.get("actor_id") or "").strip()
        for actor in actors
        if isinstance(actor, dict) and str(actor.get("actor_id") or "").strip()
    ]
    actor_id_schema: Dict[str, Any] = {"type": "string"}
    if actor_ids:
        actor_id_schema["enum"] = actor_ids
    return {
        "type": "object",
        "properties": {
            "environment": {"type": "string"},
            "actions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "actor_id": actor_id_schema,
                        "action": {"type": "string"},
                        "beat": {"type": "string"},
                        "target_id": {"type": ["string", "null"]},
                        "disclose": {"type": ["string", "null"]},
                    },
                    "required": ["actor_id", "action", "beat", "target_id", "disclose"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["environment", "actions"],
        "additionalProperties": False,
    }


def intent_structured_kwargs_v2(actors: Iterable[Dict[str, str]]) -> Dict[str, Any]:
    return {
        "json_schema": intent_schema_v2(actors),
        "json_schema_name": "npc_intent_plan",
        "json_schema_strict": True,
    }


def intent_json_template_v2(actors: Iterable[Dict[str, str]]) -> str:
    labels = [
        f'{actor["actor_id"]} = {actor["name"]}'
        for actor in actors
        if isinstance(actor, dict) and actor.get("actor_id") and actor.get("name")
    ]
    return (
        '{"environment":"","actions":[{"actor_id":"<acting id>",'
        '"action":"...","beat":"...","target_id":null,"disclose":null}]}\n'
        "Acting NPC IDs (at most one row each; defeated NPCs cannot act): "
        + (", ".join(labels) if labels else "(none)")
    )


def parse_intent_output_v2(
    raw: Any, *, actors: Iterable[Dict[str, str]]
) -> Tuple[Optional[Dict[str, Any]], str, List[str]]:
    """Validate the v2 contract and convert it to the legacy in-memory shape.

    Bad rows are excluded rather than becoming narrator instructions.  We retain
    the old name-keyed JSON parser as one migration fallback only; plain-text
    parser fallbacks intentionally do not mask structured-output regressions.
    """
    from engine.chat import clean_json_output
    from engine.context.runtime import normalize_intent_plan

    actor_list = [
        {"actor_id": str(a.get("actor_id") or "").strip(), "name": str(a.get("name") or "").strip()}
        for a in actors
        if isinstance(a, dict) and str(a.get("actor_id") or "").strip() and str(a.get("name") or "").strip()
    ]
    actor_names = {row["actor_id"].lower(): row["name"] for row in actor_list}
    text = raw if isinstance(raw, str) else json.dumps(raw) if raw is not None else ""
    try:
        parsed = raw if isinstance(raw, dict) else clean_json_output(text)
    except Exception:
        parsed = None
    if not isinstance(parsed, dict):
        return None, "failed", ["invalid_json"]

    if set(parsed) == {"environment", "actions"} and isinstance(parsed.get("actions"), list):
        rows: List[Dict[str, str]] = []
        seen_actor_ids: set[str] = set()
        issues: List[str] = []
        for item in parsed["actions"]:
            allowed = {"actor_id", "action", "beat", "target_id", "disclose"}
            if (
                not isinstance(item, dict)
                or not {"actor_id", "action", "beat", "target_id"} <= set(item)
                or set(item) - allowed
            ):
                issues.append("malformed_action")
                continue
            actor_id = str(item.get("actor_id") or "").strip()
            actor_name = actor_names.get(actor_id.lower())
            if not actor_name:
                issues.append("unknown_actor")
                continue
            if actor_id.lower() in seen_actor_ids:
                issues.append("duplicate_actor")
                continue
            action = _clean(item.get("action"))
            if not action:
                issues.append("empty_action")
                continue
            target = item.get("target_id")
            if target is not None and not isinstance(target, str):
                issues.append("invalid_target")
                continue
            seen_actor_ids.add(actor_id.lower())
            row = _row(action, str(item.get("beat") or ""), str(target or ""))
            row["actor_id"] = actor_id
            row["actor_name"] = actor_name
            disclose = item.get("disclose")
            if disclose is not None and str(disclose).strip():
                row["disclose"] = str(disclose).strip()
            rows.append(row)
        plan = {
            "environment_event": _clean(parsed.get("environment")),
            "actions": rows,
        }
        normalize_intent_plan(plan)
        return plan, "contract", issues

    # Temporary migration input: former name-keyed JSON only.
    plan, kind = parse_intent_output(
        parsed, acting_names=[actor["name"] for actor in actor_list]
    )
    if plan is not None and kind == "legacy":
        return plan, "legacy", []
    return None, "failed", ["wrong_top_level_shape"]
