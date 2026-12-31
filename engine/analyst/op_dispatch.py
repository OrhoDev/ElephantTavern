"""Shared op-type names and handler registry for Analyst validate and ESE apply.

Structure only. Python gates (confidence floors, firewall, witness filters,
sandbox flags, catalog checks) live inside the per-type handlers; this module
only names the types and looks handlers up. The model never picks a handler
or bypasses a gate.

Adding a type is one constant here plus two registered handlers:

* validate: ``engine/analyst/validate_ops.py`` (``VALIDATE_REGISTRY``)
* apply: ``engine/ese/apply.py`` (``APPLY_REGISTRY``)

Normalization of model output into these type strings stays in
``engine/analyst/types.py`` (``_TYPE_ALIASES``).
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Generic, Iterable, Optional, TypeVar

OP_ATTRIBUTE = "attribute"
OP_RELATION = "relation"
OP_MILESTONE = "milestone"
OP_ITINERARY = "itinerary"
OP_COMPLETE_AGENDA = "complete_agenda"
OP_SECRET_DISCOVER = "secret_discover"
OP_SECRET_INVENT = "secret_invent"
OP_LORE_INVALIDATE = "lore_invalidate"
OP_VITALS_DELTA = "vitals_delta"
OP_COMBAT_STATE = "combat_state"
OP_SPAWN_ENTITY = "spawn_entity"
OP_DESPAWN_ENTITY = "despawn_entity"
OP_TIME_SKIP = "time_skip"
OP_STORYLINE = "storyline"

# An extraction with no ``type`` is an attribute change.
DEFAULT_OP_TYPE = OP_ATTRIBUTE

KNOWN_OP_TYPES: frozenset[str] = frozenset(
    {
        OP_ATTRIBUTE,
        OP_RELATION,
        OP_MILESTONE,
        OP_ITINERARY,
        OP_COMPLETE_AGENDA,
        OP_SECRET_DISCOVER,
        OP_SECRET_INVENT,
        OP_LORE_INVALIDATE,
        OP_VITALS_DELTA,
        OP_COMBAT_STATE,
        OP_SPAWN_ENTITY,
        OP_DESPAWN_ENTITY,
        OP_TIME_SKIP,
        OP_STORYLINE,
    }
)

# Types that never enter the bulk LLM validator (Python-owned or non-factual).
NON_LLM_VALIDATED_OP_TYPES: frozenset[str] = frozenset(
    {
        OP_MILESTONE,
        OP_COMPLETE_AGENDA,
        OP_SECRET_DISCOVER,
        OP_SECRET_INVENT,
        OP_LORE_INVALIDATE,
        OP_COMBAT_STATE,
        OP_SPAWN_ENTITY,
        OP_DESPAWN_ENTITY,
        OP_STORYLINE,
    }
)

H = TypeVar("H", bound=Callable[..., Any])


class OpRegistry(Generic[H]):
    """Map an op-type string to one handler. Unknown types have no handler."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._handlers: Dict[str, H] = {}

    def register(self, op_type: str) -> Callable[[H], H]:
        if op_type not in KNOWN_OP_TYPES:
            raise ValueError(f"{self.name}: unknown op type {op_type!r}")

        def _wrap(fn: H) -> H:
            if op_type in self._handlers:
                raise ValueError(f"{self.name}: duplicate handler for {op_type!r}")
            self._handlers[op_type] = fn
            return fn

        return _wrap

    def get(self, op_type: Any) -> Optional[H]:
        # Exact match: callers normalize (apply strips) or pass the raw
        # extraction type (validate), same as the old ``==`` chains.
        if not isinstance(op_type, str):
            return None
        return self._handlers.get(op_type)

    def types(self) -> frozenset[str]:
        return frozenset(self._handlers)

    def missing(self, expected: Iterable[str] = KNOWN_OP_TYPES) -> frozenset[str]:
        return frozenset(expected) - self.types()
