"""Prompt block builders used by build_prompt / build_decision_prompt."""

from __future__ import annotations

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
from engine.relation_steps import pair_covered
from engine.relation_visibility import shared_prompt_relations
from engine.context.prompts.system import _truncate_at_word_boundary


def _humanize_schema_field_name(name: str) -> str:
    return str(name or "").replace("_", " ").strip().title() or str(name)


def _format_world_field_value(val) -> str:
    if val is None or val == "":
        return ""
    if isinstance(val, list):
        return ", ".join(str(x).strip() for x in val if str(x).strip())
    return str(val).strip()


def _world_fields_prompt_lines(character: dict, context: dict) -> list:
    """Markdown world-field lines (intent / other markdown cards)."""
    values = _world_fields_prompt_values(character, context)
    return [f"**{_humanize_schema_field_name(key)}:** {val}" for key, val in values.items()]


def _world_fields_prompt_values(character: dict, context: dict) -> dict:
    """Same gates as `_world_fields_prompt_lines`, as a name-keyed dict."""
    sm = context.get("state_manager")
    if sm is None:
        return {}
    cfg = getattr(sm, "config", None) or {}
    wf = character.get("world_fields")
    if not isinstance(wf, dict) or not wf:
        return {}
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
    out: dict = {}
    social = _narrator_social_scene(context)
    for key in ordered_keys:
        if social and str(key).strip().lower() in _SOCIAL_OMIT_WORLD_FIELD_KEYS:
            continue
        val = _format_world_field_value(wf.get(key))
        if not val:
            continue
        out[key] = val
    return out


def _narrator_social_scene(context: Optional[dict]) -> bool:
    ctx = context if isinstance(context, dict) else {}
    if ctx.get("combat_active"):
        return False
    return str(ctx.get("_dpr_mode") or "").strip().lower() == "social"


_SOCIAL_OMIT_WORLD_FIELD_KEYS = frozenset(
    {"level", "rating", "band_affiliation", "combat_behavior", "base_techniques"}
)


def _redact_narrator_card_prose(text: str, context) -> str:
    """Drop live secret bodies from free text on a narrator character card."""
    from engine.secrets import redact_secret_bodies

    return redact_secret_bodies(str(text or ""), context if isinstance(context, dict) else None)


def _char_to_narrator_block(
    character,
    turn_count: int = 0,
    context=None,
    force_pruned: bool = False,
    entity_attrs: dict | None = None,
    omit_voice_examples: bool = False,
    omit_live_state: bool = False,
):
    """One <character name="..."> card so traits cannot smear onto the next person."""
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
    vitals_line = (
        ""
        if omit_live_state or social_narrator
        else format_vitals_line(character, ctx)
    )
    user = user_character_label_for_prompt(ctx)
    world = ""
    sm = ctx.get("state_manager")
    if sm is not None and hasattr(sm, "world_name"):
        world = sm.world_name or ""

    from engine.authoring import character_example_dialogue_for_prompt, expand_dialogue_placeholders

    char_name = str(character.get("name") or "")

    def _expand_profile_text(text: str) -> str:
        raw = str(text or "").strip()
        if not raw:
            return ""
        return expand_dialogue_placeholders(raw, user=user, character_name=char_name, world=world)

    char_name_lower = char_name.lower()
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
    opening = turn_count == 0 and not force_pruned
    is_npc_profile = not is_session_player(character, ctx)

    from engine.prompt_markup import prompt_xml_block

    lines: list[str] = []

    def _card_prose(text: str) -> str:
        return _redact_narrator_card_prose(_expand_profile_text(text), ctx)

    from engine.pronouns import pronouns_now

    own_pronouns = _redact_narrator_card_prose(pronouns_now(ctx, character), ctx)
    if own_pronouns:
        lines.append(f"**Pronouns:** {own_pronouns}")
    for label, fld in (
        ("Gender", "gender"),
        ("Height", "height"),
        ("Species", "species"),
        ("Eyes", "eye_color"),
        ("Favorite food", "fav_food"),
    ):
        v = character.get(fld)
        if v is not None and str(v).strip():
            shown = _redact_narrator_card_prose(str(v).strip(), ctx)
            if shown:
                lines.append(f"**{label}:** {shown}")
    if vitals_line:
        lines.append(vitals_line.strip())
    appearance = _card_prose(character.get("appearance", ""))
    if appearance:
        lines.append(f"**Appearance:** {appearance}")
    for world_line in _world_fields_prompt_lines(character, ctx):
        shown = _redact_narrator_card_prose(world_line, ctx)
        if shown:
            lines.append(shown)
    if not social_narrator:
        if not opening:
            combat_b = _card_prose(character.get("combat_behavior") or "")
            if combat_b:
                if len(combat_b) > 240:
                    combat_b = _truncate_at_word_boundary(combat_b, 240)
                lines.append(f"**Combat behavior:** {combat_b}")
        if base_techniques != "none":
            lines.append(f"**Base Techniques:** {base_techniques}")
        if unlocked_techniques != "none":
            lines.append(f"**Unlocked Techniques:** {unlocked_techniques}")
    done = _finished_goals(str(character.get("name") or ""), ctx) if character.get("goals") else set()
    goals = ", ".join(
        str(g).strip() for g in (character.get("goals") or []) if str(g).strip() and str(g).strip() not in done
    )
    goals = _redact_narrator_card_prose(goals, ctx)
    if goals:
        lines.append(f"**Goals:** {goals}")
    speech = _card_prose(character.get("speech_style") or "")
    if speech:
        lines.append(f"**Speech Style:** {speech}")
    if not opening and not omit_live_state:
        stance = _character_scene_stance_line(character, ctx)
        if stance:
            lines.append(f"**Scene stance:** {stance}")
    personality = _card_prose(character.get("personality") or "")
    if personality:
        if not opening and len(personality) > 420:
            personality = _truncate_at_word_boundary(personality, 420)
        lines.append(f"**Personality:** {personality}")
    if not is_npc_profile and not omit_voice_examples:
        if use_full_example:
            example_full = character_example_dialogue_for_prompt(
                character,
                user=user,
                world=world,
                max_chars=900,
                cadence=True,
            )
            if example_full:
                example_full = _redact_narrator_card_prose(example_full, ctx)
            if example_full:
                lines.append(
                    "**Example dialogue (voice reference - do not copy verbatim):**\n"
                    f"{example_full}"
                )
        else:
            anchor = character_example_dialogue_for_prompt(
                character,
                user=user,
                world=world,
                voice_anchor_only=True,
                cadence=True,
            )
            if anchor:
                anchor = _redact_narrator_card_prose(anchor, ctx)
            if anchor:
                lines.append(f"**Voice:** {anchor}")
    inner = "\n".join(lines).strip() or (char_name or "Unknown")
    return prompt_xml_block(
        "character",
        inner,
        attrs={"name": char_name or "Unknown"},
        trailing_newlines=0,
    )


def _build_combat_status_block(context, characters=None):
    from engine.combat_state import build_combat_status_block

    return build_combat_status_block(context, characters)


def build_live_roster_block(context, characters=None, combat_status_text: str = "") -> str:
    """Per-turn vitals, stance, and combat flags — after <history> for prefix cache."""
    from engine.combat_state import format_vitals_line
    from engine.prompt_markup import prompt_xml_block

    ctx = context or {}
    social_narrator = _narrator_social_scene(ctx)
    combat = str(combat_status_text or "").strip()
    rows: list[str] = []
    for character in characters or []:
        if not isinstance(character, dict):
            continue
        name = str(character.get("name") or "").strip()
        if not name:
            continue
        bits: list[str] = []
        if not social_narrator and not combat:
            vitals = format_vitals_line(character, ctx)
            if vitals:
                bits.append(vitals.strip())
        stance = _character_scene_stance_line(character, ctx)
        if stance:
            bits.append(f"**Scene stance:** {stance}")
        if bits:
            rows.append(f"{name}: " + " ".join(bits))
    parts: list[str] = []
    if rows:
        parts.append("\n".join(rows))
    if combat:
        parts.append(combat)
    body = "\n".join(parts).strip()
    if not body:
        return ""
    return prompt_xml_block("live_roster", body, trailing_newlines=1)


def _finished_goals(name: str, context: dict) -> set:
    """Goals this playthrough has already completed. The card still lists them."""
    from engine.agenda_manager import get_session_agendas

    try:
        rows = get_session_agendas(
            int(context["memory_event_id"]), world_id_from_context(context),
            include_done=True, prompt_visible_only=False, entity_names=[name],
        )
    except (KeyError, TypeError, ValueError):
        return set()
    return {str(r["goal"]).strip() for r in rows if str(r.get("status") or "").lower() == "done"}


def _names_match_fuzzy(a: str, b: str) -> bool:
    """Whole words only: ``Ren`` is ``Ren Carver``, ``Ann`` is not ``Joanna``."""
    from engine.analyst.extract import names_overlap

    return names_overlap(a, b)


def _character_present_in_scene(name: str, scene_chars: list) -> bool:
    return any(_names_match_fuzzy(name, str(c.get("name") or "")) for c in scene_chars if isinstance(c, dict))


def _visible_history_beat_count(context: dict) -> int:
    """Story beats actually sitting in live ``history``.

    Continue adds a reply with no player row, so counting only player rows would
    leave its beats both in ``<history>`` and in memory.
    """
    history = context.get("history") or []
    if not history:
        return 0
    from engine.turn_history import ROLE_PLAYER, history_entry_role

    players = sum(
        1
        for i, entry in enumerate(history)
        if history_entry_role(entry, index=i) == ROLE_PLAYER
    )
    beats = max(players, len(history) - players)
    sent = context.get("_history_beats_sent")
    return min(beats, sent) if isinstance(sent, int) else beats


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
    A live session row for the pair is the relationship. The card label, note,
    and enemy list stay only while the save has no row for that pair.
    """
    from engine.context.runtime import character_matches_user_token, get_active_character
    scene_chars = [c for c in (context.get("characters") or []) if isinstance(c, dict)]
    if not scene_chars:
        return ""
    try:
        world_id = world_id_from_context(context)
    except ValueError:
        world_id = None
    ut = context.get("user_character") or ""
    pc = get_active_character(context, ut)
    live_rels = shared_prompt_relations(
        get_active_relations(context.get("memory_session_id"), context) or [],
        context,
    )
    lines: list[str] = []

    for char in scene_chars:
        cname = str(char.get("name") or "Unknown").strip()
        bits: list[str] = []
        covered: set[str] = set()
        shown_live: set[tuple[str, str]] = set()

        def _mark_shown_live(subject: str, obj_name: str) -> None:
            for row in live_rels:
                if not isinstance(row, dict):
                    continue
                if not _names_match_fuzzy(subject, str(row.get("subject") or "")):
                    continue
                if not _names_match_fuzzy(obj_name, str(row.get("object") or "")):
                    continue
                pred = str(row.get("predicate") or "").strip().lower()
                # Only called inside this iteration.
                shown_live.add((str(obj_name).strip().lower(), pred))  # noqa: B023
                return

        for target, rel in (char.get("state") or {}).get("relationships", {}).items():
            t = str(target or "").strip()
            if not t:
                continue
            if not _character_present_in_scene(t, scene_chars):
                continue
            covered.add(t.lower())
            if pair_covered(live_rels, cname, t):
                memo = _live_relation_for_pair(live_rels, cname, t)
                if memo:
                    bits.append(f"{t} — {memo}")
                    _mark_shown_live(cname, t)
            else:
                backstory = resolve_relationship_backstory(char, t, world_id=world_id)
                bits.append(
                    format_edge_with_backstory(
                        t, str(rel or "").strip(), backstory, max_backstory=140
                    )
                )

        for enemy in char.get("enemies") or []:
            en = str(enemy or "").strip()
            if not en or pair_covered(live_rels, cname, en):
                continue
            if _character_present_in_scene(en, scene_chars):
                bits.append(f"{en} (declared enemy)")
            elif pc and not character_matches_user_token(char, ut):
                if _names_match_fuzzy(en, str(pc.get("name") or "")):
                    bits.append(f"{pc.get('name')} (declared enemy - player)")

        if pc and not character_matches_user_token(char, ut):
            pc_name = str(pc.get("name") or "Player")
            for enemy in pc.get("enemies") or []:
                if pair_covered(live_rels, pc_name, cname):
                    continue
                if _names_match_fuzzy(enemy, cname):
                    bits.append(f"toward {pc_name}: enemy (player declared)")
            for target, rel in (pc.get("state") or {}).get("relationships", {}).items():
                if _names_match_fuzzy(target, cname):
                    if pair_covered(live_rels, pc_name, cname):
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
            pred = str(row.get("predicate") or "").strip().lower()
            live_key = (obj.lower(), pred)
            if live_key in shown_live:
                continue
            shown_live.add(live_key)
            bits.append(f"{obj} — {memo}")

        if bits:
            deduped = list(dict.fromkeys(bits))
            lines.append(f"- {cname}: " + "; ".join(deduped))

    if not lines:
        return ""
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
    live_rels = shared_prompt_relations(
        get_active_relations(context.get("memory_session_id"), context) or [],
        context,
    )
    bits: list[str] = []
    for target, rel in (character.get("state") or {}).get("relationships", {}).items():
        if not _character_present_in_scene(target, scene_chars):
            continue
        if pair_covered(live_rels, name, str(target)):
            label = _live_relation_for_pair(live_rels, name, str(target))
            if label:
                bits.append(f"{target} ({label})")
        else:
            bits.append(f"{target} ({rel})")
    for enemy in character.get("enemies") or []:
        if pair_covered(live_rels, name, str(enemy)):
            continue
        if _character_present_in_scene(enemy, scene_chars):
            bits.append(f"{enemy} (enemy)")
        elif pc and _names_match_fuzzy(enemy, str(pc.get("name") or "")):
            bits.append(f"{pc.get('name')} (enemy)")
    if pc and not character_matches_user_token(character, ut):
        for enemy in pc.get("enemies") or []:
            if pair_covered(live_rels, str(pc.get("name") or ""), name):
                continue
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
    rels = shared_prompt_relations(get_active_relations(session_id, context) or [], context)
    if not rels:
        return ""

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


def _inventory_enabled(context) -> bool:
    systems = context.get("systems") or {}
    if systems.get("inventory", True) is False:
        return False
    return bool(context.get("use_inventory", True))


def _narrator_bag_scan(context) -> str:
    """Player line and recent history. Stowed gear stays out of social prose unless named here."""
    ctx = context or {}
    parts = [str(ctx.get("_turn_user_input") or "")]
    history = ctx.get("history") if isinstance(ctx.get("history"), list) else []
    for row in history[-6:]:
        if isinstance(row, dict):
            parts.append(str(row.get("content") or row.get("text") or ""))
        else:
            parts.append(str(row or ""))
    return " ".join(parts).lower()


def _narrator_lists_stowed_gear(context) -> bool:
    """Combat keeps the bag visible. A social beat does not, unless someone already named an item."""
    ctx = context or {}
    if ctx.get("combat_active"):
        return True
    return str(ctx.get("_dpr_mode") or "").lower() == "combat"


def _item_named_in_scan(label: str, scan: str) -> bool:
    token = str(label or "").strip().lower()
    if len(token) < 4 or not scan:
        return False
    return token in scan


def global_inventory_phrase(context) -> str:
    """Shared-bag line. Social turns omit it unless the beat already names an item."""
    if not _inventory_enabled(context):
        return ""
    inv = context.get("global_inventory") or []
    if not inv:
        return ""
    _item_catalog = None
    sm = context.get("state_manager")
    if sm is not None:
        _item_catalog = getattr(sm, "items_catalog", None)
    scan = "" if _narrator_lists_stowed_gear(context) else _narrator_bag_scan(context)
    list_all = _narrator_lists_stowed_gear(context)
    parts = []
    for it in inv[:30]:
        if isinstance(it, dict):
            from engine.inventory import item_prompt_label

            nm = item_prompt_label(it, _item_catalog)
            if not list_all and not (
                _item_named_in_scan(nm, scan) or _item_named_in_scan(str(it.get("id") or ""), scan)
            ):
                continue
            qty = int(it.get("qty", 1) or 1)
            parts.append(f"{nm} ×{qty}" if qty != 1 else nm)
        else:
            label = str(it)
            if not list_all and not _item_named_in_scan(label, scan):
                continue
            parts.append(label)
    return ", ".join(parts)


def global_inventory_prompt_block(context) -> str:
    rendered = global_inventory_phrase(context)
    if not rendered:
        return ""
    return f"""<global_inventory>
{rendered}
</global_inventory>
"""


def _status_phrase(character: dict) -> str:
    state = character.get("state") if isinstance(character.get("state"), dict) else {}
    raw = state.get("status_effects")
    if not isinstance(raw, dict):
        return ""
    bits: list[str] = []
    for name, turns in list(raw.items())[:8]:
        label = str(name or "").strip()
        if not label:
            continue
        try:
            n = int(turns)
        except (TypeError, ValueError):
            bits.append(label)
            continue
        if n < 0:
            bits.append(f"{label} until cleared")
        elif n > 0:
            bits.append(f"{label} {n}t")
        else:
            bits.append(label)
    return ", ".join(bits)


_RECORD_WINS_LINE = (
    "The place below is where this beat opened, not where it must end. "
    "Time of day is live at that open. Who is present is the cast in <active_entities>. "
    "When the action has already reached a different authored establishment, "
    "the beat is that place. Open with the place tag, then write that place."
)


def _time_line(context: dict) -> str:
    """The time-of-day band only. Day number and clock stay out of the prompt."""
    ch = context.get("chrono") if isinstance(context.get("chrono"), dict) else None
    if not ch:
        return ""

    try:
        minutes = max(0, min(24 * 60 - 1, int(ch.get("minutes", 0) or 0)))
    except (TypeError, ValueError):
        return ""
    band = str(get_fuzzy_time_string(minutes) or "").strip()
    if not band:
        return ""
    from engine.chrono.bands import CHRONO_BANDS
    from engine.session_locks import is_time_locked

    now = f"{_skipped_time(ch)}Time: {band}. It stays that time through this beat"
    if is_time_locked(context):
        return f"{now}."
    # No sample line here: a small model copies one, and the clock would jump.
    return (
        f"{now}, unless the player's own line lets time pass by waiting, sleeping, a journey or naming a later time. "
        "Then write up to that later time and no further, and add a line to the ledger: the word time, then which of these "
        f"it has become ({', '.join(b.label.lower() for b in CHRONO_BANDS)}), then how many days later that is, 0 for the same day."
    )


def _skipped_time(chrono: dict) -> str:
    """What the player skipped with /pass. The history shows no sign of it."""
    from engine.chrono.commit import SKIPPED_KEY
    from engine.goal_moves import DAY, HOUR, how_long

    try:
        minutes = int(chrono.get(SKIPPED_KEY) or 0)
    except (TypeError, ValueError):
        return ""
    if minutes <= 0:
        return ""
    if minutes < 2 * HOUR:
        span = f"{minutes} minutes"
    else:
        span = f"{round(minutes / HOUR)} hours" if minutes < DAY else how_long(minutes)
    return (
        f"Since the last reply in <history>, {span} went by. Everybody has lived through that time, "
        "so what they were in the middle of then is over.\n"
    )


def _other_authored_place_in_line(ctx: dict, held_name: str) -> str:
    """A catalog place the player line names that is not the place still open."""
    from engine.location import authored_place_named_against, location_index_from_context

    line = str(ctx.get("_turn_user_input") or ctx.get("user_input") or "")
    return authored_place_named_against(line, held_name, location_index_from_context(ctx))


def _workers_at_the_named_place(ctx: dict) -> list[str]:
    from engine.presence.occupancy import line_destination_workers

    return [name for _key, name in line_destination_workers(ctx)]


def _worker_sentence(names: list[str], place: str) -> str:
    """Who the player may run into there. The narrator decides, so neither answer is written here."""
    shown = [str(name).strip() for name in names if str(name).strip()]
    if not shown or not place:
        return ""
    who = " and ".join([", ".join(shown[:-1]), shown[-1]]) if len(shown) > 1 else shown[0]
    return (
        f"Found at {place} as a rule, or last seen there: {who}. If this beat opens there, "
        "you decide whether they are in. Anyone who is gets a <present> line and can speak."
    )


def _may_be_met_line(ctx: dict, place: str) -> str:
    """People of this place who are off stage. Without it the narrator would not know they exist."""
    from engine.presence.occupancy import may_be_met_here

    names = [] if ctx.get("combat_active") else [name for _key, name in may_be_met_here(ctx)]
    if not names:
        return ""
    return (
        f"Not in the scene, but found at {place} as a rule or last seen there: {', '.join(names)}. You decide "
        "whether they are around. If one of them joins this beat, open with a <present> line for them "
        "and one for everybody who is still here."
    )


def build_now_read(
    context,
    *,
    place_text: str = "",
    characters=None,
    attrs_by_eid: dict | None = None,
    name_to_eid: dict | None = None,
) -> str:
    """One now-read from live place, clock, weather, bags, and statuses.

    Character cards keep voice and personality, and they are who is present.
    This block names a person only to attach a bag or a status. It is the only
    bag and status channel, including social and romance turns.
    """
    ctx = context or {}
    lines: list[str] = [_RECORD_WINS_LINE]
    from engine.location.narrator_scene import NARRATOR_PLACE_COMMITTED_LAST_BEAT

    held = ctx.get("scene")
    if isinstance(held, dict):
        held = held.get("name") or held.get("label") or held.get("id")
    held_name = str(held or "").strip() or "the place below"
    named = _other_authored_place_in_line(ctx, str(held or "").strip())
    uncommitted = ctx.get(NARRATOR_PLACE_COMMITTED_LAST_BEAT) is False
    if named and uncommitted:
        lines.append(
            f"The previous beat did not move the place. It is still {held_name}. "
            f"The line names {named}. Those words did not move the place. "
            f"Open with the place tag for {named}, or this beat is written at {held_name}."
        )
    elif named:
        lines.append(
            f"The place is still {held_name}. The line names {named}. "
            "Those words did not move the place. "
            f"Open with the place tag for {named}, or this beat is written at {held_name}."
        )
    elif uncommitted:
        lines.append(
            f"The previous beat did not move the place. It is still {held_name}. "
            "A different establishment has to open with its place tag, or this beat is written here."
        )
    if named:
        worker_line = _worker_sentence(_workers_at_the_named_place(ctx), named)
        if worker_line:
            lines.append(worker_line)
    met_line = _may_be_met_line(ctx, held_name)
    if met_line:
        lines.append(met_line)
    place = str(place_text or "").strip()
    if place:
        lines.append(place)
    from engine.location.place_facts import current_place_text

    about = current_place_text(ctx)
    if about:
        lines.append(about)
    clock = _time_line(ctx)
    if clock:
        lines.append(clock)
    lines.extend(session_prefs_atmosphere_lines(ctx))

    roster = [c for c in (characters if characters is not None else ctx.get("characters") or []) if isinstance(c, dict)]
    attrs_by_eid = attrs_by_eid or {}
    name_to_eid = name_to_eid or {}
    sm = ctx.get("state_manager")
    catalog = getattr(sm, "items_catalog", None) if sm is not None else None
    show_bags = _inventory_enabled(ctx)
    from engine.inventory import effective_inventory_for_character

    here: list[str] = []
    for character in roster:
        name = str(character.get("name") or "").strip()
        if not name:
            continue
        bits: list[str] = []
        if show_bags:
            eid = name_to_eid.get(name)
            attrs = attrs_by_eid.get(eid, {}) if eid else {}
            bag = effective_inventory_for_character(character, attrs if isinstance(attrs, dict) else {}, catalog=catalog)
            rendered = format_inventory_for_prompt(bag, max_chars=160, catalog=catalog) if bag else ""
            list_all = _narrator_lists_stowed_gear(ctx)
            scan = "" if list_all else _narrator_bag_scan(ctx)
            if rendered and bag and not list_all:
                named = False
                for raw in bag:
                    if not isinstance(raw, dict):
                        continue
                    if _item_named_in_scan(str(raw.get("name") or ""), scan) or _item_named_in_scan(
                        str(raw.get("id") or ""), scan
                    ):
                        named = True
                        break
                if not named:
                    rendered = ""
            if rendered and bag:
                from engine.story_objects import visible_material_for_item

                notes = []
                for raw in bag:
                    if not isinstance(raw, dict):
                        continue
                    mat = visible_material_for_item(
                        ctx,
                        str(raw.get("id") or ""),
                        str(raw.get("name") or ""),
                    )
                    if mat and mat.lower() not in rendered.lower():
                        notes.append(mat)
                if notes:
                    rendered = f"{rendered} ({', '.join(dict.fromkeys(notes))})"
            if rendered and rendered.lower() not in {"none", "empty"}:
                bits.append(f"carrying {rendered}")
        status = _status_phrase(character)
        if status:
            bits.append(f"status {status}")
        if bits:
            here.append(f"- {name} — {'; '.join(bits)}")
    if here:
        lines.append("Here:")
        lines.extend(here)

    shared = global_inventory_phrase(ctx)
    if shared:
        lines.append(f"Shared: {shared}")

    roster_names = {
        str(c.get("name") or "").strip().lower()
        for c in roster
        if str(c.get("name") or "").strip()
    }
    session_id = ctx.get("memory_session_id")
    if session_id and get_active_agendas:
        try:
            wid = world_id_from_context(ctx)
            agendas = get_active_agendas(session_id, world_id=wid, context=ctx) or []
        except Exception:
            agendas = []
        open_lines = []
        for agenda in agendas:
            if not isinstance(agenda, dict):
                continue
            if str(agenda.get("status") or "active").strip().lower() == "done":
                continue
            who = str(agenda.get("entity_name") or "").strip()
            goal = str(agenda.get("goal") or "").strip()
            if not goal:
                continue
            if who and who.lower() not in roster_names:
                continue
            open_lines.append(f"- {who}: {goal}" if who else f"- {goal}")
            if len(open_lines) >= 4:
                break
        if open_lines:
            lines.append("Open:")
            lines.extend(open_lines)

    from engine.resource_bars import resource_now_lines

    bar_lines = resource_now_lines(ctx, roster)
    if bar_lines:
        lines.append("Bars:")
        lines.extend(f"- {line}" for line in bar_lines)

    return "\n".join(lines).strip()


from engine.chrono.display import (  # noqa: F401
    chrono_prompt_block,
    format_clock,
    get_fuzzy_time_string,
    should_surface_time,
)
from engine.chrono.tick import advance_chrono, normalize_chrono_pace  # noqa: F401

