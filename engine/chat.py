import json
import re
import sys
import os

# Support both: `python chat.py` (flat) and `from engine.chat import ...` (package)
try:
    from engine.context import (add_to_pinned, add_to_history,
                         build_prompt, build_decision_prompt, get_active_character,
                         save_session, load_session, unpin, SYSTEM_PROMPTS,
                         _detect_tier, _update_seen_techniques, compile_system_prompt,
                         record_narration_feedback, advance_chrono, should_surface_time,
                         prepend_style_reference)
    from engine import engine_groq, engine_local
    from engine.universe_manager import mark_character_dead
    from engine.inventory import add_item, remove_item, ensure_state_inventory, format_inventory_for_prompt
    from engine.narration_checks import run_post_narration_checks
    from engine.analyst import execute_analyst_pipeline
    from engine.memory_store import push_state_to_db, pull_state_from_db, advance_world_time
    from engine.agenda_manager import tick_agendas
except ImportError:
    from context import (add_to_pinned, add_to_history,
                         build_prompt, build_decision_prompt, get_active_character,
                         save_session, load_session, unpin, SYSTEM_PROMPTS,
                         _detect_tier, _update_seen_techniques, compile_system_prompt,
                         record_narration_feedback, advance_chrono, should_surface_time,
                         prepend_style_reference)
    import engine_groq, engine_local
    from universe_manager import mark_character_dead
    from inventory import add_item, remove_item, ensure_state_inventory, format_inventory_for_prompt
    from narration_checks import run_post_narration_checks
    try:
        from analyst import execute_analyst_pipeline
    except ImportError:
        execute_analyst_pipeline = None  # type: ignore
    try:
        from agenda_manager import tick_agendas
    except ImportError:
        tick_agendas = None  # type: ignore

    try:
        from memory_store import push_state_to_db, pull_state_from_db, advance_world_time
    except ImportError:
        push_state_to_db = None  # type: ignore
        pull_state_from_db = None  # type: ignore
        advance_world_time = None  # type: ignore


def get_engine(context):
    """Return the correct (ask, validate) pair based on context mode. Never fails."""
    mode = context.get("mode", "api")
    if mode == "api":
        return engine_groq.ask, engine_groq.validate
    return engine_local.ask, engine_local.validate


def clean_json_output(raw_string):
    clean_str = raw_string.strip()
    if clean_str.startswith("```json"):
        clean_str = clean_str[7:]
    if clean_str.startswith("```"):
        clean_str = clean_str[3:]
    if clean_str.endswith("```"):
        clean_str = clean_str[:-3]
    clean_str = clean_str.strip()
    try:
        return json.loads(clean_str)
    except json.JSONDecodeError:
        return extract_json_object(clean_str)


def extract_json_object(text):
    """Pull the outermost JSON object from noisy model output (preamble, markdown)."""
    if not text:
        return None
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start : i + 1])
                except json.JSONDecodeError:
                    return None
    return None


def _extract_tag_block(text, tag):
    if not text:
        return ""
    m = re.search(rf"<{tag}>(.*?)</{tag}>", text, re.DOTALL)
    return m.group(1).strip() if m else ""

def is_combat_move(user_input, context):
    state = context["state_manager"]
    clean_input = re.sub(r'[*.,!?]', '', user_input.lower()).strip()

    quoted_match = re.search(r'"([^"]+)"', user_input)
    if quoted_match:
        extracted_tech = quoted_match.group(1).strip().lower()
        for tech_name in state.techniques.keys():
            if tech_name.lower() == extracted_tech:
                return True, tech_name

    for tech_name in state.techniques.keys():
        if tech_name.lower() in clean_input:
            return True, tech_name

    return False, None

def is_technique_allowed(tech_name, character):
    if character is None:
        return False
    base_techniques = character.get("base_techniques",[])
    unlocked_techniques = character.get("state", {}).get("unlocked_techniques",[])
    all_allowed = base_techniques + unlocked_techniques
    return any(tech.lower() == tech_name.lower() for tech in all_allowed)

def calculate_tech_cost(tech_name, character, config):
    math_cfg = config.get("system_math", {})
    tiers = math_cfg.get("ability_tiers",[])
    
    cost, cd = 0, 0
    lower_tech = tech_name.lower()
  
    for tier in tiers:
        triggers = tier.get("triggers",[])
        if not triggers or "" in triggers: 
            cost = tier.get("cost", 10)
            cd = tier.get("cooldown", 0)
            break
        if any(t.lower() in lower_tech for t in triggers):
            cost = tier.get("cost", 10)
            cd = tier.get("cooldown", 0)
            break
            
    all_techs = character.get("base_techniques",[]) + character.get("state", {}).get("unlocked_techniques",[])
    overrides = math_cfg.get("trait_overrides", {})
    multiplier = 1.0
    for tech in all_techs:
        if tech in overrides:
            multiplier *= overrides[tech].get("energy_multiplier", 1.0)
            
    return int(cost * multiplier), cd


def _build_validation_rules(state, scene, user_input):
    """Use a compact rules subset for referee validation to save tokens."""
    if not state.world_rules:
        return "{}"
    rule_triggers = {
        "physics": ["ce", "cursed energy", "reinforcement", "output"],
        "soul": ["soul", "incarnation", "vessel", "heal"],
        "vows": ["vow", "binding", "contract", "promise", "pact"],
        "advanced_operations": ["rct", "reverse", "burnout", "brain"],
        "barriers": ["domain", "barrier", "simple domain", "hwb", "sure-hit"],
        "phenomena": ["black flash", "zone", "heavenly restriction", "zero ce"],
    }
    search_text = f"{user_input} {scene}".lower()
    selected = {}
    if "physics" in state.world_rules:
        selected["physics"] = state.world_rules["physics"]
    for key, triggers in rule_triggers.items():
        if key in state.world_rules and any(t in search_text for t in triggers):
            selected[key] = state.world_rules[key]
    # Fallback guard: never send empty rule map
    if not selected:
        for k in list(state.world_rules.keys())[:2]:
            selected[k] = state.world_rules[k]
    return json.dumps(selected, sort_keys=True)


def _parse_quoted_target_payload(rest: str):
    """
    Parse ``rest`` into (target_name, payload).

    Supported forms:
    - ``"Full Name" item text`` or ``"Full Name" "quoted item"``
    - ``OneWordTarget item text`` (first token = target, rest = payload)
    """
    rest = (rest or "").strip()
    if not rest:
        return None, None
    if not rest.startswith('"'):
        parts = rest.split(None, 1)
        if len(parts) == 2:
            return parts[0], parts[1].strip().strip('"')
        return None, None
    end = rest.find('"', 1)
    if end < 1:
        return None, None
    target = rest[1:end]
    tail = rest[end + 1 :].strip()
    if not tail:
        return target, None
    if tail.startswith('"'):
        end2 = tail.find('"', 1)
        if end2 > 0:
            return target, tail[1:end2]
        return target, tail[1:].strip()
    return target, tail


def process_turn(user_input, context):
    """Processes a single turn and returns a structured UI object."""
    state = context["state_manager"]
    turn_events = []  # Captures math/impacts for the UI panels
    ask, validate = get_engine(context)  # Runtime dispatch — respects context["mode"]
    
    if user_input.startswith("/"):
        cmd_events = []
        handle_command(user_input, context, cmd_events)
        if cmd_events:
            panels = list(cmd_events)
        else:
            panels = [{"type": "system", "text": "Command executed (no output)."}]
        return {
            "scene": context["scene"],
            "panels": panels,
            "characters": context["characters"],
            "world_state": context["world_state"],
            "diagnostics": {
                "command_mode": True,
                "command_input": user_input,
                "turn_count_before": context.get("turn_count", 0),
            },
        }

    math_cfg = state.config.get("system_math", {})
    e_name = math_cfg.get("energy_stat", "MP")

    # --- SAFE COMBAT MATH CHECK ---
    is_combat, tech_name = is_combat_move(user_input, context)
    if is_combat:
        active_char = get_active_character(context, context['user_character'])
        if active_char is None:
            return {"error": f"Character '{context['user_character']}' not found in scene."}
            
        if not is_technique_allowed(tech_name, active_char):
            return {"error": f"ACCESS DENIED. {active_char['name']} has not unlocked '{tech_name}'."}

        cost, cd = calculate_tech_cost(tech_name, active_char, state.config)
        cooldowns = active_char["state"]["cooldowns"]
        stats = active_char["state"]["stats"]
        current_statuses = active_char["state"].get("status_effects", {})
        blockers =["stunned", "burnout", "paralyzed", "unconscious", "frozen", "incapacitated"]
        active_blockers =[s for s in current_statuses if s.lower() in blockers]

        if active_blockers:
            return {"error": f"ACCESS DENIED. {active_char['name']} is {active_blockers[0]} and cannot act."}

        if cooldowns.get(tech_name, 0) > 0:
            return {"error": f"ACCESS DENIED. '{tech_name}' is on cooldown for {cooldowns[tech_name]} more turns."}
            
        if stats["energy"] < cost:
            return {"error": f"ACCESS DENIED. '{tech_name}' requires {cost} {e_name}. You only have {stats['energy']}."}
            
        # Valid! Deduct cost and apply cooldown
        stats["energy"] -= cost
        if cd > 0:
            cooldowns[tech_name] = cd

    # --- INIT TOKEN TRACKERS ---
    context.setdefault("total_prompt_tokens", 0)
    context.setdefault("total_completion_tokens", 0)
    turn_p_tokens = 0
    turn_c_tokens = 0

    user_char_val = get_active_character(context, context['user_character'])
    if user_char_val:
        user_techs = user_char_val.get("base_techniques",[]) + user_char_val.get("state", {}).get("unlocked_techniques",[])
        user_tech_summary = ", ".join(user_techs) if user_techs else "Basic Melee"
    else:
        user_tech_summary = "None"
        
    world_rules_str = _build_validation_rules(state, context["scene"], user_input)
    te = context.get("token_economy") or {}

    if te.get("skip_validation_llm"):
        verdict, v_p, v_c, v_status = "VALID", 0, 0, ""
    else:
        verdict, v_p, v_c, v_status = validate(
            user_input,
            world_rules_str,
            context["scene"],
            user_tech_summary,
            context.get("user_character") or "",
        )
    turn_p_tokens += v_p
    turn_c_tokens += v_c

    # JIT modular brain: choose social vs combat protocol per turn.
    tier = _detect_tier(user_input, context)
    context["system"] = prepend_style_reference(
        compile_system_prompt(tier, context["user_character"], te),
        context.get("style_sample") or "",
    )
    diagnostics = {
        "command_mode": False,
        "user_input": user_input,
        "tier": tier,
        "validation_verdict": verdict,
        "validation_tokens": {"prompt": v_p, "completion": v_c},
        "user_tech_summary": user_tech_summary,
        "turn_count_before": context.get("turn_count", 0),
        "system_prompt": context.get("system", ""),
        "prompt_blocks": {},
        "token_economy": {
            "preset": te.get("preset"),
            "skip_validation_llm": bool(te.get("skip_validation_llm")),
            "compact_narration_system": bool(te.get("compact_narration_system")),
        },
    }

    dec_max = te.get("decision_max_tokens")
    dec_max_i = int(dec_max) if dec_max is not None else 768
    nar_max = te.get("narration_max_tokens")
    nar_max_i = int(nar_max) if nar_max is not None else None

    inf = context.get("inference") or {}
    api_key_ov = context.get("groq_api_key_override")

    def _infer_temp(key, default):
        v = inf.get(key)
        try:
            return float(v) if v is not None else default
        except (TypeError, ValueError):
            return default

    top_p_raw = inf.get("top_p")
    try:
        top_p_f = float(top_p_raw) if top_p_raw is not None else None
    except (TypeError, ValueError):
        top_p_f = None
    model_raw = inf.get("model")
    model_s = str(model_raw).strip() if model_raw else None

    if "INVALID" in verdict.upper():
        failure_prompt = build_prompt(context, user_input, tier=tier) + f"\n[INSTRUCTION]: The user's action is mechanically impossible. Narrate the attempt and failure only. Technical reason: {verdict}"
        response, p, c, status = ask(
            failure_prompt,
            context["system"],
            temperature=_infer_temp("failure_temperature", 0.25),
            max_tokens=nar_max_i,
            top_p=top_p_f,
            model=model_s,
            api_key=api_key_ov,
        )
        turn_p_tokens += p; turn_c_tokens += c
        npc_decisions = ""
        npc_decisions_raw = ""
        parsed_decisions = None
        narration_prompt = failure_prompt
    else:
        decision_prompt = build_decision_prompt(context, user_input)
        npc_decisions_raw = ""
        parsed_decisions = None
        npc_decisions = ""

        # No NPCs in scene → decision engine has nothing to plan; skip an entire API call.
        if decision_prompt.strip():
            npc_decisions_raw, p, c, status = ask(
                decision_prompt,
                SYSTEM_PROMPTS["decision"],
                temperature=_infer_temp("decision_temperature", 0.15),
                max_tokens=dec_max_i,
                top_p=top_p_f,
                model=model_s,
                api_key=api_key_ov,
            )
            turn_p_tokens += p; turn_c_tokens += c

            parsed_decisions = clean_json_output(npc_decisions_raw)
            if not parsed_decisions:
                turn_events.append({"type": "system", "text": "SYSTEM WARNING: Decision Engine malformed. Defaulting to passive."})
                npc_decisions = "NPCs hold their positions and observe."
            else:
                npc_decisions = json.dumps(parsed_decisions, indent=2)
                for npc_name, decision in parsed_decisions.items():
                    if npc_name == "environment_event": continue
                    npc_char = get_active_character(context, npc_name)
                    if npc_char and "action" in decision:
                        npc_is_combat, npc_tech = is_combat_move(decision["action"], context)
                        if npc_is_combat and npc_tech:
                            cost, cd = calculate_tech_cost(npc_tech, npc_char, state.config)
                            npc_char["state"]["stats"]["energy"] -= cost
                            if cd > 0:
                                npc_char["state"]["cooldowns"][npc_tech] = cd

        few_shot = None
        if not te.get("skip_narration_few_shot"):
            few_shot = state.examples.get(tier)
            if not few_shot and tier == "tier3":
                few_shot = state.examples.get("downtime")
        narration_prompt = build_prompt(context, user_input, npc_decisions=npc_decisions, tier=tier)
        
        response, p, c, status = ask(
            narration_prompt,
            context["system"],
            few_shot=few_shot,
            temperature=_infer_temp("narration_temperature", 0.35),
            max_tokens=nar_max_i,
            top_p=top_p_f,
            model=model_s,
            api_key=api_key_ov,
        )
        turn_p_tokens += p; turn_c_tokens += c

    diagnostics["decision_prompt"] = decision_prompt if "decision_prompt" in locals() else ""
    diagnostics["npc_decisions_raw"] = npc_decisions_raw if "npc_decisions_raw" in locals() else ""
    diagnostics["npc_decisions_parsed"] = parsed_decisions if "parsed_decisions" in locals() else None
    diagnostics["narration_prompt"] = narration_prompt if "narration_prompt" in locals() else ""
    diagnostics["raw_response"] = response
    diagnostics["retrieval"] = context.get("_last_retrieval_debug", {})
    diagnostics["dialogue_bank"] = context.get("_last_dialogue_bank_debug", {})
    np = diagnostics["narration_prompt"]
    diagnostics["prompt_blocks"] = {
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
    diagnostics["memory_retrieval"] = context.get("_last_memory_retrieval_debug", {})

    # RAW OUTPUT LOGGING (Requested by USER)
    print("\n" + "="*50)
    print("--- [RAW AI RESPONSE] ---")
    print(response)
    print("="*50 + "\n")

    context["total_prompt_tokens"] += turn_p_tokens
    context["total_completion_tokens"] += turn_c_tokens
    diagnostics["token_totals_this_turn"] = {"prompt": turn_p_tokens, "completion": turn_c_tokens}
    diagnostics["token_totals_session"] = {
        "prompt": context["total_prompt_tokens"],
        "completion": context["total_completion_tokens"],
    }

    # Regex Parsing
    narration_match = re.search(r"<narration>(.*?)</narration>", response, re.DOTALL)
    world_update_match = re.search(r"<world_update>(.*?)</world_update>", response, re.DOTALL)
    scene_update_match = re.search(r"<scene_update>(.*?)</scene_update>", response, re.DOTALL)
    music_mood_match = re.search(r"<music_mood>(.*?)</music_mood>", response, re.DOTALL)

    music_mood = music_mood_match.group(1).strip() if music_mood_match else "downtime"

    if scene_update_match:
        new_scene = scene_update_match.group(1).strip()
        if new_scene and new_scene.lower() != "none":
            context["scene"] = new_scene
            turn_events.append({"type": "system", "text": f"SCENE SHIFT: {new_scene}"})

    if world_update_match:
        world_update_raw = world_update_match.group(1).strip()
        if world_update_raw and world_update_raw.lower() != "none":
            context["world_state"] = (context["world_state"] + "\n" + world_update_raw).strip()
            for update in re.split(r'[\n.]', world_update_raw):
                if ":" in update:
                    parts = update.split(":", 1)
                    char_name = parts[0].strip()
                    new_condition = parts[1].strip()
                    if char_name and len(new_condition) > 1: 
                        target_char = get_active_character(context, char_name)
                        if target_char and new_condition not in target_char["state"]["conditions"]:
                            target_char["state"]["conditions"].append(new_condition)
    
    context["turn_count"] += 1
    diagnostics["turn_count_after"] = context["turn_count"]

    sys_command_matches = re.findall(r"\[SYS_COMMAND:\s*(.*?)\]", response)
    rogue_matches = re.findall(r"(/(?:damage|heal|spawn|condition|dead)\s+[0-9a-zA-Z_: \-]+)", response)
    all_commands = list(set(sys_command_matches + rogue_matches))
    
    if all_commands:
        for cmd in all_commands:
            clean_cmd = cmd.strip(' .,"\'')
            
            # FILTER: Ignore 0 damage commands
            if clean_cmd.startswith("/damage") and " 0 " in clean_cmd:
                continue
                
            handle_command(clean_cmd, context, turn_events)

    final_output = narration_match.group(1).strip() if narration_match else "(No narration block returned.)"
    final_output = re.sub(r"\[SYS_COMMAND:\s*.*?\]", "", final_output)
    final_output = re.sub(r"/(?:damage|heal|spawn|condition|dead)\s+[^\n<\[]+", "", final_output).strip()

    if final_output and not (context.get("style_sample") or "").strip():
        _sents = re.split(r"(?<=[.!?])\s+", final_output.strip())
        context["style_sample"] = " ".join(_sents[:3]).strip()[:1200]

    rtc_checks = state.config.get("system_runtime", {}).get("post_narration_checks", {})
    truth = run_post_narration_checks(final_output, context["characters"], rtc_checks)
    diagnostics["truth_checks"] = truth

    # --- UI PANEL SLICER ---
    panels = [{"type": "user_action", "text": f"{context['user_character']}: {user_input}"}]
    
    for paragraph in final_output.split('\n'):
        paragraph = paragraph.strip()
        paragraph = re.sub(r"^BEAT\s*\d+:\s*", "", paragraph)
        if not paragraph: continue
        
        dialogue_match = re.match(r"^([^:]+):\s*\"(.*)\"$", paragraph)
        if dialogue_match:
            panels.append({"type": "dialogue", "speaker": dialogue_match.group(1).strip(), "text": dialogue_match.group(2).strip()})
        else:
            panels.append({"type": "narration", "text": paragraph})

    # Attach all the math/damage events to the bottom of the panels
    panels.extend(turn_events)

    if truth.get("enabled") and not truth.get("ok"):
        bits = []
        for v in truth.get("violations", []):
            bits.append(f"{v.get('character', '?')}: matched {v.get('match', '')!r} (state disallows this weapon class)")
        panels.append({"type": "system", "text": "⚠ GROUNDING CHECK: " + " | ".join(bits)})

    _update_seen_techniques(user_input, context)
    add_to_history(context, user_input)
    add_to_history(context, final_output)

    # --- EVENT LOG: Track progression events ---
    event_log = context.setdefault("event_log", [])
    turn_num = context["turn_count"]
    
    # Log technique usage
    if is_combat:
        event_log.append({
            "turn": turn_num,
            "type": "technique_used",
            "character": context["user_character"],
            "detail": tech_name,
            "timestamp": __import__("datetime").datetime.now().isoformat()
        })
    
    # Log significant turn events (damage, defeats, spawns)
    for evt in turn_events:
        if evt.get("type") == "impact":
            event_log.append({
                "turn": turn_num,
                "type": "combat_impact",
                "detail": evt["text"],
                "timestamp": __import__("datetime").datetime.now().isoformat()
            })
        elif evt.get("type") == "system" and "SUMMONED" in evt.get("text", ""):
            event_log.append({
                "turn": turn_num,
                "type": "spawn",
                "detail": evt["text"],
                "timestamp": __import__("datetime").datetime.now().isoformat()
            })

    if truth.get("enabled") and not truth.get("ok"):
        ts = __import__("datetime").datetime.now().isoformat()
        for v in truth.get("violations", []):
            event_log.append({
                "turn": turn_num,
                "type": "truth_violation",
                "detail": f"{v.get('type', 'check')} · {v.get('character', '?')}: {v.get('match', '')}",
                "timestamp": ts,
            })

    # Cap event log at 500 entries
    context["event_log"] = event_log[-500:]

    _mem_sid = (context.get("memory_session_id") or "").strip()
    _wname = getattr(state, "world_name", "") or "unknown"
    if execute_analyst_pipeline and _mem_sid:
        ask_fn, _val_fn = get_engine(context)
        # The Analyst expects the message it's analyzing to be a combination of the user's action and the narrator's output.
        combined_message = f"User: {user_input}\nNarrator: {final_output}"
        
        diagnostics["analyst_pipeline"] = execute_analyst_pipeline(
            combined_message,
            context,
            ask_fn
        )
        
        # Run World Tick for NPCs
        if tick_agendas:
            diagnostics["agenda_tick"] = tick_agendas(_mem_sid, context, ask_fn)
        else:
            diagnostics["agenda_tick"] = []
            
    else:
        diagnostics["analyst_pipeline"] = {"skipped": True}
        diagnostics["agenda_tick"] = []

    # TICK EFFECTS
    for char in context["characters"]:
        if pull_state_from_db:
            pull_state_from_db(char)
            
        cds = char["state"].get("cooldowns", {})
        for tech in list(cds.keys()):
            cds[tech] -= 1
            if cds[tech] <= 0: del cds[tech]

        statuses = char["state"].get("status_effects", {})
        for effect in list(statuses.keys()):
            dot_effects = {"bleeding": 5, "poisoned": 10, "burning": 15}
            if effect.lower() in dot_effects:
                dmg = dot_effects[effect.lower()]
                char["state"]["stats"]["hp"] -= dmg
            statuses[effect] -= 1
            if statuses[effect] <= 0: del statuses[effect]
        
        if push_state_to_db:
            push_state_to_db(char, session_id=_mem_sid, turn_number=context.get("turn_count"))

    # Sync World Time
    if advance_world_time:
        advance_world_time(1) # 1 tick per turn

    context["_feedback_snapshot"] = {
        "user_input": user_input,
        "narration_text": final_output,
    }

    # Deterministic chrono tick after a completed turn.
    before_time = dict(context.get("chrono") or {})
    after_time = advance_chrono(context, turns=1)
    use_time = should_surface_time(user_input, npc_decisions if "npc_decisions" in locals() else "", final_output)
    diagnostics["chrono"] = {
        "used_in_turn": use_time,
        "before": before_time,
        "after": dict(after_time or {}),
    }
    if use_time:
        hh = int((after_time or {}).get("minutes", 0)) // 60
        mm = int((after_time or {}).get("minutes", 0)) % 60
        turn_events.append({"type": "system", "text": f"Clock: Day {(after_time or {}).get('day', 1)} · {hh:02d}:{mm:02d}"})

    # Send state to UI
    return {
        "scene": context["scene"],
        "panels": panels,
        "narration_text": final_output,
        "characters": context["characters"],
        "world_state": context["world_state"],
        "music_mood": music_mood,
        "api_status": status if status else "ACTIVE",
        "tokens": f"{turn_p_tokens} P / {turn_c_tokens} C",
        "turn_count": context["turn_count"],
        "event_log": context.get("event_log", []),
        "diagnostics": diagnostics,
        "chrono": context.get("chrono", {}),
        "global_inventory": context.get("global_inventory", []),
    }


def handle_command(cmd_input, context, turn_events=None):
    """Processes commands and optionally appends UI events"""
    state = context["state_manager"]
    parts = cmd_input.split(" ", 1)
    command = parts[0]
    rest = parts[1].strip() if len(parts) > 1 else ""

    if command in ["/damage", "/heal"]:
        math_parts = rest.split(" ", 1)
        if len(math_parts) == 2:
            try:
                amt = int(math_parts[0])
                target = get_active_character(context, math_parts[1])
                if target:
                    if "Incapacitated" in target["state"].get("conditions",[]): return
                    
                    stats = target["state"]["stats"]
                    h_name = state.config.get("system_math", {}).get("health_stat", "HP")
                    
                    if command == "/damage":
                        stats["hp"] -= amt
                        if turn_events is not None: turn_events.append({"type": "impact", "text": f"{target['name']} took {amt} DAMAGE!"})
                        if stats["hp"] <= 0:
                            stats["hp"] = 0
                            target["state"].setdefault("conditions",[]).append("Incapacitated")
                            if turn_events is not None: turn_events.append({"type": "impact", "text": f"CRITICAL: {target['name']} DEFEATED!"})
                    else:
                        stats["hp"] = min(stats["max_hp"], stats["hp"] + amt)
                        if turn_events is not None: turn_events.append({"type": "system", "text": f"{target['name']} healed {amt} {h_name}."})
            except ValueError:
                pass
    elif command == "/spawn":
        match = re.search(r'"([^"]+)"', rest)
        char_name = match.group(1) if match else rest.strip()
        char = state.get_character(char_name)
        if char and not any(c["name"].lower() == char["name"].lower() for c in context["characters"]):
            context["characters"].append(char)
            if turn_events is not None: turn_events.append({"type": "system", "text": f"SUMMONED: {char['name']}"})
    elif command in ["/remove", "/dead"]:
        raw = rest.strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
            raw = raw[1:-1].strip()
        target_char = get_active_character(context, raw)
        idx = None
        if target_char:
            idx = next((i for i, c in enumerate(context["characters"]) if c is target_char), None)
        if idx is not None:
            char = context["characters"][idx]
            if command == "/dead":
                char["state"].setdefault("stats", {}).setdefault("hp", 0)
                char["state"]["stats"]["hp"] = 0
                char["state"].setdefault("conditions", [])
                if "Incapacitated" not in char["state"]["conditions"]:
                    char["state"]["conditions"].append("Incapacitated")
            removed = context["characters"].pop(idx)
            if turn_events is not None:
                if command == "/dead":
                    turn_events.append({"type": "system", "text": f"DEFEATED: {removed['name']} removed from scene"})
                else:
                    turn_events.append({"type": "system", "text": f"REMOVED: {removed['name']} from scene"})
            if command == "/dead":
                try:
                    world_name = state.world_name if hasattr(state, "world_name") else "jjk"
                    mark_character_dead(world_name, removed["name"], session_id=context.get("session_id"))
                except Exception:
                    pass
        elif turn_events is not None and raw:
            turn_events.append({
                "type": "system",
                "text": f"No one in scene matches {raw!r}. Try the exact name or a shorter substring.",
            })
    elif command == "/condition":
        match = re.search(r'"([^"]+)"\s+(\d+)\s+(.+)', rest)
        if match:
            effect_name, duration, target_name = match.group(1), int(match.group(2)), match.group(3)
            target = get_active_character(context, target_name)
            if target:
                target["state"].setdefault("status_effects", {})[effect_name] = duration
                if turn_events is not None: turn_events.append({"type": "system", "text": f"{target['name']} afflicted with {effect_name} ({duration}T)"})
    elif command == "/good":
        snap = context.get("_feedback_snapshot") or {}
        ui = snap.get("user_input") or ""
        nar = (snap.get("narration_text") or "").strip()
        world = getattr(state, "world_name", None) or "jjk"
        if not nar:
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": "No narration to save — play a normal turn first, then /good.",
                })
        else:
            record_narration_feedback(world, "good", ui, nar, rest)
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": "Saved liked style for this world (injected into prompts; not fine-tuning).",
                })
    elif command == "/bad":
        snap = context.get("_feedback_snapshot") or {}
        ui = snap.get("user_input") or ""
        nar = (snap.get("narration_text") or "").strip()
        world = getattr(state, "world_name", None) or "jjk"
        if not nar:
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": "No narration to flag — play a normal turn first, then /bad.",
                })
        else:
            record_narration_feedback(world, "bad", ui, nar, rest)
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": "Saved disliked pattern for this world (steers away in prompts; not fine-tuning).",
                })
    elif command == "/give":
        target_name, item_payload = _parse_quoted_target_payload(rest)
        if not target_name or not item_payload:
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": 'Usage: /give "Character Name" "Item name"  (or /give OneWordName Item name)',
                })
        else:
            who = get_active_character(context, target_name)
            if not who:
                if turn_events is not None:
                    turn_events.append({"type": "system", "text": f"No character in scene matching '{target_name}'."})
            else:
                add_item(who, item_payload)
                if turn_events is not None:
                    inv = format_inventory_for_prompt(who["state"]["inventory"], max_chars=300)
                    turn_events.append({
                        "type": "system",
                        "text": f"GAVE to {who['name']}: {item_payload.strip()}. Inventory: {inv}",
                    })
    elif command == "/take":
        target_name, spec = _parse_quoted_target_payload(rest)
        if not target_name or not spec:
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": 'Usage: /take "Character Name" item_id_or_name  (match is case-insensitive)',
                })
        else:
            who = get_active_character(context, target_name)
            if not who:
                if turn_events is not None:
                    turn_events.append({"type": "system", "text": f"No character in scene matching '{target_name}'."})
            else:
                n, snap = remove_item(who, spec)
                if n <= 0:
                    if turn_events is not None:
                        turn_events.append({
                            "type": "system",
                            "text": f"No stack matched '{spec}' on {who['name']} (use /inv to see ids and names).",
                        })
                else:
                    if turn_events is not None:
                        label = (snap or {}).get("name") or spec
                        inv = format_inventory_for_prompt(who["state"]["inventory"], max_chars=300)
                        turn_events.append({
                            "type": "system",
                            "text": f"TOOK ×{n} {label} from {who['name']}. Inventory: {inv}",
                        })
    elif command == "/inv":
        q = rest.strip().strip('"')
        if not q:
            lines = []
            for c in context["characters"]:
                ensure_state_inventory(c)
                inv = format_inventory_for_prompt(c["state"]["inventory"], max_chars=400)
                lines.append(f"{c['name']}: {inv}")
            msg = "\n".join(lines) if lines else "No characters in scene."
            if turn_events is not None:
                turn_events.append({"type": "system", "text": msg})
        else:
            who = get_active_character(context, q)
            if not who:
                if turn_events is not None:
                    turn_events.append({"type": "system", "text": f"No character in scene matching '{q}'."})
            else:
                ensure_state_inventory(who)
                inv = format_inventory_for_prompt(who["state"]["inventory"], max_chars=500)
                if turn_events is not None:
                    turn_events.append({"type": "system", "text": f"{who['name']}: {inv}"})
    elif command == "/ginv":
        inv = context.setdefault("global_inventory", [])
        if not inv:
            msg = "Global inventory is empty."
        else:
            parts = []
            for it in inv:
                if isinstance(it, dict):
                    name = str(it.get("name") or it.get("id") or "?")
                    qty = int(it.get("qty", 1) or 1)
                    parts.append(f"{name} ×{qty}" if qty != 1 else name)
                else:
                    parts.append(str(it))
            msg = "Global inventory: " + ", ".join(parts[:30])
        if turn_events is not None:
            turn_events.append({"type": "system", "text": msg})
    elif command == "/gadd":
        item_name = rest.strip().strip('"')
        if not item_name:
            if turn_events is not None:
                turn_events.append({"type": "system", "text": 'Usage: /gadd "Item name"'})
        else:
            inv = context.setdefault("global_inventory", [])
            matched = None
            for it in inv:
                if isinstance(it, dict) and str(it.get("name", "")).lower() == item_name.lower():
                    matched = it
                    break
            if matched:
                matched["qty"] = int(matched.get("qty", 1) or 1) + 1
            else:
                inv.append({"id": item_name.lower().replace(" ", "_")[:64], "name": item_name, "qty": 1})
            if turn_events is not None:
                turn_events.append({"type": "system", "text": f"Added to global inventory: {item_name}"})
    elif command == "/guse":
        item_name = rest.strip().strip('"')
        if not item_name:
            if turn_events is not None:
                turn_events.append({"type": "system", "text": 'Usage: /guse "Item name"'})
        else:
            inv = context.setdefault("global_inventory", [])
            idx = -1
            for i, it in enumerate(inv):
                if isinstance(it, dict) and str(it.get("name", "")).lower() == item_name.lower():
                    idx = i
                    break
            if idx < 0:
                if turn_events is not None:
                    turn_events.append({"type": "system", "text": f"Global inventory has no '{item_name}'."})
            else:
                it = inv[idx]
                qty = int(it.get("qty", 1) or 1) - 1
                if qty <= 0:
                    inv.pop(idx)
                else:
                    it["qty"] = qty
                if turn_events is not None:
                    turn_events.append({"type": "system", "text": f"Used global item: {item_name}"})


# --- TERMINAL WRAPPER (Preserves your CLI functionality!) ---
def chat(context):
    while True:
        user_input = input("\nUser: ")
        if user_input.startswith("/exit"): break
        
        result = process_turn(user_input, context)
        
        if "error" in result:
            print(f"\n[Referee]: {result['error']}")
            continue
            
        print("\n[NARRATION]:")
        for p in result["panels"]:
            if p["type"] == "narration": print(f"\n{p['text']}")
            elif p["type"] == "dialogue": print(f"\n{p['speaker']}: \"{p['text']}\"")
            elif p["type"] == "impact": print(f"\n💥 {p['text']}")
            elif p["type"] == "system": print(f"\n⚙️ {p['text']}")
        print(f"\n[TOKENS]: {result.get('tokens', '')}")