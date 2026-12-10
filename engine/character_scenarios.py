"""Starting scenario presets for Character DM and world Deploy."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple


def _legacy_blob_text(item: Any) -> str:
    """Single-field opening used before first_message/context split."""
    if isinstance(item, str):
        return item.strip()
    if not isinstance(item, dict):
        return ""
    return str(
        item.get("scenario") or item.get("scene") or item.get("description") or ""
    ).strip()


def _preset_first_message(item: Any) -> str:
    if isinstance(item, str):
        return item.strip()
    if not isinstance(item, dict):
        return ""
    explicit = str(
        item.get("first_message") or item.get("opening") or ""
    ).strip()
    if explicit:
        return explicit
    return _legacy_blob_text(item)


def _preset_context(item: Any) -> str:
    if isinstance(item, str):
        # Plain string presets: same text oils the narrator.
        return item.strip()
    if not isinstance(item, dict):
        return ""
    if "context" in item:
        return str(item.get("context") or "").strip()
    # Legacy single blob → oil matches the opening.
    return _legacy_blob_text(item)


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


def _preset_fingerprint(
    title: str,
    first_message: str,
    context: str,
    preset_id: str = "",
) -> str:
    """Title + opening + context, plus preset id when the row has one.

    Two presets that share an opening stay distinct when the title or id differs.
    An exact repeat of title, opening, and context still collapses.
    """
    body = f"{title}\n{first_message}\n{context}".strip().lower()
    ident = str(preset_id or "").strip().lower()
    if ident:
        return f"{ident}\n{body}"
    return body


def normalize_scenario_entry(raw: Any) -> Optional[Dict[str, Any]]:
    """Normalize one preset to ``{title, first_message, context, ...}``.

    Legacy ``scenario`` / ``scene`` / ``description`` fill both first_message and
    context when the split fields are absent. Unknown keys are ignored.
    """
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        return {
            "title": "Scenario",
            "first_message": text,
            "context": text,
            # Compat alias for callers still reading ``scenario`` as the opening.
            "scenario": text,
        }
    if not isinstance(raw, dict):
        return None
    first_message = _preset_first_message(raw)
    context = _preset_context(raw)
    if not first_message and not context:
        return None
    title = str(raw.get("title") or raw.get("name") or "Scenario").strip() or "Scenario"
    return {
        "title": title,
        "first_message": first_message,
        "context": context,
        "scenario": first_message or context,
        **scenario_extras(raw),
    }


def _append_preset(out: List[Dict[str, Any]], seen: set[str], item: Any, index: int) -> None:
    norm = normalize_scenario_entry(item)
    if not norm:
        return
    preset_id = str(item.get("id") or "").strip() if isinstance(item, dict) else ""
    key = _preset_fingerprint(
        norm["title"], norm["first_message"], norm["context"], preset_id
    )
    if not key or key in seen:
        return
    if not str(norm.get("title") or "").strip() or norm["title"] == "Scenario":
        norm["title"] = str(
            (item.get("title") or item.get("name") if isinstance(item, dict) else "")
            or f"Scenario {index + 1}"
        ).strip() or f"Scenario {index + 1}"
    out.append(norm)
    seen.add(key)


def normalize_starting_scenarios(char: Any) -> List[Dict[str, Any]]:
    """
    Return ``[{title, first_message, context, scenario, location?, characters?}, ...]``.

    ``first_message`` is the player-visible opening. ``context`` is narrator oil.
    ``scenario`` mirrors the opening for older Deploy/UI readers.
    ``location`` and ``characters`` are optional Deploy fills.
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
    if legacy:
        key = _preset_fingerprint("Default", legacy, legacy)
        if key and key not in seen:
            out.insert(
                0,
                {
                    "title": "Default",
                    "first_message": legacy,
                    "context": legacy,
                    "scenario": legacy,
                },
            )
            seen.add(key)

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


def scenario_opening_and_context(preset: Any) -> Tuple[str, str]:
    """Return ``(first_message, context)`` from a normalized or raw preset."""
    norm = normalize_scenario_entry(preset)
    if not norm:
        return "", ""
    return str(norm.get("first_message") or ""), str(norm.get("context") or "")
