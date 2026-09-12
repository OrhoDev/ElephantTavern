"""Parse player RP input into narration / dialogue / thought / action segments.

Mirrors frontend/src/utils/userInputSegments.js for prompt formatting.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

USER_TOKEN_RE = re.compile(
    r'([\u0022\u201c\u00ab][^\u0022\u201d\u00bb]+[\u0022\u201d\u00bb]'
    r"|(?<!\S)(?:'(?:[^']|'[a-zA-Z])*'|\u2018(?:[^\u2018\u2019]|'[a-zA-Z])*\u2019)"
    r"|\*[\u0022\u201c][^\u0022\u201d*]+[\u0022\u201d]\*"
    r"|\*\*[^*]+\*\*"
    r"|\*[^*]+\*)",
    re.IGNORECASE,
)

DIALOGUE_TOKEN_RE = re.compile(r'^[\u0022\u201c\u00ab][^\u0022\u201d\u00bb]+[\u0022\u201d\u00bb]$')
THOUGHT_TOKEN_RE = re.compile(r"^(?:'(?:[^']|'[a-zA-Z])*'|\u2018(?:[^\u2018\u2019]|'[a-zA-Z])*\u2019)$")
ASTERISK_THOUGHT_TOKEN_RE = re.compile(
    r"^\*[\u0022\u201c][^\u0022\u201d*]+[\u0022\u201d]\*$"
)
ACTION_TOKEN_RE = re.compile(r"^\*[^*]+\*$")
ACTION_EMPHASIS_TOKEN_RE = re.compile(r"^\*\*[^*]+\*\*$")

_MARKUP_HINT_RE = re.compile(
    r'[\u0022\u201c\u00ab\u2018\'\*]',
)


def user_body_for_play(raw: str, user_name: str = "") -> str:
    t = str(raw or "").strip()
    if t.startswith("//"):
        t = t[2:].strip()
    name = str(user_name or "").strip()
    if name:
        escaped = re.escape(name)
        t = re.sub(rf"^{escaped}\s*:\s*", "", t, flags=re.I).strip()
    if re.match(r"^[^:]+:\s*(?:['\"\u2018\u201c*]|\*\*)", t):
        t = re.sub(r"^[^:]+:\s*", "", t).strip()
    return t


def strip_user_thought_quotes(text: str) -> str:
    t = str(text or "").strip()
    if not re.match(r"^['\u2018]", t):
        return t
    open_ch = t[0]
    close_ch = "\u2019" if open_ch == "\u2018" else "'"
    t = t[1:]
    t = re.sub(rf"{re.escape(close_ch)}([.!?…,;:])$", r"\1", t)
    if t.endswith(close_ch):
        t = t[:-1]
    return t.strip()


def _narration_from_gap(raw_slice: str, has_prior: bool) -> Optional[Dict[str, str]]:
    raw = str(raw_slice or "")
    if not raw.strip():
        return None
    text = raw.strip()
    if has_prior and re.match(r"^\s", raw):
        return {"type": "narration", "text": f" {text}"}
    return {"type": "narration", "text": text}


def _strip_asterisk_thought(text: str) -> str:
    t = str(text or "").strip()
    if t.startswith("*") and t.endswith("*") and len(t) >= 4:
        t = t[1:-1].strip()
    if len(t) >= 2 and t[0] in '"“' and t[-1] in '"”':
        return t[1:-1].strip()
    return strip_user_thought_quotes(t)


def _sole_segment_type(src: str) -> str:
    t = str(src or "").strip()
    if DIALOGUE_TOKEN_RE.match(t):
        return "dialogue"
    if ASTERISK_THOUGHT_TOKEN_RE.match(t):
        return "thought"
    if THOUGHT_TOKEN_RE.match(t):
        return "thought"
    if ACTION_EMPHASIS_TOKEN_RE.match(t):
        return "action_emphasis"
    if ACTION_TOKEN_RE.match(t):
        return "action"
    return "narration"


def _segment_from_token(tok: str) -> Optional[Dict[str, str]]:
    t = str(tok or "").strip()
    if ACTION_EMPHASIS_TOKEN_RE.match(t):
        return {"type": "action_emphasis", "text": t[2:-2].strip()}
    if ASTERISK_THOUGHT_TOKEN_RE.match(t):
        return {"type": "thought", "text": _strip_asterisk_thought(t)}
    if ACTION_TOKEN_RE.match(t):
        return {"type": "action", "text": t[1:-1].strip()}
    if DIALOGUE_TOKEN_RE.match(t):
        return {"type": "dialogue", "text": t[1:-1].strip()}
    if THOUGHT_TOKEN_RE.match(t):
        return {"type": "thought", "text": strip_user_thought_quotes(t)}
    return None


def parse_user_input_segments(input_text: str) -> List[Dict[str, str]]:
    src = str(input_text or "").strip()
    if not src:
        return []

    out: List[Dict[str, str]] = []
    cursor = 0
    for m in USER_TOKEN_RE.finditer(src):
        before_seg = _narration_from_gap(src[cursor : m.start()], len(out) > 0)
        if before_seg:
            out.append(before_seg)
        seg = _segment_from_token(m.group(0))
        if seg:
            out.append(seg)
        cursor = m.end()

    after_seg = _narration_from_gap(src[cursor:], len(out) > 0)
    if after_seg:
        out.append(after_seg)

    if out:
        return out

    kind = _sole_segment_type(src)
    if kind == "dialogue":
        return [{"type": "dialogue", "text": src[1:-1].strip()}]
    if kind == "thought":
        if ASTERISK_THOUGHT_TOKEN_RE.match(src):
            return [{"type": "thought", "text": _strip_asterisk_thought(src)}]
        return [{"type": "thought", "text": strip_user_thought_quotes(src)}]
    if kind == "action_emphasis":
        return [{"type": "action_emphasis", "text": src[2:-2].strip()}]
    if kind == "action":
        return [{"type": "action", "text": src[1:-1].strip()}]
    return [{"type": "narration", "text": src}]


def segments_have_markup(segments: List[Dict[str, str]], body: str) -> bool:
    if len(segments) > 1:
        return True
    if segments and segments[0].get("type") != "narration":
        return True
    return bool(_MARKUP_HINT_RE.search(body))


def _escape_xml_text(text: str) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


_SEGMENT_TAG = {
    "narration": "player_narration",
    "thought": "player_thought",
    "dialogue": "player_dialogue",
    "action": "player_action",
    "action_emphasis": "player_action",
}


def format_segments_for_prompt(speaker: str, segments: List[Dict[str, str]]) -> str:
    who = (speaker or "You").strip() or "You"
    lines = [f"{who}:"]
    for seg in segments:
        kind = str(seg.get("type") or "narration")
        tag = _SEGMENT_TAG.get(kind, "player_narration")
        text = _escape_xml_text(seg.get("text") or "")
        if kind == "action_emphasis":
            lines.append(f'<{tag} emphasis="strong">{text}</{tag}>')
        else:
            lines.append(f"<{tag}>{text}</{tag}>")
    return "\n".join(lines)
