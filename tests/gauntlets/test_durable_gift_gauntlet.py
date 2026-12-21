"""Light release check: analyst-style gift persists in SQLite (inventory + milestone)."""

from __future__ import annotations

import pytest

from engine.context import create_context
from engine.ese_apply import apply_ese_ops, persist_applied_ese_ops
from engine.memory.policy import enable_event_sourced_mode
from engine.memory.schema import _connect
from engine.memory_store import create_entity, ensure_memory_event_id, ensure_schema
from engine.state_manager import StateManager

pytestmark = pytest.mark.gauntlet

SWEATER_MILESTONE = "Jordan bought Ren Carver a red sweater at the thrift shop."
KNOWLEDGE_KEY = "knowledge.favorite_sweater"


def _isolate_db(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "gift_gauntlet.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()


def _ren_jordan_context():
    sm = StateManager(world_name="standalone")
    jordan = {
        "name": "Jordan Reed",
        "character_id": "jordan_reed",
        "state": {"stats": {"hp": 40, "max_hp": 40}, "inventory": []},
    }
    ren = {
        "name": "Ren Carver",
        "character_id": "ren_carver",
        "state": {"stats": {"hp": 40, "max_hp": 40}, "inventory": []},
    }
    ctx = create_context(
        state_manager=sm,
        characters=[jordan, ren],
        user_character="jordan_reed",
        scene="Thrift shop",
        mode="api",
    )
    ctx["turn_count"] = 2
    enable_event_sourced_mode(ctx)
    ensure_memory_event_id(ctx)
    return ctx


def test_gift_sweater_inventory_and_milestone_survive_sqlite(tmp_path, monkeypatch):
    _isolate_db(tmp_path, monkeypatch)
    ctx = _ren_jordan_context()
    sid = ensure_memory_event_id(ctx)
    create_entity("Ren Carver", "character", world_id="standalone")

    changes = [
        {
            "type": "attribute",
            "entity": "Ren Carver",
            "attribute": KNOWLEDGE_KEY,
            "new_value": "red sweater from Jordan (favorite)",
            "confidence": 0.92,
            "committed": True,
        },
        {
            "type": "milestone",
            "content": SWEATER_MILESTONE,
            "confidence": 0.9,
            "committed": True,
        },
    ]
    out = apply_ese_ops(
        changes,
        ctx,
        session_id=sid,
        turn_number=2,
        persist_changes=False,
        social_mode=True,
    )
    applied = out.get("applied_ops") or []
    assert any(op.get("type") == "milestone" for op in applied)
    assert any(op.get("attribute") == KNOWLEDGE_KEY for op in applied)
    persist_applied_ese_ops(out, ctx, session_id=sid, turn_number=2)

    conn = _connect()
    try:
        ren_eid = conn.execute(
            "SELECT id FROM entities WHERE name = ? AND type = 'character' LIMIT 1",
            ("Ren Carver",),
        ).fetchone()["id"]
        ms = conn.execute(
            "SELECT content FROM events WHERE session_id = ? AND type = 'milestone'",
            (sid,),
        ).fetchall()
        assert any(SWEATER_MILESTONE in str(r["content"] or "") for r in ms)
        attr = conn.execute(
            """
            SELECT value FROM attributes
            WHERE session_id = ? AND entity_id = ? AND key = ? AND superseded_by IS NULL
            """,
            (sid, ren_eid, KNOWLEDGE_KEY),
        ).fetchone()
        assert attr and "sweater" in str(attr["value"]).lower()
    finally:
        conn.close()
