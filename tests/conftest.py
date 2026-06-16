import pytest
import sqlite3
from pathlib import Path
import engine._module_shims  # noqa: F401
import engine.memory_store as ms

@pytest.fixture(autouse=True)
def fresh_db(monkeypatch, tmp_path):
    """
    Forces engine.memory_store to use a temporary database file for each test.
    Ensures tests are isolated and don't touch the real saves directory.
    Using a tmp_path instead of :memory: ensures all _connect() calls in the 
    same test talk to the same database.
    """
    db_file = tmp_path / "test_elephantavern.db"
    
    # Monkeypatch the DB path
    monkeypatch.setattr(ms, 'DB_PATH', db_file)
    
    # Reset schema flag
    ms._schema_ready = False
    
    # Connect and initialize schema
    ms.ensure_schema()
    
    yield
    
    # After test, connections are closed naturally.
