"""{{user}} attitude binds once onto the live trusts row."""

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
