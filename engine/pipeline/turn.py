import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from engine.analyst import execute_analyst_pipeline
from engine.chat import (
    _build_referee_world_context,
    get_engine,
    handle_command,
    is_narration_slash_prefix,
)
from engine.context import (
    build_decision_prompt,
    build_prompt,
    compile_system_prompt,
    get_active_character,
    get_decision_system_prompt,
)
from engine.llm_router import (
    ask as llm_ask,
    ask_stream as llm_ask_stream,
    make_analyst_ask_fns,
    make_classifier_ask_fns,
)
from engine.memory_store import get_entity_id_by_name, world_id_from_context
from engine.model_config import get_routing_config
from engine.state_manager import StateManager
from engine import llm_debug
from engine.pipeline.dpr import (
    _apply_dpr_to_context,
    _is_fast_path_eligible,
)

logger = logging.getLogger(__name__)


def begin_turn_receipt_hygiene(context: Any) -> None:
    """Drop the previous beat's witness pin and place receipt.

    A failure while dropping the pin must not leave the place receipt behind.
    If the receipt helper fails, the receipt key is still removed.
    """
    try:
        context.pop("_turn_witnesses", None)
    except Exception:
        pass
    try:
        context.pop("_turn_vitals_committed", None)
    except Exception:
        pass
    try:
        from engine.location.travel import clear_scene_move_receipt

        clear_scene_move_receipt(context)
    except Exception:
        if isinstance(context, dict):
            context.pop("_scene_move", None)
            return
        logger.exception("scene move receipt was not cleared")
        raise


@dataclass
class TurnContextState:
    user_input: str
    context: Dict[str, Any]
    sampling: Optional[Dict[str, Any]] = None
    turn_events: List[Dict[str, Any]] = field(default_factory=list)
    roll_forced: bool = False
    roll_level: str = ""
    diagnostics: Dict[str, Any] = field(default_factory=dict)
    panels: List[Dict[str, Any]] = field(default_factory=list)
    early_exit: bool = False
    result: Optional[Dict[str, Any]] = None
    
    state: Any = None
    ask: Any = None
    turn_p_tokens: int = 0
    turn_c_tokens: int = 0
    
    is_combat: bool = False
    tech_name: str = ""
    tech_by_command: bool = False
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


def derive_music_mood(context: Optional[Dict[str, Any]]) -> str:
    """Deterministic BGM mood from live combat/DPR flags (not narrator output)."""
    ctx = context or {}
    mode = str(ctx.get("_dpr_mode") or "").lower()
    if bool(ctx.get("combat_active")) or mode == "combat":
        return "combat"
    if mode == "social":
        return "social"
    return "downtime"


def _rules_world_entity_id(tc: TurnContextState) -> Optional[int]:
    ctx = tc.context
    if bool(ctx.get("standalone")):
        return None
    wn = (getattr(tc.state, "world_name", "") or "").strip().lower()
    if not wn or wn == "standalone":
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


# Mixins import ``_rules_*`` from this module; load them after those helpers exist.
from engine.pipeline.turn_combat import CombatStages
from engine.pipeline.turn_narration_stage import NarrationStages
from engine.pipeline.turn_post_sync import PostSyncStages
from engine.pipeline.turn_referee_intent import RefereeStages


class TurnPipeline(CombatStages, RefereeStages, NarrationStages, PostSyncStages):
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
                if s in {"ashfall_crossing", "standalone", "testing"}: world_hint = s
            if not world_hint:
                world_hint = "standalone" if bool(context.get("standalone")) else "ashfall_crossing"
            if StateManager is None:
                raise Exception("State manager unavailable for turn processing.")
            state = StateManager(world_name=world_hint)
            if bool(context.get("standalone")):
                state.world_rules = {}
        ask, _validate = get_engine(context)

        try:
            routing_config = get_routing_config()
        except Exception:
            routing_config = None

        self.tc = TurnContextState(
            user_input=user_input,
            context=context,
            sampling=sampling if isinstance(sampling, dict) else None,
            ask=ask,
            state=state,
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
        from engine.skill_rolls import split_roll_command

        tc.user_input, tc.roll_forced, tc.roll_level = split_roll_command(tc.user_input)
        # Taken off the context here, so a saved take never carries it forward.
        redo = tc.context.pop("_redo", None)
        tc.context.pop("_replaced_take", None)
        if redo:
            tc.context["_player_ooc"] = "\n".join(filter(None, (ooc, redo["note"])))
            tc.context["_replaced_take"] = redo["replaces"]
            tc.diagnostics["redo_note"] = redo["note"]

    async def _emit_play_stream_phase(self, phase: str, message: str = "") -> None:
        if self.stream_events is None:
            return
        payload = {"phase": str(phase or "").strip() or "preparing"}
        msg = str(message or "").strip()
        if msg:
            payload["message"] = msg
        await self._emit_stream_event("stream_phase", **payload)

    async def run(self):
        llm_debug.begin_turn_log()
        # Prior-turn pin must not latch witnesses onto this beat's stamp.
        # A quiet beat must not republish the last place receipt.
        begin_turn_receipt_hygiene(self.tc.context)
        try:
            self.tc.context["_turn_user_input"] = str(
                self.tc.raw_user_input or self.tc.user_input or ""
            )
        except Exception:
            pass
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

            await self._emit_play_stream_phase("preparing", "Preparing turn…")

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
            # without waiting for a deferred analyst combat flag.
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

            await self._emit_play_stream_phase("referee", "Resolving action…")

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

            from engine.scene_plan import apply_scene_plan, scene_plan_enabled

            if scene_plan_enabled(self.tc.context):
                await self._emit_play_stream_phase("planning", "Planning the beat…")
            apply_scene_plan(self.tc.context)
            plan_text = str(self.tc.context.get("_scene_plan") or "").strip()
            if plan_text:
                self.tc.diagnostics["scene_plan"] = True

            from engine.skill_rolls import ROLL_KEY, roll_line

            rolled = roll_line(self.tc.context.get(ROLL_KEY))
            await self._emit_play_stream_phase("narrator", rolled or "Composing scene…")

            from engine.extensions.host import dispatch_turn, narration_accepted

            dispatch_turn("before_generation", self.tc.context)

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
            result = self.tc.result if isinstance(self.tc.result, dict) else None
            if narration_accepted(
                early_exit=bool(self.tc.early_exit),
                final_output=str(self.tc.final_output or ""),
                result=result,
            ):
                dispatch_turn("narration_done", self.tc.context)
            return self.tc.result

        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            print(f"[PIPELINE] [ERROR] Turn failed:\n{tb}")
            detail = str(e).strip().replace("\n", " ")
            if len(detail) > 300:
                detail = detail[:299].rstrip() + "…"
            label = f"{type(e).__name__}: {detail}" if detail else type(e).__name__
            return {
                "error": f"Pipeline error: {label}",
                "diagnostics": {
                    "error_type": type(e).__name__,
                    "error_message": detail,
                    "llm_raw_responses": self.tc.diagnostics.get("llm_raw_responses", []),
                },
            }
        finally:
            self.tc.context.pop("_replaced_take", None)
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
