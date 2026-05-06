import json
import re
import sys
import os

# Support both: `python chat.py` (flat) and `from engine.chat import ...` (package)
from engine.context import (add_to_pinned, add_to_history,
                         build_prompt, build_decision_prompt, get_active_character,
                         save_session, load_session, unpin, SYSTEM_PROMPTS,
                         _detect_tier, _update_seen_techniques, compile_system_prompt,
                         record_narration_feedback, advance_chrono, should_surface_time,
                         prepend_style_reference, user_character_label_for_prompt)
from engine import engine_groq, engine_local
from engine.universe_manager import mark_character_dead
from engine.inventory import add_item, remove_item, ensure_state_inventory, format_inventory_for_prompt
from engine.narration_checks import run_post_narration_checks
from engine.analyst import execute_analyst_pipeline
from engine.memory_store import push_state_to_db, pull_state_from_db, advance_world_time
from engine.agenda_manager import tick_agendas
from engine.state_manager import StateManager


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
        _stage_sync_math(tc)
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

def _stage_sync_math(tc: TurnContextState):
    """
    Syncs in-memory mechanical changes (energy deduction, command effects) to the DB 
    BEFORE narration prompt generation, ensuring Ground Truth is up to date.
    """
    _mem_sid = (tc.context.get("memory_session_id") or "").strip()
    mem_isolated = bool(tc.context.get("memory_isolated"))
    turn_num = tc.context.get("turn_count", 0)
    for char in tc.context["characters"]:
        if push_state_to_db and not mem_isolated:
            push_state_to_db(char, session_id=_mem_sid, turn_number=turn_num)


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
        tc.diagnostics["injected_state"] = tc.context.get("_last_injected_state", {})
        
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

    # Be tolerant to minor XML-ish tag variations (<Narration>, whitespace, attributes).
    narration_match = re.search(
        r"<\s*narration\b[^>]*>(.*?)</\s*narration\s*>",
        tc.response,
        re.DOTALL | re.IGNORECASE,
    )
    world_update_match = re.search(
        r"<\s*world_update\b[^>]*>(.*?)</\s*world_update\s*>",
        tc.response,
        re.DOTALL | re.IGNORECASE,
    )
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
    mem_isolated = bool(tc.context.get("memory_isolated"))
    if execute_analyst_pipeline and _mem_sid and not mem_isolated:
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
        # Do not pull_state_from_db here without merging, it overwrites combat math!
        # Since we are authoritative, we just process ticks and push.
            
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
        
        if push_state_to_db and not mem_isolated:
            push_state_to_db(char, session_id=_mem_sid, turn_number=tc.context.get("turn_count"))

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
        
        _stage_sync_math(tc)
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