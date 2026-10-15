"""SQLite migration: narration_feedback.session_id on legacy DBs."""

import sqlite3
import tempfile
from pathlib import Path

import engine.session_store as ss


def test_ensure_schema_adds_session_id_to_legacy_narration_feedback():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "legacy.db"
        conn = sqlite3.connect(path)
        conn.execute(
            """
            CREATE TABLE narration_feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                world TEXT NOT NULL,
                sentiment TEXT NOT NULL,
                user_input TEXT,
                narration_excerpt TEXT,
                note TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
        conn.close()

        old_path = ss.DB_PATH
        ss.DB_PATH = path
        ss._schema_ready = False
        conn = None
        try:
            conn = ss._connect()
            ss._ensure_schema(conn)
            cols = {row[1] for row in conn.execute("PRAGMA table_info(narration_feedback)")}
            assert "session_id" in cols
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_test_nfb ON narration_feedback(world, session_id)"
            )
        finally:
            if conn is not None:
                conn.close()
            ss.DB_PATH = old_path
            ss._schema_ready = False
