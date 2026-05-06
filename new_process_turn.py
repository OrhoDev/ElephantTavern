from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import json
import re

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

def _stage_preflight_commands(tc: TurnContextState):
    if tc.user_input.startswith("/"):
        cmd_events = []
        handle_command(tc.user_input, tc.context, cmd_events)
        panels = list(cmd_events) if cmd_events else [{"type": "system", "text": "Command executed (no output)."}]
        tc.result = {
            "scene": tc.context["scene"],
            "panels": panels,
            "characters": tc.context["characters"],
            "world_state": tc.context["world_state"],
            "diagnostics": {
                "command_mode": True,
                "command_input": tc.user_input,
                "turn_count_before": tc.context.get("turn_count", 0),
            },
        }
        tc.early_exit = True

def _stage_combat_math(tc: TurnContextState):
    math_cfg = tc.state.config.get("system_math", {})
    e_name = math_cfg.get("energy_stat", "MP")

    is_combat, tech_name = is_combat_move(tc.user_input, tc.context)
    tc.is_combat = is_combat
    tc.tech_name = tech_name

    if is_combat:
        active_char = get_active_character(tc.context, tc.context['user_character'])
        if active_char is None:
            tc.result = {"error": f"Character '{tc.context['user_character']}' not found in scene."}
            tc.early_exit = True; return
            
        if not is_technique_allowed(tech_name, active_char):
            tc.result = {"error": f"ACCESS DENIED. {active_char['name']} has not unlocked '{tech_name}'."}
            tc.early_exit = True; return

        cost, cd = calculate_tech_cost(tech_name, active_char, tc.state.config)
        cooldowns = active_char["state"].setdefault("cooldowns", {})
        stats = active_char["state"].setdefault("stats", {"energy": 0})
        current_statuses = active_char["state"].get("status_effects", {})
        blockers = ["stunned", "burnout", "paralyzed", "unconscious", "frozen", "incapacitated"]
        active_blockers = [s for s in current_statuses if s.lower() in blockers]

        if active_blockers:
            tc.result = {"error": f"ACCESS DENIED. {active_char['name']} is {active_blockers[0]} and cannot act."}
            tc.early_exit = True; return

        if cooldowns.get(tech_name, 0) > 0:
            tc.result = {"error": f"ACCESS DENIED. '{tech_name}' is on cooldown for {cooldowns[tech_name]} more turns."}
            tc.early_exit = True; return
            
        if stats["energy"] < cost:
            tc.result = {"error": f"ACCESS DENIED. '{tech_name}' requires {cost} {e_name}. You only have {stats['energy']}."}
            tc.early_exit = True; return
            
        stats["energy"] -= cost
        if cd > 0:
            cooldowns[tech_name] = cd

def _stage_llm_validation(tc: TurnContextState):
    tc.context.setdefault("total_prompt_tokens", 0)
    tc.context.setdefault("total_completion_tokens", 0)

    user_char_val = get_active_character(tc.context, tc.context['user_character'])
    if user_char_val:
        user_techs = user_char_val.get("base_techniques",[]) + user_char_val.get("state", {}).get("unlocked_techniques",[])
        tc.user_tech_summary = ", ".join(user_techs) if user_techs else "Basic Melee"
    else:
        tc.user_tech_summary = "None"
        
    world_rules_str = _build_validation_rules(tc.state, tc.context["scene"], tc.user_input)
    te = tc.context.get("token_economy") or {}

    if te.get("skip_validation_llm"):
        tc.verdict, v_p, v_c, _ = "VALID", 0, 0, ""
    else:
        tc.verdict, v_p, v_c, _ = tc.validate(
            tc.user_input,
            world_rules_str,
            tc.context["scene"],
            tc.user_tech_summary,
            tc.context.get("user_character") or "",
        )
    tc.turn_p_tokens += v_p
    tc.turn_c_tokens += v_c

    tc.tier = _detect_tier(tc.user_input, tc.context)
    tc.context["system"] = prepend_style_reference(
        compile_system_prompt(tc.tier, user_character_label_for_prompt(tc.context), te),
        tc.context.get("style_sample") or "",
    )

    tc.diagnostics.update({
        "command_mode": False,
        "user_input": tc.user_input,
        "tier": tc.tier,
        "validation_verdict": tc.verdict,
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
    })
    if tc.sampling:
        tc.diagnostics["sampling"] = dict(tc.sampling)

def _stage_llm_decision(tc: TurnContextState):
    if "INVALID" in tc.verdict.upper():
        return
        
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

    decision_prompt = build_decision_prompt(tc.context, tc.user_input)
    tc.diagnostics["decision_prompt"] = decision_prompt
    
    if decision_prompt.strip():
        dec_temp = float(tc.sampling.get("decision_temperature") if tc.sampling and tc.sampling.get("decision_temperature") is not None else inf.get("decision_temperature", 0.15))
        
        raw, p, c, status = tc.ask(
            decision_prompt,
            SYSTEM_PROMPTS["decision"],
            temperature=dec_temp,
            max_tokens=dec_max_i,
            top_p=top_p_f,
            model=model_s,
            api_key=api_key_ov,
            **ask_kw,
        )
        tc.turn_p_tokens += p; tc.turn_c_tokens += c
        tc.npc_decisions_raw = raw
        
        try:
            parsed = clean_json_output(raw)
            if not parsed: raise ValueError()
            tc.parsed_decisions = parsed
            tc.npc_decisions = json.dumps(parsed, indent=2)
            
            for npc_name, decision in parsed.items():
                if npc_name == "environment_event": continue
                npc_char = get_active_character(tc.context, npc_name)
                if npc_char and "action" in decision:
                    npc_is_combat, npc_tech = is_combat_move(decision["action"], tc.context)
                    if npc_is_combat and npc_tech:
                        cost, cd = calculate_tech_cost(npc_tech, npc_char, tc.state.config)
                        npc_char["state"]["stats"]["energy"] -= cost
                        if cd > 0:
                            npc_char["state"]["cooldowns"][npc_tech] = cd
        except:
            tc.turn_events.append({"type": "system", "text": "SYSTEM WARNING: Decision Engine malformed. Defaulting to passive."})
            tc.npc_decisions = "NPCs hold their positions and observe."
    
    tc.diagnostics["npc_decisions_raw"] = tc.npc_decisions_raw
    tc.diagnostics["npc_decisions_parsed"] = tc.parsed_decisions

def _stage_llm_narration(tc: TurnContextState):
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

    if "INVALID" in tc.verdict.upper():
        failure_prompt = build_prompt(tc.context, tc.user_input, tier=tc.tier) + f"\n[INSTRUCTION]: The user's action is mechanically impossible. Narrate the attempt and failure only. Technical reason: {tc.verdict}"
        fail_temp = float(tc.sampling.get("failure_temperature") if tc.sampling and tc.sampling.get("failure_temperature") is not None else inf.get("failure_temperature", 0.25))
        
        tc.response, p, c, tc.status = tc.ask(
            failure_prompt,
            tc.context["system"],
            temperature=fail_temp,
            max_tokens=nar_max_i,
            top_p=top_p_f,
            model=model_s,
            api_key=api_key_ov,
            **ask_kw,
        )
        tc.turn_p_tokens += p; tc.turn_c_tokens += c
        tc.narration_prompt = failure_prompt
    else:
        few_shot = None
        if not te.get("skip_narration_few_shot"):
            few_shot = tc.state.examples.get(tc.tier)
            if not few_shot and tc.tier == "tier3":
                few_shot = tc.state.examples.get("downtime")
        tc.narration_prompt = build_prompt(tc.context, tc.user_input, npc_decisions=tc.npc_decisions, tier=tc.tier)
        
        nar_temp = float(tc.sampling.get("narration_temperature") if tc.sampling and tc.sampling.get("narration_temperature") is not None else inf.get("narration_temperature", 0.35))
        tc.response, p, c, tc.status = tc.ask(
            tc.narration_prompt,
            tc.context["system"],
            few_shot=few_shot,
            temperature=nar_temp,
            max_tokens=nar_max_i,
            top_p=top_p_f,
            model=model_s,
            api_key=api_key_ov,
            **ask_kw,
        )
        tc.turn_p_tokens += p; tc.turn_c_tokens += c

    tc.diagnostics["narration_prompt"] = tc.narration_prompt
    tc.diagnostics["raw_response"] = tc.response
    tc.diagnostics["retrieval"] = tc.context.get("_last_retrieval_debug", {})
    tc.diagnostics["dialogue_bank"] = tc.context.get("_last_dialogue_bank_debug", {})
    np = tc.narration_prompt
    tc.diagnostics["prompt_blocks"] = {
        "context_manifest": _extract_tag_block(np, "context_manifest"),
        "world_context": _extract_tag_block(np, "world_context"),
        "logic_constraints": _extract_tag_block(np, "logic_constraints"),
        "session_snapshot": _extract_tag_block(np, "session_snapshot"),
        "current_state": _extract_tag_block(np, "session_snapshot") or _extract_tag_block(np, "current_state"),
        "active_entities": _extract_tag_block(np, "active_entities"),
        "player_feedback": _extract_tag_block(np, "player_feedback"),
        "history": _extract_tag_block(np, "history"),
        "user_action": _extract_tag_block(np, "user_action"),
        "turn_frame": _extract_tag_block(np, "turn_frame"),
        "resolved_npc_actions": _extract_tag_block(np, "resolved_npc_actions"),
        "ensemble_examples": _extract_tag_block(np, "ensemble_examples"),
        "memory_context": _extract_tag_block(np, "memory_context"),
    }
    tc.diagnostics["memory_retrieval"] = tc.context.get("_last_memory_retrieval_debug", {})

    print("\n" + "="*50)
    print("--- [RAW AI RESPONSE] ---")
    print(tc.response)
    print("="*50 + "\n")

    tc.context["total_prompt_tokens"] += tc.turn_p_tokens
    tc.context["total_completion_tokens"] += tc.turn_c_tokens
    tc.diagnostics["token_totals_this_turn"] = {"prompt": tc.turn_p_tokens, "completion": tc.turn_c_tokens}
    tc.diagnostics["token_totals_session"] = {
        "prompt": tc.context["total_prompt_tokens"],
        "completion": tc.context["total_completion_tokens"],
    }

    narration_match = re.search(r"<narration>(.*?)</narration>", tc.response, re.DOTALL)
    world_update_match = re.search(r"<world_update>(.*?)</world_update>", tc.response, re.DOTALL)
    scene_update_match = re.search(r"<scene_update>(.*?)</scene_update>", tc.response, re.DOTALL)
    music_mood_match = re.search(r"<music_mood>(.*?)</music_mood>", tc.response, re.DOTALL)

    tc.music_mood = music_mood_match.group(1).strip() if music_mood_match else "downtime"

    if scene_update_match:
        new_scene = scene_update_match.group(1).strip()
        if new_scene and new_scene.lower() != "none":
            tc.context["scene"] = new_scene
            tc.turn_events.append({"type": "system", "text": f"SCENE SHIFT: {new_scene}"})

    if world_update_match:
        world_update_raw = world_update_match.group(1).strip()
        if world_update_raw and world_update_raw.lower() != "none":
            tc.context["world_state"] = (tc.context["world_state"] + "\n" + world_update_raw).strip()
            for update in re.split(r'[\n.]', world_update_raw):
                if ":" in update:
                    parts = update.split(":", 1)
                    char_name = parts[0].strip()
                    new_condition = parts[1].strip()
                    if char_name and len(new_condition) > 1: 
                        target_char = get_active_character(tc.context, char_name)
                        if target_char and new_condition not in target_char["state"].setdefault("conditions", []):
                            target_char["state"]["conditions"].append(new_condition)

    tc.context["turn_count"] += 1
    tc.diagnostics["turn_count_after"] = tc.context["turn_count"]

    sys_command_matches = re.findall(r"\[SYS_COMMAND:\s*(.*?)\]", tc.response)
    rogue_matches = re.findall(r"(/(?:damage|heal|spawn|condition|dead)\s+[0-9a-zA-Z_: \-]+)", tc.response)
    all_commands = list(set(sys_command_matches + rogue_matches))
    
    if all_commands:
        for cmd in all_commands:
            clean_cmd = cmd.strip(' .,"\'')
            if clean_cmd.startswith("/damage") and " 0 " in clean_cmd:
                continue
            handle_command(clean_cmd, tc.context, tc.turn_events)

    tc.final_output = narration_match.group(1).strip() if narration_match else "(No narration block returned.)"
    tc.final_output = re.sub(r"\[SYS_COMMAND:\s*.*?\]", "", tc.final_output)
    tc.final_output = re.sub(r"/(?:damage|heal|spawn|condition|dead)\s+[^\n<\[]+", "", tc.final_output).strip()

    if tc.final_output and not (tc.context.get("style_sample") or "").strip():
        _sents = re.split(r"(?<=[.!?])\s+", tc.final_output.strip())
        tc.context["style_sample"] = " ".join(_sents[:3]).strip()[:1200]

def _stage_post_turn_sync(tc: TurnContextState):
    rtc_checks = tc.state.config.get("system_runtime", {}).get("post_narration_checks", {})
    truth = run_post_narration_checks(tc.final_output, tc.context["characters"], rtc_checks)
    tc.diagnostics["truth_checks"] = truth

    tc.panels = [{"type": "user_action", "text": f"{user_character_label_for_prompt(tc.context)}: {tc.user_input}"}]
    
    for paragraph in tc.final_output.split('\n'):
        paragraph = paragraph.strip()
        paragraph = re.sub(r"^BEAT\s*\d+:\s*", "", paragraph)
        if not paragraph: continue
        
        dialogue_match = re.match(r"^([^:]+):\s*\"(.*)\"$", paragraph)
        if dialogue_match:
            tc.panels.append({"type": "dialogue", "speaker": dialogue_match.group(1).strip(), "text": dialogue_match.group(2).strip()})
        else:
            tc.panels.append({"type": "narration", "text": paragraph})

    tc.panels.extend(tc.turn_events)

    if truth.get("enabled") and not truth.get("ok"):
        bits = [f"{v.get('character', '?')}: matched {v.get('match', '')!r} (state disallows this weapon class)" for v in truth.get("violations", [])]
        tc.panels.append({"type": "system", "text": "⚠ GROUNDING CHECK: " + " | ".join(bits)})

    _update_seen_techniques(tc.user_input, tc.context)
    add_to_history(tc.context, tc.user_input)
    add_to_history(tc.context, tc.final_output)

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
        elif evt.get("type") == "system" and "SUMMONED" in evt.get("text", ""):
            event_log.append({"turn": turn_num, "type": "spawn", "detail": evt["text"], "timestamp": __import__("datetime").datetime.now().isoformat()})

    if truth.get("enabled") and not truth.get("ok"):
        ts = __import__("datetime").datetime.now().isoformat()
        for v in truth.get("violations", []):
            event_log.append({"turn": turn_num, "type": "truth_violation", "detail": f"{v.get('type', 'check')} · {v.get('character', '?')}: {v.get('match', '')}", "timestamp": ts})

    tc.context["event_log"] = event_log[-500:]

    _mem_sid = (tc.context.get("memory_session_id") or "").strip()
    if execute_analyst_pipeline and _mem_sid:
        combined_message = f"User: {tc.user_input}\nNarrator: {tc.final_output}"
        try:
            tc.diagnostics["analyst_pipeline"] = execute_analyst_pipeline(combined_message, tc.context, tc.ask)
        except Exception as e:
            tc.diagnostics["analyst_pipeline"] = {"error": str(e)}
        
        if tick_agendas:
            tc.diagnostics["agenda_tick"] = tick_agendas(_mem_sid, tc.context, tc.ask)
        else:
            tc.diagnostics["agenda_tick"] = []
    else:
        tc.diagnostics["analyst_pipeline"] = {"skipped": True}
        tc.diagnostics["agenda_tick"] = []

    for char in tc.context["characters"]:
        if pull_state_from_db: pull_state_from_db(char)
            
        cds = char["state"].get("cooldowns", {})
        for tech in list(cds.keys()):
            cds[tech] -= 1
            if cds[tech] <= 0: del cds[tech]

        statuses = char["state"].get("status_effects", {})
        for effect in list(statuses.keys()):
            dot_effects = {"bleeding": 5, "poisoned": 10, "burning": 15}
            if effect.lower() in dot_effects:
                char["state"]["stats"]["hp"] -= dot_effects[effect.lower()]
            statuses[effect] -= 1
            if statuses[effect] <= 0: del statuses[effect]
        
        if push_state_to_db: push_state_to_db(char, session_id=_mem_sid, turn_number=tc.context.get("turn_count"))

    if advance_world_time: advance_world_time(1)

    tc.context["_feedback_snapshot"] = {"user_input": tc.user_input, "narration_text": tc.final_output}

    before_time = dict(tc.context.get("chrono") or {})
    after_time = advance_chrono(tc.context, turns=1)
    use_time = should_surface_time(tc.user_input, tc.npc_decisions, tc.final_output)
    tc.diagnostics["chrono"] = {"used_in_turn": use_time, "before": before_time, "after": dict(after_time or {})}
    
    if use_time:
        hh = int((after_time or {}).get("minutes", 0)) // 60
        mm = int((after_time or {}).get("minutes", 0)) % 60
        tc.turn_events.append({"type": "system", "text": f"Clock: Day {(after_time or {}).get('day', 1)} · {hh:02d}:{mm:02d}"})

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

def process_turn(user_input, context, sampling=None):
    state = context.get("state_manager")
    if state is None or not hasattr(state, "config"):
        world_hint = getattr(state, "world_name", None) if hasattr(state, "world_name") else None
        if not world_hint and isinstance(state, str) and state.strip():
            s = state.strip().lower()
            if s in {"jjk", "standalone", "testing"}: world_hint = s
        if not world_hint:
            world_hint = "standalone" if bool(context.get("standalone")) else "jjk"
        if StateManager is None:
            return {"error": "State manager unavailable for turn processing."}
        state = StateManager(world_name=world_hint)
        if bool(context.get("standalone")):
            state.world_rules = {}
        context["state_manager"] = state

    ask, validate = get_engine(context)
    
    tc = TurnContextState(
        user_input=user_input,
        context=context,
        sampling=sampling if isinstance(sampling, dict) else None,
        state=state,
        ask=ask,
        validate=validate
    )

    try:
        _stage_preflight_commands(tc)
        if tc.early_exit: return tc.result
        
        _stage_combat_math(tc)
        if tc.early_exit: return tc.result
        
        _stage_llm_validation(tc)
        if tc.early_exit: return tc.result
        
        _stage_llm_decision(tc)
        if tc.early_exit: return tc.result
        
        _stage_llm_narration(tc)
        if tc.early_exit: return tc.result
        
        _stage_post_turn_sync(tc)
        
        return tc.result
        
    except Exception as e:
        import traceback
        return {
            "error": f"Pipeline stage failed: {str(e)}",
            "diagnostics": {"traceback": traceback.format_exc()}
        }
