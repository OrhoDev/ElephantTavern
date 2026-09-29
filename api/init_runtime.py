from __future__ import annotations

from typing import Any, Dict, List, Optional

from engine.runtime_roster import (
    dedupe_active_chars,
    ensure_runtime_user_character,
    finalize_character_dm_roster,
    inject_runtime_npc_character,
    resolve_runtime_character_token,
    tag_session_roster,
    upsert_active_char,
)
from engine.state_manager import StateManager

CLIENT_TURN_WINDOW = 40
CLIENT_TURN_SLICE_DEFAULT = 30
CLIENT_TURN_SLICE_MAX = 50

# Turn log hygiene (keep in sync when adding new paths):
# - Client load/window/slice + portrait strip: _sanitize_turn_entry_for_client here
# - Durable saves: play_runtime.sanitize_turn_log_for_persistence
# - Live RAM between turns: play_runtime.prune_live_turn_log_runtime

_ensure_runtime_user_character = ensure_runtime_user_character
_inject_runtime_npc_character = inject_runtime_npc_character
_upsert_active_char = upsert_active_char
_resolve_runtime_character_token = resolve_runtime_character_token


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
    entity_world = ""
    if play_context:
        from engine.memory_store import world_id_from_context as _world_id_from_context

        try:
            entity_world = _world_id_from_context(play_context)
        except ValueError:
            entity_world = ""
    if not entity_world:
        entity_world = str(world_id or "").strip()
    if memory_isolated:
        from engine.dm_sandbox import is_dm_sandbox_world

        if not is_dm_sandbox_world(entity_world):
            entity_world = ""
    graph_ok = bool(entity_world)
    if graph_ok and tagged:
        names = [str(r.get("name") or "").strip() for r in tagged if isinstance(r, dict) and r.get("name")]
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
        if graph_ok:
            eid = name_to_eid.get(str(row.get("name") or "").strip()) if name_to_eid else None
            if eid:
                loc = location_from_attrs(location_by_eid.get(eid))
                scene = str((play_context or {}).get("scene") or "").strip()
                if loc and scene:
                    from engine.location_context import (
                        location_is_room_or_threshold,
                        same_site,
                        location_index_from_context,
                        should_skip_location_transfer,
                    )

                    # Present Cast members are at this scene. A leftover site
                    # (card home, prior cafe) must not win the HUD over presence.
                    # Interior rooms of the current site stay.
                    index = location_index_from_context(play_context)
                    if (
                        not should_skip_location_transfer(loc, play_context)
                        and not location_is_room_or_threshold(loc)
                        and not same_site(loc, scene, index)
                    ):
                        loc = scene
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
        if play_context and graph_ok:
            from engine.secrets import visible_secrets_for_client

            visible = visible_secrets_for_client(play_context, row)
            if visible:
                row["visible_secrets"] = visible
        row.pop("secrets", None)
        out.append(row)
    return out


def turn_engine_number(entry: Any) -> int:
    if not isinstance(entry, dict):
        return 0
    try:
        if entry.get("turn") is not None:
            return int(entry.get("turn"))
        return int(entry.get("turn_count") or 0)
    except (TypeError, ValueError):
        return 0


def _strip_heavy_client_diagnostics(row: Dict[str, Any], *, keep: bool) -> Dict[str, Any]:
    if keep:
        return row
    out = dict(row)
    out.pop("diagnostics", None)
    drafts = out.get("drafts")
    if isinstance(drafts, list):
        cleaned: List[Any] = []
        for d in drafts:
            if not isinstance(d, dict):
                cleaned.append(d)
                continue
            dd = dict(d)
            dd.pop("diagnostics", None)
            cleaned.append(dd)
        out["drafts"] = cleaned
    return out


def _sanitize_turn_entry_for_client(
    entry: Any,
    *,
    world_id: str,
    latest_no: int,
    strip_heavy_diagnostics: bool = True,
) -> Any:
    if not isinstance(entry, dict):
        return entry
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
    if strip_heavy_diagnostics:
        return _strip_heavy_client_diagnostics(
            row,
            keep=turn_engine_number(row) == latest_no,
        )
    return row


def build_turn_log_pagination(
    full_log: List[Dict[str, Any]],
    window_log: List[Dict[str, Any]],
) -> Dict[str, Any]:
    total = len(full_log or [])
    if not window_log:
        return {"total": total, "first_turn_no": 0, "has_older": False}
    first_turn_no = turn_engine_number(window_log[0])
    has_older = len(window_log) < total
    return {
        "total": total,
        "first_turn_no": first_turn_no,
        "has_older": has_older,
    }


def window_turn_log_entries(
    turn_log: List[Dict[str, Any]],
    *,
    window: int = CLIENT_TURN_WINDOW,
) -> List[Dict[str, Any]]:
    rows = list(turn_log or [])
    if len(rows) <= max(1, int(window)):
        return rows
    return rows[-int(window) :]


def build_turn_index_for_client(
    session_id: str,
    turn_log: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Lightweight turn rows for History search (no panel payloads)."""
    sid = str(session_id or "").strip()
    if sid:
        try:
            from engine.session_store import session_turn_index

            indexed = session_turn_index(sid)
            if indexed:
                return indexed
        except Exception:
            pass
    out: List[Dict[str, Any]] = []
    for entry in turn_log or []:
        if not isinstance(entry, dict):
            continue
        turn_no = turn_engine_number(entry)
        user_input = str(entry.get("user_input") or "").strip()
        narration = str(
            entry.get("narration_text") or entry.get("narration") or ""
        ).strip()
        if not narration and isinstance(entry.get("panels"), list):
            bits = []
            for p in entry["panels"]:
                if isinstance(p, dict) and p.get("text"):
                    bits.append(str(p["text"]))
            narration = "\n".join(bits)[:2000]
        out.append(
            {
                "turn": turn_no,
                "turn_count": turn_no,
                "user_input": user_input,
                "narration_text": narration,
                "scene": str(entry.get("scene") or "").strip(),
            }
        )
    return out


def slice_turn_log_before_turn(
    turn_log: List[Dict[str, Any]],
    *,
    before_turn: int,
    limit: int,
    world_id: str = "",
) -> Dict[str, Any]:
    """Older turns strictly before ``before_turn`` (for lazy client scroll-up)."""
    try:
        before = int(before_turn)
    except (TypeError, ValueError):
        before = 0
    lim = max(1, min(int(limit or CLIENT_TURN_SLICE_DEFAULT), CLIENT_TURN_SLICE_MAX))
    full = [e for e in (turn_log or []) if isinstance(e, dict)]
    older = [e for e in full if turn_engine_number(e) < before]
    chunk = older[-lim:] if older else []
    latest_no = max((turn_engine_number(e) for e in full), default=0)
    sanitized = [
        _sanitize_turn_entry_for_client(
            entry,
            world_id=world_id,
            latest_no=latest_no,
        )
        for entry in chunk
    ]
    first_no = turn_engine_number(sanitized[0]) if sanitized else before
    has_older = any(turn_engine_number(e) < first_no for e in full) if sanitized else False
    return {
        "turns": sanitized,
        "pagination": {
            "first_turn_no": first_no,
            "has_older": has_older,
            "count": len(sanitized),
        },
    }


def package_client_turn_log(
    turn_log: List[Dict[str, Any]],
    *,
    world_id: str = "",
    window: int = CLIENT_TURN_WINDOW,
) -> Dict[str, Any]:
    raw_full = list(turn_log or [])
    latest_no = max((turn_engine_number(e) for e in raw_full if isinstance(e, dict)), default=0)
    window_raw = window_turn_log_entries(raw_full, window=window)
    window_sanitized = [
        _sanitize_turn_entry_for_client(
            entry,
            world_id=world_id,
            latest_no=latest_no,
        )
        for entry in window_raw
    ]
    return {
        "turn_log": window_sanitized,
        "turn_log_pagination": build_turn_log_pagination(raw_full, window_sanitized),
    }


def sanitize_turn_log_for_client(
    turn_log: List[Dict[str, Any]], world_id: str = ""
) -> List[Dict[str, Any]]:
    """Strip dead portrait URLs from turn snapshots before sending to the client."""
    rows = list(turn_log or [])
    latest_no = max((turn_engine_number(e) for e in rows if isinstance(e, dict)), default=0)
    return [
        _sanitize_turn_entry_for_client(
            entry,
            world_id=world_id,
            latest_no=latest_no,
            strip_heavy_diagnostics=False,
        )
        for entry in rows
    ]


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
