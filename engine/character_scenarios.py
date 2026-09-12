"""Starting scenario presets for Character DM and world Deploy."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def _preset_scenario_text(item: Any) -> str:
    if isinstance(item, str):
        return item.strip()
    if not isinstance(item, dict):
        return ""
    return str(
        item.get("scenario") or item.get("scene") or item.get("description") or ""
    ).strip()


def _normalize_scenario_characters(raw: Any) -> List[str]:
    if isinstance(raw, str):
        parts = [part.strip() for part in raw.split(",") if part.strip()]
        raw = parts
    if not isinstance(raw, list):
        return []
    out: List[str] = []
    seen: set[str] = set()
    for item in raw:
        name = ""
        if isinstance(item, str):
            name = item.strip()
        elif isinstance(item, dict):
            name = str(
                item.get("name") or item.get("char_key") or item.get("id") or ""
            ).strip()
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(name)
    return out


def scenario_extras(item: Any) -> Dict[str, Any]:
    """Optional ``location`` / ``characters``; empty values are omitted (unset)."""
    if not isinstance(item, dict):
        return {}
    extras: Dict[str, Any] = {}
    location = str(item.get("location") or "").strip()
    if location:
        extras["location"] = location
    characters = _normalize_scenario_characters(item.get("characters"))
    if characters:
        extras["characters"] = characters
    return extras


def normalize_scenario_entry(raw: Any) -> Optional[Dict[str, Any]]:
    """Normalize one preset to ``{title, scenario, ...}``. Unknown keys are ignored."""
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        return {"title": "Scenario", "scenario": text}
    if not isinstance(raw, dict):
        return None
    scenario = _preset_scenario_text(raw)
    if not scenario:
        return None
    title = str(raw.get("title") or raw.get("name") or "Scenario").strip() or "Scenario"
    return {"title": title, "scenario": scenario, **scenario_extras(raw)}


def _append_preset(out: List[Dict[str, Any]], seen: set[str], item: Any, index: int) -> None:
    text = _preset_scenario_text(item)
    if not text or text in seen:
        return
    if isinstance(item, dict):
        title = str(item.get("title") or item.get("name") or f"Scenario {index + 1}").strip()
        extras = scenario_extras(item)
    else:
        title = f"Scenario {index + 1}"
        extras = {}
    out.append({"title": title or f"Scenario {index + 1}", "scenario": text, **extras})
    seen.add(text)


def normalize_starting_scenarios(char: Any) -> List[Dict[str, Any]]:
    """
    Return ``[{title, scenario, location?, characters?}, ...]``.

    ``scenario`` is opening prose. ``location`` and ``characters`` are optional
    Deploy fills; empty values are omitted so callers leave those fields alone.
    """
    if not isinstance(char, dict):
        return []

    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    raw = char.get("starting_scenarios")
    if isinstance(raw, list):
        for i, item in enumerate(raw):
            _append_preset(out, seen, item, i)

    legacy = str(char.get("scenario") or "").strip()
    if legacy and legacy not in seen:
        out.insert(0, {"title": "Default", "scenario": legacy})

    return out


def normalize_scenario_preset_list(raw: Any) -> List[Dict[str, Any]]:
    """Return preset rows from a list or ``{scenarios: [...]}`` wrapper."""
    if isinstance(raw, dict) and isinstance(raw.get("scenarios"), list):
        raw = raw["scenarios"]
    if not isinstance(raw, list):
        return []

    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for i, item in enumerate(raw):
        _append_preset(out, seen, item, i)
    return out
