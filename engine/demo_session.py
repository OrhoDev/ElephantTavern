"""Seed the Crossing Gate world chat on first launch.

Ashfall Crossing stays a normal world pack. Fresh installs get one Play session
at Crossing Gate so the first sample shows a place, a cast, and a scene.
Deleting it writes a skip marker so startup will not recreate it. Talk is for a
character the person imported or authored. Never assigns ``GAME_SESSION``.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

DEMO_SESSION_ID = "demo_ashfall_crossing"
DEMO_WORLD_ID = "ashfall_crossing"
DEMO_SCENE = "Crossing Gate"
DEMO_LABEL = "Crossing Gate"
DEMO_USER_ID = "jordan_reed"
DEMO_NPC_ID = "guild_officer_kesh"
_SKIP_FILES = {
    DEMO_SESSION_ID: ".skip_demo_ashfall_crossing",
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
            from engine.player_attitude import seed_player_attitudes

            seed_player_attitudes(ctx)
        except Exception as ex:
            print(f"[sessions] Demo seed location write skipped: {ex}")

        save_session(ctx, session_id=DEMO_SESSION_ID, label=DEMO_LABEL, turn_log=turn_log)
        print(f"[sessions] Seeded demo chat {DEMO_SESSION_ID}.")
        return True
    finally:
        close_state_manager(state)


def seed_demo_talk_session_if_needed() -> bool:
    """Character Talk is not a seeded sample. Crossing Gate is the only demo chat."""
    return False

