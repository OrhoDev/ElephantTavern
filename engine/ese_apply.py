"""Compatibility shim — patches and imports target ``engine.ese_apply``."""

from engine.memory_store import (
    bulk_set_attributes,
    bulk_set_relations,
    create_entity,
    get_entity_id_by_name,
    log_event,
    memory_transaction,
    world_id_from_context,
)
from engine.ese.apply import apply_ese_ops
from engine.ese.combat import (
    _derive_combat_active,
    _is_combat_milestone,
    _is_hostile_relation,
    _vitals_signals_combat,
)
from engine.ese.ghost import apply_ghost_commands_after_analyst
from engine.ese.persist import persist_applied_ese_ops

__all__ = [
    "apply_ese_ops",
    "apply_ghost_commands_after_analyst",
    "persist_applied_ese_ops",
    "_derive_combat_active",
    "_is_combat_milestone",
    "_is_hostile_relation",
    "_vitals_signals_combat",
    "bulk_set_attributes",
    "bulk_set_relations",
    "create_entity",
    "get_entity_id_by_name",
    "log_event",
    "memory_transaction",
    "world_id_from_context",
]
