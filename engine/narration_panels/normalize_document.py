"""Normalize narrator JSON that mixes legacy ``Name: \"…\"`` prose into marker-spliced shape."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from engine.narration_panels.schemas import MARKER_RE, resolve_roster_speaker

# Apostrophes inside a word are contractions, not quote marks.
_DOUBLE_QUOTE_BODY = r'["“«]([^"”»]+)["”»]'
_SINGLE_QUOTE_BODY = r"(?<![A-Za-z])['‘]([^'’]+)['’](?![A-Za-z])"
_LEGACY_LINE_DIALOGUE_RE = re.compile(
    r"^\s*([A-Za-z][A-Za-zÀ-ÿ\s'-]{1,40}):\s*(?:"
    + _DOUBLE_QUOTE_BODY
    + r"|"
    + _SINGLE_QUOTE_BODY
    + r")\s*$",
    re.IGNORECASE,
)
_SOLO_QUOTED_LINE_RE = re.compile(
    r"^\s*(?:" + _DOUBLE_QUOTE_BODY + r"|" + _SINGLE_QUOTE_BODY + r")\s*$"
)


def quoted_dialogue_text(match: re.Match[str], *, skip: int = 0) -> str:
    """Spoken text from a double- or single-quoted dialogue match."""
    for group in match.groups()[skip:]:
        if group:
            return str(group).strip()
    return ""


def narration_contains_legacy_dialogue_lines(narration: str) -> bool:
    """True when narration still uses screenplay ``Speaker: \"…\"`` lines."""
    for line in str(narration or "").splitlines():
        if _LEGACY_LINE_DIALOGUE_RE.match(line.strip()):
            return True
    return False


def _next_dialogue_id(existing: List[dict]) -> int:
    highest = 0
    for row in existing:
        if not isinstance(row, dict):
            continue
        m = re.match(r"^D(\d+)$", str(row.get("id") or "").strip())
        if m:
            highest = max(highest, int(m.group(1)))
    return highest + 1


def _is_narration_prose_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    if len(stripped) > 240:
        return True
    first = stripped.split(maxsplit=1)[0] if stripped else ""
    if first.endswith(",") and len(first) >= 3:
        return False
    if re.search(
        r"\b(she|he|they)\s+(?:"
        r"stares|heaves|shoves|slides|clambers|sighs|turns|looks|walks|runs|"
        r"offers|tells|masks|waits|nods|glares|says|mutters|whispers"
        r")\b",
        stripped,
        re.I,
    ):
        return True
    if len(stripped.split()) >= 18 and re.search(
        r"\b(she|he|they|her|his|their)\b",
        stripped,
        re.I,
    ):
        return True
    return False


def _bare_speech_line(line: str, *, last_speaker: Optional[str]) -> bool:
    """Heuristic: unquoted single line that continues the previous speaker."""
    stripped = line.strip()
    if not stripped or not last_speaker:
        return False
    if MARKER_RE.search(stripped):
        return False
    if _LEGACY_LINE_DIALOGUE_RE.match(stripped) or _SOLO_QUOTED_LINE_RE.match(stripped):
        return False
    if _is_narration_prose_line(stripped):
        return False
    if len(stripped) > 200:
        return False
    if re.search(r"\b(I'm|I've|I'll|I am|we're|we are|Yeah|Okay|Ok|Fine|Wait|Come on|Look)\b", stripped, re.I):
        return True
    first = stripped.split(maxsplit=1)[0] if stripped else ""
    if first.endswith(",") and len(first) >= 3:
        return True
    return False


def _append_dialogue_row(
    dialogue: List[dict],
    *,
    speaker: str,
    text: str,
    next_num: int,
) -> Tuple[str, int]:
    did = f"D{next_num}"
    dialogue.append({"id": did, "speaker": speaker, "text": text.strip()})
    return did, next_num + 1


def normalize_structured_narration_document(
    doc: Dict[str, Any],
    *,
    active_roster: Optional[list] = None,
) -> Dict[str, Any]:
    """
    Hoist legacy ``Name: \"quote\"`` (and following unquoted reply lines) out of
    ``narration`` into ``dialogue`` rows with ``[[Dn:Speaker]]`` markers.
    """
    narration = str(doc.get("narration") or "")
    dialogue: List[dict] = [
        dict(r) for r in (doc.get("dialogue") or []) if isinstance(r, dict)
    ]
    next_num = _next_dialogue_id(dialogue)
    last_speaker: Optional[str] = None

    out_lines: List[str] = []
    for line in narration.split("\n"):
        stripped = line.strip()
        if not stripped:
            out_lines.append("")
            last_speaker = last_speaker
            continue

        legacy = _LEGACY_LINE_DIALOGUE_RE.match(stripped)
        if legacy:
            raw_speaker = legacy.group(1).strip()
            spoken = quoted_dialogue_text(legacy, skip=1)
            speaker = resolve_roster_speaker(raw_speaker, active_roster, fuzzy=True) or raw_speaker
            did, next_num = _append_dialogue_row(
                dialogue, speaker=speaker, text=spoken, next_num=next_num
            )
            out_lines.append(f"[[{did}:{speaker}]]")
            last_speaker = speaker
            continue

        solo = _SOLO_QUOTED_LINE_RE.match(stripped)
        if solo and last_speaker:
            spoken = quoted_dialogue_text(solo)
            did, next_num = _append_dialogue_row(
                dialogue, speaker=last_speaker, text=spoken, next_num=next_num
            )
            out_lines.append(f"[[{did}:{last_speaker}]]")
            continue

        if _bare_speech_line(stripped, last_speaker=last_speaker):
            did, next_num = _append_dialogue_row(
                dialogue, speaker=last_speaker, text=stripped, next_num=next_num
            )
            out_lines.append(f"[[{did}:{last_speaker}]]")
            continue

        if MARKER_RE.search(stripped):
            m = list(MARKER_RE.finditer(stripped))[-1]
            hint = m.group(2).strip()
            resolved = resolve_roster_speaker(hint, active_roster, fuzzy=True)
            if resolved:
                last_speaker = resolved
        out_lines.append(line)

    normalized_narration = "\n".join(out_lines).strip()
    return {"narration": normalized_narration, "dialogue": dialogue}
