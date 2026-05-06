import sqlite3
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_DIR = ROOT / "saves"
OLD_SESSIONS_DB = DB_DIR / "sessions.db"
OLD_ELEPHANT_DB = DB_DIR / "elephantavern.db"
NEW_ENGINE_DB = DB_DIR / "engine.db"

def _migrate_db(old_path: Path, conn: sqlite3.Connection, table_map: dict = None):
    if not old_path.exists():
        return
        
    if table_map is None: table_map = {}
    print(f"[migration] Migrating from {old_path.name}...")
    
    # Attach old database
    conn.execute(f"ATTACH DATABASE '{old_path}' AS old_db")
    
    # Get all tables from the old database
    cur = conn.cursor()
    cur.execute("SELECT name, sql FROM old_db.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
    tables = cur.fetchall()
    
    for table_name, create_sql in tables:
        target_name = table_map.get(table_name, table_name)
        print(f"[migration] Migrating table {table_name} -> {target_name}")
        
        # We assume the schema has already been created in engine.db via ensure_schema() calls
        try:
            # We use INSERT OR IGNORE so we don't duplicate data if migration is run twice
            conn.execute(f"INSERT OR IGNORE INTO {target_name} SELECT * FROM old_db.{table_name}")
            conn.commit()
        except sqlite3.OperationalError as e:
            # Table might not exist or columns might mismatch if schema changed (virtual tables like FTS might fail direct INSERT)
            if "fts" in table_name.lower():
                print(f"[migration] Skipping FTS virtual table {table_name} (will be rebuilt or isn't migratable this way)")
            else:
                print(f"[migration] Error migrating {table_name} to {target_name}: {e}")
                
    conn.execute("DETACH DATABASE old_db")
    print(f"[migration] Finished migrating from {old_path.name}")
    
    # Rename old database so it doesn't run again
    try:
        os.rename(old_path, old_path.with_name(old_path.name + ".bak"))
    except Exception as e:
        print(f"[migration] Could not rename {old_path.name}: {e}")


def run_migration():
    """Migrates sessions.db and elephantavern.db to engine.db"""
    if not OLD_SESSIONS_DB.exists() and not OLD_ELEPHANT_DB.exists():
        return # Nothing to migrate
        
    print("[migration] Starting database consolidation to engine.db")
    
    DB_DIR.mkdir(parents=True, exist_ok=True)
    
    # We must ensure schemas are created first so tables exist in engine.db
    # We do this by calling the respective ensure functions.
    try:
        from engine.session_store import _connect as s_connect, _ensure_schema as s_ensure
        c1 = s_connect()
        s_ensure(c1)
        c1.close()
    except Exception as e:
        print(f"[migration] Error initializing session schema: {e}")
        
    try:
        from engine.memory_store import ensure_schema as m_ensure
        m_ensure()
    except Exception as e:
        print(f"[migration] Error initializing memory schema: {e}")

    # Now open engine.db and attach old DBs
    conn = sqlite3.connect(str(NEW_ENGINE_DB))
    try:
        if OLD_SESSIONS_DB.exists():
            _migrate_db(OLD_SESSIONS_DB, conn, table_map={"sessions": "save_sessions"})
            
        if OLD_ELEPHANT_DB.exists():
            _migrate_db(OLD_ELEPHANT_DB, conn, table_map={"sessions": "memory_sessions"})
            
    finally:
        conn.close()
        
    print("[migration] Database consolidation complete.")

if __name__ == "__main__":
    run_migration()
