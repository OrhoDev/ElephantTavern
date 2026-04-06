"""
Deterministic post-narration checks: compare model prose to structured character state.

v1: weapon / hilt / draw language near an entity name when state + card say they
do not carry that class of gear (inventory tags + appearance/combat text).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

try:
    from engine.inventory import ensure_state_inventory
except ImportError:
    from inventory import ensure_state_inventory

# If these phrases appear in appearance or combat_behavior, only inventory can grant weapons.
_WEAPON_DENY_FRAGMENTS = (
    "no sword",
    "no katana",
    "no blade",
    "not carry a sword",
    "no steel weapon",
    "not a steel weapon",
    "not a sword",
)

# Carried / wielded imagery (case-insensitive). Kept narrow to reduce false positives.
_WIELD_REGEXES: Tuple[str, ...] = (
    r"\bhand\s+on\s+(the\s+)?hilt\b",
    r"\b(his|her|their)\s+hand\s+on\s+(the\s+)?hilt\b",
    r"\b(his|her|their)\s+hand\s+rest(s|ing)?\s+on\s+(the\s+)?hilt\b",
    r"\bresting\s+(his|her|their)\s+hand\s+on\s+(the\s+)?hilt\b",
    r"\brests\s+(his|her|their)\s+hand\s+on\s+(the\s+)?hilt\b",
    r"\bunsheathes\b",
    r"\bunsheathe\b",
    r"\bunsheathed\b",
    r"\bdrew\s+(his|her|their)\s+(sword|katana|blade)\b",
    r"\bdraws\s+(his|her|their)\s+(sword|katana|blade)\b",
    r"\bwield(s|ing)?\s+(a\s+|the\s+|his\s+|her\s+|their\s+)?(sword|katana|blade)\b",
    r"\b(his|her|their)\s+(sword|katana|blade)\s+(is\s+)?(drawn|out|ready)\b",
    r"\b(sword|katana|blade)\s+at\s+(his|her|their)\s+(hip|side|belt)\b",
    r"\bgrips?\s+(the\s+|his\s+|her\s+|their\s+)?(sword|katana|blade)\b",
    r"\bclutches?\s+(the\s+|his\s+|her\s+|their\s+)?(sword|katana|blade)\b",
)

_WEAPON_ALLOW_KEYWORDS = frozenset(
    (
        "sword",
        "katana",
        "blade",
        "knife",
        "dagger",
        "hammer",
        "gun",
        "pistol",
        "rifle",
        "polearm",
        "scabbard",
        "nodachi",
        "tanto",
        "machete",
        "cleaver",
        "wakizashi",
        "rapier",
        "saber",
        "sabre",
        "bayonet",
        "firearm",
        "revolver",
        "shotgun",
        "naginata",
        "spear",
        "glaive",
        "halberd",
    )
)

_COMPILED_WIELD = tuple(re.compile(p, re.IGNORECASE) for p in _WIELD_REGEXES)


def _card_text_blob(character: Dict[str, Any]) -> str:
    a = (character.get("appearance") or "").lower()
    b = (character.get("combat_behavior") or "").lower()
    return f"{a} {b}"


def character_may_wield_steel_weapon(character: Dict[str, Any]) -> bool:
    """
    True if inventory or authored card plausibly allows a carried sword-class weapon
    in narration; False if denied or unspecified without weapon gear.
    """
    ensure_state_inventory(character)
    inv = character.get("state", {}).get("inventory") or []
    for it in inv:
        tags = [str(t).lower() for t in (it.get("tags") or [])]
        if "weapon" in tags or "wielded" in tags or "firearm" in tags:
            return True

    blob = _card_text_blob(character)
    for frag in _WEAPON_DENY_FRAGMENTS:
        if frag in blob:
            return False
    for kw in _WEAPON_ALLOW_KEYWORDS:
        if kw in blob:
            return True
    return False


def _name_spans(text: str, name: str) -> List[Tuple[int, int]]:
    if not name or not text:
        return []
    t = text.lower()
    n = name.lower().strip()
    if not n:
        return []
    out: List[Tuple[int, int]] = []
    start = 0
    while True:
        i = t.find(n, start)
        if i < 0:
            break
        out.append((i, i + len(n)))
        start = i + 1
    return out


def _span_gap(n0: int, n1: int, p0: int, p1: int) -> int:
    """Non-negative gap between two spans; 0 if overlapping."""
    if n1 < p0:
        return p0 - n1
    if p1 < n0:
        return n0 - p1
    return 0


def check_weapon_prose_vs_state(
    narration: str,
    characters: List[Dict[str, Any]],
    *,
    proximity_chars: int = 160,
) -> List[Dict[str, Any]]:
    """
    Return violation dicts when wielding language appears near a character who
    may not wield steel (per card + inventory).
    """
    if not (narration or "").strip():
        return []

    violations: List[Dict[str, Any]] = []
    # Chunk by line (matches how the UI splits panels); keeps checks local.
    for line in narration.split("\n"):
        chunk = line.strip()
        if not chunk or chunk.startswith("("):
            continue

        for rx in _COMPILED_WIELD:
            for m in rx.finditer(chunk):
                p0, p1 = m.start(), m.end()
                best_char: Dict[str, Any] | None = None
                best_gap: int | None = None
                for char in characters:
                    name = (char.get("name") or "").strip()
                    if not name:
                        continue
                    for n0, n1 in _name_spans(chunk, name):
                        gap = _span_gap(n0, n1, p0, p1)
                        if best_gap is None or gap < best_gap:
                            best_gap = gap
                            best_char = char
                if best_char is None or best_gap is None or best_gap > proximity_chars:
                    continue
                if character_may_wield_steel_weapon(best_char):
                    continue
                violations.append(
                    {
                        "type": "weapon_wielding",
                        "character": (best_char.get("name") or "").strip(),
                        "pattern": rx.pattern,
                        "match": m.group(0),
                        "excerpt": chunk[:280] + ("…" if len(chunk) > 280 else ""),
                    }
                )

    # De-dupe identical character + excerpt (one row per chunk per character)
    seen = set()
    unique: List[Dict[str, Any]] = []
    for v in violations:
        key = (v["character"], v["excerpt"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(v)
    return unique


def run_post_narration_checks(
    narration: str,
    characters: List[Dict[str, Any]],
    runtime_cfg: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """
    Run all deterministic narration checks.

    ``runtime_cfg`` is ``system_runtime.post_narration_checks`` from world config.
    """
    cfg = runtime_cfg or {}
    if not cfg.get("enabled", True):
        return {"enabled": False, "violations": [], "ok": True}

    proximity = int(cfg.get("weapon_proximity_chars", 160))
    weapon_v = check_weapon_prose_vs_state(narration, characters, proximity_chars=proximity)
    return {
        "enabled": True,
        "violations": weapon_v,
        "ok": len(weapon_v) == 0,
        "weapon_proximity_chars": proximity,
    }
