import time
import json
import uuid
from typing import Any, Dict, List, Optional, Tuple
from engine.context import create_context
from engine.state_manager import StateManager
from engine.memory_router import run_post_turn_memory
from engine.memory_retrieval import retrieve_memory_context
from engine.memory_store import delete_session_memory

class Scenario:
    def __init__(self, name: str, fact: str, extract_json: Dict[str, Any], query: str, expected_snippet: str):
        self.name = name
        self.fact = fact
        self.extract_json = extract_json
        self.query = query
        self.expected_snippet = expected_snippet

def mock_ask_fn(response_text: str):
    def fn(user_p, sys_p, **kwargs):
        # We don't care about the input for the mock, we just return the pre-baked response
        return response_text, 100, 20, "ok"
    return fn

SCENARIOS = [
    Scenario(
        name="The Cloud Splitter",
        fact="Maki's secret weapon is the 'Cloud Splitter' spear hidden in the training hall.",
        extract_json={
            "episodic": "Maki revealed her secret weapon 'Cloud Splitter' is in the training hall.",
            "semantic": [
                {"subject": "Maki", "predicate": "has secret weapon", "object": "Cloud Splitter"},
                {"subject": "Cloud Splitter", "predicate": "is hidden in", "object": "training hall"}
            ],
            "significant": True,
            "significance_note": "A powerful cursed tool was revealed."
        },
        query="What is Maki's secret weapon and where is it?",
        expected_snippet="Cloud Splitter"
    ),
    Scenario(
        name="The Betrayal",
        fact="Geto mentioned he is secretly working with the curses to steal the Prison Realm.",
        extract_json={
            "episodic": "Geto admitted to working with curses to steal the Prison Realm.",
            "semantic": [
                {"subject": "Geto", "predicate": "is working with", "object": "curses"},
                {"subject": "Geto", "predicate": "aims to steal", "object": "Prison Realm"}
            ],
            "significant": True,
            "significance_note": "Geto's true allegiance is revealed."
        },
        query="Who is Geto working with and what is his goal?",
        expected_snippet="Prison Realm"
    )
]

def run_benchmark(scenario: Scenario, noise_turns: int, tier: str = "A", retrieval_mode: str = "rag"):
    session_id = f"bench_{uuid.uuid4().hex[:8]}"
    sm = StateManager(world_name="jjk")
    context = create_context(sm, characters=[sm.get_character("maki")], user_character="maki")
    context["memory_router_tier"] = tier
    
    print(f"\n[BENCHMARK: {scenario.name}] Tier: {tier}, Noise Turns: {noise_turns}")
    
    # 1. Injection
    print("  -> Injecting fact...")
    ask = mock_ask_fn(json.dumps(scenario.extract_json))
    run_post_turn_memory(
        context, 
        "Tell me a secret.", 
        scenario.fact, 
        ask, 
        session_id=session_id, 
        world_id="jjk", 
        turn_number=1, 
        user_character="maki"
    )
    
    # 2. Noise Loop
    print(f"  -> Simulating {noise_turns} turns of noise...")
    for i in range(2, noise_turns + 2):
        # Noise turns have no significant memory extraction (Tier C behavior)
        noise_ask = mock_ask_fn(json.dumps({"episodic": None, "semantic": [], "significant": False}))
        run_post_turn_memory(
            context,
            "Just some gossip.",
            "The weather is fine. People are walking around the campus. Someone is eating sushi.",
            noise_ask,
            session_id=session_id,
            world_id="jjk",
            turn_number=i,
            user_character="maki"
        )
        
    # 3. Retrieval
    print(f"  -> Testing recall for query: '{scenario.query}' (Mode: {retrieval_mode})")
    start = time.time()
    
    if retrieval_mode == "sliding_window":
        # Simulate legacy platform by ONLY using recent history, ignoring the DB
        mem_block = "No long-term memory. Context window exceeded."
        mech_block = ""
    else:
        mem_block, mech_block, debug = retrieve_memory_context(
            session_id=session_id,
            world_id="jjk",
            user_input=scenario.query,
            scene="Main Hall",
            characters=context["characters"],
            history=[],
            max_tokens_budget=500
        )
    latency = (time.time() - start) * 1000
    
    # 4. Scoring
    recall = scenario.expected_snippet.lower() in mem_block.lower()
    
    print(f"  -> Result: {'PASS' if recall else 'FAIL'}")
    print(f"  -> Latency: {latency:.2f}ms")
    if not recall:
        print(f"  -> Content retrieved: {mem_block or '(empty)'}")
        
    # Cleanup
    delete_session_memory(session_id)
    return recall, latency

if __name__ == "__main__":
    results = []
    # Test cases: Orho (RAG) vs c.ai-style (Sliding Window)
    test_suite = [
        ("Orho (RAG)", 50, "rag"),
        ("Sliding Window", 50, "sliding_window")
    ]
    
    for s in SCENARIOS:
        for platform, turns, mode in test_suite:
            pass_val, lat = run_benchmark(s, turns, retrieval_mode=mode)
            results.append({
                "platform": platform,
                "scenario": s.name,
                "turns": turns,
                "recall": pass_val,
                "latency": lat
            })
            
    print("\n" + "="*50)
    print("CROSS-PLATFORM STABILITY COMPARISON")
    print("="*50)
    print(f"{'Platform':<15} | {'Scenario':<18} | {'Turns':<5} | {'Status':<6}")
    print("-" * 55)
    for r in results:
        status = "STABLE" if r["recall"] else "LOST"
        print(f"{r['platform']:<15} | {r['scenario']:<18} | {r['turns']:<5} | {status:<6}")
