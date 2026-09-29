"""System prompt library assembly and token-economy helpers."""

import json
import re
from pathlib import Path
from typing import List, Optional
import yaml

# Lazy import to avoid circular dep at module load time.
def _load_budget():
    try:
        from engine.model_config import load_budget_config
        return load_budget_config()
    except Exception:
        return None

from engine.message_format import (
    compose_prose_markers_prompt_block,
    load_prose_markers,
    prose_markers_fingerprint,
)
from engine.paths import data_root, resource_root

BASE = data_root()

ENGINE_USER_PROMPT_FORMAT = "2026.08"

# Keys that used to come from off/moderate/aggressive presets. They either
# disable a pipeline stage or are packing's job now — never re-apply them.
_STRIP_ECONOMY_KEYS = frozenset({
    "preset",
    "skip_validation_llm",
    "skip_narration_few_shot",
})


def sanitize_token_economy(raw) -> dict:
    """Keep numeric overlays; drop preset names and skip-lane flags."""
    if isinstance(raw, str):
        data: dict = {}
    elif isinstance(raw, dict):
        data = raw
    else:
        data = {}
    merged: dict = {}
    for k, v in data.items():
        if k in _STRIP_ECONOMY_KEYS or str(k).startswith("_"):
            continue
        if v is not None:
            merged[k] = v
    merged.setdefault("referenced_entities_max_hits", 5)
    merged.setdefault("referenced_entities_max_chars", 900)
    return merged


def apply_token_budget(context: dict) -> None:
    """Apply DB token-budget caps to context before prompt assembly."""
    te = context.get("token_economy") or {}
    te.setdefault("always_pruned_character_profiles", True)
    context["token_economy"] = te

    budget = _load_budget()
    if budget is None:
        return

    try:
        hist_turns = int(budget.history_turns or 10)
    except (TypeError, ValueError):
        hist_turns = 10
    row_cap = max(2, hist_turns * 2)
    context["max_his_size"] = row_cap
    te["max_history_turns"] = hist_turns
    hist = context.get("history")
    if isinstance(hist, list) and len(hist) > row_cap:
        context["history"] = hist[-row_cap:]

    try:
        snippet_cap = int(getattr(budget, "episodic_snippet_max_chars", 1200) or 1200)
    except (TypeError, ValueError):
        snippet_cap = 1200
    te["episodic_snippet_max_chars"] = max(220, snippet_cap)

    if budget.prompt_total_max_chars:
        te["prompt_total_max_chars"] = int(budget.prompt_total_max_chars)
    if budget.waterfall_tier1_history_chars:
        te["waterfall_tier1_history_chars"] = int(budget.waterfall_tier1_history_chars)

    chars = context.get("characters")
    if isinstance(chars, list) and len(chars) > budget.max_active_entities:
        uc = context.get("user_character") or ""
        user_entries = [c for c in chars if (c.get("name") or "").lower() == uc.lower()]
        other_entries = [c for c in chars if (c.get("name") or "").lower() != uc.lower()]
        context["characters"] = (user_entries + other_entries)[:budget.max_active_entities]

    if budget.rag_max_tokens and not te.get("rag_max_chars"):
        te["rag_max_chars"] = budget.rag_max_tokens * 4
        context["token_economy"] = te

    te["rag_min_score"] = float(budget.rag_min_score or 0)
    context["token_economy"] = te

    if not budget.inject_inactive_memos:
        context["_budget_suppress_inactive_memos"] = True

    context["token_economy"] = te


def resolve_token_economy(config: dict, init_preset: Optional[str] = None) -> dict:
    """World `system_runtime.token_economy` overlays. Preset names are ignored.

    ``init_preset`` is accepted for old /api/init callers and discarded.
    Window packing (`engine.model_context`) sizes prompts per model.
    """
    _ = init_preset
    raw_field = (config.get("system_runtime") or {}).get("token_economy")
    return sanitize_token_economy(raw_field)


_PROMPT_LIBRARY_CACHE: tuple[Optional[dict], float] = (None, 0.0)


def _load_prompt_library():
    global _PROMPT_LIBRARY_CACHE
    lib_path = Path(__file__).resolve().parents[2] / "prompts" / "library.yaml"
    mtime = lib_path.stat().st_mtime
    cached, cached_mtime = _PROMPT_LIBRARY_CACHE
    if cached is not None and cached_mtime == mtime:
        return cached
    with open(lib_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    _PROMPT_LIBRARY_CACHE = (data, mtime)
    return data


def _last_narrator_narration_string(history: list) -> str:
    """Extract narration field from the most recent narrator turn when stored as JSON."""
    import json

    for entry in reversed(history or []):
        if isinstance(entry, dict) and str(entry.get("role") or "").lower() == "narrator":
            content = str(entry.get("content") or "").strip()
            if not content:
                continue
            if content.startswith("{"):
                try:
                    doc = json.loads(content)
                    if isinstance(doc, dict) and isinstance(doc.get("narration"), str):
                        return doc["narration"].strip()
                except json.JSONDecodeError:
                    pass
            return content
        if isinstance(entry, str) and entry.strip():
            return entry.strip()
    return ""


def _output_contract_narration(markers=None, *, structured: bool = False) -> str:
    from engine.user_input_segments import normalize_prose_markers, wrap_pair

    table = normalize_prose_markers(markers)
    d_open, d_close = wrap_pair(table.get("dialogue") or "")
    t_open, t_close = wrap_pair(table.get("thought") or "")
    a_open, a_close = wrap_pair(table.get("action") or "")
    thought = (
        f"Internal thought uses {t_open}...{t_close}."
        if t_open
        else "Internal thought is unmarked when it appears in narration."
    )
    action = (
        f"Physical action uses {a_open}...{a_close}."
        if a_open
        else "Physical action is unmarked prose."
    )
    if structured:
        return f"""<output_contract>
Reply with one JSON object only: {{"narration": "...", "dialogue": [...]}}. No code fences, no text outside it, no XML tags.
- narration: descriptive prose only. Every NPC spoken line is replaced by exactly one marker [[D<n>:<Speaker>]] (D1, D2, … in story order). No spoken words in narration except markers.
- dialogue: one row per marker — {{"id": "D<n>", "speaker": "<roster name>", "text": "<spoken words only, no wrapping quotes, no Name: prefix>"}}.
FORBIDDEN inside narration: screenplay lines like Kim Pine: "Hello."; standalone "quoted speech"; unquoted banter lines that belong in dialogue[].
Example: "narration": "Mira sets the cup down. [[D1:Mira]] She does not wait for an answer." with "dialogue": [{{"id": "D1", "speaker": "Mira", "text": "You're late."}}]
Speakers are NPCs from <active_entities> or Narrator — never the player.
Inside narration: {thought} {action} No labels, headers, markup, or meta commentary.
Props match <active_entities> Inventory and Appearance — <history> does not override them.
</output_contract>"""
    if d_open:
        speak = f"Wrap spoken dialogue as {d_open}...{d_close}."
    else:
        speak = "Spoken dialogue is unmarked prose."
    return f"""<output_contract>
Write natural, flowing prose. Mix dialogue, action, and thought organically to create a cinematic flow.
{speak} {thought} {action}
Inside the prose itself: no labels, no headers, no markup, no meta commentary. Just the story.
Props match <active_entities> Inventory and Appearance — <history> does not override them.
</output_contract>"""


def _narrator_brief_from_context(context: Optional[dict] = None) -> str:
    """Session world narrator orders (`system_directive` + legacy `narrator_style`)."""
    ctx = context or {}
    cached = str(ctx.get("narrator_brief") or "").strip()
    if cached:
        return cached
    sm = ctx.get("state_manager")
    config = getattr(sm, "config", None) if sm is not None else None
    if isinstance(config, dict):
        return compose_narrator_brief(config)
    return ""


def _use_dramatic_protocol(context: Optional[dict]) -> bool:
    """Prose-first kinetic beats when both techniques and inventory are disabled."""
    if not context:
        return False
    systems = context.get("systems") or {}
    if systems.get("techniques") is False and systems.get("inventory") is False:
        return True
    return False


def _protocol_key_for_turn(tier: str, context: Optional[dict]) -> str:
    ctx = context or {}
    dpr_mode = str(ctx.get("_dpr_mode") or "").strip().lower()
    if dpr_mode == "social" or (not dpr_mode and tier == "tier3"):
        return "social"
    if _use_dramatic_protocol(ctx):
        return "dramatic"
    return "combat"


def _compile_system_prompt(
    tier: str,
    user_char: str,
    protocol_key: str,
    *,
    world_brief: str = "",
    markers=None,
    compact: bool = False,
    structured: bool = False,
) -> str:
    """System text with a single active protocol block (no protocol bleed)."""
    lib = _load_prompt_library()
    kernel = lib["kernel"]["content"].replace("{user_character}", user_char)
    style = lib["style"]["content"]
    proto_map = {
        "social": lib["social"]["content"],
        "combat": lib["combat"]["content"],
        "dramatic": lib["dramatic"]["content"],
    }
    protocol = proto_map.get(protocol_key, lib["combat"]["content"])
    parts = [kernel]
    brief = str(world_brief or "").strip()
    if brief:
        # After engine laws so hard rules stay authoritative; before protocol/style
        # so world voice steers tone for the active scene state.
        parts.append(f"<world_narrator_orders>\n{brief}\n</world_narrator_orders>")
    parts.append(compose_prose_markers_prompt_block(markers))
    if not compact:
        pov_block = (lib.get("pov_alignment") or {}).get("content", "").strip()
        if pov_block:
            parts.append(pov_block)
    parts.append(protocol)
    if not compact:
        parts.append(style)
        # Style demo must match the active protocol - a kinetic example on a social
        # turn both wastes budget and pulls the narrator toward action prose.
        example_key = "example_social" if protocol_key == "social" else "example"
        example_block = (lib.get(example_key) or {}).get("content", "").strip()
        if example_block:
            parts.append(example_block)
    parts.append(_output_contract_narration(markers, structured=structured))
    return "\n".join(parts)


def sanitize_kinetic_narration(text: str) -> str:
    """Replace legacy SOUND/IMPACT placeholders if the model still emits them."""
    if not text:
        return text
    text = re.sub(
        r"(?:releasing\s+(?:a\s+)?)?\*{1,3}\s*SOUND\s*/\s*IMPACT\s*\*{0,3}",
        "with a violent crack",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"\*{1,3}\s*SOUND\s*/\s*IMPACT\s*\*{0,3}",
        "a violent crack",
        text,
        flags=re.IGNORECASE,
    )
    return text


# Session-stable system prompt cache.
# Key: (tier, user_char_lower, compact_flag). All inputs are deterministic
# within a session; the cache avoids re-rendering the large YAML-compiled
# prompt strings on every turn.
_SYSTEM_PROMPT_CACHE: dict[tuple, str] = {}


def compile_system_prompt(
    tier: str,
    user_char: str,
    context: Optional[dict] = None,
    economy: Optional[dict] = None,
) -> str:
    economy = economy or {}
    protocol_key = _protocol_key_for_turn(tier, context)
    world_brief = _narrator_brief_from_context(context)
    markers = load_prose_markers()
    from engine.narration_panels.schemas import structured_narration_enabled

    structured = structured_narration_enabled(context)
    cache_key = (
        tier,
        (user_char or "").strip().lower(),
        protocol_key,
        bool(economy.get("compact_narration_system")),
        world_brief,
        prose_markers_fingerprint(markers),
        structured,
        9,  # bump when narration output contract / library.yaml revision changes
    )
    cached = _SYSTEM_PROMPT_CACHE.get(cache_key)
    if cached is not None:
        return cached
    compact = bool(economy.get("compact_narration_system"))
    result = _compile_system_prompt(
        tier,
        user_char,
        protocol_key,
        world_brief=world_brief,
        markers=markers,
        compact=compact,
        structured=structured,
    )
    _SYSTEM_PROMPT_CACHE[cache_key] = result
    return result


def _baseline_world_rules_text(state, max_chars: Optional[int] = None) -> str:
    """Full static world.json string fields in sorted key order (deterministic baseline)."""
    rules = getattr(state, "world_rules", None) or {}
    if not rules:
        return "No world-rule context loaded."
    chunks = []
    for key in sorted(rules.keys()):
        val = rules[key]
        if isinstance(val, str) and val.strip():
            chunks.append(f"## {key}\n{val.strip()}")
    text = "\n\n".join(chunks) if chunks else "No world-rule context loaded."
    if max_chars is not None and len(text) > max_chars:
        return text[: max_chars - 40].rstrip() + "\n\n[… world rules truncated …]"
    return text


_MARKUP_TAG_RE = re.compile(r"<(/?)([A-Za-z_][\w.\-]*)[^>]*?>")
_TRUNCATION_MARKER = "\n[… truncated …]"


def _unclosed_tags(text: str) -> List[str]:
    """Tag names left open by ``text``, outermost first."""
    stack: List[str] = []
    for match in _MARKUP_TAG_RE.finditer(text):
        if match.group(0).endswith("/>"):
            continue
        closing, name = match.group(1), match.group(2)
        if not closing:
            stack.append(name)
        elif name in stack:
            while stack and stack.pop() != name:
                pass
    return stack


def _clamp_plain_text(text: str, max_chars: Optional[int]) -> str:
    """Truncate to a char budget without leaving malformed markup behind.

    Prompt blocks are tag-wrapped, so a raw slice can end inside ``<memory_cont`` or drop
    the closing tag entirely — and the model imitates whatever shape it is shown. Cuts on
    a line boundary when one is near, discards a half-written tag, then re-closes whatever
    the kept text left open.
    """
    if max_chars is None or text is None or max_chars <= 0:
        return text or ""
    if len(text) <= max_chars:
        return text
    if max_chars <= len(_TRUNCATION_MARKER):
        return ""

    budget = max_chars - len(_TRUNCATION_MARKER)
    for _ in range(6):
        if budget <= 0:
            break
        head = text[:budget]
        last_open = head.rfind("<")
        if last_open > head.rfind(">"):
            head = head[:last_open]
        newline = head.rfind("\n")
        if newline > 0 and newline >= len(head) // 2:
            head = head[:newline]
        head = head.rstrip()
        closers = "".join(f"</{name}>" for name in reversed(_unclosed_tags(head)))
        out = head + _TRUNCATION_MARKER + (f"\n{closers}" if closers else "")
        if len(out) <= max_chars:
            return out
        budget -= max(1, len(out) - max_chars)
    return ""


def get_decision_system_prompt() -> str:
    """Load NPC decision system prompt from engine/prompts/library.yaml."""
    lib = _load_prompt_library()
    decision_block = lib.get("decision") or {}
    if isinstance(decision_block, dict):
        return str(decision_block.get("content") or "").strip()
    return str(decision_block).strip()


def get_prompt_library_section(name: str, *, default: str = "") -> str:
    """Load a named ``content`` block from engine/prompts/library.yaml."""
    lib = _load_prompt_library()
    block = lib.get(name) or {}
    if isinstance(block, dict):
        text = str(block.get("content") or "").strip()
    else:
        text = str(block or "").strip()
    return text or default


def get_analyst_extractor_system_prompt() -> str:
    return get_prompt_library_section(
        "analyst_extractor",
        default=(
            "You are a state extraction analyst. Return ONLY a valid JSON object "
            "matching the requested schema.\n"
            "CRITICAL: Never output literal placeholder text like 'TargetNPC' or 'Player'. "
            "You MUST resolve entity names to the actual character names present in the "
            "scene roster and message."
        ),
    )


def get_analyst_validator_system_prompt() -> str:
    return get_prompt_library_section(
        "analyst_validator",
        default="You are a transition logic validator. Return ONLY valid JSON.",
    )


def get_time_elapsed_classifier_system_prompt() -> str:
    return get_prompt_library_section(
        "time_elapsed_classifier",
        default=(
            "You classify whether narrative story time actually advanced this turn. "
            "Return ONLY valid JSON with story_time_advanced, confidence, and reason."
        ),
    )


def get_analyst_durable_gate_system_prompt() -> str:
    return get_prompt_library_section(
        "analyst_durable_gate",
        default=(
            "You gate durable simulation state for this turn. "
            "Return ONLY valid JSON with durable_change (none|yes), confidence, and reason."
        ),
    )


def _starting_scenario_prompt_block(context: dict, turn_count: int = 0) -> str:
    """Opening guidance (tone/stakes/approach) — not the physical location. Turn 0 only."""
    if int(turn_count or 0) > 0:
        return ""
    text = str(context.get("starting_scenario") or "").strip()
    if not text:
        return ""
    return (
        "<starting_scenario>\n"
        "This opening was already shown to the player as the session start. "
        "Continue from that situation; do not reprint or re-stage it.\n"
        "Honor CURRENT LOCATION in <session_snapshot> for continuity; if the beat clearly takes place elsewhere, write that setting consistently in narration—Python and the analyst sync durable scene state from your prose (no separate location field).\n"
        f"{text}\n"
        "</starting_scenario>\n\n"
    )


def compose_narrator_brief(config: Optional[dict] = None) -> str:
    """Join `system_directive` and legacy `narrator_style` into one standing prompt."""
    cfg = config or {}
    parts = []
    seen = set()
    for key in ("system_directive", "narrator_style"):
        text = str(cfg.get(key) or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        parts.append(text)
    return "\n\n".join(parts)

def prepend_style_reference(system: str, style_sample: str) -> str:
    s = (style_sample or "").strip()
    if not s:
        return system
    excerpt = s[:900].replace('"', "'")
    block = (
        f'<style_reference>\nExample of this character\'s voice:\n"{excerpt}"\n</style_reference>\n\n'
    )
    return block + (system or "")

def _detect_tier(user_input, context):
    lower = user_input.lower()
    state = context["state_manager"]
    
    tier1_keywords = ["domain expansion", "domain expand", "bankai", "ultimate", "maximum", "overdrive", "special attack", "field expansion"] 
    if any(k in lower for k in tier1_keywords):
        return "tier1"

    seen = context.get("seen_techniques",[])
    for tech_name in state.techniques.keys():
        if tech_name.lower() in lower and tech_name not in seen:
            return "tier1"

    tier2_keywords =["attack", "hit", "strike", "slash", "blast", "fire", "throw", "punch", "kick", "deploy", "activate", "counter", "block", "dodge"]
    if any(k in lower for k in tier2_keywords):
        return "tier2"

    return "tier3"

def _update_seen_techniques(user_input, context):
    state = context["state_manager"]
    seen = context.get("seen_techniques",[])
    lower = user_input.lower()
    for tech_name in state.techniques.keys():
        if tech_name.lower() in lower and tech_name not in seen:
            seen.append(tech_name)
    context["seen_techniques"] = seen

