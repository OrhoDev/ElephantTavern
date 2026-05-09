import re

def main():
    with open('engine/chat.py', 'r', encoding='utf-8') as f:
        content = f.read()

    # Extract TurnContextState
    tcs_match = re.search(r'(@dataclass\nclass TurnContextState:.*?)(?=\ndef _stage_preflight_commands)', content, re.DOTALL)
    if not tcs_match:
        print("Could not find TurnContextState")
        return
    tcs_code = tcs_match.group(1)

    # Extract _stage_ functions
    stages_match = re.search(r'(def _stage_preflight_commands\(tc: TurnContextState\):.*?)(?=\ndef process_turn)', content, re.DOTALL)
    if not stages_match:
        print("Could not find stages")
        return
    stages_code = stages_match.group(1)

    # Extract process_turn
    process_turn_match = re.search(r'(def process_turn\(user_input, context, sampling=None\):.*?)(?=\ndef handle_command)', content, re.DOTALL)
    if not process_turn_match:
        print("Could not find process_turn")
        # Try to find it to EOF
        process_turn_match = re.search(r'(def process_turn\(user_input, context, sampling=None\):.*)', content, re.DOTALL)
        if not process_turn_match:
            return
    pt_code = process_turn_match.group(1)

    # Indent stages to be methods of TurnPipeline
    # replace `def _stage_xxx(tc: TurnContextState):` with `async def _stage_xxx(self): \n        tc = self.tc`
    indented_stages = ""
    for line in stages_code.splitlines():
        if line == "":
            indented_stages += "\n"
        else:
            indented_stages += "    " + line + "\n"

    indented_stages = re.sub(
        r'    def (_stage_[a-zA-Z0-9_]+)\(tc: TurnContextState\):',
        r'    async def \1(self):\n        tc = self.tc',
        indented_stages
    )

    # Convert process_turn to TurnPipeline.__init__ and run
    # process_turn starts with setting up state and getting ask/validate
    init_code = """
class TurnPipeline:
    def __init__(self, user_input, context, sampling=None):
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
        
        self.tc = TurnContextState(
            user_input=user_input,
            context=context,
            sampling=sampling if isinstance(sampling, dict) else None,
            state=state,
            ask=ask,
            validate=validate
        )
"""
    
    run_code = """
    async def run(self):
        try:
            await self._stage_preflight_commands()
            if self.tc.early_exit: return self.tc.result
            
            await self._stage_combat_math()
            if self.tc.early_exit: return self.tc.result
            
            await self._stage_llm_validation()
            if self.tc.early_exit: return self.tc.result
            
            await self._stage_llm_decision()
            if self.tc.early_exit: return self.tc.result
            
            await self._stage_sync_math()
            if self.tc.early_exit: return self.tc.result
            
            await self._stage_llm_narration()
            if self.tc.early_exit: return self.tc.result
            
            await self._stage_post_turn_sync()
            
            return self.tc.result
            
        except Exception as e:
            import traceback
            return {
                "error": f"Pipeline stage failed: {str(e)}",
                "diagnostics": {"traceback": traceback.format_exc()}
            }
"""

    pipeline_file = """import json
import re
import asyncio
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from datetime import datetime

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

from engine.chat import (clean_json_output, extract_json_object, _extract_tag_block,
                        is_combat_move, is_technique_allowed, calculate_tech_cost,
                        _build_validation_rules, _parse_quoted_target_payload,
                        get_engine, handle_command)

""" + tcs_code + init_code + indented_stages + run_code

    pipeline_file = re.sub(r'tc\.ask\(', r'await asyncio.to_thread(tc.ask, ', pipeline_file)
    pipeline_file = re.sub(r'tc\.validate\(', r'await asyncio.to_thread(tc.validate, ', pipeline_file)

    with open('engine/pipeline.py', 'w', encoding='utf-8') as f:
        f.write(pipeline_file)

    # Remove the extracted parts from chat.py
    new_chat_content = content.replace(tcs_code, '')
    new_chat_content = new_chat_content.replace(stages_code, '')
    new_chat_content = new_chat_content.replace(pt_code, '')

    # add from engine.pipeline import TurnContextState, TurnPipeline ? We don't need it if nothing uses it.
    with open('engine/chat.py', 'w', encoding='utf-8') as f:
        f.write(new_chat_content)

    print('Extraction complete')

if __name__ == '__main__':
    main()
