"""Player composer suggestion — LLM proposes a line; Python never applies it.

This hop is off the turn pipeline. It snapshots scene/history, asks the narrator
routing chain to write as the player, and returns untrusted composer text. The
player still has to send. Nothing here mutates GAME_SESSION or mechanics.
"""

from __future__ import annotations

import json
import re
import secrets
from typing import Any, Dict, List, Optional, Sequence, Union

from engine.context.roster_labels import (
    get_active_character,
    is_session_player,
    user_character_label_for_prompt,
)
from engine.message_format import load_prose_markers
from engine.prompt_overrides import resolve_section
from engine.pronouns import pronoun_line
from engine.turn_history import (
    ROLE_PLAYER,
    speech_tags_as_quotes,
    format_role_tagged_history,
    normalize_history_entry,
)
from engine.tuning import knob
from engine.user_input_segments import (
    neutralize_prompt_markup,
    parse_user_input_segments,
    user_body_for_play,
)

SUGGEST_TASK = "narrator"
SUGGEST_MAX_CHARS = 900
SUGGEST_HISTORY_ENTRIES = 8
SUGGEST_VOICE_CHARS = 480
SUGGEST_HISTORY_CHARS = 3600
SUGGEST_PLAYER_STYLE_ENTRIES = 10
SUGGEST_PLAYER_STYLE_CHARS = 2400
SUGGEST_MAX_TOKENS = 320
SUGGEST_CHOICE_MAX = 5
SUGGEST_CHOICE_MAX_TOKENS = 480
SUGGEST_REROLL_TEMPERATURE = 1.2
SUGGEST_REROLL_PRESENCE_PENALTY = 0.45

SUGGEST_ANGLES = (
    "Lead with spoken dialogue this time.",
    "Lead with a physical action this time.",
    "Lead with an internal thought this time.",
    "Change the tactic: a different choice than before (ask, leave, work, joke, wait).",
)

_FENCE_OPEN_RE = re.compile(r"^```(?:\w+)?\s*", re.IGNORECASE)
_JSON_KEYS = ("suggestion", "reply", "user_input", "player_action", "text")
_THOUGHT_ATTRIB_RE = re.compile(
    r"(?:,\s*)?(?:'[^']{1,320}'\s*,?\s*)?\b(?:he|she|they|it)\s+thought\b(?:\s*,)?",
    re.IGNORECASE,
)
_INTERNAL_MONOLOGUE_RE = re.compile(
    r"(?:,\s*)?(?:her|his|their)\s+internal\s+monologue\b[^.]*(?:'[^']*')?[^.]*[.]?",
    re.IGNORECASE,
)
_INWARDLY_RE = re.compile(
    r"\b(?:thinking\s+to\s+(?:herself|himself|themselves)|inwardly)\b[^,.]*[.,]?",
    re.IGNORECASE,
)


def _avoid_lines(avoid: Union[str, Sequence[str], None]) -> List[str]:
    if avoid is None or avoid == "":
        return []
    if isinstance(avoid, str):
        parts = [p.strip() for p in avoid.split("\n---\n")]
        return [p for p in parts if p]
    out: List[str] = []
    seen = set()
    for item in avoid:
        text = str(item or "").strip()
        key = text.lower()
        if not text or key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out[:8]


def _pick_angle(n_avoid: int, seed: int) -> str:
    if n_avoid <= 0:
        return SUGGEST_ANGLES[seed % len(SUGGEST_ANGLES)]
    return SUGGEST_ANGLES[(n_avoid - 1) % len(SUGGEST_ANGLES)]


class SuggestReplyError(ValueError):
    """Provider failed or returned nothing usable."""

    def __init__(self, message: str, *, status_code: int = 502):
        super().__init__(message)
        self.status_code = int(status_code or 502)


def _llm_failure_text(content: Any) -> str:
    t = str(content or "").strip()
    if not t:
        return "empty model response"
    if t.startswith("API Error:") or t.startswith("[All providers failed") or t.startswith("[Routing error"):
        return t
    return ""


def _user_visible_llm_error(raw: str) -> str:
    t = " ".join(str(raw or "").split())
    low = t.lower()
    if "resource_exhausted" in low or "quota" in low or "rate limited" in low or "429" in t:
        return (
            "The narrator model hit a rate limit. Wait a minute and try again, "
            "or add another key in Settings."
        )
    if t.startswith("[All providers failed"):
        return t[:420]
    if t.startswith("empty model"):
        return "The model did not return a usable player line."
    return (t[:420] if t else "The model did not return a usable player line.")


def suggest_error_http_status(raw: str) -> int:
    t = str(raw or "")
    low = t.lower()
    if "429" in t or "resource_exhausted" in low or "quota" in low or "rate limited" in low:
        return 429
    if t.startswith("[All providers failed") or t.startswith("[Routing error"):
        return 503
    return 502


def routing_for_suggest() -> dict:
    """Copy narrator routing and append Groq if it is not already on that chain.

    Suggest reuses the narrator task. When Gemini/SambaNova 429, a configured Groq
    key should still be able to fill the composer.
    """
    from engine.model_config import FallbackChain, ModelAssignment, get_routing_config
    from engine.openai_compat_config import FREE_TIER_DEFAULT_MODELS

    live = get_routing_config()
    cfg = dict(live)
    chain = live.get("narrator")
    assignments = list(chain.assignments) if chain else []
    providers = {str(a.provider or "").strip().lower() for a in assignments}
    if "groq" not in providers:
        groq_model = str(FREE_TIER_DEFAULT_MODELS.get("groq") or "openai/gpt-oss-20b")
        for task_name in ("classifier", "intent"):
            other = live.get(task_name)
            if not other:
                continue
            hit = next(
                (a for a in other.assignments if str(a.provider or "").lower() == "groq"),
                None,
            )
            if hit and str(hit.model or "").strip():
                groq_model = str(hit.model).strip()
                break
        assignments.append(
            ModelAssignment(
                "groq",
                groq_model,
                max_tokens=SUGGEST_MAX_TOKENS,
                temperature=knob("suggest.wild"),
            )
        )
    cfg["narrator"] = FallbackChain(assignments)
    return cfg


def is_mechanical_slash(text: str) -> bool:
    t = str(text or "").strip()
    if not t.startswith("/"):
        return False
    first = t.split(None, 1)[0].lower()
    return first != "/ooc"


def _plain_narrator_content(content: Any) -> str:
    t = str(content or "").strip()
    if not t.startswith("{"):
        return t
    try:
        doc = json.loads(t)
    except json.JSONDecodeError:
        return t
    if not isinstance(doc, dict):
        return t
    bits: List[str] = []
    narr = doc.get("narration")
    if isinstance(narr, str) and narr.strip():
        bits.append(narr.strip())
    dialogue = doc.get("dialogue")
    if isinstance(dialogue, list):
        for row in dialogue:
            if not isinstance(row, dict):
                continue
            line = str(row.get("text") or row.get("line") or "").strip()
            if not line:
                continue
            speaker = str(row.get("speaker") or "").strip()
            bits.append(f'{speaker}: "{line}"' if speaker else f'"{line}"')
    return "\n".join(bits) if bits else t


def player_perceivable_narration(text: Any, markers: Any = None) -> str:
    """Drop NPC thought wrappers so the suggester cannot mind-read the narrator."""
    src = speech_tags_as_quotes(_plain_narrator_content(text))
    if not src:
        return ""
    kept: List[str] = []
    for seg in parse_user_input_segments(src, markers=markers):
        if str(seg.get("type") or "") == "thought":
            continue
        bit = str(seg.get("text") or "")
        if bit:
            kept.append(bit)
    out = "".join(kept).strip() if kept else ""
    out = _THOUGHT_ATTRIB_RE.sub("", out)
    out = _INTERNAL_MONOLOGUE_RE.sub("", out)
    out = _INWARDLY_RE.sub("", out)
    if (
        _THOUGHT_ATTRIB_RE.search(src)
        or _INTERNAL_MONOLOGUE_RE.search(src)
        or _INWARDLY_RE.search(src)
    ):
        out = re.sub(r"\s*'[^']{1,320}'", "", out)
    out = re.sub(r"\s+,", ",", out)
    out = re.sub(r",\s*,+", ",", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip(" ,")


def _player_pov_history(history: Any, player_label: str, markers: Any) -> str:
    rows: List[Dict[str, str]] = []
    for index, raw in enumerate(history or []):
        norm = normalize_history_entry(raw, index=index)
        content = str(norm.get("content") or "").strip()
        if str(norm.get("role") or "") == "narrator":
            content = player_perceivable_narration(content, markers)
        if not content:
            continue
        rows.append({"role": norm["role"], "content": content})
    return format_role_tagged_history(
        rows,
        max_entries=SUGGEST_HISTORY_ENTRIES,
        player_label=player_label,
    )


def _player_style_samples(
    history: Any,
    *,
    max_entries: int = SUGGEST_PLAYER_STYLE_ENTRIES,
    max_chars: int = SUGGEST_PLAYER_STYLE_CHARS,
) -> str:
    """Recent player-typed lines only (newest first), for style matching."""
    cap_entries = max(1, int(max_entries or SUGGEST_PLAYER_STYLE_ENTRIES))
    cap_chars = max(200, int(max_chars or SUGGEST_PLAYER_STYLE_CHARS))
    rows: List[str] = []
    seen_lower: set[str] = set()
    for index in range(len(history or []) - 1, -1, -1):
        norm = normalize_history_entry((history or [])[index], index=index)
        if str(norm.get("role") or "") != ROLE_PLAYER:
            continue
        content = str(norm.get("content") or "").strip()
        if not content:
            continue
        key = content.lower()
        if key in seen_lower:
            continue
        seen_lower.add(key)
        rows.append(neutralize_prompt_markup(content))
        if len(rows) >= cap_entries:
            break
    if not rows:
        return ""
    rows.reverse()
    body = "\n---\n".join(rows)
    if len(body) > cap_chars:
        body = body[-cap_chars:].lstrip()
        if body.startswith("---"):
            body = body[3:].lstrip()
    return body.strip()


def snapshot_suggest_context(context: Optional[dict]) -> Dict[str, Any]:
    """Copy only prompt strings. Live dicts stay canonical elsewhere."""
    ctx = context if isinstance(context, dict) else {}
    player = user_character_label_for_prompt(ctx)
    uc = get_active_character(ctx, ctx.get("user_character") or "") or {}
    voice_bits: List[str] = []
    for key in ("speech_style", "personality"):
        bit = str(uc.get(key) or "").strip()
        if bit and bit not in voice_bits:
            voice_bits.append(bit)
    voice = " ".join(voice_bits)
    if len(voice) > SUGGEST_VOICE_CHARS:
        voice = voice[: SUGGEST_VOICE_CHARS - 1].rstrip() + "…"

    present: List[str] = []
    seen = set()
    for row in ctx.get("characters") or []:
        if not isinstance(row, dict):
            continue
        if is_session_player(row, ctx):
            continue
        if row.get("present") is False:
            continue
        name = str(row.get("name") or "").strip()
        key = name.lower()
        if not name or key in seen:
            continue
        seen.add(key)
        present.append(name)

    pending = ctx.get("_pending_turn") if isinstance(ctx.get("_pending_turn"), dict) else {}
    markers = load_prose_markers()
    history = _player_pov_history(ctx.get("history") or [], player, markers)
    if len(history) > SUGGEST_HISTORY_CHARS:
        history = history[-SUGGEST_HISTORY_CHARS:]

    player_style = _player_style_samples(ctx.get("history") or [])

    scene = str(ctx.get("scene") or "").strip()
    sp = ctx.get("session_prefs") if isinstance(ctx.get("session_prefs"), dict) else {}
    atmosphere = str(sp.get("weather") or ctx.get("atmosphere") or ctx.get("weather") or "").strip()
    if not atmosphere and sp.get("temp"):
        atmosphere = str(sp.get("temp") or "").strip()
    time_of_day = str(ctx.get("time_of_day") or "").strip()

    return {
        "player_name": player,
        "voice": voice,
        "present": present,
        "scene": scene,
        "atmosphere": atmosphere,
        "time_of_day": time_of_day,
        "history": history,
        "player_style": player_style,
        "pending_user": str(pending.get("user_input") or "").strip(),
        "pending_narration": player_perceivable_narration(
            pending.get("narration") or "",
            markers,
        ),
        "opening": "",
        "pronouns": pronoun_line(ctx, history, extra=[player, *present]),
        "markers": markers,
    }


def opening_from_turn_log(turn_log: Any) -> str:
    """Text of the bootstrap panel the player can see. Empty when there is none."""
    lines: List[str] = []
    for entry in turn_log or []:
        if not isinstance(entry, dict) or not entry.get("bootstrap"):
            continue
        for panel in entry.get("panels") or []:
            if not isinstance(panel, dict):
                continue
            kind = str(panel.get("type") or "")
            text = str(panel.get("text") or "").strip()
            if not text or kind not in {"system", "narration", "dialogue", "impact"}:
                continue
            if kind == "dialogue":
                speaker = str(panel.get("speaker") or "").strip()
                lines.append(f"{speaker}: {text}" if speaker else text)
            else:
                lines.append(text)
    return "\n\n".join(lines)


_SUGGEST_EXAMPLES = """<examples>
<example>
Someone just asked how long they mean to stay.
"Until it stops raining. Maybe a little longer."
</example>
<example>
They said they would head home, and the latest narration shows the empty street outside.
I head home, drop my bag by the door, and sit on the step until my hands stop shaking.
</example>
<example>
She walks off after naming a night later this week.
"Yeah, I'll be there." I shove my hands in my pockets and start walking home.
</example>
</examples>"""


_SUGGEST_GUIDE = (
    "Write their natural next move or reply in the moment: answer someone who just spoke to them, "
    "or follow through on what they already set in motion."
)


def _marks_line(markers: Any) -> str:
    """How this player marks a line. The narrator's reading rules do not belong here."""
    from engine.user_input_segments import normalize_prose_markers, wrap_pair

    table = normalize_prose_markers(markers)
    pairs = [(wrap_pair(table.get(role) or ""), word) for role, word in
             (("dialogue", "speech"), ("action", "actions"), ("thought", "thoughts"), ("narration", "narration"))]
    marks = [f"{pair[0]}...{pair[1]} around {word}" for pair, word in pairs if pair[0]]
    return f"Marks this player uses: {', '.join(marks) or 'none'}. Everything else stays unmarked."


def build_suggest_system(snapshot: Dict[str, Any], *, choice_count: int = 0) -> str:
    player = str(snapshot.get("player_name") or "the player").strip() or "the player"
    markers = snapshot.get("markers")
    count = max(0, int(choice_count or 0))
    parts = [
        "# Identity",
        f"You draft what {player} types next in the chat composer.",
        "",
        "# Instructions",
        resolve_section("suggest", _SUGGEST_GUIDE),
    ]
    if count:
        parts.append(
            f"Write {count} distinct single-sentence options they might type next, wrapping each option in backticks."
        )
    else:
        parts.append(
            "Write one to four natural sentences matching <voice> and <player_style>, returning only the composer text."
        )
        parts.append(_marks_line(markers))
    examples = resolve_section("suggest_examples", _SUGGEST_EXAMPLES)
    if examples:
        parts.extend(["", "# Examples", examples])
    return "\n".join(parts)


def build_suggest_prompt(
    snapshot: Dict[str, Any],
    draft: str = "",
    avoid: Union[str, Sequence[str], None] = "",
    *,
    seed: int = 0,
    choice_count: int = 0,
    opening: bool = False,
) -> str:
    from engine.prompt_markup import prompt_xml_block

    player = neutralize_prompt_markup(snapshot.get("player_name") or "the player")
    blocks: List[str] = [f"<player>{player}</player>"]
    scene = neutralize_prompt_markup(snapshot.get("scene") or "")
    if scene:
        blocks.append(prompt_xml_block("scene", scene, trailing_newlines=0))
    extras = []
    tod = neutralize_prompt_markup(snapshot.get("time_of_day") or "")
    atmo = neutralize_prompt_markup(snapshot.get("atmosphere") or "")
    if tod:
        extras.append(f"time: {tod}")
    if atmo:
        extras.append(f"atmosphere: {atmo}")
    if extras:
        blocks.append("<setting>" + "; ".join(extras) + "</setting>")
    present = snapshot.get("present") or []
    if present:
        names = ", ".join(neutralize_prompt_markup(n) for n in present[:12])
        blocks.append(f"<present>{names}</present>")
    if snapshot.get("pronouns"):
        blocks.append(f"<people>{neutralize_prompt_markup(snapshot['pronouns'])}</people>")
    voice = neutralize_prompt_markup(snapshot.get("voice") or "")
    if voice:
        blocks.append(prompt_xml_block("voice", voice, trailing_newlines=0))
    player_style = str(snapshot.get("player_style") or "").strip()
    if player_style:
        style_body = (
            "Prior lines this player typed. Match this rhythm and these markers.\n"
            + player_style
        )
        style_block = prompt_xml_block("player_style", style_body, trailing_newlines=0)
        if style_block:
            blocks.append(style_block)
    history = str(snapshot.get("history") or "").strip()
    opening_text = neutralize_prompt_markup(snapshot.get("opening") or "")
    if opening_text and " ".join(opening_text.split())[:80] not in " ".join(history.split()):
        opening_block = prompt_xml_block("opening", opening_text, trailing_newlines=0)
        if opening_block:
            blocks.append(opening_block)
    blocks.append(f"<history>\n{history}\n</history>")
    pending_n = neutralize_prompt_markup(snapshot.get("pending_narration") or "")
    pending_u = neutralize_prompt_markup(snapshot.get("pending_user") or "")
    if pending_n or pending_u:
        bits = []
        if pending_u:
            bits.append(f"<last_player>{pending_u}</last_player>")
        if pending_n:
            bits.append(f"<latest_narration>{pending_n}</latest_narration>")
        blocks.append("<latest>\n" + "\n".join(bits) + "\n</latest>")
    draft_text = str(draft or "").strip()
    avoided = _avoid_lines(avoid)
    if draft_text and any(draft_text == line for line in avoided):
        draft_text = ""
    count = max(0, int(choice_count or 0))
    if avoided:
        angle = _pick_angle(len(avoided), int(seed or 0))
        blocks.append(f"<angle>{angle}</angle>")
        listed = "\n---\n".join(neutralize_prompt_markup(line) for line in avoided)
        blocks.append(
            "<avoid>\n"
            f"{listed}\n"
            "</avoid>\n"
            "A new line, different from every line in <avoid>."
        )
    if count:
        blocks.append(
            f"Write {count} different next lines. "
            "Each is one sentence they would type. Wrap every line in backticks."
        )
    elif draft_text and not is_mechanical_slash(draft_text):
        # Real composer text only. Stage directions / sim coaching must not use <draft>.
        blocks.append(
            "<draft>\n"
            f"{neutralize_prompt_markup(draft_text)}\n"
            "</draft>\n"
            "Complete <draft> as their next line. Keep their intent."
        )
    elif opening:
        blocks.append(
            "First line in this scene. One small thing they would do here."
        )
    else:
        blocks.append("The next line is the next thing they do.")
    return "\n".join(blocks)


_PLAYER_XML_BLOCK_RE = re.compile(
    r"<player_(thought|dialogue|prose|narration|action)>([\s\S]*?)</player_\1>",
    re.IGNORECASE,
)
_PLAYER_XML_LOOSE_RE = re.compile(r"</?player_[a-z_]+>", re.IGNORECASE)
_XML_ROLE = {
    "thought": "thought",
    "dialogue": "dialogue",
    "prose": "action",
    "action": "action",
    "narration": None,
}


def _unwrap_player_xml(text: str, markers: Any = None) -> str:
    """Turn leaked <player_thought> markup into composer wrappers."""
    from engine.user_input_segments import DEFAULT_PROSE_MARKERS, normalize_prose_markers, wrap_pair

    table = normalize_prose_markers(markers) if markers is not None else DEFAULT_PROSE_MARKERS

    def _repl(match: re.Match[str]) -> str:
        role = _XML_ROLE.get(str(match.group(1) or "").lower())
        inner = str(match.group(2) or "").strip()
        if not inner:
            return ""
        if not role:
            return inner
        open_s, close_s = wrap_pair(table.get(role) or "")
        if not open_s:
            return inner
        return f"{open_s}{inner}{close_s}"

    out = _PLAYER_XML_BLOCK_RE.sub(_repl, str(text or ""))
    return _PLAYER_XML_LOOSE_RE.sub("", out)


def sanitize_suggested_reply(raw: Any, player_name: str = "", markers: Any = None) -> str:
    """Strip fences, JSON wrappers, name prefixes, and mechanical slash commands."""
    text = str(raw or "").strip()
    if not text:
        return ""
    if text.startswith("```"):
        text = _FENCE_OPEN_RE.sub("", text, count=1).strip()
        if text.endswith("```"):
            text = text[: -3].strip()
    text = _maybe_unwrap_json(text)
    text = _unwrap_player_xml(text, markers)
    text = user_body_for_play(text, player_name, markers=markers)
    text = text.strip()
    if len(text) > SUGGEST_MAX_CHARS:
        text = text[:SUGGEST_MAX_CHARS].rstrip()
    if not text or is_mechanical_slash(text):
        return ""
    lowered = text.lower()
    if lowered.startswith("[all providers failed") or lowered.startswith("[routing error"):
        return ""
    return text


def _maybe_unwrap_json(text: str) -> str:
    t = text.strip()
    if not t.startswith("{"):
        return text
    try:
        doc = json.loads(t)
    except json.JSONDecodeError:
        return text
    if not isinstance(doc, dict):
        return text
    for key in _JSON_KEYS:
        val = doc.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    # Narrator-shaped payload is the wrong role — drop it rather than paste GM prose.
    if "narration" in doc or "dialogue" in doc:
        return ""
    return text


async def generate_suggested_reply(
    snapshot: Dict[str, Any],
    draft: str = "",
    avoid: Union[str, Sequence[str], None] = "",
) -> str:
    from engine.llm_router import ask

    avoided = _avoid_lines(avoid)
    seed = secrets.randbelow(2_147_483_646) + 1
    temperature = knob("suggest.wild") if not avoided else max(knob("suggest.wild"), SUGGEST_REROLL_TEMPERATURE)
    system = build_suggest_system(snapshot)
    prompt = build_suggest_prompt(snapshot, draft, avoid=avoided, seed=seed)
    ask_kw: Dict[str, Any] = {
        "temperature": temperature,
        "max_tokens": SUGGEST_MAX_TOKENS,
        "seed": seed,
    }
    if avoided:
        ask_kw["presence_penalty"] = SUGGEST_REROLL_PRESENCE_PENALTY
    content, _, _, _status = await ask(
        SUGGEST_TASK,
        prompt,
        system=system,
        routing_config=routing_for_suggest(),
        **ask_kw,
    )
    failed = _llm_failure_text(content)
    if failed:
        raise SuggestReplyError(
            _user_visible_llm_error(failed),
            status_code=suggest_error_http_status(failed),
        )
    cleaned = sanitize_suggested_reply(
        content,
        str(snapshot.get("player_name") or ""),
        markers=snapshot.get("markers"),
    )
    if not cleaned:
        raise SuggestReplyError(
            "The model did not return a usable player line.",
            status_code=502,
        )
    return cleaned


_CHOICE_TAG_RE = re.compile(
    r"<(?:suggestion|option|choice)_\d+>([\s\S]*?)</(?:suggestion|option|choice)_\d+>",
    re.IGNORECASE,
)
_CHOICE_BACKTICK_RE = re.compile(r"`([^`\n]+)`")
_CHOICE_QUOTE_RE = re.compile(r'^"([^"]+)"$', re.MULTILINE)
_CHOICE_NUM_RE = re.compile(r"^\d+[.)]\s+(.+)$", re.MULTILINE)
_CHOICE_BULLET_RE = re.compile(r"^[-*]\s+(.+)$", re.MULTILINE)


def parse_story_choices(
    raw: Any,
    *,
    limit: int = SUGGEST_CHOICE_MAX,
    player_name: str = "",
    markers: Any = None,
) -> List[str]:
    """Pull player lines from tags, backticks, quotes, numbers, or bullets."""
    text = str(raw or "")
    if not text.strip():
        return []
    cap = max(1, min(SUGGEST_CHOICE_MAX, int(limit or SUGGEST_CHOICE_MAX)))
    candidates: List[str] = []
    for pattern in (
        _CHOICE_TAG_RE,
        _CHOICE_BACKTICK_RE,
        _CHOICE_QUOTE_RE,
        _CHOICE_NUM_RE,
        _CHOICE_BULLET_RE,
    ):
        found = [m.group(1).strip() for m in pattern.finditer(text) if m.group(1).strip()]
        if found:
            candidates = found
            break
    if not candidates:
        one = sanitize_suggested_reply(text, player_name, markers=markers)
        candidates = [one] if one else []
    out: List[str] = []
    seen: set[str] = set()
    for item in candidates:
        cleaned = sanitize_suggested_reply(item, player_name, markers=markers)
        key = cleaned.lower()
        if not cleaned or key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
        if len(out) >= cap:
            break
    return out


async def generate_story_choices(
    snapshot: Dict[str, Any],
    avoid: Union[str, Sequence[str], None] = "",
) -> List[str]:
    """Quiet narrator call. Returns player lines and writes nothing."""
    from engine.llm_router import ask

    avoided = _avoid_lines(avoid)
    seed = secrets.randbelow(2_147_483_646) + 1
    temperature = knob("suggest.wild") if not avoided else max(knob("suggest.wild"), SUGGEST_REROLL_TEMPERATURE)
    system = build_suggest_system(snapshot, choice_count=knob("suggest.count"))
    prompt = build_suggest_prompt(
        snapshot,
        "",
        avoid=avoided,
        seed=seed,
        choice_count=knob("suggest.count"),
    )
    ask_kw: Dict[str, Any] = {
        "temperature": temperature,
        "max_tokens": SUGGEST_CHOICE_MAX_TOKENS,
        "seed": seed,
    }
    if avoided:
        ask_kw["presence_penalty"] = SUGGEST_REROLL_PRESENCE_PENALTY
    content, _, _, _status = await ask(
        SUGGEST_TASK,
        prompt,
        system=system,
        routing_config=routing_for_suggest(),
        **ask_kw,
    )
    failed = _llm_failure_text(content)
    if failed:
        raise SuggestReplyError(
            _user_visible_llm_error(failed),
            status_code=suggest_error_http_status(failed),
        )
    return parse_story_choices(
        content,
        player_name=str(snapshot.get("player_name") or ""),
        markers=snapshot.get("markers"),
    )
