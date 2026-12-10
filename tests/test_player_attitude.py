"""{{user}} attitudes bind once onto live relation rows."""

from engine.memory.schema import ensure_schema
from engine.memory_store import get_active_relations
from engine.player_attitude import seed_player_attitudes


def test_user_token_binds_once(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "attitude.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()

    player = {
        "name": "Jordan Reed",
        "character_id": "jordan_reed",
        "is_player": True,
        "state": {},
    }
    npc = {
        "name": "Ren",
        "character_id": "ren",
        "relationship_triples": [
            {
                "predicate": "trusts",
                "object": "{{user}}",
                "strength": 0.25,
                "context": "Wary. Keeps distance.",
            }
        ],
        "state": {"relationships": {"{{user}}": "trusts"}},
    }
    ctx = {
        "world": "ashfall",
        "user_character": "jordan_reed",
        "characters": [player, npc],
    }

    assert seed_player_attitudes(ctx) == 1
    assert seed_player_attitudes(ctx) == 0
    assert npc["relationship_triples"][0]["object"] == "Jordan Reed"
    assert npc["state"]["relationships"]["Jordan Reed"] == "trusts"

    rows = get_active_relations(ctx["memory_session_id"], ctx)
    trusts = [
        row for row in rows
        if str(row.get("predicate") or "").lower() == "trusts"
        and str(row.get("object") or "") == "Jordan Reed"
    ]
    assert len(trusts) == 1
    assert float(trusts[0]["strength"]) == 0.25
    assert trusts[0]["valence"] == "neutral"


def test_other_feelings_bind_once(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "attitude.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()

    player = {
        "name": "Jordan Reed",
        "character_id": "jordan_reed",
        "is_player": True,
        "state": {},
    }
    npc = {
        "name": "Ren",
        "character_id": "ren",
        "relationship_triples": [
            {"predicate": "fears", "object": "{{user}}", "strength": 0.8},
            {"predicate": "likes", "object": "{{user}}"},
        ],
        "state": {"relationships": {"{{user}}": "fears"}},
    }
    ctx = {
        "world": "ashfall",
        "user_character": "jordan_reed",
        "characters": [player, npc],
    }

    assert seed_player_attitudes(ctx) == 2
    assert seed_player_attitudes(ctx) == 0
    rows = get_active_relations(ctx["memory_session_id"], ctx)
    by_pred = {str(row.get("predicate") or "").lower(): row for row in rows}
    assert float(by_pred["fears"]["strength"]) == 0.8
    assert by_pred["fears"]["valence"] == "hostile"
    assert float(by_pred["likes"]["strength"]) == 0.5
    assert by_pred["likes"]["valence"] == "neutral"
