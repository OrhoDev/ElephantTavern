import json
import re

# Support both: `python chat.py` (flat) and `from engine.chat import ...` (package)
from engine import engine_groq, engine_local
from engine.chat_commands import (
    _build_referee_world_context,
    apply_use_prefix,
    handle_command,
    is_combat_move,
    is_narration_slash_prefix,
    normalize_sys_command,
    resolve_directed_technique_order,
)


def get_engine(context):
    """Groq-vs-local ask/validate pair for tests, CLI, and session agendas.

    Live narration and analyst LLM calls go through ``engine.llm_router``.
    Do not add new play-loop stages that bypass the router via this helper.
    """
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


def _extract_section_after(text, header):
    """Extract plain-text prompt section after a bracket header until the next major block."""
    if not text or not header:
        return ""
    idx = text.find(header)
    if idx < 0:
        return ""
    rest = text[idx + len(header) :].lstrip("\n")
    end = len(rest)
    for marker in ("\n[3]", "\n<active_entities>", "\n<logic_constraints>", "\n<session_snapshot>"):
        j = rest.find(marker)
        if j >= 0:
            end = min(end, j)
    return rest[:end].strip()


def chat(context):
    """Interactive CLI loop. Not the HTTP play path."""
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
    """Synchronous TurnPipeline wrapper for the CLI loop and older tests.

    HTTP play uses ``TurnPipeline`` directly from ``api/routers/play.py``.
    This does not move the previous pending beat into ``<history>``. The
    narration accepted by this call is written as an episodic row immediately.
    """
    import asyncio
    from engine.pipeline import TurnPipeline
    pipeline = TurnPipeline(user_input, context, sampling)
    return asyncio.run(pipeline.run())


def process_play_turn(user_input, context, sampling=None):
    """Same order as HTTP ``/api/turn``: commit the last pending beat, then run.

    The accepted narration's episodic row is written when that narration is
    accepted, so search and regenerate see it before the next input. This
    wrapper only moves the previous pending beat into ``<history>``.
    """
    from engine.context.runtime import commit_pending_turn_to_history

    commit_pending_turn_to_history(context)
    return process_turn(user_input, context, sampling=sampling)
