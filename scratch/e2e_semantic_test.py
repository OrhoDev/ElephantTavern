"""End-to-end semantic roundtrip test."""
import sys
sys.path.insert(0, '.')

from engine.memory_store import log_event, get_db_connection, ensure_schema
from engine.memory_retrieval import _embed_and_store_event, search_events_semantic, retrieve_memory_context

ensure_schema()
SID = 77701

# Insert a test event
eid = log_event(SID, 1, 'dialogue', 'The merchant revealed the location of the hidden vault beneath the market')
print(f'Logged event id={eid}')

# Embed synchronously (no thread, for test)
_embed_and_store_event(eid, 'The merchant revealed the location of the hidden vault beneath the market')
print('Embedded synchronously')

# Semantic search with a paraphrase (none of these exact words appear in the original)
results = search_events_semantic('secret underground treasure room location', session_id=SID)
print(f'Semantic results ({len(results)}):')
for r in results:
    print(f'  dist={r.get("distance","?")} | {r["content"][:70]}')
assert len(results) > 0, "Semantic search returned nothing!"
print('PASS: paraphrase found by semantic search')

# Full hybrid
hybrid = retrieve_memory_context('hidden treasure location', session_id=SID, active_entity_names=['merchant'])
print(f'Hybrid results ({len(hybrid)}):')
for r in hybrid:
    print(f'  source={r["source"]} | {r["content"][:70]}')
sources = {r['source'] for r in hybrid}
assert 'semantic' in sources, "Semantic source missing from hybrid!"
print('PASS: hybrid includes semantic source')

# Cleanup
conn = get_db_connection()
conn.execute('DELETE FROM event_embeddings WHERE event_id=?', (eid,))
conn.execute('DELETE FROM event_vec WHERE rowid=?', (eid,))
conn.execute('DELETE FROM events WHERE id=?', (eid,))
conn.execute('DELETE FROM events_fts WHERE rowid=?', (eid,))
conn.commit()
conn.close()
print('Cleanup OK')
print('\nAll end-to-end checks PASSED')
