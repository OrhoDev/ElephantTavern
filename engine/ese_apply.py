"""SHIM → ``engine.ese`` / ``engine.ese.apply``.

Kept import path: ``engine.ese_apply`` (tests and patches often target this).
Do not add new behavior here — edit the canonical ``engine.ese`` package.
"""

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
    _hostile_relation_valence,
    _is_combat_milestone,
    _is_hostile_relation,
    _vitals_signals_combat,
)
from engine.ese.persist import persist_applied_ese_ops

__all__ = [
    "apply_ese_ops",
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
