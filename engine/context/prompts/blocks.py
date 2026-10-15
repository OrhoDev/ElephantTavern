"""Prompt block builders used by build_prompt / build_decision_prompt."""

from __future__ import annotations

import re
from typing import Optional

from engine.agenda_manager import get_active_agendas
from engine.analyst.attributes import filter_attributes_for_prompt, is_mood_attribute
from engine.inventory import format_inventory_for_prompt
from engine.memory_store import (
    get_active_relations,
    get_entity_ids_by_names,
    get_entity_voice,
    resolve_entity_attributes_for_context,
    world_id_from_context,
)
from engine.relationship_context import (
    format_edge_with_backstory,
    resolve_relationship_backstory,
)
from engine.context.prompts.system import _clamp_plain_text, _truncate_at_word_boundary


def _humanize_schema_field_name(name: str) -> str:
    return str(name or "").replace("_", " ").strip().title() or str(name)


def _format_world_field_value(val) -> str:
    if val is None or val == "":
        return ""
    if isinstance(val, list):
        return ", ".join(str(x).strip() for x in val if str(x).strip())
    return str(val).strip()


def _world_fields_prompt_lines(character: dict, context: dict) -> list:
    """Inject character_schema values - setting identity (lore layer), not combat mechanics."""
    sm = context.get("state_manager")
    if sm is None:
        return []
    cfg = getattr(sm, "config", None) or {}
    wf = character.get("world_fields")
    if not isinstance(wf, dict) or not wf:
        return []
    schema = cfg.get("character_schema") or []
    ordered_keys: list[str] = []
    seen: set[str] = set()
    for row in schema:
        if isinstance(row, dict):
            nm = str(row.get("name") or "").strip()
            if nm and nm not in seen:
                ordered_keys.append(nm)
                seen.add(nm)
    for k in wf:
        ks = str(k).strip()
        if ks and ks not in seen:
            ordered_keys.append(ks)
            seen.add(ks)
    lines: list[str] = []
    social = _narrator_social_scene(context)
    for key in ordered_keys:
        if social and str(key).strip().lower() in _SOCIAL_OMIT_WORLD_FIELD_KEYS:
            continue
        val = _format_world_field_value(wf.get(key))
        if not val:
            continue
        lines.append(f"**{_humanize_schema_field_name(key)}:** {val}")
    return lines


def _narrator_social_scene(context: Optional[dict]) -> bool:
    ctx = context if isinstance(context, dict) else {}
    if ctx.get("combat_active"):
        return False
    return str(ctx.get("_dpr_mode") or "").strip().lower() == "social"


_SOCIAL_OMIT_WORLD_FIELD_KEYS = frozenset(
    {"level", "rating", "band_affiliation", "combat_behavior", "base_techniques"}
)


def _char_to_narrator_block(
    character,
    turn_count: int = 0,
    context=None,
    force_pruned: bool = False,
    entity_attrs: dict | None = None,
    omit_voice_examples: bool = False,
):
    from engine.context.runtime import is_session_player, user_character_label_for_prompt
    from engine.combat_state import format_vitals_line
    from engine.catalog_patches import format_technique_id_list

    attrs = entity_attrs if isinstance(entity_attrs, dict) else {}
    sm = (context or {}).get("state_manager")
    catalog = getattr(sm, "techniques_catalog", None) if sm is not None else None
    if not isinstance(catalog, dict):
        catalog = None
    base_techniques = format_technique_id_list(
        character.get("base_techniques") or [],
        attrs,
        catalog=catalog,
    )
    unlocked_techniques = format_technique_id_list(
        character.get("state", {}).get("unlocked_techniques") or [],
        attrs,
        catalog=catalog,
    )

    ctx = context or {}
    social_narrator = _narrator_social_scene(ctx)
    vitals_line = format_vitals_line(character, ctx) if not social_narrator else ""
    user = user_character_label_for_prompt(ctx)
    world = ""
    sm = ctx.get("state_manager")
    if sm is not None and hasattr(sm, "world_name"):
        world = sm.world_name or ""

    profile_bits = []
    for label, fld in (
        ("Gender", "gender"),
        ("Height", "height"),
        ("Species", "species"),
        ("Eyes", "eye_color"),
        ("Favorite food", "fav_food"),
    ):
        v = character.get(fld)
        if v is not None and str(v).strip():
            profile_bits.append(f"**{label}:** {v}")

    from engine.authoring import character_example_dialogue_for_prompt, expand_dialogue_placeholders
    from engine.inventory import effective_inventory_for_character

    char_name = str(character.get("name") or "")

    def _expand_profile_text(text: str) -> str:
        raw = str(text or "").strip()
        if not raw:
            return ""
        return expand_dialogue_placeholders(raw, user=user, character_name=char_name, world=world)

    char_name_lower = str(character.get("name") or "").lower()
    _recently_spoke = False
    if turn_count > 0 and char_name_lower:
        recent_hist = (ctx.get("history") or [])[-8:]
        for offset, h_line in enumerate(recent_hist):
            idx = max(0, len(ctx.get("history") or []) - len(recent_hist)) + offset
            from engine.turn_history import history_entry_content

            if char_name_lower in history_entry_content(h_line, index=idx).lower():
                _recently_spoke = True
                break

    use_full_example = (turn_count == 0 and not force_pruned) or not _recently_spoke

    example_full = character_example_dialogue_for_prompt(
        character,
        user=user,
        world=world,
        max_chars=900,
        cadence=True,
    )
    example_block_full = ""
    example_block_pruned = ""
    if example_full:
        example_block_full = (
            "\n**Example dialogue (voice reference - do not copy verbatim):**\n"
            f"{example_full}\n"
        )
    if not use_full_example:
        anchor = character_example_dialogue_for_prompt(
            character,
            user=user,
            world=world,
            voice_anchor_only=True,
            cadence=True,
        )
        if anchor:
            example_block_pruned = f"\n**Voice:** {anchor}\n"

    extra = ("\n" + "\n".join(profile_bits)) if profile_bits else ""
    world_field_lines = _world_fields_prompt_lines(character, ctx)

    systems = ctx.get("systems") or {}
    use_inventory = bool(ctx.get("use_inventory", True))
    inventory_enabled = use_inventory and systems.get("inventory", True) is not False
    _item_catalog = None
    if sm is not None:
        _item_catalog = getattr(sm, "items_catalog", None)
    _inv_list = effective_inventory_for_character(character, attrs, catalog=_item_catalog)
    inv_full = (
        format_inventory_for_prompt(_inv_list, max_chars=320, catalog=_item_catalog)
        if inventory_enabled
        else "suppressed (inventory system disabled)"
    )
    inv_pruned = (
        format_inventory_for_prompt(_inv_list, max_chars=200, catalog=_item_catalog)
        if inventory_enabled
        else "suppressed (inventory system disabled)"
    )

    is_npc_profile = not is_session_player(character, ctx)

    if turn_count == 0 and not force_pruned:
        lines = [f"## {character['name']}{extra}"]
        if vitals_line:
            lines.append(vitals_line)
        appearance = _expand_profile_text(character.get('appearance', ''))
        if appearance:
            lines.append(f"**Appearance:** {appearance}")
        if (
            not social_narrator
            and inv_full
            and inv_full != "suppressed for this RP style"
        ):
            lines.append(f"**Inventory:** {inv_full}")
        lines.extend(world_field_lines)
        goals = ", ".join(character.get('goals', []))
        if goals:
            lines.append(f"**Goals:** {goals}")
        psychology = _expand_profile_text(
            character.get('psychology_and_rp') or character.get('personality') or ''
        )
        if psychology:
            lines.append(f"**Psychology:** {psychology}")
        speech = _expand_profile_text(character.get('speech_style') or '')
        if speech:
            lines.append(f"**Speech Style:** {speech}")
        if not social_narrator:
            if base_techniques != 'none':
                lines.append(f"**Base Techniques:** {base_techniques}")
            if unlocked_techniques != 'none':
                lines.append(f"**Unlocked Techniques:** {unlocked_techniques}")
        if example_block_full and not is_npc_profile and not omit_voice_examples:
            lines.append(example_block_full)
        return "\n".join(lines)
    else:
        lines = [f"## {character['name']}"]
        if vitals_line:
            lines.append(vitals_line)
        appearance = _expand_profile_text(character.get("appearance", ""))
        if appearance:
            lines.append(f"**Appearance:** {appearance}")
        if (
            not social_narrator
            and inv_pruned
            and inv_pruned != "suppressed for this RP style"
        ):
            lines.append(f"**Inventory:** {inv_pruned}")
        lines.extend(world_field_lines)
        if not social_narrator:
            combat_b = _expand_profile_text(character.get("combat_behavior") or "")
            if combat_b:
                if len(combat_b) > 240:
                    combat_b = _truncate_at_word_boundary(combat_b, 240)
                lines.append(f"**Combat behavior:** {combat_b}")
            if base_techniques != 'none':
                lines.append(f"**Base Techniques:** {base_techniques}")
            if unlocked_techniques != 'none':
                lines.append(f"**Unlocked Techniques:** {unlocked_techniques}")
        goals = ", ".join(character.get("goals") or [])
        if goals:
            lines.append(f"**Goals:** {goals}")
        speech = _expand_profile_text(character.get("speech_style") or "")
        if speech:
            lines.append(f"**Speech Style:** {speech}")
        stance = _character_scene_stance_line(character, ctx)
        if stance:
            lines.append(f"**Scene stance:** {stance}")
        psych = _expand_profile_text(
            character.get("psychology_and_rp") or character.get("personality") or ""
        )
        if psych:
            if len(psych) > 420:
                psych = _truncate_at_word_boundary(psych, 420)
            lines.append(f"**Psychology:** {psych}")
        if not is_npc_profile:
            if not omit_voice_examples and use_full_example and example_block_full:
                lines.append(example_block_full)
            elif not omit_voice_examples and example_block_pruned:
                lines.append(example_block_pruned)
        return "\n".join(lines)


def _build_combat_status_block(context, characters=None):
    from engine.combat_state import build_combat_status_block

    return build_combat_status_block(context, characters)


def _names_match_fuzzy(a: str, b: str) -> bool:
    """Loose name match for relationship/enemy keys vs roster display names."""
    x = str(a or "").strip().lower()
    y = str(b or "").strip().lower()
    if not x or not y:
        return False
    if x == y:
        return True
    return x in y or y in x


def _character_present_in_scene(name: str, scene_chars: list) -> bool:
    return any(_names_match_fuzzy(name, str(c.get("name") or "")) for c in scene_chars if isinstance(c, dict))


def _visible_history_beat_count(context: dict) -> int:
    """Story beats represented in the rolling ``history`` tail (player rows, capped)."""
    history = context.get("history") or []
    if not history:
        return 0
    from engine.turn_history import ROLE_PLAYER, history_entry_role

    beats = sum(
        1
        for i, entry in enumerate(history)
        if history_entry_role(entry, index=i) == ROLE_PLAYER
    )
    if beats <= 0:
        beats = max(1, (len(history) + 1) // 2)
    te = context.get("token_economy") if isinstance(context.get("token_economy"), dict) else {}
    pack = te.get("_context_pack") if isinstance(te.get("_context_pack"), dict) else {}
    try:
        cap = int(pack.get("history_turns") or 0)
    except (TypeError, ValueError):
        cap = 0
    if cap <= 0:
        try:
            cap = max(1, int(context.get("max_his_size") or 5) // 2)
        except (TypeError, ValueError):
            cap = 1
    return min(beats, cap)


def history_window_turn_numbers(context: dict) -> list[int]:
    """Turn numbers already quoted in `<history>`; memory lanes must not repeat them.

    After turn N finishes, ``turn_count`` is N while the beat is still held in
    ``_pending_turn`` — ``<history>`` only gains it on the next submit. Exclude
    against the last committed history beat, not the pending story number.
    """
    try:
        current_turn = int(context.get("turn_count") or 0)
    except (TypeError, ValueError):
        return []
    beats = _visible_history_beat_count(context)
    if current_turn <= 0 or beats <= 0:
        return []
    last_visible = current_turn
    pending = context.get("_pending_turn")
    if isinstance(pending, dict):
        try:
            pending_turn = int(pending.get("turn_number") or 0)
        except (TypeError, ValueError):
            pending_turn = 0
        if pending_turn > 0 and pending_turn == current_turn:
            last_visible = current_turn - 1
    if last_visible <= 0:
        return []
    first_visible = max(1, last_visible - beats + 1)
    return list(range(first_visible, last_visible + 1))


def strip_injectable_history_overlap(
    injectable: dict,
    context: dict,
) -> dict:
    """Remove episodic rows for turns already present in `<history>`."""
    if not injectable:
        return {}
    excluded = set(history_window_turn_numbers(context))
    if not excluded:
        return dict(injectable)
    return {
        int(turn_no): row
        for turn_no, row in injectable.items()
        if int(turn_no) not in excluded
    }


def _live_relation_label(row: dict) -> str:
    """Memo when present, else live predicate/valence (SQLite beats card labels)."""
    memo = str(row.get("memo") or "").strip()
    if memo:
        return memo
    pred = str(row.get("predicate") or "").strip()
    if not pred:
        return ""
    valence = str(row.get("valence") or "").strip()
    return f"{pred} ({valence})" if valence else pred


def _live_relation_for_pair(rows: list, subject: str, obj: str) -> str:
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if _names_match_fuzzy(subject, str(row.get("subject") or "")) and _names_match_fuzzy(
            obj, str(row.get("object") or "")
        ):
            label = _live_relation_label(row)
            if label:
                return label
    return ""


def _build_scene_social_map(context: dict) -> str:
    """
    Social edges among everyone in the scene (PC + NPCs), from card relationships,
    enemies lists, and cross-references. Used by NPC intent and narrator prompts.
    Live ``relations.memo`` wins over static card labels when both exist.
    """
    from engine.context.runtime import character_matches_user_token, get_active_character
    scene_chars = [c for c in (context.get("characters") or []) if isinstance(c, dict)]
    if not scene_chars:
        return "No characters in scene."
    try:
        world_id = world_id_from_context(context)
    except ValueError:
        world_id = None
    ut = context.get("user_character") or ""
    pc = get_active_character(context, ut)
    live_rels = get_active_relations(context.get("memory_session_id"), context) or []
    lines: list[str] = []

    for char in scene_chars:
        cname = str(char.get("name") or "Unknown").strip()
        bits: list[str] = []
        covered: set[str] = set()

        for target, rel in (char.get("state") or {}).get("relationships", {}).items():
            t = str(target or "").strip()
            if not t:
                continue
            if not _character_present_in_scene(t, scene_chars):
                continue
            covered.add(t.lower())
            memo = _live_relation_for_pair(live_rels, cname, t)
            if memo:
                bits.append(f"{t} — {memo}")
            else:
                backstory = resolve_relationship_backstory(char, t, world_id=world_id)
                bits.append(
                    format_edge_with_backstory(
                        t, str(rel or "").strip(), backstory, max_backstory=140
                    )
                )

        for enemy in char.get("enemies") or []:
            en = str(enemy or "").strip()
            if not en:
                continue
            if _character_present_in_scene(en, scene_chars):
                bits.append(f"{en} (declared enemy)")
            elif pc and not character_matches_user_token(char, ut):
                if _names_match_fuzzy(en, str(pc.get("name") or "")):
                    bits.append(f"{pc.get('name')} (declared enemy - player)")

        if pc and not character_matches_user_token(char, ut):
            pc_name = str(pc.get("name") or "Player")
            for enemy in pc.get("enemies") or []:
                if _names_match_fuzzy(enemy, cname):
                    bits.append(f"toward {pc_name}: enemy (player declared)")
            for target, rel in (pc.get("state") or {}).get("relationships", {}).items():
                if _names_match_fuzzy(target, cname):
                    memo = _live_relation_for_pair(live_rels, pc_name, cname)
                    if memo:
                        bits.append(f"toward {pc_name} — {memo}")
                    else:
                        backstory = resolve_relationship_backstory(pc, cname, world_id=world_id)
                        bits.append(
                            "toward "
                            + format_edge_with_backstory(
                                pc_name, str(rel or "").strip(), backstory, max_backstory=140
                            )
                        )

        for row in live_rels:
            if not isinstance(row, dict):
                continue
            memo = _live_relation_label(row)
            if not memo:
                continue
            if not _names_match_fuzzy(cname, str(row.get("subject") or "")):
                continue
            obj = str(row.get("object") or "").strip()
            if not obj or not _character_present_in_scene(obj, scene_chars):
                continue
            if obj.lower() in covered:
                continue
            covered.add(obj.lower())
            bits.append(f"{obj} — {memo}")

        if bits:
            deduped = list(dict.fromkeys(bits))
            lines.append(f"- {cname}: " + "; ".join(deduped))

    if not lines:
        return "No established relationships in scene data - infer hostility from psychology, goals, and world lore."
    body = "\n".join(lines)
    if len(body) > _SCENE_SOCIAL_MAP_MAX_CHARS:
        kept: list[str] = []
        for line in lines:
            candidate = "\n".join(kept + [line])
            if len(candidate) > _SCENE_SOCIAL_MAP_MAX_CHARS:
                break
            kept.append(line)
        if kept:
            body = "\n".join(kept)
        else:
            body = _truncate_at_word_boundary(lines[0], _SCENE_SOCIAL_MAP_MAX_CHARS)
    return body


def _character_scene_stance_line(character: dict, context: dict) -> str:
    """One-line stance summary for pruned narrator profiles (keeps hostility visible)."""
    from engine.context.runtime import character_matches_user_token, get_active_character
    scene_chars = [c for c in (context.get("characters") or []) if isinstance(c, dict)]
    name = str(character.get("name") or "").strip()
    if not name:
        return ""
    ut = context.get("user_character") or ""
    pc = get_active_character(context, ut)
    bits: list[str] = []
    for target, rel in (character.get("state") or {}).get("relationships", {}).items():
        if _character_present_in_scene(target, scene_chars):
            bits.append(f"{target} ({rel})")
    for enemy in character.get("enemies") or []:
        if _character_present_in_scene(enemy, scene_chars):
            bits.append(f"{enemy} (enemy)")
        elif pc and _names_match_fuzzy(enemy, str(pc.get("name") or "")):
            bits.append(f"{pc.get('name')} (enemy)")
    if pc and not character_matches_user_token(character, ut):
        for enemy in pc.get("enemies") or []:
            if _names_match_fuzzy(enemy, name):
                bits.append(f"player {pc.get('name')} is hostile")
    return "; ".join(bits[:4])


# Attribute categories suppressed from the deterministic state block because they are
# already rendered elsewhere (character profile block) or are noisy shim data.
_SUPPRESSED_ATTR_CATEGORIES = frozenset({"profile", "legacy", "world", "procedural_rule"})


_OFFSCENE_RELATION_MAX_LINES = 12
_SCENE_SOCIAL_MAP_MAX_CHARS = 1400


def _build_deterministic_state_block(context, *, slim_for_narrator: bool = False) -> str:
    """Bulk-fetch active character attributes from the DB for the prompt state block."""
    from engine.context.runtime import is_session_player

    chars = context.get("characters") or []
    session_id = context.get("memory_session_id")
    te = context.get("token_economy") or {}
    max_chars = int(te.get("max_state_chars") or 3000)

    try:
        wid = world_id_from_context(context)
    except ValueError:
        return "No dynamic entity state tracked."

    agendas_by_name: dict = {}
    if get_active_agendas and session_id:
        try:
            agendas = get_active_agendas(session_id, world_id=wid, context=context)
        except ValueError:
            agendas = []
        for a in agendas:
            agendas_by_name.setdefault(a["entity_name"], []).append(a)

    char_names = [c.get("name") for c in chars if c.get("name")]
    name_to_eid = (
        get_entity_ids_by_names(char_names, world_id=wid)
        if char_names
        else {}
    )
    eid_list = list(name_to_eid.values())
    all_attrs = resolve_entity_attributes_for_context(eid_list, context) if eid_list else {}

    lines: list[str] = []
    for c in chars:
        name = c.get("name")
        eid = name_to_eid.get(name)
        if not eid:
            continue

        attrs = filter_attributes_for_prompt(all_attrs.get(eid, {}))
        if is_session_player(c, context):
            attrs = {k: v for k, v in attrs.items() if not is_mood_attribute(k)}

        categories: dict[str, dict[str, object]] = {}
        for key, val in attrs.items():
            prefix = key.split(".", 1)[0] if "." in key else "misc"
            if prefix in _SUPPRESSED_ATTR_CATEGORIES:
                continue
            if slim_for_narrator and prefix in ("status", "inventory"):
                continue
            short_key = key.split(".", 1)[1] if "." in key else key
            categories.setdefault(prefix, {})[short_key] = val

        parts: list[str] = []
        for cat in sorted(categories.keys()):
            kvs = categories[cat]
            rendered = ", ".join(f"{k}={v}" for k, v in kvs.items())
            parts.append(f"[{cat}] {rendered}")

        attr_str = " | ".join(parts)

        char_agendas = agendas_by_name.get(name, [])
        for a in char_agendas:
            status = str(a.get("status") or "active").strip().lower()
            block_txt = f" (Blocked: {a['blocking_condition']})" if a.get('blocking_condition') else ""
            if status == "done":
                label = "Done"
            else:
                label = "Active"
            agenda_str = f"Agenda [{label}]: {a['goal']}{block_txt}"
            attr_str += f" | {agenda_str}"

        if get_entity_voice and not slim_for_narrator:
            voice = get_entity_voice(eid)
            if voice:
                voice_str = f"Voice [Verbosity={voice.get('verbosity')}, Formality={voice.get('formality')}, Directness={voice.get('directness')}]"
                if voice.get('characteristic'): voice_str += f" Traits: {voice.get('characteristic')}."
                if voice.get('emotional_tell'): voice_str += f" Under stress: {voice.get('emotional_tell')}."
                if voice.get('avoids'): voice_str += f" Avoids: {voice.get('avoids')}."
                attr_str += f"\n  - {voice_str}"

        if attr_str:
            lines.append(f"{name}: {attr_str}")

    if not lines:
        return "No dynamic entity state tracked."

    result = "\n".join(lines)
    if len(result) > max_chars:
        trimmed = _truncate_at_word_boundary(result, max(80, max_chars - 40))
        result = trimmed + "\n[… state block truncated …]"
    return result

def _build_active_relations_block(context) -> str:
    """Off-scene relationship edges only (scene-cast edges live in scene_social_map)."""
    session_id = context.get("memory_session_id")
    rels = get_active_relations(session_id, context)
    if not rels:
        return "No active relations tracked."

    scene_chars = [c for c in (context.get("characters") or []) if isinstance(c, dict)]

    lines = []
    scored: list[tuple[float, str]] = []
    for r in rels:
        sub = str(r.get("subject") or "").strip()
        obj = str(r.get("object") or "").strip()
        if sub and obj:
            if _character_present_in_scene(sub, scene_chars) and _character_present_in_scene(
                obj, scene_chars
            ):
                continue
        line = f"{r['subject']} -> {r['object']}: {r['predicate']} (strength={r['strength']}, valence={r['valence']})"
        memo = str(r.get("memo") or "").strip()
        if memo:
            line += f" — {memo}"
        try:
            strength = float(r.get("strength") or 0)
        except (TypeError, ValueError):
            strength = 0.0
        scored.append((strength, line))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    lines = [line for _, line in scored]

    if not lines:
        return "No off-scene relations tracked."

    omitted = 0
    if len(lines) > _OFFSCENE_RELATION_MAX_LINES:
        omitted = len(lines) - _OFFSCENE_RELATION_MAX_LINES
        lines = lines[:_OFFSCENE_RELATION_MAX_LINES]
        lines.append(f"[… {omitted} more off-scene relations omitted …]")

    return "\n".join(lines)


# --- Session atmosphere / inventory / narration length ---


def session_prefs_atmosphere_lines(context) -> list[str]:
    """Weather / temperature from session customization (empty strings omitted)."""
    sp = context.get("session_prefs") if isinstance(context.get("session_prefs"), dict) else {}
    lines: list[str] = []
    weather = str(sp.get("weather") or "").strip()
    temp = str(sp.get("temp") or "").strip()
    if weather:
        lines.append(f"Weather: {weather[:120]}")
    if temp:
        lines.append(f"Temperature: {temp[:80]}")
    return lines


def session_atmosphere_block(context) -> str:
    """Player-set weather / temperature labels from session customization."""
    lines = session_prefs_atmosphere_lines(context)
    if not lines:
        return ""
    return "<session_atmosphere>\n" + "\n".join(lines) + "\n</session_atmosphere>\n"


def narration_length_hint(context) -> str:
    from engine.narration_pacing import narration_length_hint as _hint

    return _hint(context)


def global_inventory_prompt_block(context) -> str:
    systems = context.get("systems") or {}
    if systems.get("inventory", True) is False:
        return ""
    if not bool(context.get("use_inventory", True)):
        return ""
    if _narrator_social_scene(context):
        return ""
    rp_style = str(context.get("rp_style") or "balanced").strip().lower()
    if rp_style in {"romance", "slice", "slice_of_life"}:
        return ""
    inv = context.get("global_inventory") or []
    if not inv:
        return ""
    _item_catalog = None
    sm = context.get("state_manager")
    if sm is not None:
        _item_catalog = getattr(sm, "items_catalog", None)
    parts = []
    for it in inv[:30]:
        if isinstance(it, dict):
            from engine.inventory import item_prompt_label

            nm = item_prompt_label(it, _item_catalog)
            qty = int(it.get("qty", 1) or 1)
            parts.append(f"{nm} ×{qty}" if qty != 1 else nm)
        else:
            parts.append(str(it))
    rendered = ", ".join(parts) if parts else "none"
    return f"""<global_inventory>
{rendered}
</global_inventory>
"""


from engine.chrono.display import (  # noqa: F401
    chrono_prompt_block,
    format_clock,
    get_fuzzy_time_string,
    should_surface_time,
)
from engine.chrono.tick import advance_chrono, normalize_chrono_pace  # noqa: F401

