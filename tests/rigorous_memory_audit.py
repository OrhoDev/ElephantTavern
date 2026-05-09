import time
import os
import random
import json
import sqlite3
from pathlib import Path
from engine.memory_store import (
    ensure_schema, 
    create_entity, 
    bulk_set_attributes, 
    get_active_attributes_bulk,
    get_entity_id_by_name,
    log_event,
    _connect
)
import engine.memory_store as ms
from engine.memory_retrieval import retrieve_memory_context

def reset_test_db():
    db_path = Path("audit_temp.db")
    if db_path.exists():
        os.remove(db_path)
    ms.DB_PATH = db_path
    ms._schema_ready = False
    ensure_schema()
    return db_path

def test_scalability():
    print("--- 1. SCALABILITY TEST (The Tavern Flood) ---")
    reset_test_db()
    
    # 1. Entity creation
    start = time.time()
    entity_count = 1000
    for i in range(entity_count):
        create_entity(f"NPC_{i}", "character")
    end = time.time()
    print(f"Created {entity_count} entities in {end-start:.2f}s ({((end-start)/entity_count)*1000:.2f}ms/each)")

    # 2. Bulk Attribute Injection
    eids = [i+1 for i in range(entity_count)]
    attribute_count = 10000
    attributes = []
    for i in range(attribute_count):
        eid = random.choice(eids)
        attributes.append({
            "entity_id": eid,
            "key": f"vitals.stat_{i % 50}",
            "value": random.randint(0, 100),
            "value_type": "int",
            "source": "audit"
        })
    
    start = time.time()
    bulk_set_attributes(attributes)
    end = time.time()
    print(f"Injected {attribute_count} attributes in {end-start:.2f}s ({((end-start)/attribute_count)*1000:.2f}ms/each)")

    # 3. Bulk Fetching
    target_eids = random.sample(eids, 100)
    start = time.time()
    res = get_active_attributes_bulk(target_eids)
    end = time.time()
    print(f"Fetched active attributes for 100 random NPCs in {end-start:.2f}s")
    
    total_found = sum(len(v) for v in res.values())
    print(f"Total attributes found: {total_found}")

def test_retrieval_precision():
    print("\n--- 2. RETRIEVAL PRECISION (The Needle in a Haystack) ---")
    reset_test_db()
    
    # Setup noise
    session_id = "precision_test"
    noise_count = 200
    for i in range(noise_count):
        log_event(session_id, i, "action", f"Noise event number {i}. The weather is {random.choice(['sunny', 'rainy', 'cold'])}.")
    
    # The Needle
    needle_turn = 105
    needle_content = "The secret code for the vault is 4-8-15-16-23-42. Keep it safe."
    log_event(session_id, needle_turn, "dialogue", needle_content)
    
    # Add more noise after
    for i in range(noise_count, noise_count + 100):
        log_event(session_id, i, "action", f"Additional noise after the secret was told. Turn {i}.")

    # Retrieval
    print("Querying for: 'What was that vault code?'")
    start = time.time()
    # We call retrieve_memory_context but we also want to see the internal scores
    # Since we can't easily peek inside without modification, we'll just check the block
    block, _, debug = retrieve_memory_context(
        session_id=session_id,
        world_id="test_world",
        user_input="I need the vault code from earlier.",
        scene="The characters are standing in front of a heavy steel vault.",
        characters=[],
        history=[],
        top_k_per_type=5
    )
    end = time.time()
    
    print(f"Retrieved in {end-start:.4f}s")
    print(f"Debug Info: {debug}")
    print(f"Memory Block Content (first 500 chars):\n{block[:500]}...")
    
    found = "4-8-15-16-23-42" in block
    if found:
        print("\nSUCCESS: Needle found in retrieval block!")
    else:
        print("\nFAILURE: Needle NOT found in top results.")

def test_consistency_and_atomicity():
    print("\n--- 3. CONSISTENCY & ATOMICITY ---")
    reset_test_db()
    
    eid = create_entity("TestNPC", "character")
    
    # Test versioning
    print("Testing attribute versioning...")
    for i in range(5):
        bulk_set_attributes([{"entity_id": eid, "key": "vitals.hp", "value": 100 - i, "value_type": "int"}])
    
    attrs = get_active_attributes_bulk([eid])[eid]
    if attrs.get("vitals.hp") == 96:
        print("SUCCESS: Correctly superseded 5 times to value 96.")
    else:
        print(f"FAILURE: Expected 96, got {attrs.get('vitals.hp')}")

    # Test Atomicity
    print("Testing transaction atomicity (simulating crash)...")
    try:
        # We manually inject a fail condition by passing bad data in the middle of a list
        bad_changes = [
            {"entity_id": eid, "key": "vitals.energy", "value": 50, "value_type": "int"},
            {"entity_id": "NOT_AN_ID", "key": "vitals.broken", "value": "fail", "value_type": "text"}
        ]
        bulk_set_attributes(bad_changes)
    except Exception as e:
        print(f"Caught expected crash: {type(e).__name__}")
    
    attrs = get_active_attributes_bulk([eid])[eid]
    if "vitals.energy" in attrs:
        print("FAILURE: Transaction was not atomic! 'energy' was saved despite later failure.")
    else:
        print("SUCCESS: Transaction rolled back. No partial writes found.")

if __name__ == "__main__":
    test_scalability()
    test_retrieval_precision()
    test_consistency_and_atomicity()
