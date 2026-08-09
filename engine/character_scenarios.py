"""Starting scenario presets for Character DM deploy."""

from __future__ import annotations

from typing import Any, Dict, List


def _preset_scenario_text(item: Any) -> str:
    if isinstance(item, str):
        return item.strip()
    if not isinstance(item, dict):
        return ""
    return str(
        item.get("scenario") or item.get("scene") or item.get("description") or ""
    ).strip()


def normalize_starting_scenarios(char: Any) -> List[Dict[str, str]]:
    """
    Return ``[{title, scenario}, ...]`` — opening *guidance* presets, not location.
    """
    if not isinstance(char, dict):
        return []

    out: List[Dict[str, str]] = []
    seen: set[str] = set()
    raw = char.get("starting_scenarios")
    if isinstance(raw, list):
        for i, item in enumerate(raw):
            text = _preset_scenario_text(item)
            if not text or text in seen:
                continue
            if isinstance(item, dict):
                title = str(item.get("title") or item.get("name") or f"Scenario {i + 1}").strip()
            else:
                title = f"Scenario {i + 1}"
            out.append({"title": title or f"Scenario {i + 1}", "scenario": text})
            seen.add(text)

    legacy = str(char.get("scenario") or "").strip()
    if legacy and legacy not in seen:
        out.insert(0, {"title": "Default", "scenario": legacy})

    return out


def normalize_scenario_preset_list(raw: Any) -> List[Dict[str, str]]:
    """Return ``[{title, scenario}, ...]`` from a list of preset rows or dict wrapper."""
    if isinstance(raw, dict) and isinstance(raw.get("scenarios"), list):
        raw = raw["scenarios"]
    if not isinstance(raw, list):
        return []

    out: List[Dict[str, str]] = []
    seen: set[str] = set()
    for i, item in enumerate(raw):
        text = _preset_scenario_text(item)
        if not text or text in seen:
            continue
        if isinstance(item, dict):
            title = str(item.get("title") or item.get("name") or f"Scenario {i + 1}").strip()
        else:
            title = f"Scenario {i + 1}"
        out.append({"title": title or f"Scenario {i + 1}", "scenario": text})
        seen.add(text)
    return out
