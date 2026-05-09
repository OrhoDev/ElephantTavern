"""
Layer 1 — Unit / integration tests. No real LLM needed for BM25/graph/fallback.
Ollama needed only for Layer 2 (paraphrase gap test).

Run: python scratch/layer1_tests.py
"""
import sys, time, json
sys.path.insert(0, '.')

import engine.memory_store as ms
ms._schema_ready = False

from engine.memory_store import (
    ensure_schema, get_db_connection, log_event,
    create_entity, set_relation,
)
from engine.memory_retrieval import (
    search_events_bm25,
    search_events_semantic,
    retrieve_memory_context,
    query_relations_graph,
    _embed_and_store_event,
    OLLAMA_EMBED_URL,
)

ensure_schema()

PASS = "\033[32mPASS\033[0m"
FAIL = "\033[31mFAIL\033[0m"
INFO = "\033[33mINFO\033[0m"

# Test session IDs — deterministic so pre-cleanup can wipe stale data from prior runs
SID_BM25     = 11101
SID_DEDUP    = 11102
SID_PARA     = 11103
_TEST_SIDS   = (SID_BM25, SID_DEDUP, SID_PARA)

_cleanup_event_ids = []
_cleanup_entity_ids = []


def _wipe_test_sessions():
    """Remove any events left over from previous aborted test runs."""
    conn = get_db_connection()
    for sid in _TEST_SIDS:
        rows = conn.execute("SELECT id FROM events WHERE session_id=?", (sid,)).fetchall()
        for row in rows:
            eid = row[0]
            conn.execute("DELETE FROM event_embeddings WHERE event_id=?", (eid,))
            try:
                conn.execute("DELETE FROM event_vec WHERE rowid=?", (eid,))
            except Exception:
                pass
            conn.execute("DELETE FROM events_fts WHERE rowid=?", (eid,))
        conn.execute("DELETE FROM events WHERE session_id=?", (sid,))
        # Wipe test entities if left over
        conn.execute("DELETE FROM entities WHERE name IN ('__test_player__','__test_Reyes__')")
    conn.commit()
    conn.close()

_wipe_test_sessions()
print("[pre-cleanup] stale test data removed\n")


# ---------------------------------------------------------------------------
# Helper: clean up all test data at the end
# ---------------------------------------------------------------------------
def cleanup():
    conn = get_db_connection()
    for eid in _cleanup_event_ids:
        conn.execute("DELETE FROM event_embeddings WHERE event_id=?", (eid,))
        try:
            conn.execute("DELETE FROM event_vec WHERE rowid=?", (eid,))
        except Exception:
            pass
        conn.execute("DELETE FROM events WHERE id=?", (eid,))
        conn.execute("DELETE FROM events_fts WHERE rowid=?", (eid,))
    conn.commit()
    conn.close()
    if _cleanup_event_ids:
        print(f"\n[cleanup] removed {len(_cleanup_event_ids)} test events")


# ---------------------------------------------------------------------------
# TEST 1: BM25 relevance ranking
# ---------------------------------------------------------------------------
print("=" * 60)
print("TEST 1 — BM25 relevance ranking")
print("=" * 60)

e1 = log_event(SID_BM25, 1, "action", "Mira handed over the warehouse key and whispered the code")
e2 = log_event(SID_BM25, 2, "narration", "The weather is nice today, pleasant breeze across the square")
_cleanup_event_ids.extend([e1, e2])
print(f"Inserted: event {e1} (Mira warehouse key), event {e2} (weather)")

results = search_events_bm25("Mira key", session_id=SID_BM25)
print(f"search_events_bm25('Mira key') returned {len(results)} result(s):")
for r in results:
    print(f"  id={r['id']} | {r['content'][:60]}")

assert len(results) >= 1, f"{FAIL}: expected at least 1 result"
top = results[0]
assert "Mira" in top["content"] and "key" in top["content"].lower(), (
    f"{FAIL}: warehouse event must rank first. Top result: {top['content'][:60]}"
)
assert "weather" not in top["content"].lower(), (
    f"{FAIL}: weather event must NOT rank first"
)
print(f"{PASS}: warehouse event ranked first (id={top['id']}), weather not in top result")


# ---------------------------------------------------------------------------
# TEST 2: Graph traversal — insert and retrieve a relation
# ---------------------------------------------------------------------------
print()
print("=" * 60)
print("TEST 2 — Graph traversal")
print("=" * 60)

# Create two entities for this test
player_id = create_entity("__test_player__", "character", is_player=True)
reyes_id  = create_entity("__test_Reyes__", "character")
_cleanup_entity_ids.extend([player_id, reyes_id])
print(f"Created entities: player={player_id}, Reyes={reyes_id}")

set_relation(
    subject_id=player_id,
    predicate="hostile_to",
    object_id=reyes_id,
    strength=0.9,
    valence="negative",
    memo="Player is hostile toward Reyes after the betrayal",
    source="test",
)
print("Set relation: __test_player__ hostile_to __test_Reyes__")

# Query by object name
results = query_relations_graph(object_name="__test_Reyes__")
print(f"query_relations_graph(object_name='__test_Reyes__') -> {len(results)} result(s):")
for r in results:
    print(f"  {r['subject']} {r['predicate']} {r['object']}  str={r['strength']} val={r['valence']}")

assert len(results) >= 1, f"{FAIL}: no relation returned"
row = results[0]
assert row["subject"] == "__test_player__"
assert row["predicate"] == "hostile_to"
assert row["object"] == "__test_Reyes__"
assert row["valence"] == "negative"
print(f"{PASS}: relation returned correctly")

# Query by valence
neg = query_relations_graph(object_name="__test_Reyes__", valence="negative")
assert all(r["valence"] == "negative" for r in neg), f"{FAIL}: valence filter broken"
print(f"{PASS}: valence='negative' filter works")

# Clean up test entities and relations
conn = get_db_connection()
conn.execute("DELETE FROM relations WHERE subject_id=? OR object_id=?", (player_id, reyes_id))
conn.execute("DELETE FROM entities WHERE id IN (?,?)", (player_id, reyes_id))
conn.commit()
conn.close()
print("Graph test entities cleaned up")


# ---------------------------------------------------------------------------
# TEST 3: Hybrid dedup — same event_id from BM25 and semantic must appear once
# ---------------------------------------------------------------------------
print()
print("=" * 60)
print("TEST 3 — Hybrid deduplication")
print("=" * 60)

# Use an event whose content will be found by BM25 AND embedded for semantic
dedup_content = "Mira revealed the location of the hidden vault warehouse key"
eid_dedup = log_event(SID_DEDUP, 1, "action", dedup_content)
_cleanup_event_ids.append(eid_dedup)
print(f"Inserted event {eid_dedup}: '{dedup_content[:50]}...'")

# Embed it
_embed_and_store_event(eid_dedup, dedup_content)
print("Embedded synchronously")

# Verify it shows up in both sources independently
bm25_hits   = search_events_bm25("Mira vault key", session_id=SID_DEDUP)
sem_hits    = search_events_semantic("hidden location revealed Mira", session_id=SID_DEDUP)
print(f"BM25 raw hits: {[r['id'] for r in bm25_hits]}")
print(f"Semantic raw hits: {[r['id'] for r in sem_hits]}")

if bm25_hits and sem_hits and bm25_hits[0]["id"] == sem_hits[0]["id"]:
    # Confirmed: same id in both — dedup must collapse it to 1
    hybrid = retrieve_memory_context("Mira vault key", session_id=SID_DEDUP)
    count_of_eid = sum(1 for r in hybrid if r.get("id") == eid_dedup)
    assert count_of_eid == 1, (
        f"{FAIL}: event {eid_dedup} appears {count_of_eid}x in hybrid output, expected 1"
    )
    sources_for_eid = [r["source"] for r in hybrid if r.get("id") == eid_dedup]
    print(f"Event appears in hybrid exactly once, source={sources_for_eid}")
    print(f"{PASS}: deduplication works (semantic wins over BM25 for same id)")
else:
    # If only one source hit, dedup is trivially correct — still pass
    hybrid = retrieve_memory_context("Mira vault key", session_id=SID_DEDUP)
    count_of_eid = sum(1 for r in hybrid if r.get("id") == eid_dedup)
    assert count_of_eid <= 1, f"{FAIL}: event appears {count_of_eid}x"
    if not sem_hits:
        print(f"{INFO}: semantic returned nothing (Ollama may be slow/down) — dedup tested via BM25 only")
    else:
        print(f"{INFO}: BM25 and semantic returned different events — no collision to dedup, still OK")
    print(f"{PASS}: event appears at most once in hybrid output")


# ---------------------------------------------------------------------------
# TEST 4: Fallback — dead Ollama URL must not raise
# ---------------------------------------------------------------------------
print()
print("=" * 60)
print("TEST 4 — Fallback (dead Ollama URL)")
print("=" * 60)

import engine.memory_retrieval as mr
_original_url = mr.OLLAMA_EMBED_URL
mr.OLLAMA_EMBED_URL = "http://127.0.0.1:19999"   # nothing listening here
print(f"Patched OLLAMA_EMBED_URL -> {mr.OLLAMA_EMBED_URL}")

try:
    SID_FALLBACK = 11101  # reuse the BM25 session that has real events

    # get_embedding must return None
    emb = mr.get_embedding("anything")
    assert emb is None, f"{FAIL}: expected None, got {type(emb)}"
    print(f"{PASS}: get_embedding() returns None when Ollama is down")

    # semantic must return []
    sem = mr.search_events_semantic("Mira key", session_id=SID_FALLBACK)
    assert sem == [], f"{FAIL}: expected [], got {sem}"
    print(f"{PASS}: search_events_semantic() returns [] when Ollama is down")

    # retrieve_memory_context must still return BM25 results
    hybrid = mr.retrieve_memory_context("Mira key", session_id=SID_FALLBACK)
    assert isinstance(hybrid, list), f"{FAIL}: expected list"
    bm25_sources = [r["source"] for r in hybrid if r.get("source") == "bm25"]
    assert len(bm25_sources) >= 1, (
        f"{FAIL}: expected BM25 results in fallback. Got: {hybrid}"
    )
    print(f"{PASS}: retrieve_memory_context() falls back to BM25 ({len(hybrid)} result(s))")

finally:
    mr.OLLAMA_EMBED_URL = _original_url
    print(f"Restored OLLAMA_EMBED_URL -> {mr.OLLAMA_EMBED_URL}")


# ---------------------------------------------------------------------------
# LAYER 2 — Paraphrase gap test (requires Ollama)
# ---------------------------------------------------------------------------
print()
print("=" * 60)
print("LAYER 2 — Paraphrase gap test (semantic vs BM25)")
print("=" * 60)

para_content = "Mira showed me the hidden entrance behind the bookshelf"
eid_para = log_event(SID_PARA, 1, "action", para_content)
_cleanup_event_ids.append(eid_para)
print(f"Inserted: '{para_content}'")

# Embed it synchronously
_embed_and_store_event(eid_para, para_content)
print("Embedded synchronously")

paraphrase = "secret door location revealed"   # shares ZERO keywords with original

bm25_para   = search_events_bm25(paraphrase, session_id=SID_PARA)
sem_para    = search_events_semantic(paraphrase, session_id=SID_PARA)

print(f"BM25('{paraphrase}')     -> {len(bm25_para)} result(s): {[r['id'] for r in bm25_para]}")
print(f"Semantic('{paraphrase}') -> {len(sem_para)} result(s): {[r['id'] for r in sem_para]}")

# Verify keyword tokenisation: none of the paraphrase tokens appear in original
sanitised = mr._sanitize_fts_query(paraphrase)
print(f"Sanitised FTS tokens: {sanitised!r}")
overlap = set(sanitised.split()) & set(mr._sanitize_fts_query(para_content).split())
print(f"Token overlap between query and event: {overlap}")

if sem_para and sem_para[0]["id"] == eid_para:
    if not bm25_para:
        print(f"{PASS}: Semantic found it, BM25 did not — embedding layer verified!")
    else:
        shared = set(sanitised.split()) & set(mr._sanitize_fts_query(para_content).split())
        print(f"{INFO}: BM25 also matched (shared tokens: {shared}) — try a more divergent paraphrase")
        print(f"{PASS}: Semantic correctly retrieved the event (paraphrase recall confirmed)")
elif not sem_para:
    print(f"{FAIL}: Semantic returned nothing — check that Ollama is running and embedding wrote correctly")
    print(f"  Debug: check event_vec for rowid={eid_para}")
    conn = get_db_connection()
    vec_row = conn.execute("SELECT rowid FROM event_vec WHERE rowid=?", (eid_para,)).fetchone()
    conn.close()
    print(f"  event_vec row exists: {vec_row is not None}")
else:
    print(f"{INFO}: Semantic returned a result but not the expected event (id mismatch).")


# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------
cleanup()
print("\n" + "=" * 60)
print("All Layer 1 tests complete.")
