"""Cap overflow is stored beside the ledger and stays out of retrieval."""

import json
from pathlib import Path

import pytest

from engine.analyst import execute_analyst_pipeline
from engine.analyst.attributes import cap_extractions, split_capped_extractions
from engine.analyst.extract import parse_analyst_extraction
from engine.ese.persist import persist_applied_ese_ops
from engine.memory.archive import (
    dismiss_archive_item,
    keep_archive_item,
    list_archive,
    write_analyst_archive,
)
from engine.memory.replay import purge_session_memory_after_turn, purge_session_memory_at_turn
from engine.memory_store import create_entity, ensure_schema


def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "archive.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()


def _five_attributes():
    rows = []
    for name, conf in (("A", 0.5), ("B", 0.9), ("C", 0.8), ("D", 0.7), ("E", 0.6)):
        rows.append(
            {
                "type": "attribute",
                "entity": name,
                "attribute": "status.mood",
                "new_value": name.lower(),
                "confidence": conf,
            }
        )
    rows.append(
        {"type": "relation", "subject": "A", "predicate": "trusts", "object": "B", "confidence": 0.9}
    )
    rows.append({"type": "combat_state", "active": False, "confidence": 0.4})
    rows.append({"type": "combat_state", "active": True, "confidence": 0.2})
    rows.append({"type": "made_up", "content": "not a slot"})
    return rows


def test_split_keeps_winners_and_archives_the_cut():
    kept, overflow = split_capped_extractions(_five_attributes())
    assert cap_extractions(_five_attributes()) == kept
    attrs = [row for row in kept if row["type"] == "attribute"]
    assert len(attrs) == 4
    assert attrs[0]["entity"] == "B"
    assert [row for row in kept if row["type"] == "relation"]
    assert [row for row in kept if row["type"] == "combat_state"] == [
        {"type": "combat_state", "active": False, "confidence": 0.4}
    ]
    assert [row["entity"] for row in overflow if row["type"] == "attribute"] == ["A"]
    assert [row for row in overflow if row["type"] == "combat_state"]
    assert all(row.get("type") != "made_up" for row in kept + overflow)


def test_parse_returns_kept_and_fills_overflow():
    payload = {
        "changes": [
            {
                "type": "attribute",
                "entity": name,
                "attribute": "knowledge.note",
                "new_value": f"fact-{name}",
                "confidence": conf,
            }
            for name, conf in (("A", 0.5), ("B", 0.9), ("C", 0.8), ("D", 0.7), ("E", 0.6))
        ]
    }
    overflow = [{"stale": True}]
    kept = parse_analyst_extraction(
        json.dumps(payload),
        known_entities=["A", "B", "C", "D", "E"],
        overflow_out=overflow,
    )
    assert [row["entity"] for row in kept] == ["B", "C", "D", "E"]
    assert [row["entity"] for row in overflow] == ["A"]
    assert overflow[0]["new_value"] == "fact-A"


def _ctx(session_id="7", turn=12):
    return {
        "memory_session_id": str(session_id),
        "memory_event_id": int(session_id),
        "turn_count": turn,
        "world": "archive-world",
        "characters": [{"name": "Mara"}, {"name": "Jon"}],
        "scene": "yard",
    }


def _count(sql, params=()):
    from engine.memory.schema import _connect

    conn = _connect()
    try:
        row = conn.execute(sql, params).fetchone()
        return int(row[0] if row else 0)
    finally:
        conn.close()


def test_keep_applies_once_and_mechanical_has_no_keep(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    ctx = _ctx()
    create_entity("Mara", "character", world_id="archive-world")
    create_entity("Jon", "character", world_id="archive-world")
    write_analyst_archive(
        7,
        4,
        [
            {
                "type": "attribute",
                "entity": "Mara",
                "attribute": "knowledge.gift",
                "new_value": "silver necklace",
                "confidence": 0.2,
            },
            {"type": "combat_state", "active": True, "confidence": 0.2},
        ],
    )
    first = keep_archive_item(ctx, source_session_id=7, source_turn=4, ordinal=0)
    assert first["status"] == "kept"
    assert not first.get("already")
    assert _count(
        "SELECT COUNT(*) FROM attributes WHERE session_id = ? AND key = ?",
        (7, "knowledge.gift"),
    ) == 1
    second = keep_archive_item(ctx, source_session_id=7, source_turn=4, ordinal=0)
    assert second == {"status": "kept", "already": True}
    assert _count(
        "SELECT COUNT(*) FROM attributes WHERE session_id = ? AND key = ?",
        (7, "knowledge.gift"),
    ) == 1
    blocked = keep_archive_item(ctx, source_session_id=7, source_turn=4, ordinal=1)
    assert blocked["flag"] == "not_keepable"
    pending = list_archive([(7, 0, 12)], decided_on_session=7, pending_only=True)
    assert [item["ordinal"] for item in pending] == [1]


def test_second_keep_of_a_relation_does_not_write_another_row(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    ctx = _ctx()
    create_entity("Mara", "character", world_id="archive-world")
    create_entity("Jon", "character", world_id="archive-world")
    write_analyst_archive(
        7,
        4,
        [
            {
                "type": "relation",
                "subject": "Mara",
                "predicate": "trusts",
                "object": "Jon",
                "confidence": 0.4,
            }
        ],
    )
    first = keep_archive_item(ctx, source_session_id=7, source_turn=4, ordinal=0)
    assert first["status"] == "kept"
    assert not first.get("already")
    second = keep_archive_item(ctx, source_session_id=7, source_turn=4, ordinal=0)
    assert second == {"status": "kept", "already": True}
    assert _count(
        "SELECT COUNT(*) FROM relations WHERE session_id = ? AND predicate = ?",
        (7, "trusts"),
    ) == 1


def test_keep_rolls_back_the_attribute_when_the_decision_write_fails(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    ctx = _ctx()
    create_entity("Mara", "character", world_id="archive-world")
    write_analyst_archive(
        7,
        4,
        [
            {
                "type": "attribute",
                "entity": "Mara",
                "attribute": "knowledge.gift",
                "new_value": "silver necklace",
                "confidence": 0.2,
            }
        ],
    )

    import engine.memory.archive as archive_mod

    real_record = archive_mod._record_decision

    def _boom(*_args, **_kwargs):
        raise RuntimeError("decision crashed")

    monkeypatch.setattr("engine.memory.archive._record_decision", _boom)
    with pytest.raises(RuntimeError, match="decision crashed"):
        keep_archive_item(ctx, source_session_id=7, source_turn=4, ordinal=0)
    assert _count(
        "SELECT COUNT(*) FROM attributes WHERE session_id = ? AND key = ?",
        (7, "knowledge.gift"),
    ) == 0
    assert _count("SELECT COUNT(*) FROM analyst_archive_decisions") == 0

    monkeypatch.setattr("engine.memory.archive._record_decision", real_record)
    kept = keep_archive_item(ctx, source_session_id=7, source_turn=4, ordinal=0)
    assert kept["status"] == "kept"
    assert not kept.get("already")
    again = keep_archive_item(ctx, source_session_id=7, source_turn=4, ordinal=0)
    assert again == {"status": "kept", "already": True}
    assert _count(
        "SELECT COUNT(*) FROM attributes WHERE session_id = ? AND key = ?",
        (7, "knowledge.gift"),
    ) == 1


def test_dismiss_does_not_write_the_ledger(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    ctx = _ctx()
    create_entity("Mara", "character", world_id="archive-world")
    write_analyst_archive(
        7,
        4,
        [
            {
                "type": "attribute",
                "entity": "Mara",
                "attribute": "knowledge.gift",
                "new_value": "silver necklace",
                "confidence": 0.2,
            }
        ],
    )
    out = dismiss_archive_item(ctx, source_session_id=7, source_turn=4, ordinal=0)
    assert out["status"] == "dismissed"
    assert _count("SELECT COUNT(*) FROM attributes WHERE session_id = ?", (7,)) == 0
    assert list_archive([(7, 0, 12)], decided_on_session=7) == []


def test_rewind_reopens_the_keep_and_drops_later_items(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    ctx = _ctx(turn=12)
    create_entity("Mara", "character", world_id="archive-world")
    write_analyst_archive(
        7,
        4,
        [
            {
                "type": "attribute",
                "entity": "Mara",
                "attribute": "knowledge.gift",
                "new_value": "silver necklace",
                "confidence": 0.2,
            }
        ],
    )
    write_analyst_archive(
        7,
        11,
        [
            {
                "type": "attribute",
                "entity": "Mara",
                "attribute": "knowledge.later",
                "new_value": "dropped",
                "confidence": 0.2,
            }
        ],
    )
    kept = keep_archive_item(ctx, source_session_id=7, source_turn=4, ordinal=0)
    assert kept["status"] == "kept"
    purge_session_memory_after_turn(7, 10)
    assert _count(
        "SELECT COUNT(*) FROM attributes WHERE session_id = ? AND turn_number > ?",
        (7, 10),
    ) == 0
    assert _count("SELECT COUNT(*) FROM analyst_archive_items WHERE source_turn = ?", (11,)) == 0
    assert _count("SELECT COUNT(*) FROM analyst_archive_items WHERE source_turn = ?", (4,)) == 1
    assert _count("SELECT COUNT(*) FROM analyst_archive_decisions") == 0
    pending = list_archive([(7, 0, 10)], decided_on_session=7)
    assert len(pending) == 1
    assert pending[0]["status"] == "pending"


def test_child_decision_does_not_change_the_parent_row(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    write_analyst_archive(
        1,
        3,
        [
            {
                "type": "attribute",
                "entity": "Mara",
                "attribute": "knowledge.gift",
                "new_value": "silver necklace",
                "confidence": 0.2,
            }
        ],
    )
    from engine.memory.schema import memory_transaction

    with memory_transaction() as db:
        db.execute(
            """
            INSERT INTO analyst_archive_decisions
                (decided_on_session, source_session_id, source_turn, ordinal, status, decided_turn)
            VALUES (2, 1, 3, 0, 'kept', 8)
            """
        )
    parent = list_archive([(1, 0, 20)], decided_on_session=1)
    child = list_archive([(1, 0, 3)], decided_on_session=2)
    assert len(parent) == 1
    assert parent[0]["status"] == "pending"
    assert child == []


def test_regenerate_replaces_that_turns_archive(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    write_analyst_archive(
        7,
        5,
        [
            {"type": "attribute", "entity": "Mara", "attribute": "knowledge.a", "new_value": "one"},
            {"type": "attribute", "entity": "Mara", "attribute": "knowledge.b", "new_value": "two"},
        ],
    )
    from engine.memory.schema import memory_transaction

    with memory_transaction() as db:
        db.execute(
            """
            INSERT INTO analyst_archive_decisions
                (decided_on_session, source_session_id, source_turn, ordinal, status, decided_turn)
            VALUES (7, 7, 3, 0, 'kept', 5)
            """
        )
    purge_session_memory_at_turn(7, 5)
    assert _count("SELECT COUNT(*) FROM analyst_archive_items WHERE source_turn = ?", (5,)) == 0
    assert _count("SELECT COUNT(*) FROM analyst_archive_decisions WHERE decided_turn = ?", (5,)) == 0
    write_analyst_archive(
        7,
        5,
        [{"type": "attribute", "entity": "Mara", "attribute": "knowledge.c", "new_value": "three"}],
    )
    assert _count("SELECT COUNT(*) FROM analyst_archive_items WHERE source_turn = ?", (5,)) == 1


def test_commit_writes_archive_and_sandbox_does_not(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    token = "OVERFLOWTOKEN-necklace"
    changes = []
    for idx, conf in enumerate((0.9, 0.8, 0.7, 0.6, 0.1)):
        changes.append(
            {
                "type": "attribute",
                "entity": "Jordan",
                "attribute": f"knowledge.fact_{idx}",
                "new_value": token if conf == 0.1 else f"kept-{idx}",
                "confidence": conf,
            }
        )

    def _ask(prompt, _system="", **_kwargs):
        if "extract durable world-state deltas" in prompt.lower():
            return json.dumps({"changes": changes}), 0, 0, ""
        return json.dumps({"status": "clean"}), 0, 0, ""

    writes = []
    import engine.memory.archive as archive_mod

    real_write = archive_mod.write_analyst_archive

    def _record(session_id, source_turn, payloads, conn=None):
        writes.append((session_id, source_turn, list(payloads)))
        return real_write(session_id, source_turn, payloads, conn=conn)

    monkeypatch.setattr(archive_mod, "write_analyst_archive", _record)

    sandbox = {
        "memory_session_id": "9",
        "memory_event_id": 9,
        "turn_count": 2,
        "scene": "Shrine",
        "characters": [{"name": "Jordan"}],
        "world": "archive-world",
    }
    out = execute_analyst_pipeline("Jordan mentions five facts.", sandbox, _ask, persist_changes=False)
    assert out.get("status") == "success"
    assert writes == []
    overflow = (out.get("ese_ledger") or {}).get("archive_overflow") or []
    assert len(overflow) == 1
    assert overflow[0]["new_value"] == token

    committed = execute_analyst_pipeline(
        "Jordan mentions five facts.",
        dict(sandbox),
        _ask,
        persist_changes=True,
    )
    assert committed.get("status") == "success"
    assert writes
    assert any(token in json.dumps(payloads) for _sid, _turn, payloads in writes)
    from engine.memory.schema import _connect

    conn = _connect()
    try:
        events = conn.execute("SELECT content, extractions_json FROM events").fetchall()
        blob = " ".join(f"{row['content']} {row['extractions_json']}" for row in events)
    finally:
        conn.close()
    assert token not in blob
    assert _count("SELECT COUNT(*) FROM analyst_archive_items") == 1


def test_persist_without_archive_key_leaves_rows(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    write_analyst_archive(
        7,
        4,
        [{"type": "attribute", "entity": "Mara", "attribute": "knowledge.gift", "new_value": "kept"}],
    )
    persist_applied_ese_ops(
        {"applied_ops": []},
        {"turn_count": 4, "world": "archive-world", "characters": []},
        session_id=7,
        turn_number=4,
    )
    assert _count("SELECT COUNT(*) FROM analyst_archive_items") == 1
    persist_applied_ese_ops(
        {"applied_ops": [], "archive_overflow": []},
        {"turn_count": 4, "world": "archive-world", "characters": []},
        session_id=7,
        turn_number=4,
    )
    assert _count("SELECT COUNT(*) FROM analyst_archive_items") == 0


def test_prompt_sources_do_not_read_the_archive():
    root = Path(__file__).resolve().parents[1]
    scanned = list((root / "engine" / "context" / "prompts").glob("*.py"))
    scanned.append(root / "engine" / "memory" / "retrieval.py")
    for path in scanned:
        text = path.read_text(encoding="utf-8")
        assert "analyst_archive" not in text


def test_secret_and_lore_keep_publish_only_after_the_decision(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    ctx = _ctx()
    create_entity("Mara", "character", world_id="archive-world")
    write_analyst_archive(
        7,
        4,
        [{"type": "secret_discover", "secret_id": "kitchen", "entity": "Mara"}],
    )
    monkeypatch.setattr(
        "engine.analyst.epistemic_context.authored_secret_id_map",
        lambda _context: {"kitchen": "kitchen"},
    )
    import engine.memory.archive as archive_mod

    real_record = archive_mod._record_decision

    def _boom(*_args, **_kwargs):
        raise RuntimeError("decision crashed")

    monkeypatch.setattr("engine.memory.archive._record_decision", _boom)
    with pytest.raises(RuntimeError, match="decision crashed"):
        keep_archive_item(ctx, source_session_id=7, source_turn=4, ordinal=0)
    assert "kitchen" not in (ctx.get("_secret_discoveries") or {})
    assert _count("SELECT COUNT(*) FROM analyst_archive_decisions") == 0

    monkeypatch.setattr("engine.memory.archive._record_decision", real_record)
    kept = keep_archive_item(ctx, source_session_id=7, source_turn=4, ordinal=0)
    assert kept["status"] == "kept"
    assert not kept.get("already")
    assert "Mara" in (ctx.get("_secret_discoveries") or {}).get("kitchen", [])
    assert _count("SELECT COUNT(*) FROM analyst_archive_decisions") == 1
    again = keep_archive_item(ctx, source_session_id=7, source_turn=4, ordinal=0)
    assert again == {"status": "kept", "already": True}
    assert _count("SELECT COUNT(*) FROM analyst_archive_decisions") == 1

    lore_ctx = _ctx()
    write_analyst_archive(
        7,
        5,
        [{"type": "lore_invalidate", "entry_ids": ["lore-1"], "reason": "retconned"}],
    )
    monkeypatch.setattr(
        "engine.analyst.epistemic_context.nce_enabled_entry_id_set",
        lambda _context: {"lore-1"},
    )
    monkeypatch.setattr("engine.memory.archive._record_decision", _boom)
    with pytest.raises(RuntimeError, match="decision crashed"):
        keep_archive_item(lore_ctx, source_session_id=7, source_turn=5, ordinal=0)
    assert "lore-1" not in (lore_ctx.get("nce_muted_entries") or {})

    monkeypatch.setattr("engine.memory.archive._record_decision", real_record)
    lore_kept = keep_archive_item(lore_ctx, source_session_id=7, source_turn=5, ordinal=0)
    assert lore_kept["status"] == "kept"
    assert not lore_kept.get("already")
    assert "lore-1" in (lore_ctx.get("nce_muted_entries") or {})
    lore_again = keep_archive_item(lore_ctx, source_session_id=7, source_turn=5, ordinal=0)
    assert lore_again == {"status": "kept", "already": True}
