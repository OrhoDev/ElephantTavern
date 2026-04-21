import time
import json
import uuid
import os
from typing import Any, Dict, List, Optional, Tuple
from engine.context import create_context
from engine.state_manager import StateManager
from engine.memory_router import run_post_turn_memory
from engine.memory_retrieval import retrieve_memory_context
from engine.memory_store import delete_session_memory

# Ensure we can see everything
DEBUG_LOG = True

def log(msg: str):
    if DEBUG_LOG:
        print(f"[DEBUG] {msg}")

def mock_ask_fn(response_text: str):
    def fn(user_p, sys_p, **kwargs):
        return response_text, 100, 20, "ok"
    return fn

def run_live_test(fact_text: str, query_text: str, noise_turns: int = 10):
    session_id = f"live_bench_{uuid.uuid4().hex[:8]}"
    sm = StateManager(world_name="jjk")
    context = create_context(sm, characters=[sm.get_character("maki")], user_character="maki")
    
    # Enable embeddings if Ollama is likely there
    context["memory_embeddings_enabled"] = True
    
    print("\n" + "="*60)
    print(f"LIVE MEMORY TEST: {fact_text}")
    print("="*60)

    # 1. Extraction Mock
    # In a real game, the LLM generates these triples. 
    # For this test, we create a generic triple from the fact so we aren't hardcoding "glasses".
    extract_json = {
        "episodic": fact_text,
        "semantic": [
            {"subject": (fact_text.split()[1] if len(fact_text.split()) > 1 else "fact"), "predicate": "is", "object": fact_text}
        ],
        "significant": False
    }
    
    log(f"Phase 1: Injecting fact into SQLite store (Session: {session_id})")
    ask = mock_ask_fn(json.dumps(extract_json))
    run_post_turn_memory(
        context, 
        "What's a random habit?", 
        fact_text, 
        ask, 
        session_id=session_id, 
        world_id="jjk", 
        turn_number=1, 
        user_character="maki"
    )

    # 2. Noise Phase
    log(f"Phase 2: Running {noise_turns} noise turns to bury the fact...")
    for i in range(2, noise_turns + 2):
        noise_ask = mock_ask_fn(json.dumps({"episodic": None, "semantic": [], "significant": False}))
        run_post_turn_memory(
            context,
            "Talk about something else.",
            "The training hall is quiet. The birds are chirping. It is a sunny day in Tokyo.",
            noise_ask,
            session_id=session_id,
            world_id="jjk",
            turn_number=i,
            user_character="maki"
        )

    # 3. Retrieval Phase (The RAG moment)
    log(f"Phase 3: Executing RAG retrieval for query: '{query_text}'")
    start = time.time()
    
    # We use the REAL retrieval logic
    mem_block, mech_block, debug = retrieve_memory_context(
        session_id=session_id,
        world_id="jjk",
        user_input=query_text,
        scene="Classroom",
        characters=context["characters"],
        history=[],
        max_tokens_budget=500,
        use_embeddings=True # Attempting vector search
    )
    
    latency = (time.time() - start) * 1000
    
    print("\n--- [RETRIEVAL RESULTS] ---")
    print(f"Latency: {latency:.2f}ms")
    print(f"Debug Mode: {debug.get('mode', 'unknown')}")
    print(f"Episodic Hits: {debug.get('episodic_hits', 0)}")
    print(f"Semantic Hits: {debug.get('semantic_hits', 0)}")
    print("\n[CONTEXT BLOCK INJECTED INTO PROMPT]:")
    print("-" * 40)
    print(mem_block if mem_block.strip() else "(EMPTY - RETRIEVAL FAILED)")
    print("-" * 40)

    # Verification - Check for a specific key word from the end of your fact
    check_word = fact_text.split()[-1].strip(".").lower() 
    success = check_word in mem_block.lower()
    print(f"\n[CHECKING FOR KEYWORD: '{check_word}']")
    print(f"FINAL VERDICT: {'✅ RECALLED' if success else '❌ FORGOTTEN'}")
    
    # Cleanup
    delete_session_memory(session_id)

if __name__ == "__main__":
    run_live_test(
        fact_text="The key to the storage room of the left wing is made of copper.",
        query_text="Are any tools for opening doors made of a specific material?",
        noise_turns=20
    )
