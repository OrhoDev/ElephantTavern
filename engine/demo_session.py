"""Seed authored demo chats (not featured world badges) on first launch.

Ashfall Crossing stays a normal world pack. Fresh installs get Crossing Gate
(Play) and Ren's stall (Talk) in Home Recent. Deleting either writes its own
skip marker so startup will not recreate that one. Never assigns ``GAME_SESSION``.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

DEMO_SESSION_ID = "demo_ashfall_crossing"
DEMO_TALK_SESSION_ID = "demo_talk_ren"
DEMO_WORLD_ID = "ashfall_crossing"
DEMO_SCENE = "Crossing Gate"
DEMO_LABEL = "Crossing Gate"
DEMO_TALK_SCENE = "Ren's stall"
DEMO_TALK_LABEL = "Ren's stall"
DEMO_USER_ID = "jordan_reed"
DEMO_NPC_ID = "guild_officer_kesh"
DEMO_TALK_NPC_ID = "ren_carver"
_SKIP_FILES = {
    DEMO_SESSION_ID: ".skip_demo_ashfall_crossing",
    DEMO_TALK_SESSION_ID: ".skip_demo_talk_ren",
}

_PLAYER_LINE = (
    'I keep my hands visible and nod. "Jordan Reed. Just passing through."'
)
_KESH_OPEN = "Papers. Next."
_KESH_REPLY_NAR = (
    "Kesh does not look up from the ledger. Ash ticks against the booth glass. "
    "A gray sash. A stamp waiting on the page."
)
_KESH_REPLY = "Toll chit. Hold the line. Don't make me ask twice."

_TALK_PLAYER_LINE = (
    'I stop at the stall and tap the brass scale. "Jordan Reed. What\'s moving today?"'
)
_REN_OPEN = "Two for a mask, one if you haggle. Don't block the aisle."
_REN_REPLY_NAR = (
    "Ren grins without looking up from the weights. Ash sifts off the awning. "
    "The scale clicks once."
)
_REN_REPLY = "Guild price is Guild price unless you buy two. Name's Ren. Don't make me lose the count."


def _skip_marker_path(session_id: str = DEMO_SESSION_ID) -> Path:
    from engine.session_store import DB_PATH

    sid = str(session_id or "").strip()
    name = _SKIP_FILES.get(sid, "")
    if not name:
        return DB_PATH.parent / ".skip_unknown_demo"
    return DB_PATH.parent / name


def demo_skip_requested(session_id: str = DEMO_SESSION_ID) -> bool:
    sid = str(session_id or "").strip()
    if sid not in _SKIP_FILES:
        return False
    return _skip_marker_path(sid).is_file()


def note_demo_deleted(session_id: str) -> None:
    """If the user deletes a seeded demo, do not recreate that one on next boot."""
    sid = str(session_id or "").strip()
    if sid not in _SKIP_FILES:
        return
    path = _skip_marker_path(sid)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("1\n", encoding="utf-8")


def session_is_demo(meta: Optional[Dict[str, Any]] = None, session_id: str = "") -> bool:
    sid = str(session_id or (meta or {}).get("session_id") or "").strip()
    if sid in _SKIP_FILES:
        return True
    return bool((meta or {}).get("demo") is True)


def _panels_to_text(panels: Any) -> str:
    bits: List[str] = []
    for panel in panels or []:
        if not isinstance(panel, dict):
            continue
        text = str(panel.get("text") or "").strip()
        if text:
            bits.append(text)
    return "\n".join(bits)


def _world_present() -> bool:
    from engine.paths import resource_root

    return (resource_root() / "worlds" / DEMO_WORLD_ID / "config.json").is_file()


def _build_turn_log(scene: str, intro: str, kesh_name: str) -> List[Dict[str, Any]]:
    from engine.turn_drafts import ensure_turn_entry_drafts

    now = datetime.now().isoformat()
    bootstrap_panels: List[Dict[str, Any]] = []
    if intro:
        bootstrap_panels.append({"type": "system", "subtype": "world_intro", "text": intro})
    bootstrap_panels.append(
        {
            "type": "dialogue",
            "subtype": "opening",
            "speaker": kesh_name,
            "text": _KESH_OPEN,
        }
    )
    bootstrap: Dict[str, Any] = {
        "turn": 0,
        "user_input": None,
        "panels": bootstrap_panels,
        "scene": scene,
        "timestamp": now,
        "bootstrap": True,
    }
    ensure_turn_entry_drafts(bootstrap)

    reply_panels = [
        {"type": "narration", "text": _KESH_REPLY_NAR},
        {"type": "dialogue", "speaker": kesh_name, "text": _KESH_REPLY},
    ]
    turn1: Dict[str, Any] = {
        "turn": 1,
        "user_input": _PLAYER_LINE,
        "panels": reply_panels,
        "scene": scene,
        "timestamp": now,
        "continuation": False,
    }
    ensure_turn_entry_drafts(turn1)
    return [bootstrap, turn1]


def seed_demo_session_if_needed() -> bool:
    """Create the Ashfall demo chat once. Returns True when a new row was written."""
    if demo_skip_requested() or not _world_present():
        return False

    from engine.session_store import load_session

    if load_session(DEMO_SESSION_ID) is not None:
        return False

    from engine.runtime_roster import (
        dedupe_active_chars,
        ensure_runtime_user_character,
        resolve_runtime_character_token,
        tag_session_roster,
    )
    from engine.context import create_context, ensure_user_character_label, save_session
    from engine.play_profile import apply_play_profile_to_context, merge_systems
    from engine.state_manager import StateManager, close_state_manager
    from engine.timeline_ops import rebuild_history_from_turn_log

    try:
        state = StateManager(world_name=DEMO_WORLD_ID)
    except Exception as ex:
        print(f"[sessions] Demo seed skipped (world load): {ex}")
        return False

    try:
        user_row = resolve_runtime_character_token(state, DEMO_USER_ID)
        npc_row = resolve_runtime_character_token(state, DEMO_NPC_ID)
        if user_row is None or npc_row is None:
            print("[sessions] Demo seed skipped: Jordan Reed or Guild Officer Kesh missing.")
            return False

        active_chars: List[Dict[str, Any]] = [user_row, npc_row]
        ensure_runtime_user_character(
            state=state,
            active_chars=active_chars,
            user_character_id=DEMO_USER_ID,
            persona_id=DEMO_USER_ID,
        )
        active_chars = dedupe_active_chars(active_chars)
        active_chars = tag_session_roster(active_chars, DEMO_USER_ID, DEMO_USER_ID)
        if not active_chars:
            print("[sessions] Demo seed skipped: empty roster.")
            return False

        systems = merge_systems("adaptive", None, character_dm=False, use_inventory=True)
        ctx = create_context(
            state_manager=state,
            characters=active_chars,
            user_character=DEMO_USER_ID,
            scene=DEMO_SCENE,
            mode="api",
            use_inventory=True,
        )
        ctx["systems"] = systems
        apply_play_profile_to_context(ctx, "adaptive")
        ctx["demo"] = True
        ctx["persona_id"] = DEMO_USER_ID
        ctx["memory_session_id"] = DEMO_SESSION_ID
        ctx["turn_count"] = 1
        ensure_user_character_label(ctx)

        kesh_name = str(npc_row.get("name") or "Guild Officer Kesh").strip() or "Guild Officer Kesh"
        wr = getattr(state, "world_rules", {}) or {}
        intro = str(wr.get("intro_message") or "").strip()
        turn_log = _build_turn_log(DEMO_SCENE, intro, kesh_name)
        ctx["history"] = rebuild_history_from_turn_log(turn_log, panels_to_text=_panels_to_text)

        try:
            from engine.memory.policy import enable_event_sourced_mode

            enable_event_sourced_mode(ctx)
        except Exception:
            pass
        try:
            from engine.context.session_persist import seed_session_roster_locations

            seed_session_roster_locations(ctx)
        except Exception as ex:
            print(f"[sessions] Demo seed location write skipped: {ex}")

        save_session(ctx, session_id=DEMO_SESSION_ID, label=DEMO_LABEL, turn_log=turn_log)
        print(f"[sessions] Seeded demo chat {DEMO_SESSION_ID}.")
        return True
    finally:
        close_state_manager(state)


def _ren_present() -> bool:
    try:
        from engine.studio.library_manager import load_character

        card = load_character(DEMO_WORLD_ID, DEMO_TALK_NPC_ID)
        return isinstance(card, dict) and bool(card)
    except Exception:
        return False


def _build_talk_turn_log(scene: str, ren_name: str) -> List[Dict[str, Any]]:
    from engine.turn_drafts import ensure_turn_entry_drafts

    now = datetime.now().isoformat()
    bootstrap: Dict[str, Any] = {
        "turn": 0,
        "user_input": None,
        "panels": [
            {
                "type": "narration",
                "subtype": "opening",
                "text": (
                    "The market awning snaps in the ash wind. Brass weights, "
                    "dried fruit, a mask with a cracked cheek."
                ),
            },
            {
                "type": "dialogue",
                "subtype": "opening",
                "speaker": ren_name,
                "text": _REN_OPEN,
            },
        ],
        "scene": scene,
        "timestamp": now,
        "bootstrap": True,
    }
    ensure_turn_entry_drafts(bootstrap)

    turn1: Dict[str, Any] = {
        "turn": 1,
        "user_input": _TALK_PLAYER_LINE,
        "panels": [
            {"type": "narration", "text": _REN_REPLY_NAR},
            {"type": "dialogue", "speaker": ren_name, "text": _REN_REPLY},
        ],
        "scene": scene,
        "timestamp": now,
        "continuation": False,
    }
    ensure_turn_entry_drafts(turn1)
    return [bootstrap, turn1]


def seed_demo_talk_session_if_needed() -> bool:
    """Create the Ren Character DM demo once. Returns True when a new row was written."""
    if demo_skip_requested(DEMO_TALK_SESSION_ID) or not _world_present() or not _ren_present():
        return False

    from engine.session_store import load_session

    if load_session(DEMO_TALK_SESSION_ID) is not None:
        return False

    from engine.runtime_roster import (
        dedupe_active_chars,
        ensure_runtime_user_character,
        finalize_character_dm_roster,
        inject_runtime_npc_character,
        tag_session_roster,
    )
    from engine.context import create_context, ensure_user_character_label, save_session
    from engine.dm_sandbox import delete_dm_sandbox, provision_dm_sandbox
    from engine.play_profile import apply_play_profile_to_context, merge_systems
    from engine.state_manager import StateManager, close_state_manager
    from engine.studio.library_manager import load_character
    from engine.timeline_ops import rebuild_history_from_turn_log

    try:
        provision = provision_dm_sandbox(DEMO_WORLD_ID, DEMO_TALK_NPC_ID)
    except Exception as ex:
        print(f"[sessions] Talk demo seed skipped (sandbox): {ex}")
        return False

    sandbox_id = str(provision.get("world_id") or "").strip()
    target_char_id = str(provision.get("char_key") or DEMO_TALK_NPC_ID).strip().lower()
    target_name = str(provision.get("target_name") or "Ren Carver").strip() or "Ren Carver"
    if not sandbox_id:
        print("[sessions] Talk demo seed skipped: empty sandbox id.")
        return False

    jordan = load_character(DEMO_WORLD_ID, DEMO_USER_ID)
    if not isinstance(jordan, dict):
        jordan = load_character("standalone", DEMO_USER_ID)
    if not isinstance(jordan, dict):
        print("[sessions] Talk demo seed skipped: Jordan Reed missing.")
        try:
            delete_dm_sandbox(sandbox_id)
        except Exception:
            pass
        return False

    state = None
    saved = False
    try:
        state = StateManager(world_name=sandbox_id)
        target_seed = state.get_character(target_char_id) or state.characters.get(target_char_id)
        if target_seed is None:
            print("[sessions] Talk demo seed skipped: Ren missing from sandbox.")
            return False

        active_chars: List[Dict[str, Any]] = []
        inject_runtime_npc_character(
            state=state,
            active_chars=active_chars,
            npc_id=target_char_id,
            npc_character=target_seed,
        )
        ensure_runtime_user_character(
            state=state,
            active_chars=active_chars,
            user_character_id=DEMO_USER_ID,
            persona_character=jordan,
            persona_id=DEMO_USER_ID,
        )
        active_chars = dedupe_active_chars(active_chars)
        active_chars = tag_session_roster(active_chars, DEMO_USER_ID, DEMO_USER_ID)
        active_chars = finalize_character_dm_roster(
            active_chars,
            user_character_id=DEMO_USER_ID,
            persona_id=DEMO_USER_ID,
            target_char_id=target_char_id,
        )
        if not active_chars:
            print("[sessions] Talk demo seed skipped: empty roster.")
            return False

        systems = merge_systems("adaptive", None, character_dm=True, use_inventory=None)
        ctx = create_context(
            state_manager=state,
            characters=active_chars,
            user_character=DEMO_USER_ID,
            scene=DEMO_TALK_SCENE,
            mode="api",
            use_inventory=bool(systems.get("inventory", True)),
            memory_isolated=True,
        )
        ctx["systems"] = systems
        apply_play_profile_to_context(ctx, "adaptive")
        ctx["demo"] = True
        ctx["chat_mode"] = "character_dm"
        ctx["target_character_id"] = target_char_id
        ctx["target_character_name"] = target_name
        ctx["target_world_id"] = DEMO_WORLD_ID
        ctx["source_world_id"] = DEMO_WORLD_ID
        ctx["sandbox_world_id"] = sandbox_id
        ctx["memory_isolated"] = True
        ctx["world_state"] = ""
        ctx["persona_id"] = DEMO_USER_ID
        ctx["memory_session_id"] = DEMO_TALK_SESSION_ID
        ctx["turn_count"] = 1
        ensure_user_character_label(ctx)

        ren_name = str(target_seed.get("name") or target_name).strip() or target_name
        turn_log = _build_talk_turn_log(DEMO_TALK_SCENE, ren_name)
        ctx["history"] = rebuild_history_from_turn_log(turn_log, panels_to_text=_panels_to_text)

        try:
            from engine.memory.policy import enable_event_sourced_mode

            enable_event_sourced_mode(ctx)
        except Exception:
            pass
        try:
            from engine.context.session_persist import seed_session_roster_locations

            seed_session_roster_locations(ctx)
        except Exception as ex:
            print(f"[sessions] Talk demo seed location write skipped: {ex}")

        save_session(ctx, session_id=DEMO_TALK_SESSION_ID, label=DEMO_TALK_LABEL, turn_log=turn_log)
        saved = True
        print(f"[sessions] Seeded demo chat {DEMO_TALK_SESSION_ID}.")
        return True
    except Exception as ex:
        print(f"[sessions] Talk demo seed skipped: {ex}")
        return False
    finally:
        if state is not None:
            close_state_manager(state)
        if sandbox_id and not saved:
            try:
                delete_dm_sandbox(sandbox_id)
            except Exception:
                pass
