"""Normalize narrator raw text into parseable roster-tagged prose."""

from __future__ import annotations

import re
from html import unescape
from typing import Any, Dict, List, Optional, Tuple

from engine.narration_panels.normalize_document import (
    _LEGACY_LINE_DIALOGUE_RE,
    quoted_dialogue_text,
)
from engine.narration_panels.schemas import resolve_roster_speaker
from engine.narration_panels.tagged_prose import (
    _build_tag_open_re,
    _roster_tag_aliases,
    speaker_close_re,
    strip_narration_wrapper,
)
from engine.pronouns import pronouns_of

# A name does not start in the middle of a word: not "Łukasz Ż" and then "ak: ".
_SCREENPLAY_INLINE_RE = re.compile(
    r"(?<![^\W\d_])([A-Za-z][A-Za-zÀ-ÿ][A-Za-zÀ-ÿ\s'-]{0,39}):\s*(?:"
    r'["“«]([^"”»]+)["”»]'
    r"|"
    r"(?<![A-Za-z])['‘]([^'’]+)['’](?![A-Za-z])"
    r")"
)

_SPEECH_VERBS = (
    "says|said|asks|asked|mutters|muttered|snaps|snapped|replies|replied|"
    "whispers|whispered|calls|called|adds|added|continues|continued|"
    "offers|offered|answers|answered|remarks|remarked|scoffs|scoffed|"
    "tells|told|yells|yelled|shouts|shouted|murmurs|murmured|"
    "breathes|hissed|hisses|laughs|laughed|deadpans|deadpanned|"
    "manages|managed|muttering|saying|asking"
)
_LOOSE_QUOTE_RE = re.compile(r'["“«]([^"“”«»]{1,600})["”»]')
_ATTR_WHO = (
    r"(?P<who>\b(?:she|he|they)\b|"
    r"[A-Z][A-Za-z'’-]+(?:\s+[A-Z][A-Za-z'’-]+){0,3})"
)
_ATTR_BEFORE_RE = re.compile(
    rf"(?is){_ATTR_WHO}[^\n.]{{0,80}}(?:{_SPEECH_VERBS})\b[^.\n]{{0,24}}\s*$"
)
_ATTR_AFTER_RE = re.compile(
    rf"(?is)^\s*,?\s*{_ATTR_WHO}\s+(?:{_SPEECH_VERBS})\b"
)
# Live closes are bare </>. A named close still counts. Non-greedy so the
# first close ends the tag; otherwise a quote inside it is lifted again.
_CLOSED_TAG_RE = re.compile(
    r"<\s*([^<>/][^<>]{0,80}?)\s*>.*?(?:</\s*\1\s*>|&?</\s*>)",
    re.IGNORECASE | re.DOTALL,
)
_PRONOUN_TEXT_KEYS = (
    "appearance",
    "personality",
    "speech_style",
    "description",
)

_STAGE_VERBS = (
    "flicks|leans|stares|walks|turns|sets|drops|angles|caps|presses|press|"
    "rolls|sighs|taps|folds|crosses|watches|glances|mutters|shrugs|"
    "steps|nods|smiles|frowns|gestures"
)
_BLEED_STAGE_RE = re.compile(
    rf"(?i)\b(she|he|they)\s+(?:{_STAGE_VERBS})\b"
)
_STAGE_CLAUSE_SKIP = frozenset({
    "when", "if", "while", "because", "that", "as", "until", "before",
    "after", "unless", "and", "or", "but", "than",
})
# A stage subject is a capitalized name, not any words that happen to end in a verb.
# "It's in the medical rolls" is speech. "Kesh walks" is staging.
_NAMED_STAGE_RE = re.compile(
    rf"^[A-Z][A-Za-zÀ-ÿ'’-]*(?:\s+[A-Z][A-Za-zÀ-ÿ'’-]*){{0,3}}\s+"
    rf"(?i:{_STAGE_VERBS}|didn['’]t|does not|stays|stayed)\b"
)
# A habit or condition inside speech: "He walks the rings himself when the tolls…"
_REPORT_CLAUSE_RE = re.compile(
    r"(?i)\b(?:when|if|while|because|unless|until)\b"
)

_SPEECH_THEN_STAGE_RE = re.compile(
    r"^(.+?[.!?][\"”»\']?)\s+((?:She|He|They)\b.+)$",
    re.IGNORECASE | re.DOTALL,
)


def _roster_line_re(roster: List[dict]) -> Optional[re.Pattern[str]]:
    """``Name: "quote"`` for the names in this scene, in any script and with any quote marks."""
    names = [n for n in _resume_name_aliases(roster) if not n.isascii()]
    if not names:
        return None
    return re.compile(
        r"(?<![\w<])(" + "|".join(re.escape(n) for n in names) + r")\s*[:：]\s*"
        r'["“”«»„「『]\s*([^"“”«»„「」『』\n]+?)\s*["“”«»」』]',
        re.IGNORECASE,
    )


def _screenplay_lines_to_tags(text: str, roster: List[dict]) -> Tuple[str, int]:
    """Convert ``Name: "quote"`` lines (and inline screenplay) to roster tags."""
    converted = 0
    out_lines: List[str] = []
    raw = str(text or "")
    named = _roster_line_re(roster)
    if named:
        def _tag(match: re.Match[str]) -> str:
            nonlocal converted
            canon = resolve_roster_speaker(match.group(1), roster, fuzzy=True)
            if not canon:
                return match.group(0)
            converted += 1
            return f"<{canon}>{match.group(2)}</>"

        raw = named.sub(_tag, raw)
    for line in raw.splitlines():
        stripped = line.strip()
        m = _LEGACY_LINE_DIALOGUE_RE.match(stripped)
        if m:
            name = m.group(1).strip()
            quote = quoted_dialogue_text(m, skip=1)
            canon = resolve_roster_speaker(name, roster, fuzzy=True) or name
            out_lines.append(f"<{canon}>{quote}</>")
            converted += 1
            continue
        if _SCREENPLAY_INLINE_RE.search(stripped):
            new_line = stripped
            for sm in _SCREENPLAY_INLINE_RE.finditer(stripped):
                name = sm.group(1).strip()
                quote = quoted_dialogue_text(sm, skip=1)
                canon = resolve_roster_speaker(name, roster, fuzzy=True) or name
                repl = f"<{canon}>{quote}</>"
                new_line = new_line.replace(sm.group(0), repl, 1)
                converted += 1
            out_lines.append(new_line)
            continue
        out_lines.append(line)
    return "\n".join(out_lines), converted


_RESUME_TITLE_TOKENS = frozenset({
    "the", "a", "an", "guild", "officer", "lady", "lord", "sir", "dame",
    "captain", "miss", "mr", "mrs", "ms", "dr",
})


def _resume_name_aliases(roster: List[dict]) -> List[str]:
    names: List[str] = []
    first_counts: dict[str, int] = {}
    last_counts: dict[str, int] = {}
    rows = []
    for row in roster or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        rows.append(name)
        parts = name.split()
        if parts:
            first_counts[parts[0].lower()] = first_counts.get(parts[0].lower(), 0) + 1
            last_counts[parts[-1].lower()] = last_counts.get(parts[-1].lower(), 0) + 1
    seen: set[str] = set()
    for name in rows:
        parts = name.split()
        candidates = [name]
        if parts:
            first, last = parts[0], parts[-1]
            if len(first) >= (3 if first.isascii() else 2) and first.lower() not in _RESUME_TITLE_TOKENS and first_counts.get(first.lower()) == 1:
                candidates.append(first)
            if last != first and len(last) >= (3 if last.isascii() else 2) and last_counts.get(last.lower()) == 1:
                candidates.append(last)
        for token in candidates:
            key = token.lower()
            if key not in seen:
                seen.add(key)
                names.append(token)
    names.sort(key=len, reverse=True)
    return names


def _narration_resumes_after(inner: str, roster: Optional[List[dict]] = None) -> int:
    """Index where an unclosed tag starts staging again, or -1.

    ``<Ren>If you want to stay alive.\\nKim leans back`` should not swallow the lean.
    A later paragraph that starts with a roster name is staging too.
    """
    body = str(inner or "")
    match = re.search(
        r"\n+\s*(?=(?:She|He|They|The|A|An)\b|[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\s+"
        r"(?:leans|sits|stands|walks|watches|looks|stays|turns|drops|picks|reaches)\b)",
        body,
    )
    named = None
    aliases = _resume_name_aliases(roster or [])
    if aliases:
        named = re.search(
            r"\n+\s*(?=(?:"
            + "|".join(re.escape(name) for name in aliases)
            + r")\b)",
            body,
        )
    starts = [item.start() for item in (match, named) if item and item.start() >= 8]
    if not starts:
        return -1
    return min(starts)


_BLOCK_TAG_OPEN_RE = re.compile(r"<\s*(?:present|scene_update)\b[^>]*>", re.IGNORECASE)


def _close_orphan_roster_tags(text: str, roster: List[dict]) -> Tuple[str, int]:
    names = _roster_tag_aliases(roster)
    open_re = _build_tag_open_re(names)
    if not open_re:
        return text, 0
    closed = 0
    raw = str(text or "")
    pos = 0
    out: List[str] = []
    length = len(raw)
    while pos < length:
        m = open_re.search(raw, pos)
        if not m:
            out.append(raw[pos:])
            break
        if m.start() > pos:
            out.append(raw[pos : m.start()])
        tag_label = m.group(1)
        open_end = m.end()
        close_m = speaker_close_re(tag_label).search(raw, open_end)
        next_open = open_re.search(raw, open_end)
        # A close after the next speaker's tag belongs to that later line.
        if close_m and not (next_open and next_open.start() < close_m.start()):
            out.append(raw[m.start() : close_m.end()])
            pos = close_m.end()
            continue
        end = next_open.start() if next_open else length
        # Nobody says the reply's own tags out loud.
        block = _BLOCK_TAG_OPEN_RE.search(raw, open_end, end)
        if block:
            end = block.start()
        inner = raw[open_end:end]
        cut = _narration_resumes_after(inner, roster)
        if cut > 0:
            speech = inner[:cut].rstrip()
            rest = inner[cut:]
            out.append(f"<{tag_label}>{speech}</>")
            out.append(rest)
        else:
            out.append(f"<{tag_label}>{inner.rstrip()}</>")
        closed += 1
        pos = end
    return "".join(out), closed


_TAG_CLOSE_RE = re.compile(r"&?</\s*([^<>]*?)\s*>", re.IGNORECASE)


def _closed_roster_spans(raw: str, roster: List[dict]) -> List[Tuple[int, int, str, str]]:
    """Closed roster tags before the next open tag.

    A bare ``</>`` or ``</Name>`` for this open tag ends the span. A close
    named for someone else does not, and the search keeps going until the
    matching close or the next open tag.
    """
    names = _roster_tag_aliases(roster)
    open_re = _build_tag_open_re(names)
    if not open_re:
        return []
    spans: List[Tuple[int, int, str, str]] = []
    pos = 0
    while pos < len(raw):
        opened = open_re.search(raw, pos)
        if not opened:
            break
        label = opened.group(1)
        canon = resolve_roster_speaker(label, roster, fuzzy=True) or label
        open_end = opened.end()
        nxt = open_re.search(raw, open_end)
        limit = nxt.start() if nxt else len(raw)
        close = None
        for candidate in _TAG_CLOSE_RE.finditer(raw, open_end, limit):
            close_name = str(candidate.group(1) or "").strip()
            if not close_name or close_name.lower() in {label.lower(), canon.lower()}:
                close = candidate
                break
        if close is None:
            pos = open_end
            continue
        spans.append((opened.start(), close.end(), canon, raw[open_end : close.start()]))
        pos = close.end()
    return spans


def _merge_adjacent_same_speaker_tags(text: str, roster: List[dict]) -> Tuple[str, int]:
    """Collapse two tags for one speaker when only whitespace sits between them.

    A later ``</>`` is not this speaker's close. A different speaker's tag
    between two of the same person stays its own tag.
    """
    raw = str(text or "")
    if not raw:
        return raw, 0
    spans = _closed_roster_spans(raw, roster)
    if len(spans) < 2:
        return raw, 0
    groups: List[List[int]] = []
    merged = 0
    index = 0
    while index < len(spans):
        group = [index]
        while index + 1 < len(spans):
            left = spans[group[-1]]
            right = spans[index + 1]
            gap = raw[left[1] : right[0]]
            if left[2].lower() != right[2].lower() or gap.strip():
                break
            group.append(index + 1)
            index += 1
            merged += 1
        groups.append(group)
        index += 1
    if not merged:
        return raw, 0
    out: List[str] = []
    cursor = 0
    for group in groups:
        first = spans[group[0]]
        last = spans[group[-1]]
        out.append(raw[cursor : first[0]])
        if len(group) == 1:
            out.append(raw[first[0] : last[1]])
        else:
            parts = [spans[item][3].strip() for item in group if spans[item][3].strip()]
            out.append(f"<{first[2]}>{' '.join(parts)}</>")
        cursor = last[1]
    out.append(raw[cursor:])
    return "".join(out), merged


def _first_sentence(text: str) -> str:
    body = str(text or "").strip()
    if not body:
        return ""
    match = re.search(r"^(.+?[.!?])(?:\s+|$)", body, re.DOTALL)
    return (match.group(1) if match else body).strip()


def _pronoun_stage_clause(text: str) -> bool:
    """True when a she/he/they stage verb is its own clause, not reported speech."""
    body = str(text or "")
    for match in _BLEED_STAGE_RE.finditer(body):
        before = body[: match.start()].rstrip()
        prev = before.split()[-1].strip(".,;:\"'“”‘’").casefold() if before else ""
        if prev in _STAGE_CLAUSE_SKIP:
            continue
        return True
    return False


def _sentence_looks_like_staging(
    sentence: str,
    roster: Optional[List[dict]] = None,
) -> bool:
    """A stage direction, not the next sentence of the same spoken line."""
    body = str(sentence or "").strip()
    if not body or "?" in body:
        return False
    if re.match(r"(?i)^(she|he|they)\b", body):
        if not _pronoun_stage_clause(body):
            return False
        if _REPORT_CLAUSE_RE.search(body):
            return False
        # A long report such as "He walks the rings himself…" is still speech.
        if len(body) > 140 and not re.search(
            r"(?i)\b(?:mutter(?:ing|s|ed)?|saying|says|said)\b",
            body,
        ):
            return False
        return True
    if _NAMED_STAGE_RE.match(body):
        return True
    for alias in _resume_name_aliases(list(roster or [])):
        hit = re.match(rf"(?i)^{re.escape(alias)}\b", body)
        if not hit:
            continue
        rest = body[hit.end() :].lstrip()
        # "Mira — crate's yours" is the speaker addressing her, not staging.
        if rest[:1] in {"—", "–", "-", ",", ":"}:
            return False
        return bool(
            re.match(
                rf"(?i)^(?:{_STAGE_VERBS}|didn['’]t|does not|stays|stayed)\b",
                rest,
            )
        )
    return False


def _tail_looks_like_staging(tail: str, roster: Optional[List[dict]] = None) -> bool:
    return _sentence_looks_like_staging(_first_sentence(tail), roster)


def _inner_is_only_stage_direction(
    inner: str,
    roster: Optional[List[dict]] = None,
) -> bool:
    """True when every sentence in a tag is staging, not a spoken report."""
    body = str(inner or "").strip()
    if not body or "?" in body or re.search(r'["“«]', body):
        return False
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", body) if part.strip()]
    if not sentences:
        return False
    return all(_sentence_looks_like_staging(sentence, roster) for sentence in sentences)


def _stage_direction_before_quote(
    inner: str,
    roster: Optional[List[dict]] = None,
) -> bool:
    """A tag that is staging plus a quoted line, not a spoken report."""
    body = str(inner or "").strip()
    quote_at = re.search(r'["“«]', body)
    if not quote_at:
        return False
    prefix = body[: quote_at.start()].strip(" ,")
    return bool(prefix) and _sentence_looks_like_staging(prefix, roster)


def _split_speech_from_staging_in_tag_inner(
    inner: str,
    roster: Optional[List[dict]] = None,
) -> Tuple[str, Optional[str]]:
    """Move trailing stage direction out of a dialogue tag's inner text."""
    body = str(inner or "").strip()
    if len(body) < 48:
        return body, None
    m = _SPEECH_THEN_STAGE_RE.match(body)
    if m:
        speech, tail = m.group(1).strip(), m.group(2).strip()
        if len(speech) >= 8 and len(tail) >= 16 and _tail_looks_like_staging(tail, roster):
            return speech, tail
    split_at = None
    for match in re.finditer(r"[.!?]\s+", body):
        speech = body[: match.end()].strip()
        tail = body[match.end() :].strip()
        if len(speech) < 8 or len(tail) < 16:
            continue
        if _tail_looks_like_staging(tail, roster):
            split_at = (speech, tail)
    if split_at:
        return split_at
    return body, None


def _normalize_roster_tag_inners(text: str, roster: List[dict]) -> Tuple[str, dict]:
    """Strip quotes, drop empty tags, split narration bleed out of dialogue tags."""
    diag: Dict[str, Any] = {"empty_tags_removed": 0, "dialogue_bleed_splits": 0}
    names = _roster_tag_aliases(roster)
    open_re = _build_tag_open_re(names)
    if not open_re:
        return text, diag
    raw = str(text or "")
    pos = 0
    out: List[str] = []
    while pos < len(raw):
        m = open_re.search(raw, pos)
        if not m:
            out.append(raw[pos:])
            break
        out.append(raw[pos : m.start()])
        tag_label = m.group(1)
        open_end = m.end()
        close_m = speaker_close_re(tag_label).search(raw, open_end)
        if not close_m:
            out.append(raw[m.start() :])
            break
        inner = raw[open_end : close_m.start()].strip()
        if len(inner) >= 2 and inner[0] in '"“«\'' and inner[-1] in '"”»\'':
            inner = inner[1:-1].strip()
        # A wrapped speech is still one line in the speaker bubble.
        inner = re.sub(r"[ \t]*\n+[ \t]*", " ", inner)
        inner = re.sub(r" {2,}", " ", inner).strip()
        if not inner:
            diag["empty_tags_removed"] += 1
            pos = close_m.end()
            continue
        if (
            re.match(r"(?i)^(she|he|they)\b", inner)
            and (
                _inner_is_only_stage_direction(inner, roster)
                or _stage_direction_before_quote(inner, roster)
            )
        ):
            diag["dialogue_bleed_splits"] = diag.get("dialogue_bleed_splits", 0) + 1
            out.append(f"\n\n{inner}")
            pos = close_m.end()
            continue
        speech, tail = _split_speech_from_staging_in_tag_inner(inner, roster)
        if tail:
            diag["dialogue_bleed_splits"] += 1
            out.append(f"<{tag_label}>{speech}</>")
            out.append(f"\n\n{tail}")
        else:
            out.append(f"<{tag_label}>{speech}</>")
        pos = close_m.end()
    return "".join(out), diag


def dialogue_text_looks_like_bleed(text: str) -> bool:
    """Heuristic: stage directions stuffed into a dialogue segment."""
    body = str(text or "").strip()
    if not body or len(body) <= 120:
        return False
    for match in _BLEED_STAGE_RE.finditer(body):
        before = body[: match.start()].rstrip()
        prev = before.split()[-1].strip(".,;:\"'“”‘’").casefold() if before else ""
        if prev in _STAGE_CLAUSE_SKIP:
            continue
        clause = _first_sentence(body[match.start() :])
        if _sentence_looks_like_staging(clause):
            return True
    return False


def segments_have_dialogue_format_issues(
    segments: List[dict],
    active_roster: Optional[List[dict]] = None,
) -> bool:
    for seg in segments or []:
        if str(seg.get("type") or "") != "dialogue":
            continue
        inner = str(seg.get("text") or "").strip()
        if not inner:
            return True
        if dialogue_text_looks_like_bleed(inner):
            return True
    return False


def _strip_quotes_inside_tags(text: str, roster: List[dict]) -> str:
    names = _roster_tag_aliases(roster)
    open_re = _build_tag_open_re(names)
    if not open_re:
        return text
    raw = str(text or "")
    pos = 0
    out: List[str] = []
    while pos < len(raw):
        m = open_re.search(raw, pos)
        if not m:
            out.append(raw[pos:])
            break
        out.append(raw[pos : m.start()])
        tag_label = m.group(1)
        open_end = m.end()
        close_m = speaker_close_re(tag_label).search(raw, open_end)
        if not close_m:
            out.append(raw[m.start() :])
            break
        inner = raw[open_end : close_m.start()].strip()
        if len(inner) >= 2 and inner[0] in '"“«\'' and inner[-1] in '"”»\'':
            inner = inner[1:-1].strip()
        out.append(f"<{tag_label}>{inner}</>")
        pos = close_m.end()
    return "".join(out)


def _npc_rows(roster: List[dict]) -> List[dict]:
    rows: List[dict] = []
    for row in roster or []:
        if not isinstance(row, dict) or row.get("is_player"):
            continue
        name = str(row.get("name") or "").strip()
        if name and name.lower() != "narrator":
            rows.append(row)
    return rows


def _pronoun_bucket(row: dict) -> str:
    explicit = pronouns_of(row).lower()
    for pronoun in ("she", "he", "they"):
        if explicit.startswith(pronoun):
            return pronoun
    if explicit:
        return "they" if "they" in explicit else ""
    blob = " ".join(str(row.get(key) or "") for key in _PRONOUN_TEXT_KEYS)
    counts = {
        "she": len(re.findall(r"\b(she|her|hers)\b", blob, re.IGNORECASE)),
        "he": len(re.findall(r"\b(he|him|his)\b", blob, re.IGNORECASE)),
        "they": len(re.findall(r"\b(they|them|their)\b", blob, re.IGNORECASE)),
    }
    ranked = sorted(counts.items(), key=lambda item: item[1], reverse=True)
    winner, top = ranked[0]
    second = ranked[1][1]
    if top >= 2 and top > second:
        return winner
    return ""


def _bind_pronoun(pronoun: str, npcs: List[dict]) -> str:
    matches: List[dict] = []
    unknown = 0
    for row in npcs:
        bucket = _pronoun_bucket(row)
        if not bucket:
            unknown += 1
        elif bucket == pronoun:
            matches.append(row)
    if len(matches) == 1 and unknown == 0:
        return str(matches[0].get("name") or "")
    if len(matches) == 1 and len(npcs) == 1:
        return str(matches[0].get("name") or "")
    if not matches and len(npcs) == 1:
        return str(npcs[0].get("name") or "")
    return ""


def _classify_who(who: str, roster: List[dict], npcs: List[dict]) -> Tuple[str, str]:
    """'npc' plus a name, 'leave' when the quote must stay prose, or 'none'."""
    token = str(who or "").strip()
    if token.lower() in {"she", "he", "they"}:
        bound = _bind_pronoun(token.lower(), npcs)
        return ("npc", bound) if bound else ("none", "")
    canon = resolve_roster_speaker(token, roster, fuzzy=True, include_player=True)
    if not canon or canon == "Narrator":
        return ("leave", "")
    for row in roster:
        if (
            str(row.get("name") or "").strip().lower() == canon.lower()
            and row.get("is_player")
        ):
            return ("leave", "")
    return ("npc", canon)


def _after_attributes_this_quote(after: str, inner: str) -> Optional[re.Match[str]]:
    hit = _ATTR_AFTER_RE.search(after or "")
    if not hit:
        return None
    # "…man?" / "she says" is a dialogue tag. "…again." / "She says nothing" is the next sentence.
    if re.search(r"[.?!]\s*$", inner or ""):
        tail = str(after or "").lstrip()
        if tail[:1].isupper() and tail.lower().startswith(("she", "he", "they")):
            return None
    return hit


def _sentence_opens_with_alias(sentence: str, roster: List[dict]) -> str:
    body = str(sentence or "").strip().lstrip("\"“«'")
    aliases = _unique_name_aliases(roster)
    for alias, name in sorted(aliases.items(), key=lambda item: len(item[0]), reverse=True):
        if re.match(rf"(?i)^{re.escape(alias)}\b", body):
            return name
    return ""


def _last_npc_subject(before: str, roster: List[dict]) -> str:
    """Last NPC who opened a sentence. A later name in that sentence is not the subject."""
    chunks = [
        chunk.strip()
        for chunk in _SENTENCE_SPLIT_RE.findall(str(before or ""))
        if chunk.strip()
    ]
    player_names = {
        str(row.get("name") or "").strip()
        for row in roster or []
        if isinstance(row, dict) and row.get("is_player")
    }
    for chunk in reversed(chunks):
        opener = _sentence_opens_with_alias(chunk, roster)
        if opener and opener not in player_names:
            return opener
    return ""


def _pronoun_fits_subject(pronoun: str, name: str, roster: List[dict]) -> bool:
    token = str(pronoun or "").strip().lower()
    if token not in {"she", "he", "they"}:
        return False
    for row in roster or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("name") or "").strip() != name:
            continue
        bucket = _pronoun_bucket(row)
        return not bucket or bucket == token
    return True


def _attribution_speaker(
    before: str,
    after: str,
    inner: str,
    roster: List[dict],
    npcs: List[dict],
) -> Tuple[str, bool]:
    """Return (speaker or ''), and whether an attribution told us to leave the quote."""
    found: List[str] = []
    matched = False
    sides: List[Optional[re.Match[str]]] = [
        _ATTR_BEFORE_RE.search(before or ""),
        _after_attributes_this_quote(after, inner),
    ]
    for hit in sides:
        if not hit:
            continue
        matched = True
        who = str(hit.group("who") or "").strip()
        kind, name = _classify_who(who, roster, npcs)
        if kind == "none" and who.lower() in {"she", "he", "they"}:
            antecedent = _last_npc_subject(before, roster)
            if antecedent and _pronoun_fits_subject(who, antecedent, roster):
                kind, name = "npc", antecedent
        if kind == "leave":
            return "", True
        if kind == "npc" and name:
            found.append(name)
    unique = list(dict.fromkeys(found))
    if len(unique) == 1:
        return unique[0], False
    if matched:
        return "", True
    return "", False


_TITLE_TOKENS = frozenset({
    "the", "a", "an", "guild", "officer", "lady", "lord", "sir", "dame",
    "captain", "miss", "mr", "mrs", "ms", "dr",
})
_SENTENCE_SPLIT_RE = re.compile(r"[^.!?]+(?:[.!?]+|$)")


def _quote_looks_spoken(inner: str) -> bool:
    body = str(inner or "").strip()
    return len(body) >= 12 and " " in body and bool(re.search(r"[.?!]$", body))


def _quote_at_speech_boundary(before: str) -> bool:
    stripped = str(before or "").rstrip()
    if not stripped or stripped.endswith("\n"):
        return True
    return stripped[-1] in ".!?"


def _roster_people(roster: List[dict]) -> List[Tuple[str, bool]]:
    people: List[Tuple[str, bool]] = []
    for row in roster or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        if name and name.lower() != "narrator":
            people.append((name, bool(row.get("is_player"))))
    return people


def _unique_name_aliases(roster: List[dict]) -> Dict[str, str]:
    """Full names plus unique first/last tokens that are not titles."""
    people = _roster_people(roster)
    counts: Dict[str, int] = {}
    tokens_by_name: Dict[str, List[str]] = {}
    for name, _player in people:
        parts = [part for part in re.split(r"\s+", name) if part]
        tokens_by_name[name] = parts
        seen = {name.lower()}
        for part in parts:
            token = part.lower()
            if token in seen:
                continue
            seen.add(token)
            counts[token] = counts.get(token, 0) + 1
        counts[name.lower()] = counts.get(name.lower(), 0) + 1
    aliases: Dict[str, str] = {}
    for name, _player in people:
        aliases[name.lower()] = name
        for part in tokens_by_name.get(name) or []:
            token = part.lower()
            if len(token) < 3 or token in _TITLE_TOKENS:
                continue
            if counts.get(token, 0) == 1:
                aliases[token] = name
    return aliases


def _mentioned_people(text: str, roster: List[dict]) -> List[Tuple[str, bool]]:
    aliases = _unique_name_aliases(roster)
    players = {name: player for name, player in _roster_people(roster)}
    found: List[Tuple[int, str, bool]] = []
    blob = str(text or "")
    for alias, name in sorted(aliases.items(), key=lambda item: len(item[0]), reverse=True):
        for match in re.finditer(rf"\b{re.escape(alias)}\b", blob, re.IGNORECASE):
            found.append((match.start(), name, bool(players.get(name))))
    found.sort(key=lambda item: item[0])
    ordered: List[Tuple[str, bool]] = []
    seen: set[str] = set()
    for _pos, name, player in found:
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        ordered.append((name, player))
    return ordered


def _named_speaker_before_quote(before: str, roster: List[dict]) -> str:
    """Speaker when the nearby action names one NPC and no player.

    Walk back sentence by sentence. A sentence that opens with she, he, or
    they keeps looking for the person who was acting. A name mentioned later
    in that sentence is not the speaker. Stop on two people, or on the player.
    """
    window = str(before or "")
    chunks = [chunk.strip() for chunk in _SENTENCE_SPLIT_RE.findall(window) if chunk.strip()]
    for chunk in reversed(chunks):
        body = chunk.lstrip("\"“«'”» ").strip()
        if re.match(r"(?i)^(she|he|they)\b", body):
            antecedent = _last_npc_subject(before, roster)
            pronoun = body.split(None, 1)[0]
            if antecedent and _pronoun_fits_subject(pronoun, antecedent, roster):
                return antecedent
            return ""
        opener = _sentence_opens_with_alias(chunk, roster)
        mentioned = _mentioned_people(chunk, roster)
        if opener:
            player_names = {
                str(row.get("name") or "").strip()
                for row in roster or []
                if isinstance(row, dict) and row.get("is_player")
            }
            other_npcs = [
                name for name, player in mentioned
                if not player and name != opener
            ]
            if opener in player_names or other_npcs:
                return ""
            return opener
        if not mentioned:
            continue
        npcs = [name for name, player in mentioned if not player]
        players = [name for name, player in mentioned if player]
        if players and not npcs:
            return ""
        if len(npcs) == 1 and not players:
            return npcs[0]
        return ""
    return ""


def _quote_is_loose_speech(inner: str, before: str, npcs: List[dict]) -> bool:
    body = str(inner or "").strip()
    if len(body) < 12 or " " not in body:
        return False
    if not re.search(r"[.?!]$", body):
        return False
    if not re.search(r"(?:\A|\n)\s*$", before):
        return False
    paragraphs = re.split(r"\n\s*\n", str(before or "").strip())
    previous = paragraphs[-1].lower() if paragraphs and paragraphs[-1] else ""
    if re.search(r"\b(she|he|they|her|him|his|hers)\b", previous):
        return True
    for row in npcs:
        name = str(row.get("name") or "").strip().lower()
        if name and name in previous:
            return True
        first = name.split()[0] if name else ""
        if len(first) >= 3 and re.search(rf"\b{re.escape(first)}\b", previous):
            return True
    return False


def _continuation_speaker_after_tag(
    before: str,
    slots: List[str],
    roster: List[dict],
) -> str:
    """The speaker of the last closed tag, when only staging sits before the quote."""
    marks = list(re.finditer(r"\x00(\d+)\x00", str(before or "")))
    if not marks:
        return ""
    last = marks[-1]
    try:
        slot = slots[int(last.group(1))]
    except (IndexError, ValueError):
        return ""
    tag = _CLOSED_TAG_RE.match(slot)
    if not tag:
        return ""
    speaker = resolve_roster_speaker(tag.group(1).strip(), roster, fuzzy=True) or ""
    if not speaker:
        return ""
    player_names = {
        str(row.get("name") or "").strip()
        for row in roster or []
        if isinstance(row, dict) and row.get("is_player")
    }
    if speaker in player_names:
        return ""
    gap = re.sub(r"\x00\d+\x00", " ", before[last.end() :]).strip()
    if not gap:
        return speaker
    for chunk in _SENTENCE_SPLIT_RE.findall(gap):
        opener = _sentence_opens_with_alias(chunk, roster)
        if opener and opener != speaker:
            return ""
    return speaker


def _lift_loose_quotes(text: str, roster: List[dict]) -> Tuple[str, int]:
    """Move a quoted line into the speaker's tag when the speaker is clear.

    A name plus a speech verb, a nearby action that names one NPC, or
    she/he/they when that pronoun fits one person here, is enough. A quoted
    title in the middle of a sentence stays prose.
    """
    npcs = _npc_rows(roster)
    if not npcs:
        return text, 0
    slots: List[str] = []

    def _mask(match: re.Match[str]) -> str:
        slots.append(match.group(0))
        return f"\x00{len(slots) - 1}\x00"

    masked = _CLOSED_TAG_RE.sub(_mask, str(text or ""))
    replacements: List[Tuple[int, int, str]] = []
    for match in _LOOSE_QUOTE_RE.finditer(masked):
        inner = match.group(1).strip()
        if not inner or "\x00" in inner:
            continue
        before = masked[: match.start()]
        after = masked[match.end() :]
        speaker, leave = _attribution_speaker(before, after[:160], inner, roster, npcs)
        if leave:
            continue
        if (
            not speaker
            and _quote_looks_spoken(inner)
            and _quote_at_speech_boundary(before)
        ):
            speaker = _named_speaker_before_quote(before, roster)
        if (
            not speaker
            and _quote_looks_spoken(inner)
            and _quote_at_speech_boundary(before)
        ):
            speaker = _continuation_speaker_after_tag(before, slots, roster)
        if not speaker and len(npcs) == 1 and _quote_is_loose_speech(inner, before, npcs):
            speaker = str(npcs[0].get("name") or "")
        if not speaker:
            continue
        span_start = match.start()
        if _ATTR_BEFORE_RE.search(before[-180:]):
            comma = re.search(r",\s*$", before)
            if comma and match.start() - comma.start() <= 6:
                span_start = comma.start()
        replacements.append((span_start, match.end(), f"\n\n<{speaker}>{inner}</>\n\n"))
    if not replacements:
        return text, 0
    out = masked
    for start, end, repl in reversed(replacements):
        out = out[:start] + repl + out[end:]
    for index, slot in enumerate(slots):
        out = out.replace(f"\x00{index}\x00", slot)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip(), len(replacements)


_TITLE_NUMBER_RE = re.compile(
    r"\b([A-Za-z][A-Za-z][A-Za-z'-]{0,40}) (\d{1,4}(?:\.\d+)?)\b"
)


def restore_spaced_title_numbers(text: str, source: str) -> Tuple[str, int]:
    """Put back the space in ``Fallout 1`` when the source had it and the text glued it.

    Only titles the player (or another source line) already wrote with a space.
    """
    raw = str(text or "")
    src = str(source or "")
    if not raw or not src:
        return raw, 0
    restored = 0
    out = raw
    seen: set[str] = set()
    for match in _TITLE_NUMBER_RE.finditer(src):
        title, number = match.group(1), match.group(2)
        key = f"{title.lower()}\0{number}"
        if key in seen:
            continue
        seen.add(key)
        glued = re.compile(rf"\b{re.escape(title)}{re.escape(number)}\b", re.IGNORECASE)
        next_out, n = glued.subn(f"{title} {number}", out)
        if n:
            out = next_out
            restored += n
    return out, restored


def _unescape_markup(text: str) -> str:
    """Models sometimes HTML-escape the closing roster tag. Decode it before parse."""
    cur = str(text or "")
    for _ in range(2):
        nxt = unescape(cur)
        if nxt == cur:
            break
        cur = nxt
    return cur


def flatten_tagged_prose_for_display(
    raw: str,
    active_roster: Optional[List[dict]] = None,
) -> str:
    """Words of a reply, with roster tags removed, for the narration block.

    Speaker rows are preferred. This is the display when those rows cannot be shown.
    """
    text, _ = repair_tagged_narrator_raw(raw, active_roster)
    if not text:
        text = str(raw or "")
    text = re.sub(
        r"(?is)<\s*(?:scene_update|present|ledger)\b[^>]*>.*?</\s*(?:scene_update|present|ledger)\s*>",
        " ",
        text,
    )
    text = re.sub(
        r"<\s*[^>\n/][^>\n]{0,80}\s*>(.*?)</\s*>",
        lambda m: re.sub(r"\s+", " ", m.group(1)).strip(),
        text,
        flags=re.DOTALL,
    )
    text = re.sub(r"</?\s*[^>\n]{0,80}\s*>", " ", text)
    text = re.sub(r"[ \t]*\n[ \t]*", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def repair_tagged_narrator_raw(
    raw: str,
    active_roster: Optional[List[dict]] = None,
    *,
    source_text: str = "",
) -> Tuple[str, dict]:
    """Screenplay → tags, lift loose quotes, close orphans, strip wrapping quotes inside tags."""
    diag: Dict[str, Any] = {}
    roster = list(active_roster or [])
    text = _unescape_markup(strip_narration_wrapper(str(raw or "")))
    if not text:
        return "", {**diag, "error": "empty"}
    # Models sometimes write ``&</>`` instead of ``</>``.
    text, n_amp_close = re.subn(r"&(?=\s*</)", "", text)
    if n_amp_close:
        diag["amp_before_close"] = n_amp_close
    text, n_titles = restore_spaced_title_numbers(text, source_text)
    if n_titles:
        diag["title_numbers_restored"] = n_titles
    text, n_screen = _screenplay_lines_to_tags(text, roster)
    if n_screen:
        diag["screenplay_converted"] = n_screen
    text, n_lifted = _lift_loose_quotes(text, roster)
    if n_lifted:
        diag["loose_quotes_lifted"] = n_lifted
    text, n_closed = _close_orphan_roster_tags(text, roster)
    if n_closed:
        diag["orphan_tags_closed"] = n_closed
    text, inner_diag = _normalize_roster_tag_inners(text, roster)
    diag.update({k: v for k, v in inner_diag.items() if v})
    # Bleed dumps can leave a quoted line in narration; lift once more.
    text, n_lifted_after = _lift_loose_quotes(text, roster)
    if n_lifted_after:
        diag["loose_quotes_lifted"] = int(diag.get("loose_quotes_lifted") or 0) + n_lifted_after
    text, n_merged = _merge_adjacent_same_speaker_tags(text, roster)
    if n_merged:
        diag["same_speaker_tags_merged"] = n_merged
    text, n_bare = _bare_roster_closes(text, roster)
    if n_bare:
        diag["bare_closes"] = n_bare
    return text.strip(), diag


def _bare_roster_closes(text: str, roster: List[dict]) -> Tuple[str, int]:
    """Store ``</>`` so the next turn is not taught a name inside the close."""
    names = sorted(_roster_tag_aliases(roster), key=len, reverse=True)
    out = str(text or "")
    replaced = 0
    for name in names:
        if not name or name.lower() == "narrator":
            continue
        pat = re.compile(rf"</\s*{re.escape(name)}\s*>", re.IGNORECASE)
        out, count = pat.subn("</>", out)
        replaced += count
    return out, replaced


def narration_text_has_leaked_roster_tag(
    text: str,
    active_roster: Optional[List[dict]] = None,
) -> bool:
    """True when narration prose still contains an unclosed roster open tag."""
    roster = list(active_roster or [])
    names = _roster_tag_aliases(roster)
    open_re = _build_tag_open_re(names)
    if not open_re:
        return False
    raw = str(text or "")
    for m in open_re.finditer(raw):
        tag_label = m.group(1)
        if not speaker_close_re(tag_label).search(raw, m.end()):
            return True
    return False


def segments_have_leaked_roster_tags(
    segments: List[dict],
    active_roster: Optional[List[dict]] = None,
) -> bool:
    for seg in segments or []:
        if str(seg.get("type") or "") != "narration":
            continue
        if narration_text_has_leaked_roster_tag(
            str(seg.get("text") or ""), active_roster
        ):
            return True
    return False
