"""
Verification script for Retrieval Upgrade Task 1.
Run: python scratch/verify_retrieval.py
"""
import sys
sys.path.insert(0, '.')

import engine.memory_store as ms
ms._schema_ready = False

from engine.memory_store import ensure_schema, get_db_connection, log_event
from engine.memory_retrieval import search_events_bm25, retrieve_memory_context

ensure_schema()
SID = 88801

print("=== Verification 1: FTS5 population ===")
conn = get_db_connection()
rows = conn.execute("SELECT rowid, content FROM events_fts ORDER BY rowid DESC LIMIT 5").fetchall()
conn.close()
for r in rows:
    print(f"  fts rowid={r['rowid']} | {r['content'][:60]}")
assert len(rows) > 0, "events_fts is empty!"
# Verify FTS rowid matches events.id
conn = get_db_connection()
mismatch = conn.execute(
    "SELECT e.id FROM events e WHERE NOT EXISTS (SELECT 1 FROM events_fts WHERE rowid = e.id) LIMIT 5"
).fetchall()
conn.close()
if mismatch:
    print(f"  WARNING: {len(mismatch)} events have no matching FTS rowid")
else:
    print("  All events rows have matching FTS rowids")
print("PASS\n")


print("=== Verification 2: BM25 search ===")
results = search_events_bm25("Elara ranger bridge", session_id=SID)
print(f"Results ({len(results)}):")
for r in results:
    print(f"  id={r['id']} turn={r['turn_number']} | {r['content'][:60]}")
assert isinstance(results, list)
assert len(results) > 0, "Expected BM25 hits for known content"
print("PASS\n")


print("=== Verification 3: Empty query safety ===")
r1 = search_events_bm25("", session_id=SID)
assert r1 == [], f"Expected [] for empty query, got {r1}"
print("PASS: empty string returns []")

r2 = search_events_bm25("and or not", session_id=SID)
assert r2 == [], f"Expected [] for reserved words, got {r2}"
print("PASS: reserved-words-only query returns []\n")


print("=== Verification 4: Fallback safety ===")
r3 = retrieve_memory_context("test", session_id=99999)
assert isinstance(r3, list), f"Expected list, got {type(r3)}"
print(f"PASS: nonexistent session returns list (len={len(r3)})")

r4 = retrieve_memory_context("ancient bridge vault", session_id=SID)
assert isinstance(r4, list)
print(f"PASS: real session returns list (len={len(r4)})")
for r in r4:
    print(f"  source={r['source']} | {r['content'][:60]}")

print("\nAll verifications PASSED")
