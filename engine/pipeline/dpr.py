import re
from typing import Any, Dict, List, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from engine.pipeline.turn import TurnContextState

FAST_PATH_MAX_WORDS = 12
_ACTION_VERBS = frozenset({
    "take", "grab", "pick", "drop", "attack", "hit", "use", "cast",
    "open", "close", "give", "buy", "sell", "run", "go", "move",
    "shoot", "throw", "push", "pull", "enter", "leave", "kill",
    "steal", "search", "examine", "break", "drink", "eat", "wear",
})


def _is_fast_path_eligible(message: str) -> tuple[bool, str]:
    stripped = (message or "").strip()
    words = stripped.lower().split()

    if len(words) > FAST_PATH_MAX_WORDS:
        return False, "message_too_long"

    if any(w in _ACTION_VERBS for w in words):
        return False, "contains_action_verb"

    if stripped.startswith("*") or stripped.startswith("["):
        return False, "roleplay_action_marker"

    return True, "fast_path_eligible"


# Conservative cues that durable analyst state may have moved. Misses are OK
# (we still run). False hits used to cost a full deferred extract+validate plus
# blocking the next send, so collocations like "took a bite" stay out.
_MATERIAL_STATE_RE = re.compile(
    r"(?ix)"
    r"(?:"
    r"\b(?:"
    r"left|leaves|leaving|arrived|arrives|arrive|entered|enters|enter|exited|exits|"
    r"walked\s+away|walk(?:s|ed|ing)?\s+into|drove\s+off|hopped\s+in|got\s+in|got\s+out|"
    r"head(?:s|ed|ing)?\s+(?:into|to|for|out)|go(?:es)?\s+into|went\s+into|step(?:s|ped)?\s+into|"
    r"trek(?:s|ed|ing)?\s+(?:to|for|toward|towards)|leave(?:s|ing)?\s+for|left\s+for|"
    r"handed|picked\s+up|pocket(?:s|ed|ing)?|packed|unpacked|grabbed|"
    r"afraid|"
    r"took\s+(?:out|the|his|her|their|my)|"
    r"taken\s+(?:the|his|her|their|my|from)|"
    r"(?:give|gave)\s+(?:him|her|them|you|me|(?-i:[A-Z][\w'’-]+))\s+(?:the|his|her|their|my|a|an)\s+(?!look\b|glance\b)|"
    r"drew|sheathed|holstered|equipped|unequipped|"
    r"punch(?:es|ed)?|kick(?:s|ed)?|stab(?:s|bed)?|shoot(?:s)?|shot|slash(?:es|ed)?|"
    r"bled|bleeding|wounded|collapsed|dodged|blocked|"
    r"threatened|confessed|betrayed|"
    r"trust(?:s|ed|ing)?|fear(?:s|ed|ing)?|owe(?:s|d)?|"
    r"we(?:'re| are)\s+going|let'?s\s+go|i(?:'m| am)\s+leaving|"
    # Elapsed time passage only — invitations ("next week?") are not material.
    r"spend(?:s|ing)?\s+the\s+(?:rest\s+of\s+the\s+)?(?:day|night|morning|afternoon|evening|week|weekend|month)|"
    r"(?:a|one|two|three|four|five|six|seven|\d+)\s+(?:hours?|days?|nights?|weeks?)\s+(?:later|pass(?:ed|es|ing)?|go\s+by|went\s+by)|"
    r"(?:hours?|days?|nights?|weeks?)\s+(?:later|pass(?:ed|es|ing)?|go\s+by|went\s+by)|"
    r"until\s+it(?:'s|\s+is)\s+finally|"
    r"by\s+the\s+time\s+(?:saturday|sunday|monday|tuesday|wednesday|thursday|friday)|"
    r"(?:the\s+)?next\s+(?:morning|evening|night|dawn|day)|"
    r"time\s+(?:skip|skips|skipped|passes|passed|advances|advanced)|"
    r"skip(?:s|ped|ping)?\s+(?:ahead|forward|to)|"
    r"fast[- ]forward|"
    r"wake(?:s|d)?\s+up|slept|sleep(?:s|ing)?\s+(?:in|through|until)|"
    r"the\s+week\s+(?:passes|passed|goes\s+by|drags|melts|blurs)"
    r")\b"
    r"|hand(?:s|ing)?\s+(?:him|her|them|me|you|(?-i:[A-Z][\w'’-]+))"
    r"|/(?:damage|heal|spawn|pass)\b"
    r")"
)


_BARE_DEPARTURE_RE = re.compile(
    r"(?i)^(left|leaves|leaving|arrive|arrives|arrived|enter|enters|entered|entering|exit|exits|exited)$"
)
_NEGATED_BEFORE_RE = re.compile(
    r"(?i)\b(?:never|not|n't|barely|hardly|quite|without)\s+(?:\w+\s+){0,3}$"
)


def _material_state_hit(text: str) -> bool:
    """True when a material cue is a real change, not 'never quite leaves'."""
    blob = str(text or "")
    for match in _MATERIAL_STATE_RE.finditer(blob):
        token = match.group(0).strip()
        if _BARE_DEPARTURE_RE.match(token):
            before = blob[max(0, match.start() - 48): match.start()]
            if _NEGATED_BEFORE_RE.search(before):
                continue
        return True
    return False


def _turn_has_material_state_signal(
    *,
    user_input: str = "",
    narration: str = "",
    context: Optional[Dict[str, Any]] = None,
    diagnostics: Optional[Dict[str, Any]] = None,
) -> tuple[bool, str]:
    """Heuristic: should the analyst run because durable state may have changed?"""
    ctx = context or {}
    diag = diagnostics or {}
    dpr = diag.get("dpr") if isinstance(diag.get("dpr"), dict) else {}
    if str(dpr.get("mode") or "").lower() == "combat" or bool(ctx.get("combat_active")):
        return True, "combat_mode"
    if bool(dpr.get("is_combat_move")):
        return True, "combat_input"
    if ctx.get("_turn_allowed_spawns"):
        return True, "allowed_spawns"
    intent = str(diag.get("npc_decisions") or "").strip()
    if intent and re.search(r"\b(?:DO|BEAT|AT)\b", intent):
        return True, "resolved_npc_actions"
    user = str(user_input or "")
    narr = str(narration or "")
    blob = f"{user}\n{narr}"
    material_user = bool(_MATERIAL_STATE_RE.search(user))
    material_narr = bool(_MATERIAL_STATE_RE.search(narr))
    place_user = False
    place_narr = False
    try:
        from engine.location import turn_establishes_place

        place_user = bool(turn_establishes_place(user, ctx))
        place_narr = bool(turn_establishes_place(narr, ctx))
    except Exception:
        pass

    def _player_only_cue_without_narration_grounding() -> bool:
        from engine.narration_quality import narration_ok_for_analyst

        if material_narr or place_narr:
            return False
        if not material_user and not place_user:
            return False
        ok, _ = narration_ok_for_analyst(ctx, final_output=narr)
        return not ok

    if _material_state_hit(blob):
        if _player_only_cue_without_narration_grounding():
            return False, "material_cue_uncorroborated"
        return True, "material_cue"
    try:
        from engine.location import turn_establishes_place

        if turn_establishes_place(blob, ctx):
            if _player_only_cue_without_narration_grounding():
                return False, "material_cue_uncorroborated"
            return True, "place_shift"
    except Exception:
        pass
    turn_events = diag.get("turn_events")
    if not isinstance(turn_events, list):
        turn_events = []
    for evt in turn_events:
        if not isinstance(evt, dict):
            continue
        et = str(evt.get("type") or "").lower()
        if et in ("impact", "spawn", "combat_impact"):
            return True, f"turn_event:{et}"
    return False, "stable_turn"


_CUE_CLASS_RES = (
    ("trust", re.compile(r"(?i)\btrust(?:s|ed|ing)?\b")),
    ("fear", re.compile(r"(?i)\bfear(?:s|ed|ing)?\b|\bafraid\b")),
    ("owe", re.compile(r"(?i)\bowe(?:s|d)?\b")),
    (
        "item",
        re.compile(
            r"(?i:\bhanded\b|"
            r"\bpicked\s+up\b|\bgrabbed\b|"
            r"\btook\s+(?:out|the|his|her|their|my)\b|"
            r"(?:give|gave)\s+(?:him|her|them|me|you|(?-i:[A-Z][\w'’-]+))\s+(?:the|his|her|their|my|a|an)\s+(?!look\b|glance\b))"
            r"|\bhand(?:s|ing)?\s+(?:him|her|them|me|you|(?-i:[A-Z][\w'’-]+))"
        ),
    ),
)


def turn_cue_classes(
    *,
    user_input: str = "",
    narration: str = "",
    context: Optional[Dict[str, Any]] = None,
    diagnostics: Optional[Dict[str, Any]] = None,
) -> set:
    """Cue classes on a beat the Analyst is allowed to treat as material.

    ``trust``, ``fear``, ``owe``, and ``item`` can be covered by a ledger
    line. Anything else material is ``other`` and is never covered by a
    bond or an item line. An uncorroborated player-only cue returns empty.
    """
    hit, _reason = _turn_has_material_state_signal(
        user_input=user_input,
        narration=narration,
        context=context,
        diagnostics=diagnostics,
    )
    if not hit:
        return set()
    blob = f"{user_input or ''}\n{narration or ''}"
    found = {name for name, pattern in _CUE_CLASS_RES if pattern.search(blob)}
    if not found:
        found.add("other")
    return found


def _active_npc_roster(context: Dict[str, Any]) -> List[Dict[str, Any]]:
    from engine.combat_state import is_defeated
    from engine.context import is_session_player

    return [
        c for c in (context.get("characters") or [])
        if isinstance(c, dict)
        and not is_session_player(c, context)
        and not is_defeated(c)
    ]


_QUOTED_DIALOGUE_RE = re.compile(r'["“][^"”]*["”]')
_KINETIC_COMBAT_RE = re.compile(
    r"(?i)\b(?:"
    r"punch(?:es|ed)?|kick(?:s|ed)?|strike(?:s)?|struck|slash(?:es|ed)?|"
    r"stab(?:s|bed)?|shoot(?:s)?|shot|hit(?:s|ting)?|swing(?:s|ing)?|swung|"
    r"tackle(?:s|d)?|headbutt(?:s|ed)?|uppercut(?:s)?|"
    # Bare "elbow" is a body part ("hold my elbow out"). Strike forms only.
    r"elbows|elbowed|elbow\s+(?:into|in)\b|"
    r"slam(?:s|med)?|shove(?:s|d)?|attack(?:s|ed)?|lunge(?:s|d)?"
    r")\b"
)
_KINETIC_MODAL_BEFORE_RE = re.compile(
    r"(?i)\b(?:could|would|might|should|can|will|won't|wouldn't|couldn't|"
    r"shouldn't|not|never|don't|didn't|gonna|going\s+to|want\s+to|if)\b"
)
# "hit the road / brakes / curb", boots hitting gravel, door/music "swing" are not strikes.
_KINETIC_NONCOMBAT_AFTER_RE = re.compile(
    r"(?i)^\s+(?:the\s+)?"
    r"(?:road|brakes?|curb|pavement|gravel|ground|floor|path|trail|dirt|"
    r"asphalt|concrete|cobblestone|stairs?|steps?|wood|metal|glass|water|"
    r"gas|throttle|lights?|switch|send|"
    r"door|gate|hinge|bat(?:ting)?\s+average|set\s+list|amp|"
    r"around|up\s+(?:a\s+)?(?:conversation|chat)|me\s+up)\b"
)


def _looks_like_active_combat(user_input: str) -> bool:
    """True when player narration/action describes an active physical strike."""
    cleaned = _QUOTED_DIALOGUE_RE.sub(" ", str(user_input or ""))
    if not cleaned.strip():
        return False
    for m in _KINETIC_COMBAT_RE.finditer(cleaned):
        before = cleaned[max(0, m.start() - 40): m.start()]
        if _KINETIC_MODAL_BEFORE_RE.search(before):
            continue
        after = cleaned[m.end(): m.end() + 48]
        token = m.group(0).lower()
        if token.startswith(("hit", "swing", "swung")) and _KINETIC_NONCOMBAT_AFTER_RE.search(
            after
        ):
            continue
        return True
    return False


def resolve_dpr(tc: "TurnContextState") -> Dict[str, Any]:
    """
    Social mode: no sticky combat flag, no named technique, and no active kinetic strike.
    Combat mode: sticky ``combat_active``, a named catalog technique, or an active kinetic strike.
    Sticky flag is set this turn in ``_apply_dpr_to_context`` for named techniques only;
    kinetic-only turns enter combat mode for this turn without sticking ``combat_active``.
    """
    npc_count = len(_active_npc_roster(tc.context))
    combat_active = bool(tc.context.get("combat_active"))
    is_named_technique = bool(tc.is_combat)
    kinetic_input = _looks_like_active_combat(getattr(tc, "user_input", ""))
    mode = "combat" if (combat_active or is_named_technique or kinetic_input) else "social"
    return {
        "mode": mode,
        "tier": "tier2" if mode == "combat" else "tier3",
        "npc_count": npc_count,
        "is_combat_move": is_named_technique,
        "kinetic_input": kinetic_input,
        "combat_active": combat_active,
    }


def _apply_dpr_to_context(tc: "TurnContextState") -> Dict[str, Any]:
    dpr = resolve_dpr(tc)
    if dpr.get("is_combat_move"):
        tc.context["combat_active"] = True
        dpr["combat_active"] = True
    tc.diagnostics["dpr"] = dpr
    tc.context["_dpr_mode"] = dpr["mode"]
    return dpr


def _applied_ops_signal_combat(
    applied_ops: Optional[List[Dict[str, Any]]],
    context: Dict[str, Any],
) -> bool:
    """True when committed ops imply ongoing or renewed combat (mirror _derive_combat_active)."""
    from engine.ese_apply import _hostile_relation_valence, _vitals_signals_combat

    for op in list(applied_ops or []):
        op_type = op.get("type")
        if op_type == "combat_state" and bool(op.get("combat_active")):
            return True
        if op_type == "vitals_delta" and _vitals_signals_combat(op, context):
            return True
        if op_type == "relation" and _hostile_relation_valence(op):
            from engine.relation_visibility import PUBLIC, normalize_visibility

            if normalize_visibility(op.get("visibility")) == PUBLIC:
                return True
    return False


def turn_peaceful_for_combat_sync(
    *,
    user_input: str = "",
    narration: str = "",
    is_combat_move: bool = False,
    applied_ops: Optional[List[Dict[str, Any]]] = None,
    context: Optional[Dict[str, Any]] = None,
) -> bool:
    """True when this turn's evidence is non-combat for sticky ``combat_active`` sync."""
    _ = narration  # reserved; kinetic check is player-action-only today
    ctx = context or {}
    if not str(user_input or "").strip() and not str(narration or "").strip():
        return False
    if is_combat_move:
        return False
    if _applied_ops_signal_combat(applied_ops, ctx):
        return False
    return True


def sync_combat_active_after_analyst(
    context: Dict[str, Any],
    applied_ops: Optional[List[Dict[str, Any]]] = None,
    *,
    user_input: str = "",
    narration: str = "",
    is_combat_move: bool = False,
) -> Optional[bool]:
    """Update sticky ``combat_active`` from committed extract ops and turn evidence."""
    from engine.ese_apply import _derive_combat_active

    social_mode = turn_peaceful_for_combat_sync(
        user_input=user_input,
        narration=narration,
        is_combat_move=is_combat_move,
        applied_ops=applied_ops,
        context=context,
    )
    write = _derive_combat_active(list(applied_ops or []), context, social_mode=social_mode)
    if write is not None:
        context["combat_active"] = bool(write)
        context["_dpr_mode"] = "combat" if write else "social"
    return write


def _should_skip_analyst(
    systems: Optional[Dict[str, Any]],
    *,
    fast_path_eligible: bool = False,
    material_change: bool = True,
    continuation_turn: bool = False,
    command_mode: bool = False,
    same_turn_regen: bool = False,
    social_speech_only: bool = False,
    deferred: bool = False,
) -> tuple[bool, str]:
    """Skip the extract LLM only when Python already classified a stable beat.

    ``systems.analyst`` off is a visible ledger freeze (``ledger_frozen``).
    Strict mode extracts anyway. ``command_mode`` skips (no narration).
    ``social_speech_only`` remains the opt-in ``analyst_fast_path`` skip.
    When ``material_change`` is False (``stable_turn``), skip the hop — deferred
    or inline. Combat, material cues, place shifts, and other classifier hits
    still extract. Continuation and regen are not skip reasons on their own.
    """
    _ = fast_path_eligible, continuation_turn, same_turn_regen, deferred
    if command_mode:
        return True, "command_mode"
    if (systems or {}).get("analyst_strict"):
        return False, "analyst_strict"
    if (systems or {}).get("analyst") is False:
        return True, "ledger_frozen"
    if social_speech_only and (systems or {}).get("analyst_fast_path"):
        return True, "social_take_speech"
    if material_change is False:
        return True, "stable_turn"
    return False, "analyst_enabled"


def _should_skip_referee(
    tc: "TurnContextState",
    hard_rules_block: str,
) -> tuple[bool, str]:
    """Pre-narration referee LLM removed; hard rules enforced via narrator + analyst."""
    _ = tc, hard_rules_block
    return True, "narrator_enforced"


def _should_skip_intent(tc: "TurnContextState") -> tuple[bool, str]:
    """
    DPR intent gate:
    - Social mode: skip (narrator owns dialogue)
    - Kinetic-only false combat: skip (no sticky fight, no named technique)
    - Real combat (sticky combat_active or named technique): run when 2+ NPCs
    """
    from engine.continuation import is_continuation_turn

    if is_continuation_turn(tc.context):
        return True, "continuation_turn"

    systems = tc.context.get("systems") or {}
    if systems.get("npc_intent") is False:
        return True, "systems_npc_intent_off"

    dpr = tc.diagnostics.get("dpr") or {}
    if dpr.get("mode") == "social":
        return True, "dpr_social_mode"

    sticky = bool(dpr.get("combat_active")) or bool(tc.context.get("combat_active"))
    named_tech = bool(dpr.get("is_combat_move")) or bool(getattr(tc, "is_combat", False))
    if not sticky and not named_tech:
        return True, "kinetic_only_no_intent"

    npc_count = int(dpr.get("npc_count") or 0)
    if npc_count <= 0:
        npc_count = len(_active_npc_roster(tc.context))
    if npc_count <= 0:
        return True, "no_active_npcs"
    if npc_count < 2:
        return True, "single_npc_no_coordination"
    return False, f"{npc_count}_active_npcs"
