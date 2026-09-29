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
    r"handed|picked\s+up|packed|unpacked|grabbed|"
    r"took\s+(?:out|the|his|her|their|my)|"
    r"taken\s+(?:the|his|her|their|my|from)|"
    r"gave\s+(?:him|her|them|you|me)\s+(?:the|his|her|their)|"
    r"drew|sheathed|holstered|equipped|unequipped|"
    r"punched|kicked|stabbed|shot|bled|bleeding|wounded|collapsed|dodged|blocked|"
    r"yelled|shouted|screamed|snapped|sobbed|cried|apologiz(?:e|ed|ing)|"
    r"slapped|kissed|hugged|threatened|confessed|betrayed|refused|"
    r"stormed\s+off|slammed|broke\s+down|"
    r"we(?:'re| are)\s+going|let'?s\s+go|i(?:'m| am)\s+leaving|"
    # Elapsed time passage only — invitations ("next week?") are not material.
    r"spend(?:s|ing)?\s+the\s+(?:rest\s+of\s+the\s+)?(?:day|night|week|weekend|month)|"
    r"(?:a|one|two|three|four|five|six|seven|\d+)\s+(?:hours?|days?|nights?|weeks?)\s+(?:later|pass(?:ed|es|ing)?|go\s+by|went\s+by)|"
    r"(?:hours?|days?|nights?|weeks?)\s+(?:later|pass(?:ed|es|ing)?|go\s+by|went\s+by)|"
    r"until\s+it'?s\s+finally|"
    r"by\s+the\s+time\s+(?:saturday|sunday|monday|tuesday|wednesday|thursday|friday)|"
    r"(?:the\s+)?next\s+(?:morning|evening|night|dawn|day)|"
    r"time\s+(?:skip|skips|skipped|passes|passed|advances|advanced)|"
    r"skip(?:s|ped|ping)?\s+(?:ahead|forward|to)|"
    r"fast[- ]forward|"
    r"wake(?:s|d)?\s+up|slept|sleep(?:s|ing)?\s+(?:in|through|until)|"
    r"the\s+week\s+(?:passes|passed|goes\s+by|drags|melts|blurs)"
    r")\b"
    r"|/(?:damage|heal|spawn|pass)\b"
    r"|\[SYS_COMMAND"
    r")"
)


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
    if bool(dpr.get("is_combat_move") or dpr.get("kinetic_input")):
        return True, "combat_input"
    if ctx.get("_turn_allowed_spawns"):
        return True, "allowed_spawns"
    ghosts = diag.get("pending_ghost_commands")
    if isinstance(ghosts, list) and any(str(g or "").strip() for g in ghosts):
        return True, "ghost_commands"
    intent = str(diag.get("npc_decisions") or "").strip()
    if intent and re.search(r"\b(?:DO|BEAT|AT)\b", intent):
        return True, "resolved_npc_actions"
    blob = f"{user_input or ''}\n{narration or ''}"
    if _MATERIAL_STATE_RE.search(blob):
        return True, "material_cue"
    try:
        from engine.location_context import turn_establishes_place

        if turn_establishes_place(blob, ctx):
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


def _active_npc_roster(context: Dict[str, Any]) -> List[Dict[str, Any]]:
    from engine.combat_state import is_defeated
    from engine.context import is_session_player

    return [
        c for c in (context.get("characters") or [])
        if isinstance(c, dict)
        and not is_session_player(c, context)
        and not is_defeated(c)
    ]


_KINETIC_VERB_RE = re.compile(
    r"\b("
    r"punch(?:es|ed|ing)?|sucker[- ]punch(?:es|ed|ing)?|jab(?:s|bed|bing)?|uppercut(?:s|ting)?"
    r"|kick(?:s|ed|ing)?|stomp(?:s|ed|ing)?|knee(?:s|d|ing)?|headbutt(?:s|ed|ing)?"
    r"|strike(?:s|ing)?|struck|hit(?:s|ting)?|smack(?:s|ed|ing)?|clobber(?:s|ed|ing)?"
    r"|pummel(?:s|led|ling|ed|ing)?|batter(?:s|ed|ing)?|bludgeon(?:s|ed|ing)?"
    r"|stab(?:s|bed|bing)?|slash(?:es|ed|ing)?|slice(?:s|d|ing)?|hack(?:s|ed|ing)?"
    r"|impale(?:s|d|ing)?|skewer(?:s|ed|ing)?|cleave(?:s|d|ing)?|gut(?:s|ted|ting)?"
    r"|shoot(?:s|ing)?|shot|open(?:s|ed)? fire|pistol[- ]whip(?:s|ped|ping)?"
    r"|lunge(?:s|d|ing)?|tackle(?:s|d|ing)?|grapple(?:s|d|ing)?|wrestle(?:s|d|ing)?"
    r"|shove(?:s|d|ing)?|choke(?:s|d|ing)?|strangle(?:s|d|ing)?|throttle(?:s|d|ing)?"
    r"|bite(?:s|ing)?|bit|claw(?:s|ed|ing)?|maul(?:s|ed|ing)?|hurl(?:s|ed|ing)?"
    r"|parry(?:ing)?|parries|parried|block(?:s|ed|ing)? (?:the|his|her|their|it)"
    r"|dodge(?:s|d|ing)?|disarm(?:s|ed|ing)?|knock(?:s|ed|ing)? (?:him|her|them|it) (?:out|down|back)"
    r")\b",
    re.IGNORECASE,
)

# "I drive my elbow into his ribs" — the verb alone is harmless, the payload is not.
_KINETIC_PAYLOAD_RE = re.compile(
    r"\b(drive|drives|drove|driving|dig|digs|dug|ram|rams|rammed|slam|slams|slammed"
    r"|smash|smashes|smashed|sink|sinks|sank|bury|buries|buried|plant|plants|planted|swing|swings|swung)\b"
    r"[^.!?]{0,40}"
    r"\b(elbow|knee|fist|fists|head|shoulder|boot|heel|blade|knife|sword|dagger|axe|spear|bat|claws?|teeth)\b",
    re.IGNORECASE,
)

# Hypotheticals, threats and reminiscence describe violence without doing it.
_COMBAT_HEDGE_RE = re.compile(
    r"\b(could|would|should|might|may|if|unless|maybe|perhaps|almost|nearly"
    r"|instead of|rather than|wants? to|wanted to|about to|going to|plans? to|planned to"
    r"|thinking about|threatens?|threatened|threatening|imagine[sd]?|pretend(?:s|ed)?"
    r"|remember(?:s|ed|ing)?|used to|last time|back when|dreamt|dreamed)\b",
    re.IGNORECASE,
)


def _looks_like_active_combat(user_input: str) -> bool:
    """True when the player's own line is a kinetic act, not talk about one."""
    text = str(user_input or "")
    if not text.strip():
        return False
    # Spoken lines are talk; only the surrounding action counts.
    text = re.sub(r"[\"\u201c\u00ab][^\"\u201d\u00bb]*[\"\u201d\u00bb]", " ", text)
    text = text.replace("*", " ")
    if not text.strip() or _COMBAT_HEDGE_RE.search(text):
        return False
    return bool(_KINETIC_VERB_RE.search(text) or _KINETIC_PAYLOAD_RE.search(text))


def resolve_dpr(tc: "TurnContextState") -> Dict[str, Any]:
    """
    Social mode: no sticky combat flag, no named technique, no kinetic act.
    Combat mode: sticky ``combat_active`` OR a named technique OR kinetic player input.
    Sticky flag is set this turn in ``_apply_dpr_to_context`` when technique/kinetic
    fire; cleared after narration via ``sync_combat_active_after_analyst`` on social
    turns with no combat vitals/hostile relations.
    """
    npc_count = len(_active_npc_roster(tc.context))
    combat_active = bool(tc.context.get("combat_active"))
    is_named_technique = bool(tc.is_combat)
    kinetic = _looks_like_active_combat(tc.user_input)
    mode = "combat" if (combat_active or is_named_technique or kinetic) else "social"
    return {
        "mode": mode,
        "tier": "tier2" if mode == "combat" else "tier3",
        "npc_count": npc_count,
        "is_combat_move": is_named_technique,
        "combat_active": combat_active,
        "kinetic_input": kinetic,
    }


def _apply_dpr_to_context(tc: "TurnContextState") -> Dict[str, Any]:
    dpr = resolve_dpr(tc)
    if dpr.get("is_combat_move") or dpr.get("kinetic_input"):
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
    from engine.ese_apply import (
        _is_combat_milestone,
        _is_hostile_relation,
        _vitals_signals_combat,
    )

    for op in list(applied_ops or []):
        op_type = op.get("type")
        if op_type == "combat_state" and bool(op.get("combat_active")):
            return True
        if op_type == "vitals_delta" and _vitals_signals_combat(op, context):
            return True
        if op_type == "milestone" and _is_combat_milestone(str(op.get("content") or "")):
            return True
        if op_type == "relation" and _is_hostile_relation(op):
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
    if is_combat_move or _looks_like_active_combat(user_input):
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
) -> tuple[bool, str]:
    """
    Decide whether to run the analyst.

    Relationship-heavy dialogue still runs extract by default. Skip only when
    analyst is off, fast_path is explicitly enabled, or the turn is a
    continuation or mechanical command. ``material_change`` is diagnostic-only
    (see ``analyst_material`` on the turn). ``systems.analyst_strict`` keeps the
    analyst on even if other gates would skip.
    """
    if (systems or {}).get("analyst_strict"):
        return False, "analyst_strict"
    if (systems or {}).get("analyst") is False:
        return True, "systems_analyst_off"
    if continuation_turn:
        return True, "continuation_turn"
    if command_mode:
        return True, "command_mode"
    if (systems or {}).get("analyst_fast_path") is True and fast_path_eligible:
        return True, "opt_in_fast_path"
    _ = material_change  # observability only; not a skip gate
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
    - Social mode: always skip (narrator owns dialogue)
    - Combat mode: run only when 2+ active NPCs need coordination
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

    npc_count = int(dpr.get("npc_count") or 0)
    if npc_count <= 0:
        npc_count = len(_active_npc_roster(tc.context))
    if npc_count <= 0:
        return True, "no_active_npcs"
    if npc_count < 2:
        return True, "single_npc_no_coordination"
    return False, f"{npc_count}_active_npcs"
