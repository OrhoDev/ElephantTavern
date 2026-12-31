"""Parse player RP input into narration / dialogue / thought / action segments.

Mirrors frontend/src/utils/userInputSegments.js for prompt formatting.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

PROSE_MARKER_ROLES = ("narration", "action", "dialogue", "thought")
DEFAULT_PROSE_MARKERS: Dict[str, str] = {
    "narration": "",
    "action": "*",
    "dialogue": '"',
    "thought": "",
}
MAX_WRAPPER_LEN = 12

_ROLE_BLURBS = {
    "narration": "scene framing / description (not spoken)",
    "action": "player prose / staging (not spoken dialogue)",
    "dialogue": "spoken dialogue (NPCs can hear this)",
    "thought": "internal thought (NPCs cannot hear this)",
}

USER_TOKEN_RE = re.compile(
    r'([\u0022\u201c\u00ab][^\u0022\u201d\u00bb]+[\u0022\u201d\u00bb]'
    r"|\*[\u0022\u201c][^\u0022\u201d*]+[\u0022\u201d]\*"
    r"|\*\*[^*]+\*\*"
    r"|\*[^*]+\*)",
    re.IGNORECASE,
)

_LEGACY_DEFAULT_PROSE_MARKERS: Dict[str, str] = {
    **DEFAULT_PROSE_MARKERS,
    "thought": "'",
}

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


def wrap_pair(raw: str) -> Tuple[str, str]:
    """Open/close delimiters for a stored wrapper field.

    Empty = unmarked. ``open...close`` sets both sides. Otherwise close is the
    same string, or the reverse when that is needed (``*"`` → ``"*``).
    """
    s = (
        str(raw or "")
        .replace("\r", "")
        .replace("\n", "")
        .replace("<", "")
        .replace(">", "")
        .strip()
    )
    if len(s) > MAX_WRAPPER_LEN:
        s = s[:MAX_WRAPPER_LEN]
    if not s:
        return "", ""
    if "..." in s:
        left, right = s.split("...", 1)
        open_s = left.strip()[:MAX_WRAPPER_LEN]
        close_s = right.strip()[:MAX_WRAPPER_LEN]
        return open_s, close_s
    close_s = s[::-1] if s != s[::-1] else s
    return s, close_s


def _canonical_wrapper_field(open_s: str, close_s: str) -> str:
    if not open_s and not close_s:
        return ""
    if open_s == close_s or (open_s and open_s[::-1] == close_s):
        return open_s
    if close_s:
        return f"{open_s}...{close_s}"
    return open_s


def normalize_prose_markers(raw: Any) -> Dict[str, str]:
    src = raw if isinstance(raw, dict) else {}
    out: Dict[str, str] = {}
    seen: set[Tuple[str, str]] = set()
    for role in PROSE_MARKER_ROLES:
        if role in src:
            val = "" if src.get(role) is None else str(src.get(role))
        else:
            val = DEFAULT_PROSE_MARKERS[role]
        open_s, close_s = wrap_pair(val)
        key = (open_s, close_s)
        if open_s and key in seen:
            d_open, d_close = wrap_pair(DEFAULT_PROSE_MARKERS[role])
            if d_open and (d_open, d_close) not in seen:
                open_s, close_s = d_open, d_close
            else:
                open_s, close_s = "", ""
        if open_s:
            seen.add((open_s, close_s))
        out[role] = _canonical_wrapper_field(open_s, close_s)
    if out == _LEGACY_DEFAULT_PROSE_MARKERS and "thought" not in src:
        out = dict(DEFAULT_PROSE_MARKERS)
    return out


def is_simple_prose_markers(raw: Any) -> bool:
    return normalize_prose_markers(raw) == dict(DEFAULT_PROSE_MARKERS)


def is_default_prose_markers(raw: Any) -> bool:
    return is_simple_prose_markers(raw)


def unmarked_prose_role(markers: Optional[Dict[str, str]] = None) -> str:
    table = normalize_prose_markers(markers)
    for role in PROSE_MARKER_ROLES:
        open_s, _ = wrap_pair(table.get(role) or "")
        if not open_s:
            return role
    return "narration"


def prose_markers_fingerprint(raw: Any) -> str:
    table = normalize_prose_markers(raw)
    return "|".join(f"{role}={table[role]}" for role in PROSE_MARKER_ROLES)


def compose_prose_markers_prompt_block(raw: Any = None, *, audience: str = "output") -> str:
    """Wrapper legend.

    ``audience="output"`` is the legacy prose narrator: wrappers apply to the reply.
    ``audience="player"`` is the structured narrator: wrappers describe <user_action>
    only. The reply format lives in <output_contract>.
    """
    table = normalize_prose_markers(raw)
    player_only = str(audience or "").strip().lower() == "player"
    lines = [
        "<prose_markers>",
        (
            "How the player wrote <user_action>. Not your reply format."
            if player_only
            else "Player writing conventions for this app:"
        ),
    ]
    if is_simple_prose_markers(table):
        lines.append(
            "- No wrapper = what the words say: scene framing or description, or a line said aloud without marks."
        )
        if player_only:
            lines.append(
                "- *...* / **...** = <player_prose> (gesture, staging, or private note). "
                "NPCs may react only to what would be visibly shown; never treat the text "
                "as spoken or mind-read private motive."
            )
            lines.append(
                '- "..." = spoken dialogue (<player_dialogue>; NPCs can hear this).'
            )
        else:
            lines.append('- "..." = spoken dialogue (NPCs can hear this).')
            lines.append(
                "- *...* = player prose / staging (not spoken dialogue). "
                "NPCs hear only quoted dialogue; react to visible acts in prose, "
                "not private motive."
            )
    else:
        n_open, _ = wrap_pair(table.get("narration") or "")
        if not n_open:
            lines.append(
                "- No wrapper = what the words say: scene framing or description, or a line said aloud without marks."
            )
        for role in PROSE_MARKER_ROLES:
            open_s, close_s = wrap_pair(table.get(role) or "")
            if not open_s:
                continue
            if role == "action":
                blurb = "player prose / staging tagged <player_prose> (not spoken dialogue)"
            else:
                blurb = _ROLE_BLURBS[role]
            wrapped = f"{open_s}...{close_s}"
            lines.append(f"- {wrapped} = {role} ({blurb}).")
        t_open, _ = wrap_pair(table.get("thought") or "")
        a_open, _ = wrap_pair(table.get("action") or "")
        d_open, _ = wrap_pair(table.get("dialogue") or "")
        if t_open and a_open == "*" and d_open == '"':
            lines.append('- *"..."* = thought (nested form; not spoken).')
        if a_open == "*":
            lines.append('- **...** = emphasized <player_prose> (not spoken).')
    lines.append(
        "When <user_action> contains <player_narration>, <player_prose>, "
        "<player_dialogue>, or <player_thought> tags, honor those roles over raw "
        "punctuation or leftover asterisks."
    )
    lines.append(
        "Only <player_dialogue>, and unwrapped words that read as said aloud, are heard. NPCs may react to visible content in "
        "<player_prose> or <player_narration>, but must not answer or quote private "
        "motive or <player_thought> unless the same words are said aloud. "
        "Do not invent or rephrase the player's words. Do not re-stage "
        "player_prose or player_narration — those already happened."
    )
    if not player_only:
        lines.append(
            "When mixing NPC thought or physical action into the narration field, use the same wrappers. "
            "Spoken NPC lines belong in dialogue; if they appear inline, use the dialogue wrapper."
        )
    lines.append("</prose_markers>")
    return "\n".join(lines)


def user_body_for_play(raw: str, user_name: str = "", markers: Optional[Dict[str, str]] = None) -> str:
    t = str(raw or "").strip()
    if t.startswith("//"):
        t = t[2:].strip()
    name = str(user_name or "").strip()
    if name:
        escaped = re.escape(name)
        t = re.sub(rf"^{escaped}\s*:\s*", "", t, flags=re.I).strip()
    starts = "*\"\u201c"
    table = normalize_prose_markers(markers) if markers is not None else DEFAULT_PROSE_MARKERS
    for role in PROSE_MARKER_ROLES:
        open_s, _ = wrap_pair(table.get(role) or "")
        if open_s:
            starts += open_s[0]
    starts = re.escape("".join(dict.fromkeys(starts)))
    if re.match(rf"^[^:]+:\s*(?:[{starts}]|\*\*)", t):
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


def _gap_segment(raw_slice: str, has_prior: bool, role: str = "narration") -> Optional[Dict[str, str]]:
    raw = str(raw_slice or "")
    if not raw.strip():
        return None
    text = raw.strip()
    kind = role if role in PROSE_MARKER_ROLES else "narration"
    if has_prior and re.match(r"^\s", raw):
        return {"type": kind, "text": f" {text}"}
    return {"type": kind, "text": text}


def _narration_from_gap(raw_slice: str, has_prior: bool) -> Optional[Dict[str, str]]:
    return _gap_segment(raw_slice, has_prior, "narration")


def _strip_asterisk_inner(text: str) -> str:
    """Strip *...* or *\"...\"* wrappers to the inner text (default markers)."""
    t = str(text or "").strip()
    if t.startswith("*") and t.endswith("*") and len(t) >= 4:
        t = t[1:-1].strip()
    if len(t) >= 2 and t[0] in '"“' and t[-1] in '"”':
        return t[1:-1].strip()
    return t


def _sole_segment_type(src: str) -> str:
    t = str(src or "").strip()
    if DIALOGUE_TOKEN_RE.match(t):
        return "dialogue"
    if THOUGHT_TOKEN_RE.match(t):
        return "thought"
    if ACTION_EMPHASIS_TOKEN_RE.match(t):
        return "prose_emphasis"
    if ASTERISK_THOUGHT_TOKEN_RE.match(t) or ACTION_TOKEN_RE.match(t):
        return "prose"
    return "narration"


def _build_default_user_token_re(table: Dict[str, str]) -> re.Pattern[str]:
    parts = [
        r'[\u0022\u201c\u00ab][^\u0022\u201d\u00bb]+[\u0022\u201d\u00bb]',
        r"\*[\u0022\u201c][^\u0022\u201d*]+[\u0022\u201d]\*",
        r"\*\*[^*]+\*\*",
        r"\*[^*]+\*",
    ]
    t_open, _ = wrap_pair(table.get("thought") or "")
    if t_open == "'":
        parts.insert(
            1,
            r"(?<!\S)(?:'(?:[^']|'[a-zA-Z])*'|\u2018(?:[^\u2018\u2019]|'[a-zA-Z])*\u2019)",
        )
    return re.compile("(" + "|".join(parts) + ")", re.IGNORECASE)


def _segment_from_token(tok: str, *, simple: bool = True) -> Optional[Dict[str, str]]:
    t = str(tok or "").strip()
    if ACTION_EMPHASIS_TOKEN_RE.match(t):
        return {"type": "prose_emphasis", "text": t[2:-2].strip()}
    if ASTERISK_THOUGHT_TOKEN_RE.match(t):
        return {"type": "prose", "text": _strip_asterisk_inner(t)}
    if ACTION_TOKEN_RE.match(t):
        return {"type": "prose", "text": t[1:-1].strip()}
    if DIALOGUE_TOKEN_RE.match(t):
        return {"type": "dialogue", "text": t[1:-1].strip()}
    if not simple and THOUGHT_TOKEN_RE.match(t):
        return {"type": "thought", "text": strip_user_thought_quotes(t)}
    return None


def _strip_wrapper(text: str, open_s: str, close_s: str) -> str:
    t = str(text or "").strip()
    if open_s and t.startswith(open_s):
        t = t[len(open_s):]
    if close_s and t.endswith(close_s):
        t = t[: -len(close_s)]
    return t.strip()


def _inner_regex(close_s: str) -> str:
    if len(close_s) == 1:
        return f"[^{re.escape(close_s)}]+"
    return f"(?:(?!{re.escape(close_s)}).)+?"


def _custom_token_specs(markers: Dict[str, str]) -> List[Dict[str, Any]]:
    table = normalize_prose_markers(markers)
    specs: List[Dict[str, Any]] = []
    a_open, a_close = wrap_pair(table.get("action") or "")
    d_open, _ = wrap_pair(table.get("dialogue") or "")

    if a_open == "*" and d_open == '"' and wrap_pair(table.get("thought") or "")[0]:
        specs.append(
            {
                "kind": "thought",
                "open": '*"',
                "close": '"*',
                "pattern": ASTERISK_THOUGHT_TOKEN_RE,
                "strip": _strip_asterisk_inner,
            }
        )
    if a_open == "*":
        specs.append(
            {
                "kind": "prose_emphasis",
                "open": "**",
                "close": "**",
                "pattern": ACTION_EMPHASIS_TOKEN_RE,
                "strip": lambda tok: tok.strip()[2:-2].strip(),
            }
        )

    for role in PROSE_MARKER_ROLES:
        open_s, close_s = wrap_pair(table.get(role) or "")
        if not open_s:
            continue
        if role == "dialogue" and open_s == '"':
            specs.append(
                {
                    "kind": "dialogue",
                    "open": open_s,
                    "close": close_s,
                    "pattern": DIALOGUE_TOKEN_RE,
                    "strip": lambda tok: tok.strip()[1:-1].strip(),
                }
            )
            continue
        if role == "thought" and open_s == "'":
            specs.append(
                {
                    "kind": "thought",
                    "open": open_s,
                    "close": close_s,
                    "pattern": THOUGHT_TOKEN_RE,
                    "strip": strip_user_thought_quotes,
                }
            )
            continue
        if role == "action" and open_s == "*":
            specs.append(
                {
                    "kind": "prose",
                    "open": open_s,
                    "close": close_s,
                    "pattern": ACTION_TOKEN_RE,
                    "strip": lambda tok: tok.strip()[1:-1].strip(),
                }
            )
            continue
        if role == "action":
            # Custom action wrapper → catch-all player_prose (not spoken dialogue).
            role_kind = "prose"
        else:
            role_kind = role
        inner = _inner_regex(close_s)
        compiled = re.compile(f"^{re.escape(open_s)}{inner}{re.escape(close_s)}$")
        specs.append(
            {
                "kind": role_kind,
                "open": open_s,
                "close": close_s,
                "pattern": compiled,
                "strip": lambda tok, o=open_s, c=close_s: _strip_wrapper(tok, o, c),
            }
        )

    specs.sort(key=lambda s: -(len(s["open"]) + len(s["close"])))
    return specs


def _custom_finditer(src: str, specs: List[Dict[str, Any]]):
    combined = []
    for spec in specs:
        open_s, close_s = spec["open"], spec["close"]
        if spec["kind"] == "thought" and open_s == "'":
            combined.append(
                r"(?<!\S)(?:'(?:[^']|'[a-zA-Z])*'|\u2018(?:[^\u2018\u2019]|'[a-zA-Z])*\u2019)"
            )
            continue
        if spec["kind"] == "dialogue" and open_s == '"':
            combined.append(
                r'[\u0022\u201c\u00ab][^\u0022\u201d\u00bb]+[\u0022\u201d\u00bb]'
            )
            continue
        if spec["kind"] == "thought" and open_s == '*"':
            combined.append(r"\*[\u0022\u201c][^\u0022\u201d*]+[\u0022\u201d]\*")
            continue
        inner = _inner_regex(close_s)
        combined.append(f"{re.escape(open_s)}{inner}{re.escape(close_s)}")
    if not combined:
        return []
    token_re = re.compile("(" + "|".join(combined) + ")")
    return list(token_re.finditer(src))


def _segment_from_custom_token(tok: str, specs: List[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    t = str(tok or "").strip()
    for spec in specs:
        if spec["pattern"].match(t):
            kind = str(spec["kind"] or "narration")
            if kind in {"action", "action_emphasis"}:
                kind = "prose_emphasis" if kind == "action_emphasis" else "prose"
            return {"type": kind, "text": spec["strip"](t)}
    return None


def _parse_custom_segments(src: str, markers: Dict[str, str]) -> List[Dict[str, str]]:
    specs = _custom_token_specs(markers)
    gap_role = unmarked_prose_role(markers)
    out: List[Dict[str, str]] = []
    cursor = 0
    for m in _custom_finditer(src, specs):
        before_seg = _gap_segment(src[cursor : m.start()], len(out) > 0, gap_role)
        if before_seg:
            out.append(before_seg)
        seg = _segment_from_custom_token(m.group(0), specs)
        if seg:
            out.append(seg)
        cursor = m.end()
    after_seg = _gap_segment(src[cursor:], len(out) > 0, gap_role)
    if after_seg:
        out.append(after_seg)
    if out:
        return out
    sole = _segment_from_custom_token(src, specs)
    if sole:
        return [sole]
    return [{"type": gap_role, "text": src}]


def parse_user_input_segments(
    input_text: str,
    markers: Optional[Dict[str, str]] = None,
) -> List[Dict[str, str]]:
    src = str(input_text or "").strip()
    if not src:
        return []
    table = normalize_prose_markers(markers) if markers is not None else dict(DEFAULT_PROSE_MARKERS)
    simple = is_simple_prose_markers(table)
    if not simple:
        return _parse_custom_segments(src, table)

    token_re = _build_default_user_token_re(table)
    out: List[Dict[str, str]] = []
    cursor = 0
    for m in token_re.finditer(src):
        before_seg = _narration_from_gap(src[cursor : m.start()], len(out) > 0)
        if before_seg:
            out.append(before_seg)
        seg = _segment_from_token(m.group(0), simple=True)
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
        return [{"type": "thought", "text": strip_user_thought_quotes(src)}]
    if kind == "prose_emphasis":
        return [{"type": "prose_emphasis", "text": src[2:-2].strip()}]
    if kind == "prose":
        if ASTERISK_THOUGHT_TOKEN_RE.match(src):
            return [{"type": "prose", "text": _strip_asterisk_inner(src)}]
        return [{"type": "prose", "text": src[1:-1].strip()}]
    return [{"type": "narration", "text": src}]


def segments_have_markup(
    segments: List[Dict[str, str]],
    body: str,
    markers: Optional[Dict[str, str]] = None,
) -> bool:
    if len(segments) > 1:
        return True
    gap_role = unmarked_prose_role(markers)
    if segments and segments[0].get("type") != gap_role:
        return True
    table = normalize_prose_markers(markers) if markers is not None else dict(DEFAULT_PROSE_MARKERS)
    if is_simple_prose_markers(table):
        return bool(re.search(r'[\u0022\u201c\u00ab\*]', body))
    hint_chars = []
    for role in PROSE_MARKER_ROLES:
        open_s, close_s = wrap_pair(table.get(role) or "")
        hint_chars.extend(list(open_s + close_s))
    if not hint_chars:
        return False
    return any(ch in body for ch in hint_chars)


def _escape_xml_text(text: str) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def neutralize_prompt_markup(text: Any) -> str:
    """Strip a text block's ability to close or forge prompt tags.

    Prompt blocks are delimited by tags like ``<turn_frame>``, so any untrusted text
    interpolated between them — prior narration, retrieved memory, imported lore — can
    end a block early and have the remainder read as instructions. Only angle brackets
    are escaped: quotes and apostrophes are load-bearing in prose, and prose markers are
    forbidden from containing ``<`` or ``>`` by ``normalize_prose_markers``.
    """
    return str(text or "").replace("<", "&lt;").replace(">", "&gt;")


_SEGMENT_TAG = {
    "narration": "player_narration",
    "thought": "player_thought",
    "dialogue": "player_dialogue",
    "prose": "player_prose",
    "prose_emphasis": "player_prose",
    # Legacy aliases from older parsers / callers.
    "action": "player_prose",
    "action_emphasis": "player_prose",
}


def format_segments_for_prompt(
    speaker: str,
    segments: List[Dict[str, str]],
    *,
    markers: Optional[Dict[str, str]] = None,
) -> str:
    who = (speaker or "You").strip() or "You"
    lines = [f"{who}:"]
    for seg in segments:
        kind = str(seg.get("type") or "narration")
        tag = _SEGMENT_TAG.get(kind, "player_narration")
        text = _escape_xml_text(seg.get("text") or "")
        if kind in {"prose_emphasis", "action_emphasis"}:
            lines.append(f'<{tag} emphasis="strong">{text}</{tag}>')
        else:
            lines.append(f"<{tag}>{text}</{tag}>")
    return "\n".join(lines)
