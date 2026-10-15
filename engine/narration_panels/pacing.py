"""Session narration pacing: prose length and cast/dialogue density (prompt + schema)."""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

PROSE_TIERS = frozenset({"minimal", "brief", "normal", "rich", "vivid"})
CAST_TIERS = frozenset({"minimal", "focused", "social", "ensemble"})

NARRATION_TEMP_DEFAULT = 0.75
NARRATION_TEMP_CEILING = 0.85


def clamp_narration_temperature(raw: Any, *, default: float = NARRATION_TEMP_DEFAULT) -> float:
    """Keep narrator sampling in a stable band (avoids >1.0 JSON/schema blowups)."""
    try:
        t = float(raw)
    except (TypeError, ValueError):
        return float(default)
    if t <= 0:
        return float(default)
    return min(NARRATION_TEMP_CEILING, max(0.05, t))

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

_PROSE_MAX_COMPLETION_TOKENS: Dict[str, int] = {
    "minimal": 384,
    "brief": 512,
    "normal": 1024,
    "rich": 1536,
    "vivid": 2048,
}

_CAST_DIALOGUE_MAX_ITEMS: Dict[str, int] = {
    "minimal": 2,
    "focused": 4,
    "social": 6,
    "ensemble": 8,
}

_LENGTH_HINTS: Dict[str, str] = {
    "minimal": (
        "Narration length: minimal. 1-3 clear, functional sentences focused on direct "
        "physical action and setting."
    ),
    "brief": (
        "Narration length: brief. 2-4 sentences with balanced syntactic connections. "
        "Resolve the immediate beat without dragging."
    ),
    "normal": (
        "Narration length: standard. 3-6 sentences with varied sentence structures; "
        "develop the physical beat and character posture fully before concluding."
    ),
    "rich": (
        "Narration length: rich. 6-10 sentences; provide concrete environmental detail, "
        "mechanical cause-and-effect, and sustained physical staging."
    ),
    "vivid": (
        "Narration length: vivid. A fully developed scene beat with sensory density, "
        "varied rhythm, and precise physical consequences; conclude cleanly once the action lands."
    ),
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
        "Narrator-led prose; at most one NPC voice unless directly addressed. "
        "Keep speech mundane and direct."
    ),
    "focused": (
        "Focus on 1-2 characters engaged by <user_action>. Let characters respond naturally: "
        "awkward hesitations, interrupted thoughts, or practical clarifications rather than "
        "packaged one-liners. Idle roster NPCs stay unmentioned."
    ),
    "social": (
        "2-3 characters speak when the scene invites exchange. Avoid uniform line lengths: "
        "allow one character to ramble defensively while another gives a flat, short deflection. "
        "Do not turn the scene into a rapid-fire comedy routine."
    ),
    "ensemble": (
        "Up to four named speakers may contribute when the scene warrants it. Allow natural "
        "cross-talk; avoid formal turn-taking where every character takes an equal paragraph. "
        "Idle roster NPCs remain unmentioned."
    ),
}

_CAST_VARIETY_SUFFIX: Dict[str, str] = {
    "minimal": (
        "Active speakers: at most one NPC line unless interrupted; keep dialogue to one short sentence each."
    ),
    "focused": (
        "Active speakers: at most two sentences each unless interrupted."
    ),
    "social": (
        "Active speakers: at most three sentences each unless interrupted."
    ),
    "ensemble": (
        "Active speakers: short lines only — no monologues; cap at four named speakers this turn."
    ),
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


def narration_max_completion_tokens(context: Optional[dict] = None) -> int:
    tier = resolve_prose_tier(context)
    return int(_PROSE_MAX_COMPLETION_TOKENS.get(tier, 1024))


def narration_max_dialogue_rows(context: Optional[dict] = None) -> int:
    cast = resolve_cast_tier(context)
    return int(_CAST_DIALOGUE_MAX_ITEMS.get(cast, 4))


def truncate_prose_to_max_chars(prose: str, max_len: int) -> str:
    """Trim display prose at a sentence boundary when over the tier cap."""
    text = str(prose or "").strip()
    cap = int(max_len)
    if cap <= 0 or len(text) <= cap:
        return text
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


def narration_cast_directives(context: Optional[dict] = None) -> Tuple[str, str]:
    """Return (social_act_speak_focus_line, prose_variety_cast_fragment)."""
    cast = resolve_cast_tier(context)
    act = _CAST_ACT_FOCUS.get(cast, _CAST_ACT_FOCUS["focused"])
    variety = _CAST_VARIETY_SUFFIX.get(cast, _CAST_VARIETY_SUFFIX["focused"])
    return act, variety


def compact_cast_line(context: Optional[dict] = None) -> str:
    """One-line cast hint for compact social turn frames."""
    act, variety = narration_cast_directives(context)
    return f"Cast: {act} {variety}"


def prose_variety_cast_rule(context: Optional[dict] = None) -> str:
    """Fragment appended inside prose_variety_rule (1c) for non-combat social."""
    _, variety = narration_cast_directives(context)
    return variety


# Default narrator completion when nothing is configured (tier caps apply on top).
NARRATOR_MAX_TOKENS_DEFAULT = 2048


def resolve_narrator_max_tokens(
    context: Optional[dict] = None,
    *,
    assignment_max: Optional[int] = None,
) -> int:
    """Narrator output token budget.

    Priority: explicit ``token_economy.narration_max_tokens`` (world/session overlay),
    then ``min(routing assignment max_tokens, prose-tier cap)``, then tier-capped default.
    Value ``0`` in token_economy means unlimited → use ``NARRATOR_MAX_TOKENS_DEFAULT`` (tier-capped).
    """
    tier_cap = narration_max_completion_tokens(context)
    ctx = context if isinstance(context, dict) else {}
    te = ctx.get("token_economy") if isinstance(ctx.get("token_economy"), dict) else {}
    if "narration_max_tokens" in te and te.get("narration_max_tokens") is not None:
        try:
            cap = int(te.get("narration_max_tokens"))
        except (TypeError, ValueError):
            cap = 0
        if cap > 0:
            return min(cap, tier_cap) if tier_cap > 0 else cap
        return min(NARRATOR_MAX_TOKENS_DEFAULT, tier_cap)
    routed = 0
    if assignment_max is not None:
        try:
            routed = int(assignment_max)
        except (TypeError, ValueError):
            routed = 0
    if routed > 0:
        return min(routed, tier_cap)
    return min(NARRATOR_MAX_TOKENS_DEFAULT, tier_cap)


def resolve_narrator_output_mode(context: Optional[dict] = None) -> str:
    """Narrator turn contract: marker-spliced JSON unless the session opted out of structured output."""
    ctx = context if isinstance(context, dict) else {}
    if ctx.get("narration_structured_output") is False:
        return "prose"
    return "structured_json"


def resolve_narration_output_mode(
    context: Optional[dict] = None,
    *,
    provider: str = "",
    model: str = "",
) -> str:
    """structured_json | prose_markers | prose — provider capability hint (not the narrator turn default)."""
    ctx = context if isinstance(context, dict) else {}
    forced = ctx.get("narration_structured_output")
    if forced is False:
        return "prose"
    if forced is True:
        return "structured_json"
    from engine.llm_router.capabilities import StructuredOutputTier, resolve_tier

    tier = resolve_tier(str(provider or ""), str(model or ""))
    if tier in (StructuredOutputTier.JSON_SCHEMA_STRICT, StructuredOutputTier.FORCED_TOOL_CALL):
        return "structured_json"
    if tier == StructuredOutputTier.JSON_OBJECT:
        return "prose_markers"
    return "prose"


def narration_uses_json_schema(context: Optional[dict] = None) -> bool:
    from engine.narration_panels.schemas import structured_narration_enabled

    mode = str((context or {}).get("_narration_output_mode") or "").strip()
    if not mode:
        return structured_narration_enabled(context)
    return mode == "structured_json"
