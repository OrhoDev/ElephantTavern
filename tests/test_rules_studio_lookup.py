"""Studio rules lookup provisions entities without a live session."""

from __future__ import annotations

from fastapi.testclient import TestClient

import api as api_mod
from engine.memory_store import get_entity_id_by_name


def test_rules_lookup_provisions_character_entity_with_world_id():
    client = TestClient(api_mod.app)
    r = client.get(
        "/api/rules/lookup",
        params={
            "scope": "character",
            "name": "Studio Rules Test Npc",
            "world_id": "standalone",
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data.get("scope_id") is not None
    eid = get_entity_id_by_name("Studio Rules Test Npc", world_id="standalone")
    assert eid == data["scope_id"]
