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
            if pid and character_matches_user_token(row, pid):
                row["type"] = "persona"
            elif str(row.get("type") or "").strip().lower() == "persona":
                row["type"] = "persona"
        else:
            row.pop("is_player", None)
        out.append(row)
    return out


def sanitize_characters_for_client(
    characters: List[Dict[str, Any]],
    world_id: str = "",
    *,
    user_character: str = "",
    persona_id: str = "",
) -> List[Dict[str, Any]]:
    """Resolve portraits for play UI; tag player vs NPC rows."""
    from engine.studio.media_manager import resolve_play_portrait_url

    wid = str(world_id or "").strip().lower()
    tagged = tag_session_roster(characters, user_character, persona_id)
    out: List[Dict[str, Any]] = []
    for raw in tagged:
        if not isinstance(raw, dict):
            continue
        row = dict(raw)
        ck = str(row.get("character_id") or row.get("char_key") or "").strip()
        row["portrait"] = resolve_play_portrait_url(row.get("portrait"), wid, ck) or ""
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
    if bool(context.get("memory_isolated")):
        return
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
        from engine.memory_store import insert_episodic, insert_semantic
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
            insert_semantic(sid, subj, pred, obj, turn_number, keywords=keywords)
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


def _ensure_runtime_user_character(
    state: StateManager,
    active_chars: List[Dict[str, Any]],
    user_character_id: str,
    persona_character: Optional[Dict[str, Any]] = None,
) -> None:
    """
    Guarantee the player character exists in runtime roster/context.
    Fixes sessions where user_character is a persona id not present in world stubs.
    """
    user_id = str(user_character_id or "").strip().lower()
    if not user_id:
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
        if isinstance(persona_character, dict) or str(user_char_data.get("type") or "").strip().lower() == "persona":
            user_char_data["type"] = "persona"
        if user_char_data not in active_chars:
            active_chars.append(user_char_data)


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
    if npc_data is not None and npc_data not in active_chars:
        active_chars.append(npc_data)


def _derive_bootstrap_messages(
    *,
    state: StateManager,
    standalone_mode: bool,
    is_character_dm: bool,
    target_seed: Optional[Dict[str, Any]],
    user_display_name: str = "",
) -> Dict[str, str]:
    """
    Compute optional startup messages shown before the first user action.
    - world intro_message: world.json top-level key
    - character first message: first_message / first_mes ({{user}}/{{char}} expanded)
    """
    from engine.authoring import expand_dialogue_placeholders

    out = {"world_intro": "", "character_first_message": "", "character_first_speaker": ""}
    user_name = str(user_display_name or "").strip() or "the user"
    world_slug = str(getattr(state, "world_name", "") or "").strip()

    try:
        if not standalone_mode:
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
    if isinstance(cfg, dict):
        long_name = str(cfg.get("world_name") or "").strip()
    else:
        long_name = ""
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


def _default_session_label_for_init(
    req: Any,
    active_chars: list,
    *,
    is_character_dm: bool,
    target_seed: Optional[dict],
    target_char_id: str,
) -> str:
    custom = (req.session_label or "").strip()
    if custom:
        return custom
    if is_character_dm:
        if isinstance(target_seed, dict):
            nm = str(target_seed.get("name") or "").strip()
            if nm:
                return nm
        return _character_display_name(active_chars, target_char_id)
    pc = _character_display_name(active_chars, req.user_character)
    world_slug = str(req.world or "").strip().lower() or "standalone"
    try:
        wl = _world_label_for_session(StateManager(world_slug), world_slug)
    except Exception:
        wl = _world_label_for_session(None, world_slug)
    return f"{wl}: {pc}"
