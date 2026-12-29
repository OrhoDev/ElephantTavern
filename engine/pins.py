"""Player pins: lines that always ride in the narrator prompt.

Hard rules block or force a beat. NCE constants are authored lore. A pin is
neither — it is a snapshot of a chat line the player marked.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

PIN_CAP = 8
PIN_TEXT_MAX = 500
PIN_ROLES = frozenset({"user", "narrator"})


def clip_pin_text(text: Any) -> str:
    blob = " ".join(str(text or "").split())
    if len(blob) > PIN_TEXT_MAX:
        blob = blob[: PIN_TEXT_MAX - 1].rstrip()
    return blob


def _coerce_pin(row: Any) -> Optional[Dict[str, Any]]:
    if isinstance(row, str):
        text = clip_pin_text(row)
        if not text:
            return None
        return {"turn": 0, "role": "narrator", "text": text}
    if not isinstance(row, dict):
        return None
    role = str(row.get("role") or "narrator").strip().lower()
    if role not in PIN_ROLES:
        role = "narrator"
    try:
        turn = int(row.get("turn") or 0)
    except (TypeError, ValueError):
        turn = 0
    if turn < 0:
        turn = 0
    text = clip_pin_text(row.get("text"))
    if not text:
        return None
    return {"turn": turn, "role": role, "text": text}


def normalize_pins(raw: Any) -> List[Dict[str, Any]]:
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    for row in raw:
        pin = _coerce_pin(row)
        if pin is not None:
            out.append(pin)
    if len(out) > PIN_CAP:
        out = out[-PIN_CAP:]
    return out


def pin_lines_for_prompt(raw: Any) -> List[str]:
    return [row["text"] for row in normalize_pins(raw) if row.get("text")]


def _same_pin(row: Dict[str, Any], turn: int, role: str) -> bool:
    return int(row.get("turn") or 0) == int(turn) and str(row.get("role") or "") == role


def carry_pins(source: dict, target: dict, *, last_turn: int, other_take: bool = False) -> None:
    """Put the player's pins from ``source`` on a restored context.

    A pin leaves with its turn. With ``other_take``, the reply of ``last_turn`` is a
    different one, so the pins on that reply are the restored take's own.
    """
    def is_reply(row: Dict[str, Any]) -> bool:
        return row["turn"] == last_turn and row["role"] == "narrator" and last_turn > 0

    pins = [p for p in normalize_pins(source.get("important")) if p["turn"] <= last_turn]
    if other_take:
        pins = [p for p in pins if not is_reply(p)]
        pins += [p for p in normalize_pins(target.get("important")) if is_reply(p)]
    target["important"] = pins


def toggle_pin(
    context: dict,
    *,
    turn: int,
    role: str,
    text: str = "",
    pinned: bool = True,
) -> List[Dict[str, Any]]:
    """Insert or remove one turn+role pin. A ninth pin drops the oldest."""
    if not isinstance(context, dict):
        raise ValueError("no session")
    role_key = str(role or "").strip().lower()
    if role_key not in PIN_ROLES:
        raise ValueError("role must be user or narrator")
    try:
        turn_no = int(turn)
    except (TypeError, ValueError) as exc:
        raise ValueError("turn must be an integer") from exc
    if turn_no < 0:
        raise ValueError("turn must be >= 0")
    snapshot = clip_pin_text(text)
    pins = normalize_pins(context.get("important"))
    idx = next((i for i, row in enumerate(pins) if _same_pin(row, turn_no, role_key)), None)
    if pinned:
        if not snapshot:
            raise ValueError("pin text is empty")
        row = {"turn": turn_no, "role": role_key, "text": snapshot}
        if idx is None:
            pins.append(row)
            if len(pins) > PIN_CAP:
                pins = pins[-PIN_CAP:]
        else:
            pins[idx] = row
    elif idx is not None:
        pins.pop(idx)
    context["important"] = pins
    return pins
