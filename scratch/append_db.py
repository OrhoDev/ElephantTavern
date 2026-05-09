from typing import List, Dict, Any, Optional
import json

def append_to_file():
    code = '''
def bulk_set_attributes(changes: List[Dict[str, Any]]):
    if not changes: return
    ensure_schema()
    conn = _connect()
    try:
        ts = int(datetime.now().timestamp())
        for row in changes:
            entity_id = row['entity_id']
            key = row['key']
            value = str(row['value'])
            value_type = row['value_type']
            confidence = row.get('confidence', 1.0)
            source = row.get('source', 'analyst')
            session_id = row.get('session_id')
            turn_number = row.get('turn_number')

            cur = conn.execute(
                "SELECT id FROM attributes WHERE entity_id = ? AND key = ? AND superseded_by IS NULL",
                (entity_id, key)
            )
            old_attr = cur.fetchone()

            cur = conn.execute(
                "INSERT INTO attributes (entity_id, key, value, value_type, confidence, source, session_id, turn_number, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (entity_id, key, value, value_type, confidence, source, session_id, turn_number, ts)
            )
            new_id = cur.lastrowid
            
            if old_attr:
                conn.execute(
                    "UPDATE attributes SET superseded_by = ? WHERE id = ?",
                    (new_id, old_attr['id'])
                )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def bulk_set_relations(changes: List[Dict[str, Any]]):
    if not changes: return
    ensure_schema()
    conn = _connect()
    try:
        ts = int(datetime.now().timestamp())
        for row in changes:
            subject_id = row['subject_id']
            predicate = row['predicate']
            object_id = row['object_id']
            strength = row.get('strength', 0.5)
            valence = row.get('valence', 'neutral')
            memo = row.get('memo')
            source = row.get('source', 'analyst')
            session_id = row.get('session_id')

            cur = conn.execute(
                "SELECT id FROM relations WHERE subject_id = ? AND predicate = ? AND object_id = ? AND superseded_by IS NULL",
                (subject_id, predicate, object_id)
            )
            old_rel = cur.fetchone()

            cur = conn.execute(
                "INSERT INTO relations (subject_id, predicate, object_id, strength, valence, memo, source, session_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (subject_id, predicate, object_id, strength, valence, memo, source, session_id, ts)
            )
            new_id = cur.lastrowid
            
            if old_rel:
                conn.execute(
                    "UPDATE relations SET superseded_by = ? WHERE id = ?",
                    (new_id, old_rel['id'])
                )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def get_active_attributes_bulk(entity_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    if not entity_ids: return {}
    ensure_schema()
    conn = _connect()
    try:
        placeholders = ','.join('?' for _ in entity_ids)
        cur = conn.execute(
            f"SELECT entity_id, key, value, value_type FROM attributes WHERE entity_id IN ({placeholders}) AND superseded_by IS NULL",
            entity_ids
        )
        res = {eid: {} for eid in entity_ids}
        for row in cur.fetchall():
            val = row['value']
            vt = row['value_type']
            if vt == 'int': val = int(val)
            elif vt == 'float': val = float(val)
            elif vt == 'bool': val = val.lower() == 'true'
            elif vt == 'json':
                import json
                try: val = json.loads(val)
                except: pass
            res[row['entity_id']][row['key']] = val
        return res
    finally:
        conn.close()
'''
    with open('engine/memory_store.py', 'a', encoding='utf-8') as f:
        f.write(code)

if __name__ == '__main__':
    append_to_file()
