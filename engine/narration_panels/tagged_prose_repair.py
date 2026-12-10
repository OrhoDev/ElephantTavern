"""Normalize narrator raw text into parseable roster-tagged prose."""

from __future__ import annotations

import re
from html import unescape
from typing import Any, Dict, List, Optional, Tuple

from engine.narration_panels.normalize_document import _LEGACY_LINE_DIALOGUE_RE
from engine.narration_panels.schemas import resolve_roster_speaker
from engine.narration_panels.tagged_prose import (
    _build_tag_open_re,
    _roster_tag_aliases,
    speaker_close_re,
    strip_narration_wrapper,
)

_SCREENPLAY_INLINE_RE = re.compile(
    r'([A-Za-z][A-Za-zÀ-ÿ][A-Za-zÀ-ÿ\s\'-]{0,39}):\s*["“«\'](.+?)["”»\']',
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

_BLEED_STAGE_RE = re.compile(
    r"(?i)\b(she|he|they)\s+(?:flicks|leans|stares|walks|turns|sets|drops|angles|caps|press|rolls|sighs|taps|folds|crosses|watches|glances|mutters|shrugs)"
)

_SPEECH_THEN_STAGE_RE = re.compile(
    r"^(.+?[.!?][\"”»\']?)\s+((?:She|He|They)\b.+)$",
    re.IGNORECASE | re.DOTALL,
)


def _screenplay_lines_to_tags(text: str, roster: List[dict]) -> Tuple[str, int]:
    """Convert ``Name: "quote"`` lines (and inline screenplay) to roster tags."""
    converted = 0
    out_lines: List[str] = []
    for line in str(text or "").splitlines():
        stripped = line.strip()
        m = _LEGACY_LINE_DIALOGUE_RE.match(stripped)
        if m:
            name = m.group(1).strip()
            quote = m.group(2).strip()
            canon = resolve_roster_speaker(name, roster, fuzzy=True) or name
            out_lines.append(f"<{canon}>{quote}</>")
            converted += 1
            continue
        if _SCREENPLAY_INLINE_RE.search(stripped):
            new_line = stripped
            for sm in _SCREENPLAY_INLINE_RE.finditer(stripped):
                name = sm.group(1).strip()
                quote = sm.group(2).strip()
                canon = resolve_roster_speaker(name, roster, fuzzy=True) or name
                repl = f"<{canon}>{quote}</>"
                new_line = new_line.replace(sm.group(0), repl, 1)
                converted += 1
            out_lines.append(new_line)
            continue
        out_lines.append(line)
    return "\n".join(out_lines), converted


def _narration_resumes_after(inner: str) -> int:
    """Index where an unclosed tag starts staging again, or -1.

    ``<Ren>If you want to stay alive.\\nKim leans back`` should not swallow the lean.
    """
    body = str(inner or "")
    match = re.search(
        r"\n+\s*(?=(?:She|He|They|The|A|An)\b|[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\s+"
        r"(?:leans|sits|stands|walks|watches|looks|stays|turns|drops|picks|reaches)\b)",
        body,
    )
    if not match or match.start() < 8:
        return -1
    return match.start()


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
        if close_m:
            out.append(raw[m.start() : close_m.end()])
            pos = close_m.end()
            continue
        next_open = open_re.search(raw, open_end)
        end = next_open.start() if next_open else length
        inner = raw[open_end:end]
        cut = _narration_resumes_after(inner)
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


def _tail_looks_like_staging(tail: str) -> bool:
    if _BLEED_STAGE_RE.search(tail):
        return True
    return bool(
        re.match(
            r"(?i)^[A-Za-z][A-Za-zÀ-ÿ' -]{0,40}\s+"
            r"(?:sighs|leans|sets|flicks|rolls|folds|crosses|watches|glances|mutters|shrugs)\b",
            tail.strip(),
        )
    )


def _split_speech_from_staging_in_tag_inner(inner: str) -> Tuple[str, Optional[str]]:
    """Move trailing stage direction out of a dialogue tag's inner text."""
    body = str(inner or "").strip()
    if len(body) < 48:
        return body, None
    m = _SPEECH_THEN_STAGE_RE.match(body)
    if m:
        speech, tail = m.group(1).strip(), m.group(2).strip()
        if len(speech) >= 8 and len(tail) >= 16 and _tail_looks_like_staging(tail):
            return speech, tail
    for punct in (". ", "? ", "! "):
        idx = body.find(punct)
        if idx < 0 or idx > len(body) - 20:
            continue
        speech = body[: idx + 1].strip()
        tail = body[idx + len(punct) :].strip()
        if len(speech) < 8 or len(tail) < 16:
            continue
        if _tail_looks_like_staging(tail):
            return speech, tail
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
        if re.match(r"(?i)^(she|he|they)\b", inner) and _BLEED_STAGE_RE.search(inner):
            diag["dialogue_bleed_splits"] = diag.get("dialogue_bleed_splits", 0) + 1
            out.append(f"\n\n{inner}")
            pos = close_m.end()
            continue
        speech, tail = _split_speech_from_staging_in_tag_inner(inner)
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
    body = str(text or "")
    if not body:
        return False
    if len(body) > 120 and _BLEED_STAGE_RE.search(body):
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
    explicit = str(row.get("gender") or row.get("pronouns") or "").strip().lower()
    if explicit.startswith("she") or explicit in {"f", "female", "woman", "w"}:
        return "she"
    if explicit.startswith("he") or explicit in {"m", "male", "man"}:
        return "he"
    if "they" in explicit or explicit in {"nb", "nonbinary", "non-binary"}:
        return "they"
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
        kind, name = _classify_who(hit.group("who"), roster, npcs)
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


def _lift_loose_quotes(text: str, roster: List[dict]) -> Tuple[str, int]:
    """Move a quoted line into the speaker's tag when the speaker is one NPC.

    A name plus a speech verb, or she/he/they when that pronoun fits one person
    here, is enough. A quoted title in the middle of a sentence stays prose.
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
        speaker, leave = _attribution_speaker(before[-180:], after[:160], inner, roster, npcs)
        if leave:
            continue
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
