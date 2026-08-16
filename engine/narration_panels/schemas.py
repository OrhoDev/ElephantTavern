"""Dynamic JSON Schema for marker-spliced narration."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set

MARKER_RE = re.compile(r"\[\[D(\d+):([^\]]*)\]\]")

# Legacy beat types kept for backward-compat parsing only.
BEAT_TYPES = frozenset({"narration", "action", "dialogue", "thought"})
SEGMENT_TYPES = frozenset({"narration", "dialogue"})


def _roster_names(active_roster: List[dict]) -> List[str]:
    names: List[str] = []
    for row in active_roster or []:
        if isinstance(row, dict):
            nm = str(row.get("name") or "").strip()
            if nm:
                names.append(nm)
    return names


def build_narration_schema(active_roster: List[dict]) -> Dict[str, Any]:
    """Roster-aware schema: one narration string + dialogue array with marker ids."""
    speaker_names = _roster_names(active_roster)
    speaker_enum: List[str] = list(dict.fromkeys(speaker_names + ["Narrator"]))

    dialogue_item_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "id": {"type": "string", "pattern": "^D[0-9]+$"},
            "speaker": {"type": "string", "enum": speaker_enum},
            "text": {"type": "string"},
        },
        "required": ["id", "speaker", "text"],
        "additionalProperties": False,
    }

    return {
        "type": "object",
        "properties": {
            "narration": {"type": "string", "minLength": 200},
            "dialogue": {
                "type": "array",
                "items": dialogue_item_schema,
            },
        },
        "required": ["narration", "dialogue"],
        "additionalProperties": False,
    }


def allowed_speakers(active_roster: List[dict]) -> Set[str]:
    return set(_roster_names(active_roster)) | {"Narrator"}


def resolve_roster_speaker(name: str, active_roster: Optional[List[dict]] = None) -> Optional[str]:
    """Return the canonical roster name, or None if the speaker is not on the roster."""
    raw = str(name or "").strip()
    if not raw:
        return None
    allowed = allowed_speakers(active_roster or [])
    if raw in allowed:
        return raw
    low = raw.lower()
    for candidate in allowed:
        if candidate.lower() == low:
            return candidate
    return None


_PATCH_PANEL_TYPES = frozenset({
    "narration",
    "explanation",
    "dialogue",
    "thought",
    "impact",
    "exclamation",
    "system",
    "sys_event",
    "user_action",
    "action",
    "status",
})
_SPEAKER_PANEL_TYPES = frozenset({"dialogue", "thought"})


def validate_patched_panels(
    panels: Any,
    *,
    active_roster: Optional[List[dict]] = None,
) -> tuple[Optional[List[dict]], Optional[str]]:
    """Reject empty or unknown-speaker panel lists before they become canon."""
    if not isinstance(panels, list) or not panels:
        return None, "panels must be a non-empty list"
    out: List[dict] = []
    has_text = False
    for i, panel in enumerate(panels):
        if not isinstance(panel, dict):
            return None, f"panels[{i}] is not an object"
        ptype = str(panel.get("type") or "narration").strip() or "narration"
        if ptype not in _PATCH_PANEL_TYPES:
            return None, f"panels[{i}]: unsupported type {ptype!r}"
        text = str(panel.get("text") or "").strip()
        if text:
            has_text = True
        speaker = str(panel.get("speaker") or "").strip()
        if ptype in _SPEAKER_PANEL_TYPES and speaker:
            resolved = resolve_roster_speaker(speaker, active_roster)
            if resolved is None:
                return None, f"speaker {speaker!r} not on active roster"
            speaker = resolved
        elif ptype in _SPEAKER_PANEL_TYPES and not speaker:
            # Unattributed dialogue is allowed; do not invent a speaker.
            pass
        elif speaker and ptype not in _SPEAKER_PANEL_TYPES:
            speaker = ""
        row = dict(panel)
        row["type"] = ptype
        row["text"] = str(panel.get("text") or "")
        if speaker:
            row["speaker"] = speaker
        else:
            row.pop("speaker", None)
        out.append(row)
    if not has_text:
        return None, "panels must contain narration text"
    return out, None


def validate_dialogue_row(row: dict, *, active_roster: Optional[List[dict]] = None) -> Optional[str]:
    if not isinstance(row, dict):
        return "dialogue row is not an object"
    did = str(row.get("id") or "").strip()
    if not did or not re.match(r"^D[0-9]+$", did):
        return f"invalid dialogue id: {did!r}"
    speaker = str(row.get("speaker") or "").strip()
    if not speaker:
        return "dialogue requires speaker"
    if active_roster is not None and speaker not in allowed_speakers(active_roster):
        return f"speaker {speaker!r} not on active roster"
    text = str(row.get("text") or "").strip()
    if not text:
        return "empty dialogue text"
    return None


def validate_narration_document(
    doc: Any,
    *,
    active_roster: Optional[List[dict]] = None,
) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    if not isinstance(doc, dict):
        return None, "document is not an object"
    narration = doc.get("narration")
    if not isinstance(narration, str) or not narration.strip():
        return None, "narration must be a non-empty string"
    dialogue = doc.get("dialogue")
    if not isinstance(dialogue, list):
        return None, "dialogue must be an array"

    out_dialogue: List[dict] = []
    for i, row in enumerate(dialogue):
        err = validate_dialogue_row(row, active_roster=active_roster)
        if err:
            return None, f"dialogue[{i}]: {err}"
        out_dialogue.append(
            {
                "id": str(row["id"]).strip(),
                "speaker": str(row["speaker"]).strip(),
                "text": str(row["text"]).strip(),
            }
        )

    return {"narration": narration.strip(), "dialogue": out_dialogue}, None


def validate_beat(beat: dict, *, active_roster: Optional[List[dict]] = None) -> Optional[str]:
    """Legacy beat validation for backward-compat stream parser."""
    if not isinstance(beat, dict):
        return "beat is not an object"
    beat_type = str(beat.get("type") or "").strip()
    if beat_type not in BEAT_TYPES:
        return f"invalid beat type: {beat_type!r}"
    text = str(beat.get("text") or "").strip()
    if not text:
        return "empty beat text"
    speaker = beat.get("speaker")
    if beat_type == "narration":
        if speaker is not None and str(speaker).strip():
            return "narration beat must not have speaker"
        return None
    if speaker is None or not str(speaker).strip():
        return f"{beat_type} beat requires speaker"
    spk = str(speaker).strip()
    if active_roster is not None and spk not in allowed_speakers(active_roster):
        return f"speaker {spk!r} not on active roster"
    return None


def validate_beats_document(
    doc: Any,
    *,
    active_roster: Optional[List[dict]] = None,
) -> tuple[Optional[List[dict]], Optional[str]]:
    """Legacy beats[] document validation."""
    if not isinstance(doc, dict):
        return None, "document is not an object"
    beats = doc.get("beats")
    if not isinstance(beats, list) or not beats:
        return None, "beats must be a non-empty array"
    out: List[dict] = []
    for i, beat in enumerate(beats):
        err = validate_beat(beat, active_roster=active_roster)
        if err:
            return None, f"beat[{i}]: {err}"
        out.append(
            {
                "type": str(beat["type"]).strip(),
                "text": str(beat["text"]).strip(),
                **(
                    {"speaker": str(beat["speaker"]).strip()}
                    if beat.get("speaker") is not None and str(beat.get("speaker") or "").strip()
                    else {}
                ),
            }
        )
    return out, None
