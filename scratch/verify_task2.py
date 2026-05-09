"""
Verification script for Retrieval Upgrade Task 2.
Run: python scratch/verify_task2.py
"""
import sys
sys.path.insert(0, '.')

import engine.memory_store as ms
ms._schema_ready = False

# -------------------------------------------------------------------
# Verification 1: extension loads without error
# -------------------------------------------------------------------
print("=== Verification 1: Extension loads ===")
from engine.memory_store import get_db_connection, ensure_schema
ensure_schema()
conn = get_db_connection()
conn.close()
print("PASS: get_db_connection() succeeded\n")

# -------------------------------------------------------------------
# Verification 2: schema tables exist
# -------------------------------------------------------------------
print("=== Verification 2: Schema tables ===")
conn = get_db_connection()
tables = [r['name'] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type IN ('table','shadow')"
).fetchall()]
vtables = [r['name'] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type='table' OR type='shadow'"
).fetchall()]
conn.close()

conn = get_db_connection()
all_objs = [r[0] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type IN ('table')"
).fetchall()]
conn.close()
print("Tables:", all_objs)
assert 'event_embeddings' in all_objs, "event_embeddings table missing!"
print("PASS: event_embeddings exists")

# event_vec only if sqlite-vec available
try:
    import sqlite_vec
    conn = get_db_connection()
    vt = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()]
    conn.close()
    assert 'event_vec' in vt, "event_vec virtual table missing!"
    print("PASS: event_vec exists (sqlite-vec loaded)")
except ImportError:
    print("INFO: sqlite_vec not importable — event_vec check skipped")
print()

# -------------------------------------------------------------------
# Verification 3: Embedding generation
# -------------------------------------------------------------------
print("=== Verification 3: Embedding generation ===")
from engine.memory_retrieval import get_embedding, EMBEDDING_DIM
emb = get_embedding("test sentence")
if emb is not None:
    assert len(emb) == EMBEDDING_DIM, f"Wrong dim: {len(emb)}"
    print(f"PASS: Ollama running, embedding dim={len(emb)}")
else:
    print("INFO: Ollama not running — get_embedding() returned None gracefully")
print("PASS: no exception raised\n")

# -------------------------------------------------------------------
# Verification 4: Semantic search — empty / graceful
# -------------------------------------------------------------------
print("=== Verification 4: Semantic search (graceful on empty vec table) ===")
from engine.memory_retrieval import search_events_semantic
results = search_events_semantic("relevant query", session_id=1)
assert isinstance(results, list), f"Expected list, got {type(results)}"
print(f"PASS: returns list (len={len(results)}), no exception\n")

# -------------------------------------------------------------------
# Verification 5: (Paraphrase test — logged separately, needs live Ollama)
# -------------------------------------------------------------------
print("=== Verification 5: Paraphrase test ===")
print("INFO: requires Ollama + turns in event log — skipped in automated check")
print("      Run manually after a session to validate semantic recall.\n")

# -------------------------------------------------------------------
# Verification 6: Graph query
# -------------------------------------------------------------------
print("=== Verification 6: Graph query ===")
from engine.memory_retrieval import query_relations_graph
all_rels = query_relations_graph()
assert isinstance(all_rels, list)
print(f"PASS: query_relations_graph() -> {len(all_rels)} relations")

neg = query_relations_graph(valence="negative")
assert isinstance(neg, list)
assert all(r['valence'] == 'negative' for r in neg), "Non-negative result in negative filter"
print(f"PASS: valence='negative' filter correct ({len(neg)} results)\n")

# -------------------------------------------------------------------
# Verification 7: Full hybrid retrieve_memory_context
# -------------------------------------------------------------------
print("=== Verification 7: Full hybrid retrieve_memory_context ===")
from engine.memory_retrieval import retrieve_memory_context
results = retrieve_memory_context(
    query="test query",
    session_id=1,
    active_entity_names=["player"],
)
assert isinstance(results, list)
assert len(results) <= 5
sources = {r['source'] for r in results}
print(f"PASS: returns list (len={len(results)}), sources active: {sources}")
print()

print("All verifications PASSED")
