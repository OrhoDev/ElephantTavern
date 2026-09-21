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


KIM = {
    "name": "Kim Pine",
    "relationship_triples": [
        {
            "object": "Scott Pilgrim",
            "predicate": "Ex",
            "context": "Scott left for Toronto.",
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
        _persist_studio_relationship_semantics(KIM, world_id="camp")
        conn = _connect()
        try:
            memos = conn.execute("SELECT COUNT(*) AS n FROM relationship_memos").fetchone()["n"]
            assert memos == 0
            live_sid = normalize_memory_event_id("99")
            legacy = conn.execute(
                "SELECT COUNT(*) AS n FROM attributes WHERE session_id = ? AND key LIKE 'legacy.%'",
                (live_sid,),
            ).fetchone()["n"]
            assert legacy == 0
        finally:
            conn.close()
        text = get_relationship_memo_text("Kim Pine", "Scott Pilgrim", world_id="camp")
        assert text and "Toronto" in text
        assert "Toronto" in resolve_relationship_backstory(
            {"name": "Kim Pine"},
            "Scott Pilgrim",
            use_db=True,
            world_id="camp",
        )
    finally:
        GAME_SESSION.clear()
        GAME_SESSION.update(prev)


def test_upsert_relationship_memo_writes_relations_not_legacy_table():
    upsert_relationship_memo(
        "Kim Pine",
        "Stephen Stills",
        "Bandmates who still share a practice space.",
        session_id=7,
        world_id="camp",
    )
    conn = _connect()
    try:
        assert conn.execute("SELECT COUNT(*) AS n FROM relationship_memos").fetchone()["n"] == 0
    finally:
        conn.close()
    text = get_relationship_memo_text("Kim Pine", "Stephen Stills", world_id="camp")
    assert text and "practice space" in text
