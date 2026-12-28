import uuid

import pytest

import engine.memory_store as ms
import engine.session_store as ss
from engine.sqlite_connect import connect_sqlite


def pytest_configure(config):
    try:
        from api.state import (
            GAME_SESSION,
            SessionBusyError,
            acquire_session_mutation,
            release_session_mutation,
        )
        from engine.studio.world_authoring import (
            install_live_session_provider,
            install_session_mutation_hooks,
        )

        install_session_mutation_hooks(
            acquire_session_mutation,
            release_session_mutation,
            SessionBusyError,
        )
        install_live_session_provider(lambda: GAME_SESSION)
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _clean_live_session():
    """The live session is process-global: never let one test's play leak into the next."""
    from api.state import GAME_SESSION, mark_analyst_idle

    GAME_SESSION.clear()
    mark_analyst_idle()
    yield
    GAME_SESSION.clear()
    mark_analyst_idle()


@pytest.fixture(autouse=True)
def fresh_db(monkeypatch):
    """
    Isolate every test on one named in-memory SQLite database.

    Play uses a single on-disk file (`saves/engine.db`). Tests share
    `file:name?mode=memory&cache=shared` across `_connect()` calls, with a pin
    connection held open so the named memory DB is not dropped mid-test.
    """
    uri = f"file:et_test_{uuid.uuid4().hex}?mode=memory&cache=shared"
    monkeypatch.setattr(ms, "DB_PATH", uri)
    monkeypatch.setattr(ss, "DB_PATH", uri)
    ms._schema_ready = False
    ss._schema_ready = False
    pin = connect_sqlite(uri)
    try:
        ms.ensure_schema()
        ss._ensure_schema(pin)
        yield
    finally:
        pin.close()
