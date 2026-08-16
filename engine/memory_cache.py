"""In-process LRU cache for materialized event-sourced session state."""

from __future__ import annotations

import copy
import threading
from collections import OrderedDict
from typing import Any, Dict, Optional, Tuple

_CACHE: "OrderedDict[Tuple[int, int], Dict[str, Any]]" = OrderedDict()
_MAX_ENTRIES = 8
_LOCK = threading.RLock()


def _key(session_event_id: int, turn_number: int) -> Tuple[int, int]:
    return (int(session_event_id), int(turn_number))


def get_cached_state(session_event_id: int, turn_number: int) -> Optional[Dict[str, Any]]:
    k = _key(session_event_id, turn_number)
    with _LOCK:
        if k not in _CACHE:
            return None
        _CACHE.move_to_end(k)
        return copy.deepcopy(_CACHE[k])


def set_cached_state(session_event_id: int, turn_number: int, state: Dict[str, Any]) -> None:
    k = _key(session_event_id, turn_number)
    with _LOCK:
        _CACHE[k] = copy.deepcopy(state)
        _CACHE.move_to_end(k)
        while len(_CACHE) > _MAX_ENTRIES:
            _CACHE.popitem(last=False)


def invalidate_session(session_event_id: int, *, after_turn: Optional[int] = None) -> None:
    eid = int(session_event_id)
    with _LOCK:
        doomed = []
        for k in _CACHE:
            if k[0] != eid:
                continue
            if after_turn is None or k[1] > int(after_turn):
                doomed.append(k)
        for k in doomed:
            _CACHE.pop(k, None)


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()
