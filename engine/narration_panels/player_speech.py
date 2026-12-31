"""Player lines already happened. The narrator must not reassign them.

A small model will copy ``<player_dialogue>`` onto whoever is nearby, and it will
let the rest of the room answer a whisper. This module names those words in the
prompt and drops the illegal rows after the model replies.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from engine.narration_panels.schemas import resolve_roster_speaker, strip_markers_for_ids

_ONLY_HEARS_RE = re.compile(
    r"\bonly\s+([A-Za-z][^.,!?\n]{0,48}?)\s+(?:can\s+hear|hears?)\b",
    re.IGNORECASE,
)
_WHISPER_TO_RE = re.compile(
    r"\bwhisper(?:s|ed|ing)?\s+(?:it\s+)?to\s+([A-Za-z][^.,!?\n]{0,48})",
    re.IGNORECASE,
)
_NAME_SPLIT_RE = re.compile(r"\s*(?:,|&|\band\b)\s*", re.IGNORECASE)
_NOT_A_NAME = frozenset({
    "i", "me", "myself", "she", "he", "they", "them", "her", "him",
    "someone", "somebody", "everyone", "everybody", "anyone", "nobody",
})


def _norm_spoken(text: str) -> str:
    raw = str(text or "").strip().lower()
    raw = raw.replace("\u201c", '"').replace("\u201d", '"').replace("\u00ab", '"').replace("\u00bb", '"')
    raw = raw.strip().strip('"').strip("'")
    raw = re.sub(r"\s+", " ", raw)
    return raw.strip(" .!?,;:")


def player_spoken_lines(user_input: str) -> List[str]:
    """Quoted lines the player already said this turn, in order."""
    from engine.message_format import load_prose_markers
    from engine.user_input_segments import parse_user_input_segments

    out: List[str] = []
    for seg in parse_user_input_segments(user_input, load_prose_markers()):
        if str(seg.get("type") or "") != "dialogue":
            continue
        text = str(seg.get("text") or "").strip()
        if text:
            out.append(text)
    return out


def _name_chunks(chunk: str) -> List[str]:
    parts = [p.strip(" .") for p in _NAME_SPLIT_RE.split(str(chunk or "")) if p.strip(" .")]
    kept: List[str] = []
    for part in parts:
        tokens = [t.lower() for t in re.split(r"\s+", part) if t]
        if not tokens or all(t in _NOT_A_NAME for t in tokens):
            continue
        kept.append(part)
    return kept


def private_hearers(user_input: str, roster: Optional[Sequence[dict]] = None) -> List[str]:
    """Canonical roster names who were told they alone could hear this turn."""
    text = str(user_input or "")
    chunks: List[str] = []
    for pattern in (_ONLY_HEARS_RE, _WHISPER_TO_RE):
        for match in pattern.finditer(text):
            chunks.extend(_name_chunks(match.group(1)))
    found: List[str] = []
    seen = set()
    for chunk in chunks:
        canon = resolve_roster_speaker(chunk, list(roster or []), fuzzy=True)
        if not canon or canon == "Narrator":
            continue
        key = canon.lower()
        if key in seen:
            continue
        seen.add(key)
        found.append(canon)
    return found


def _same_person(left: str, right: str) -> bool:
    a = str(left or "").strip().lower()
    b = str(right or "").strip().lower()
    if not a or not b:
        return False
    if a == b:
        return True
    a_tokens = {t for t in re.split(r"[^\w']+", a) if len(t) >= 3}
    b_tokens = {t for t in re.split(r"[^\w']+", b) if len(t) >= 3}
    if not a_tokens or not b_tokens:
        return False
    return a_tokens <= b_tokens or b_tokens <= a_tokens


def player_engagement_prompt_block(
    user_input: str,
    roster: Optional[Sequence[dict]] = None,
    *,
    player_name: str = "",
) -> str:
    """Protect player speech ownership and quiet turns without restating autonomy rules."""
    spoken = player_spoken_lines(user_input)
    if spoken:
        return player_speech_prompt_block(
            user_input, roster, player_name=player_name
        )
    who = str(player_name or "The player").strip() or "The player"
    if _has_unmarked_words(user_input):
        # Many people never type quotation marks. The narrator can tell a question from a step.
        return (
            f"{who}'s line carries no quotation marks. Whatever in it reads as said or asked was said aloud, "
            f"and the people here can answer it. Whatever reads as done or thought was not. "
            f"Write no further words for {who}."
        )
    return f"{who} did not speak aloud this turn; keep their voice silent."


def _has_unmarked_words(user_input: str) -> bool:
    from engine.message_format import load_prose_markers
    from engine.user_input_segments import parse_user_input_segments

    return any(
        str(seg.get("type") or "") == "narration" and str(seg.get("text") or "").strip()
        for seg in parse_user_input_segments(user_input, load_prose_markers())
    )


def player_speech_prompt_block(
    user_input: str,
    roster: Optional[Sequence[dict]] = None,
    *,
    player_name: str = "",
) -> str:
    """Short speech-ownership / whisper-audience note next to <user_action>."""
    spoken = player_spoken_lines(user_input)
    hearers = private_hearers(user_input, roster)
    if not spoken and not hearers:
        return ""
    who = str(player_name or "The player").strip() or "The player"
    lines: List[str] = []
    if spoken:
        quoted = " ".join(f'"{line}"' for line in spoken[:4])
        lines.append(
            f"{who} already spoke {quoted}; treat those words as spoken and leave them to {who} alone."
        )
    if hearers:
        names = ", ".join(hearers)
        lines.append(
            f"Only {names} heard those words; other people in the room remain unaware of them."
        )
    return "\n".join(lines)


def enforce_player_speech(
    doc: Dict[str, Any],
    *,
    user_input: str,
    roster: Optional[Sequence[dict]] = None,
    player_name: str = "",
) -> Tuple[Dict[str, Any], List[dict]]:
    """Drop dialogue that repeats the player or that a private aside's audience could not hear."""
    if not isinstance(doc, dict):
        return doc, []
    spoken = {_norm_spoken(line) for line in player_spoken_lines(user_input)}
    spoken.discard("")
    hearers = private_hearers(user_input, roster)
    hearer_keys = {name.lower() for name in hearers}
    player = str(player_name or "").strip()
    dropped: List[dict] = []
    kept: List[dict] = []
    drop_ids = set()
    for index, row in enumerate(doc.get("dialogue") or []):
        if not isinstance(row, dict):
            continue
        speaker = str(row.get("speaker") or "").strip()
        text = str(row.get("text") or "").strip()
        reason = ""
        if spoken and _norm_spoken(text) in spoken:
            reason = "player_line_echo"
        elif player and _same_person(speaker, player):
            reason = "player_speaker"
        elif hearer_keys and speaker and speaker.lower() not in hearer_keys:
            canon = resolve_roster_speaker(speaker, list(roster or []), fuzzy=True) or speaker
            if canon.lower() not in hearer_keys and not any(_same_person(canon, name) for name in hearers):
                reason = "not_private_hearer"
        if reason:
            did = str(row.get("id") or "").strip()
            if did:
                drop_ids.add(did)
            dropped.append({"index": index, "id": did, "speaker": speaker, "reason": reason})
            continue
        kept.append(row)
    if not dropped:
        return doc, []
    narration = strip_markers_for_ids(str(doc.get("narration") or ""), drop_ids)
    out = dict(doc)
    out["narration"] = narration
    out["dialogue"] = kept
    return out, dropped
