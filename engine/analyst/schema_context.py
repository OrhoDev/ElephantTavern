"""Per-turn dynamic enums for analyst extraction JSON Schema."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from engine.analyst.attributes import (
    ALLOWED_EXACT_KEYS,
    MOOD_TIER_BY_LABEL,
    is_allowed_analyst_attribute,
)
from engine.analyst.schema import build_extraction_schema, extraction_types_for_mode

MAX_ENUM_ITEMS = 120


def _string_prop(enum_vals: Optional[List[str]]) -> Dict[str, Any]:
    cleaned = [str(v).strip() for v in (enum_vals or []) if str(v or "").strip()]
    uniq = list(dict.fromkeys(cleaned))
    if not uniq or len(uniq) > MAX_ENUM_ITEMS:
        return {"type": "string"}
    return {"type": "string", "enum": uniq}


def _attribute_prop(known: List[str]) -> Dict[str, Any]:
    """Known keys and how to name a new one.

    A closed list here would leave no way to write down the first fact on a topic, so
    it would land on some other topic and replace what that one said. Python still
    refuses keys outside the grammar.
    """
    listed = f"Known now: {', '.join(known)}. " if len(known) <= MAX_ENUM_ITEMS else ""
    return {
        "type": "string",
        "description": (
            f"{listed}A new fact about someone is knowledge.<topic>, with a one-word topic that "
            "names it (home, job, allergy, sister). A new object is inventory.<item>, label, "
            "material or alias.<word>. Reuse a known key only when that same fact changed."
        ),
    }


@dataclass
class AnalystSchemaContext:
    db_state: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    scene_roster: List[str] = field(default_factory=list)
    world_roster: List[str] = field(default_factory=list)
    witnesses: List[str] = field(default_factory=list)
    scene_objects: List[str] = field(default_factory=list)
    agenda_keys: List[str] = field(default_factory=list)
    catalog_item_ids: List[str] = field(default_factory=list)
    resource_bar_ids: List[str] = field(default_factory=list)
    mood_labels: List[str] = field(default_factory=list)
    secret_ids: List[str] = field(default_factory=list)
    storyline_ids: List[str] = field(default_factory=list)
    include_lore_invalidate: bool = False

    @classmethod
    def from_pipeline_inputs(
        cls,
        *,
        relevant_db_state_json: str,
        roster: Optional[List[str]] = None,
        world_roster: Optional[List[str]] = None,
        witnesses: Optional[List[str]] = None,
        scene_objects: Optional[List[str]] = None,
        agenda_allowlist: Optional[Set[str]] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> "AnalystSchemaContext":
        db: Dict[str, Dict[str, Any]] = {}
        try:
            import json

            raw = json.loads(relevant_db_state_json or "{}")
            if isinstance(raw, dict):
                for name, attrs in raw.items():
                    if isinstance(attrs, dict):
                        db[str(name)] = attrs
        except (json.JSONDecodeError, TypeError, ValueError):
            db = {}

        catalog_ids: List[str] = []
        bar_ids: List[str] = []
        if isinstance(context, dict):
            sm = context.get("state_manager")
            catalog = getattr(sm, "items_catalog", None) or {}
            if isinstance(catalog, dict):
                for key in catalog.keys():
                    sid = str(key or "").strip()
                    if sid:
                        catalog_ids.append(sid)
            from engine.resource_bars import bars_from_context

            for bar in bars_from_context(context):
                key = str(bar.get("stat_key") or "").strip()
                if key:
                    bar_ids.append(key)

        mood_labels = sorted(MOOD_TIER_BY_LABEL.keys(), key=str.lower)
        # The allowlist pairs each key with the person whose goal it is.
        agenda_keys = sorted(
            {str(k[-1] if isinstance(k, tuple) else k).strip() for k in agenda_allowlist or ()} - {""}
        )

        secret_ids: List[str] = []
        storyline_ids: List[str] = []
        include_lore = False
        if isinstance(context, dict):
            from engine.storylines.telling import open_for_analyst
            from engine.analyst.epistemic_context import (
                nce_lore_catalog,
                overheard_secret_rows,
            )

            secret_ids = [row["token"] for row in overheard_secret_rows(context)]
            storyline_ids = [row["id"] for row in open_for_analyst(context)]
            include_lore = bool(nce_lore_catalog(context))

        return cls(
            db_state=db,
            scene_roster=list(roster or []),
            world_roster=list(world_roster or []),
            witnesses=list(witnesses or []),
            scene_objects=list(scene_objects or []),
            agenda_keys=agenda_keys,
            catalog_item_ids=catalog_ids,
            resource_bar_ids=bar_ids,
            mood_labels=mood_labels,
            secret_ids=secret_ids,
            storyline_ids=storyline_ids,
            include_lore_invalidate=include_lore,
        )

    def enabled_extraction_types(self, mode: str) -> List[str]:
        types = extraction_types_for_mode(mode)
        if not self.secret_ids:
            types = [t for t in types if t != "secret_discover"]
        if not self.include_lore_invalidate:
            types = [t for t in types if t != "lore_invalidate"]
        if not self.agenda_keys:
            types = [t for t in types if t != "complete_agenda"]
        if not self.storyline_ids:
            types = [t for t in types if t != "storyline"]
        return types

    def entity_names_for_attributes(self) -> List[str]:
        names = list(self.scene_roster)
        for n in self.db_state.keys():
            if n not in names:
                names.append(n)
        return list(dict.fromkeys([str(x).strip() for x in names if str(x).strip()]))

    def attribute_keys_enum(self) -> List[str]:
        keys: Set[str] = set(ALLOWED_EXACT_KEYS)
        for attrs in self.db_state.values():
            if not isinstance(attrs, dict):
                continue
            for k in attrs.keys():
                ks = str(k).strip()
                if ks == "inventory.json":  # the authored bag, not an item
                    continue
                if is_allowed_analyst_attribute(ks):
                    keys.add(ks)
                elif ks.lower().startswith("inventory."):
                    keys.add(ks)
        for iid in self.catalog_item_ids:
            keys.add(f"inventory.{iid}")
        for bid in self.resource_bar_ids:
            keys.add(f"resources.{bid}")
        for attrs in self.db_state.values():
            if not isinstance(attrs, dict):
                continue
            for k in attrs.keys():
                if str(k).lower().startswith("inventory.") and str(k) != "inventory.json":
                    keys.add(str(k).strip())
        return sorted(keys, key=str.lower)

    def relation_participant_names(self) -> List[str]:
        parts = list(self.witnesses) + list(self.scene_roster) + list(self.scene_objects)
        return list(dict.fromkeys([str(x).strip() for x in parts if str(x).strip()]))


def build_dynamic_extraction_schema(
    ctx: AnalystSchemaContext,
    mode: str = "combat",
) -> Dict[str, Any]:
    schema = build_extraction_schema(mode, types=ctx.enabled_extraction_types(mode))
    any_of = schema["properties"]["changes"]["items"]["anyOf"]
    entity_enum = ctx.entity_names_for_attributes()
    attr_enum = ctx.attribute_keys_enum()
    rel_names = ctx.relation_participant_names()

    patched: List[Dict[str, Any]] = []
    for arm in any_of:
        block = copy.deepcopy(arm)
        const = block["properties"]["type"]["const"]
        props = block.setdefault("properties", {})
        if const == "attribute":
            props["entity"] = _string_prop(entity_enum)
            props["attribute"] = _attribute_prop(attr_enum)
        elif const == "relation":
            props["subject"] = _string_prop(rel_names)
            props["object"] = _string_prop(rel_names)
        elif const == "complete_agenda":
            props["entity"] = _string_prop(entity_enum)
            if ctx.agenda_keys:
                props["agenda_key"] = _string_prop(ctx.agenda_keys)
        elif const == "storyline":
            props["storyline"] = _string_prop(ctx.storyline_ids)
        elif const == "vitals_delta":
            props["entity"] = _string_prop(entity_enum)
        elif const == "secret_discover":
            props["entity"] = _string_prop(entity_enum)
            if ctx.secret_ids:
                props["secret_id"] = _string_prop(ctx.secret_ids)
        patched.append(block)

    schema["properties"]["changes"]["items"]["anyOf"] = patched
    return schema


def analyst_extraction_schema_for_turn(
    *,
    extraction_mode: str,
    schema_context: Optional[AnalystSchemaContext],
) -> Dict[str, Any]:
    if schema_context is not None:
        return build_dynamic_extraction_schema(schema_context, extraction_mode)
    return build_extraction_schema(extraction_mode)
