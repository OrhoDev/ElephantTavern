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


def _tagged_prose_few_shot() -> Dict[str, str]:
    """Format-only tagged prose (multiple tags per NPC allowed)."""
    return {
        "input": (
            "FORMAT ONLY. Wrap spoken lines in roster tags; multiple tags per beat are fine. "
            "Do not copy this scene."
        ),
        "output": (
            "Kim Pine drums two fingers on the amp and doesn't look up.\n"
            "<Kim Pine>You're late. Again.</Kim Pine>\n"
            "She angles the mic stand away from the door.\n"
            "<Kim Pine>If Scott shows, tell him the set list changed.</Kim Pine>"
        ),
    }


def _compact_spliced_few_shot() -> Dict[str, str]:
    """One-beat format shot for small models. Same shape as the live contract, less to copy."""
    doc = {
        "narration": "Dana folds the receipt once and leaves it on the chair arm. [[D1:Dana]]",
        "dialogue": [
            {
                "id": "D1",
                "speaker": "Dana",
                "text": "They said twenty minutes. It's been forty.",
            }
        ],
    }
    return {
        "input": "FORMAT ONLY. One spoken line. Marker in narration, words in dialogue. Do not copy this scene.",
        "output": json.dumps(doc, ensure_ascii=False),
    }


def _generic_spliced_few_shot() -> Dict[str, str]:
    """Format-only example: compound staging + uneven spoken lines."""
    doc = {
        "narration": (
            "Dana shifts the paper bag from one knee to the other and watches the second hand "
            "on the wall clock skip. [[D1:Dana]] Marcus stays in the plastic chair with his "
            "hands in his jacket pockets, then leans over to read the number on the ticket "
            "stub in her fist. [[D2:Marcus]] [[D3:Dana]]"
        ),
        "dialogue": [
            {
                "id": "D1",
                "speaker": "Dana",
                "text": (
                    "They said twenty minutes. I'm not walking back across the lot "
                    "for a different copy."
                ),
            },
            {
                "id": "D2",
                "speaker": "Marcus",
                "text": (
                    "The one we already picked is fine, honestly, as long as it isn't the "
                    "scratched copy from last time that skipped every other line."
                ),
            },
            {
                "id": "D3",
                "speaker": "Dana",
                "text": (
                    "That copy was fine and you know it, you just got here ten minutes "
                    "after they stopped holding it."
                ),
            },
        ],
    }
    return {
        "input": (
            "FORMAT ONLY. Do not copy this situation. "
            "Casual social beat with natural banter and mundane friction."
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
    fallback_generic_on_reject: bool = True,
    prefer_generic: bool = False,
) -> Optional[Dict[str, str]]:
    """
    Build few-shot from a world examples.json entry (retired runtime path; tests/tooling only).

    prefer_generic: use the format-only example (live narrator default).
    World vignettes teach plot, not just JSON shape — unsafe when roster or scenario differ.
    fallback_generic_on_reject: roster/scenario mismatch → generic format shot (not raw world).
    allow_generic_fallback: when no world example exists, use generic (reprime only).
    Returns None when no example is available and no fallback applies.

    On success, the returned dict includes `_source` (`world`|`generic`) for
    diagnostics; callers must strip it before sending to the LLM.
    """
    _ = tier  # retained for call-site compatibility

    def _generic_if(allowed: bool) -> Optional[Dict[str, str]]:
        if not allowed:
            return None
        shot = _generic_spliced_few_shot()
        shot["_source"] = "generic"
        return shot

    if prefer_generic:
        return _generic_if(allow_generic_fallback or fallback_generic_on_reject)

    if not example or not isinstance(example, dict):
        return _generic_if(allow_generic_fallback)

    inp = str(example.get("input") or "").strip()
    out_prose = str(example.get("output") or "").strip()
    if not inp or not out_prose:
        return _generic_if(allow_generic_fallback)

    if _example_presumes_roster_member_missing(inp, roster):
        return _generic_if(fallback_generic_on_reject)

    doc = prose_example_to_narration_document(out_prose, roster=roster)
    if not _dialogue_speakers_fit_roster(doc, roster):
        return _generic_if(fallback_generic_on_reject)

    return {
        "input": inp,
        "output": json.dumps(doc, ensure_ascii=False),
        "_source": "world",
    }


def resolve_narrator_few_shot(
    example: Optional[Dict[str, str]],
    *,
    tier: str = "",
    roster: Optional[List[dict]] = None,
    force_reprime: bool = False,
    custom_starting_scenario: bool = False,
    structured_json: bool = True,
    light: bool = False,
) -> Optional[Dict[str, str]]:
    """Retired for live play — use world ``narrator_format_few_shot`` on context if ever needed."""
    _ = (
        example,
        custom_starting_scenario,
        structured_json,
        tier,
        roster,
        force_reprime,
        light,
    )
    return None
