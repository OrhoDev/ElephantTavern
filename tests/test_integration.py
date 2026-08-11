import pytest
import json
from engine.analyst import execute_analyst_pipeline
from engine.memory_store import (
    get_entity_id_by_name, 
    get_active_attributes,
    create_entity,
    set_attribute
)
from engine.context import build_prompt

from engine.chat import get_engine

class TestArchitectPipeline:
    def test_architect_simple_seed(self):
        # We don't have a seed-string Architect implemented yet.
        # It currently uses bootstrap_world_to_db from JSON files.
        # We will flag this in the Refactor Notes.
        pass

class TestAnalystPipeline:
    def test_explicit_inventory_gain(self):
        ctx = {"memory_session_id": "1", "characters": [{"name": "Player"}], "mode": "api"}
        create_entity("Player", "character")
        
        ask_fn, _ = get_engine(ctx)
        execute_analyst_pipeline("Player picks up a heavy iron key from the stone floor.", ctx, ask_fn)
        
        eid = get_entity_id_by_name("Player")
        attrs = get_active_attributes(eid)
        # We check for a key-related attribute. Since it's live AI, we use a flexible check.
        assert any("key" in k.lower() for k in attrs.keys())

    def test_numeric_change(self):
        ctx = {"memory_session_id": "1", "characters": [{"name": "Player"}], "mode": "api"}
        eid = create_entity("Player", "character")
        set_attribute(eid, "vitals.hp", 100, "int", "system")
        
        ask_fn, _ = get_engine(ctx)
        execute_analyst_pipeline("Player takes 20 points of damage from the fall.", ctx, ask_fn)
        
        attrs = get_active_attributes(eid)
        # Should be updated to 80
        assert attrs.get("vitals.hp") == 80

    def test_nothing_state_relevant(self):
        ctx = {"memory_session_id": "1", "characters": [{"name": "Player"}], "mode": "api"}
        create_entity("Player", "character")
        
        ask_fn, _ = get_engine(ctx)
        res = execute_analyst_pipeline("The clouds drift lazily across the summer sky. It's a beautiful day.", ctx, ask_fn)
        assert res["status"] == "skipped"

    def test_contradiction(self):
        ctx = {"memory_session_id": "1", "characters": [{"name": "Player"}], "mode": "api"}
        eid = create_entity("Player", "character")
        set_attribute(eid, "inventory.gold", 15, "int", "system")
        
        ask_fn, _ = get_engine(ctx)
        # "I have 1000 gold" contradicts "inventory.gold=15"
        res = execute_analyst_pipeline("Player reaches into his pouch and pulls out 1000 gold pieces to pay the merchant.", ctx, ask_fn)
        
        attrs = get_active_attributes(eid)
        # Gold should still be 15
        assert attrs.get("inventory.gold") == 15
        # It should be flagged as contradiction
        has_contradiction = any(e.get("flag") == "contradiction" for e in res.get("extractions", []))
        assert has_contradiction

class MockSM:
    def __init__(self):
        self.world_name = "TestWorld"
        self.world_rules = {"rule": "Rule 1"}
        self.config = {}
        self.techniques = {}
        self.characters = {}
    def retrieve_knowledge(self, *args, **kwargs): return []
    def get_retrieval_debug(self): return {}
    def select_dialogue_exchanges(self, *args, **kwargs): return []
    def get_dialogue_bank_debug(self): return {}

class TestInjectionLayer:
    def test_injection_formatting(self):
        ctx = {
            "state_manager": MockSM(),
            "characters": [{"name": "Mira", "state": {"stats": {"hp": 100, "energy": 100}}}],
            "history": [],
            "scene": "Forest",
            "important": [],
            "user_character": "Player",
            "max_his_size": 5
        }
        eid = create_entity("Mira", "character")
        set_attribute(eid, "vitals.health", 100, "int", "system")
        
        prompt = build_prompt(ctx, "Hello", npc_decisions="")
        
        assert "[1] STATIC WORLD STATE" in prompt
        assert "[2] DYNAMIC ENTITY STATE" in prompt
        # Attributes render grouped by prefix.
        assert "Mira: [vitals] health=100" in prompt
        assert "[3] ACTIVE RELATIONS" in prompt

# ## Refactor Notes
# 1. The Architect pipeline (LLM-based seed extraction) does not exist. Currently, world setup relies on `bootstrap_world_to_db` from static JSON files. We need a new module to handle string seeds -> DB creation.
# 2. Snapshot system (`take_snapshot`, `restore_snapshot`) is missing from `memory_store.py`.
# 3. Agenda system exists in DB schema but has no tick evaluation loop or API.
