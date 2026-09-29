"""Session-scoped travel plan queue (ordered stops agreed in play)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from engine.location_context import loose_location_key

_MAX_STOPS = 8
_STOP_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,79}$")

_PLAN_CUE_RE = re.compile(
    r"(?ix)"
    r"\b(?:"
    r"where\s+next|where\s+are\s+we\s+going|agreed|we\s+said|after\s+that|"
    r"place\s+we|next\s+stop|the\s+plan|itinerary|on\s+the\s+list"
    r")\b"
)


def slugify_stop_id(label: str, explicit: Optional[str] = None) -> str:
    raw = str(explicit or "").strip().lower()
    if raw:
        key = re.sub(r"[^a-z0-9_]+", "_", raw)
        key = re.sub(r"_+", "_", key).strip("_")
        if key and _STOP_ID_RE.match(key[:80]):
            return key[:80]
    base = re.sub(r"[^a-z0-9]+", "_", str(label or "").strip().lower())
    base = re.sub(r"_+", "_", base).strip("_")
    if not base:
        base = "stop"
    if not base[0].isalpha():
        base = f"s_{base}"
    return base[:80]


def session_itinerary_list(context: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = context.get("session_itinerary")
    if not isinstance(rows, list):
        return []
    out: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        sid = str(row.get("id") or "").strip().lower()
        label = str(row.get("label") or "").strip()
        if not sid or not label:
            continue
        status = str(row.get("status") or "pending").strip().lower()
        if status not in {"pending", "current", "done"}:
            status = "pending"
        out.append({"id": sid, "label": label, "status": status})
    return out


def _normalize_stop_row(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    label = str(raw.get("label") or raw.get("name") or "").strip()
    if not label:
        return None
    sid = slugify_stop_id(label, raw.get("id") or raw.get("stop_id"))
    return {"id": sid, "label": label[:120], "status": "pending"}


def _ensure_single_current(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    current_seen = False
    for row in rows:
        if row.get("status") == "current":
            if current_seen:
                row["status"] = "pending"
            else:
                current_seen = True
    if not current_seen:
        for row in rows:
            if row.get("status") == "pending":
                row["status"] = "current"
                break
    return rows


def set_session_itinerary(context: Dict[str, Any], stops: List[Dict[str, Any]]) -> None:
    normalized: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for raw in stops[:_MAX_STOPS]:
        row = _normalize_stop_row(raw)
        if not row or row["id"] in seen:
            continue
        seen.add(row["id"])
        normalized.append(row)
    normalized = _ensure_single_current(normalized)
    context["session_itinerary"] = normalized


def clear_session_itinerary(context: Dict[str, Any]) -> None:
    context["session_itinerary"] = []


def complete_itinerary_stop(context: Dict[str, Any], stop_id: str) -> bool:
    sid = str(stop_id or "").strip().lower()
    if not sid:
        return False
    rows = session_itinerary_list(context)
    if not rows:
        return False
    found = False
    for row in rows:
        if row["id"] == sid:
            row["status"] = "done"
            found = True
    if not found:
        return False
    if not any(r["status"] == "current" for r in rows if r["status"] != "done"):
        for row in rows:
            if row["status"] == "pending":
                row["status"] = "current"
                break
    context["session_itinerary"] = rows
    return True


def match_itinerary_stop_for_scene(context: Dict[str, Any], scene_label: str) -> Optional[str]:
    key = loose_location_key(scene_label)
    if not key:
        return None
    for row in session_itinerary_list(context):
        if row.get("status") == "done":
            continue
        label_key = loose_location_key(row.get("label") or "")
        id_key = loose_location_key(str(row.get("id") or "").replace("_", " "))
        if key == label_key or key == id_key:
            return row["id"]
        if label_key and (label_key in key or key in label_key):
            return row["id"]
    return None


def advance_itinerary_on_scene_move(context: Dict[str, Any], scene_label: str) -> Optional[str]:
    stop_id = match_itinerary_stop_for_scene(context, scene_label)
    if not stop_id:
        return None
    complete_itinerary_stop(context, stop_id)
    return stop_id


def validate_itinerary_change(change: Dict[str, Any]) -> Optional[str]:
    action = str(change.get("action") or "").strip().lower()
    if action == "clear":
        return None
    if action == "complete_stop":
        sid = str(change.get("stop_id") or change.get("id") or "").strip().lower()
        if not sid or not _STOP_ID_RE.match(sid):
            return "invalid_stop_id"
        return None
    if action == "set_stops":
        stops = change.get("stops")
        if not isinstance(stops, list) or not stops:
            return "empty_stops"
        if len(stops) > _MAX_STOPS:
            return "too_many_stops"
        seen: set[str] = set()
        for raw in stops:
            row = _normalize_stop_row(raw)
            if not row:
                return "invalid_stop"
            if row["id"] in seen:
                return "duplicate_stop_id"
            seen.add(row["id"])
        return None
    return "unknown_action"


def apply_itinerary_change(context: Dict[str, Any], change: Dict[str, Any]) -> bool:
    err = validate_itinerary_change(change)
    if err:
        change["flag"] = err
        return False
    action = str(change.get("action") or "").strip().lower()
    if action == "clear":
        clear_session_itinerary(context)
        return True
    if action == "complete_stop":
        sid = str(change.get("stop_id") or change.get("id") or "").strip().lower()
        rows = session_itinerary_list(context)
        if not any(r["id"] == sid for r in rows):
            change["flag"] = "stop_not_in_queue"
            return False
        complete_itinerary_stop(context, sid)
        return True
    if action == "set_stops":
        parsed: List[Dict[str, Any]] = []
        for raw in change.get("stops") or []:
            row = _normalize_stop_row(raw)
            if row:
                parsed.append(row)
        if not parsed:
            change["flag"] = "empty_stops"
            return False
        set_session_itinerary(context, parsed)
        return True
    change["flag"] = "unknown_action"
    return False


def itinerary_prompt_block(context: Dict[str, Any]) -> str:
    """Read-only queue for analyst ingest / debug — not injected into narrator prompts."""
    rows = session_itinerary_list(context)
    if not rows:
        return ""
    parts: List[str] = []
    for row in rows:
        st = row["status"]
        if st == "done":
            parts.append(f"Done: {row['label']}")
        elif st == "current":
            parts.append(f"Current/Next: {row['label']}")
        else:
            parts.append(f"Then: {row['label']}")
    body = " | ".join(parts)
    return f"<session_itinerary>\n{body}\n</session_itinerary>\n"


def itinerary_logic_lines(context: Dict[str, Any]) -> str:
    """Deprecated for narrator; travel plans are analyst-owned (set_stops / clear / complete_stop)."""
    return ""


def itinerary_frame_line(context: Dict[str, Any]) -> str:
    block = itinerary_prompt_block(context).strip()
    if not block:
        return ""
    inner = block.replace("<session_itinerary>", "").replace("</session_itinerary>", "").strip()
    return f"Itinerary: {inner}"


def user_input_references_plan(user_input: str) -> bool:
    return bool(_PLAN_CUE_RE.search(str(user_input or "")))


def pending_stop_labels(context: Dict[str, Any]) -> List[str]:
    return [
        str(r.get("label") or "").strip()
        for r in session_itinerary_list(context)
        if r.get("status") in {"pending", "current"} and str(r.get("label") or "").strip()
    ]
