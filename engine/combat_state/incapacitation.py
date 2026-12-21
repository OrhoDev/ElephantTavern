"""Combat vitals helpers — incapacitation sync and narrator-facing stat lines."""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional


def resource_labels(context: Optional[dict]) -> Dict[str, str]:
    ctx = context or {}
    sm = ctx.get("state_manager")
    math = {}
    if sm is not None:
        cfg = getattr(sm, "config", None)
        if isinstance(cfg, dict):
            math = cfg.get("system_math") or {}
    return {
        "hp": str(math.get("health_stat") or "HP"),
        "energy": str(math.get("energy_stat") or "Energy"),
    }


def sync_incapacitation_from_hp(character: dict) -> None:
    """Mirror /damage behavior: HP at or below zero marks the character defeated.

    HP above zero clears Incapacitated even when other conditions remain.
    Those other conditions stay on the sheet.
    """
    if not character or not isinstance(character, dict):
        return
    st = character.setdefault("state", {})
    stats = st.get("stats") or {}
    try:
        hp = int(stats.get("hp", 1))
    except (TypeError, ValueError):
        return
    conditions: List[str] = list(st.get("conditions") or [])
    if hp <= 0:
        stats["hp"] = 0
        st["stats"] = stats
        if "Incapacitated" not in conditions:
            conditions.append("Incapacitated")
        st["conditions"] = conditions
    elif "Incapacitated" in conditions:
        st["conditions"] = [c for c in conditions if c != "Incapacitated"]


def is_defeated(character: dict) -> bool:
    if not character:
        return False
    st = character.get("state") or {}
    if "Incapacitated" in (st.get("conditions") or []):
        return True
    stats = st.get("stats") or {}
    try:
        return int(stats.get("hp", 1)) <= 0
    except (TypeError, ValueError):
        return False


def format_vitals_line(character: dict, context: Optional[dict] = None) -> str:
    """Compact HP/energy + conditions line for character narrator blocks."""
    if not character:
        return ""
    st = character.get("state") or {}
    stats = st.get("stats") or {}
    if not stats:
        return ""

    labels = resource_labels(context)
    parts: List[str] = []
    if "hp" in stats and "max_hp" in stats:
        parts.append(f"{labels['hp']} {stats['hp']}/{stats['max_hp']}")
    elif "hp" in stats:
        parts.append(f"{labels['hp']} {stats['hp']}")
    if "energy" in stats and "max_energy" in stats:
        parts.append(f"{labels['energy']} {stats['energy']}/{stats['max_energy']}")
    elif "energy" in stats:
        parts.append(f"{labels['energy']} {stats['energy']}")

    conditions = [c for c in (st.get("conditions") or []) if str(c).strip()]
    status_effects = st.get("status_effects") or {}
    se_bits = [f"{k}({v})" for k, v in status_effects.items() if k]

    lines: List[str] = []
    if parts:
        defeated = is_defeated(character)
        suffix = " - DEFEATED" if defeated else ""
        lines.append(f"**Vitals:** {', '.join(parts)}{suffix}")
    if conditions:
        lines.append(f"**Conditions:** {', '.join(conditions)}")
    if se_bits:
        lines.append(f"**Status effects:** {', '.join(se_bits)}")
    return "\n".join(lines)


_TAGGED_DIALOGUE_LINE_RE = re.compile(
    r"^<\s*([^<>/]+?)\s*>.*?</\s*(?:\1)?\s*>\s*$",
    re.DOTALL,
)


def suppress_defeated_dialogue(
    text: str,
    context: dict,
    *,
    resolve_character: Optional[Callable[[dict, str], Optional[dict]]] = None,
) -> str:
    """Remove formatted dialogue lines attributed to defeated NPCs."""
    if not text or not str(text).strip():
        return text or ""
    resolve = resolve_character
    if resolve is None:
        from engine.context import get_active_character

        def resolve(ctx, name):
            return get_active_character(ctx, name)

        resolve = resolve

    from engine.context import character_matches_user_token

    ut = context.get("user_character") or ""
    kept: List[str] = []
    for line in str(text).split("\n"):
        stripped = line.strip()
        if not stripped:
            kept.append(line)
            continue
        speaker = None
        m = re.match(r'^([^:]+):\s*"(.*)"\s*$', stripped)
        if m:
            speaker = m.group(1).strip()
        else:
            m2 = re.match(r'^([^,:]+)\s+said,\s*"(.*)"\s*$', stripped, re.IGNORECASE)
            if m2:
                speaker = m2.group(1).strip()
            else:
                m3 = _TAGGED_DIALOGUE_LINE_RE.match(stripped)
                if m3:
                    speaker = m3.group(1).strip()
        if speaker:
            char = resolve(context, speaker)
            if char and not character_matches_user_token(char, ut) and is_defeated(char):
                continue
        kept.append(line)
    return "\n".join(kept).strip()


def build_combat_status_block(context: dict, characters: Optional[List[dict]] = None) -> str:
    """Turn-frame combat snapshot for the narrator. Omitted outside combat."""
    in_combat = bool(context.get("combat_active")) or str(
        context.get("_dpr_mode") or ""
    ).strip().lower() == "combat"
    if not in_combat:
        return ""
    chars = characters if characters is not None else (context.get("characters") or [])
    if not chars:
        return ""

    labels = resource_labels(context)
    rows: List[str] = []
    for c in chars:
        name = str(c.get("name") or "?").strip()
        st = c.get("state") or {}
        stats = st.get("stats") or {}
        if not stats and not (st.get("conditions") or st.get("status_effects")):
            continue

        bits: List[str] = []
        if "hp" in stats:
            max_hp = stats.get("max_hp")
            bits.append(
                f"{labels['hp']} {stats['hp']}/{max_hp}" if max_hp is not None else f"{labels['hp']} {stats['hp']}"
            )
        if "energy" in stats:
            max_en = stats.get("max_energy")
            bits.append(
                f"{labels['energy']} {stats['energy']}/{max_en}"
                if max_en is not None
                else f"{labels['energy']} {stats['energy']}"
            )
        conditions = [x for x in (st.get("conditions") or []) if str(x).strip()]
        if conditions:
            bits.append("conditions: " + ", ".join(conditions))
        status_effects = st.get("status_effects") or {}
        if status_effects:
            bits.append(
                "status: " + ", ".join(f"{k}({v})" for k, v in status_effects.items() if k)
            )
        if not bits:
            continue
        tag = " [DEFEATED - cannot act or speak]" if is_defeated(c) else ""
        rows.append(f"- {name}{tag}: " + "; ".join(bits))

    if not rows:
        return ""
    return (
        "<combat_status>\n"
        "Authoritative scene vitals. Defeated characters must not act or speak unless the player explicitly overrides.\n"
        + "\n".join(rows)
        + "\n</combat_status>\n"
    )


def strip_defeated_from_narration_document(
    doc: Optional[Dict[str, Any]],
    context: dict,
) -> Dict[str, Any]:
    """Drop structured dialogue from defeated NPCs before splice/flatten."""
    if not isinstance(doc, dict):
        return {} if doc is None else doc
    from engine.context import character_matches_user_token, get_active_character
    from engine.narration_panels.schemas import MARKER_RE

    ut = context.get("user_character") or ""
    dialogue = list(doc.get("dialogue") or [])
    kept: List[dict] = []
    dropped_ids = set()
    dropped_names = set()

    def _speaker_defeated(speaker: str) -> bool:
        name = str(speaker or "").strip()
        if not name:
            return False
        char = get_active_character(context, name)
        return bool(
            char
            and not character_matches_user_token(char, ut)
            and is_defeated(char)
        )

    for row in dialogue:
        if not isinstance(row, dict):
            continue
        speaker = str(row.get("speaker") or "").strip()
        if _speaker_defeated(speaker):
            did = str(row.get("id") or "").strip()
            if did:
                dropped_ids.add(did)
            dropped_names.add(speaker.lower())
            continue
        kept.append(row)

    def _drop_marker(match: re.Match) -> str:
        did = f"D{match.group(1)}"
        name = str(match.group(2) or "").strip()
        if did in dropped_ids or name.lower() in dropped_names or _speaker_defeated(name):
            return ""
        return match.group(0)

    narration = MARKER_RE.sub(_drop_marker, str(doc.get("narration") or ""))
    out = dict(doc)
    out["narration"] = narration
    out["dialogue"] = kept
    return out
