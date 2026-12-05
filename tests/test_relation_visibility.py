"""Relation visibility is an audience, withheld from shared prompts."""

from engine.context.prompts.blocks import _build_active_relations_block, _build_scene_social_map
from engine.context.prompts.decision import build_decision_prompt
from engine.memory_store import create_entity, ensure_schema, get_active_relations, set_relation
from engine.pipeline.dpr import _applied_ops_signal_combat
from engine.relation_visibility import relations_for_character


SECRET = "Ren hides a one-sided crush."
MUTUAL = "Ren and Jordan both know they are uneasy."
PUBLIC = "Ren and Jordan are openly wary."


def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "vis.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()


def _people():
    world = "vis-world"
    return (
        create_entity("Ren Carver", "character", world_id=world),
        create_entity("Jordan Reed", "character", world_id=world),
        create_entity("Guild Officer Kesh", "character", world_id=world),
    )


def _ctx(session_id):
    return {
        "user_character": "jack",
        "memory_session_id": session_id,
        "memory_event_id": int(session_id) if str(session_id).isdigit() else None,
        "scene": "Kitchen",
        "characters": [
            {"name": "Jordan Reed", "character_id": "jack", "is_player": True, "state": {"relationships": {}}},
            {"name": "Ren Carver", "character_id": "kim", "state": {"relationships": {}}},
            {"name": "Guild Officer Kesh", "character_id": "maki", "state": {"relationships": {}}},
        ],
        "state_manager": type("SM", (), {"world_name": "vis-world", "config": {}})(),
        "history": [],
        "turn_count": 2,
    }


def test_shared_prompts_hide_edges_the_player_is_not_audience_of(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    sid = 11
    kim, jack, _maki = _people()
    set_relation(kim, "adores", _maki, memo=SECRET, session_id=sid, visibility="secret")
    set_relation(kim, "avoids", jack, memo=MUTUAL, session_id=sid, visibility="acknowledged")
    set_relation(_maki, "rivals", jack, memo=PUBLIC, session_id=sid, visibility="public")
    ctx = _ctx(sid)
    social = _build_scene_social_map(ctx)
    offscene = _build_active_relations_block(ctx)
    prompt = build_decision_prompt(ctx, "What now?")
    assert SECRET not in social
    assert SECRET not in offscene
    kim_at = prompt.find("## Ren Carver")
    maki_at = prompt.find("## Guild Officer Kesh")
    assert kim_at != -1 and maki_at != -1
    if kim_at < maki_at:
        ren_slice = prompt[kim_at:maki_at]
        kesh_slice = prompt[maki_at:]
    else:
        kesh_slice = prompt[maki_at:kim_at]
        ren_slice = prompt[kim_at:]
    assert SECRET in ren_slice
    assert SECRET not in kesh_slice
    assert MUTUAL in social
    assert PUBLIC in social


def test_character_read_follows_the_audience(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    sid = 12
    kim, jack, maki = _people()
    set_relation(kim, "adores", maki, memo=SECRET, session_id=sid, visibility="secret")
    set_relation(kim, "trusts", jack, memo=MUTUAL, session_id=sid, visibility="acknowledged")
    rows = get_active_relations(sid)
    kim_c = {"name": "Ren Carver", "character_id": "kim"}
    jack_c = {"name": "Jordan Reed", "character_id": "jack", "is_player": True}
    maki_c = {"name": "Guild Officer Kesh", "character_id": "maki"}
    kim_memos = {row.get("memo") for row in relations_for_character(rows, kim_c)}
    jack_memos = {row.get("memo") for row in relations_for_character(rows, jack_c)}
    maki_memos = {row.get("memo") for row in relations_for_character(rows, maki_c)}
    assert SECRET in kim_memos
    assert SECRET not in jack_memos
    assert SECRET not in maki_memos
    assert MUTUAL in kim_memos and MUTUAL in jack_memos
    assert MUTUAL not in maki_memos


def test_rewrite_without_visibility_keeps_the_audience(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    sid = 13
    kim, jack, _maki = _people()
    set_relation(kim, "adores", jack, memo=SECRET, strength=0.4, session_id=sid, visibility="secret")
    set_relation(kim, "adores", jack, memo=SECRET, strength=0.6, session_id=sid)
    rows = [row for row in get_active_relations(sid) if row.get("predicate") == "adores"]
    assert len(rows) == 1
    assert rows[0]["visibility"] == "secret"
    assert float(rows[0]["strength"]) == 0.6


def test_widening_visibility_moves_the_edge_into_the_shared_map(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    sid = 14
    kim, _jack, maki = _people()
    set_relation(kim, "adores", maki, memo=SECRET, session_id=sid, visibility="secret")
    ctx = _ctx(sid)
    from engine.private_knowledge import narrator_private_knowledge

    assert SECRET not in _build_scene_social_map(ctx)
    assert SECRET not in narrator_private_knowledge(ctx)
    set_relation(kim, "adores", maki, memo=SECRET, session_id=sid, visibility="public")
    assert SECRET in _build_scene_social_map(ctx)
    assert SECRET not in narrator_private_knowledge(ctx)


def test_source_turn_stamps_the_write_and_survives_a_quiet_update(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    sid = 15
    kim, jack, _maki = _people()
    set_relation(kim, "trusts", jack, memo=MUTUAL, session_id=sid, source_turn=18)
    rows = [row for row in get_active_relations(sid) if row.get("predicate") == "trusts"]
    assert rows[0]["source_turn"] == 18
    set_relation(kim, "trusts", jack, memo=MUTUAL, strength=0.7, session_id=sid)
    rows = [row for row in get_active_relations(sid) if row.get("predicate") == "trusts"]
    assert rows[0]["source_turn"] == 18
    set_relation(kim, "trusts", jack, memo=MUTUAL, session_id=sid, source_turn=30)
    rows = [row for row in get_active_relations(sid) if row.get("predicate") == "trusts"]
    assert rows[0]["source_turn"] == 30


def test_only_a_public_hostile_edge_signals_combat():
    secret = {"type": "relation", "valence": "negative", "visibility": "secret"}
    mutual = {"type": "relation", "valence": "negative", "visibility": "acknowledged"}
    public = {"type": "relation", "valence": "negative", "visibility": "public"}
    omitted = {"type": "relation", "valence": "negative"}
    assert _applied_ops_signal_combat([secret], {}) is False
    assert _applied_ops_signal_combat([mutual], {}) is False
    assert _applied_ops_signal_combat([public], {}) is True
    assert _applied_ops_signal_combat([omitted], {}) is True
