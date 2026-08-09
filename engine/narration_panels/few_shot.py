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


def narration_few_shot_from_world(
    example: Optional[Dict[str, str]],
    *,
    tier: str = "",
    roster: Optional[List[dict]] = None,
    allow_generic_fallback: bool = False,
) -> Optional[Dict[str, str]]:
    """
    Build few-shot from world's examples.json entry in spliced format.
    Returns None when no example is available and generic fallback is disallowed.
    """
    if not example or not isinstance(example, dict):
        return _generic_spliced_few_shot() if allow_generic_fallback else None

    inp = str(example.get("input") or "").strip()
    out_prose = str(example.get("output") or "").strip()
    if not inp or not out_prose:
        return _generic_spliced_few_shot() if allow_generic_fallback else None

    doc = prose_example_to_narration_document(out_prose, roster=roster)
    return {
        "input": inp,
        "output": json.dumps(doc, ensure_ascii=False),
    }
