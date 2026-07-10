"""
Split narrator prose into structured UI panels (dialogue vs narration).

Mirrors frontend/src/utils/parser.js so persisted turn_log panels are consistent
with what RegularTurn renders after client-side re-parsing.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

_ATTR_VERB = (
    r"(?:says|said|shouts|shouted|barks|barked|murmurs|murmured|whispers|whispered|"
    r"calls|called|asks|asked|replies|replied|snaps|snapped|growls|growled|"
    r"demands|demanded|mutters|muttered|breathes|breathed|commands|commanded|"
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
    r'^([A-Za-z][A-Za-zÀ-ÿ\s\'-]{1,30}):\s*["“«\'](.+?)["”»\']$',
    re.IGNORECASE,
)
_SOLO_DIALOGUE_RE = re.compile(r'^["“«\'](.+?)["”»\']$')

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


def _infer_speaker_from_after_quote(after: str, last_mentioned: Optional[str]) -> Optional[str]:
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
    if re.match(rf"^(she|he)\s+{_ATTR_VERB}\b", text, re.I) and last_mentioned:
        return _sanitize_speaker(last_mentioned)
    return None


def _infer_speaker_from_attribution(before: str, last_mentioned: Optional[str], player_name: Optional[str] = None) -> Optional[str]:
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


def _parse_mixed_line(
    line: str,
    last_mentioned: Optional[str] = None,
    player_name: Optional[str] = None,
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

    def push_plain(plain: str) -> None:
        nonlocal last_mentioned
        for chunk in _sentence_chunks(plain):
            out.append({"type": "narration", "text": chunk})
            who = _find_last_mentioned(chunk, player_name)
            if who and not _is_invalid_speaker(who):
                last_mentioned = who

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
                speaker = (
                    _infer_speaker_from_attribution(before, last_mentioned, player_name)
                    or _infer_speaker_from_after_quote(between, last_mentioned)
                    or _find_last_mentioned(before, player_name)
                    or last_mentioned
                )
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


def narration_to_panels(raw: str, *, player_name: Optional[str] = None) -> List[Dict[str, Any]]:
    """Convert narrator prose into dialogue/narration panels for turn_log."""
    panels: List[Dict[str, Any]] = []
    last_mentioned: Optional[str] = None
    for line in (raw or "").split("\n"):
        t = line.strip()
        if not t:
            continue
        t = re.sub(r"^BEAT\s*\d+:\s*", "", t, flags=re.IGNORECASE)

        mixed, last_mentioned = _parse_mixed_line(t, last_mentioned, player_name)
        structured = mixed and any(p.get("type") in ("dialogue", "thought", "impact") for p in mixed)
        if mixed and (len(mixed) > 1 or structured):
            panels.extend(mixed)
            continue

        if re.fullmatch(r"\*\*[^*]+\*\*", t):
            panels.append({"type": "impact", "text": t.replace("**", "").strip()})
            continue

        dm = _LINE_DIALOGUE_RE.match(t)
        if dm:
            spk = _sanitize_speaker(dm.group(1).strip())
            panel = {"type": "dialogue", "text": _normalize_dialogue_text(dm.group(2))}
            if spk:
                panel["speaker"] = spk
                last_mentioned = spk
            panels.append(panel)
            continue

        solo = _SOLO_DIALOGUE_RE.match(t)
        if solo:
            panels.append({"type": "dialogue", "text": _normalize_dialogue_text(solo.group(1))})
            continue

        for chunk in _sentence_chunks(t):
            panels.append({"type": "narration", "text": chunk})
            who = _find_last_mentioned(chunk, player_name)
            if who and not _is_invalid_speaker(who):
                last_mentioned = who

    return panels
