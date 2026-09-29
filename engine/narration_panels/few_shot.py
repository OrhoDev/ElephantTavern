"""World-specific few-shot conversion for marker-spliced narration."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from engine.narration_panels.legacy_prose import narration_to_panels as prose_narration_to_panels


def _strip_narration_wrapper(prose: str) -> str:
    text = str(prose or "").strip()
    m = re.search(r"<narration>\s*(.*?)\s*</narration>", text, re.IGNORECASE | re.DOTALL)
    if m:
        return m.group(1).strip()
    return text


def prose_example_to_narration_document(
    prose: str,
    *,
    roster: Optional[List[dict]] = None,
) -> Dict[str, Any]:
    """
    Convert world examples.json prose output into {narration, dialogue} shape.
    Uses legacy prose parser to find dialogue lines and insert markers.
    """
    text = _strip_narration_wrapper(prose)
    if not text:
        return {"narration": "The scene continues.", "dialogue": []}

    characters = roster or []
    panels = prose_narration_to_panels(text, characters=characters)
    if not panels:
        return {"narration": text, "dialogue": []}

    narration_parts: List[str] = []
    dialogue: List[dict] = []
    d_idx = 0

    for panel in panels:
        ptype = str(panel.get("type") or "narration").strip()
        ptext = str(panel.get("text") or "").strip()
        if not ptext:
            continue
        if ptype == "dialogue":
            d_idx += 1
            did = f"D{d_idx}"
            speaker = str(panel.get("speaker") or "Narrator").strip()
            if narration_parts and not narration_parts[-1].endswith(" "):
                narration_parts.append(" ")
            narration_parts.append(f"[[{did}:{speaker}]]")
            dialogue.append({"id": did, "speaker": speaker, "text": ptext})
        else:
            if narration_parts and not narration_parts[-1].endswith((" ", "\n")):
                narration_parts.append(" ")
            narration_parts.append(ptext)

    narration = "".join(narration_parts).strip() or text
    return {"narration": narration, "dialogue": dialogue}


def _generic_spliced_few_shot() -> Dict[str, str]:
    """Scene-neutral shape example for pacing reprime — not tied to active roster."""
    doc = {
        "narration": (
            "The room holds its breath as the challenger steps forward, boots scraping "
            "against worn floorboards. [[D1:Challenger]] The veteran does not rise from "
            "the chair, only turns her head enough to meet the newcomer's stare. "
            "[[D2:Veteran]]"
        ),
        "dialogue": [
            {
                "id": "D1",
                "speaker": "Challenger",
                "text": "You knew I would come.",
            },
            {
                "id": "D2",
                "speaker": "Veteran",
                "text": "I hoped you would not.",
            },
        ],
    }
    return {
        "input": (
            "Player action: The challenger enters and confronts the veteran.\n"
            "Resolved NPC actions: Tense exchange; no physical contact."
        ),
        "output": json.dumps(doc, ensure_ascii=False),
    }


def _roster_name_keys(roster: Optional[List[dict]]) -> set[str]:
    keys: set[str] = set()
    for row in roster or []:
        if not isinstance(row, dict):
            continue
        for field in ("name", "char_key", "character_id", "id", "display_name"):
            val = str(row.get(field) or "").strip().lower()
            if val:
                keys.add(val)
    return keys


_WHERES_MEMBER_RE = re.compile(
    r"(?i)^\s*where(?:'s|'s| is)\s+(.+?)\s*\??\s*$"
)


def _name_matches_roster(token: str, roster: Optional[List[dict]]) -> bool:
    t = str(token or "").strip().lower()
    if not t:
        return False
    keys = _roster_name_keys(roster)
    if t in keys:
        return True
    return any(t in k or k in t for k in keys)


def _example_presumes_roster_member_missing(
    example_input: str,
    roster: Optional[List[dict]],
) -> bool:
    """World vignettes like \"Where's Scott?\" must not apply when Scott is in the live cast."""
    if not roster:
        return False
    m = _WHERES_MEMBER_RE.match(str(example_input or "").strip())
    if not m:
        return False
    return _name_matches_roster(m.group(1), roster)


def _dialogue_speakers_fit_roster(
    doc: Dict[str, Any],
    roster: Optional[List[dict]],
) -> bool:
    """
    Reject world vignettes whose named speakers are not in the live cast.

    Custom apartment scenes must not inherit Sex Bob-Omb practice-room examples
    that introduce off-roster characters (or missing-bandmate bits).
    """
    names = _roster_name_keys(roster)
    if not names:
        return True
    skip = {"narrator", "challenger", "veteran", "player", "user", "dm"}
    for entry in doc.get("dialogue") or []:
        if not isinstance(entry, dict):
            continue
        speaker = str(entry.get("speaker") or "").strip().lower()
        if not speaker or speaker in skip:
            continue
        if speaker in names:
            continue
        if any(speaker in n or n in speaker for n in names):
            continue
        return False
    return True


def narration_few_shot_from_world(
    example: Optional[Dict[str, str]],
    *,
    tier: str = "",
    roster: Optional[List[dict]] = None,
    allow_generic_fallback: bool = False,
    prefer_generic: bool = False,
) -> Optional[Dict[str, str]]:
    """
    Build few-shot from world's examples.json entry in spliced format.

    prefer_generic: use the scene-neutral format example (repetition reprime).
    World vignettes teach content, not just shape — unsafe for custom scenarios.
    Returns None when no example is available and generic fallback is disallowed.

    On success, the returned dict includes `_source` (`world`|`generic`) for
    diagnostics; callers must strip it before sending to the LLM.
    """
    _ = tier  # retained for call-site compatibility

    def _generic() -> Optional[Dict[str, str]]:
        if not allow_generic_fallback:
            return None
        shot = _generic_spliced_few_shot()
        shot["_source"] = "generic"
        return shot

    if prefer_generic:
        return _generic()

    if not example or not isinstance(example, dict):
        return _generic()

    inp = str(example.get("input") or "").strip()
    out_prose = str(example.get("output") or "").strip()
    if not inp or not out_prose:
        return _generic()

    if _example_presumes_roster_member_missing(inp, roster):
        return _generic()

    doc = prose_example_to_narration_document(out_prose, roster=roster)
    if not _dialogue_speakers_fit_roster(doc, roster):
        return _generic()

    return {
        "input": inp,
        "output": json.dumps(doc, ensure_ascii=False),
        "_source": "world",
    }
