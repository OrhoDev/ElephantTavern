from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from engine.chapter_prefs import chapter_names_from_prefs, set_chapter_name
from engine.message_format import normalize_prose_format
from engine.narration_pacing import (
    CAST_TIERS,
    PROSE_TIERS,
    resolve_cast_tier,
    resolve_prose_tier,
    response_length_for_prose_tier,
)


def _scene_display(ctx: Optional[Dict[str, Any]]) -> str:
    """Parent, sublocation for HUD; falls back to raw scene."""
    try:
        from engine.location import scene_display_from_context

        return scene_display_from_context(ctx) or str((ctx or {}).get("scene") or "")
    except Exception:
        return str((ctx or {}).get("scene") or "")


def _default_session_prefs() -> Dict[str, Any]:
    return {
        "chapters_enabled": True,
        "chapter_turns": 20,
        "chapter_names": {},
        "weather": "",
        "temp": "",
        "narration_verbosity": "normal",
        "narration_cast": "focused",
        "prose_format": "asterisk",
        "lock_time": False,
        "lock_location": False,
        "style_steering_enabled": True,
        "inherit_world_style_steering": True,
        "style_steering_refresh_threshold": 3,
        "author_note": "",
        "offscreen_every_turns": 12,
        "offscreen_enabled": True,
        "relation_neutral_below": 0.35,
    }


# Customization / presentation prefs live on the save, not on a single draft take.
# Draft snapshots still carry a copy for persistence, but live switches re-apply these.
SESSION_SCOPED_PREF_KEYS = frozenset({
    "chapters_enabled",
    "chapter_turns",
    "chapter_names",
    "weather",
    "temp",
    "narration_verbosity",
    "narration_cast",
    "prose_format",
    "hp_color",
    "energy_color",
    "lock_time",
    "lock_location",
    "style_steering_enabled",
    "inherit_world_style_steering",
    "style_steering_refresh_threshold",
    "author_note",
    "offscreen_every_turns",
    "offscreen_enabled",
    "relation_neutral_below",
})


def overlay_session_scoped_prefs(source_ctx: Optional[Dict[str, Any]], target_ctx: Dict[str, Any]) -> None:
    """Copy save-scoped customization prefs from ``source_ctx`` onto ``target_ctx``."""
    if not isinstance(target_ctx, dict):
        return
    if isinstance(source_ctx, dict):
        for key in ("systems", "use_inventory"):
            if key in source_ctx:
                target_ctx[key] = copy.deepcopy(source_ctx[key])
        # The clock is story state. How fast it runs is a setting.
        src_ch, dst_ch = source_ctx.get("chrono"), target_ctx.get("chrono")
        if isinstance(src_ch, dict) and isinstance(dst_ch, dict):
            dst_ch.update({k: src_ch[k] for k in ("enabled", "minutes_per_turn", "tick_opt_in") if k in src_ch})
    src_sp = (source_ctx or {}).get("session_prefs") if isinstance(source_ctx, dict) else None
    if not isinstance(src_sp, dict):
        return
    dst_sp = target_ctx.get("session_prefs")
    if not isinstance(dst_sp, dict):
        dst_sp = _default_session_prefs()
        target_ctx["session_prefs"] = dst_sp
    for key in SESSION_SCOPED_PREF_KEYS:
        if key in src_sp:
            dst_sp[key] = copy.deepcopy(src_sp[key])
    # Keep derived prose length in sync with verbosity when present.
    if "narration_verbosity" in src_sp:
        tier = resolve_prose_tier({"session_prefs": dst_sp})
        target_ctx["response_length"] = response_length_for_prose_tier(tier)


def propagate_session_scoped_prefs_to_drafts(
    live_ctx: Dict[str, Any],
    turn_log: Optional[List[Any]] = None,
) -> None:
    """Rewrite session-scoped prefs onto latest-turn draft snapshots so selects stay consistent."""
    log = turn_log if isinstance(turn_log, list) else None
    if not log:
        return
    latest = log[-1] if log else None
    if not isinstance(latest, dict):
        return
    runtime = latest.get("_runtime")
    if not isinstance(runtime, dict):
        return
    pre = runtime.get("pre_context")
    if isinstance(pre, dict):
        overlay_session_scoped_prefs(live_ctx, pre)
    dcs = runtime.get("draft_contexts")
    if isinstance(dcs, list):
        for snap in dcs:
            if isinstance(snap, dict):
                overlay_session_scoped_prefs(live_ctx, snap)


class InferencePrefsBody(BaseModel):
    narration_temperature: Optional[float] = None
    decision_temperature: Optional[float] = None
    failure_temperature: Optional[float] = None
    top_p: Optional[float] = None
    model: Optional[str] = None
    stream_narration: Optional[bool] = None


class SessionUIPrefsBody(BaseModel):
    inference: Optional[InferencePrefsBody] = None
    groq_api_key: Optional[str] = None


class SessionPlayPrefsBody(BaseModel):
    scene: Optional[str] = None
    chrono_enabled: Optional[bool] = None
    minutes_per_turn: Optional[int] = None
    chapters_enabled: Optional[bool] = None
    chapter_turns: Optional[int] = None
    chapter_number: Optional[int] = None
    chapter_name: Optional[str] = None
    day: Optional[int] = None
    minutes: Optional[int] = None
    start_weekday: Optional[int] = None
    weather: Optional[str] = None
    temp: Optional[str] = None
    narration_verbosity: Optional[str] = None
    narration_cast: Optional[str] = None
    prose_format: Optional[str] = None
    hp_color: Optional[str] = None
    energy_color: Optional[str] = None
    lock_time: Optional[bool] = None
    lock_location: Optional[bool] = None
    style_steering_enabled: Optional[bool] = None
    inherit_world_style_steering: Optional[bool] = None
    style_steering_refresh_threshold: Optional[int] = None
    author_note: Optional[str] = None
    offscreen_every_turns: Optional[int] = None
    offscreen_enabled: Optional[bool] = None
    relation_neutral_below: Optional[float] = None
    advance_chrono_phase: Optional[bool] = None
    token_economy_preset: Optional[str] = None  # ignored; kept so old clients do not 422
    # Supplemental systems only; cores are forced on server-side.
    systems: Optional[Dict[str, Any]] = None


def _relation_neutral_below(sp: Dict[str, Any]) -> float:
    from engine.relation_steps import clamp_quiet_below

    if not isinstance(sp, dict) or "relation_neutral_below" not in sp:
        return 0.35
    return clamp_quiet_below(sp.get("relation_neutral_below"))


def _style_pending(ctx: Dict[str, Any]) -> int:
    try:
        from engine.style_steering import pending_feedback_count

        return int(pending_feedback_count(ctx))
    except Exception:
        return 0


def _style_refreshed_at(ctx: Dict[str, Any]) -> str:
    cache = ctx.get("style_steering_cache") if isinstance(ctx.get("style_steering_cache"), dict) else {}
    return str(cache.get("refreshed_at") or "")


def _is_character_dm_context(ctx: Dict[str, Any]) -> bool:
    return str(ctx.get("chat_mode") or "").strip().lower() == "character_dm"


def _systems_for_prefs(ctx: Dict[str, Any]) -> Dict[str, Any]:
    from engine.play_profile import apply_supplemental_guards, base_systems_for_profile

    character_dm = _is_character_dm_context(ctx)
    systems = ctx.get("systems") if isinstance(ctx.get("systems"), dict) else {}
    out = dict(base_systems_for_profile("adaptive", character_dm=character_dm))
    out.update({k: v for k, v in systems.items() if k in out or isinstance(v, (bool, int))})
    apply_supplemental_guards(out, character_dm=character_dm)
    ctx["systems"] = out
    ctx["use_inventory"] = bool(out.get("inventory"))
    return dict(out)


def _play_prefs_from_context(ctx: Dict[str, Any]) -> Dict[str, Any]:
    from engine.chrono.tick import normalize_chrono_pace

    ch = ctx.get("chrono") if isinstance(ctx.get("chrono"), dict) else {}
    if ch:
        normalize_chrono_pace(ch)
    sp = ctx.get("session_prefs") if isinstance(ctx.get("session_prefs"), dict) else {}
    return {
        "scene": str(ctx.get("scene") or ""),
        "scene_display": _scene_display(ctx),
        "chrono_enabled": bool(ch.get("enabled", True)),
        "minutes_per_turn": int(ch.get("minutes_per_turn", 0) or 0),
        "day": int(ch.get("day", 1)),
        "minutes": int(ch.get("minutes", 0)),
        "start_weekday": int(ch.get("start_weekday", 0)) % 7,
        "chapters_enabled": bool(sp.get("chapters_enabled", False)),
        "chapter_turns": max(1, int(sp.get("chapter_turns", 20) or 20)),
        "chapter_names": chapter_names_from_prefs(sp),
        "weather": str(sp.get("weather") or ""),
        "temp": str(sp.get("temp") or ""),
        "narration_verbosity": resolve_prose_tier({"session_prefs": sp, "response_length": ctx.get("response_length")}),
        "narration_cast": resolve_cast_tier({"session_prefs": sp}),
        "prose_format": normalize_prose_format(sp.get("prose_format")),
        "response_length": str(ctx.get("response_length") or "medium"),
        "hp_color": str(sp.get("hp_color") or ""),
        "energy_color": str(sp.get("energy_color") or ""),
        "lock_time": bool(sp.get("lock_time")),
        "lock_location": bool(sp.get("lock_location")),
        "style_steering_enabled": sp.get("style_steering_enabled", True) is not False,
        "inherit_world_style_steering": sp.get("inherit_world_style_steering", True) is not False,
        "style_steering_refresh_threshold": max(1, min(10, int(sp.get("style_steering_refresh_threshold") or 3))),
        "author_note": str(sp.get("author_note") or ""),
        "offscreen_every_turns": max(1, min(100, int(sp.get("offscreen_every_turns") or 12))),
        "offscreen_enabled": sp.get("offscreen_enabled", True) is not False,
        "relation_neutral_below": _relation_neutral_below(sp),
        "style_steering_pending": _style_pending(ctx),
        "style_steering_refreshed_at": _style_refreshed_at(ctx),
        "character_dm": _is_character_dm_context(ctx),
        "systems": _systems_for_prefs(ctx),
    }


def _apply_play_prefs_patch(ctx: Dict[str, Any], body: SessionPlayPrefsBody) -> None:
    if body.systems is not None:
        from engine.play_profile import patch_live_systems

        ctx["systems"] = patch_live_systems(
            ctx.get("systems"),
            body.systems if isinstance(body.systems, dict) else {},
            character_dm=_is_character_dm_context(ctx),
        )
        ctx["use_inventory"] = bool((ctx.get("systems") or {}).get("inventory"))
    if body.scene is not None:
        ctx["scene"] = str(body.scene).strip()
    ch = ctx.setdefault("chrono", {})
    if body.chrono_enabled is not None:
        ch["enabled"] = bool(body.chrono_enabled)
    if body.minutes_per_turn is not None:
        ch["minutes_per_turn"] = max(0, int(body.minutes_per_turn))
        ch["tick_opt_in"] = ch["minutes_per_turn"] > 0
    if body.day is not None:
        ch["day"] = max(1, int(body.day))
    if body.minutes is not None:
        ch["minutes"] = max(0, min(24 * 60 - 1, int(body.minutes)))
    clock_direct = body.day is not None or body.minutes is not None
    if body.start_weekday is not None:
        ch["start_weekday"] = int(body.start_weekday) % 7
    sp = ctx.setdefault("session_prefs", _default_session_prefs())
    if not isinstance(sp, dict):
        sp = _default_session_prefs()
        ctx["session_prefs"] = sp
    if body.chapter_turns is not None:
        sp["chapter_turns"] = max(1, min(500, int(body.chapter_turns)))
    if body.chapters_enabled is not None:
        sp["chapters_enabled"] = bool(body.chapters_enabled)
        # Naming a chapter at deploy/init implies the feature is on.
        if body.chapters_enabled:
            sp.setdefault("chapter_turns", 20)
    if body.chapter_number is not None and body.chapter_name is not None:
        set_chapter_name(sp, int(body.chapter_number), str(body.chapter_name))
        if str(body.chapter_name or "").strip():
            sp["chapters_enabled"] = True
    if body.weather is not None:
        sp["weather"] = str(body.weather).strip()[:120]
    if body.temp is not None:
        sp["temp"] = str(body.temp).strip()[:40]
    if body.narration_verbosity is not None:
        v = str(body.narration_verbosity).strip().lower()
        if v in PROSE_TIERS:
            sp["narration_verbosity"] = v
            ctx["response_length"] = response_length_for_prose_tier(v)
    if body.narration_cast is not None:
        c = str(body.narration_cast).strip().lower()
        if c in CAST_TIERS:
            sp["narration_cast"] = c
    if body.prose_format is not None:
        sp["prose_format"] = normalize_prose_format(body.prose_format)
    if body.hp_color is not None:
        sp["hp_color"] = str(body.hp_color).strip()[:20]
    if body.energy_color is not None:
        sp["energy_color"] = str(body.energy_color).strip()[:20]
    if body.lock_time is not None:
        sp["lock_time"] = bool(body.lock_time)
    if body.lock_location is not None:
        sp["lock_location"] = bool(body.lock_location)
    if body.style_steering_enabled is not None:
        sp["style_steering_enabled"] = bool(body.style_steering_enabled)
    if body.inherit_world_style_steering is not None:
        sp["inherit_world_style_steering"] = bool(body.inherit_world_style_steering)
    if body.author_note is not None:
        from engine.ooc import normalize_author_note

        sp["author_note"] = normalize_author_note(body.author_note)
    if body.offscreen_every_turns is not None:
        sp["offscreen_every_turns"] = max(1, min(100, int(body.offscreen_every_turns)))
    if body.offscreen_enabled is not None:
        sp["offscreen_enabled"] = bool(body.offscreen_enabled)
    if body.relation_neutral_below is not None:
        from engine.relation_steps import clamp_quiet_below

        sp["relation_neutral_below"] = clamp_quiet_below(body.relation_neutral_below)
    if body.style_steering_refresh_threshold is not None:
        sp["style_steering_refresh_threshold"] = max(
            1, min(10, int(body.style_steering_refresh_threshold))
        )
    if body.advance_chrono_phase:
        from engine.chrono_bands import advance_phase, band_for_minutes

        before_label = band_for_minutes(int(ch.get("minutes", 0) or 0))
        new_day, new_minutes = advance_phase(
            int(ch.get("day", 1) or 1),
            int(ch.get("minutes", 0) or 0),
        )
        ch["day"] = new_day
        ch["minutes"] = new_minutes
        after_label = band_for_minutes(new_minutes)
        ctx["_last_chrono_phase_advance"] = {
            "before": before_label,
            "after": after_label,
            "day": new_day,
            "minutes": new_minutes,
        }
        try:
            from engine.memory_store import sync_world_clock_from_chrono

            sync_world_clock_from_chrono(ctx)
        except Exception:
            pass
    elif clock_direct:
        try:
            from engine.memory_store import sync_world_clock_from_chrono

            sync_world_clock_from_chrono(ctx)
        except Exception:
            pass
