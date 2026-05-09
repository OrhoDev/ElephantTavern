import json
from engine.state_manager import StateManager
from engine.context import create_context
from engine.chat import process_turn
from engine.memory_store import ensure_schema, create_entity, set_attribute, get_entity_id_by_name

# 1. Setup DB
ensure_schema()
eid = get_entity_id_by_name("CyrusTest")
if not eid:
    eid = create_entity("CyrusTest", "character")
set_attribute(eid, "vitals.hp", 100, "int")

# 2. Setup turn context
state = StateManager(world_name="standalone")
chars = [{
    "name": "CyrusTest",
    "state": {
        "stats": {"hp": 100, "energy": 50},
        "inventory": [],
        "conditions": []
    }
}]
ctx = create_context(
    state_manager=state,
    characters=chars,
    user_character="CyrusTest",
    scene="A test scene.",
    mode="local"
)

# Mock the engine calls to avoid Ollama timeouts
def mock_ask(p, s, **kwargs):
    return "<analysis>Intent: Attack</analysis><narration>Cyrus attacks.</narration>", 0, 0, "OK"
def mock_validate(r, wr, sc, ts, pc, hard_rules_block=""):
    return "VALID", 0, 0, "OK", ""

# We must ensure process_turn uses our mocks. 
# We'll patch them into the context or the module.
import engine.engine_local
engine.engine_local.ask = mock_ask
engine.engine_local.validate = mock_validate

# 3. Process a command (should sync to DB)
print("Running damage command...")
process_turn('/damage 30 "CyrusTest"', ctx)

# 4. Process a regular turn (should generate prompt with ground truth)
print("Running follow-up narration turn...")
result = process_turn("Cyrus attacks the target.", ctx)

# 5. Assert injection state
injected_state = result.get("diagnostics", {}).get("injected_state", {})
deterministic_str = injected_state.get("deterministic_state", "")

print("--- INJECTED STATE ---")
print(deterministic_str)
print("----------------------")

if "hp=70" in deterministic_str:
    print("SUCCESS: The prompt was injected with the synchronized deterministic state (hp=70)!")
else:
    print("FAILED: The prompt does not reflect the mechanical damage.")
    print("Expected to find 'hp=70', but found:")
    print(deterministic_str)
