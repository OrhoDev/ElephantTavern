from __future__ import annotations

from typing import Any, Dict, Optional

from pydantic import BaseModel

from engine.chapter_prefs import chapter_names_from_prefs, set_chapter_name
from engine.message_format import normalize_prose_format


def _scene_display(ctx: Optional[Dict[str, Any]]) -> str:
    """Parent, sublocation for HUD; falls back to raw scene."""
    try:
        from engine.location_context import scene_display_from_context

        return scene_display_from_context(ctx) or str((ctx or {}).get("scene") or "")
    except Exception:
        return str((ctx or {}).get("scene") or "")


def _default_session_prefs() -> Dict[str, Any]:
    return {
        "chapters_enabled": False,
        "chapter_turns": 20,
        "chapter_names": {},
        "weather": "",
        "temp": "",
        "narration_verbosity": "normal",
        "prose_format": "asterisk",
        "lock_time": False,
        "lock_location": False,
    }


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
    prose_format: Optional[str] = None
    hp_color: Optional[str] = None
    energy_color: Optional[str] = None
    lock_time: Optional[bool] = None
    lock_location: Optional[bool] = None
    advance_chrono_phase: Optional[bool] = None
    token_economy_preset: Optional[str] = None  # ignored; kept so old clients do not 422


def _play_prefs_from_context(ctx: Dict[str, Any]) -> Dict[str, Any]:
    from engine.context.prompt_blocks import normalize_chrono_pace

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
        "narration_verbosity": str(sp.get("narration_verbosity") or "normal"),
        "prose_format": normalize_prose_format(sp.get("prose_format")),
        "response_length": str(ctx.get("response_length") or "medium"),
        "hp_color": str(sp.get("hp_color") or ""),
        "energy_color": str(sp.get("energy_color") or ""),
        "lock_time": bool(sp.get("lock_time")),
        "lock_location": bool(sp.get("lock_location")),
    }


def _apply_play_prefs_patch(ctx: Dict[str, Any], body: SessionPlayPrefsBody) -> None:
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
        if v in {"brief", "normal", "vivid"}:
            sp["narration_verbosity"] = v
            ctx["response_length"] = {"brief": "short", "normal": "medium", "vivid": "long"}.get(v, "medium")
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
