"""Session narration pacing: prose length and cast/dialogue density (prompt + schema)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

PROSE_TIERS = frozenset({"minimal", "brief", "normal", "rich", "vivid"})
CAST_TIERS = frozenset({"minimal", "focused", "social", "ensemble"})

NARRATION_TEMP_DEFAULT = 0.75
NARRATION_TEMP_CEILING = 0.85
# A regen may sit a little above a normal turn so a new seed is not the
# only difference. The band stays under 1.0, where prose and the ledger fray.
NARRATION_REGEN_TEMP_CEILING = 0.9
# Added once per regen index before that ceiling. Index 0 is unraised.
REGEN_TEMP_STEP = 0.04


def clamp_narration_temperature(
    raw: Any,
    *,
    default: float = NARRATION_TEMP_DEFAULT,
    ceiling: float = NARRATION_TEMP_CEILING,
) -> float:
    """Keep narrator sampling in a stable band (avoids >1.0 JSON/schema blowups)."""
    try:
        t = float(raw)
    except (TypeError, ValueError):
        return float(default)
    if t <= 0:
        return float(default)
    return min(float(ceiling), max(0.05, t))


def clamp_regen_narration_temperature(raw: Any, *, default: float = 0.95) -> float:
    """Regen temperature band. Wider than a normal turn so swipes are not one sample."""
    return clamp_narration_temperature(
        raw,
        default=default,
        ceiling=NARRATION_REGEN_TEMP_CEILING,
    )


def raised_regen_narration_temperature(
    raw: Any,
    regen_index: int,
    *,
    default: float = NARRATION_TEMP_DEFAULT,
) -> float:
    """Narration temperature for this regen index.

    Index 0 keeps the normal clamp. Each later index adds ``REGEN_TEMP_STEP``
    and then the regen ceiling, so a swipe is a little warmer and still
    inside the regen band.
    """
    idx = max(0, int(regen_index or 0))
    try:
        base = float(raw)
    except (TypeError, ValueError):
        base = float(default)
    if base <= 0:
        base = float(default)
    if idx <= 0:
        return clamp_narration_temperature(base)
    return clamp_regen_narration_temperature(base + REGEN_TEMP_STEP * idx)


_PROSE_MIN_CHARS: Dict[str, int] = {
    "minimal": 80,
    "brief": 120,
    "normal": 200,
    "rich": 320,
    "vivid": 450,
}

_PROSE_MAX_CHARS: Dict[str, int] = {
    "minimal": 400,
    "brief": 650,
    "normal": 1200,
    "rich": 2000,
    "vivid": 2800,
}

# Completion budgets for the narrator. High enough that a long beat still
# finishes, plus ``LEDGER_TOKEN_RESERVE`` so a <ledger> tail is not the first
# thing a cap cuts. Look prose tier selects the row.
_PROSE_MAX_COMPLETION_TOKENS: Dict[str, int] = {
    "minimal": 1536,
    "brief": 2048,
    "normal": 2560,
    "rich": 3072,
    "vivid": 4096,
}
LEDGER_TOKEN_RESERVE = 256

_CAST_DIALOGUE_MAX_ITEMS: Dict[str, int] = {
    "minimal": 2,
    "focused": 4,
    "social": 6,
    "ensemble": 8,
}

_LENGTH_HINTS: Dict[str, str] = {
    "minimal": "Narration length: minimal (about 1-3 sentences).",
    "brief": "Narration length: brief (about 2-4 sentences).",
    "normal": "Narration length: standard (about 3-6 sentences).",
    "rich": "Narration length: rich (about 6-10 sentences).",
    "vivid": "Narration length: vivid (a full scene beat).",
}

_RESPONSE_LENGTH_BY_PROSE: Dict[str, str] = {
    "minimal": "short",
    "brief": "short",
    "normal": "medium",
    "rich": "long",
    "vivid": "long",
}

_CAST_ACT_FOCUS: Dict[str, str] = {
    "minimal": (
        "Narrator-led prose with at most one NPC speaking unless another is directly addressed."
    ),
    "focused": (
        "Focus on 1-2 characters engaged by <user_action>, leaving uninvolved cast quiet."
    ),
    "social": (
        "Let 2-3 engaged characters carry the exchange, leaving uninvolved cast quiet."
    ),
    "ensemble": (
        "Up to four engaged speakers may trade remarks naturally while uninvolved cast stay quiet."
    ),
}

_CAST_VARIETY_SUFFIX: Dict[str, str] = {
    "minimal": "Keep speech brief and grounded.",
    "focused": "Let replies vary naturally in length rather than giving everyone equal airtime.",
    "social": "Let the back-and-forth stay crisp and asymmetric rather than turning into speeches.",
    "ensemble": "Keep cross-talk brisk and capped at four speakers this turn.",
}


def _session_prefs(context: Optional[dict]) -> dict:
    ctx = context or {}
    sp = ctx.get("session_prefs")
    return sp if isinstance(sp, dict) else {}


def resolve_prose_tier(context: Optional[dict] = None) -> str:
    """Canonical prose tier from session_prefs or legacy response_length."""
    sp = _session_prefs(context)
    pref = str(sp.get("narration_verbosity") or "").strip().lower()
    if pref in PROSE_TIERS:
        return pref
    ctx = context or {}
    rl = str(ctx.get("response_length") or "medium").strip().lower()
    mapped = {"short": "brief", "medium": "normal", "long": "vivid"}.get(rl)
    if mapped in PROSE_TIERS:
        return mapped
    if pref in {"brief", "normal", "vivid"}:
        return pref
    return "normal"


def resolve_cast_tier(context: Optional[dict] = None) -> str:
    sp = _session_prefs(context)
    cast = str(sp.get("narration_cast") or "").strip().lower()
    if cast in CAST_TIERS:
        return cast
    return "focused"


def response_length_for_prose_tier(tier: str) -> str:
    return _RESPONSE_LENGTH_BY_PROSE.get(tier, "medium")


def narration_length_hint(context: Optional[dict] = None) -> str:
    tier = resolve_prose_tier(context)
    return _LENGTH_HINTS.get(tier, _LENGTH_HINTS["normal"])


def narration_min_chars(context: Optional[dict] = None) -> int:
    ctx = context if isinstance(context, dict) else {}
    if (
        str(ctx.get("_dpr_mode") or "").strip().lower() == "social"
        and not ctx.get("combat_active")
    ):
        return 120
    tier = resolve_prose_tier(context)
    return int(_PROSE_MIN_CHARS.get(tier, 200))


def narration_max_chars(context: Optional[dict] = None) -> int:
    tier = resolve_prose_tier(context)
    return int(_PROSE_MAX_CHARS.get(tier, 1200))


def narration_runaway_chars(context: Optional[dict] = None) -> int:
    """Where a reply that will not stop is cut.

    Models overshoot the length they are asked for. The length is a request, so an
    ordinary long reply keeps its ending; only a runaway one is trimmed.
    """
    return 3 * narration_max_chars(context)


def _beat_needs_rich_floor(context: Optional[dict]) -> bool:
    """Combat and dramatic beats keep at least the rich completion budget."""
    ctx = context if isinstance(context, dict) else {}
    if ctx.get("combat_active"):
        return True
    if str(ctx.get("_dpr_mode") or "").strip().lower() == "combat":
        return True
    systems = ctx.get("systems") if isinstance(ctx.get("systems"), dict) else {}
    if systems.get("techniques") is False and systems.get("inventory") is False:
        return True
    return False


def narration_max_completion_tokens(context: Optional[dict] = None) -> int:
    """Prose-tier completion cap, plus a reserve for the ledger tail."""
    tier = resolve_prose_tier(context)
    base = int(_PROSE_MAX_COMPLETION_TOKENS.get(tier, _PROSE_MAX_COMPLETION_TOKENS["normal"]))
    if _beat_needs_rich_floor(context):
        base = max(base, int(_PROSE_MAX_COMPLETION_TOKENS["rich"]))
    return base + LEDGER_TOKEN_RESERVE


def narration_max_dialogue_rows(context: Optional[dict] = None) -> int:
    cast = resolve_cast_tier(context)
    return int(_CAST_DIALOGUE_MAX_ITEMS.get(cast, 4))


_TAG_TOKEN_RE = re.compile(r"<\s*(/?)\s*([^<>]*?)\s*>")
_ENGINE_TAG_NAMES = frozenset({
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
_SENTENCE_CUT_RE = re.compile(r"""[.!?](?:["'”’])?(?=\s|</|$)""")


def _open_tags_before(text: str, end: int) -> List[str]:
    stack: List[str] = []
    for match in _TAG_TOKEN_RE.finditer(text, 0, max(0, end)):
        closing = bool(match.group(1))
        name = str(match.group(2) or "").strip()
        if name.endswith("/"):
            continue
        if closing:
            if not name:
                if stack:
                    stack.pop()
                continue
            for index in range(len(stack) - 1, -1, -1):
                if stack[index].casefold() == name.casefold():
                    del stack[index:]
                    break
            continue
        if name:
            stack.append(name)
    return stack


def _closers_for_open_tags(stack: List[str]) -> str:
    parts: List[str] = []
    for name in reversed(stack):
        if name.casefold() in _ENGINE_TAG_NAMES:
            parts.append(f"</{name}>")
        else:
            parts.append("</>")
    return "".join(parts)


def _plain_truncate_prose(text: str, cap: int) -> str:
    chunk = text[:cap]
    cut = max(
        chunk.rfind(". "),
        chunk.rfind("! "),
        chunk.rfind("? "),
        chunk.rfind('."'),
        chunk.rfind('!"'),
        chunk.rfind('?"'),
    )
    if cut >= max(40, int(cap * 0.35)):
        out = chunk[: cut + 1].strip()
    else:
        out = chunk.rstrip()
        if len(out) >= cap:
            out = out[: max(0, cap - 1)].rstrip()
        out = f"{out}…"
    return out if len(out) <= cap else out[:cap]


def _tagged_prefix(text: str, end: int, cap: int) -> str:
    prefix = text[:end].rstrip()
    if not prefix:
        return ""
    closed = prefix + _closers_for_open_tags(_open_tags_before(text, end))
    if len(closed) <= cap:
        return closed
    return ""


def truncate_prose_to_max_chars(prose: str, max_len: int) -> str:
    """Trim display prose at a sentence boundary when over the tier cap.

    Tagged speaker lines stay closed. A cut inside a line keeps the last
    complete sentence and writes the missing close, so the stored beat does
    not leave a raw tag in narration.
    """
    text = str(prose or "").strip()
    cap = int(max_len)
    if cap <= 0 or len(text) <= cap:
        return text
    if "<" not in text:
        return _plain_truncate_prose(text, cap)

    floor = max(40, int(cap * 0.35))
    best = ""
    for match in _SENTENCE_CUT_RE.finditer(text):
        end = match.end()
        if end > cap:
            break
        if end < floor:
            continue
        candidate = _tagged_prefix(text, end, cap)
        if candidate:
            best = candidate
    if best:
        return best

    open_at = -1
    for match in _TAG_TOKEN_RE.finditer(text):
        if match.start() >= cap:
            break
        if not match.group(1) and str(match.group(2) or "").strip():
            open_at = match.start()
    if open_at >= floor:
        candidate = _tagged_prefix(text, open_at, cap)
        if candidate:
            return candidate.rstrip()

    fallback = _plain_truncate_prose(text, cap)
    closed = fallback + _closers_for_open_tags(_open_tags_before(fallback, len(fallback)))
    if len(closed) <= cap:
        return closed
    shrunk = fallback
    while shrunk and len(shrunk) + len(_closers_for_open_tags(_open_tags_before(shrunk, len(shrunk)))) > cap:
        shrunk = shrunk[:-1].rstrip()
    if not shrunk:
        return fallback[:cap]
    return shrunk + _closers_for_open_tags(_open_tags_before(shrunk, len(shrunk)))


def narration_cast_directives(context: Optional[dict] = None) -> Tuple[str, str]:
    """Return (social_act_speak_focus_line, prose_variety_cast_fragment)."""
    cast = resolve_cast_tier(context)
    act = _CAST_ACT_FOCUS.get(cast, _CAST_ACT_FOCUS["focused"])
    variety = _CAST_VARIETY_SUFFIX.get(cast, _CAST_VARIETY_SUFFIX["focused"])
    return act, variety


def compact_cast_line(context: Optional[dict] = None) -> str:
    """Who may speak on a compact social turn.

    The social protocol already says turns are uneven. Restating that here
    only adds instructions around the beat.
    """
    act, _variety = narration_cast_directives(context)
    return f"Cast: {act}"


def prose_variety_cast_rule(context: Optional[dict] = None) -> str:
    """Fragment appended inside prose_variety_rule (1c) for non-combat social."""
    _, variety = narration_cast_directives(context)
    return variety


# Kept for callers that still import the old name. 0 means no completion cap.
NARRATOR_MAX_TOKENS_DEFAULT = 0


def resolve_narrator_max_tokens(
    context: Optional[dict] = None,
    *,
    assignment_max: Optional[int] = None,
) -> int:
    """Narrator completion cap. ``0`` means do not send one.

    A positive ``token_economy.narration_max_tokens`` wins, and an explicit 0
    stays unlimited. Otherwise a positive routing assignment cap is used.
    When both are unset, the prose tier supplies the cap (combat and dramatic
    beats use at least the rich tier) plus ledger headroom.
    """
    ctx = context if isinstance(context, dict) else {}
    te = ctx.get("token_economy") if isinstance(ctx.get("token_economy"), dict) else {}
    if "narration_max_tokens" in te and te.get("narration_max_tokens") is not None:
        try:
            cap = int(te.get("narration_max_tokens"))
        except (TypeError, ValueError):
            cap = 0
        return cap if cap > 0 else 0
    routed = 0
    if assignment_max is not None:
        try:
            routed = int(assignment_max)
        except (TypeError, ValueError):
            routed = 0
    if routed > 0:
        return routed
    return narration_max_completion_tokens(ctx)

