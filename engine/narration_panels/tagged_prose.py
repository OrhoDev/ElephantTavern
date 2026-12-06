"""Roster-element tagged narrator prose.

Models write scenes in order with NPC lines inside ``<Roster Name>…</Roster Name>``.
A bare ``</>`` still parses. The prompt teaches the named close.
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
    # Longest first so "Ren Carver" wins over "Ren" if both existed.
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


def roster_speakers_after_scene_update(
    raw: str,
    active_roster: Optional[Sequence[dict]] = None,
) -> List[str]:
    """Roster speakers whose speech tag follows the first place tag.

    Speech before ``<scene_update>`` is the place being left. A name that is
    not already on the roster is not returned.
    """
    text = str(raw or "")
    match = re.search(
        r"<\s*scene_update\b[^>]*>.*?</\s*scene_update\s*>",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return []
    segments, _diag = tagged_prose_to_segments(
        text[match.end() :],
        active_roster=active_roster,
    )
    names: List[str] = []
    for seg in segments:
        if str(seg.get("type") or "") != "dialogue":
            continue
        speaker = str(seg.get("speaker") or "").strip()
        if not speaker or speaker.lower() == "narrator" or speaker in names:
            continue
        names.append(speaker)
    return names


def narration_for_final_roster(
    prose: str,
    active_roster: Optional[Sequence[dict]] = None,
) -> Tuple[str, List[dict], List[str]]:
    """Drop speech tags for people who are not on the roster. Prose stays.

    Returns the text, rebuilt segments, and ``unknown_speaker`` warnings.
    An empty warning list means the text and the caller's segments are unchanged.
    """
    cleaned, warnings = drop_unknown_speaker_spans(prose, active_roster)
    if not warnings:
        return str(prose or ""), [], []
    segments, _diag = tagged_prose_to_segments(
        cleaned,
        active_roster=list(active_roster or []),
    )
    if segments:
        return format_segments_as_tagged_text(segments), segments, warnings
    return cleaned, [], warnings


_CLOSED_SPEAKER_TAG_RE = re.compile(
    r"<\s*([^<>/][^<>]{0,80}?)\s*>(.*?)(?:</\s*\1\s*>|&?</\s*>)",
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
        text = re.sub(
            r"(?is)<\s*(?:scene_update|present|ledger)\b[^>]*>.*?</\s*(?:scene_update|present|ledger)\s*>",
            "",
            text,
        )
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
            spoken = re.sub(r"[ \t]*\n+[ \t]*", " ", inner)
            spoken = re.sub(r" {2,}", " ", spoken).strip()
            if spoken:
                segments.append({"type": "dialogue", "speaker": speaker, "text": spoken})
        pos = close_m.end()

    if merge_narration:
        segments = merge_consecutive_narration(segments)
    return segments, diag


# Standing place/cast law. The copyable sample opens with the place tag.
_SCENE_COMMIT_LAW = (
    "Site changes: the place in <now> is where this beat opened, not where it must "
    "end. When the action has already reached a different authored establishment, "
    "this beat is that place. Open with <scene_update>Named establishment</scene_update> "
    "before any prose, using an authored place name, then write the beat at that place. "
    "The sentence count is the prose only. The curb and the sidewalk of the place "
    "in <now> keep that place's name. A generic kind like cafe or road names that kind. "
    "Python updates location from that tag alone. Omit the tag while the beat stays "
    "at the place in <now>, and start with the prose.\n"
    "Company changes: before the prose, append one <present>Roster Name</present> per "
    "roster character who belongs in the scene whenever company shifts. On a move, "
    "those tags follow the place tag and still precede the prose. On a move with no "
    "<present> tags, the people already with the player come along. List who came when "
    "someone stays behind or someone new joins, keeping people who stayed behind off "
    "the list and out of dialogue, and honoring anyone the player asked to meet at the "
    "new site. On a party split or stay where someone leaves or joins, omit "
    "<scene_update>, open with <present> for everyone still with the player, excluding "
    "anyone who left, then write the prose. Include any newly speaking roster character "
    "in <present>, since dialogue alone does not add them to the cast.\n"
)


def scene_example_place_names(
    places: Sequence[dict],
    *,
    current_scene: str = "",
    limit: int = 2,
) -> List[str]:
    """Other authored sites to show inside the place-tag samples.

    Root places only. The current scene is the stay case, so it is not a sample
    destination. Rooms under a parent stay out; the tag names the establishment.
    """
    current = re.sub(r"[^a-z0-9]", "", str(current_scene or "").lower())
    names: List[str] = []
    seen: set[str] = set()
    for row in places or []:
        if not isinstance(row, dict) or str(row.get("parent") or "").strip():
            continue
        name = str(row.get("name") or "").strip()
        key = re.sub(r"[^a-z0-9]", "", name.lower())
        if not name or not key or key == current or key in seen:
            continue
        seen.add(key)
        names.append(name)
        if len(names) >= max(1, int(limit)):
            break
    return names


def roster_speech_example_names(
    active_roster: Sequence[dict],
    *,
    player_name: str = "",
    limit: int = 1,
) -> List[str]:
    """NPC display names safe to show inside the speech sample.

    Session cast only. The kernel stays free of baked character names.
    """
    player = str(player_name or "").strip().lower()
    names: List[str] = []
    for row in active_roster or []:
        if not isinstance(row, dict) or row.get("is_player"):
            continue
        nm = str(row.get("name") or "").strip()
        if not nm or nm.lower() in _RESERVED_TAG_NAMES or nm.lower() == player:
            continue
        if nm not in names:
            names.append(nm)
        if len(names) >= max(1, int(limit)):
            break
    return names


def _scene_tag_examples(
    speech_example: str,
    place_names: Sequence[str],
) -> str:
    """Worked openings. A placeholder site name is what the model skipped."""
    speech = str(speech_example or "").strip()
    names = [str(name or "").strip() for name in place_names if str(name or "").strip()]
    if not names:
        return "<scene_update>Exact site name</scene_update>\n"
    lines = [
        "Copy this opening when the beat reaches a different named establishment than <now>.",
        "The place tag is the first line. The prose follows, and its name is the place this beat reached.",
    ]
    for name in names:
        lines.append(f"<scene_update>{name}</scene_update>")
        if speech:
            lines.append(speech)
    return "\n".join(lines) + "\n"


def compose_tagged_prose_output_contract(
    active_roster: Sequence[dict],
    *,
    allow_scene_update: bool = False,
    light: bool = False,
    player_name: str = "",
    places: Sequence[dict] | None = None,
    current_scene: str = "",
) -> str:
    """Model-facing contract for tagged prose (live narrator wire format).

    ``light`` used to drop the only speech sample. Compact and full compiles
    both keep it, because that line is the shape small models copy.
    """
    _ = light
    player = str(player_name or "").strip()
    player_rule = (
        f"Spoken tags belong to NPCs only; keep {player} in the surrounding narration."
        if player
        else "Spoken tags belong to NPCs in <active_entities> only."
    )
    sample_names = roster_speech_example_names(active_roster, player_name=player)
    if sample_names:
        shown = sample_names[0]
        example = f"<{shown}>Spoken line here.</{shown}>\n"
    else:
        # No cast yet. The words are a slot, and the sentence above says so.
        example = "<Exact display name>Spoken line here.</Exact display name>\n"
    # Worked endings use other authored sites. The law below says when to emit one.
    scene_example = ""
    if allow_scene_update:
        scene_example = _scene_tag_examples(
            example,
            scene_example_place_names(
                list(places or []),
                current_scene=current_scene,
            ),
        )
    close_peers = (
        "<scene_update>, <present>, and <ledger>"
        if allow_scene_update
        else "<ledger>"
    )
    scene_line = _SCENE_COMMIT_LAW if allow_scene_update else ""
    return f"""<output_contract>
Write the scene in reading order as plain prose, wrapping each NPC's spoken lines inline in roster element tags.
When this beat reaches a different named establishment than <now>, the first line is the place tag, then any company tags, then the prose.
The element name is that NPC's exact display name from <active_entities>. The close tag repeats that same name, as {close_peers} do.
{example}Keep one uninterrupted speech inside a single element. Open a new element after narration, or when someone else speaks.
{scene_example}{scene_line}{player_rule}
At the very end, append one <ledger> block of at most four lines only for durable changes created in this beat (omit the block otherwise, and skip bonds already on the scene map).
Use exact names and ids already in this prompt, with no commentary around the block. A spoken bond takes rel, the two roster names, and one predicate word; item, secret, and agenda take an id token already in this prompt (omit any line without a matching id):
<ledger>
rel Subject Object predicate
item Entity catalogId take
item Entity catalogId drop
secret Entity secretId
agenda Entity agendaKey
</ledger>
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
