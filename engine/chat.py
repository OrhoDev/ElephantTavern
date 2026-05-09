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

def process_turn(user_input, context, sampling=None):
    import asyncio
    from engine.pipeline import TurnPipeline
    pipeline = TurnPipeline(user_input, context, sampling)
    return asyncio.run(pipeline.run())
