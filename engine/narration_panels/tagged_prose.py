"""Roster-element tagged narrator prose (eval / future tagged_prose mode).

Models write scenes in order with NPC lines inside ``<Roster Name>…</Roster Name>``.
Python maps tags to the same segment shape as marker-spliced JSON.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from engine.narration_panels.schemas import resolve_roster_speaker
from engine.narration_panels.splice import merge_consecutive_narration

# Engine-owned narrator tags — never treat as roster dialogue wrappers.
_RESERVED_TAG_NAMES = frozenset({
    "narration",
    "scene_update",
    "present",
    "world_update",
    "analysis",
    "player_action",
    "narrator_response",
    "user_action",
    "turn_frame",
    "output_contract",
    "social_take",
    "social_stage",
})


def _roster_tag_names(active_roster: Sequence[dict]) -> List[str]:
    names: List[str] = []
    for row in active_roster or []:
        if not isinstance(row, dict):
            continue
        if row.get("is_player"):
            continue
        nm = str(row.get("name") or "").strip()
        if nm and nm not in _RESERVED_TAG_NAMES:
            names.append(nm)
    if "Narrator" not in names:
        names.append("Narrator")
    # Longest first so "Kim Pine" wins over "Kim" if both existed.
    return sorted(set(names), key=len, reverse=True)


def _roster_tag_aliases(active_roster: Sequence[dict]) -> List[str]:
    """Tag open names: full roster strings plus unique first-name shortcuts."""
    full = _roster_tag_names(active_roster)
    token_map: dict[str, List[str]] = {}
    for name in full:
        if name == "Narrator":
            continue
        token = name.split()[0] if name.split() else name
        token_map.setdefault(token.lower(), []).append(name)
    aliases = list(full)
    for token, owners in token_map.items():
        if len(owners) == 1 and token.lower() != owners[0].lower():
            aliases.append(owners[0].split()[0])
    return sorted(set(aliases), key=len, reverse=True)


def _build_tag_open_re(names: Sequence[str]) -> Optional[re.Pattern[str]]:
    if not names:
        return None
    parts = [re.escape(n) for n in names]
    return re.compile(
        r"<\s*(" + "|".join(parts) + r")\s*>",
        re.IGNORECASE,
    )


def drop_unknown_speaker_spans(
    prose: str,
    active_roster: Optional[Sequence[dict]] = None,
) -> Tuple[str, List[str]]:
    """Remove closed tags whose name is not on the roster.

    Reserved engine tags stay. Untagged prose that merely names someone stays.
    The warning list uses ``unknown_speaker:<label>``.
    """
    raw = str(prose or "")
    if not raw:
        return raw, []
    roster = list(active_roster or [])
    warnings: List[str] = []

    def _replace(match: re.Match[str]) -> str:
        label = str(match.group(1) or "").strip()
        if not label or label.lower() in _RESERVED_TAG_NAMES:
            return match.group(0)
        if resolve_roster_speaker(label, roster, fuzzy=True):
            return match.group(0)
        warnings.append(f"unknown_speaker:{label}")
        return ""

    cleaned = _CLOSED_SPEAKER_TAG_RE.sub(_replace, raw)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned, warnings


_CLOSED_SPEAKER_TAG_RE = re.compile(
    r"<\s*([^<>/][^<>]{0,80}?)\s*>(.*?)</\s*\1\s*>",
    re.IGNORECASE | re.DOTALL,
)


def strip_narration_wrapper(prose: str) -> str:
    text = str(prose or "").strip()
    m = re.search(r"<\s*narration\b[^>]*>(.*)</\s*narration\s*>", text, re.IGNORECASE | re.DOTALL)
    if m:
        return m.group(1).strip()
    return text


def speaker_close_re(tag_label: str) -> re.Pattern:
    """Close is ``</>`` or the older ``</Name>``. The open tag supplies the name.

    Models sometimes emit a stray ``&`` before the close (``&</>``); accept that too.
    """
    name = re.escape(str(tag_label or "").strip())
    return re.compile(rf"&?</\s*(?:{name})?\s*>", re.IGNORECASE)


def tagged_prose_to_segments(
    prose: str,
    *,
    active_roster: Optional[List[dict]] = None,
    merge_narration: bool = True,
) -> Tuple[List[dict], dict]:
    """Parse tagged prose into narration/dialogue segments.

    A closed tag whose name is not on the roster is dropped, inner text included.
    Unclosed tags: remainder after ``<`` is narration.
    """
    diag: dict = {"warnings": []}
    raw, dropped = drop_unknown_speaker_spans(
        strip_narration_wrapper(prose),
        active_roster,
    )
    if dropped:
        diag["warnings"].extend(dropped)
    if not raw:
        return [], diag

    roster = list(active_roster or [])
    names = _roster_tag_aliases(roster)
    open_re = _build_tag_open_re(names)
    if open_re is None:
        return [{"type": "narration", "text": raw}], diag

    segments: List[dict] = []
    pos = 0
    length = len(raw)

    def push_narration(chunk: str) -> None:
        text = str(chunk or "").strip()
        if text:
            segments.append({"type": "narration", "text": text})

    while pos < length:
        m = open_re.search(raw, pos)
        if not m:
            push_narration(raw[pos:])
            break
        if m.start() > pos:
            push_narration(raw[pos : m.start()])
        tag_label = m.group(1)
        open_end = m.end()
        close_m = speaker_close_re(tag_label).search(raw, open_end)
        if not close_m:
            diag["warnings"].append(f"unclosed_tag:{tag_label}")
            push_narration(raw[open_end - len(m.group(0)) :])
            break
        inner = raw[open_end : close_m.start()].strip()
        speaker = resolve_roster_speaker(tag_label, roster, fuzzy=True)
        if not speaker:
            diag["warnings"].append(f"unknown_speaker:{tag_label}")
        elif inner:
            segments.append({"type": "dialogue", "speaker": speaker, "text": inner})
        pos = close_m.end()

    if merge_narration:
        segments = merge_consecutive_narration(segments)
    return segments, diag


def compose_tagged_prose_output_contract(
    active_roster: Sequence[dict],
    *,
    allow_scene_update: bool = False,
    light: bool = False,
    player_name: str = "",
) -> str:
    """Model-facing contract for tagged prose (live narrator wire format)."""
    names = [n for n in _roster_tag_names(active_roster) if n != "Narrator"]
    example_name = names[0] if names else "Kim Pine"
    player = str(player_name or "").strip()
    player_rule = (
        f" Spoken lines are for NPCs. {player} stays in the prose around them."
        if player
        else " Spoken lines are for NPCs in <active_entities>."
    )
    scene_line = ""
    if allow_scene_update:
        scene_line = (
            "SITE MOVE (required when the beat arrives somewhere new): after the prose, "
            "append on its own line <scene_update>Site name</scene_update>. "
            "That tag is the only place commit — describing the venue, saying you arrived, "
            "or having a character confirm it does not move the scene. "
            "Prefer a named place (Cameron House, Ember Market, Chaos Theatre). "
            "A bare kind (cafe, road, sidewalk) names that kind, not a second cafe. "
            "Omit only when the macro site is unchanged.\n"
            "When a set character is actually there, append one tag per person, roster name only: "
            "<present>Scott Pilgrim</present>. Never a bartender, a bouncer, or some guy.\n"
            "If the player named a roster character for this place or beat, emit <present> "
            "for that exact name — do not invent them as missing or already gone.\n"
            "If you open a roster speech tag for someone who is not already in the active "
            "scene cast, you MUST also emit <present> for that exact roster name on this turn — "
            "dialogue alone does not put them in the scene.\n"
            "Party split (player stays, others leave): omit scene_update. Emit <present> "
            "only for who remains with the player; listing someone keeps them, omitting "
            "them removes them. Never list a person the player said left.\n"
        )
    return f"""<output_contract>
Write the scene in reading order as plain prose. Wrap NPC speech in roster element tags.
Open with the exact roster display name and close with </> only. Do not repeat the name in the close.
<{example_name}>The radiator just kicked the pipe. I'm not getting up. Pass me the tape before it rolls under the couch.</>
One tag holds one uninterrupted turn: every sentence that NPC says back-to-back
stays inside the same open and close. After narration, or when someone else speaks, open a new tag.
Write prose with those tags inline. Spoken words sit inside the tags.
{scene_line}The scene is the whole reply.{player_rule}
</output_contract>"""


def format_segments_as_tagged_text(segments: List[dict]) -> str:
    """Rebuild canonical tagged narrator text from segments (history / console)."""
    parts: List[str] = []
    for seg in segments or []:
        if not isinstance(seg, dict):
            continue
        text = str(seg.get("text") or "").strip()
        if not text:
            continue
        if str(seg.get("type") or "") == "dialogue":
            speaker = str(seg.get("speaker") or "Narrator").strip() or "Narrator"
            parts.append(f"<{speaker}>{text}</>")
        else:
            parts.append(text)
    return "\n\n".join(parts).strip()


def replace_output_contract(system_prompt: str, new_contract: str) -> str:
    """Swap the ``<output_contract>`` block in a compiled system prompt."""
    text = str(system_prompt or "")
    if re.search(r"<output_contract\b", text, re.IGNORECASE):
        return re.sub(
            r"<output_contract\b[^>]*>.*?</output_contract>",
            new_contract.strip(),
            text,
            count=1,
            flags=re.IGNORECASE | re.DOTALL,
        )
    return f"{text.rstrip()}\n\n{new_contract.strip()}"
