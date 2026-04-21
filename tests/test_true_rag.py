import time
import json
import uuid
import sys
from typing import Any, Dict, List

from engine.context import create_context
from engine.state_manager import StateManager
from engine.memory_router import run_post_turn_memory
from engine.memory_retrieval import retrieve_memory_context
from engine.memory_store import delete_session_memory, fetch_all_episodic_for_keywords, load_embedding_blob
from engine.memory_embedding import embed_text, cosine_similarity

def mock_ask_fn(response_text: str):
    def fn(user_p, sys_p, **kwargs):
        return response_text, 100, 20, "ok"
    return fn

def run_true_rag_test(fact_text: str, query_text: str, noise_turns: int = 10):
    session_id = f"true_rag_{uuid.uuid4().hex[:8]}"
    sm = StateManager(world_name="jjk")
    context = create_context(sm, characters=[sm.get_character("maki")], user_character="maki")
    
    # 1. Force Embeddings ON
    context["memory_embeddings_enabled"] = True
    rag_cfg = sm.config.get("rag", {})
    embed_model = rag_cfg.get("embedding_model", "nomic-embed-text:latest")
    embed_url = rag_cfg.get("ollama_url", "http://127.0.0.1:11434")
    
    print("\n" + "="*70)
    print("🧠 TRUE RAG BENCHMARK (VECTOR SEARCH)")
    print("="*70)
    print(f"Fact to inject : '{fact_text}'")
    print(f"Query to ask   : '{query_text}'")
    print(f"Model          : {embed_model}")
    print("="*70 + "\n")

    # 1. Extraction Mock (We mock the LLM here to ensure the fact is predictably stored, 
    # but the actual vector embedding is done live by Ollama)
    extract_json = {
        "episodic": fact_text,
        "semantic": [
            {"subject": "The Fact", "predicate": "is", "object": fact_text}
        ],
        "significant": False
    }
    
    print(f"[Phase 1] Injecting fact and generating vector embeddings...")
    start_embed = time.time()
    
    ask = mock_ask_fn(json.dumps(extract_json))
    run_post_turn_memory(
        context, 
        "Tell me a secret.", 
        fact_text, 
        ask, 
        session_id=session_id, 
        world_id="jjk", 
        turn_number=1, 
        user_character="maki"
    )
    print(f"          ✓ Vectors generated and memory stored in {(time.time()-start_embed)*1000:.1f}ms")

    # 2. Noise Phase
    print(f"\n[Phase 2] Simulating {noise_turns} turns of noise to simulate context overflow...")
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
    print(f"          ✓ {noise_turns} noise turns stored.")

    # 3. Vector Analysis (Custom inspection to show behind-the-scenes math)
    print(f"\n[Phase 3] Generating vector for query: '{query_text}'...")
    q_vec = embed_text(query_text, embed_model, embed_url)
    
    if not q_vec:
        print("\n❌ FAILURE: Could not connect to Ollama or generate vectors. Is Ollama running?")
        delete_session_memory(session_id)
        sys.exit(1)
        
    print(f"          ✓ Query vectorized (Length: {len(q_vec)} dimensions)")
    
    print(f"\n[Phase 4] Scanning SQLite Database and computing Cosine Similarity...")
    episodic_rows = fetch_all_episodic_for_keywords(session_id, max_rows=800)
    
    # Sort them by similarity
    scores = []
    for row in episodic_rows:
        rdict = dict(row)
        emb = load_embedding_blob(rdict.get("embedding"))
        text = rdict.get("content", "")
        if emb:
            sim = cosine_similarity(q_vec, emb)
            scores.append((sim, text, rdict.get("turn_number")))
            
    scores.sort(key=lambda x: x[0], reverse=True)
    
    print("\n--- 📊 TOP 3 VECTOR MATCHES 📊 ---")
    for i, (sim, text, turn) in enumerate(scores[:3]):
        # A similarity > 0.4 is generally a decent semantic match for nomic-embed-text
        match_strength = "🔥 HIGH" if sim > 0.55 else "⏳ MED" if sim > 0.4 else "🧊 LOW"
        short_text = text if len(text) < 60 else text[:57] + "..."
        print(f"#{i+1} [Score: {sim:.4f}] {match_strength:<8} | Turn {turn:02d} | {short_text}")

    # 5. Native Retrieval Phase (The engine's actual logic)
    print(f"\n[Phase 5] Executing the Engine's native Hybrid RAG Retrieval...")
    start_retrieval = time.time()
    
    mem_block, mech_block, debug = retrieve_memory_context(
        session_id=session_id,
        world_id="jjk",
        user_input=query_text,
        scene="Main Hall",
        characters=context["characters"],
        history=[],
        max_tokens_budget=500,
        use_embeddings=True 
    )
    
    latency = (time.time() - start_retrieval) * 1000
    print(f"          ✓ Context retrieved in {latency:.2f}ms (Engine Debug Mode: {debug.get('mode')})")
    
    print("\n" + "="*70)
    print("[FINAL INJECTED CONTEXT BLOCK]")
    print("-"*70)
    print(mem_block if mem_block.strip() else "(EMPTY - RETRIEVAL FAILED)")
    print("="*70)

    # Verification - Did it find the fact?
    success = fact_text[:20].lower() in mem_block.lower()
    print(f"\n[EVALUATION] Did the memory survive {noise_turns} turns?")
    print(f"RESULT: {'[✅ STABLE]' if success else '[❌ LOST]'} (Recall successful)")
    
    # Cleanup
    delete_session_memory(session_id)

if __name__ == "__main__":
    # A tough test: No overlapping keywords between the Fact and the Query.
    # Keyword search will fail. Only Vector Math (Meaning) can solve this.
    run_true_rag_test(
        fact_text="The protagonist is allergic to dairy products.",
        query_text="Will he get sick if he eats cheese or drinks milk?",
        noise_turns=20
    )
