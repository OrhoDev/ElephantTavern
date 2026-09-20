from __future__ import annotations

from typing import Any, Dict, List, Optional

from engine.state_manager import StateManager


def _play_world_id(context: Optional[Dict[str, Any]]) -> str:
    ctx = context or {}
    sm = ctx.get("state_manager")
    if sm is not None:
        wid = str(getattr(sm, "world_name", "") or "").strip().lower()
        if wid:
            return wid
    for key in ("sandbox_world_id", "target_world_id"):
        wid = str(ctx.get(key) or "").strip().lower()
        if wid:
            return wid
    return ""


def finalize_character_dm_roster(
    active_chars: List[Dict[str, Any]],
    *,
    user_character_id: str,
    persona_id: str,
    target_char_id: str,
) -> List[Dict[str, Any]]:
    """Ensure the DM target is an NPC and the persona is the sole player row."""
    from engine.context import character_matches_user_token

    ut = str(user_character_id or "").strip().lower()
    pid = str(persona_id or "").strip().lower()
    tid = str(target_char_id or "").strip().lower()
    out: List[Dict[str, Any]] = []
    for raw in active_chars or []:
        if not isinstance(raw, dict):
            continue
        row = dict(raw)
        cid = str(row.get("character_id") or row.get("char_key") or "").strip().lower()
        if tid and cid == tid:
            row.pop("is_player", None)
            if str(row.get("type") or "").strip().lower() == "persona":
                row["type"] = "character"
        elif (ut and character_matches_user_token(row, ut)) or (pid and character_matches_user_token(row, pid)):
            row["is_player"] = True
            if pid and character_matches_user_token(row, pid):
                row["type"] = "persona"
        else:
            row.pop("is_player", None)
        out.append(row)
    return out


def _player_row_has_mechanics(row: Dict[str, Any]) -> bool:
    st = row.get("state") if isinstance(row.get("state"), dict) else {}
    return bool(row.get("persona_instance")) or bool(row.get("base_techniques")) or bool(st.get("stats"))


def tag_session_roster(
    characters: List[Dict[str, Any]],
    user_character: str = "",
    persona_id: str = "",
) -> List[Dict[str, Any]]:
    """Mark the session player (`is_player`) and personas (`type: persona`) for UI and NPC logic."""
    from engine.context import character_matches_user_token

    ut = str(user_character or "").strip().lower()
    pid = str(persona_id or "").strip().lower()
    out: List[Dict[str, Any]] = []
    for raw in characters or []:
        if not isinstance(raw, dict):
            continue
        row = dict(raw)
        is_player = False
        if ut and character_matches_user_token(row, ut):
            is_player = True
        elif pid and character_matches_user_token(row, pid):
            is_player = True
        if is_player:
            row["is_player"] = True
            if _player_row_has_mechanics(row):
                row["type"] = "character"
            elif pid and character_matches_user_token(row, pid):
                row["type"] = "persona"
            elif str(row.get("type") or "").strip().lower() == "persona":
                row["type"] = "persona"
        else:
            row.pop("is_player", None)
        out.append(row)
    return out


def _roster_row_id(row: Dict[str, Any]) -> str:
    return str(row.get("character_id") or row.get("char_key") or "").strip().lower()


def _roster_row_score(row: Dict[str, Any]) -> int:
    score = len(row)
    if row.get("is_player"):
        score += 100
    if row.get("persona_instance"):
        score += 50
    if str(row.get("type") or "").strip().lower() == "persona":
        score += 25
    if _player_row_has_mechanics(row):
        score += 10
    return score


def dedupe_active_chars(active_chars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Collapse duplicate roster rows that share the same character id."""
    best: Dict[str, Dict[str, Any]] = {}
    loose: List[Dict[str, Any]] = []
    for raw in active_chars or []:
        if not isinstance(raw, dict):
            continue
        cid = _roster_row_id(raw)
        if not cid:
            loose.append(raw)
            continue
        prev = best.get(cid)
        if prev is None or _roster_row_score(raw) > _roster_row_score(prev):
            best[cid] = raw
    return loose + list(best.values())


def _upsert_active_char(active_chars: List[Dict[str, Any]], row: Dict[str, Any]) -> None:
    """Replace an existing roster row by id, or append when missing."""
    rid = _roster_row_id(row)
    if rid:
        for i, raw in enumerate(active_chars):
            if not isinstance(raw, dict):
                continue
            if _roster_row_id(raw) == rid:
                active_chars[i] = row
                return
    if row not in active_chars:
        active_chars.append(row)


def sanitize_characters_for_client(
    characters: List[Dict[str, Any]],
    world_id: str = "",
    *,
    user_character: str = "",
    persona_id: str = "",
    memory_isolated: bool = False,
    play_context: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Resolve portraits for play UI; tag player vs NPC rows."""
    from engine.character_vitals import ensure_character_stats
    from engine.location_context import location_from_attrs
    from engine.memory_store import get_entity_ids_by_names, resolve_entity_attributes_for_context
    from engine.studio.media_manager import resolve_play_portrait_url
    from engine.studio.world_authoring import load_config, world_exists

    wid = str(world_id or "").strip().lower()
    system_math: Dict[str, Any] = {}
    if wid and world_exists(wid):
        cfg = load_config(wid)
        if isinstance(cfg, dict):
            system_math = cfg.get("system_math") if isinstance(cfg.get("system_math"), dict) else {}
    has_vitals = bool(system_math.get("health_stat") or system_math.get("energy_stat"))

    tagged = tag_session_roster(characters, user_character, persona_id)
    name_to_eid: Dict[str, int] = {}
    location_by_eid: Dict[int, Dict[str, Any]] = {}
    if not memory_isolated and tagged:
        names = [str(r.get("name") or "").strip() for r in tagged if isinstance(r, dict) and r.get("name")]
        entity_world = ""
        if play_context:
            from engine.memory_store import world_id_from_context as _world_id_from_context

            try:
                entity_world = _world_id_from_context(play_context)
            except ValueError:
                entity_world = ""
        if not entity_world:
            entity_world = str(world_id or "").strip()
        name_to_eid = (
            get_entity_ids_by_names(names, world_id=entity_world) if names and entity_world else {}
        )
        if name_to_eid:
            location_by_eid = resolve_entity_attributes_for_context(
                list(name_to_eid.values()),
                play_context,
            )

    out: List[Dict[str, Any]] = []
    for raw in tagged:
        if not isinstance(raw, dict):
            continue
        row = dict(raw)
        if has_vitals:
            ensure_character_stats(row, system_math)
        ck = str(row.get("character_id") or row.get("char_key") or "").strip()
        row["portrait"] = resolve_play_portrait_url(row.get("portrait"), wid, ck) or ""
        if not memory_isolated:
            eid = name_to_eid.get(str(row.get("name") or "").strip()) if name_to_eid else None
            if eid:
                loc = location_from_attrs(location_by_eid.get(eid))
                if loc:
                    row["current_location"] = loc
                    try:
                        from engine.location_context import (
                            format_location_display,
                            location_index_from_context,
                        )

                        row["current_location_display"] = format_location_display(
                            loc,
                            location_index_from_context(play_context),
                        )
                    except Exception:
                        row["current_location_display"] = loc
                attrs = location_by_eid.get(eid) or {}
                mood = attrs.get("status.mood") or attrs.get("status.emotional_state")
                if mood:
                    row["mood"] = str(mood)
                rel_chip = ""
                st = row.get("state") if isinstance(row.get("state"), dict) else {}
                rels = st.get("relationships") if isinstance(st.get("relationships"), dict) else {}
                if rels:
                    first = next(iter(rels.items()), None)
                    if first:
                        rel_chip = f"{first[1]} {first[0]}".strip()
                if rel_chip:
                    row["relation_chip"] = rel_chip[:80]
        from engine.character_storage import sync_character_relationship_fields

        row = sync_character_relationship_fields(row)
        if not row.get("mood"):
            st = row.get("state") if isinstance(row.get("state"), dict) else {}
            status = st.get("status") if isinstance(st.get("status"), dict) else {}
            live_mood = status.get("mood") or status.get("emotional_state")
            if live_mood:
                row["mood"] = str(live_mood)
        if play_context and not memory_isolated:
            from engine.secrets import visible_secrets_for_client

            visible = visible_secrets_for_client(play_context, row)
            if visible:
                row["visible_secrets"] = visible
        row.pop("secrets", None)
        out.append(row)
    return out


def sanitize_turn_log_for_client(
    turn_log: List[Dict[str, Any]], world_id: str = ""
) -> List[Dict[str, Any]]:
    """Strip dead portrait URLs from turn snapshots before sending to the client."""
    out: List[Dict[str, Any]] = []
    for entry in turn_log or []:
        if not isinstance(entry, dict):
            out.append(entry)
            continue
        row = dict(entry)
        row.pop("_runtime", None)
        if isinstance(row.get("characters"), list):
            row["characters"] = sanitize_characters_for_client(row["characters"], world_id)
        drafts = row.get("drafts")
        if isinstance(drafts, list):
            row["drafts"] = [
                (
                    {
                        **d,
                        "characters": sanitize_characters_for_client(d["characters"], world_id),
                    }
                    if isinstance(d, dict) and isinstance(d.get("characters"), list)
                    else d
                )
                for d in drafts
            ]
        out.append(row)
    return out


def _inject_persona_bootstrap(context: Dict[str, Any], persona: Dict[str, Any]) -> None:
    """Persist persona facts into typed memory stores at session start."""
    sid = str(context.get("memory_session_id") or "").strip()
    if not sid:
        return
    turn_number = int(context.get("turn_count") or 0)
    name = str(persona.get("name") or "").strip()
    background = str(persona.get("background") or "").strip()
    personality = str(persona.get("personality") or "").strip()
    appearance = str(persona.get("appearance") or "").strip()
    keywords = "source:persona"
    try:
        from engine.memory_store import insert_episodic, insert_semantic, world_id_from_context
    except Exception:
        return

    semantic_rows = [
        ("User", "name", name),
        ("User", "background", background),
        ("User", "personality", personality),
        ("User", "appearance", appearance),
    ]
    for subj, pred, obj in semantic_rows:
        if not obj:
            continue
        try:
            insert_semantic(
                sid, subj, pred, obj, turn_number, keywords=keywords, world_id=world_id_from_context(context)
            )
        except Exception as ex:
            print(f"[persona] semantic bootstrap skipped: {ex}")

    if name:
        bg_sentence = background.split(".", 1)[0].strip()
        if bg_sentence and not bg_sentence.endswith("."):
            bg_sentence = f"{bg_sentence}."
        note = f"Session started with persona: {name}."
        if bg_sentence:
            note = f"{note} {bg_sentence}"
        try:
            insert_episodic(sid, note, turn_number, keywords=keywords)
        except Exception as ex:
            print(f"[persona] episodic bootstrap skipped: {ex}")


def _runtime_char_record_ready(ch: Any) -> bool:
    """True when state.get_character returned a hydrated runtime record."""
    if not isinstance(ch, dict) or not ch:
        return False
    return bool(
        str(ch.get("name") or "").strip()
        or str(ch.get("character_id") or "").strip()
        or str(ch.get("char_key") or "").strip()
        or ch.get("state")
        or ch.get("appearance")
        or ch.get("combat_profile")
        or ch.get("base_techniques")
    )


def _materialize_character_from_library(state: StateManager, token: str) -> Optional[Dict[str, Any]]:
    """Load a full card from library/characters.json and seed runtime state."""
    t = str(token or "").strip().lower()
    if not t:
        return None
    try:
        from engine.studio.library_manager import load_character

        world = str(getattr(state, "world_name", "") or "").strip().lower()
        loaded = load_character(world, t) or load_character("standalone", t)
    except Exception:
        return None
    if not isinstance(loaded, dict) or not loaded:
        return None
    seeded = dict(loaded)
    cid = str(seeded.get("character_id") or seeded.get("char_key") or t).strip().lower()
    seeded["character_id"] = cid
    seeded.setdefault("char_key", cid)
    if not str(seeded.get("name") or "").strip():
        seeded["name"] = t.replace("_", " ").title()
    state.characters[cid] = seeded
    hydrated = state.get_character(cid)
    return hydrated if _runtime_char_record_ready(hydrated) else seeded


def _resolve_runtime_character_token(state: StateManager, token: str) -> Optional[Dict[str, Any]]:
    """
    Resolve a character from any common token form:
    - canonical key / character_id / char_key
    - exact display name
    - loose contains match
    Worlds like jjk keep empty {} stubs in characters.json; those must hydrate from library.
    """
    t = str(token or "").strip().lower()
    if not t:
        return None

    lib_char = _materialize_character_from_library(state, t)
    if lib_char is not None:
        return lib_char

    ch = state.get_character(t)
    if _runtime_char_record_ready(ch):
        return ch

    chars = getattr(state, "characters", {}) or {}
    for k, v in chars.items():
        if not isinstance(v, dict):
            continue
        cid = str(v.get("character_id") or v.get("char_key") or "").strip().lower()
        nm = str(v.get("name") or "").strip().lower()
        rk = str(k or "").strip().lower()
        if t in {cid, nm, rk}:
            resolved = state.get_character(rk)
            if _runtime_char_record_ready(resolved):
                return resolved
            return _materialize_character_from_library(state, rk)
    for k, v in chars.items():
        if not isinstance(v, dict):
            continue
        cid = str(v.get("character_id") or v.get("char_key") or "").strip().lower()
        nm = str(v.get("name") or "").strip().lower()
        rk = str(k or "").strip().lower()
        if (cid and t in cid) or (nm and t in nm):
            resolved = state.get_character(rk)
            if _runtime_char_record_ready(resolved):
                return resolved
            return _materialize_character_from_library(state, rk)
    return None


def conjoin_player_persona_on_roster(
    state: StateManager,
    active_chars: List[Dict[str, Any]],
    *,
    user_character_id: str,
    persona_character: Dict[str, Any],
    persona_id: str,
) -> bool:
    """
    Overlay persona (mind) onto the world PC (body) in the active roster.
    Returns True when a conjoined player row was written.
    """
    from engine.context import character_matches_user_token
    from engine.player_conjoin import conjoin_persona_and_character, should_conjoin_persona_body

    ut = str(user_character_id or "").strip().lower()
    if not ut:
        return False

    body_row: Optional[Dict[str, Any]] = None
    body_idx = -1
    for i, row in enumerate(active_chars):
        if isinstance(row, dict) and character_matches_user_token(row, ut):
            body_row = row
            body_idx = i
            break

    if body_row is None:
        resolved = _resolve_runtime_character_token(state, ut)
        if isinstance(resolved, dict):
            body_row = resolved
            _upsert_active_char(active_chars, resolved)

    if not isinstance(body_row, dict):
        return False
    if not should_conjoin_persona_body(
        user_character_id=ut,
        persona_id=persona_id,
        body=body_row,
        mind=persona_character,
    ):
        return False

    merged = conjoin_persona_and_character(
        body_row,
        persona_character,
        persona_id=str(persona_id or "").strip(),
    )
    merged["is_player"] = True

    if body_idx >= 0:
        active_chars[body_idx] = merged
    else:
        for i, row in enumerate(active_chars):
            if isinstance(row, dict) and character_matches_user_token(row, ut):
                active_chars[i] = merged
                break

    cid = str(merged.get("character_id") or merged.get("char_key") or ut).strip().lower()
    if cid:
        state.characters[cid] = merged
    return True


def _ensure_runtime_user_character(
    state: StateManager,
    active_chars: List[Dict[str, Any]],
    user_character_id: str,
    persona_character: Optional[Dict[str, Any]] = None,
    persona_id: str = "",
) -> None:
    """
    Guarantee the player character exists in runtime roster/context.
    Fixes sessions where user_character is a persona id not present in world stubs.
    """
    user_id = str(user_character_id or "").strip().lower()
    if not user_id:
        return

    pid = str(persona_id or "").strip().lower()
    world = str(getattr(state, "world_name", "") or "").strip().lower()
    if pid and user_id == pid and world and world != "standalone":
        from engine.player_instance import hydrate_persona_instance_in_state
        from engine.character_vitals import ensure_character_stats

        hydrated = hydrate_persona_instance_in_state(state, world, pid)
        if hydrated is not None:
            hydrated["is_player"] = True
            ensure_character_stats(hydrated, state.config.get("system_math"))
            _upsert_active_char(active_chars, hydrated)
            return

    user_char_data = _resolve_runtime_character_token(state, user_id)
    if user_char_data is None and isinstance(persona_character, dict):
        seeded = dict(persona_character)
        if not str(seeded.get("name") or "").strip():
            seeded["name"] = user_id.replace("_", " ").title()
        seeded["character_id"] = user_id
        state.characters[user_id] = seeded
        user_char_data = state.get_character(user_id)

    if user_char_data is not None:
        user_char_data["is_player"] = True
        if _player_row_has_mechanics(user_char_data):
            user_char_data["type"] = "character"
            if pid:
                user_char_data["persona_id"] = pid
                user_char_data["persona_instance"] = True
        elif isinstance(persona_character, dict) or str(user_char_data.get("type") or "").strip().lower() == "persona":
            user_char_data["type"] = "persona"
        _upsert_active_char(active_chars, user_char_data)


def _inject_runtime_npc_character(
    state: StateManager,
    active_chars: List[Dict[str, Any]],
    npc_id: str,
    npc_character: Optional[Dict[str, Any]] = None,
) -> None:
    """Ensure direct-message target exists as an active NPC in runtime roster."""
    nid = str(npc_id or "").strip().lower()
    if not nid:
        return
    npc_data = _resolve_runtime_character_token(state, nid)
    if npc_data is None and isinstance(npc_character, dict):
        seeded = dict(npc_character)
        if not str(seeded.get("name") or "").strip():
            seeded["name"] = nid.replace("_", " ").title()
        seeded["character_id"] = nid
        state.characters[nid] = seeded
        npc_data = state.get_character(nid)
        if npc_data is None:
            seeded.setdefault("state", {})
            seeded["state"].setdefault("stats", {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100})
            seeded["state"].setdefault("cooldowns", {})
            npc_data = seeded
    if npc_data is not None:
        _upsert_active_char(active_chars, npc_data)


def _derive_bootstrap_messages(
    *,
    state: StateManager,
    standalone_mode: bool,
    is_character_dm: bool,
    target_seed: Optional[Dict[str, Any]],
    user_display_name: str = "",
    starting_scenario: str = "",
) -> Dict[str, str]:
    """
    Compute optional startup messages shown before the first user action.
    - Deployed starting_scenario replaces world intro_message when present
    - world intro_message: world.json top-level key (used when no scenario)
    - character first message: first_message / first_mes ({{user}}/{{char}} expanded)
    """
    from engine.authoring import expand_dialogue_placeholders

    out = {"world_intro": "", "character_first_message": "", "character_first_speaker": ""}
    user_name = str(user_display_name or "").strip() or "the user"
    world_slug = str(getattr(state, "world_name", "") or "").strip()

    try:
        scenario = str(starting_scenario or "").strip()
        if scenario:
            out["world_intro"] = expand_dialogue_placeholders(
                scenario,
                user=user_name,
                character_name="",
                world=world_slug,
            )
        elif not standalone_mode:
            wr = getattr(state, "world_rules", {}) or {}
            wi = str(wr.get("intro_message") or "").strip()
            if wi:
                out["world_intro"] = expand_dialogue_placeholders(
                    wi,
                    user=user_name,
                    character_name="",
                    world=world_slug,
                )
    except Exception:
        pass

    if is_character_dm and isinstance(target_seed, dict):
        first = str(target_seed.get("first_message") or target_seed.get("first_mes") or "").strip()
        if first:
            char_name = str(
                target_seed.get("name") or target_seed.get("character_id") or "Character"
            ).strip()
            first = expand_dialogue_placeholders(
                first,
                user=user_name,
                character_name=char_name,
                world=world_slug,
            )
            out["character_first_message"] = first
            out["character_first_speaker"] = char_name or "Character"
    return out


def _world_label_for_session(state: Any, world_slug: str) -> str:
    """Short world label for saved session titles (e.g. jjk -> JJK)."""
    slug = str(world_slug or "").strip().lower()
    if not slug or slug == "standalone":
        return "Standalone"
    cfg = getattr(state, "config", None) or {}
    if not isinstance(cfg, dict):
        cfg = {}
    if not cfg:
        try:
            from engine.studio.world_authoring import load_config

            loaded = load_config(slug)
            if isinstance(loaded, dict):
                cfg = loaded
        except Exception:
            cfg = {}
    long_name = str(cfg.get("world_name") or "").strip()
    if slug == "jjk":
        return "JJK"
    if long_name:
        return long_name
    if len(slug) <= 6:
        return slug.upper()
    return slug.replace("_", " ").title()


def _character_display_name(active_chars: list, token: str) -> str:
    """Resolve roster id/slug to the character's display name."""
    t = str(token or "").strip().lower()
    if not t:
        return "Character"
    for c in active_chars or []:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("character_id") or c.get("char_key") or "").strip().lower()
        nm = str(c.get("name") or "").strip()
        if cid and cid == t:
            return nm or t.replace("_", " ").title()
        if nm and nm.lower() == t:
            return nm
    return t.replace("_", " ").title()


def sanitize_session_scene(scene: str, state: Any) -> str:
    """Location labels must be short place names — not world intro prose."""
    label = str(scene or "").strip()
    cfg = getattr(state, "config", None) or {}
    if not isinstance(cfg, dict):
        cfg = {}
    wr = getattr(state, "world_rules", None) or {}
    if not isinstance(wr, dict):
        wr = {}
    intro = str(wr.get("intro_message") or "").strip()
    default = str(cfg.get("default_scene") or "").strip()
    world_name = str(cfg.get("world_name") or "").strip()

    def _looks_like_prose(value: str) -> bool:
        if not value:
            return True
        if len(value) > 80:
            return True
        if ". " in value:
            return True
        if intro and (value == intro or intro in value or value in intro):
            return True
        return False

    if not _looks_like_prose(label):
        return label or "Open scene"
    if default:
        return default
    if world_name:
        return world_name
    return "Open scene"


def _compose_session_label(name: str, scene: str) -> str:
    """Display title for saved sessions: ``Character/World - Scene``."""
    title = str(name or "").strip()
    place = str(scene or "").strip() or "Open scene"
    if title:
        return f"{title} - {place}"
    return place


def _compose_character_dm_session_label(rp_name: str, character_name: str) -> str:
    """Character DM shelf title: ``RP name - Character name``."""
    rp = str(rp_name or "").strip()
    char = str(character_name or "").strip()
    if rp and char:
        return f"{rp} - {char}"
    return rp or char or "Character DM"


def _default_session_label_for_init(
    req: Any,
    active_chars: list,
    *,
    is_character_dm: bool,
    target_seed: Optional[dict],
    target_char_id: str,
) -> str:
    custom = (req.session_label or "").strip()
    scene = str(getattr(req, "scene", None) or "").strip() or "Open scene"
    if is_character_dm:
        if isinstance(target_seed, dict):
            char_nm = str(target_seed.get("name") or "").strip()
        else:
            char_nm = _character_display_name(active_chars, target_char_id)
        if custom:
            return _compose_character_dm_session_label(custom, char_nm)
        if char_nm:
            return char_nm
        return "Character DM"
    if custom:
        return custom
    world_slug = str(req.world or "").strip().lower() or "standalone"
    wl = _world_label_for_session(None, world_slug)
    return _compose_session_label(wl, scene)
