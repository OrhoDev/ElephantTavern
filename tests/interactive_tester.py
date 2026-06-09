import json
import os
import sys
from pathlib import Path

# Add project root to path
sys.path.append(str(Path(__file__).resolve().parent.parent))

from engine.analyst import execute_analyst_pipeline
from engine.memory_store import (
    ensure_schema,
    create_entity,
    set_attribute,
    get_active_attributes,
    get_entity_id_by_name,
    _connect
)
from engine.chat import get_engine
import engine.memory_store as ms

def setup_fresh_test_db():
    # Use a local test.db for interactive testing so it persists during the session
    db_path = Path("interactive_test.db")
    ms.DB_PATH = db_path
    ms._schema_ready = False
    ensure_schema()
    return db_path

def print_db_state():
    conn = _connect()
    entities = conn.execute("SELECT id, name, type FROM entities").fetchall()
    print("\n--- CURRENT DATABASE STATE ---")
    if not entities:
        print("Empty.")
        return
        
    for e in entities:
        print(f"Entity: {e['name']} ({e['type']})")
        attrs = get_active_attributes(e['id'])
        for k, v in attrs.items():
            print(f"  - {k}: {v}")
    print("-------------------------------\n")

def print_help():
    print("\n--- ANALYST TESTER HELP ---")
    print("1. add [name] [type]        - Create an entity. Types: character, item, location, faction.")
    print("                              Example: 'add Hiroto character'")
    print("2. set [name] [key] [val]   - Set an initial fact. Keys should be 'category.attribute'.")
    print("                              Example: 'set Hiroto vitals.hp 85'")
    print("                              Example: 'set Hiroto status.poisoned True'")
    print("3. msg [text]               - Send a message to the AI and see what it extracts.")
    print("                              Example: 'msg Hiroto finds a rusty dagger and 5 gold.'")
    print("4. state                    - Print all entities and their current attributes.")
    print("5. help                     - Show this menu.")
    print("6. exit                     - Quit the tester.")
    print("---------------------------\n")

def main():
    print("=== ElephantTavern Analyst Interactive Tester ===")
    setup_fresh_test_db()
    
    ctx = {
        "memory_session_id": "interactive_test",
        "characters": [],
        "mode": "api",
        "turn_count": 0
    }
    
    ask_fn, _ = get_engine(ctx)
    print_help()
    
    while True:
        try:
            cmd = input("tester > ").strip()
        except KeyboardInterrupt:
            print("\nExiting...")
            break
            
        if not cmd:
            continue
            
        if cmd == "exit":
            break
        elif cmd == "help":
            print_help()
        elif cmd == "state":
            print_db_state()
        elif cmd == "clear":
            db_path = Path("interactive_test.db")
            if db_path.exists():
                os.remove(db_path)
                ms._schema_ready = False
                ensure_schema()
                print("Database cleared. Fresh state ready.")
            else:
                print("Database already empty.")
        elif cmd == "raw":
            db_path = Path("interactive_test.db").absolute()
            print(f"\nGround Truth DB: {db_path}")
            print("You can open this file in any SQLite viewer (e.g., DB Browser for SQLite) to verify the data yourself.")
        elif cmd.startswith("add "):
            parts = cmd.split(" ", 2)
            if len(parts) < 3:
                print("Usage: add [name] [type]")
                continue
            name, etype = parts[1], parts[2]
            eid = create_entity(name, etype)
            ctx["characters"].append({"name": name})
            print(f"Created {name} (ID: {eid})")
        elif cmd.startswith("set "):
            parts = cmd.split(" ", 3)
            if len(parts) < 4:
                print("Usage: set [name] [attr] [val]")
                continue
            name, attr, val = parts[1], parts[2], parts[3]
            eid = get_entity_id_by_name(name)
            if not eid:
                print(f"Entity {name} not found.")
                continue
            
            # Try to infer type
            v_type = "text"
            if val.lower() in ["true", "false"]:
                v_type = "bool"
                val = val.lower() == "true"
            elif val.isdigit():
                v_type = "int"
                val = int(val)
            
            set_attribute(eid, attr, val, v_type, source="manual")
            print(f"Set {name}.{attr} = {val}")
        elif cmd.startswith("msg "):
            msg = cmd[4:]
            print(f"Analyzing: \"{msg}\"...")
            
            res = execute_analyst_pipeline(msg, ctx, ask_fn)
            
            print("\n--- ANALYST RESULTS ---")
            print(f"Status: {res.get('status')}")
            if "classification" in res:
                c = res["classification"]
                print(f"Classification: Relevant={c.get('state_relevant')}, Conf={c.get('confidence')}")
            
            if "extractions" in res:
                for ext in res["extractions"]:
                    print(f"Extraction: {ext['entity']}.{ext['attribute']} -> {ext['new_value']}")
                    print(f"  Confidence: {ext.get('confidence')}")
                    print(f"  Validation: {ext.get('validation_status')} | Committed: {ext.get('committed')} | Flag: {ext.get('flag')}")
            
            ctx["turn_count"] += 1
            print_db_state()
        else:
            print("Unknown command.")

if __name__ == "__main__":
    main()
