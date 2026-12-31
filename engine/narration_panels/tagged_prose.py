"""Roster-element tagged narrator prose.

Models write scenes in order with NPC lines inside ``<Roster Name>…</Roster Name>``.
A bare ``</>`` still parses. The prompt teaches the named close.
Python maps tags to the same segment shape as marker-spliced JSON.
"""

from __future__ import annotations

import re
from typing import List, Optional, Sequence, Tuple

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


_SCENE_TAG_RE = re.compile(
    r"<\s*scene_update\b[^>]*>([^<]*?)(?:</\s*scene_update\s*>|&?</\s*>)",
    re.DOTALL | re.IGNORECASE,
)


def _catalog_site_label(label: str, context: Optional[dict]) -> str:
    """Fold a place tag the way scene commit does, before sites are compared.

    ``the Ember Market`` is Ember Market when that catalog name exists.
    A label the catalog does not know stays itself.
    """
    raw = " ".join(str(label or "").split())
    if not raw:
        return ""
    from engine.location.travel import authored_or_current_for_minor

    folded = authored_or_current_for_minor(
        raw, context if isinstance(context, dict) else None
    )
    return " ".join(str(folded or raw).split())


def drop_later_conflicting_scene_tag(
    prose: str,
    *,
    context: Optional[dict] = None,
) -> Tuple[str, List[str]]:
    """Drop from a later place tag that names a different site.

    The first ``<scene_update>`` is the place. A later tag for another site,
    and the prose after it, do not stay in the beat. A leading ``the`` on a
    catalog name is the same site.
    """
    text = str(prose or "")
    matches = list(_SCENE_TAG_RE.finditer(text))
    if len(matches) < 2:
        return text, []
    first = " ".join(str(matches[0].group(1) or "").split())
    if not first or first.lower() == "none":
        return text, []
    from engine.location import location_index_from_context, same_site

    index = location_index_from_context(context if isinstance(context, dict) else None)
    first_site = _catalog_site_label(first, context)
    for later in matches[1:]:
        label = " ".join(str(later.group(1) or "").split())
        if not label or label.lower() == "none":
            continue
        if same_site(first_site, _catalog_site_label(label, context), index):
            continue
        kept = text[: later.start()].rstrip()
        return kept, [f"later_scene_tag:{label}"]
    return text, []


def _same_absent_speaker(left: str, right: str) -> bool:
    """Two off-roster tag labels for one person, full name or a shorter form."""
    a = " ".join(str(left or "").casefold().split())
    b = " ".join(str(right or "").casefold().split())
    if not a or not b:
        return False
    if a == b:
        return True
    aw, bw = set(a.split()), set(b.split())
    return bool(aw and bw and (aw <= bw or bw <= aw))


def _sentence_names_roster(sentence: str, roster: Sequence[dict]) -> bool:
    folded = re.sub(r"\s+", " ", str(sentence or "").casefold())
    for row in roster or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        if re.search(
            rf"(?<![a-z0-9]){re.escape(name.casefold())}(?![a-z0-9])",
            folded,
        ):
            return True
        parts = [
            part for part in name.split()
            if len(part) >= 3 and part.casefold() not in _NAME_TITLE
        ]
        for part in parts:
            token = part.casefold()
            if re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", folded):
                return True
    return False


_PRONOUN_CONTINUATION_RE = re.compile(r"(?i)^\s*(?:she|he|they)\b")


def _pronoun_continuation(sentence: str) -> bool:
    return bool(_PRONOUN_CONTINUATION_RE.match(str(sentence or "")))


def _strip_leading_pronoun_continuations(
    text: str,
    roster: Sequence[dict],
    warnings: List[str],
    label: str,
) -> str:
    """Drop she/he/they sentences that open the text and name nobody on the roster."""
    raw = str(text or "")
    if not raw.strip():
        return raw
    start = re.search(r"\S", raw)
    if not start:
        return raw
    head = raw[: start.start()]
    body = raw[start.start() :]
    tag_at = body.find("<")
    prose = body if tag_at < 0 else body[:tag_at]
    tail = "" if tag_at < 0 else body[tag_at:]
    sentences = re.findall(r"[^.!?]+(?:[.!?]+|$)", prose)
    kept_from = 0
    dropped = False
    for index, sentence in enumerate(sentences):
        if not sentence.strip():
            continue
        if _pronoun_continuation(sentence) and not _sentence_names_roster(sentence, roster):
            warnings.append(f"absent_staging:{label}" if label else "absent_staging")
            dropped = True
            kept_from = index + 1
            continue
        break
    if not dropped:
        return raw
    rest = " ".join(sentence.strip() for sentence in sentences[kept_from:] if sentence.strip())
    if rest and tail:
        return f"{head}{rest}\n\n{tail}"
    return head + rest + tail


def _roster_sentences(text: str, roster: Sequence[dict]) -> str:
    """Sentences in a gap that name someone still on the roster."""
    kept: List[str] = []
    for sentence in re.findall(r"[^.!?]+(?:[.!?]+|$)", text):
        if sentence.strip() and _sentence_names_roster(sentence, roster):
            kept.append(sentence.strip())
    return " ".join(kept)


def drop_unknown_speaker_spans(
    prose: str,
    active_roster: Optional[Sequence[dict]] = None,
) -> Tuple[str, List[str]]:
    """Remove closed tags whose name is not on the roster.

    Reserved engine tags stay. Narration between two tags for that same
    absent person drops with them. A sentence in that gap that names someone
    still on the roster stays. A she/he/they sentence that follows the dropped
    tag, and names nobody still on the roster, drops with it. The warning
    list uses ``unknown_speaker:<label>``.
    """
    raw = str(prose or "")
    if not raw:
        return raw, []
    roster = list(active_roster or [])
    warnings: List[str] = []
    matches = list(_CLOSED_SPEAKER_TAG_RE.finditer(raw))
    pieces: List[str] = []
    pos = 0
    index = 0
    pending_pronoun = False
    pending_label = ""

    def _consume_narration(chunk: str) -> str:
        nonlocal pending_pronoun, pending_label
        if not pending_pronoun:
            return chunk
        if not str(chunk or "").strip():
            return chunk
        # The she/he/they sentence continues the speaker just removed, even
        # when narration before that tag already ended on a period.
        cleaned = _strip_leading_pronoun_continuations(
            chunk, roster, warnings, pending_label
        )
        pending_pronoun = False
        pending_label = ""
        return cleaned

    while index < len(matches):
        match = matches[index]
        label = str(match.group(1) or "").strip()
        pieces.append(_consume_narration(raw[pos : match.start()]))
        reserved = bool(label) and label.lower() in _RESERVED_TAG_NAMES
        on_roster = bool(label) and bool(resolve_roster_speaker(label, roster, fuzzy=True))
        if not label or reserved or on_roster:
            pieces.append(match.group(0))
            pending_pronoun = False
            pending_label = ""
            pos = match.end()
            index += 1
            continue
        warnings.append(f"unknown_speaker:{label}")
        pending_pronoun = True
        pending_label = label
        end = match.end()
        while index + 1 < len(matches):
            nxt = matches[index + 1]
            gap = raw[end : nxt.start()]
            if re.search(r"<\s*[^/\s]", gap):
                break
            nxt_label = str(nxt.group(1) or "").strip()
            nxt_reserved = bool(nxt_label) and nxt_label.lower() in _RESERVED_TAG_NAMES
            nxt_on = bool(nxt_label) and bool(
                resolve_roster_speaker(nxt_label, roster, fuzzy=True)
            )
            if nxt_reserved or nxt_on or not _same_absent_speaker(label, nxt_label):
                break
            kept = _roster_sentences(gap, roster)
            if kept:
                pieces.append("\n\n" + kept + "\n\n")
            warnings.append(f"unknown_speaker:{nxt_label}")
            end = nxt.end()
            index += 1
        pos = end
        index += 1
    pieces.append(_consume_narration(raw[pos:]))
    cleaned = "".join(pieces)
    cleaned, unclosed = _drop_unclosed_unknown_speakers(cleaned, roster)
    warnings.extend(unclosed)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned, warnings


def _drop_unclosed_unknown_speakers(
    prose: str,
    roster: Sequence[dict],
) -> Tuple[str, List[str]]:
    """Drop an unclosed speech tag for someone who is not on the roster.

    Those words run until the next speaker tag or the next blank line,
    whichever comes first. The following roster line stays. A tag for
    someone still on the roster stays, closed or not.
    """
    raw = str(prose or "")
    warnings: List[str] = []
    open_re = re.compile(r"<\s*([^<>/][^<>]{0,80}?)\s*>")
    pieces: List[str] = []
    pos = 0
    while pos < len(raw):
        match = open_re.search(raw, pos)
        if not match:
            pieces.append(raw[pos:])
            break
        label = str(match.group(1) or "").strip()
        pieces.append(raw[pos : match.start()])
        reserved = label.lower() in _RESERVED_TAG_NAMES
        on_roster = bool(resolve_roster_speaker(label, roster, fuzzy=True))
        close = speaker_close_re(label).search(raw, match.end()) if label else None
        nxt = open_re.search(raw, match.end())
        if close and nxt and close.start() > nxt.start():
            close = None
        if reserved or on_roster or close:
            pieces.append(raw[match.start() : match.end()])
            pos = match.end()
            continue
        warnings.append(f"unknown_speaker:{label}")
        tail = raw[match.end() :]
        blank = re.search(r"\n\s*\n", tail)
        blank_at = blank.start() if blank else None
        next_at = (nxt.start() - match.end()) if nxt else None
        stops = [point for point in (blank_at, next_at) if point is not None]
        pos = match.end() + min(stops) if stops else len(raw)
    return "".join(pieces), warnings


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


# Appearance clauses stop at a function word. A two-word look that is only
# these generics ("lean build") is not someone.
_APPEARANCE_CUT = {
    "a", "an", "the", "on", "at", "of", "up", "from", "with", "in", "over",
    "under", "and", "or", "pushed", "hanging", "hangs", "to", "for", "her",
    "his", "their",
}
_APPEARANCE_GENERIC = {
    "lean", "build", "short", "dark", "hair", "hands", "coat", "tall", "thin",
    "old", "young", "long", "small", "large",
}
_NAME_TITLE = {"guild", "officer", "sir", "lady", "lord", "captain", "sergeant"}
_PROTECTED_BLOCK_RE = re.compile(
    r"<\s*(?:scene_update|present|ledger)\b[^>]*>.*?<\s*/\s*(?:scene_update|present|ledger)\s*>"
    r"|<\s*(?!/?(?:scene_update|present|ledger|narration)\b)([^<>/][^<>]{0,80}?)\s*>.*?&?</\s*(?:\1)?\s*>",
    re.IGNORECASE | re.DOTALL,
)
# Quoted speech is talk, even before it has been lifted into a tag.
_PROTECTED_SPEECH_RE = re.compile(
    _PROTECTED_BLOCK_RE.pattern + r"|[\"“«][^\"“”«»]{1,600}[\"”»]",
    re.IGNORECASE | re.DOTALL,
)


def _known_people(context: Optional[dict]) -> List[dict]:
    if not isinstance(context, dict):
        return []
    people: List[dict] = []
    sm = context.get("state_manager")
    roster = getattr(sm, "characters", None) or {}
    if isinstance(roster, dict):
        for row in roster.values():
            if isinstance(row, dict) and str(row.get("name") or "").strip():
                people.append(row)
    seen = {str(row.get("name") or "").strip().casefold() for row in people}
    for row in context.get("characters") or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        if name and name.casefold() not in seen:
            people.append(row)
            seen.add(name.casefold())
    return people


def _appearance_phrases(row: dict) -> List[str]:
    text = str(row.get("appearance") or "")
    found: List[str] = []
    for clause in re.split(r"[.,;]", text):
        words: List[str] = []
        for raw in re.split(r"\s+", clause.strip()):
            word = raw.strip(".").casefold()
            if not word:
                continue
            if word in _APPEARANCE_CUT:
                break
            words.append(word)
            if len(words) == 3:
                break
        if len(words) < 2 or all(word in _APPEARANCE_GENERIC for word in words):
            continue
        phrase = " ".join(word.replace("-", " ") for word in words)
        phrase = re.sub(r"\s+", " ", phrase).strip()
        if phrase:
            found.append(phrase)
        if len(words) == 3 and not all(word in _APPEARANCE_GENERIC for word in (words[0], words[2])):
            short = " ".join(word.replace("-", " ") for word in (words[0], words[2]))
            short = re.sub(r"\s+", " ", short).strip()
            if short and short not in found:
                found.append(short)
    return found


def _absent_staging_needles(
    context: Optional[dict],
    active_roster: Optional[Sequence[dict]],
) -> Tuple[List[Tuple[str, str]], List[Tuple[str, str]]]:
    """Name phrases and unique looks for people who are not on the roster."""
    people = _known_people(context)
    if not people:
        return [], []
    present = {
        str(row.get("name") or "").strip().casefold()
        for row in (active_roster or [])
        if isinstance(row, dict) and str(row.get("name") or "").strip()
    }
    token_owners: dict[str, set[str]] = {}
    for row in people:
        name = str(row.get("name") or "").strip()
        for part in name.split():
            token_owners.setdefault(part.casefold(), set()).add(name.casefold())
    names: List[Tuple[str, str]] = []
    look_owners: dict[str, set[str]] = {}
    for row in people:
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        for phrase in _appearance_phrases(row):
            look_owners.setdefault(phrase, set()).add(name)
        if name.casefold() in present:
            continue
        names.append((name.casefold(), name))
        for part in name.split():
            key = part.casefold()
            if key in _NAME_TITLE or len(key) < 3:
                continue
            if token_owners.get(key) == {name.casefold()}:
                names.append((key, name))
    looks = [
        (phrase, next(iter(owners)))
        for phrase, owners in look_owners.items()
        if len(owners) == 1 and next(iter(owners)).casefold() not in present
    ]
    names.sort(key=lambda item: len(item[0]), reverse=True)
    looks.sort(key=lambda item: len(item[0]), reverse=True)
    return names, looks


def _sentence_stages_absent(
    sentence: str,
    names: Sequence[Tuple[str, str]],
    looks: Sequence[Tuple[str, str]],
) -> str:
    folded = re.sub(r"\s+", " ", sentence.casefold().replace("-", " "))
    for phrase, who in names:
        needle = re.sub(r"\s+", " ", phrase.replace("-", " "))
        if re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", folded):
            return who
    for phrase, who in looks:
        needle = re.sub(r"\s+", " ", phrase.replace("-", " "))
        words = needle.split()
        if not words:
            continue
        last = re.escape(words[-1]) + r"(?:ed|es|ing)?"
        body = " ".join([re.escape(word) for word in words[:-1]] + [last])
        if re.search(rf"(?<![a-z0-9]){body}(?![a-z0-9])", folded):
            return who
    return ""


def drop_absent_staging_sentences(
    prose: str,
    context: Optional[dict] = None,
    active_roster: Optional[Sequence[dict]] = None,
) -> Tuple[str, List[str]]:
    """Drop an untagged sentence that puts an absent person in the scene.

    Speech, place tags, and the ledger stay, including talk about someone who
    is elsewhere. A sentence stays when it does not name them and does not use
    a look that belongs only to them. A she/he/they sentence that follows a
    dropped sentence, and names nobody still on the roster, drops with it.
    """
    raw = str(prose or "")
    names, looks = _absent_staging_needles(context, active_roster)
    if not raw or (not names and not looks):
        return raw, []
    warnings: List[str] = []
    roster = list(active_roster or [])
    pieces: List[str] = []
    pos = 0
    for block in _PROTECTED_SPEECH_RE.finditer(raw):
        pieces.append(
            _narration_without_absent_staging(
                raw[pos : block.start()], names, looks, warnings, roster
            )
        )
        pieces.append(block.group(0))
        pos = block.end()
    pieces.append(
        _narration_without_absent_staging(raw[pos:], names, looks, warnings, roster)
    )
    cleaned = "".join(pieces)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned, warnings


def _narration_without_absent_staging(
    narration: str,
    names: Sequence[Tuple[str, str]],
    looks: Sequence[Tuple[str, str]],
    warnings: List[str],
    roster: Sequence[dict],
) -> str:
    if not narration.strip():
        return narration
    paragraphs = re.split(r"(\n\s*\n)", narration)
    out: List[str] = []
    dropping = False
    last_who = ""
    for part in paragraphs:
        if re.fullmatch(r"\n\s*\n", part):
            out.append(part)
            continue
        kept: List[str] = []
        for sentence in re.findall(r"[^.!?]+(?:[.!?]+|$)", part):
            if not sentence.strip():
                continue
            who = _sentence_stages_absent(sentence, names, looks)
            if who:
                warnings.append(f"absent_staging:{who}")
                dropping = True
                last_who = who
                continue
            if (
                dropping
                and _pronoun_continuation(sentence)
                and not _sentence_names_roster(sentence, roster)
            ):
                warnings.append(f"absent_staging:{last_who}" if last_who else "absent_staging")
                continue
            dropping = False
            kept.append(sentence.strip())
        out.append(" ".join(kept))
    return "".join(out)


def narration_for_final_roster(
    prose: str,
    active_roster: Optional[Sequence[dict]] = None,
    context: Optional[dict] = None,
) -> Tuple[str, List[dict], List[str]]:
    """Drop speech and untagged staging for people who are not on the roster.

    Returns the text, rebuilt segments, and warnings.
    An empty warning list means the text and the caller's segments are unchanged.
    Speech about an absent person stays. A sentence that stages them does not.
    """
    cleaned, warnings = drop_unknown_speaker_spans(prose, active_roster)
    staged, staged_warnings = drop_absent_staging_sentences(
        cleaned, context, active_roster
    )
    warnings.extend(staged_warnings)
    banded, band_warnings = drop_foreign_band_sentences(staged, context)
    warnings.extend(band_warnings)
    if not warnings:
        return str(prose or ""), [], []
    segments, _diag = tagged_prose_to_segments(
        banded,
        active_roster=list(active_roster or []),
    )
    if segments:
        return format_segments_as_tagged_text(segments), segments, warnings
    return banded, [], warnings


def _clock_band_label(context: Optional[dict]) -> str:
    if not isinstance(context, dict):
        return ""
    chrono = context.get("chrono")
    if not isinstance(chrono, dict):
        return ""
    try:
        minutes = int(chrono.get("minutes", 0) or 0)
    except (TypeError, ValueError):
        return ""
    from engine.chrono.bands import band_for_minutes

    return band_for_minutes(minutes)


_HOUR_COUNT = r"(?:an|a|one|two|three|four|five|six|seven|eight|nine|ten|several|\d+)"
_ELAPSED_TIME_RE = re.compile(
    r"(?i)"
    rf"(?:\bit(?:['’]s|\s+is|\s+has)?\s+been\s+{_HOUR_COUNT}\s+hours?\b)"
    rf"|(?:\b{_HOUR_COUNT}\s+hours?\s+(?:later|ago)\b)"
    r"|(?:\bhours?\s+(?:have|has)\s+passed\b)"
    r"|(?:\ban\s+hour\s+(?:has\s+)?passed\b)"
    r"|(?:\b(?:the\s+)?clock(?:['’]s|\s+is)\s+running\b)"
    r"|(?:\btime(?:['’]s|\s+is)\s+running\b)"
)


def _time_skip_applied_this_turn(context: Optional[dict]) -> bool:
    if not isinstance(context, dict):
        return False
    marker = context.get("_explicit_time_skip_applied")
    if not isinstance(marker, dict):
        return False
    try:
        return int(marker.get("turn") or -1) == int(context.get("turn_count") or 0)
    except (TypeError, ValueError):
        return False


def _sentence_claims_elapsed_time(sentence: str) -> bool:
    return bool(_ELAPSED_TIME_RE.search(str(sentence or "")))


# "Good morning" is a salutation. "after dusk" is a claim about the clock.
_BAND_GREETING_RE = re.compile(
    r"(?i)(?:^\s*|(?<=[,;:])\s*|\b(?:hey|hi|hello|well|oh|and|but)\s+)"
    r"good\s+(?:morning|afternoon|evening|night)\b"
)


_BAND_CLAIM_TEMPLATES = (
    r"(?:it(?:['’]s|\s+is)|now|already|still)\s+(?:almost\s+)?{band}",
    r"{band}\s+(?:has\s+)?(?:fallen|settled|arrived|come)",
    r"in\s+the\s+{band}(?:\s+(?:light|air|dark|sky))?",
    r"{band}\s+light",
    r"(?:after|by)\s+{band}",
    r"(?:sky|light|air)\s+(?:is|turns|turned|goes|went)\s+{band}",
)


def _band_claim_phrases(label: str) -> List[str]:
    from engine.chrono.bands import CHRONO_BANDS

    wanted = str(label or "").strip().casefold()
    phrases: List[str] = []
    for band in CHRONO_BANDS:
        if band.label.casefold() != wanted and band.id.casefold() != wanted:
            continue
        phrases.append(band.label)
        phrases.append(band.id.replace("_", " "))
        if band.id == "night":
            phrases.append("night")
        if band.id == "late_night":
            phrases.append("late night")
    # Longer phrases first so "late night" wins over "night".
    uniq: List[str] = []
    for phrase in phrases:
        token = str(phrase or "").strip()
        if token and token.casefold() not in {item.casefold() for item in uniq}:
            uniq.append(token)
    uniq.sort(key=len, reverse=True)
    return uniq


def _sentence_claims_band(sentence: str, label: str) -> bool:
    text = str(sentence or "")
    for phrase in _band_claim_phrases(label):
        band = re.escape(phrase)
        for template in _BAND_CLAIM_TEMPLATES:
            if re.search(rf"(?i)\b{template.format(band=band)}\b", text):
                return True
    return False


def _foreign_bands_asserted(sentence: str, current: str) -> List[str]:
    """Bands the sentence claims as the current light. A plan or noun does not."""
    from engine.chrono.bands import foreign_bands_named_in_text

    other = foreign_bands_named_in_text(sentence, current)
    if not other:
        return []
    without_greeting = _BAND_GREETING_RE.sub(" ", sentence)
    claimed_source = without_greeting if without_greeting != sentence else sentence
    return [label for label in other if _sentence_claims_band(claimed_source, label)]


def _reply_moves_the_clock(context: Optional[dict]) -> bool:
    """The reply's ledger is peeled before its sentences are checked."""
    from engine.session_locks import is_time_locked

    ledger = (context or {}).get("_narrator_ledger")
    rows = ledger.get("rows") if isinstance(ledger, dict) else None
    return not is_time_locked(context) and any(row.get("kind") == "time" for row in rows or [])


def drop_foreign_band_sentences(
    prose: str,
    context: Optional[dict] = None,
) -> Tuple[str, List[str]]:
    """Drop a sentence that claims the current light is another band.

    A greeting that only uses the band word stays. A plan, deadline, or noun
    such as ``night's run`` stays. Place tags and the ledger stay. A sentence
    that names the current band stays. A sentence that says hours already
    passed, or that the clock is running, drops too, unless this turn already
    applied a time skip. A travel estimate stays. A reply whose ledger says what
    time it has become keeps every sentence: its clock moves with it.
    """
    raw = str(prose or "")
    current = _clock_band_label(context)
    if not raw or not current or _reply_moves_the_clock(context):
        return raw, []
    drop_elapsed = not _time_skip_applied_this_turn(context)
    warnings: List[str] = []
    pieces: List[str] = []
    pos = 0
    for block in _PROTECTED_BLOCK_RE.finditer(raw):
        pieces.append(
            _narration_without_foreign_band(
                raw[pos : block.start()], current, warnings, drop_elapsed
            )
        )
        pieces.append(
            _block_without_foreign_band(block.group(0), current, warnings, drop_elapsed)
        )
        pos = block.end()
    pieces.append(
        _narration_without_foreign_band(raw[pos:], current, warnings, drop_elapsed)
    )
    cleaned = "".join(pieces)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned, warnings


def _narration_without_foreign_band(
    narration: str,
    current: str,
    warnings: List[str],
    drop_elapsed: bool = True,
) -> str:
    if not narration.strip():
        return narration

    paragraphs = re.split(r"(\n\s*\n)", narration)
    out: List[str] = []
    for part in paragraphs:
        if re.fullmatch(r"\n\s*\n", part):
            out.append(part)
            continue
        kept: List[str] = []
        for sentence in re.findall(r"[^.!?]+(?:[.!?]+|$)", part):
            if not sentence.strip():
                continue
            other = _foreign_bands_asserted(sentence, current)
            if other:
                warnings.append(f"other_band:{other[0]}")
                continue
            if drop_elapsed and _sentence_claims_elapsed_time(sentence):
                warnings.append("elapsed_time")
                continue
            kept.append(sentence.strip())
        out.append(" ".join(kept))
    return "".join(out)


def _block_without_foreign_band(
    block: str,
    current: str,
    warnings: List[str],
    drop_elapsed: bool = True,
) -> str:
    if re.match(
        r"<\s*(?:scene_update|present|ledger|narration)\b",
        block,
        re.IGNORECASE,
    ):
        return block
    match = re.match(
        r"(<\s*[^<>/][^<>]{0,80}?\s*>)(.*)(&?</\s*(?:[^<>]*)?\s*>)\s*\Z",
        block,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return block
    inner = _narration_without_foreign_band(
        match.group(2), current, warnings, drop_elapsed
    )
    if not str(inner).strip():
        return ""
    return f"{match.group(1)}{inner.strip()}{match.group(3)}"


# A later ``<Speaker>`` ends the open tag. Its ``</>`` does not close the earlier one.
_CLOSED_SPEAKER_TAG_RE = re.compile(
    r"<\s*([^<>/][^<>]{0,80}?)\s*>((?:(?!<\s*[^<>/]).)*?)(?:</\s*\1\s*>|&?</\s*>)",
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
    "Site changes: the place in <now> is where this beat opened. When the action has "
    "already reached a different named establishment, open with "
    "<scene_update>Named establishment</scene_update> before any prose, using an "
    "authored place name, then write the beat at that place. The sentence count is "
    "the prose only. The curb and the sidewalk of the place in <now> keep that "
    "place's name. A generic kind like cafe or road names that kind. Python updates "
    "location from that tag alone. Omit the tag while the beat stays at the place "
    "in <now>, and start with the prose. Walking back to a place already left is "
    "that same site change. Its door, counter, or wicket still opens with the "
    "place tag.\n"
    "Company changes: on a move, after the place tag and before the prose, append "
    "one <present>Roster Name</present> per person who leaves with the player. A "
    "local of the place in <now> stays off that list, and out of dialogue, unless "
    "the player asked them to come. Who is present is <active_entities>. On a move "
    "with no <present> tags, the people already with the player come along, and a "
    "local of the place in <now> stays behind. When the player goes without them, "
    "write <present>none</present>. Someone who is already at the new place, such as a "
    "person who was last left there, may be met there: list them in <present> too when "
    "this beat shows them. List who came when someone stays "
    "behind or someone new joins, keeping people who stayed behind off the list "
    "and out of dialogue, and honoring anyone the player asked to meet at the new "
    "site. On a party split or stay where someone leaves or joins, omit "
    "<scene_update>, open with <present> for everyone still with the player, "
    "excluding anyone who left, then write the prose. Include any newly speaking "
    "roster character in <present>, since dialogue alone does not add them to the "
    "cast.\n"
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
    current = re.sub(r"[\W_]", "", str(current_scene or "").lower())
    names: List[str] = []
    seen: set[str] = set()
    for row in places or []:
        if not isinstance(row, dict) or str(row.get("parent") or "").strip():
            continue
        name = str(row.get("name") or "").strip()
        key = re.sub(r"[\W_]", "", name.lower())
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
    sample_names = roster_speech_example_names(active_roster, player_name=player, limit=2)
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
    # Ledger sample uses live roster names so the model copies the shape, not a slot.
    receiver = sample_names[0] if sample_names else "Exact display name"
    giver = player or (sample_names[1] if len(sample_names) > 1 else receiver)
    return f"""<output_contract>
Write the scene in reading order as plain prose, wrapping each NPC's spoken lines inline in roster element tags.
The element name is that NPC's exact display name from <active_entities>. The close tag repeats that same name, as {close_peers} do.
{example}Keep one uninterrupted speech inside a single element. Open a new element after narration, or when someone else speaks.
{scene_example}{scene_line}{player_rule}
Every reply ends with one <ledger> after the prose. That block is this beat's lasting changes, at most six lines. A beat that only stages the room or continues talk ends with the single word none.
Roster names are written exactly. Quoted words are words this beat already used.
Hand-over — take for who receives it, drop for who gives it:
item {receiver} "silver compass" take
item {giver} "silver compass" drop
Promise — first name does it, second is owed:
promise {giver} {receiver} "bring back the brass lantern"
Corrected or learned detail (kind is one word: material, colour, origin, condition, job, home, alias):
fact "spare key" material "bone"
fact "spare key" alias "the bone key"
Somebody named for the first time, here or only talked about:
fact "Old Tess" job "keeps the ferry"
fact "Old Tess" alias "the ferrywoman"
Bond the scene map does not show yet (one unquoted word: trusts, fears, owes):
rel {receiver} {giver} trusts
secret and agenda lines use only ids already in this prompt.
<ledger>
item {receiver} "silver compass" take
item {giver} "silver compass" drop
fact "spare key" material "bone"
fact "spare key" alias "the bone key"
</ledger>
A beat with nothing lasting to record:
<ledger>
none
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
