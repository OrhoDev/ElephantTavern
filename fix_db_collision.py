import sqlite3
import os
from pathlib import Path

DB_PATH = Path("saves/engine.db")

def fix_collision():
    if not DB_PATH.exists():
        print("engine.db not found, nothing to fix.")
        return

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    
    # Check if 'sessions' table exists
    cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='sessions'")
    if not cur.fetchone():
        print("No table named 'sessions' found. Collision might already be resolved.")
        conn.close()
        return

    # Inspect columns
    cur = conn.execute("PRAGMA table_info(sessions)")
    columns = [row['name'] for row in cur.fetchall()]
    
    print(f"Inspecting 'sessions' table columns: {columns}")

    if 'session_id' in columns:
        print("Result: This is the SAVE SYSTEM sessions table. Renaming to 'save_sessions'...")
        conn.execute("ALTER TABLE sessions RENAME TO save_sessions")
    elif 'world_id' in columns or 'started_at' in columns:
        print("Result: This is the MEMORY SYSTEM sessions table. Renaming to 'memory_sessions'...")
        conn.execute("ALTER TABLE sessions RENAME TO memory_sessions")
    elif 'id' in columns:
        print("Result: This matches the MEMORY SYSTEM sessions table (id column found). Renaming to 'memory_sessions'...")
        conn.execute("ALTER TABLE sessions RENAME TO memory_sessions")
    else:
        print(f"CRITICAL: Found 'sessions' table but columns don't match known schemas: {columns}")
        print("Skipping rename to avoid further corruption.")

    conn.commit()
    conn.close()
    print("Collision resolution complete.")

if __name__ == "__main__":
    fix_collision()
