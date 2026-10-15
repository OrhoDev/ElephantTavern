"""
Hard user-defined rules: Referee prompt injection and verdict parsing.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from engine.memory_store import get_active_rules, get_entity_name
from engine.user_input_segments import _escape_xml_text

REF_VALIDATE_SYSTEM = """You are a pre-narration referee for a roleplay engine.

You must enforce HARD RULES (if any appear in <hard_rules>) as absolute constraints: if the player's proposed action would violate any hard rule, block with INVALID_RULE (see output format below).

Output format - respond with exactly ONE outcome (no preamble, no markdown):

1) If the action is allowed:
VALID

2) If blocked only due to HARD RULES (from <hard_rules>):
INVALID_RULE
RULE: [paste the single violated rule line verbatim from HARD RULES]
MESSAGE: [one short line explaining to the player]

3) If blocked due to forbidden abilities/mechanics or world_rules JSON contradiction (not a hard-rule line):
INVALID_MECHANIC
REASON: [one line - technique not listed, violates world_rules excerpt, impossible scene state, etc.]

ALWAYS VALID for hard rules evaluation:
- The player declares dialogue, movement, gestures, mundane social beats that do not break HARD RULES.
- Mundane unarmed or weapon strikes (punch, kick, slap, shove, grab) that do not name a catalog technique.

Never mark VALID if a HARD RULE is clearly violated.

Never mark INVALID because "the narrator must not voice the player" - that is narration policy, not your job here.

Mechanical INVALID (INVALID_MECHANIC) only when:
- They explicitly name or clearly use a catalog technique/ability NOT listed in <available_abilities>, OR
- The action flatly contradicts <world_rules> JSON or impossible physical state in <scene>.

When HARD RULES and mechanics conflict, HARD RULES win - use INVALID_RULE."""


def compose_validate_prompt(
    user_action: str,
    world_rules: str,
    scene: str,
    technique_summary: str,
    player_character: str = "",
    hard_rules_block: str = "",
) -> str:
    """Build full referee user message (constraints + player line)."""
    who = (player_character or "the player character").strip()
    hr = (hard_rules_block or "").strip()
    hard_xml = (
        f"\n<hard_rules>\n{hr}\n</hard_rules>\n\n"
        if hr
        else ""
    )
    instr = ""
    if hr:
        instr = (
            "If HARD RULES are present above, treat them as structural constraints stronger than lore hints. "
            "If they forbid the action, use INVALID_RULE with RULE/MESSAGE exactly as specified.\n\n"
        )
    return (
        f"""Player character: {who}
{hard_xml}<world_rules>
{world_rules}
</world_rules>
<scene>
{scene}
</scene>
<available_abilities>
{technique_summary}
</available_abilities>

{instr}Does this action violate HARD RULES, world mechanics / JSON world_rules, forbidden abilities, or scene impossibility?
Follow the referee output contract in your system prompt exactly.

User Action: {_escape_xml_text(user_action)}"""
    )


def collect_hard_rules(
    world_id: int | None, active_character_ids: List[int]
) -> List[Dict[str, Any]]:
    """
    Active hard-rule rows for this scene, world bucket first, then per character.

    Returned as rows rather than text so the relevance gate can filter them before they
    are formatted into a prompt. world_id=None skips the world bucket (standalone or
    character-only session).
    """
    rows: List[Dict[str, Any]] = []

    if world_id is not None:
        for r in get_active_rules("world", world_id):
            rows.append({**r, "bucket": "world", "bucket_label": ""})

    for cid in active_character_ids:
        char_rules = get_active_rules("character", cid)
        if not char_rules:
            continue
        nm = get_entity_name(cid) or f"ENTITY_{cid}"
        for r in char_rules:
            rows.append({**r, "bucket": "character", "bucket_label": nm})

    return rows


def format_hard_rules_block(rules: List[Dict[str, Any]]) -> str:
    """Render selected hard-rule rows into the <hard_rules> payload."""
    if not rules:
        return ""

    lines: List[str] = []
    world_rules = [r for r in rules if r.get("bucket") != "character"]
    if world_rules:
        lines.append("WORLD RULES (absolute - cannot be violated under any circumstance):")
        for r in world_rules:
            lines.append(f"  - {r['rule_text']}")

    by_character: Dict[str, List[Dict[str, Any]]] = {}
    for r in rules:
        if r.get("bucket") != "character":
            continue
        by_character.setdefault(str(r.get("bucket_label") or "?"), []).append(r)

    for name, char_rules in by_character.items():
        lines.append(f"\nRULES FOR {name.upper()}:")
        for r in char_rules:
            lines.append(f"  - {r['rule_text']}")

    body = "\n".join(lines)
    return (
        f"{body}\n\nIf the proposed action violates ANY rule above, you must respond with INVALID_RULE "
        "(not INVALID_MECHANIC) and cite the violated RULE line verbatim."
    )


NARRATOR_HARD_RULES_MAX_CHARS = 1400


def _capitalized_phrases(text: str) -> List[str]:
    return re.findall(
        r"\b(?:[A-Z][a-z]+(?:['\u2019]s)?)(?:\s+(?:[A-Z][a-z]+))+\b",
        str(text or ""),
    )


def filter_hard_rules_for_narrator_scene(
    rules: List[Dict[str, Any]],
    *,
    user_input: str,
    roster_names: Iterable[str],
    scene: str = "",
) -> List[Dict[str, Any]]:
    """Keep hard rules the current scene could plausibly test (roster + player line + site)."""
    from engine.rule_compiler import rule_matches_input, rule_trigger_terms

    roster = {str(n or "").strip().lower() for n in roster_names if str(n or "").strip()}
    corpus = " ".join([str(user_input or ""), " ".join(sorted(roster)), str(scene or "")]).strip()
    corp_l = corpus.lower()
    out: List[Dict[str, Any]] = []
    for rule in rules:
        bucket = str(rule.get("bucket") or "world")
        if bucket == "character":
            label = str(rule.get("bucket_label") or "").strip().lower()
            if label and label not in roster:
                continue
        terms = rule_trigger_terms(rule)
        if terms is None:
            if bucket == "character":
                out.append(rule)
                continue
            phrases = _capitalized_phrases(str(rule.get("rule_text") or ""))
            if phrases and not any(p.lower() in corp_l for p in phrases):
                continue
            out.append(rule)
            continue
        if rule_matches_input(rule, corpus):
            out.append(rule)
    return out


def format_hard_rules_narrator_block(
    rules: List[Dict[str, Any]],
    *,
    triggered_ids: Optional[Iterable[Any]] = None,
    max_chars: int = NARRATOR_HARD_RULES_MAX_CHARS,
) -> str:
    """Render active hard rules for the narrator prompt.

    The referee only ever sees rules the player's wording triggered, and it can be
    skipped entirely by token-economy settings. Narration invents NPC actions the player
    never asked for, so the narrator needs the whole active set, not the triggered subset.
    Triggered rules sort first because they are the ones about to be tested.
    """
    if not rules:
        return ""

    triggered = {str(rid) for rid in (triggered_ids or [])}
    ordered = sorted(
        rules,
        key=lambda r: (
            0 if str(r.get("id")) in triggered else 1,
            0 if r.get("bucket") != "character" else 1,
            str(r.get("bucket_label") or ""),
        ),
    )

    lines: List[str] = []
    used = 0
    dropped = 0
    for rule in ordered:
        text = str(rule.get("rule_text") or "").strip()
        if not text:
            continue
        label = rule.get("bucket_label") if rule.get("bucket") == "character" else ""
        line = f"  - [{label}] {text}" if label else f"  - {text}"
        if used + len(line) > max_chars:
            dropped += 1
            continue
        lines.append(line)
        used += len(line)

    if not lines:
        return ""
    if dropped:
        lines.append(f"  - [{dropped} further rule(s) omitted for length]")

    return (
        "<hard_rules>\n"
        "ABSOLUTE WORLD LAW. Narration may not contradict these, and no character — "
        "player or NPC — may succeed at an action they forbid. If the scene pushes "
        "against one, show it holding.\n"
        + "\n".join(lines)
        + "\n</hard_rules>\n"
    )


UNVERIFIED_VERDICT = "UNVERIFIED"

_ROUTER_FAILURE_MARKERS = (
    "api error:",
    "[all providers failed",
    "[routing error",
    "[llm error",
)


def parse_referee_verdict(raw: str) -> Tuple[str, Optional[Dict[str, Any]]]:
    """
    Parse model output into (stored_verdict_string, rule_violation_payload_or_None).
    Mechanical failures keep legacy 'INVALID:' prefix preserved in verdict for downstream narration.

    An empty or router-failure response is NOT a pass. It returns UNVERIFIED_VERDICT so the
    caller can decide policy; treating it as VALID would let hard rules lapse whenever the
    referee provider is down.
    """
    t = (raw or "").strip()
    if not t:
        return UNVERIFIED_VERDICT, None
    low = t.lstrip().lower()
    if any(low.startswith(marker) for marker in _ROUTER_FAILURE_MARKERS):
        return UNVERIFIED_VERDICT, None
    lines = t.splitlines()
    first = (lines[0] or "").strip().upper()

    if first.startswith("VALID"):
        return "VALID", None

    if first.startswith("INVALID_RULE"):
        rm = re.search(r"(?mi)^RULE:\s*(.+)$", t)
        mm = re.search(r"(?mi)^MESSAGE:\s*(.+)$", t)
        rule_t = rm.group(1).strip().strip('"\'') if rm else ""
        msg = (
            mm.group(1).strip().strip('"\'')
            if mm
            else "This action violates an active hard rule."
        )
        payload = {"blocked": True, "reason": "rule_violation", "rule": rule_t, "message": msg}
        return "INVALID_RULE", payload

    if first.startswith("INVALID_MECHANIC"):
        rm = re.search(r"(?mi)^REASON:\s*(.+)$", t)
        reason = rm.group(1).strip() if rm else "Mechanically invalid."
        return f"INVALID: {reason}", None

    if first.startswith("INVALID"):
        return t, None

    return UNVERIFIED_VERDICT, None


_FORBIDDEN_AT_SITE_RE = re.compile(
    r"(?i)(?:named\s+)?(?P<kind>fire\s+)?techniques?\s+are\s+forbidden\s+at\s+(?P<site>.+?)\s*\.?\s*$"
)

_FIRE_TECHNIQUE_TOKENS = (
    "fire",
    "ember",
    "flame",
    "burn",
    "ignit",
    "pyro",
    "ash-rite",
    "ash rite",
)


def _scene_blob(context: Dict[str, Any]) -> str:
    parts = [str(context.get("scene") or "")]
    loc = context.get("location")
    if isinstance(loc, dict):
        parts.append(str(loc.get("current") or ""))
    return " ".join(parts).lower()


def _site_in_scene(site: str, context: Dict[str, Any]) -> bool:
    needle = str(site or "").strip().lower()
    if not needle:
        return True
    return needle in _scene_blob(context)


def _named_technique_in_play(
    *,
    context: Dict[str, Any],
    user_input: str,
    tech_name: Optional[str],
    is_combat: bool,
) -> Optional[str]:
    if tech_name:
        return str(tech_name).strip()
    if not is_combat:
        return None
    from engine.chat import is_combat_move

    combat, name = is_combat_move(str(user_input or ""), context)
    if combat and name:
        return str(name).strip()
    return None


def _technique_matches_fire_kind(tech_name: str, catalog: Any) -> bool:
    from engine.technique_mechanics import lookup_technique_entry

    entry = lookup_technique_entry(tech_name, catalog) or {}
    blob = " ".join(
        [
            str(tech_name),
            str(entry.get("name") or ""),
            str(entry.get("description") or ""),
            " ".join(str(t) for t in (entry.get("tags") or [])),
        ]
    ).lower()
    return any(token in blob for token in _FIRE_TECHNIQUE_TOKENS)


def _violation_for_rule(
    rule: Dict[str, Any],
    *,
    context: Dict[str, Any],
    user_input: str,
    tech_name: Optional[str],
    is_combat: bool,
    catalog: Any,
) -> Optional[Dict[str, Any]]:
    text = str(rule.get("rule_text") or "").strip()
    if not text:
        return None
    m = _FORBIDDEN_AT_SITE_RE.search(text)
    if not m:
        return None
    site = str(m.group("site") or "").strip()
    if not _site_in_scene(site, context):
        return None
    active_tech = _named_technique_in_play(
        context=context,
        user_input=user_input,
        tech_name=tech_name,
        is_combat=is_combat,
    )
    if not active_tech:
        return None
    fire_only = bool(m.group("kind"))
    if fire_only and not _technique_matches_fire_kind(active_tech, catalog):
        return None
    tech_label = active_tech
    from engine.technique_mechanics import lookup_technique_entry

    entry = lookup_technique_entry(active_tech, catalog)
    if entry and entry.get("name"):
        tech_label = str(entry["name"])
    message = (
        f"{tech_label} is not allowed here."
        if fire_only
        else f"Named techniques are not allowed at {site}."
    )
    return {
        "blocked": True,
        "reason": "rule_violation",
        "rule": text,
        "message": message,
    }


def evaluate_triggered_hard_rules(
    context: Dict[str, Any],
    triggered_rules: List[Dict[str, Any]],
    *,
    user_input: str,
    tech_name: Optional[str] = None,
    is_combat: bool = False,
    catalog: Any = None,
) -> Optional[Dict[str, Any]]:
    """
    Deterministic hard-rule enforcement for patterns the code can prove.

    Runs after combat math when trigger vocabulary matched the player's line.
    Returns a ``rule_violation`` payload shaped like ``parse_referee_verdict``'s
    INVALID_RULE branch, or None when no coded pattern applies.
    """
    systems = (context or {}).get("systems") or {}
    if systems.get("rules_validation") is False:
        return None
    if not triggered_rules:
        return None
    for rule in triggered_rules:
        payload = _violation_for_rule(
            rule,
            context=context,
            user_input=user_input,
            tech_name=tech_name,
            is_combat=is_combat,
            catalog=catalog,
        )
        if payload:
            return payload
    return None
