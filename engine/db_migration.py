import sqlite3
import os
import re
from pathlib import Path

from engine.paths import data_root

ROOT = data_root()
DB_DIR = ROOT / "saves"
OLD_SESSIONS_DB = DB_DIR / "sessions.db"
OLD_ELEPHANT_DB = DB_DIR / "elephantavern.db"
NEW_ENGINE_DB = DB_DIR / "engine.db"

_SAFE_TABLE_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,127}$")


def _safe_identifier(name: str) -> str:
    """Validate that a name is a safe SQL identifier, raising if not."""
    if not _SAFE_TABLE_RE.fullmatch(name):
        raise ValueError(f"Unsafe SQL identifier rejected: {name!r}")
    return name


def _migrate_db(old_path: Path, conn: sqlite3.Connection, table_map: dict = None):
    if not old_path.exists():
        return
        
    if table_map is None: table_map = {}
    print(f"[migration] Migrating from {old_path.name}...")
    
    conn.execute("ATTACH DATABASE ? AS old_db", (str(old_path),))
    
    cur = conn.cursor()
    cur.execute("SELECT name, sql FROM old_db.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
    tables = cur.fetchall()
    
    for table_name, create_sql in tables:
        target_name = table_map.get(table_name, table_name)
        print(f"[migration] Migrating table {table_name} -> {target_name}")
        
        try:
            safe_target = _safe_identifier(target_name)
            safe_source = _safe_identifier(table_name)
            conn.execute(f"INSERT OR IGNORE INTO {safe_target} SELECT * FROM old_db.{safe_source}")
            conn.commit()
        except ValueError as e:
            print(f"[migration] Skipping unsafe table name: {e}")
        except sqlite3.OperationalError as e:
            if "fts" in table_name.lower():
                print(f"[migration] Skipping FTS virtual table {table_name} (will be rebuilt or isn't migratable this way)")
            else:
                print(f"[migration] Error migrating {table_name} to {target_name}: {e}")
                
    conn.execute("DETACH DATABASE old_db")
    print(f"[migration] Finished migrating from {old_path.name}")
    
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
