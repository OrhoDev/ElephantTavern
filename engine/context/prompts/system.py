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
from engine.paths import data_root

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


def cast_for_prompt(context: dict, user_input: str, limit: int) -> list:
    """The people who get a full card this turn: the player, then whoever the line names.

    Only the prompt is limited. The live cast in ``context["characters"]`` is the scene.
    """
    chars = context["characters"]
    if limit <= 0 or len(chars) <= limit:
        return chars
    player = str(context.get("user_character") or "").lower()
    line = str(user_input or "").lower()

    def _rank(char: dict) -> int:
        name = str(char.get("name") or "").lower()
        if name == player:
            return 0
        return 1 if any(len(part) > 2 and part in line for part in name.split()) else 2

    return sorted(chars, key=_rank)[:limit]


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
    from engine.turn_history import compact_live_history

    compact_live_history(context)

    try:
        snippet_cap = int(getattr(budget, "episodic_snippet_max_chars", 1600) or 1600)
    except (TypeError, ValueError):
        snippet_cap = 1200
    te["episodic_snippet_max_chars"] = max(220, snippet_cap)

    if budget.prompt_total_max_chars:
        te["prompt_total_max_chars"] = int(budget.prompt_total_max_chars)
    if budget.waterfall_tier1_history_chars:
        te["waterfall_tier1_history_chars"] = int(budget.waterfall_tier1_history_chars)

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


def _output_contract_narration(
    markers=None,
    *,
    structured: bool = False,
    allow_scene_update: bool = False,
    light: bool = False,
) -> str:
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
    scene_json = ""
    if allow_scene_update:
        scene_json = (
            '- scene_update: authored place name when this beat is at a different named establishment '
            'than <now>; empty string when the beat stays at the place in <now>. The curb and the '
            'sidewalk of that place keep its name, and a generic kind (cafe, road) names that kind. '
            'Python commits location strictly from this field.\n'
            '- present: omit when company is unchanged. On a stay, list everyone still with the '
            'player so omitted names leave. On a move, list who leaves with the player. A local of '
            'the place in <now> stays off that list unless the player asked them to come. Someone '
            'already at the new place may be met there and is listed too. Omitting '
            'present on a move keeps the people already with the player. Use exact roster names only.\n'
        )
    scene_tag = ""
    if allow_scene_update:
        scene_tag = (
            "The sentence count is the prose only. When this beat is at a different named "
            "establishment than <now>, open with <scene_update>Exact site name</scene_update> "
            "before any prose, using an authored place name. The curb and the sidewalk of the "
            "place in <now> keep that place's name, and a generic kind names that kind. Python "
            "updates location from that tag alone. Omit the tag while the beat stays there.\n"
            "On a move, after the place tag, one <present>Roster Name</present> per person who "
            "leaves with the player. A local of the place in <now> stays off that list unless "
            "the player asked them to come. Someone already at the new place, such as a person last "
            "left there, may be met there: list them too. Omitting <present> on a move keeps the people already "
            "with the player. When the player goes without them, write <present>none</present>. "
            "On a stay, list everyone still with the player. Dialogue alone does "
            "not add a character to the cast. Use exact roster names only.\n"
        )
    if structured:
        # One reply shape for every model: markers in narration, words in dialogue[].
        # Craft lives in <style_constraints> on full models. Small models get a short
        # contract so they are not also asked to satisfy a style essay.
        staging = (
            "Inside narration: staging and timing only; NPC physical action is unmarked prose "
            "(not asterisk wrappers — those are for <player_prose> in <user_action>)."
        )
        if light:
            craft = f"{staging}\n"
        else:
            craft = f"{staging} No labels, headers, or meta commentary.\n"
        return f"""<output_contract>
Reply with one JSON object only: {{"narration": "...", "dialogue": [...]}}. No code fences, no text outside it, no XML tags.
- narration: staging and timing. Each spoken line is a marker [[D1:Name]], [[D2:Name]], counting from 1; Name must match the roster speaker string exactly (e.g. [[D1:Name]]). Spoken words do not go in narration.
- dialogue: one row per marker, same order — {{"id": "D1", "speaker": "<roster name>", "text": "<spoken words only, no wrapping quotes, no Name: prefix>"}}.
{scene_json}FORBIDDEN inside narration: screenplay lines (a name, a colon, then a quote) and standalone quoted speech.
{craft}
Clothing and body from Appearance stay true (look and worn clothes, not a mandate to keep held props in hand). A portrait pose is not an action this turn. Do not put an inventory item in someone's hands unless <user_action>, <history>, or combat already has it out.
Speakers are NPCs from <active_entities> or Narrator, never the player.
</output_contract>"""
    if d_open:
        speak = f"Wrap spoken dialogue as {d_open}...{d_close}."
    else:
        speak = "Spoken dialogue is unmarked prose."
    return f"""<output_contract>
{speak} {thought} {action}
Inside the prose itself: no headers, labels, markup, or meta commentary.
{scene_tag}</output_contract>"""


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


_KERNEL_VOICE_LAW = re.compile(
    r"6\.\s+VOICE\.\s+(?:Let|Follow) <world_narrator_orders> (?:set the voice and texture of the prose|for how the prose should sound)\."
    r"(?:\s+Use <style_constraints> (?:for anything those orders leave open|only for what those orders do not cover)\.)?",
    re.MULTILINE,
)


def _voice_law_for_injected_blocks(kernel: str, *, brief: bool, inject_style: bool) -> str:
    """Name only the voice blocks this compile actually emits."""
    if not kernel:
        return kernel
    if brief and inject_style:
        return kernel
    if brief:
        replacement = "6. VOICE. Let <world_narrator_orders> set the voice and texture of the prose."
    elif inject_style:
        replacement = "6. VOICE. Let <style_constraints> set the voice and texture of the prose."
    else:
        replacement = ""
    updated, n = _KERNEL_VOICE_LAW.subn(replacement, kernel, count=1)
    if n:
        return re.sub(r"\n{3,}", "\n\n", updated)
    return kernel


def _library_section_text(lib: dict, name: str) -> str:
    block = lib.get(name) or {}
    if isinstance(block, dict):
        shipped = str(block.get("content") or "").strip()
    else:
        shipped = str(block or "").strip()
    from engine.prompt_overrides import resolve_section

    return resolve_section(name, shipped).strip()


def _compile_system_prompt(
    tier: str,
    user_char: str,
    protocol_key: str,
    *,
    world_brief: str = "",
    markers=None,
    compact: bool = False,
    light: bool = False,
) -> str:
    """System text with a single active protocol block (no protocol bleed)."""
    from engine.prompt_overrides import section_is_customized
    from engine.user_input_segments import DEFAULT_PROSE_MARKERS, normalize_prose_markers

    lib = _load_prompt_library()
    kernel = _library_section_text(lib, "kernel").replace("{user_character}", user_char)
    style = _library_section_text(lib, "style")
    protocol = _library_section_text(lib, protocol_key)
    if not protocol:
        protocol = _library_section_text(lib, "combat")
    brief = str(world_brief or "").strip()
    inject_style = True
    if brief and not section_is_customized("style"):
        # World orders own voice; shipped style only restates kernel laws.
        inject_style = False
    # Compact/light compiles omit the shipped style block. Recap lives in kernel rule 7.
    style_text = ""
    if inject_style:
        if (compact or light) and not section_is_customized("style"):
            style_text = ""
        elif style:
            style_text = style
    kernel = _voice_law_for_injected_blocks(
        kernel, brief=bool(brief), inject_style=bool(style_text)
    )
    parts: list[str] = []
    if kernel:
        parts.append(kernel)
    # Default quote/asterisk markers are already parsed into <user_action> XML.
    # Only teach a legend when the host customized wrappers.
    marker_table = normalize_prose_markers(markers)
    if marker_table != normalize_prose_markers(DEFAULT_PROSE_MARKERS):
        markers_block = compose_prose_markers_prompt_block(
            marker_table,
            audience="player",
        )
        if markers_block.strip():
            parts.append(markers_block)
    if protocol:
        parts.append(protocol)
    if style_text:
        parts.append(style_text)
    if brief:
        # After engine style so world voice wins density/tone. The tagged
        # output contract is appended by compile_system_prompt so it stays last.
        parts.append(f"<world_narrator_orders>\n{brief}\n</world_narrator_orders>")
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


def _authored_place_rows(context: Optional[dict]) -> list:
    """Catalog sites the place-tag samples may name. Session cast stays out of this."""
    ctx = context or {}
    sm = ctx.get("state_manager")
    authored = getattr(sm, "locations", None) if sm is not None else None
    if not authored and isinstance(ctx.get("locations"), list):
        authored = ctx.get("locations")
    return [row for row in (authored or []) if isinstance(row, dict)]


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
    allow_scene_update = False
    if context:
        try:
            from engine.session_locks import is_location_locked

            allow_scene_update = not is_location_locked(context)
        except Exception:
            pass
    from engine.narration_panels.tagged_prose import scene_example_place_names

    place_rows = _authored_place_rows(context)
    current_scene = str((context or {}).get("scene") or "").strip()
    cache_key = (
        tier,
        (user_char or "").strip().lower(),
        protocol_key,
        bool(economy.get("compact_narration_system")),
        world_brief,
        prose_markers_fingerprint(markers),
        allow_scene_update,
        bool(economy.get("light_dialogue_contract")) or bool(economy.get("compact_narration_system")),
        tuple(
            str(row.get("name") or "").strip()
            for row in ((context or {}).get("characters") or [])
            if isinstance(row, dict) and not row.get("is_player") and str(row.get("name") or "").strip()
        ),
        tuple(scene_example_place_names(place_rows, current_scene=current_scene)),
        current_scene.lower(),
        48,  # bump when narration output contract / library.yaml revision changes
    )
    from engine.prompt_overrides import overrides_fingerprint

    cache_key = cache_key + (overrides_fingerprint(),)
    cached = _SYSTEM_PROMPT_CACHE.get(cache_key)
    if cached is not None:
        return cached
    compact = bool(economy.get("compact_narration_system"))
    light = bool(economy.get("light_dialogue_contract")) or compact
    result = _compile_system_prompt(
        tier,
        user_char,
        protocol_key,
        world_brief=world_brief,
        markers=markers,
        compact=compact,
        light=light,
    )
    from engine.narration_panels.tagged_prose import compose_tagged_prose_output_contract

    roster = (context or {}).get("characters") or []
    contract = compose_tagged_prose_output_contract(
        roster,
        allow_scene_update=allow_scene_update,
        light=light,
        player_name=user_char,
        places=place_rows,
        current_scene=current_scene,
    ).strip()
    result = f"{result.rstrip()}\n{contract}" if result.strip() else contract
    _SYSTEM_PROMPT_CACHE[cache_key] = result
    return result


# Fight procedure and body-mechanics sections. Social turns keep setting,
# factions, and places. Any key that starts with "physics" is the same lane
# (physics, physics_and_combat, physics_and_anatomy).
_SOCIAL_OMIT_WORLD_RULE_KEYS = frozenset({
    "physics",
    "physics_and_combat",
    "physics_and_anatomy",
    "rules_of_the_underground",
})


def _norm_world_rule_key(key: str) -> str:
    return str(key or "").strip().lower().replace("-", "_").replace(" ", "_")


def social_world_rule_omit_keys(rules) -> frozenset:
    """World-rule keys a social narrator turn does not need in order to avoid lying."""
    skip = set(_SOCIAL_OMIT_WORLD_RULE_KEYS)
    if isinstance(rules, dict):
        for key in rules:
            norm = _norm_world_rule_key(key)
            if norm.startswith("physics"):
                skip.add(norm)
    return frozenset(skip)


def _baseline_world_rules_text(
    state,
    max_chars: Optional[int] = None,
    *,
    omit_keys: Optional[frozenset] = None,
) -> str:
    """Full static world.json string fields in sorted key order (deterministic baseline)."""
    rules = getattr(state, "world_rules", None) or {}
    if not rules:
        return ""
    skip = omit_keys or frozenset()
    chunks = []
    for key in sorted(rules.keys()):
        if _norm_world_rule_key(key) in skip:
            continue
        val = rules[key]
        if isinstance(val, str) and val.strip():
            chunks.append(f"## {key}\n{val.strip()}")
    text = "\n\n".join(chunks) if chunks else ""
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


def _truncate_at_word_boundary(text: str, max_chars: int) -> str:
    """Trim prose on a sentence or word boundary — never mid-token."""
    s = str(text or "").strip()
    if max_chars <= 0 or len(s) <= max_chars:
        return s
    head = s[:max_chars].rstrip()
    # Prefer a completed sentence when at least half the budget remains.
    sentence_end = -1
    for i, ch in enumerate(head):
        if ch in ".!?" and i + 1 < len(head) and head[i + 1] in " \n\"'”’)":
            sentence_end = i
        elif ch in ".!?" and i + 1 == len(head):
            sentence_end = i
    if sentence_end >= max(0, int(max_chars * 0.5) - 1):
        head = head[: sentence_end + 1].rstrip()
    elif " " in head:
        head = head.rsplit(" ", 1)[0].rstrip()
    for q in ("'", '"', "\u2018", "\u201c"):
        if head.count(q) % 2:
            head += q
    if head.endswith((".", "!", "?")):
        return head
    return head.rstrip(".,;:-") + "…"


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
    """NPC decision system prose, with host overrides applied."""
    return get_prompt_library_section("decision")


def get_prompt_library_section(name: str, *, default: str = "") -> str:
    """Named prose block: host override, else library.yaml, else ``default``."""
    lib = _load_prompt_library()
    block = lib.get(name) or {}
    if isinstance(block, dict):
        text = str(block.get("content") or "").strip()
    else:
        text = str(block or "").strip()
    shipped = text or default
    from engine.prompt_overrides import SECTION_IDS, resolve_section

    resolved = resolve_section(name, shipped).strip()
    if name in SECTION_IDS:
        return resolved
    return resolved or default


def get_prose_craft_authoring_prompt() -> str:
    """Craft guidance for Studio Architect (writer). Not for analyst or intent."""
    return get_prompt_library_section(
        "prose_craft_authoring",
        default=(
            "PROSE CRAFT: Write direct, varied sentences with active verbs and plain "
            "punctuation. Give each character distinct vocabulary, motives, and uneven human speech."
        ),
    )


def get_analyst_extractor_system_prompt() -> str:
    return get_prompt_library_section(
        "analyst_extractor",
        default=(
            "You are a state extraction analyst. Return ONLY a valid JSON object matching "
            "the requested schema. Record durable state changes (inventory, relations, "
            "knowledge, itinerary, time skips) using real names from SCENE ROSTER and the turn."
        ),
    )


def get_analyst_validator_system_prompt() -> str:
    return get_prompt_library_section(
        "analyst_validator",
        default=(
            "You are a transition logic validator. Return ONLY valid JSON. "
            "Flag proposed changes that contradict the turn or ground truth, and ignore emotional tone."
        ),
    )


def get_time_elapsed_classifier_system_prompt() -> str:
    return get_prompt_library_section(
        "time_elapsed_classifier",
        default=(
            "Confirm elapsed time only for a performed time cut or montage that already "
            "happened in the prose. Exclude plans, invitations, questions, and scheduling."
        ),
    )


def _starting_scenario_prompt_block(context: dict, turn_count: int = 0) -> str:
    """Opening oil (tone/stakes/approach) — not the physical location.

    Stays in the volatile prompt tail while ``context["starting_scenario"]`` is
    set and not cleared. The first history epoch compact clears the text and
    ``starting_scenario_active`` so the story can evolve without re-staging the
    Deploy opening. ``turn_count`` is unused (kept for call-site compatibility).
    """
    _ = turn_count
    if context.get("starting_scenario_active") is False:
        return ""
    text = str(context.get("starting_scenario") or "").strip()
    if not text:
        return ""
    from engine.prompt_markup import prompt_xml_block

    preamble = (
        "The player has already seen this opening. Continue forward from it without "
        "re-staging it. These sentences are not the location of this beat."
    )
    return prompt_xml_block("starting_scenario", text, preamble=preamble, trailing_newlines=2)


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

def _update_seen_techniques(user_input, context):
    state = context["state_manager"]
    seen = context.get("seen_techniques",[])
    lower = user_input.lower()
    for tech_name in state.techniques.keys():
        if tech_name.lower() in lower and tech_name not in seen:
            seen.append(tech_name)
    context["seen_techniques"] = seen

