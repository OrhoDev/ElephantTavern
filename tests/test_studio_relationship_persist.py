"""Studio relationship persist writes world-scoped relations.memo only."""

from api.routers.studio import _persist_studio_relationship_semantics
from api.state import GAME_SESSION
from engine.memory_store import (
    _connect,
    get_relationship_memo_text,
    normalize_memory_event_id,
    upsert_relationship_memo,
)
from engine.relationship_context import resolve_relationship_backstory


REN = {
    "name": "Ren Carver",
    "relationship_triples": [
        {
            "object": "Mira Ashford",
            "predicate": "Ex",
            "context": "Mira left for Caldera Rim.",
        }
    ],
}


def test_studio_persist_does_not_write_live_session_or_legacy_memos():
    prev = dict(GAME_SESSION)
    GAME_SESSION.clear()
    GAME_SESSION["session_id"] = "live-save"
    GAME_SESSION["context"] = {
        "memory_session_id": "99",
        "turn_count": 5,
        "world": "other-world",
    }
    try:
        _persist_studio_relationship_semantics(REN, world_id="camp")
        conn = _connect()
        try:
            live_sid = normalize_memory_event_id("99")
            legacy = conn.execute(
                "SELECT COUNT(*) AS n FROM attributes WHERE session_id = ? AND key LIKE 'legacy.%'",
                (live_sid,),
            ).fetchone()["n"]
            assert legacy == 0
        finally:
            conn.close()
        text = get_relationship_memo_text("Ren Carver", "Mira Ashford", world_id="camp")
        assert text and "Caldera Rim" in text
        assert "Caldera Rim" in resolve_relationship_backstory(
            {"name": "Ren Carver"},
            "Mira Ashford",
            use_db=True,
            world_id="camp",
        )
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(prev)


def test_upsert_relationship_memo_writes_relations_not_legacy_table():
    upsert_relationship_memo(
        "Ren Carver",
        "Toll Clerk",
        "Stallmates who still share a market stall.",
        session_id=7,
        world_id="camp",
    )
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='relationship_memos'"
        ).fetchone()
        assert row is None
    finally:
        conn.close()
    text = get_relationship_memo_text("Ren Carver", "Toll Clerk", world_id="camp")
    assert text and "market stall" in text
