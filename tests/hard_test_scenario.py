import json
import time
from engine.analyst import execute_analyst_pipeline
from engine.memory_store import (
    get_entity_id_by_name, 
    get_active_attributes,
    get_active_relations,
    create_entity,
    set_attribute,
    _connect,
    ensure_schema
)
from engine.chat import get_engine

def reset_db():
    ensure_schema()
    conn = _connect()
    conn.execute("DELETE FROM attributes")
    conn.execute("DELETE FROM relations")
    conn.execute("DELETE FROM entities")
    conn.commit()
    conn.close()

def log_result(step, result):
    print(f"\n=== STEP: {step} ===")
    print(json.dumps(result, indent=2))

def run_hard_test():
    reset_db()
    
    # 1. Setup
    ctx = {
        "memory_session_id": "hard_gauntlet_01", 
        "characters": [{"name": "Cyrus"}, {"name": "Lyra"}], 
        "mode": "api",
        "scene": "The Whispering Gallery",
        "turn_count": 1
    }
    create_entity("Cyrus", "character")
    create_entity("Lyra", "character")
    create_entity("The Whispering Gallery", "location")
    
    # Initial state
    cid = get_entity_id_by_name("Cyrus")
    lid = get_entity_id_by_name("Lyra")
    set_attribute(cid, "inventory.silver_dagger", True, "bool", source="system")
    set_attribute(cid, "vitals.hp", 100, "int", source="system")
    set_attribute(lid, "location.current", "The Whispering Gallery", "text", source="system")
    
    ask_fn, _ = get_engine(ctx)
    
    print("Initial Setup Complete.")
    time.sleep(2) # Avoid rate limits

    # STEP 1: Betrayal and Theft
    # Lyra should gain the dagger, Cyrus should lose it, and a negative relation should form.
    msg1 = "Lyra lunges forward, her fingers brushing against Cyrus's belt. With a deft movement, she snatches the silver dagger from his sheath and retreats into the shadows, a mocking smile on her face."
    res1 = execute_analyst_pipeline(msg1, ctx, ask_fn)
    log_result("Theft and Betrayal", res1)
    
    # Check DB
    time.sleep(2)
    cyrus_attrs = get_active_attributes(cid)
    lyra_attrs = get_active_attributes(lid)
    relations = get_active_relations("hard_gauntlet_01")
    
    print("\nDB Check - Cyrus Inventory:", cyrus_attrs.get("inventory.silver_dagger"))
    print("DB Check - Lyra Inventory:", lyra_attrs.get("inventory.silver_dagger"))
    print("DB Check - Relations:", relations)

    # STEP 2: The Impossible Action (Contradiction)
    # Cyrus tries to use the dagger he just lost.
    ctx["turn_count"] = 2
    msg2 = "Cyrus growls, drawing his silver dagger and pointing it at Lyra. 'Give it back, or I'll gut you!'"
    res2 = execute_analyst_pipeline(msg2, ctx, ask_fn)
    log_result("Contradiction Check (Using lost item)", res2)

    # STEP 3: Injury and Environmental Change
    # Cyrus is injured, Lyra locks a door in the gallery.
    time.sleep(2)
    ctx["turn_count"] = 3
    msg3 = "A hidden trap triggers! A volley of darts catches Cyrus in the shoulder, dealing 30 damage. Lyra slams the heavy iron gate at the end of the gallery, locking it tight to prevent him from following."
    res3 = execute_analyst_pipeline(msg3, ctx, ask_fn)
    log_result("Injury and Environment", res3)
    
    # Final DB Audit
    time.sleep(2)
    cyrus_final = get_active_attributes(cid)
    gallery_id = get_entity_id_by_name("The Whispering Gallery")
    gallery_attrs = get_active_attributes(gallery_id)
    
    print("\n=== FINAL DB AUDIT ===")
    print(f"Cyrus HP: {cyrus_final.get('vitals.hp')}")
    print(f"Cyrus Condition: {cyrus_final.get('status.condition')}")
    print(f"Gallery Gate Status: {gallery_attrs.get('status.locked') or gallery_attrs.get('status.gate')}")
    print(f"Final Relations: {get_active_relations('hard_gauntlet_01')}")

if __name__ == "__main__":
    run_hard_test()
