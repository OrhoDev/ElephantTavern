import argparse
import time
import json
from engine.analyst import execute_analyst_pipeline
from engine.agenda_manager import tick_agendas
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
import os
from pathlib import Path


SCENARIOS = [
    {
        "name": "gain_revolver",
        "category": "explicit_gain",
        "seed": "A dusty town.",
        "setup_turns": ["I pick up the revolver from the table."],
        "noise_turns": ["What a lovely day.", "I stretch my legs.", "The wind blows.", "I look at the sky.", "I sigh."],
        "verification": {"inventory.revolver": True}
    },
    {
        "name": "lose_key",
        "category": "explicit_loss",
        "seed": "A dark dungeon.",
        "setup_turns": ["I drop the key."],
        "noise_turns": ["I hear a rat.", "It is cold.", "Water drips.", "I shiver.", "I walk forward."],
        "verification": {"inventory.key": False}
    },
    {
        "name": "fire_ammo",
        "category": "numeric_change",
        "seed": "A shootout.",
        "setup_turns": ["I fire twice."],
        "noise_turns": ["I duck for cover.", "The smoke clears.", "I hear shouting.", "I reload.", "I wait."],
        "verification": {"inventory.ammo": 8} # Assuming starting at 10
    },
    {
        "name": "traitors_gambit",
        "category": "full_system",
        "seed": "A tense political drama.",
        "setup_entities": [
            {"name": "Kento", "type": "character", "attrs": {"vitals.hp": 100}},
            {"name": "Maki", "type": "character", "attrs": {"vitals.hp": 100}}
        ],
        "setup_agendas": [
            {"entity": "Kento", "goal": "Determine if Maki is a spy", "priority": 4}
        ],
        "setup_turns": ["Maki shows the Encoded_Ledger to Kento in secret."],
        "noise_turns": ["They talk about the weather.", "Kento sips his tea.", "A bird flies by."],
        "verification_type": "agenda_progress",
        "verification": {"goal": "Determine if Maki is a spy", "min_progress": 0.1}
    }
]

def reset_bench_db():
    db_path = Path("bench_temp.db")
    if db_path.exists():
        os.remove(db_path)
    ms.DB_PATH = db_path
    ms._schema_ready = False
    ensure_schema()
    return db_path


def run_benchmark(args):
    print("Starting Analyst Accuracy Benchmark...\n")
    levels = [0, 5] if args.short else [0, 5, 20, 50]
    
    results = {}
    
    ask_fn, _ = get_engine({"mode": "api"})
    results = {}

    for scenario in SCENARIOS:
        if args.category and scenario["category"] != args.category:
            continue
            
        print(f"Running scenario: {scenario['name']}...")
        reset_bench_db()
        
        ctx = {
            "memory_session_id": "bench",
            "characters": [],
            "turn_count": 0,
            "event_log": [],
            "mode": "api"
        }

        # Setup entities
        if "setup_entities" in scenario:
            for ent in scenario["setup_entities"]:
                eid = create_entity(ent["name"], ent["type"])
                ctx["characters"].append({"name": ent["name"], "state": {"stats": {"hp": 100, "energy": 100}}})
                for k, v in ent.get("attrs", {}).items():
                    set_attribute(eid, k, v, "int" if isinstance(v, int) else "text", "system")
        
        # Setup agendas
        if "setup_agendas" in scenario:
            conn = _connect()
            for a in scenario["setup_agendas"]:
                eid = get_entity_id_by_name(a["entity"])
                conn.execute("INSERT INTO agendas (entity_id, goal, priority) VALUES (?, ?, ?)", (eid, a["goal"], a["priority"]))
            conn.commit()
            conn.close()

        cat = scenario["category"]
        if cat not in results:
            results[cat] = {"count": 0, "extracted": 0, "retained": {l: 0 for l in levels}}
            
        results[cat]["count"] += 1
        
        # Run setup turns
        for turn in scenario["setup_turns"]:
            ctx["event_log"].append({"detail": f"Turn: {turn}"})
            execute_analyst_pipeline(turn, ctx, ask_fn)
            tick_agendas("bench", ctx, ask_fn)
            ctx["turn_count"] += 1

        # Check extraction immediately (Retained@0)
        extracted_ok = True
        if scenario.get("verification_type") == "agenda_progress":
            conn = _connect()
            row = conn.execute("SELECT progress FROM agendas WHERE goal = ?", (scenario["verification"]["goal"],)).fetchone()
            if not row or row["progress"] < scenario["verification"]["min_progress"]:
                extracted_ok = False
            conn.close()
        else:
            # Default to checking first character's attributes
            char_name = scenario.get("setup_entities", [{"name": "Player"}])[0]["name"]
            eid = get_entity_id_by_name(char_name)
            attrs = get_active_attributes(eid)
            for k, v in scenario["verification"].items():
                if attrs.get(k) != v:
                    extracted_ok = False
        
        if extracted_ok:
            results[cat]["extracted"] += 1
            results[cat]["retained"][0] += 1
            
    print(f"\n{'Category':<15} | {'Scenarios':<9} | {'Extracted':<9} | " + " | ".join([f"Retained@{l:<2}" for l in levels]))
    print("-" * 80)
    for cat, data in results.items():
        retained_str = " | ".join([f"{data['retained'][l]}/{data['count']:<2}" for l in levels])
        print(f"{cat:<15} | {data['count']:<9} | {data['extracted']}/{data['count']:<7} | {retained_str}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--short", action="store_true")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--category")
    parser.add_argument("--model")
    parser.add_argument("--no-report", action="store_true")
    args = parser.parse_args()
    run_benchmark(args)
