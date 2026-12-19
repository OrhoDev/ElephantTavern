"""
Split narrator prose into structured UI panels (dialogue vs narration).

Mirrors frontend/src/utils/parser.js so persisted turn_log panels are consistent
with what RegularTurn renders after client-side re-parsing.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from engine.narration_panels.normalize_document import quoted_dialogue_text

_ATTR_VERB = (
    r"(?:says|said|speaks|spoke|speak|shouts|shouted|barks|barked|murmurs|murmured|whispers|whispered|"
    r"calls|called|asks|asked|replies|replied|snaps|snapped|growls|growled|snarls|snarled|"
    r"demands|demanded|mutters|muttered|drawls|drawled|breathes|breathed|commands|commanded|"
    r"adds|added|continues|continued|offers|offered|warns|warned|notes|noted|"
    r"tells|told|states|stated)"
)


def _normalize_dialogue_text(text: str) -> str:
    t = str(text or "").strip()
    if not t:
        return t
    if t.endswith(","):
        t = t[:-1].rstrip()
    if t and not re.search(r"[.!?…]$", t):
        t = f"{t}."
    return t
_MULTI_NAME_ATTR_RE = re.compile(
    rf"([A-Z][a-zA-ZÀ-ÿ'-]+(?:\s+[A-Z][a-zA-ZÀ-ÿ'-]+)+)\s+{_ATTR_VERB}\b[^\"']*$",
    re.IGNORECASE,
)
_SINGLE_NAME_ATTR_RE = re.compile(
    rf"\b([A-Z][a-zA-ZÀ-ÿ'-]{{2,30}})\s+{_ATTR_VERB}\b[^\"']*$",
)
_SPEAKER_PREFIX_RE = re.compile(r"^([A-Za-z][A-Za-zÀ-ÿ\s'-]{1,40}):\s*")
_TOKEN_RE = re.compile(r'(\*\*[^*]+\*\*|\*[^*]+\*|["“«][^"”»]+["”»])')
_LINE_DIALOGUE_RE = re.compile(
    r"^([A-Za-z][A-Za-zÀ-ÿ\s'-]{1,30}):\s*(?:"
    r'["“«]([^"”»]+)["”»]'
    r"|"
    r"(?<![A-Za-z])['‘]([^'’]+)['’](?![A-Za-z])"
    r")$",
    re.IGNORECASE,
)
_SOLO_DIALOGUE_RE = re.compile(
    r'^(?:["“«]([^"”»]+)["”»]|(?<![A-Za-z])[\'‘]([^\'’]+)[\'’](?![A-Za-z]))$'
)

_PRONOUNS = frozenset({
    "i", "you", "he", "him", "his", "she", "her", "hers", "they", "them", "their", "theirs",
    "it", "its", "we", "us", "our", "ours", "me", "my", "mine", "your", "yours",
    "one", "someone", "somebody", "everyone", "anyone", "nobody",
    "this", "that", "these", "those",
})
_ROLES = frozenset({
    "traveler", "friend", "stranger", "vagrant", "scout", "officer", "guard", "guards",
    "man", "woman", "boy", "girl", "voice", "figure", "speaker", "narrator", "npc",
})


def _is_invalid_speaker(name: str) -> bool:
    raw = str(name or "").strip()
    if not raw:
        return True
    low = raw.lower()
    words = low.split()
    if len(words) == 1:
        if words[0] in _PRONOUNS or words[0] in _ROLES:
            return True
        if not re.fullmatch(r"[A-Z][a-zA-ZÀ-ÿ'-]{2,}", raw):
            return True
        return False
    if any(w in _PRONOUNS for w in words):
        return True
    if re.search(r"\b(as|on|in|at|to|from|with|while|before|after|when|remaining|focus)\b", raw, re.I):
        return True
    if len(raw) > 40 or len(words) > 5:
        return True
    tokens = raw.split()
    if not all(re.fullmatch(r"[A-Z][a-zA-ZÀ-ÿ'-]+", t) for t in tokens):
        return True
    return False


def _sanitize_speaker(name: Optional[str]) -> Optional[str]:
    raw = str(name or "").strip()
    if not raw or _is_invalid_speaker(raw):
        return None
    return raw


def _parse_speaker_prefix(line: str) -> tuple[Optional[str], str]:
    m = _SPEAKER_PREFIX_RE.match(line or "")
    if not m:
        return None, line
    candidate = m.group(1).strip()
    if _is_invalid_speaker(candidate):
        return None, line
    return candidate, line[m.end() :].strip()


def _find_last_mentioned(text: str, player_name: Optional[str] = None) -> Optional[str]:
    names = re.findall(r"\b([A-Z][a-zA-ZÀ-ÿ]+(?:\s+[A-Z][a-zA-ZÀ-ÿ'-]+)+)\b", text or "")
    player_low = str(player_name or "").strip().lower()
    for name in reversed(names):
        candidate = name.strip()
        if player_low and candidate.lower() == player_low:
            continue
        if not _is_invalid_speaker(candidate):
            return candidate
    return None


def _roster_names(characters: Optional[List[Any]]) -> List[str]:
    names: List[str] = []
    for row in characters or []:
        if isinstance(row, dict):
            nm = str(row.get("name") or "").strip()
            if nm:
                names.append(nm)
        elif isinstance(row, str) and row.strip():
            names.append(row.strip())
    return names


def _find_roster_mention(text: str, roster: List[str], player_name: Optional[str] = None) -> Optional[str]:
    """Last roster name appearing in text (closest to end / nearest the quote)."""
    if not text or not roster:
        return None
    player_low = str(player_name or "").strip().lower()
    hay_low = str(text).lower()
    best: Optional[str] = None
    best_idx = -1
    for name in sorted(roster, key=len, reverse=True):
        if player_low and name.lower() == player_low:
            continue
        idx = hay_low.rfind(name.lower())
        if idx > best_idx:
            best_idx = idx
            best = name
        first = name.split()[0].lower() if name.split() else ""
        if len(first) >= 2:
            for m in re.finditer(rf"\b{re.escape(first)}\b(?:'s)?", hay_low):
                if m.start() > best_idx:
                    best_idx = m.start()
                    best = name
    return best


def _find_first_roster_mention(
    text: str,
    roster: List[str],
    player_name: Optional[str] = None,
) -> Optional[str]:
    """Earliest roster name in text — good for the first inline quote on a line."""
    if not text or not roster:
        return None
    player_low = str(player_name or "").strip().lower()
    hay_low = str(text).lower()
    best: Optional[str] = None
    best_idx = 10**9
    for name in roster:
        if player_low and name.lower() == player_low:
            continue
        idx = hay_low.find(name.lower())
        if idx >= 0 and idx < best_idx:
            best_idx = idx
            best = name
        first = name.split()[0].lower() if name.split() else ""
        if len(first) >= 2:
            m = re.search(rf"\b{re.escape(first)}\b(?:'s)?", hay_low)
            if m and m.start() < best_idx:
                best_idx = m.start()
                best = name
    return best


def _infer_speaker_from_roster_attribution(
    before: str,
    roster: List[str],
    player_name: Optional[str] = None,
) -> Optional[str]:
    text = re.sub(r"[,;:]\s*$", "", (before or "").strip())
    if not text or not roster:
        return None
    player_low = str(player_name or "").strip().lower()
    for name in sorted(roster, key=len, reverse=True):
        if player_low and name.lower() == player_low:
            continue
        esc = re.escape(name)
        if re.search(rf"{esc}\s+{_ATTR_VERB}\b", text, re.I):
            return _sanitize_speaker(name)
    return None


def _infer_speaker_from_after_quote(
    after: str,
    before: str,
    roster: List[str],
    player_name: Optional[str] = None,
) -> Optional[str]:
    text = re.sub(r"^,\s*", "", (after or "").strip())
    if not text:
        return None
    named = re.match(
        rf"^([A-Z][a-zA-ZÀ-ÿ'-]+(?:\s+[A-Z][a-zA-ZÀ-ÿ'-]+)*)\s+{_ATTR_VERB}\b",
        text,
        re.I,
    )
    if named:
        return _sanitize_speaker(named.group(1).strip())
    if re.match(rf"^(she|he)\s+{_ATTR_VERB}\b", text, re.I):
        # Pronoun tags: only trust a name in the same clause before the quote — never
        # the global "last mentioned" from a prior line (prevents Ren/Lane cross-line bugs).
        return _find_roster_mention(before, roster, player_name)
    return None


def _infer_speaker_from_attribution(before: str, last_mentioned: Optional[str], player_name: Optional[str] = None, roster: Optional[List[str]] = None) -> Optional[str]:
    if roster:
        hit = _infer_speaker_from_roster_attribution(before, roster, player_name)
        if hit:
            return hit
    text = re.sub(r"[,;:]\s*$", "", (before or "").strip())
    if not text:
        return None
    player_low = str(player_name or "").strip().lower()
    m = _MULTI_NAME_ATTR_RE.search(text)
    if m:
        name = m.group(1).strip()
        if player_low and name.lower() == player_low:
            return None
        if not _is_invalid_speaker(name):
            return name
    m = _SINGLE_NAME_ATTR_RE.search(text)
    if m:
        name = m.group(1).strip()
        if player_low and name.lower() == player_low:
            return None
        if not _is_invalid_speaker(name):
            return name
    if last_mentioned and player_low and str(last_mentioned).strip().lower() == player_low:
        return None
    return None


def _infer_inline_quote_speaker(
    before: str,
    between: str,
    last_mentioned: Optional[str],
    *,
    quote_index: int,
    roster: Optional[List[str]] = None,
    player_name: Optional[str] = None,
) -> Optional[str]:
    """Attribute inline ``"…"`` speech on a single prose line."""
    roster = roster or []
    hit = _infer_speaker_from_attribution(before, last_mentioned, player_name, roster)
    if hit:
        return hit
    hit = _infer_speaker_from_after_quote(between, before, roster, player_name)
    if hit:
        return hit
    if quote_index == 0:
        hit = _find_first_roster_mention(before, roster, player_name)
        if hit:
            return _sanitize_speaker(hit)
    tail = before[-80:] if len(before) > 80 else before
    hit = _find_roster_mention(tail, roster, player_name)
    if hit:
        return _sanitize_speaker(hit)
    if last_mentioned:
        return _sanitize_speaker(last_mentioned)
    return None


def _sentence_chunks(text: str) -> List[str]:
    normalized = re.sub(r"\s+", " ", (text or "").strip())
    if not normalized:
        return []
    parts = re.findall(r"[^.!?]+[.!?]+|[^.!?]+$", normalized) or [normalized]
    cleaned = [p.strip() for p in parts if p.strip()]
    out: List[str] = []
    i = 0
    while i < len(cleaned):
        cur = cleaned[i]
        nxt = cleaned[i + 1] if i + 1 < len(cleaned) else None
        if nxt and len(cur) < 38 and len(nxt) < 38:
            out.append(f"{cur} {nxt}".strip())
            i += 2
        else:
            out.append(cur)
            i += 1
    return out


def _peek_next_attribution(lines: List[str], idx: int, roster: List[str]) -> Optional[str]:
    if idx + 1 >= len(lines):
        return None
    nxt = re.sub(r"^BEAT\s*\d+:\s*", "", lines[idx + 1].strip(), flags=re.IGNORECASE)
    if not nxt:
        return None
    named = re.match(
        rf"^([A-Z][a-zA-ZÀ-ÿ'-]+(?:\s+[A-Z][a-zA-ZÀ-ÿ'-]+)*)\s+{_ATTR_VERB}\b",
        nxt,
        re.I,
    )
    if named:
        return _sanitize_speaker(named.group(1).strip())
    if re.match(rf"^(she|he)\s+{_ATTR_VERB}\b", nxt, re.I):
        return None
    return None


def _resolve_solo_dialogue_speaker(
    *,
    pending_speaker: Optional[str],
    prev_narration: str,
    next_explicit: Optional[str],
    roster: List[str],
    player_name: Optional[str],
) -> Optional[str]:
    if pending_speaker:
        return _sanitize_speaker(pending_speaker)
    if next_explicit:
        return next_explicit
    if roster and prev_narration.strip():
        mentions = []
        hay_low = prev_narration.lower()
        player_low = str(player_name or "").strip().lower()
        for name in roster:
            if player_low and name.lower() == player_low:
                continue
            if name.lower() in hay_low:
                mentions.append(name)
        if len(mentions) == 1:
            return _sanitize_speaker(mentions[0])
    return None


def _parse_mixed_line(
    line: str,
    last_mentioned: Optional[str] = None,
    player_name: Optional[str] = None,
    roster: Optional[List[str]] = None,
) -> tuple[Optional[List[Dict[str, Any]]], Optional[str]]:
    working = (line or "").strip()
    if not working:
        return None, last_mentioned

    speaker_prefix, working = _parse_speaker_prefix(working)

    found = list(_TOKEN_RE.finditer(working))
    if not found:
        return None, last_mentioned

    out: List[Dict[str, Any]] = []
    cursor = 0
    speaker_used = False
    dialogue_quote_index = 0

    def push_plain(plain: str) -> None:
        nonlocal last_mentioned
        for chunk in _sentence_chunks(plain):
            out.append({"type": "narration", "text": chunk})
            who = _find_roster_mention(chunk, roster or [], player_name) or _find_last_mentioned(
                chunk, player_name
            )
            if who and not _is_invalid_speaker(who):
                last_mentioned = _sanitize_speaker(who) or last_mentioned

    for fi, item in enumerate(found):
        before = working[cursor : item.start()].strip()
        if before:
            push_plain(before)

        tok = item.group(0).strip()
        tail_end = found[fi + 1].start() if fi + 1 < len(found) else len(working)
        between = working[item.end() : tail_end].strip()

        if re.fullmatch(r"\*\*[^*]+\*\*", tok):
            out.append({"type": "impact", "text": tok.replace("**", "").strip()})
        elif re.fullmatch(r"\*[^*]+\*", tok):
            txt = tok[1:-1].strip()
            speaker = speaker_prefix if speaker_prefix and not speaker_used and item.start() == 0 else None
            panel: Dict[str, Any] = {"type": "thought", "text": txt}
            speaker = _sanitize_speaker(speaker)
            if speaker:
                panel["speaker"] = speaker
                speaker_used = True
                last_mentioned = speaker
            out.append(panel)
        elif re.fullmatch(r'["“«][^"”»]+["”»]', tok):
            txt = _normalize_dialogue_text(tok[1:-1])
            speaker = None
            if speaker_prefix and not speaker_used and item.start() == 0:
                speaker = speaker_prefix
                speaker_used = True
            else:
                speaker = _infer_inline_quote_speaker(
                    before,
                    between,
                    last_mentioned,
                    quote_index=dialogue_quote_index,
                    roster=roster,
                    player_name=player_name,
                )
            dialogue_quote_index += 1
            panel = {"type": "dialogue", "text": txt}
            speaker = _sanitize_speaker(speaker)
            player_low = str(player_name or "").strip().lower()
            if speaker and player_low and speaker.lower() == player_low:
                speaker = None
            if speaker:
                panel["speaker"] = speaker
                last_mentioned = speaker
            out.append(panel)
        cursor = item.end()

    after = working[cursor:].strip()
    if after:
        push_plain(after)
    return (out or None), last_mentioned


def narration_to_panels(
    raw: str,
    *,
    player_name: Optional[str] = None,
    characters: Optional[List[Any]] = None,
) -> List[Dict[str, Any]]:
    """Convert narrator prose into dialogue/narration panels for turn_log."""
    panels: List[Dict[str, Any]] = []
    last_mentioned: Optional[str] = None
    pending_speaker: Optional[str] = None
    roster = _roster_names(characters)
    lines = (raw or "").split("\n")
    prev_narration = ""

    for idx, line in enumerate(lines):
        t = line.strip()
        if not t:
            continue
        t = re.sub(r"^BEAT\s*\d+:\s*", "", t, flags=re.IGNORECASE)

        label_only = re.match(r"^([A-Za-z][A-Za-zÀ-ÿ\s'-]{1,40}):\s*$", t)
        if label_only:
            spk = _sanitize_speaker(label_only.group(1).strip())
            if spk:
                pending_speaker = spk
                last_mentioned = spk
            continue

        dm = _LINE_DIALOGUE_RE.match(t)
        if dm:
            spk = _sanitize_speaker(dm.group(1).strip()) or pending_speaker
            panel = {"type": "dialogue", "text": _normalize_dialogue_text(quoted_dialogue_text(dm, skip=1))}
            if spk:
                panel["speaker"] = spk
                last_mentioned = spk
            pending_speaker = None
            panels.append(panel)
            continue

        solo = _SOLO_DIALOGUE_RE.match(t)
        if solo:
            panel = {"type": "dialogue", "text": _normalize_dialogue_text(quoted_dialogue_text(solo))}
            spk = _resolve_solo_dialogue_speaker(
                pending_speaker=pending_speaker,
                prev_narration=prev_narration,
                next_explicit=_peek_next_attribution(lines, idx, roster),
                roster=roster,
                player_name=player_name,
            )
            if spk:
                panel["speaker"] = spk
                last_mentioned = spk
            pending_speaker = None
            prev_narration = ""
            panels.append(panel)
            continue

        mixed, last_mentioned = _parse_mixed_line(
            t, last_mentioned, player_name, roster
        )
        structured = mixed and any(p.get("type") in ("dialogue", "thought", "impact") for p in mixed)
        if mixed and (len(mixed) > 1 or structured):
            if mixed and any(p.get("type") in ("dialogue", "thought") for p in mixed):
                pending_speaker = None
            panels.extend(mixed)
            prev_narration = ""
            continue

        if re.fullmatch(r"\*\*[^*]+\*\*", t):
            panels.append({"type": "impact", "text": t.replace("**", "").strip()})
            prev_narration = ""
            continue

        narration_chunks: List[str] = []
        for chunk in _sentence_chunks(t):
            panels.append({"type": "narration", "text": chunk})
            narration_chunks.append(chunk)
            who = _find_roster_mention(chunk, roster, player_name) if roster else _find_last_mentioned(chunk, player_name)
            if not who and not roster:
                who = _find_last_mentioned(chunk, player_name)
            if who and not _is_invalid_speaker(who):
                last_mentioned = who
        if narration_chunks:
            prev_narration = " ".join(narration_chunks)
        else:
            prev_narration = ""

    return panels
