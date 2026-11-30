"""World-attached resource bars.

Library entries are authored baseline. The number on a character is session
state. A band is chosen from that number; the narrator does not pick it.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

MAX_ATTACHED_BARS = 4
MAX_BANDS = 8
_STAT_KEY = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_BUILTIN_KEYS = frozenset({"hp", "energy", "max_hp", "max_energy"})


def is_resource_stat(stat: str) -> bool:
    return bool(_STAT_KEY.match(str(stat or "").strip().lower()))


def stat_key_for_id(bar_id: str) -> str:
    raw = str(bar_id or "").strip().lower().replace("-", "_")
    raw = re.sub(r"[^a-z0-9_]", "", raw)
    if not is_resource_stat(raw) or raw in _BUILTIN_KEYS:
        return ""
    return raw


def _clip(text: Any, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit].strip()


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def normalize_band(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    lo = _as_int(raw.get("min"), 0)
    hi = _as_int(raw.get("max"), lo)
    if hi < lo:
        hi = lo
    tick = None
    raw_tick = raw.get("tick")
    if isinstance(raw_tick, dict):
        mode = str(raw_tick.get("mode") or "lose").strip().lower()
        if mode not in ("lose", "gain"):
            mode = "lose"
        amount = abs(_as_int(raw_tick.get("amount"), 0))
        if amount > 0:
            tick = {"mode": mode, "amount": min(amount, 9999)}
    return {
        "min": lo,
        "max": hi,
        "caption": _clip(raw.get("caption"), 40),
        "instruction": _clip(raw.get("instruction"), 200),
        "block_techniques": bool(raw.get("block_techniques")),
        "tick": tick,
    }


def normalize_bar(raw: Any) -> Dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    bar_id = str(data.get("id") or "").strip().lower()
    name = str(data.get("name") or bar_id or "Bar").strip() or "Bar"
    minimum = _as_int(data.get("minimum"), 0)
    maximum = _as_int(data.get("maximum"), 100)
    if maximum <= minimum:
        maximum = minimum + 1
    start = _as_int(data.get("start"), minimum)
    start = max(minimum, min(maximum, start))
    color = str(data.get("color") or "").strip()
    if not _HEX_COLOR.match(color):
        color = "#c4a35a"
    bands = []
    for row in data.get("bands") or []:
        band = normalize_band(row)
        if band is None:
            continue
        bands.append(band)
        if len(bands) >= MAX_BANDS:
            break
    tags = []
    for tag in data.get("tags") or []:
        text = str(tag or "").strip()
        if text:
            tags.append(text)
    stat_key = stat_key_for_id(bar_id)
    return {
        "id": bar_id,
        "name": name[:40],
        "description": _clip(data.get("description"), 400),
        "tags": tags[:12],
        "color": color,
        "icon_name": _clip(data.get("icon_name"), 64),
        "minimum": minimum,
        "maximum": maximum,
        "start": start,
        "stat_key": stat_key,
        "bands": bands,
    }


def select_band(value: int, bands: Any) -> Optional[Dict[str, Any]]:
    try:
        current = int(value)
    except (TypeError, ValueError):
        current = 0
    for band in bands or []:
        if not isinstance(band, dict):
            continue
        lo = _as_int(band.get("min"), 0)
        hi = _as_int(band.get("max"), lo)
        if lo <= current <= hi:
            return band
    return None


def resolve_attached_bars(config: Any) -> List[Dict[str, Any]]:
    """Library bars named on the world, capped, unknown ids dropped."""
    if not isinstance(config, dict):
        return []
    raw_ids = config.get("resource_bars")
    if not isinstance(raw_ids, list):
        raw_ids = []
        resources = (config.get("ui_config") or {}).get("resources") if isinstance(config.get("ui_config"), dict) else None
        if isinstance(resources, list):
            for row in resources:
                if isinstance(row, dict) and row.get("bar_id"):
                    raw_ids.append(row.get("bar_id"))
    from engine.library.bars import get_bar

    out: List[Dict[str, Any]] = []
    seen = set()
    for raw in raw_ids:
        bar = get_bar(str(raw or ""))
        if not bar or not bar.get("stat_key"):
            continue
        key = str(bar["stat_key"])
        if key in seen:
            continue
        seen.add(key)
        out.append(bar)
        if len(out) >= MAX_ATTACHED_BARS:
            break
    return out


def bars_from_context(context: Any) -> List[Dict[str, Any]]:
    if not isinstance(context, dict):
        return []
    sm = context.get("state_manager")
    cfg = getattr(sm, "config", None) if sm is not None else None
    if not isinstance(cfg, dict):
        cfg = context.get("world_config") if isinstance(context.get("world_config"), dict) else {}
    return resolve_attached_bars(cfg)


def sync_resource_bars_into_context(context: Any) -> int:
    """Fill attached bar stats onto the live roster. Safe to call mid-session."""
    if not isinstance(context, dict):
        return 0
    sm = context.get("state_manager")
    cfg = getattr(sm, "config", None) if sm is not None else None
    if not isinstance(cfg, dict):
        cfg = context.get("world_config") if isinstance(context.get("world_config"), dict) else None
    if not isinstance(cfg, dict):
        return 0
    bars = resolve_attached_bars(cfg)
    if not bars:
        return 0
    from engine.character_vitals import ensure_character_stats

    filled = 0
    for character in context.get("characters") or []:
        if not isinstance(character, dict):
            continue
        ensure_character_stats(character, cfg)
        filled += 1
    return filled


def attach_bars_to_config(config: Dict[str, Any], bar_ids: Any) -> List[str]:
    """Write ``resource_bars`` and the HUD rows for those bars. Built-in HP and energy stay."""
    wanted = []
    seen = set()
    for raw in bar_ids or []:
        text = str(raw or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        wanted.append(text)
        if len(wanted) >= MAX_ATTACHED_BARS:
            break
    config["resource_bars"] = wanted
    bars = resolve_attached_bars(config)
    config["resource_bars"] = [bar["id"] for bar in bars]

    ui = config.setdefault("ui_config", {})
    if not isinstance(ui, dict):
        ui = {}
        config["ui_config"] = ui
    existing = ui.get("resources") if isinstance(ui.get("resources"), list) else []
    by_key = {
        str(row.get("key")): dict(row)
        for row in existing
        if isinstance(row, dict) and row.get("key") in ("hp", "energy")
    }
    sm = config.get("system_math") if isinstance(config.get("system_math"), dict) else {}
    hp = dict(by_key.get("hp") or {"key": "hp", "color": "#ff4444", "max_key": "max_hp"})
    hp["key"] = "hp"
    hp["max_key"] = "max_hp"
    hp["display"] = str(sm.get("health_stat") or hp.get("display") or "HP")
    resources = [hp]
    if "energy" in by_key or sm.get("energy_stat"):
        energy = dict(by_key.get("energy") or {"key": "energy", "color": "#8844ff", "max_key": "max_energy"})
        energy["key"] = "energy"
        energy["max_key"] = "max_energy"
        energy["display"] = str(sm.get("energy_stat") or energy.get("display") or "Energy")
        resources.append(energy)
    for bar in bars:
        resources.append({
            "key": bar["stat_key"],
            "display": bar["name"],
            "color": bar["color"],
            "max_key": f"max_{bar['stat_key']}",
            "bar_id": bar["id"],
        })
    ui["resources"] = resources
    return list(config["resource_bars"])


def fill_bar_stats(stats: Dict[str, Any], bars: List[Dict[str, Any]]) -> None:
    if not isinstance(stats, dict):
        return
    for bar in bars or []:
        key = str(bar.get("stat_key") or "")
        if not key:
            continue
        minimum = _as_int(bar.get("minimum"), 0)
        maximum = _as_int(bar.get("maximum"), minimum + 1)
        start = _as_int(bar.get("start"), minimum)
        stats[f"max_{key}"] = maximum
        stats[f"min_{key}"] = minimum
        if stats.get(key) is None:
            stats[key] = start
        stats[key] = max(minimum, min(maximum, _as_int(stats.get(key), start)))


def refresh_resource_captions(character: Dict[str, Any], bars: List[Dict[str, Any]]) -> None:
    state = character.setdefault("state", {})
    if not isinstance(state, dict):
        return
    stats = state.get("stats") if isinstance(state.get("stats"), dict) else {}
    captions: Dict[str, str] = {}
    for bar in bars or []:
        key = str(bar.get("stat_key") or "")
        if not key or stats.get(key) is None:
            continue
        band = select_band(_as_int(stats.get(key), 0), bar.get("bands"))
        caption = str((band or {}).get("caption") or "").strip()
        if caption:
            captions[key] = caption
    state["resource_captions"] = captions


def clamp_resource_value(bar: Dict[str, Any], value: Any) -> Optional[int]:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    minimum = _as_int(bar.get("minimum"), 0)
    maximum = _as_int(bar.get("maximum"), minimum)
    return max(minimum, min(maximum, number))


def _match_bar(bars: List[Dict[str, Any]], token: str) -> Optional[Dict[str, Any]]:
    needle = str(token or "").strip().lower().replace("-", "_")
    if not needle:
        return None
    for bar in bars:
        if str(bar.get("stat_key") or "") == needle:
            return bar
        if str(bar.get("id") or "").lower().replace("-", "_") == needle:
            return bar
    return None


def apply_resource_attribute(change: Dict[str, Any], attribute: str, context: Dict[str, Any]) -> bool:
    """Set a declared bar to the analyst's number, clamped. Unknown bars are dropped."""
    from engine.context.roster_labels import get_active_character

    token = attribute.split(".", 1)[1].strip() if "." in attribute else ""
    bars = bars_from_context(context)
    bar = _match_bar(bars, token)
    if bar is None:
        change["flag"] = "resource_not_attached"
        return False
    clamped = clamp_resource_value(bar, change.get("new_value"))
    if clamped is None:
        change["flag"] = "resource_not_numeric"
        return False
    target = get_active_character(context, str(change.get("entity") or ""))
    if not isinstance(target, dict):
        change["flag"] = "resource_not_attached"
        return False
    state = target.setdefault("state", {})
    if not isinstance(state, dict):
        change["flag"] = "resource_not_attached"
        return False
    stats = state.setdefault("stats", {})
    if not isinstance(stats, dict):
        change["flag"] = "resource_not_attached"
        return False
    stats[bar["stat_key"]] = clamped
    stats[f"max_{bar['stat_key']}"] = _as_int(bar.get("maximum"), clamped)
    stats[f"min_{bar['stat_key']}"] = _as_int(bar.get("minimum"), 0)
    refresh_resource_captions(target, bars)
    change["new_value"] = clamped
    return True


def _apply_band_tick(stats: Dict[str, Any], bar: Dict[str, Any], tick: Dict[str, Any]) -> int:
    key = str(bar.get("stat_key") or "")
    amount = abs(_as_int(tick.get("amount"), 0))
    if not key or amount <= 0:
        return 0
    signed = amount if str(tick.get("mode") or "") == "gain" else -amount
    stats[key] = _as_int(stats.get(key), 0) + signed
    clamped = clamp_resource_value(bar, stats.get(key))
    if clamped is None:
        return 0
    stats[key] = clamped
    return signed if clamped == _as_int(stats.get(key), 0) else signed


def tick_character_bars(character: Dict[str, Any], context: Any) -> List[str]:
    """Apply the active band's tick. The band is chosen from the committed value."""
    if not isinstance(character, dict):
        return []
    bars = bars_from_context(context)
    if not bars:
        return []
    state = character.setdefault("state", {})
    if not isinstance(state, dict):
        return []
    stats = state.setdefault("stats", {})
    if not isinstance(stats, dict):
        return []
    events: List[str] = []
    name = str(character.get("name") or "Character").strip() or "Character"
    for bar in bars:
        key = str(bar.get("stat_key") or "")
        if not key or stats.get(key) is None:
            continue
        band = select_band(_as_int(stats.get(key), 0), bar.get("bands"))
        tick = (band or {}).get("tick") if isinstance(band, dict) else None
        if not isinstance(tick, dict):
            continue
        before = _as_int(stats.get(key), 0)
        _apply_band_tick(stats, bar, tick)
        after = _as_int(stats.get(key), before)
        if after == before:
            continue
        verb = "gains" if after > before else "loses"
        events.append(f"{name} {verb} {abs(after - before)} {bar.get('name') or key}")
    refresh_resource_captions(character, bars)
    return events


def bar_blocks_techniques(character: Any, config: Any) -> Optional[str]:
    if not isinstance(character, dict):
        return None
    bars = resolve_attached_bars(config if isinstance(config, dict) else {})
    stats = ((character.get("state") or {}).get("stats") or {}) if isinstance(character.get("state"), dict) else {}
    if not isinstance(stats, dict):
        return None
    for bar in bars:
        key = str(bar.get("stat_key") or "")
        if not key or stats.get(key) is None:
            continue
        band = select_band(_as_int(stats.get(key), 0), bar.get("bands"))
        if isinstance(band, dict) and band.get("block_techniques"):
            caption = str(band.get("caption") or bar.get("name") or key).strip()
            return caption or key
    return None


def resource_now_lines(context: Any, characters: Any = None) -> List[str]:
    """One line per visible bar, from the committed value and its band."""
    bars = bars_from_context(context)
    if not bars:
        return []
    roster = characters if characters is not None else (context or {}).get("characters")
    lines: List[str] = []
    for character in roster or []:
        if not isinstance(character, dict):
            continue
        name = str(character.get("name") or "").strip()
        stats = ((character.get("state") or {}).get("stats") or {}) if isinstance(character.get("state"), dict) else {}
        if not name or not isinstance(stats, dict):
            continue
        for bar in bars:
            key = str(bar.get("stat_key") or "")
            if not key or stats.get(key) is None:
                continue
            current = _as_int(stats.get(key), 0)
            maximum = _as_int(stats.get(f"max_{key}"), _as_int(bar.get("maximum"), current))
            band = select_band(current, bar.get("bands")) or {}
            label = str(bar.get("name") or key)
            line = f"{name} {label}: {current}/{maximum}"
            caption = str(band.get("caption") or "").strip()
            if caption:
                line += f" ({caption})"
            instruction = str(band.get("instruction") or "").strip()
            if instruction:
                line += f". {instruction}"
            lines.append(line)
    return lines
