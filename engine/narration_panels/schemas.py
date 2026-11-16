"""Dynamic JSON Schema for marker-spliced narration."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set

MARKER_RE = re.compile(r"\[\[D(\d+):([^\]]*)\]\]")

# Legacy beat types kept for backward-compat parsing only.
BEAT_TYPES = frozenset({"narration", "action", "dialogue", "thought"})
SEGMENT_TYPES = frozenset({"narration", "dialogue"})


def _roster_names(active_roster: List[dict], *, include_player: bool = False) -> List[str]:
    names: List[str] = []
    for row in active_roster or []:
        if isinstance(row, dict):
            if row.get("is_player") and not include_player:
                continue
            nm = str(row.get("name") or "").strip()
            if nm:
                names.append(nm)
    return names


def structured_narration_enabled(context: Optional[dict] = None) -> bool:
    """Live narrator uses tagged prose; marker JSON is for import/tests/tooling."""
    _ = context
    return False


def build_narration_schema(
    active_roster: List[dict],
    *,
    context: Optional[dict] = None,
    min_narration_chars: Optional[int] = None,
) -> Dict[str, Any]:
    """Roster-aware schema: one narration string + dialogue array with marker ids."""
    min_len = min_narration_chars
    max_len = None
    if min_len is None and context is not None:
        from engine.narration_pacing import (
            narration_max_chars,
            narration_min_chars,
        )

        min_len = narration_min_chars(context)
        max_len = narration_max_chars(context)
    if min_len is None:
        min_len = 200
    if max_len is None:
        max_len = 1200
    speaker_names = _roster_names(active_roster)
    speaker_enum: List[str] = list(dict.fromkeys(speaker_names + ["Narrator"]))

    dialogue_item_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "id": {
                "type": "string",
                "pattern": "^D[0-9]+$",
                "description": "Must match a [[Dn:Speaker]] token in narration (D1, D2, … in order).",
            },
            "speaker": {
                "type": "string",
                "enum": speaker_enum,
                "description": "Roster NPC name (or Narrator); never the player character.",
            },
            "text": {
                "type": "string",
                "minLength": 1,
                # Negated first-char class only — no lookarounds. Groq/Cohere/OpenAI
                # structured outputs reject (?!…) / (?<=…) in json_schema patterns.
                # Non-raw string so \uXXXX become real chars (RE2 rejects literal \u escapes).
                "pattern": "^[^\u201c\u00ab\"].*$",
                "description": "Spoken words only — no surrounding quotes and no Name: prefix.",
            },
        },
        "required": ["id", "speaker", "text"],
        "additionalProperties": False,
    }

    properties: Dict[str, Any] = {
            "narration": {
                "type": "string",
                "minLength": int(min_len),
                "maxLength": int(max_len),
                "description": (
                    "Descriptive prose only. Where an NPC speaks, insert [[Dn:Speaker]] "
                    "in place of the line. Never use Kim Pine: \"…\" screenplay lines or "
                    "bare quoted/unquoted speech in this field."
                ),
            },
            "dialogue": {
                "type": "array",
                "description": "One row per [[Dn:Speaker]] marker in narration, same order as D1, D2, …",
                "items": dialogue_item_schema,
            },
        }
    required = ["narration", "dialogue"]
    try:
        from engine.session_locks import is_location_locked

        if context is not None and not is_location_locked(context):
            properties["scene_update"] = {
                "type": "string",
                "description": (
                    "New macro site (building, street, venue), or an empty string when "
                    "the scene does not change. Prefer a named place. A bare kind such as "
                    "cafe or road names that kind, not a second cafe."
                ),
            }
            properties["present"] = {
                "type": "array",
                "description": (
                    "World-roster names actually in this beat. One name each. "
                    "Never a role like bartender or some guy."
                ),
                "items": {"type": "string"},
            }
            required.append("scene_update")
    except Exception:
        pass

    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


def allowed_speakers(active_roster: List[dict], *, include_player: bool = False) -> Set[str]:
    return set(_roster_names(active_roster, include_player=include_player)) | {"Narrator"}


def _name_tokens(name: str) -> Set[str]:
    return {t for t in re.split(r"[^\w']+", name.lower()) if len(t) >= 3}


def resolve_roster_speaker(
    name: str,
    active_roster: Optional[List[dict]] = None,
    *,
    fuzzy: bool = False,
    include_player: bool = False,
) -> Optional[str]:
    """Return the canonical roster name, or None if the speaker is not on the roster.

    ``fuzzy`` also accepts a partial name ("Julie" -> "Julie Powers") when exactly one
    roster name shares a name token with it.
    """
    raw = str(name or "").strip()
    if not raw:
        return None
    allowed = allowed_speakers(active_roster or [], include_player=include_player)
    if raw in allowed:
        return raw
    low = raw.lower()
    for candidate in allowed:
        if candidate.lower() == low:
            return candidate
    if not fuzzy:
        return None
    tokens = _name_tokens(raw)
    if not tokens:
        return None
    hits = [c for c in allowed if c != "Narrator" and tokens & _name_tokens(c)]
    return hits[0] if len(hits) == 1 else None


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
            resolved = resolve_roster_speaker(speaker, active_roster, include_player=True)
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


def normalize_dialogue_row(
    row: Any,
    *,
    active_roster: Optional[List[dict]] = None,
) -> tuple[Optional[dict], Optional[str]]:
    """Validate one dialogue row, remapping near-miss speakers onto the roster."""
    if not isinstance(row, dict):
        return None, "dialogue row is not an object"
    did = str(row.get("id") or "").strip()
    if not did or not re.match(r"^D[0-9]+$", did):
        return None, f"invalid dialogue id: {did!r}"
    speaker = str(row.get("speaker") or "").strip()
    if not speaker:
        return None, "dialogue requires speaker"
    if active_roster is not None:
        resolved = resolve_roster_speaker(speaker, active_roster, fuzzy=True)
        if resolved is None:
            return None, f"speaker {speaker!r} not on active roster"
        speaker = resolved
    text = str(row.get("text") or "").strip()
    if not text:
        return None, "empty dialogue text"
    # Providers may drop pattern constraints; strip wrapping quotes here.
    if len(text) >= 2 and text[0] in '"\u201c\u00ab' and text[-1] in '"\u201d\u00bb':
        text = text[1:-1].strip()
        if not text:
            return None, "empty dialogue text"
    return {"id": did, "speaker": speaker, "text": text}, None


def validate_dialogue_row(row: dict, *, active_roster: Optional[List[dict]] = None) -> Optional[str]:
    return normalize_dialogue_row(row, active_roster=active_roster)[1]


def strip_markers_for_ids(narration: str, ids: Set[str]) -> str:
    """Remove ``[[Dn:...]]`` markers whose id is in ``ids`` without gluing words together."""
    if not ids:
        return narration

    def _sub(m: re.Match) -> str:
        return " " if f"D{m.group(1)}" in ids else m.group(0)

    out = MARKER_RE.sub(_sub, narration)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return re.sub(r"[ \t]+([.,;:!?])", r"\1", out).strip()


def validate_narration_document(
    doc: Any,
    *,
    active_roster: Optional[List[dict]] = None,
    normalize_legacy: bool = True,
) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Validate a narrator document; invalid dialogue rows are dropped, not fatal.

    Dropped rows (and their now-dangling markers) are listed under
    ``dropped_dialogue`` so callers can surface them in diagnostics.

    When ``normalize_legacy`` is true, legacy ``Speaker: \"…\"`` lines embedded in
    ``narration`` are hoisted into ``dialogue`` rows before validation.
    """
    if not isinstance(doc, dict):
        return None, "document is not an object"
    if normalize_legacy:
        from engine.narration_panels.normalize_document import (
            narration_contains_legacy_dialogue_lines,
            normalize_structured_narration_document,
        )

        raw_narration = str(doc.get("narration") or "")
        if narration_contains_legacy_dialogue_lines(raw_narration) or MARKER_RE.search(raw_narration):
            doc = normalize_structured_narration_document(doc, active_roster=active_roster)
    from engine.pipeline.narration import _strip_auxiliary_narrator_tags

    doc = dict(doc)
    doc["narration"] = _strip_auxiliary_narrator_tags(str(doc.get("narration") or ""))
    narration = doc.get("narration")
    if not isinstance(narration, str) or not narration.strip():
        return None, "narration must be a non-empty string"
    dialogue = doc.get("dialogue")
    if not isinstance(dialogue, list):
        return None, "dialogue must be an array"

    out_dialogue: List[dict] = []
    dropped: List[dict] = []
    for i, row in enumerate(dialogue):
        clean, err = normalize_dialogue_row(row, active_roster=active_roster)
        if clean is None:
            did = str(row.get("id") or "").strip() if isinstance(row, dict) else ""
            dropped.append({"index": i, "id": did, "reason": err})
            continue
        out_dialogue.append(clean)

    kept_ids = {row["id"] for row in out_dialogue}
    dangling = {d["id"] for d in dropped if d["id"] and d["id"] not in kept_ids}
    narration = strip_markers_for_ids(narration, dangling).strip()
    if not MARKER_RE.sub("", narration).strip() and not out_dialogue:
        return None, "narration must be a non-empty string"

    marker_ids = {f"D{m.group(1)}" for m in MARKER_RE.finditer(narration)}
    orphan_markers = marker_ids - kept_ids
    if orphan_markers:
        narration = strip_markers_for_ids(narration, orphan_markers).strip()

    from engine.narration_panels.normalize_document import narration_contains_legacy_dialogue_lines

    if narration_contains_legacy_dialogue_lines(narration):
        return None, 'narration must not contain Speaker: "…" lines; use [[Dn:Speaker]] markers'

    out: Dict[str, Any] = {"narration": narration, "dialogue": out_dialogue}
    scene_up = str(doc.get("scene_update") or doc.get("scene") or "").strip()
    if scene_up and scene_up.lower() != "none":
        out["scene_update"] = scene_up
    present_raw = doc.get("present")
    present_names: List[str] = []
    if isinstance(present_raw, str):
        present_names = [part.strip() for part in present_raw.split(",")]
    elif isinstance(present_raw, list):
        present_names = [str(part or "").strip() for part in present_raw]
    present_names = [name for name in present_names if name and name.lower() != "none"]
    if present_names:
        out["present"] = present_names
    if dropped:
        out["dropped_dialogue"] = dropped
    return out, None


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
