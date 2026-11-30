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
    "ledger",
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
        if not text:
            return
        kept = [
            line
            for line in text.splitlines()
            if not re.fullmatch(r"\s*</>\s*", line)
        ]
        text = "\n".join(kept).strip()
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


# Standing place/cast law. The long "this turn relocates" hammer stays in the
# turn frame, and only when this beat actually moves or splits the party.
_SCENE_COMMIT_LAW = (
    "SITE MOVE: when the macro site changes, end with "
    "<scene_update>Exact site name</scene_update>. "
    "That tag is the only place commit — prose does not move the scene. "
    "A bare kind (cafe, road) names that kind. Omit when the site is unchanged.\n"
    "<present>Roster Name</present> once per roster person actually here. "
    "If you open a speech tag for someone not already in the scene, "
    "dialogue alone does not put them there. "
    "If the player named them, do not invent them as missing. "
    "Party split: omit scene_update and list only who stays. "
    "Never list a person the player said left.\n"
)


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
    # One short tag so the shape is visible. A full sample beat gets copied.
    # Light compiles (small models) drop even that line.
    example = "" if light else f"<{example_name}>Pass the tape.</>\n"
    scene_line = _SCENE_COMMIT_LAW if allow_scene_update else ""
    return f"""<output_contract>
Write the scene in reading order as plain prose. Wrap NPC speech in roster element tags.
Open with the exact roster display name and close with </> only. Do not repeat the name in the close.
{example}One tag holds one uninterrupted turn: every sentence that NPC says back-to-back
stays inside the same open and close. After narration, or when someone else speaks, open a new tag.
Write prose with those tags inline. Spoken words sit inside the tags.
{scene_line}{player_rule.strip()}
After the prose, one <ledger> of at most four lines, or a ledger whose only line is none.
A line is only for a change this beat. A bond already on the scene map is not a line.
A spoken bond is rel, then the two roster names, then one predicate word. Words after that word are ignored.
item, secret, and agenda use one id token already written in this prompt. A phrase is not an id. If there is no such id, omit that line.
<ledger>
rel Subject Object predicate
item Entity catalogId take
item Entity catalogId drop
secret Entity secretId
agenda Entity agendaKey
</ledger>
Names and ids must already be in the prompt. Do not explain the block.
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
