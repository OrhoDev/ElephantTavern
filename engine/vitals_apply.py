"""Deterministic HP/energy/condition application from analyst vitals_delta extractions."""
from __future__ import annotations

import random
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from engine.combat_state import sync_incapacitation_from_hp
from engine.status_mechanics import (
    apply_status_to_character,
    remove_status_from_character,
    status_is_known,
)

# Lowest and highest roll per damage level. ``fatal`` takes whatever is left.
DEFAULT_DAMAGE_TIERS: Dict[str, Optional[Tuple[int, int]]] = {
    "minor": (3, 8),
    "medium": (12, 20),
    "major": (25, 40),
    "fatal": None,
    "none": (0, 0),
}

_VALID_SEVERITIES = frozenset({"minor", "medium", "major", "fatal", "none"})


def damage_range(raw: Any) -> Optional[Tuple[int, int]]:
    """``[12, 20]`` as a range. A single number, as older worlds have, always rolls itself."""
    pair = raw if isinstance(raw, (list, tuple)) else [raw, raw]
    if len(pair) != 2 or any(isinstance(v, bool) for v in pair):
        return None
    try:
        low, high = sorted(max(0, int(v)) for v in pair)
    except (TypeError, ValueError):
        return None
    return low, high


def damage_tiers_from_context(context: Optional[dict]) -> Dict[str, Optional[Tuple[int, int]]]:
    """``{level: (lowest, highest)}`` for this world."""
    sm = (context or {}).get("state_manager")
    cfg = getattr(sm, "config", None) if sm is not None else None
    math = (cfg or {}).get("system_math") or {} if isinstance(cfg, dict) else {}
    raw = math.get("damage_tiers") or {}
    out = dict(DEFAULT_DAMAGE_TIERS)
    if isinstance(raw, dict):
        for k, v in raw.items():
            key = str(k).strip().lower()
            if key not in _VALID_SEVERITIES:
                continue
            if v is None:
                out[key] = None
            else:
                out[key] = damage_range(v) or out[key]
    return out


_STATED_HP_LOSS_RE = re.compile(r"(?i)\b(\d+)\s+(?:points?\s+of\s+)?damage\b")
_STATED_HP_GAIN_RE = re.compile(
    r"(?i)\b(\d+)\s+(?:points?\s+of\s+)?healing\b|\bheal(?:s|ed|ing)?\s+(\d+)\b"
)


def _roster_names(context: Optional[dict], target: str) -> List[str]:
    found: List[str] = []
    if isinstance(context, dict):
        for row in context.get("characters") or []:
            if isinstance(row, dict):
                name = str(row.get("name") or "").strip()
                if name:
                    found.append(name)
    if target and target not in found:
        found.append(target)
    uniq: List[str] = []
    seen: Set[str] = set()
    for name in found:
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        uniq.append(name)
    uniq.sort(key=len, reverse=True)
    return uniq


def _names_in(text: str, names: List[str]) -> List[str]:
    found: List[str] = []
    occupied: List[Tuple[int, int]] = []
    for name in names:
        needle = name.strip()
        if len(needle) < 2:
            continue
        for match in re.finditer(rf"(?i)(?<!\w){re.escape(needle)}(?!\w)", text):
            span = match.span()
            if any(span[0] < end and span[1] > start for start, end in occupied):
                continue
            occupied.append(span)
            found.append(needle)
            break
    return found


def _hp_hits(sentence: str) -> List[Tuple[int, int, int]]:
    hits: List[Tuple[int, int, int]] = []
    for match in _STATED_HP_LOSS_RE.finditer(sentence):
        hits.append((match.start(), match.end(), -int(match.group(1))))
    for match in _STATED_HP_GAIN_RE.finditer(sentence):
        raw = match.group(1) or match.group(2)
        if not raw:
            continue
        span = (match.start(), match.end())
        if any(not (span[1] <= start or span[0] >= end) for start, end, _delta in hits):
            continue
        hits.append((span[0], span[1], int(raw)))
    hits.sort()
    return hits


def stated_hp_delta(context: Optional[dict], character: Optional[dict] = None) -> Optional[int]:
    """A damage or healing number the line states for this character.

    Severity supplies the amount when this returns None. A number stated for
    someone else does not land on this sheet.
    """
    if not isinstance(context, dict):
        return None
    text = str(context.get("_analyst_message") or "").strip()
    if not text:
        text = f"{context.get('_turn_user_input') or ''}\n{context.get('_turn_narration') or ''}"
    if not text:
        return None
    target = ""
    if isinstance(character, dict):
        target = str(character.get("name") or "").strip()
    names = _roster_names(context, target)
    assignments: Dict[str, int] = {}

    def _bind(name: str, delta: int) -> None:
        key = name.lower()
        if key not in assignments:
            assignments[key] = delta

    prev_names: List[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        hits = _hp_hits(sentence)
        sentence_names = _names_in(sentence, names)
        if not hits:
            if sentence_names:
                prev_names = sentence_names
            continue
        for index, (start, end, delta) in enumerate(hits):
            left = hits[index - 1][1] if index else 0
            right = hits[index + 1][0] if index + 1 < len(hits) else len(sentence)
            bound = _names_in(sentence[left:right], names)
            if not bound and len(hits) == 1 and not sentence_names and len(prev_names) == 1:
                bound = prev_names
            for name in bound:
                _bind(name, delta)
        if sentence_names:
            prev_names = sentence_names
    if not target:
        return next(iter(assignments.values()), None)
    return assignments.get(target.lower())


def _seed_hp_from_attribute(character: dict, context: Optional[dict]) -> Optional[int]:
    """The stored ``vitals.hp`` value when the live sheet has no HP stat."""
    from engine.memory.attributes import get_active_attributes
    from engine.memory.identity import get_entity_id_by_name, world_id_from_context

    name = str(character.get("name") or "").strip()
    if not name or not isinstance(context, dict):
        return None
    try:
        world_id = world_id_from_context(context)
    except ValueError:
        return None
    eid = get_entity_id_by_name(name, world_id=world_id)
    if not eid:
        return None
    raw = get_active_attributes(int(eid)).get("vitals.hp")
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        return None


def severity_to_hp_delta(severity: str, character: dict, context: Optional[dict]) -> int:
    """One roll inside the level's range, as a loss."""
    sev = str(severity or "none").strip().lower()
    if sev not in _VALID_SEVERITIES or sev in ("none",):
        return 0
    tiers = damage_tiers_from_context(context)
    if sev == "fatal":
        stats = (character.get("state") or {}).get("stats") or {}
        try:
            return -int(stats.get("hp", 0))
        except (TypeError, ValueError):
            return 0
    span = tiers.get(sev)
    return -random.randint(*span) if span else 0


def _norm_condition(val: Any) -> Optional[str]:
    s = str(val or "").strip()
    if not s or s.lower() in ("none", "null", ""):
        return None
    return s


def apply_vitals_delta(
    character: dict,
    delta: dict,
    context: Optional[dict],
    turn_events: Optional[List[dict]] = None,
    *,
    replay: bool = False,
) -> Tuple[bool, Set[str]]:
    """
    Apply vitals_delta to in-memory character state.
    The HP change is written to the delta as ``hp_rolled``. ``replay`` uses that number
    again, so rebuilding a story from its ledger never rolls a second time.
    Returns (changed, applied_kinds) where kinds are hp, ce, condition subsets.

    Kinds the character has no stat for are left untouched and reported on the
    delta as `unapplied_kinds`; `state.stats` is the source of truth here, and
    `push_state_to_db` mirrors it into the `vitals.*` attributes afterwards.
    """
    if not character or not isinstance(delta, dict):
        return False, set()

    applied: Set[str] = set()
    st = character.setdefault("state", {})
    stats = st.setdefault("stats", {})
    name = str(character.get("name") or delta.get("entity") or "")

    severity = str(delta.get("impact_severity") or "none").strip().lower()
    rolled = delta.pop("hp_rolled", None)  # only the engine writes it
    stated = None if replay else stated_hp_delta(context, character)
    if replay and isinstance(rolled, int):
        hp_delta = rolled
    elif stated is not None:
        hp_delta = stated
    else:
        hp_delta = severity_to_hp_delta(severity, character, context)
    if hp_delta:
        delta["hp_rolled"] = hp_delta
    if hp_delta != 0 and "hp" not in stats:
        seeded = _seed_hp_from_attribute(character, context)
        if seeded is not None:
            stats["hp"] = seeded

    try:
        ce_delta = int(delta.get("ce_delta") or 0)
    except (TypeError, ValueError):
        ce_delta = 0

    cond_add = _norm_condition(delta.get("condition_applied"))
    cond_rem = _norm_condition(delta.get("condition_removed"))

    # A delta whose stat is not tracked on this character cannot land. Record it
    # so a partially-applied change is not reported as a clean commit.
    unapplied: Set[str] = set()

    if hp_delta != 0 and "hp" not in stats:
        unapplied.add("hp")
    if hp_delta != 0 and "hp" in stats:
        before = int(stats.get("hp", 0))
        max_hp = stats.get("max_hp")
        new_hp = before + hp_delta
        if max_hp is not None:
            try:
                new_hp = min(int(max_hp), new_hp)
            except (TypeError, ValueError):
                pass
        stats["hp"] = max(0, new_hp)
        applied.add("hp")
        if turn_events is not None and hp_delta < 0:
            turn_events.append({
                "type": "impact",
                "text": f"{name} took {abs(hp_delta)} damage.",
            })
            if stats["hp"] <= 0 and turn_events is not None:
                turn_events.append({
                    "type": "impact",
                    "text": f"{name} is defeated.",
                })

    if ce_delta != 0:
        # Mirror the HP rule: never fabricate an energy pool on a character that
        # does not track one.
        ce_key = "ce" if "ce" in stats else "energy"
        if ce_key in stats:
            try:
                cur = int(stats.get(ce_key, 0))
            except (TypeError, ValueError):
                cur = 0
            new_ce = max(0, cur + ce_delta)
            ceiling_key = "max_ce" if ce_key == "ce" else "max_energy"
            ceiling = stats.get(ceiling_key)
            if ceiling is None and ce_key == "ce":
                ceiling = stats.get("max_energy")
            if ceiling is not None:
                try:
                    new_ce = min(int(ceiling), new_ce)
                except (TypeError, ValueError):
                    pass
            stats[ce_key] = new_ce
            applied.add("ce")
        else:
            unapplied.add("ce")

    # Conditions run through the status catalog so an analyst-reported effect gets
    # real ticks and blockers, not a bare label. An unauthored effect is dropped.
    if cond_rem and remove_status_from_character(character, cond_rem):
        applied.add("condition")
    if cond_add:
        if status_is_known(cond_add):
            apply_status_to_character(character, cond_add)
            applied.add("condition")
        else:
            unapplied.add("condition")

    if unapplied:
        delta["unapplied_kinds"] = sorted(unapplied)

    if applied:
        sync_incapacitation_from_hp(character)
        return True, applied
    return False, applied


def ghost_command_target(cmd: str) -> Optional[str]:
    """Extract target entity name from a normalized slash command."""
    parts = (cmd or "").strip().split()
    if len(parts) < 3:
        return None
    if parts[0] in ("/damage", "/heal"):
        return parts[2].strip('"\'')
    if parts[0] == "/stat" and len(parts) >= 4:
        return parts[3].strip('"\'')
    if parts[0] == "/condition":
        return parts[-1].strip('"\'')
    return None


def ghost_command_kind(cmd: str) -> Optional[str]:
    parts = (cmd or "").strip().split()
    if not parts:
        return None
    if parts[0] in ("/damage", "/heal"):
        return "hp"
    if parts[0] == "/stat" and len(parts) >= 2 and parts[1].lower() in {"ce", "energy", "stamina"}:
        return "ce"
    if parts[0] == "/condition":
        return "condition"
    return None


def _entity_keys_match(applied_key: str, target: str) -> bool:
    a = str(applied_key or "").strip().lower()
    t = str(target or "").strip().lower()
    if not a or not t:
        return False
    if a == t or a in t or t in a:
        return True
    return False


def is_allowed_narrator_ghost(cmd: str) -> bool:
    """Narrator SYS_COMMAND may only fall back to Python HP math."""
    parts = (cmd or "").strip().split()
    if not parts:
        return False
    return parts[0] in ("/damage", "/heal")


def should_skip_ghost_command(
    cmd: str,
    vitals_applied: Dict[str, Set[str]],
) -> bool:
    """Skip ghost apply when analyst already committed the same stat class for entity."""
    if not is_allowed_narrator_ghost(cmd):
        return True
    target = ghost_command_target(cmd)
    kind = ghost_command_kind(cmd)
    if not target or not kind:
        return False
    t = target.strip().lower()
    for ent_key, kinds in (vitals_applied or {}).items():
        if _entity_keys_match(ent_key, t) and kind in kinds:
            return True
    return False
