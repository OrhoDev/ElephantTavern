import json
import re
import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime

from engine.context import (
    build_prompt,
    build_decision_prompt,
    format_npc_decisions_for_narrator,
    get_active_character,
    normalize_intent_plan,
    get_decision_system_prompt,
    _update_seen_techniques,
    compile_system_prompt,
    sanitize_kinetic_narration,
    advance_chrono,
    should_surface_time,
    prepend_style_reference,
    user_character_label_for_prompt,
    set_pending_turn,
)
from engine.narration_checks import run_post_narration_checks
from engine.combat_state import (
    strip_defeated_from_narration_document,
    suppress_defeated_dialogue,
    sync_incapacitation_from_hp,
)
from engine.analyst import execute_analyst_pipeline
from engine.play_profile import enable_strict_analyst_runtime
from engine.llm_router import apply_classification_to_diagnostics, make_analyst_ask_fns, make_classifier_ask_fns
from engine.memory_store import (
    advance_world_time,
    get_entity_id_by_name,
    push_state_to_db,
    world_id_from_context,
)
from engine.hard_rules import (
    parse_referee_verdict,
    REF_VALIDATE_SYSTEM, compose_validate_prompt, UNVERIFIED_VERDICT,
    collect_hard_rules, format_hard_rules_block,
)
from engine.rule_compiler import (
    backfill_uncompiled, select_triggered_rules, uncompiled_rule_ids,
)
from engine import code_referee
from engine.agenda_manager import tick_agendas
from engine.state_manager import StateManager
from engine.model_config import get_routing_config
from engine.llm_router import ask as llm_ask, ask_stream as llm_ask_stream
from engine import llm_debug

logger = logging.getLogger(__name__)

_NARRATION_BLOCK_RE = re.compile(
    r"<\s*narration\b[^>]*>(.*?)</\s*narration\s*>",
    re.DOTALL | re.IGNORECASE,
)
_NARRATION_OPEN_RE = re.compile(
    r"<\s*narration\b[^>]*>(.*)",
    re.DOTALL | re.IGNORECASE,
)
_STREAM_ERROR_RE = re.compile(r"\[Stream Error:[^\]]*\]", re.IGNORECASE)
_AUX_NARRATOR_TAG_NAMES = ("music_mood", "scene_update", "world_update", "analysis")


def _strip_auxiliary_narrator_tags(text: str) -> str:
    """Remove legacy side-channel tags so plain-prose extraction stays clean."""
    out = str(text or "")
    for tag in _AUX_NARRATOR_TAG_NAMES:
        out = re.sub(
            rf"<\s*{tag}\b[^>]*>.*?</\s*{tag}\s*>",
            "",
            out,
            flags=re.DOTALL | re.IGNORECASE,
        )
    return out.strip()


def wrap_narration_prose(prose: str) -> str:
    """Wrap narrator prose in <narration> tags (pipeline-owned; model writes prose only)."""
    body = str(prose or "").strip()
    if not body:
        return "<narration>\n</narration>"
    return f"<narration>\n{body}\n</narration>"


def _extract_narration_from_response(response: str) -> tuple[str, dict]:
    """Parse narrator LLM output; accept tagged or plain prose."""
    cleaned = _STREAM_ERROR_RE.sub("", str(response or "")).strip()
    parse_diag: dict = {}
    narration_match = _NARRATION_BLOCK_RE.search(cleaned)
    if narration_match:
        return narration_match.group(1).strip(), parse_diag
    narration_open = _NARRATION_OPEN_RE.search(cleaned)
    if narration_open:
        parse_diag = {"partial": True, "reason": "missing_closing_narration_tag"}
        return narration_open.group(1).strip(), parse_diag
    if (
        re.search(r"rate\s*limit", cleaned, re.I)
        or cleaned.startswith("ERROR:")
        or cleaned.startswith("API Error")
        or cleaned.startswith("[All providers failed")
        or cleaned.startswith("[Stream Error:")
        or cleaned.startswith("[Routing error:")
    ):
        parse_diag = {"error": "provider_error", "raw": cleaned[:500]}
        return cleaned, parse_diag
    prose = _strip_auxiliary_narrator_tags(cleaned)
    if prose:
        parse_diag = {"source": "plain_prose"}
        return prose, parse_diag
    parse_diag = {"error": "empty_narration"}
    return "(No narration block returned.)", parse_diag

from engine.chat import (clean_json_output, _extract_tag_block,
                         _extract_section_after,
                        is_combat_move, apply_use_prefix, is_narration_slash_prefix,
                        resolve_directed_technique_order,
                        _build_referee_world_context,
                        get_engine, handle_command, normalize_sys_command)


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
# (we still run); false hits only cost an LLM call.
_MATERIAL_STATE_RE = re.compile(
    r"(?ix)"
    r"(?:"
    r"\b(?:"
    r"left|leaves|leaving|arrived|arrives|arrive|entered|enters|enter|exited|exits|"
    r"walked\s+away|walk(?:s|ed|ing)?\s+into|drove\s+off|hopped\s+in|got\s+in|got\s+out|"
    r"head(?:s|ed|ing)?\s+(?:into|to|for)|go(?:es)?\s+into|went\s+into|step(?:s|ped)?\s+into|"
    r"handed|gave|taken|took|picked\s+up|dropped|packed|unpacked|grabbed|"
    r"drew|sheathed|holstered|equipped|unequipped|"
    r"punched|kicked|stabbed|shot|bled|bleeding|wounded|collapsed|dodged|blocked|"
    r"yelled|shouted|screamed|snapped|sobbed|cried|apologiz(?:e|ed|ing)|"
    r"slapped|kissed|hugged|threatened|confessed|betrayed|refused|agreed|"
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
    Social mode: no active combat session flag, no named technique, no kinetic act.
    Combat mode: context.combat_active (analyst-set, so it lags a turn behind) OR a
    named technique OR the player's line reads as a physical attack this turn.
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
    tc.diagnostics["dpr"] = dpr
    tc.context["_dpr_mode"] = dpr["mode"]
    return dpr


def _should_skip_analyst(
    systems: Optional[Dict[str, Any]],
    *,
    fast_path_eligible: bool = False,
    material_change: bool = True,
) -> tuple[bool, str]:
    """
    Decide whether to run the analyst.

    The analyst remains on by default for material turns. Stable social turns
    (no material-state signal) skip so we reuse last committed attrs/moods.
    The cheap fast-path heuristic becomes an extra gate only when
    ``systems.analyst_fast_path`` is explicitly enabled. ``systems.analyst_strict``
    keeps the analyst on even if other gates would skip.
    """
    if (systems or {}).get("analyst_strict"):
        return False, "analyst_strict"
    if (systems or {}).get("analyst") is False:
        return True, "systems_analyst_off"
    if (systems or {}).get("analyst_fast_path") is True and fast_path_eligible:
        return True, "opt_in_fast_path"
    if not material_change:
        return True, "no_material_change"
    return False, "analyst_enabled"


def _should_skip_referee(
    tc: "TurnContextState",
    hard_rules_block: str,
) -> tuple[bool, str]:
    from engine.continuation import is_continuation_turn

    if is_continuation_turn(tc.context):
        return True, "continuation_turn"
    systems = tc.context.get("systems") or {}
    if systems.get("rules_validation") is False:
        return True, "systems_rules_validation_off"

    if (hard_rules_block or "").strip():
        # A rule the action plausibly touches outranks every cost gate below, including
        # social mode and token-economy skip. Skipping here is how hard rules stop being
        # hard on the most common turn type.
        return False, "hard_rule_triggered"

    te = tc.context.get("token_economy") or {}
    if te.get("skip_validation_llm"):
        return True, "token_economy_skip"

    dpr = tc.diagnostics.get("dpr") or {}
    if dpr.get("mode") == "social":
        return True, "dpr_social_mode"

    # Only reachable once the cheap gates above have passed; the result is
    # cached so the referee prompt does not rebuild it.
    world_rules_str = _build_referee_world_context(
        tc.state, tc.context["scene"], tc.user_input
    )
    tc.referee_world_rules_str = world_rules_str
    if not (world_rules_str or "").strip() or world_rules_str.strip() == "{}":
        return True, "no_rules_defined"
    return False, "rules_present"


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


def build_turn_rail(diagnostics: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Ordered occupancy → referee → intent → narration → analyst chips.

    Each chip is ``{id, ran, reason, detail}``. Occupancy is not an LLM stage.
    Analyst ``reason`` is ``world`` | ``sandbox`` | ``skipped`` | ``deferred``.
    """
    diag = diagnostics if isinstance(diagnostics, dict) else {}
    return [
        _occupancy_rail_chip(diag),
        _referee_rail_chip(diag),
        _intent_rail_chip(diag),
        _narration_rail_chip(diag),
        _analyst_rail_chip(diag),
    ]


def patch_turn_rail_analyst(
    diagnostics: Dict[str, Any],
    identity: str,
) -> List[Dict[str, Any]]:
    """Flip the analyst chip after a deferred commit (``deferred`` → world/sandbox)."""
    reason = identity if identity in ("world", "sandbox") else "world"
    rail = [
        dict(chip) if isinstance(chip, dict) else chip
        for chip in (diagnostics.get("turn_rail") or [])
    ]
    patched = False
    for chip in rail:
        if isinstance(chip, dict) and chip.get("id") == "analyst":
            chip["ran"] = True
            chip["reason"] = reason
            chip["detail"] = reason
            patched = True
    if not patched:
        rail.append({"id": "analyst", "ran": True, "reason": reason, "detail": reason})
    diagnostics["turn_rail"] = rail
    return rail


def _occupancy_rail_chip(diag: Dict[str, Any]) -> Dict[str, Any]:
    enc = diag.get("encounter")
    if not isinstance(enc, dict) or not enc:
        return {"id": "occupancy", "ran": False, "reason": "off", "detail": ""}
    if enc.get("applied"):
        names = ", ".join(str(n).strip() for n in (enc.get("names") or []) if str(n).strip())
        return {"id": "occupancy", "ran": True, "reason": "arrived", "detail": names}
    reason = str(enc.get("reason") or "").strip()
    if reason == "same_site":
        return {"id": "occupancy", "ran": False, "reason": "same_site", "detail": str(enc.get("site") or "")}
    if reason == "no_authored_occupants":
        return {
            "id": "occupancy",
            "ran": False,
            "reason": "empty",
            "detail": str(enc.get("location") or ""),
        }
    if reason in ("combat_active", "cooldown"):
        return {"id": "occupancy", "ran": False, "reason": "combat", "detail": reason}
    return {"id": "occupancy", "ran": False, "reason": "off", "detail": reason}


def _referee_rail_chip(diag: Dict[str, Any]) -> Dict[str, Any]:
    ref = diag.get("referee_skip") if isinstance(diag.get("referee_skip"), dict) else {}
    reason = str(ref.get("reason") or "").strip()
    if reason == "code_referee_block" or diag.get("code_referee"):
        return {"id": "referee", "ran": False, "reason": "blocked", "detail": reason or "code_referee"}
    if ref.get("skipped"):
        if reason == "dpr_social_mode":
            return {"id": "referee", "ran": False, "reason": "social", "detail": reason}
        return {"id": "referee", "ran": False, "reason": "skipped", "detail": reason}
    return {"id": "referee", "ran": True, "reason": "ran", "detail": reason}


def _intent_rail_chip(diag: Dict[str, Any]) -> Dict[str, Any]:
    intent = diag.get("intent_skip") if isinstance(diag.get("intent_skip"), dict) else {}
    reason = str(intent.get("reason") or "").strip()
    if intent.get("skipped", True):
        return {"id": "intent", "ran": False, "reason": "skipped", "detail": reason}
    return {"id": "intent", "ran": True, "reason": "ran", "detail": reason}


def _narration_rail_chip(diag: Dict[str, Any]) -> Dict[str, Any]:
    failed = diag.get("narration_failed")
    if isinstance(failed, dict) and failed:
        return {
            "id": "narration",
            "ran": False,
            "reason": "failed",
            "detail": str(failed.get("reason") or ""),
        }
    stages = diag.get("llm_stages") if isinstance(diag.get("llm_stages"), dict) else {}
    if stages.get("narrator") is False:
        return {"id": "narration", "ran": False, "reason": "failed", "detail": "skipped"}
    return {"id": "narration", "ran": True, "reason": "ran", "detail": ""}


def _analyst_rail_chip(diag: Dict[str, Any]) -> Dict[str, Any]:
    ap = diag.get("analyst_pipeline") if isinstance(diag.get("analyst_pipeline"), dict) else {}
    skip = diag.get("analyst_skip") if isinstance(diag.get("analyst_skip"), dict) else {}
    if ap.get("deferred") or ap.get("reason") == "queued_background":
        return {"id": "analyst", "ran": False, "reason": "deferred", "detail": "queued_background"}
    if skip.get("skipped") or ap.get("skipped"):
        return {
            "id": "analyst",
            "ran": False,
            "reason": "skipped",
            "detail": str(skip.get("reason") or ap.get("reason") or ""),
        }
    if ap.get("persist_changes") is False:
        return {"id": "analyst", "ran": True, "reason": "sandbox", "detail": "sandbox"}
    if ap.get("status") == "success" or ap.get("ese_ledger") or ap.get("extractions") is not None:
        return {"id": "analyst", "ran": True, "reason": "world", "detail": "world"}
    if diag.get("llm_stages", {}).get("analyst"):
        return {"id": "analyst", "ran": True, "reason": "world", "detail": "world"}
    return {"id": "analyst", "ran": False, "reason": "skipped", "detail": ""}

@dataclass
class TurnContextState:
    user_input: str
    context: Dict[str, Any]
    sampling: Optional[Dict[str, Any]] = None
    turn_events: List[Dict[str, Any]] = field(default_factory=list)
    diagnostics: Dict[str, Any] = field(default_factory=dict)
    panels: List[Dict[str, Any]] = field(default_factory=list)
    early_exit: bool = False
    result: Optional[Dict[str, Any]] = None
    
    state: Any = None
    ask: Any = None
    validate: Any = None
    turn_p_tokens: int = 0
    turn_c_tokens: int = 0
    
    is_combat: bool = False
    tech_name: str = ""
    user_tech_summary: str = ""
    verdict: str = "VALID"
    tier: str = "downtime"
    
    npc_decisions_raw: str = ""
    parsed_decisions: Any = None
    npc_decisions: str = ""
    narration_prompt: str = ""
    final_output: str = ""
    music_mood: str = "downtime"
    status: str = "ACTIVE"
    response: str = ""
    pending_ghost_commands: List[str] = field(default_factory=list)
    narration_document: Optional[Dict[str, Any]] = None
    narration_segments: List[Dict[str, Any]] = field(default_factory=list)

    #: When set, Referee blocked the turn on a HARD RULE - no narration/decision advances.
    rule_violation: Optional[Dict[str, Any]] = field(default=None)
    technique_charge_snapshots: List[Tuple[Dict[str, Any], Dict[str, Any]]] = field(default_factory=list)

    #: Pre-loaded once per turn; shared across all stages to avoid repeated DB reads.
    routing_config: Optional[Dict[str, Any]] = field(default=None)

    #: Original player line before OOC extraction (for UI / diagnostics).
    raw_user_input: str = ""
    #: Out-of-character directive for this turn (empty if none).
    ooc_directive: str = ""

    #: Referee world-rules JSON (NCE). Built at most once per turn and shared
    #: between the skip check and the referee prompt.
    referee_world_rules_str: Optional[str] = None


def _rules_world_entity_id(tc: TurnContextState) -> Optional[int]:
    ctx = tc.context
    if bool(ctx.get("standalone")):
        return None
    if str(ctx.get("chat_mode") or "").lower() == "character_dm":
        return None
    wn = (getattr(tc.state, "world_name", "") or "").strip().lower()
    if not wn or wn == "standalone" or wn.startswith("dm_"):
        return None
    return get_entity_id_by_name(wn, world_id=world_id_from_context(ctx))


def _rules_character_entity_ids(tc: TurnContextState) -> List[int]:
    out: List[int] = []
    for c in tc.context.get("characters") or []:
        nm = c.get("name")
        if not nm:
            continue
        eid = get_entity_id_by_name(nm, world_id=world_id_from_context(tc.context))
        if eid:
            out.append(eid)
    return out


class TurnPipeline:
    """Orchestrates a single narration turn."""

    def _build_rule_blocked_turn(self) -> Dict[str, Any]:
        tc = self.tc
        from engine.technique_mechanics import restore_technique_charge_state

        for char, snap in reversed(tc.technique_charge_snapshots or []):
            restore_technique_charge_state(char, snap)
        tc.technique_charge_snapshots = []
        rv = tc.rule_violation or {}
        rule = (rv.get("rule") or "").strip()
        msg = (rv.get("message") or "This action violates an active hard rule.").strip()
        panel_text = (
            f'⊘  Blocked: "{rule}"\n   Try a different approach.'
            if rule
            else f"⊘  Blocked: {msg}\n   Try a different approach."
        )
        tc.diagnostics["rule_violation"] = rv
        return {
            "blocked": True,
            "reason": rv.get("reason", "rule_violation"),
            "rule": rule,
            "message": msg,
            "scene": tc.context["scene"],
            "panels": [{"type": "system", "subtype": "rule_block", "text": panel_text}],
            "narration_text": "",
            "characters": tc.context["characters"],
            "world_state": tc.context.get("world_state", ""),
            "music_mood": "downtime",
            "api_status": tc.status if tc.status else "ACTIVE",
            "tokens": f"{tc.turn_p_tokens} P / {tc.turn_c_tokens} C",
            "turn_count": tc.context.get("turn_count", 0),
            "event_log": tc.context.get("event_log", []),
            "diagnostics": tc.diagnostics,
            "chrono": tc.context.get("chrono", {}),
            "global_inventory": tc.context.get("global_inventory", []),
        }

    def __init__(self, user_input, context, sampling=None, stream_events=None, defer_analyst=False):
        self.stream_events = stream_events
        self.defer_analyst = bool(defer_analyst)
        state = context.get("state_manager")
        if state is None or not hasattr(state, "config"):
            world_hint = getattr(state, "world_name", None) if hasattr(state, "world_name") else None
            if not world_hint and isinstance(state, str) and state.strip():
                s = state.strip().lower()
                if s in {"jjk", "standalone", "testing"}: world_hint = s
            if not world_hint:
                world_hint = "standalone" if bool(context.get("standalone")) else "jjk"
            if StateManager is None:
                raise Exception("State manager unavailable for turn processing.")
            state = StateManager(world_name=world_hint)
            if bool(context.get("standalone")):
                state.world_rules = {}
            context["state_manager"] = state

        ask, validate = get_engine(context)

        try:
            routing_config = get_routing_config()
        except Exception:
            routing_config = None

        self.tc = TurnContextState(
            user_input=user_input,
            context=context,
            sampling=sampling if isinstance(sampling, dict) else None,
            state=state,
            ask=ask,
            validate=validate,
            routing_config=routing_config,
        )
        self._apply_player_ooc()

    def _apply_player_ooc(self) -> None:
        """Strip OOC from the IC line; stash directive for prompt injection."""
        from engine.ooc import split_player_ooc

        tc = self.tc
        raw = str(tc.user_input or "")
        tc.raw_user_input = raw
        ic, ooc = split_player_ooc(raw)
        if ooc:
            tc.user_input = ic
            tc.ooc_directive = ooc
            tc.context["_player_ooc"] = ooc
            tc.diagnostics["player_ooc"] = ooc
        else:
            tc.ooc_directive = ""
            tc.context.pop("_player_ooc", None)

    async def _emit_stream_event(self, event_type: str, **payload) -> None:
        if self.stream_events is None:
            return
        await self.stream_events.put({"type": event_type, **payload})

    async def _narrator_llm_call(self, prompt: str, system: str, nar_kw: dict) -> tuple[str, str]:
        """Call narrator task; stream narration/dialogue events or token deltas when streaming."""
        tc = self.tc
        active_roster = tc.context.get("characters") or []
        use_structured = bool(nar_kw.get("json_schema"))

        if self.stream_events is not None and use_structured:
            from engine.narration_panels.dispatch import on_stream_event, segment_to_panel
            from engine.narration_panels.narration_stream import (
                DialogueFilledEvent,
                MarkerEvent,
                NarrationTextEvent,
            )
            from engine.llm_router.structured_output import (
                document_to_legacy_text as legacy_from_doc,
                stream_structured_narration,
            )

            await self._emit_stream_event(
                "meta",
                turn=int(tc.context.get("turn_count", 0)) + 1,
                user_input=tc.user_input,
            )

            stream_panels: list[dict] = []

            async def _on_event(event) -> None:
                on_stream_event(event, panels=stream_panels)
                if isinstance(event, NarrationTextEvent):
                    text = str(event.text or "")
                    if not text:
                        return
                    if stream_panels and stream_panels[-1].get("type") == "narration":
                        await self._emit_stream_event(
                            "narration_delta",
                            text=text,
                            panel=stream_panels[-1],
                        )
                    else:
                        panel = {"type": "narration", "text": text}
                        stream_panels.append(panel)
                        await self._emit_stream_event("narration_delta", text=text, panel=panel)
                elif isinstance(event, MarkerEvent):
                    panel = segment_to_panel(
                        {
                            "type": "dialogue",
                            "speaker": event.speaker_hint,
                            "text": "",
                            "id": event.id,
                            "placeholder": True,
                        }
                    )
                    stream_panels.append(panel)
                    await self._emit_stream_event(
                        "marker",
                        id=event.id,
                        speaker_hint=event.speaker_hint,
                        panel=panel,
                    )
                elif isinstance(event, DialogueFilledEvent):
                    panel = None
                    for p in stream_panels:
                        if p.get("id") == event.id and p.get("type") == "dialogue":
                            p["speaker"] = event.speaker
                            p["text"] = event.text
                            p.pop("placeholder", None)
                            panel = p
                            break
                    if panel is None:
                        panel = segment_to_panel(
                            {
                                "type": "dialogue",
                                "speaker": event.speaker,
                                "text": event.text,
                                "id": event.id,
                            }
                        )
                        stream_panels.append(panel)
                    await self._emit_stream_event(
                        "dialogue_fill",
                        id=event.id,
                        speaker=event.speaker,
                        text=event.text,
                        panel=panel,
                    )

            doc, raw = await stream_structured_narration(
                task="narrator",
                prompt=prompt,
                system=system,
                active_roster=active_roster,
                on_event=_on_event,
                routing_config=tc.routing_config,
                diagnostics=tc.diagnostics,
                **nar_kw,
            )

            from engine.llm_router import (
                estimate_prompt_tokens,
                estimate_token_count,
                get_last_llm_route,
            )
            from engine.narration_panels.repair import extract_narration_text_fallback
            from engine.narration_panels.splice import splice_narration_and_dialogue

            p_tok = estimate_prompt_tokens(prompt, system, nar_kw.get("few_shot"))
            c_tok = max(1, estimate_token_count(raw))
            tc.turn_p_tokens += p_tok
            tc.turn_c_tokens += c_tok
            try:
                route = get_last_llm_route() or {}
                llm_debug.record_llm_response(
                    "narrator",
                    raw,
                    p_tok,
                    c_tok,
                    provider=route.get("provider", ""),
                    model=route.get("model", ""),
                    skipped=list(route.get("skipped") or []),
                    failed=list(route.get("failed") or []),
                    fallback_used=bool(route.get("fallback_used")),
                )
            except Exception:
                pass

            if doc:
                doc = strip_defeated_from_narration_document(doc, tc.context)
                tc.narration_document = dict(doc)
                tc.narration_segments = splice_narration_and_dialogue(
                    doc["narration"], doc.get("dialogue") or []
                )
                legacy = legacy_from_doc(doc)
                tc.diagnostics["narration_structured"] = {
                    "mode": "structured",
                    "dialogue_count": len(doc.get("dialogue") or []),
                }
                return legacy or raw, ""

            legacy = extract_narration_text_fallback(raw)
            tc.diagnostics["narration_structured"] = {
                "mode": "repair_fallback",
                "dialogue_count": 0,
            }
            return legacy or "", ""

        if self.stream_events is not None and not use_structured:
            await self._emit_stream_event(
                "meta",
                turn=int(tc.context.get("turn_count", 0)) + 1,
                user_input=tc.user_input,
            )
            chunks: list[str] = []
            stream_broken = False
            async for piece in llm_ask_stream(
                "narrator",
                prompt,
                system=system,
                routing_config=tc.routing_config,
                diagnostics=tc.diagnostics,
                **nar_kw,
            ):
                text = str(piece or "")
                if not text:
                    continue
                if text.startswith("[All providers failed") or text.startswith("API Error:") or text.startswith("[Stream Error:"):
                    stream_broken = True
                    break
                chunks.append(text)
                await self._emit_stream_event("chunk", text=text)
            if not stream_broken and chunks:
                full = "".join(chunks)
                from engine.llm_router import (
                    estimate_prompt_tokens,
                    estimate_token_count,
                    get_last_llm_route,
                    get_last_stream_usage,
                )

                stream_p, stream_c = get_last_stream_usage()
                few_shot = nar_kw.get("few_shot")
                p_tok = stream_p or estimate_prompt_tokens(prompt, system, few_shot)
                c_tok = stream_c or max(1, estimate_token_count(full))
                tc.turn_p_tokens += p_tok
                tc.turn_c_tokens += c_tok
                try:
                    route = get_last_llm_route() or {}
                    llm_debug.record_llm_response(
                        "narrator",
                        full,
                        p_tok,
                        c_tok,
                        provider=route.get("provider", ""),
                        model=route.get("model", ""),
                        skipped=list(route.get("skipped") or []),
                        failed=list(route.get("failed") or []),
                        fallback_used=bool(route.get("fallback_used")),
                    )
                except Exception:
                    pass
                return full, ""

        tc.response, p, c, tc.status = await llm_ask(
            "narrator",
            prompt,
            system=system,
            routing_config=tc.routing_config,
            **nar_kw,
        )
        tc.turn_p_tokens += p
        tc.turn_c_tokens += c
        if use_structured:
            from engine.llm_router.structured_output import parse_narration_response
            from engine.narration_panels.splice import splice_narration_and_dialogue

            doc = parse_narration_response(tc.response, active_roster=active_roster)
            if doc:
                doc = strip_defeated_from_narration_document(doc, tc.context)
                tc.narration_document = doc
                tc.narration_segments = splice_narration_and_dialogue(
                    doc["narration"], doc.get("dialogue") or []
                )
        return tc.response, tc.status

    async def _stage_preflight_commands(self):
        tc = self.tc

        raw = str(tc.raw_user_input or tc.user_input or "")
        # /ooc and /use start a play turn; they are not mechanical command exits.
        if raw.startswith("/") and not is_narration_slash_prefix(raw):
            cmd_events = []
            handle_command(raw, tc.context, cmd_events)
            panels = list(cmd_events) if cmd_events else [{"type": "system", "text": "Command executed (no output)."}]
            tc.result = {
                "scene": tc.context["scene"],
                "panels": panels,
                "characters": tc.context["characters"],
                "world_state": tc.context["world_state"],
                "chrono": tc.context.get("chrono", {}),
                "session_prefs": tc.context.get("session_prefs", {}),
                "diagnostics": {
                    "command_mode": True,
                    "command_input": raw,
                    "turn_count_before": tc.context.get("turn_count", 0),
                },
            }
            tc.early_exit = True

    async def _stage_combat_math(self):
        tc = self.tc
        rewritten, use_tid = apply_use_prefix(tc.user_input, tc.context)
        if rewritten is not None:
            tc.user_input = rewritten
        is_combat, tech_name = is_combat_move(tc.user_input, tc.context)
        if use_tid:
            is_combat, tech_name = True, use_tid
        tc.is_combat = is_combat
        tc.tech_name = tech_name
        systems = tc.context.get("systems") or {}
        if is_combat and systems.get("techniques") is False:
            tc.result = {"error": "Techniques/mechanics are disabled for this session."}
            tc.early_exit = True
            return

        if is_combat:
            # NPC-directed orders ("tell Mira to use X") are not player self-use.
            # Defer charging to _apply_npc_technique_rules after intent.
            directed = None
            if not use_tid:
                directed = resolve_directed_technique_order(
                    str(tc.raw_user_input or tc.user_input or ""),
                    tc.context,
                )
            if directed:
                npc_name, directed_tech = directed
                tc.is_combat = False
                tc.tech_name = None
                tc.diagnostics["technique_directive"] = {
                    "npc": npc_name,
                    "tech": directed_tech,
                    "deferred": "npc_intent",
                }
                return

            active_char = get_active_character(tc.context, tc.context['user_character'])
            if active_char is None:
                tc.result = {"error": f"Character '{tc.context['user_character']}' not found in scene."}
                tc.early_exit = True; return
                
            from engine.technique_mechanics import commit_technique_use, snapshot_technique_charge_state

            tc.technique_charge_snapshots.append(
                (active_char, snapshot_technique_charge_state(active_char))
            )
            ok, blocker = commit_technique_use(
                active_char,
                tech_name,
                tc.state.config,
                catalog=getattr(tc.state, "techniques_catalog", None),
                turn_events=tc.turn_events,
            )
            if not ok:
                tc.result = {"error": blocker}
                tc.early_exit = True; return
            return

        # Soft warn when the player names a Title-Case move that isn't in the catalog.
        from engine.technique_mechanics import claimed_named_technique, lookup_technique_entry

        catalog = getattr(tc.state, "techniques_catalog", None)
        claimed = claimed_named_technique(tc.user_input)
        if claimed and not lookup_technique_entry(claimed, catalog):
            tc.diagnostics["unknown_player_technique"] = claimed
        elif rewritten is not None and not use_tid:
            # `/use Made Up Name` with no catalog match.
            raw = str(tc.raw_user_input or "").strip()
            rest = raw.split(None, 1)[1].strip() if raw.lower().startswith("/use") and " " in raw else ""
            if rest:
                tip = rest.split(None, 1)[0].strip().strip('"').strip("'")
                # Prefer multi-word Title Case from the /use rest when present.
                claimed = claimed_named_technique(f"I use {rest}") or tip
                if claimed and not lookup_technique_entry(claimed, catalog):
                    tc.diagnostics["unknown_player_technique"] = claimed

    async def _stage_occupancy_encounter(self):
        """Put authored occupants of this place on the roster before narration."""
        tc = self.tc
        from engine.encounter import try_schedule_encounter
        from engine.secrets import tick_secret_reveals

        tick_secret_reveals(tc.context)

        try:
            from engine.location_context import apply_explicit_location_move

            loc_info = apply_explicit_location_move(
                tc.context, user_input=tc.user_input, narration=""
            )
            if loc_info:
                tc.diagnostics["explicit_location_move"] = loc_info
                tc.turn_events.append(
                    {"type": "system", "text": f"Location: {loc_info.get('label')}"}
                )
        except Exception as ex:
            tc.diagnostics["explicit_location_move"] = {"error": str(ex)}

        try:
            outcome = try_schedule_encounter(tc.context)
        except Exception as exc:
            logger.warning("[encounter] occupancy check failed: %s", exc)
            return
        tc.diagnostics["encounter"] = outcome
        for name in (outcome.get("names") or []) if outcome.get("applied") else []:
            tc.turn_events.append({"type": "system", "text": f"{name} is here."})

    async def _prep_validation_context(self) -> tuple[bool, str]:
        """Sync prep for referee/intent (no LLM). Returns (skip_referee, reason)."""
        tc = self.tc
        tc.context.setdefault("total_prompt_tokens", 0)
        tc.context.setdefault("total_completion_tokens", 0)

        user_char_val = get_active_character(tc.context, tc.context['user_character'])
        if user_char_val:
            user_techs = user_char_val.get("base_techniques", []) + user_char_val.get("state", {}).get("unlocked_techniques", [])
            if user_techs:
                tc.user_tech_summary = "Mundane strikes allowed. Named techniques: " + ", ".join(user_techs)
            else:
                tc.user_tech_summary = "Mundane strikes (punch, kick, grab, shove). No named techniques."
        else:
            tc.user_tech_summary = "None"

        code_block = code_referee.evaluate(tc.context, user_char_val)
        if code_block:
            tc.rule_violation = code_block
            tc.verdict = code_block.get("reason") or "blocked"
            tc.diagnostics["code_referee"] = code_block
            tc.result = self._build_rule_blocked_turn()
            tc.early_exit = True
            return True, "code_referee_block"

        te = tc.context.get("token_economy") or {}
        world_eid = _rules_world_entity_id(tc)
        char_entity_ids = _rules_character_entity_ids(tc)
        all_hard_rules = collect_hard_rules(world_eid, char_entity_ids)
        # Only rules whose compiled vocabulary appears in the action reach the referee.
        # Uncompiled rules always match, so the gate can never skip a rule it has not read.
        triggered_rules = select_triggered_rules(all_hard_rules, tc.user_input)
        backfill_uncompiled(all_hard_rules)
        hard_rules_block = format_hard_rules_block(triggered_rules)
        # The referee is skippable and only sees triggered rules; the narrator writes NPC
        # actions the gate never inspected, so it gets the full active set.
        from engine.hard_rules import format_hard_rules_narrator_block

        tc.context["hard_rules_narrator_block"] = format_hard_rules_narrator_block(
            all_hard_rules,
            triggered_ids=[r.get("id") for r in triggered_rules],
        )
        tc.diagnostics["hard_rule_gate"] = {
            "active": len(all_hard_rules),
            "triggered": len(triggered_rules),
            "uncompiled": len(uncompiled_rule_ids(all_hard_rules)),
            "narrator_injected": bool(tc.context.get("hard_rules_narrator_block")),
        }

        tc.tier = _apply_dpr_to_context(tc)["tier"]
        if tc.is_combat:
            tc.context["_combat_technique_turn"] = True

        skip_ref, ref_reason = _should_skip_referee(tc, hard_rules_block)
        tc.diagnostics["referee_skip"] = {"skipped": skip_ref, "reason": ref_reason}

        if skip_ref:
            tc.verdict = "VALID"
            tc.rule_violation = None
            raw_verdict = "VALID"
            val_prompt = ""
            v_p, v_c = 0, 0
            world_rules_str = "{}"
        else:
            raw_verdict = ""
            val_prompt = ""
            v_p, v_c = 0, 0
            world_rules_str = tc.referee_world_rules_str
            if world_rules_str is None:
                world_rules_str = _build_referee_world_context(
                    tc.state, tc.context["scene"], tc.user_input
                )
                tc.referee_world_rules_str = world_rules_str
        tc.context["system"] = prepend_style_reference(
            compile_system_prompt(tc.tier, user_character_label_for_prompt(tc.context), tc.context, te),
            tc.context.get("style_sample") or "",
        )

        tc.diagnostics.update({
            "command_mode": False,
            "user_input": tc.user_input,
            "tier": tc.tier,
            "validation_verdict": tc.verdict if skip_ref else "",
            "validation_prompt": "",
            "referee_hard_rules_block": hard_rules_block if hard_rules_block else None,
            "validation_raw_response": raw_verdict if skip_ref else "",
            "validation_tokens": {"prompt": v_p, "completion": v_c},
            "user_tech_summary": tc.user_tech_summary,
            "turn_count_before": tc.context.get("turn_count", 0),
            "system_prompt": tc.context.get("system", ""),
            "prompt_blocks": {},
            "token_economy": {
                "preset": te.get("preset"),
                "skip_validation_llm": bool(te.get("skip_validation_llm")),
                "compact_narration_system": bool(te.get("compact_narration_system")),
            },
            "_referee_world_rules_str": world_rules_str if not skip_ref else None,
            "_referee_hard_rules_block": hard_rules_block,
        })
        if tc.sampling:
            tc.diagnostics["sampling"] = dict(tc.sampling)
        return skip_ref, ref_reason

    def _resolve_unverified_referee(
        self, hard_rules_block: str
    ) -> Tuple[str, Optional[Dict[str, Any]]]:
        """
        Decide what an unusable referee response means.

        With hard rules active the turn is blocked: silently passing would let a world's
        rules lapse exactly when the referee is unreachable. Without hard rules the
        referee only judges mechanical plausibility, so play continues and the gap is
        recorded in diagnostics instead.
        """
        tc = self.tc
        tc.diagnostics["referee_unverified"] = True
        if not (hard_rules_block or "").strip():
            return "VALID", None
        return UNVERIFIED_VERDICT, {
            "blocked": True,
            "reason": "referee_unavailable",
            "rule": "",
            "message": (
                "The rules referee could not be reached, and this world has active hard "
                "rules. The action was not resolved. Try again in a moment."
            ),
        }

    async def _referee_llm_only(self) -> None:
        """Referee LLM call only (after _prep_validation_context)."""
        tc = self.tc
        t0 = time.monotonic()
        world_rules_str = tc.diagnostics.get("_referee_world_rules_str") or ""
        hard_rules_block = tc.diagnostics.get("_referee_hard_rules_block") or ""
        val_prompt = compose_validate_prompt(
            tc.user_input,
            world_rules_str,
            tc.context["scene"],
            tc.user_tech_summary,
            user_character_label_for_prompt(tc.context),
            hard_rules_block,
        )
        raw_verdict, v_p, v_c, _ = await llm_ask(
            "referee",
            val_prompt,
            system=REF_VALIDATE_SYSTEM,
            routing_config=tc.routing_config,
            temperature=0.0,
            max_tokens=192,
        )
        tc.diagnostics["referee_llm_ms"] = int((time.monotonic() - t0) * 1000)
        stor, rv = parse_referee_verdict(raw_verdict)
        if stor == UNVERIFIED_VERDICT:
            stor, rv = self._resolve_unverified_referee(hard_rules_block)
        tc.verdict = stor
        tc.rule_violation = rv
        tc.turn_p_tokens += v_p
        tc.turn_c_tokens += v_c
        tc.diagnostics["validation_verdict"] = tc.verdict
        tc.diagnostics["validation_prompt"] = val_prompt
        tc.diagnostics["validation_raw_response"] = raw_verdict
        tc.diagnostics["validation_tokens"] = {"prompt": v_p, "completion": v_c}

    async def _stage_parallel_referee_intent(self) -> None:
        """Run referee and intent LLM calls in parallel when both are needed."""
        tc = self.tc
        skip_ref = bool((tc.diagnostics.get("referee_skip") or {}).get("skipped"))
        skip_intent, intent_reason = _should_skip_intent(tc)
        tc.diagnostics["intent_skip"] = {"skipped": skip_intent, "reason": intent_reason}

        tasks: list = []
        if not skip_ref:
            tasks.append(self._referee_llm_only())
        else:
            llm_debug.record_stage_skip("referee", (tc.diagnostics.get("referee_skip") or {}).get("reason", "skipped"))
        if not skip_intent:
            tasks.append(self._stage_llm_decision())
        elif skip_intent:
            llm_debug.record_stage_skip("intent", intent_reason)

        if tasks:
            await asyncio.gather(*tasks)

        if not skip_ref and "INVALID" in (tc.verdict or "").upper():
            tc.npc_decisions = ""
            tc.parsed_decisions = {}
            tc.npc_decisions_raw = ""
            tc.diagnostics["npc_decisions_raw"] = ""
            tc.diagnostics["npc_decisions_parsed"] = {}

    async def _stage_llm_decision(self):
        tc = self.tc
        t0 = time.monotonic()
        te = tc.context.get("token_economy") or {}
        inf = tc.context.get("inference") or {}
        api_key_ov = tc.context.get("groq_api_key_override")
        dec_max_i = int(te.get("decision_max_tokens") or 768)
        
        top_p_raw = inf.get("top_p")
        top_p_f = float(top_p_raw) if top_p_raw is not None else None
        model_s = str(inf.get("model")).strip() if inf.get("model") else None

        ask_kw = {}
        if tc.sampling:
            if tc.sampling.get("seed") is not None: ask_kw["seed"] = tc.sampling["seed"]
            if tc.sampling.get("frequency_penalty") is not None: ask_kw["frequency_penalty"] = tc.sampling["frequency_penalty"]
            if tc.sampling.get("presence_penalty") is not None: ask_kw["presence_penalty"] = tc.sampling["presence_penalty"]
            if tc.sampling.get("reasoning_effort") is not None:
                ask_kw["reasoning_effort"] = tc.sampling["reasoning_effort"]

        decision_prompt = build_decision_prompt(tc.context, tc.user_input)
        tc.diagnostics["decision_prompt"] = decision_prompt
        
        if decision_prompt.strip():
            dec_temp = float(tc.sampling.get("decision_temperature") if tc.sampling and tc.sampling.get("decision_temperature") is not None else inf.get("decision_temperature", 0.15))

            router_kw: dict = {
                "temperature": dec_temp,
                "max_tokens": dec_max_i,
                **ask_kw,
            }
            top_p_val = None
            if tc.sampling and tc.sampling.get("top_p") is not None:
                top_p_val = float(tc.sampling["top_p"])
            elif top_p_f is not None:
                top_p_val = top_p_f
            if top_p_val is not None:
                router_kw["top_p"] = top_p_val
            if model_s:
                router_kw["model"] = model_s
            if api_key_ov:
                router_kw["api_key"] = api_key_ov

            from engine.intent_plan import (
                acting_npc_specs,
                intent_structured_kwargs_v2,
                parse_intent_output_v2,
            )

            actors = acting_npc_specs(tc.context)
            router_kw.update(intent_structured_kwargs_v2(actors))
            raw, p, c, status = await llm_ask(
                "intent",
                decision_prompt,
                system=get_decision_system_prompt(),
                routing_config=tc.routing_config,
                **router_kw,
            )
            tc.turn_p_tokens += p
            tc.turn_c_tokens += c
            tc.npc_decisions_raw = raw

            try:
                parsed, parse_kind, issues = parse_intent_output_v2(raw, actors=actors)
                tc.diagnostics["intent_parse"] = parse_kind
                if issues:
                    tc.diagnostics["intent_validation"] = {"dropped": issues}
                if not parsed:
                    raise ValueError("empty intent plan")
                normalize_intent_plan(parsed)
                tc.parsed_decisions = parsed
                self._apply_npc_technique_rules(parsed)
                tc.npc_decisions = format_npc_decisions_for_narrator(parsed)
            except Exception:
                tc.diagnostics["intent_parse"] = tc.diagnostics.get("intent_parse") or "failed"
                tc.turn_events.append({"type": "system", "text": "SYSTEM WARNING: Decision Engine malformed. Defaulting to passive."})
                tc.npc_decisions = "NPCs hold their positions and observe."

        
        tc.diagnostics["npc_decisions_raw"] = tc.npc_decisions_raw
        tc.diagnostics["npc_decisions_parsed"] = tc.parsed_decisions
        tc.diagnostics["intent_llm_ms"] = int((time.monotonic() - t0) * 1000)

    def _apply_npc_technique_rules(self, parsed: dict) -> None:
        """Charge planned NPC technique uses under the player's rules.

        A use the NPC may not make is replaced with a physical abort instead of
        being silently paid for, so the narrator never dramatizes a move the
        mechanics refused. Invented Title-Case technique names that are not in
        the catalog are aborted the same way (no repertoire dumps in prose).
        """
        tc = self.tc
        from engine.technique_mechanics import (
            NPC_TECHNIQUE_ABORT_ACTION,
            claimed_named_technique,
            commit_technique_use,
            lookup_technique_entry,
            snapshot_technique_charge_state,
        )

        catalog = getattr(tc.state, "techniques_catalog", None)
        rejected: List[Dict[str, str]] = []
        from engine.intent_plan import acting_npc_specs
        from engine.combat_state import is_defeated
        from engine.context import is_session_player

        eligible_chars = [
            character
            for character in (tc.context.get("characters") or [])
            if isinstance(character, dict)
            and not is_session_player(character, tc.context)
            and not is_defeated(character)
        ]
        actor_chars = {
            spec["actor_id"].lower(): character
            for spec, character in zip(acting_npc_specs(tc.context), eligible_chars)
        }

        action_rows = (parsed or {}).get("actions") if isinstance(parsed, dict) else None
        if isinstance(action_rows, list):
            decisions = [
                (
                    str(row.get("actor_name") or row.get("actor_id") or "").strip(),
                    row,
                )
                for row in action_rows
                if isinstance(row, dict)
            ]
        else:
            decisions = [
                (str(npc_name), decision)
                for npc_name, decision in (parsed or {}).items()
                if npc_name != "environment_event" and isinstance(decision, dict)
            ]

        for npc_name, decision in decisions:
            if not npc_name:
                continue
            action = str(decision.get("action") or "").strip()
            if not action:
                continue
            actor_id = str(decision.get("actor_id") or "").strip().lower()
            npc_char = actor_chars.get(actor_id) if actor_id else None
            if npc_char is None:
                # Legacy name-keyed migration output has no actor_id.
                npc_char = get_active_character(tc.context, npc_name)
            if not npc_char:
                continue
            npc_is_combat, npc_tech = is_combat_move(action, tc.context)
            if not npc_is_combat or not npc_tech:
                claimed = claimed_named_technique(action)
                if not claimed:
                    continue
                # Invented or uncatalogued named move — abort without charging.
                if lookup_technique_entry(claimed, catalog):
                    # Catalogued but is_combat_move missed it; try charging by claim.
                    npc_tech = claimed
                else:
                    decision["action"] = NPC_TECHNIQUE_ABORT_ACTION
                    decision.pop("beat", None)
                    decision["blocked_technique"] = claimed
                    rejected.append({
                        "npc": str(npc_name),
                        "technique": claimed,
                        "reason": "unknown_technique",
                    })
                    continue

            tc.technique_charge_snapshots.append(
                (npc_char, snapshot_technique_charge_state(npc_char))
            )
            ok, blocker = commit_technique_use(
                npc_char,
                npc_tech,
                tc.state.config,
                catalog=catalog,
                turn_events=tc.turn_events,
            )
            if ok:
                continue

            decision["action"] = NPC_TECHNIQUE_ABORT_ACTION
            decision.pop("beat", None)
            decision["blocked_technique"] = npc_tech
            rejected.append({
                "npc": str(npc_name),
                "technique": str(npc_tech),
                "reason": str(blocker or "blocked"),
            })

        if rejected:
            tc.diagnostics["npc_technique_rejections"] = rejected

    async def _stage_sync_math(self):
        tc = self.tc
        _mem_sid = (tc.context.get("memory_session_id") or "").strip()
        turn_num = tc.context.get("turn_count", 0)
        defer_db_push = bool(self.defer_analyst)
        for char in tc.context["characters"]:
            sync_incapacitation_from_hp(char)
            if push_state_to_db and not defer_db_push:
                try:
                    wid = world_id_from_context(tc.context)
                except ValueError:
                    continue
                await asyncio.to_thread(
                    push_state_to_db,
                    char,
                    session_id=_mem_sid,
                    turn_number=turn_num,
                    world_id=wid,
                )

    def _apply_narration_safety_filters(self):
        tc = self.tc
        tc.final_output = suppress_defeated_dialogue(tc.final_output, tc.context)


    async def _stage_llm_narration(self):
        tc = self.tc
        te = tc.context.get("token_economy") or {}
        inf = tc.context.get("inference") or {}
        api_key_ov = tc.context.get("groq_api_key_override")
        nar_max_i = int(te.get("narration_max_tokens") or 1024)
        
        top_p_f = float(inf.get("top_p")) if inf.get("top_p") is not None else None
        model_s = str(inf.get("model")).strip() if inf.get("model") else None

        ask_kw = {}
        if tc.sampling:
            if tc.sampling.get("seed") is not None: ask_kw["seed"] = tc.sampling["seed"]
            if tc.sampling.get("frequency_penalty") is not None: ask_kw["frequency_penalty"] = tc.sampling["frequency_penalty"]
            if tc.sampling.get("presence_penalty") is not None: ask_kw["presence_penalty"] = tc.sampling["presence_penalty"]
            if tc.sampling.get("reasoning_effort") is not None:
                ask_kw["reasoning_effort"] = tc.sampling["reasoning_effort"]

        def _nar_router_kw(temp: float) -> dict:
            kw: dict = {"temperature": temp, "max_tokens": nar_max_i, **ask_kw}
            top_p_val = None
            if tc.sampling and tc.sampling.get("top_p") is not None:
                top_p_val = float(tc.sampling["top_p"])
            elif top_p_f is not None:
                top_p_val = top_p_f
            if top_p_val is not None:
                kw["top_p"] = top_p_val
            if model_s:
                kw["model"] = model_s
            if api_key_ov:
                kw["api_key"] = api_key_ov
            from engine.llm_router.structured_output import narrator_structured_kwargs

            kw.update(narrator_structured_kwargs(tc.context.get("characters") or []))
            return kw

        if "INVALID" in tc.verdict.upper():
            t_prompt = time.monotonic()
            failure_prompt = await asyncio.to_thread(
                build_prompt, tc.context, tc.user_input, tier=tc.tier
            ) + f"\n[INSTRUCTION]: The user's action is mechanically impossible. Narrate the attempt and failure only. Technical reason: {tc.verdict}"
            tc.diagnostics["narration_prompt_assembly_ms"] = int((time.monotonic() - t_prompt) * 1000)
            tc.diagnostics["prompt_build_ms"] = dict(tc.context.get("_prompt_build_ms") or {})
            tc.diagnostics["nce_intent_prefetch"] = dict(tc.context.get("_last_intent_prefetch_debug") or {})
            tc.diagnostics["nce_muted_entries"] = dict(tc.context.get("nce_muted_entries") or {})
            fail_temp = float(tc.sampling.get("failure_temperature") if tc.sampling and tc.sampling.get("failure_temperature") is not None else inf.get("failure_temperature", 0.25))

            t_llm = time.monotonic()
            tc.response, tc.status = await self._narrator_llm_call(
                failure_prompt,
                tc.context["system"],
                _nar_router_kw(fail_temp),
            )
            tc.diagnostics["narrator_llm_ms"] = int((time.monotonic() - t_llm) * 1000)
            tc.narration_prompt = failure_prompt
        else:
            few_shot = None
            force_few_shot = bool(tc.context.get("_force_narration_few_shot"))
            if force_few_shot or not te.get("skip_narration_few_shot"):
                few_shot = tc.state.examples.get(tc.tier)
                if not few_shot and tc.tier == "tier3":
                    few_shot = tc.state.examples.get("downtime")
                if force_few_shot and not few_shot:
                    few_shot = tc.state.examples.get("social") or tc.state.examples.get("downtime")
            tc.diagnostics["narration_repetition_reprime"] = force_few_shot
            t_prompt = time.monotonic()
            tc.narration_prompt = await asyncio.to_thread(
                build_prompt,
                tc.context,
                tc.user_input,
                npc_decisions=tc.npc_decisions,
                tier=tc.tier,
            )
            tc.diagnostics["narration_prompt_assembly_ms"] = int((time.monotonic() - t_prompt) * 1000)
            tc.diagnostics["injected_state"] = tc.context.get("_last_injected_state", {})
            tc.diagnostics["prompt_build_ms"] = dict(tc.context.get("_prompt_build_ms") or {})
            tc.diagnostics["nce_intent_prefetch"] = dict(tc.context.get("_last_intent_prefetch_debug") or {})
            tc.diagnostics["nce_muted_entries"] = dict(tc.context.get("nce_muted_entries") or {})

            nar_temp = float(tc.sampling.get("narration_temperature") if tc.sampling and tc.sampling.get("narration_temperature") is not None else inf.get("narration_temperature", 0.35))
            nar_kw = _nar_router_kw(nar_temp)
            use_few_shot = force_few_shot or not te.get("skip_narration_few_shot")
            # Repetition reprime needs format/pacing only. World examples.json
            # vignettes (e.g. Scott-late Sex Bob-Omb) must not override a custom
            # starting_scenario or off-roster cast.
            prefer_generic = bool(force_few_shot)
            few_shot_source = "none"
            if use_few_shot and nar_kw.get("json_schema"):
                from engine.llm_router.structured_output import narration_few_shot_from_world_entry

                converted = narration_few_shot_from_world_entry(
                    None if prefer_generic else few_shot,
                    tier=tc.tier,
                    roster=tc.context.get("characters") or [],
                    allow_generic_fallback=force_few_shot,
                    prefer_generic=prefer_generic,
                )
                if converted:
                    few_shot_source = str(converted.pop("_source", "world") or "world")
                    nar_kw["few_shot"] = converted
            elif use_few_shot and few_shot is not None and not prefer_generic:
                nar_kw["few_shot"] = few_shot
                few_shot_source = "world_raw"
            fs = nar_kw.get("few_shot")
            scenario_prev = " ".join(
                str(tc.context.get("starting_scenario") or "").split()
            ).strip()
            if len(scenario_prev) > 160:
                scenario_prev = scenario_prev[:159] + "…"
            tc.diagnostics["starting_scenario_preview"] = scenario_prev
            if isinstance(fs, dict):
                def _fs_preview(val, n=180):
                    s = " ".join(str(val or "").split()).strip()
                    return s if len(s) <= n else s[: n - 1] + "…"

                tc.diagnostics["narration_few_shot"] = {
                    "used": True,
                    "reprime": bool(force_few_shot),
                    "source": few_shot_source,
                    "input_preview": _fs_preview(fs.get("input")),
                    "output_preview": _fs_preview(fs.get("output"), 240),
                }
            else:
                tc.diagnostics["narration_few_shot"] = {
                    "used": False,
                    "reprime": bool(force_few_shot),
                    "source": few_shot_source,
                }
            t_llm = time.monotonic()
            tc.response, tc.status = await self._narrator_llm_call(
                tc.narration_prompt,
                tc.context["system"],
                nar_kw,
            )
            tc.diagnostics["narrator_llm_ms"] = int((time.monotonic() - t_llm) * 1000)

        tc.diagnostics["narration_prompt"] = tc.narration_prompt
        tc.diagnostics["raw_response"] = tc.response
        tc.diagnostics["retrieval"] = tc.context.get("_last_retrieval_debug", {})
        tc.diagnostics["nce"] = tc.context.get("_last_nce_debug", {})
        tc.diagnostics["dialogue_bank"] = tc.context.get("_last_dialogue_bank_debug", {})
        tc.diagnostics["referenced_entities"] = tc.context.get("_last_referenced_entities_debug", {})
        np = tc.narration_prompt
        tc.diagnostics["prompt_blocks"] = {
            "context_manifest": _extract_tag_block(np, "context_manifest"),
            "world_context": _extract_tag_block(np, "world_context"),
            "logic_constraints": _extract_tag_block(np, "logic_constraints"),
            "session_snapshot": _extract_tag_block(np, "session_snapshot"),
            "dynamic_entity_state": _extract_section_after(np, "[2] DYNAMIC ENTITY STATE"),
            "active_entities": _extract_tag_block(np, "active_entities"),
            "referenced_entities": _extract_tag_block(np, "referenced_entities"),
            "player_feedback": _extract_tag_block(np, "player_feedback"),
            "history": _extract_tag_block(np, "history"),
            "user_action": _extract_tag_block(np, "user_action"),
            "turn_frame": _extract_tag_block(np, "turn_frame"),
            "resolved_npc_actions": _extract_tag_block(np, "resolved_npc_actions"),
            "ensemble_examples": _extract_tag_block(np, "ensemble_examples"),
            "memory_context": _extract_tag_block(np, "memory_context"),
            "recall_context": _extract_tag_block(np, "recall_context"),
            "immediate_lore": _extract_tag_block(np, "immediate_lore"),
        }
        tc.diagnostics["memory_retrieval"] = tc.context.get("_last_memory_retrieval_debug", {})
        tc.diagnostics["recall"] = tc.context.get("_last_recall_debug", {})
        tc.diagnostics["waterfall"] = tc.context.get("_last_waterfall_debug", {})
        tc.diagnostics["prompt_budget"] = tc.context.get("_last_prompt_budget_debug", {})
        if tc.context.get("_waterfall_error"):
            tc.diagnostics["waterfall_error"] = tc.context["_waterfall_error"]

        tc.context["total_prompt_tokens"] += tc.turn_p_tokens
        tc.context["total_completion_tokens"] += tc.turn_c_tokens
        tc.diagnostics["token_totals_this_turn"] = {"prompt": tc.turn_p_tokens, "completion": tc.turn_c_tokens}
        tc.diagnostics["token_totals_session"] = {
            "prompt": tc.context["total_prompt_tokens"],
            "completion": tc.context["total_completion_tokens"],
        }
        if tc.status and tc.status.startswith("{"):
            try:
                _cache_tel = json.loads(tc.status)
                if _cache_tel.get("cache_creation_tokens") or _cache_tel.get("cache_read_tokens"):
                    tc.diagnostics["cache_telemetry"] = _cache_tel
            except Exception:
                pass

        tc.final_output, narration_parse = _extract_narration_from_response(tc.response)
        if tc.narration_document:
            from engine.narration_panels.splice import format_narration_document_as_legacy_text

            tc.final_output = format_narration_document_as_legacy_text(tc.narration_document)
            narration_parse = {
                "mode": "structured_spliced",
                "dialogue_count": len(tc.narration_document.get("dialogue") or []),
            }
        if narration_parse:
            tc.diagnostics["narration_parse"] = narration_parse

        # Hard-fail empty / provider-failed narration so we never commit a fake turn
        # or run the analyst on placeholder text.
        raw_response = str(tc.response or "").strip()
        fail_reason = None
        if isinstance(narration_parse, dict) and narration_parse.get("error") in (
            "empty_narration",
            "provider_error",
        ):
            fail_reason = str(narration_parse.get("error"))
        elif not str(tc.final_output or "").strip() or str(tc.final_output).strip() == "(No narration block returned.)":
            fail_reason = "empty_narration"
        if fail_reason:
            if fail_reason == "provider_error":
                detail = str((narration_parse or {}).get("raw") or raw_response or "")[:240]
                msg = detail if detail else (
                    "Narrator provider error. Try Regenerate, or check Models & API keys."
                )
            else:
                msg = (
                    "Narrator returned empty output. Try Regenerate, or check Models & API keys."
                )
            tc.diagnostics["narration_failed"] = {"reason": fail_reason}
            tc.result = {"error": msg, "diagnostics": tc.diagnostics}
            tc.early_exit = True
            return

        scene_update_match = re.search(
            r"<\s*scene_update\b[^>]*>(.*?)</\s*scene_update\s*>",
            tc.response,
            re.DOTALL | re.IGNORECASE,
        )
        music_mood_match = re.search(
            r"<\s*music_mood\b[^>]*>(.*?)</\s*music_mood\s*>",
            tc.response,
            re.DOTALL | re.IGNORECASE,
        )

        tc.music_mood = music_mood_match.group(1).strip() if music_mood_match else "downtime"

        if scene_update_match:
            new_scene = scene_update_match.group(1).strip()
            if new_scene and new_scene.lower() != "none":
                if str(tc.context.get("chat_mode") or "").lower() == "character_dm":
                    try:
                        from engine.dm_sandbox import maybe_mint_sandbox_location

                        maybe_mint_sandbox_location(tc.context, new_scene)
                    except Exception:
                        pass
                from engine.location_context import build_location_index, resolve_location_node

                sm = tc.context.get("state_manager")
                index = build_location_index(getattr(sm, "locations", None) or [])
                if not index:
                    tc.context["scene"] = new_scene
                    tc.turn_events.append({"type": "system", "text": f"SCENE SHIFT: {new_scene}"})
                else:
                    node = resolve_location_node(new_scene, index)
                    if node:
                        canonical = str(node.get("name") or node.get("id") or new_scene).strip()
                        tc.context["scene"] = canonical
                        tc.turn_events.append({"type": "system", "text": f"SCENE SHIFT: {canonical}"})

        tc.context["turn_count"] += 1
        tc.diagnostics["turn_count_after"] = tc.context["turn_count"]

        from engine.vitals_apply import is_allowed_narrator_ghost

        sys_command_matches = re.findall(r"\[SYS_COMMAND:\s*(.*?)\]", tc.response)
        rogue_matches = re.findall(r"(/(?:damage|heal)\s+[0-9a-zA-Z_: \-]+)", tc.response)
        pending: List[str] = []
        for cmd in list(set(sys_command_matches + rogue_matches)):
            clean_cmd = normalize_sys_command(cmd.strip(' .,"\''))
            if not is_allowed_narrator_ghost(clean_cmd):
                continue
            if clean_cmd.startswith("/damage") and " 0 " in clean_cmd:
                continue
            if re.match(r"^/stat\s+ce\s+0\s+", clean_cmd, re.I):
                continue
            if clean_cmd:
                pending.append(clean_cmd)
        tc.pending_ghost_commands = pending

        tc.final_output = re.sub(r"\[SYS_COMMAND:\s*.*?\]", "", tc.final_output)
        tc.final_output = re.sub(r"/(?:damage|heal|spawn|condition|dead)\s+[^\n<\[]+", "", tc.final_output).strip()
        tc.final_output = sanitize_kinetic_narration(tc.final_output)
        self._apply_narration_safety_filters()

        if tc.final_output and not (tc.context.get("style_sample") or "").strip():
            _sents = re.split(r"(?<=[.!?])\s+", tc.final_output.strip())
            tc.context["style_sample"] = " ".join(_sents[:3]).strip()[:1200]

    async def _stage_post_turn_sync(self):
        tc = self.tc
        from engine.encounter import clear_pending_encounter

        # The arrival has been narrated; the directive must not repeat next turn.
        clear_pending_encounter(tc.context)
        t_sync = time.monotonic()
        await self._stage_sync_math()
        tc.diagnostics["sync_math_ms"] = int((time.monotonic() - t_sync) * 1000)
        rtc_checks = tc.state.config.get("system_runtime", {}).get("post_narration_checks", {})
        from engine.context.runtime import is_session_player

        npc_chars = [
            c for c in (tc.context.get("characters") or [])
            if not is_session_player(c, tc.context)
        ]
        truth = run_post_narration_checks(tc.final_output, npc_chars, rtc_checks)
        tc.diagnostics["truth_checks"] = truth

        player_label = user_character_label_for_prompt(tc.context)
        from engine.continuation import is_continuation_turn

        if is_continuation_turn(tc.context):
            tc.panels = []
        else:
            display_line = str(tc.user_input or "").strip()
            # An OOC-only turn carries no in-character body; the renderers label
            # it from the `ooc` field instead of a sentinel inside the text.
            text = f"{player_label}: {display_line}" if display_line else f"{player_label}:"
            ua = {"type": "user_action", "text": text}
            if tc.ooc_directive:
                ua["ooc"] = tc.ooc_directive
            tc.panels = [ua]

        from engine.narration_panels import narration_to_panels, segments_to_panels

        if tc.narration_segments:
            beat_panels = segments_to_panels(tc.narration_segments)
        elif tc.narration_document:
            beat_panels = narration_to_panels(
                "",
                player_name=player_label,
                characters=tc.context.get("characters") or [],
                narration_document=tc.narration_document,
            )
        else:
            beat_panels = narration_to_panels(
                tc.final_output,
                player_name=player_label,
                characters=tc.context.get("characters") or [],
            )

        from engine.technique_mechanics import (
            player_unknown_technique_warning,
            technique_rejection_warning,
        )

        catalog = getattr(tc.state, "techniques_catalog", None)
        # Surface technique gates before prose so the soft-fail is obvious.
        unknown_player = str(tc.diagnostics.get("unknown_player_technique") or "").strip()
        if unknown_player:
            tc.panels.append({
                "type": "system",
                "subtype": "technique_rejection",
                "text": player_unknown_technique_warning(unknown_player),
            })
        for rej in tc.diagnostics.get("npc_technique_rejections") or []:
            if not isinstance(rej, dict):
                continue
            tc.panels.append({
                "type": "system",
                "subtype": "technique_rejection",
                "text": technique_rejection_warning(
                    actor=str(rej.get("npc") or "Someone"),
                    technique=str(rej.get("technique") or ""),
                    reason=str(rej.get("reason") or ""),
                    catalog=catalog if isinstance(catalog, dict) else None,
                ),
            })

        for panel in beat_panels:
            tc.panels.append(panel)

        for evt in tc.turn_events:
            if evt.get("type") == "impact" and evt.get("text"):
                tc.panels.append({"type": "impact", "text": str(evt["text"])})

        if truth.get("enabled") and not truth.get("ok"):
            bits = [f"{v.get('character', '?')}: matched {v.get('match', '')!r} (state disallows this weapon class)" for v in truth.get("violations", [])]
            tc.panels.append({"type": "system", "text": "⚠ GROUNDING CHECK: " + " | ".join(bits)})

        _update_seen_techniques(tc.user_input, tc.context)

        from engine.witness_utils import witnesses_from_context

        turn_witnesses = witnesses_from_context(tc.context)
        tc.context["_turn_witnesses"] = turn_witnesses
        set_pending_turn(
            tc.context,
            "" if is_continuation_turn(tc.context) else tc.user_input,
            tc.final_output,
            turn_number=tc.context.get("turn_count", 0),
            witnesses=turn_witnesses,
        )
        tc.diagnostics["continuation_turn"] = bool(is_continuation_turn(tc.context))

        event_log = tc.context.setdefault("event_log", [])
        turn_num = tc.context["turn_count"]
        
        if tc.is_combat:
            event_log.append({
                "turn": turn_num, "type": "technique_used", "character": tc.context["user_character"],
                "detail": tc.tech_name, "timestamp": __import__("datetime").datetime.now().isoformat()
            })
        
        for evt in tc.turn_events:
            if evt.get("type") == "impact":
                event_log.append({"turn": turn_num, "type": "combat_impact", "detail": evt["text"], "timestamp": __import__("datetime").datetime.now().isoformat()})
            elif evt.get("type") == "system" and "ummoned" in evt.get("text", "").lower():
                event_log.append({"turn": turn_num, "type": "spawn", "detail": evt["text"], "timestamp": __import__("datetime").datetime.now().isoformat()})

        if truth.get("enabled") and not truth.get("ok"):
            ts = __import__("datetime").datetime.now().isoformat()
            for v in truth.get("violations", []):
                event_log.append({"turn": turn_num, "type": "truth_violation", "detail": f"{v.get('type', 'check')} — {v.get('character', '?')}: {v.get('match', '')}", "timestamp": ts})

        tc.context["event_log"] = event_log[-500:]

        _mem_sid = (tc.context.get("memory_session_id") or "").strip()
        mem_isolated = bool(tc.context.get("memory_isolated"))
        enable_strict_analyst_runtime(tc.context)
        systems = tc.context.get("systems") or {}
        memory_enabled = systems.get("memory", True) is not False
        is_character_dm = str(tc.context.get("chat_mode") or "").lower() == "character_dm"
        run_sandbox_only_analyst = mem_isolated and is_character_dm

        fast_path_eligible = bool(
            (tc.diagnostics.get("fast_path") or {}).get("eligible")
        )
        material_hit, material_reason = _turn_has_material_state_signal(
            user_input=tc.user_input,
            narration=tc.final_output,
            context=tc.context,
            diagnostics={
                **tc.diagnostics,
                "npc_decisions": tc.npc_decisions,
                "turn_events": tc.turn_events,
                "pending_ghost_commands": tc.pending_ghost_commands,
            },
        )
        tc.diagnostics["analyst_material"] = {
            "hit": material_hit,
            "reason": material_reason,
        }
        skip_analyst, analyst_reason = _should_skip_analyst(
            systems,
            fast_path_eligible=fast_path_eligible,
            material_change=material_hit,
        )
        tc.diagnostics["analyst_skip"] = {"skipped": skip_analyst, "reason": analyst_reason}
        ref_skip = (tc.diagnostics.get("referee_skip") or {}).get("skipped", False)
        intent_skip = (tc.diagnostics.get("intent_skip") or {}).get("skipped", True)
        tc.diagnostics["llm_stages"] = {
            "referee": not ref_skip,
            "intent": not intent_skip,
            "narrator": True,
            "analyst": not skip_analyst,
        }
        tc.diagnostics["turn_tokens"] = {
            "prompt": tc.turn_p_tokens,
            "completion": tc.turn_c_tokens,
            "total": tc.turn_p_tokens + tc.turn_c_tokens,
        }

        analyst_runnable = (
            execute_analyst_pipeline
            and memory_enabled
            and not skip_analyst
            and ((_mem_sid and not mem_isolated) or run_sandbox_only_analyst)
        )
        if analyst_runnable and self.defer_analyst:
            tc.diagnostics["analyst_pipeline"] = {
                "deferred": True,
                "reason": "queued_background",
            }
            tc.diagnostics["agenda_tick"] = []
            intent_block = (tc.npc_decisions or "").strip()
            player_label = user_character_label_for_prompt(tc.context)
            from engine.message_format import format_analyst_turn_message

            defer_msg = format_analyst_turn_message(
                player_label,
                tc.user_input,
                tc.final_output,
                intent_plan=intent_block,
            )
            tc.diagnostics["_deferred_analyst_payload"] = {
                "memory_session_id": _mem_sid,
                "run_sandbox_only": bool(run_sandbox_only_analyst),
                "is_character_dm": bool(is_character_dm),
                "routing_config": tc.routing_config,
                "turn": int(tc.context.get("turn_count") or 0),
                "message": defer_msg,
                "intent_plan": intent_block,
                "pending_ghost_commands": list(tc.pending_ghost_commands or []),
            }
            tc.diagnostics["vitals_applied"] = {}
            tc.diagnostics["ghost_fallback_applied"] = []
        elif analyst_runnable:
            intent_block = (tc.npc_decisions or "").strip()
            player_label = user_character_label_for_prompt(tc.context)
            from engine.message_format import format_analyst_turn_message

            combined_message = format_analyst_turn_message(
                player_label,
                tc.user_input,
                tc.final_output,
                intent_plan=intent_block,
            )
            _routing_cfg = tc.routing_config
            _analyst_usage: Dict[str, Any] = {}
            _routed_ask_fn = make_analyst_ask_fns(_routing_cfg, usage=_analyst_usage)
            _classifier_ask_fn = make_classifier_ask_fns(_routing_cfg, usage=_analyst_usage)
            analyst_out: Dict[str, Any] = {}
            try:
                analyst_out = execute_analyst_pipeline(
                    combined_message,
                    tc.context,
                    _routed_ask_fn,
                    classifier_ask_fn=_classifier_ask_fn,
                    persist_changes=True,
                    intent_plan=intent_block,
                    turn_events=tc.turn_events,
                )
                tc.diagnostics["analyst_pipeline"] = analyst_out
                apply_classification_to_diagnostics(tc.diagnostics, analyst_out)
                if is_character_dm:
                    try:
                        from engine.dm_sandbox import maybe_mint_sandbox_location, maybe_promote_sandbox_lore

                        tc.diagnostics["sandbox_lore"] = maybe_promote_sandbox_lore(
                            tc.context, list(analyst_out.get("extractions") or [])
                        )
                        scene_label = str(tc.context.get("scene") or "").strip()
                        if scene_label:
                            maybe_mint_sandbox_location(tc.context, scene_label)
                    except Exception as ex:
                        tc.diagnostics["sandbox_lore"] = {"error": str(ex)}
            except Exception as e:
                tc.diagnostics["analyst_pipeline"] = {"error": str(e)}

            if _analyst_usage:
                tc.diagnostics["analyst_tokens"] = _analyst_usage
                tc.turn_p_tokens += int(_analyst_usage.get("prompt_tokens") or 0)
                tc.turn_c_tokens += int(_analyst_usage.get("completion_tokens") or 0)

            from engine.ese_apply import apply_ghost_commands_after_analyst

            vitals_map: Dict[str, set] = {}
            for ent, kinds in (analyst_out.get("vitals_applied") or {}).items():
                vitals_map[str(ent).strip().lower()] = set(kinds)
            ghost_applied, vitals_map = apply_ghost_commands_after_analyst(
                tc.pending_ghost_commands or [],
                tc.context,
                vitals_map,
                turn_events=tc.turn_events,
            )
            tc.diagnostics["vitals_applied"] = {k: sorted(v) for k, v in vitals_map.items()}
            tc.diagnostics["ghost_fallback_applied"] = ghost_applied

            if tick_agendas and not run_sandbox_only_analyst:
                tc.diagnostics["agenda_tick"] = tick_agendas(_mem_sid, tc.context, tc.ask)
            else:
                tc.diagnostics["agenda_tick"] = []
        else:
            tc.diagnostics["analyst_pipeline"] = {"skipped": True}
            tc.diagnostics["agenda_tick"] = []
            llm_debug.record_stage_skip("analyst", analyst_reason)
            ghost_applied: List[str] = []
            for cmd in tc.pending_ghost_commands or []:
                handle_command(cmd, tc.context, tc.turn_events)
                ghost_applied.append(cmd)
            tc.diagnostics["vitals_applied"] = {}
            tc.diagnostics["ghost_fallback_applied"] = ghost_applied

        tc.diagnostics["turn_rail"] = build_turn_rail(tc.diagnostics)

        for char in tc.context["characters"]:
            cds = char["state"].get("cooldowns", {})
            for tech in list(cds.keys()):
                cds[tech] -= 1
                if cds[tech] <= 0: del cds[tech]

            statuses = char["state"].get("status_effects", {})
            from engine.status_mechanics import tick_character_statuses
            if isinstance(statuses, dict) and statuses:
                tick_events = tick_character_statuses(char)
                for text in tick_events:
                    tc.turn_events.append({"type": "system", "text": text})
            
            if push_state_to_db and not mem_isolated:
                await asyncio.to_thread(
                    push_state_to_db,
                    char,
                    session_id=_mem_sid,
                    turn_number=tc.context.get("turn_count"),
                    world_id=world_id_from_context(tc.context),
                )

        if advance_world_time:
            await asyncio.to_thread(advance_world_time, 1)

        tc.context["_feedback_snapshot"] = {"user_input": tc.user_input, "narration_text": tc.final_output}

        before_time = dict(tc.context.get("chrono") or {})
        after_time = advance_chrono(tc.context, turns=1)
        # Explicit skips belong on live context now — deferred analyst is too late
        # for the HUD (UI often stops polling before Gemini extract finishes).
        try:
            from engine.analyst import apply_explicit_time_skip_to_context

            skip_info = apply_explicit_time_skip_to_context(
                tc.context,
                user_input=tc.user_input,
                narration=tc.final_output,
            )
            if skip_info:
                tc.diagnostics["explicit_time_skip"] = skip_info
                after_time = dict(tc.context.get("chrono") or {})
        except Exception as ex:
            tc.diagnostics["explicit_time_skip"] = {"error": str(ex)}
        try:
            from engine.location_context import apply_explicit_location_move

            loc_info = apply_explicit_location_move(
                tc.context,
                user_input=tc.user_input,
                narration=tc.final_output,
            )
            if loc_info:
                tc.diagnostics["explicit_location_move"] = loc_info
                tc.turn_events.append(
                    {"type": "system", "text": f"Location: {loc_info.get('label')}"}
                )
        except Exception as ex:
            existing = tc.diagnostics.get("explicit_location_move")
            if not isinstance(existing, dict) or existing.get("label"):
                pass
            else:
                tc.diagnostics["explicit_location_move"] = {"error": str(ex)}
        use_time = should_surface_time(tc.user_input, tc.npc_decisions, tc.final_output)
        tc.diagnostics["chrono"] = {"used_in_turn": use_time, "before": before_time, "after": dict(after_time or {})}
        
        if use_time or tc.diagnostics.get("explicit_time_skip"):
            hh = int((after_time or {}).get("minutes", 0)) // 60
            mm = int((after_time or {}).get("minutes", 0)) % 60
            tc.turn_events.append({"type": "system", "text": f"Clock: Day {(after_time or {}).get('day', 1)}, {hh:02d}:{mm:02d}"})

        tc.result = {
            "scene": tc.context["scene"],
            "panels": tc.panels,
            "narration_text": tc.final_output,
            "characters": tc.context["characters"],
            "world_state": tc.context["world_state"],
            "music_mood": tc.music_mood,
            "api_status": tc.status if tc.status else "ACTIVE",
            "tokens": f"{tc.turn_p_tokens} P / {tc.turn_c_tokens} C",
            "turn_count": tc.context["turn_count"],
            "event_log": tc.context.get("event_log", []),
            "diagnostics": tc.diagnostics,
            "chrono": tc.context.get("chrono", {}),
            "global_inventory": tc.context.get("global_inventory", []),
        }

    async def run(self):
        llm_debug.begin_turn_log()
        self.tc.diagnostics["systems"] = dict(self.tc.context.get("systems") or {})
        try:
            from engine.model_config import load_routing_mode

            self.tc.diagnostics["routing_mode"] = load_routing_mode()
        except Exception:
            self.tc.diagnostics["routing_mode"] = "cloud"
        if self.tc.context.get("chat_mode"):
            self.tc.diagnostics["chat_mode"] = self.tc.context.get("chat_mode")
        stage_timing_ms: Dict[str, int] = {}
        t_pipeline = time.monotonic()
        try:
            t0 = time.monotonic()
            await self._stage_preflight_commands()
            stage_timing_ms["preflight_ms"] = int((time.monotonic() - t0) * 1000)
            if self.tc.early_exit:
                self.tc.diagnostics["stage_timing_ms"] = stage_timing_ms
                return self.tc.result

            from engine.turn_history import ingest_player_turn
            from engine.continuation import is_continuation_turn

            raw_in = str(self.tc.raw_user_input or self.tc.user_input or "")
            mech_cmd = raw_in.startswith("/") and not is_narration_slash_prefix(raw_in)
            if (
                not mech_cmd
                and not is_continuation_turn(self.tc.context)
                and str(self.tc.user_input or "").strip()
            ):
                self.tc.diagnostics["player_turn_ingest"] = ingest_player_turn(self.tc.user_input)
            elif self.tc.ooc_directive and not str(self.tc.user_input or "").strip():
                # OOC-only turn: no IC history row (directive is prompt-only).
                self.tc.diagnostics["player_turn_ingest"] = {"role": "player", "content": "", "ooc_only": True}

            fast_path, fast_reason = _is_fast_path_eligible(self.tc.user_input)
            self.tc.diagnostics["fast_path"] = {"eligible": fast_path, "reason": fast_reason}

            if fast_path:
                self.tc.diagnostics["classifier"] = {
                    "state_relevant": False,
                    "confidence": 1.0,
                    "categories": [],
                    "skipped": True,
                    "reason": fast_reason,
                }
                self.tc.context["_fast_path"] = {"eligible": True, "reason": fast_reason}
            else:
                self.tc.context.pop("_fast_path", None)

            t0 = time.monotonic()
            await self._stage_combat_math()
            stage_timing_ms["combat_math_ms"] = int((time.monotonic() - t0) * 1000)
            if self.tc.early_exit:
                self.tc.diagnostics["stage_timing_ms"] = stage_timing_ms
                return self.tc.result

            # DPR before occupancy so a kinetic first-strike blocks travel inject
            # without waiting for analyst-set combat_active.
            self.tc.tier = _apply_dpr_to_context(self.tc)["tier"]

            t0 = time.monotonic()
            await self._stage_occupancy_encounter()
            stage_timing_ms["encounter_ms"] = int((time.monotonic() - t0) * 1000)

            t0 = time.monotonic()
            await self._prep_validation_context()
            stage_timing_ms["validation_prep_ms"] = int((time.monotonic() - t0) * 1000)
            if self.tc.early_exit:
                self.tc.diagnostics["stage_timing_ms"] = stage_timing_ms
                return self.tc.result

            t0 = time.monotonic()
            await self._stage_parallel_referee_intent()
            stage_timing_ms["pre_narration_llm_ms"] = int((time.monotonic() - t0) * 1000)
            stage_timing_ms["referee_ms"] = int(self.tc.diagnostics.get("referee_llm_ms") or 0)
            stage_timing_ms["intent_ms"] = int(self.tc.diagnostics.get("intent_llm_ms") or 0)
            if self.tc.early_exit:
                self.tc.diagnostics["stage_timing_ms"] = stage_timing_ms
                return self.tc.result
            if self.tc.rule_violation:
                self.tc.result = self._build_rule_blocked_turn()
                self.tc.diagnostics["stage_timing_ms"] = stage_timing_ms
                return self.tc.result

            t0 = time.monotonic()
            self.tc.context["_parsed_intent"] = self.tc.parsed_decisions
            await self._stage_llm_narration()
            stage_timing_ms["narration_ms"] = int((time.monotonic() - t0) * 1000)
            stage_timing_ms["prompt_assembly_ms"] = int(self.tc.diagnostics.get("narration_prompt_assembly_ms") or 0)
            stage_timing_ms["narrator_llm_ms"] = int(self.tc.diagnostics.get("narrator_llm_ms") or 0)
            if self.tc.early_exit:
                self.tc.diagnostics["stage_timing_ms"] = stage_timing_ms
                return self.tc.result

            t0 = time.monotonic()
            await self._stage_post_turn_sync()
            stage_timing_ms["post_turn_ms"] = int((time.monotonic() - t0) * 1000)
            stage_timing_ms["sync_math_ms"] = int(self.tc.diagnostics.get("sync_math_ms") or 0)
            stage_timing_ms["total_ms"] = int((time.monotonic() - t_pipeline) * 1000)
            self.tc.diagnostics["stage_timing_ms"] = stage_timing_ms
            return self.tc.result

        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            print(f"[PIPELINE] [ERROR] Turn failed:\n{tb}")
            return {
                "error": f"Pipeline error: {type(e).__name__}",
                "diagnostics": {
                    "error_type": type(e).__name__,
                    "llm_raw_responses": self.tc.diagnostics.get("llm_raw_responses", []),
                },
            }
        finally:
            from engine.continuation import end_continuation_turn

            end_continuation_turn(self.tc.context)
            log = llm_debug.end_turn_log()
            if log:
                self.tc.diagnostics["llm_raw_responses"] = log
                self.tc.diagnostics["llm_routes"] = llm_debug.summarize_llm_routes(log)
            try:
                from engine.turn_console import log_turn_console

                res = self.tc.result if isinstance(self.tc.result, dict) else {}
                log_turn_console(
                    user_input=self.tc.user_input,
                    narration=str(
                        (res.get("narration_text") if res else None)
                        or self.tc.final_output
                        or ""
                    ),
                    diagnostics=self.tc.diagnostics,
                    result=res,
                )
            except Exception:
                logger.exception("turn console dump failed")
