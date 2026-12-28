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
        "user_character": "jordan",
        "memory_session_id": session_id,
        "memory_event_id": int(session_id) if str(session_id).isdigit() else None,
        "scene": "Kitchen",
        "characters": [
            {"name": "Jordan Reed", "character_id": "jordan", "is_player": True, "state": {"relationships": {}}},
            {"name": "Ren Carver", "character_id": "ren", "state": {"relationships": {}}},
            {"name": "Guild Officer Kesh", "character_id": "guild_officer_kesh", "state": {"relationships": {}}},
        ],
        "state_manager": type("SM", (), {"world_name": "vis-world", "config": {}})(),
        "history": [],
        "turn_count": 2,
    }


def test_shared_prompts_hide_edges_the_player_is_not_audience_of(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    sid = 11
    ren, jordan, _guild_officer_kesh = _people()
    set_relation(ren, "adores", _guild_officer_kesh, memo=SECRET, session_id=sid, visibility="secret")
    set_relation(ren, "avoids", jordan, memo=MUTUAL, session_id=sid, visibility="acknowledged")
    set_relation(_guild_officer_kesh, "rivals", jordan, memo=PUBLIC, session_id=sid, visibility="public")
    ctx = _ctx(sid)
    social = _build_scene_social_map(ctx)
    offscene = _build_active_relations_block(ctx)
    prompt = build_decision_prompt(ctx, "What now?")
    assert SECRET not in social
    assert SECRET not in offscene
    assert "## Ren Carver" in prompt and "## Guild Officer Kesh" in prompt
    # One call plans both NPCs, so Ren's memo is not in the prompt Kesh is planned from.
    assert SECRET not in prompt
    assert "Only this person knows" not in prompt
    assert MUTUAL in social
    assert PUBLIC in social


def test_a_full_pocket_does_not_push_relationships_out_of_the_prompt(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    sid = 12
    ren, jordan, _kesh = _people()
    mira = create_entity("Mira Ashford", "character", world_id="vis-world")
    for i in range(14):
        item = create_entity(f"s{sid}:prop-{i}", "item", world_id="vis-world")
        set_relation(jordan, "holds", item, strength=1.0, session_id=sid)
    set_relation(ren, "fears", mira, strength=0.4, session_id=sid)
    offscene = _build_active_relations_block(_ctx(sid))
    assert "fears" in offscene
    assert f"s{sid}:" not in offscene


def test_solo_npc_intent_keeps_own_memo_and_shared_call_hides_it(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    sid = 16
    ren, _jordan, _guild_officer_kesh = _people()
    set_relation(ren, "adores", _guild_officer_kesh, memo=SECRET, session_id=sid, visibility="secret")
    body = "Ren keeps the cinder stairwell key"
    ctx = _ctx(sid)
    for char in ctx["characters"]:
        if char["name"] == "Ren Carver":
            char["secrets"] = [{"id": "stair", "body": body, "audiences": ["Ren Carver"]}]
    shared = build_decision_prompt(ctx, "What now?")
    assert "## Ren Carver" in shared and "## Guild Officer Kesh" in shared
    assert SECRET not in shared
    assert body not in shared
    ctx["characters"] = [c for c in ctx["characters"] if c["name"] != "Guild Officer Kesh"]
    solo = build_decision_prompt(ctx, "What now?")
    assert "## Ren Carver" in solo
    assert "## Guild Officer Kesh" not in solo
    assert SECRET in solo
    assert body in solo


def test_character_read_follows_the_audience(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    sid = 12
    ren, jordan, guild_officer_kesh = _people()
    set_relation(ren, "adores", guild_officer_kesh, memo=SECRET, session_id=sid, visibility="secret")
    set_relation(ren, "trusts", jordan, memo=MUTUAL, session_id=sid, visibility="acknowledged")
    rows = get_active_relations(sid)
    ren_c = {"name": "Ren Carver", "character_id": "ren"}
    jordan_c = {"name": "Jordan Reed", "character_id": "jordan", "is_player": True}
    guild_officer_kesh_c = {"name": "Guild Officer Kesh", "character_id": "guild_officer_kesh"}
    ren_memos = {row.get("memo") for row in relations_for_character(rows, ren_c)}
    jordan_memos = {row.get("memo") for row in relations_for_character(rows, jordan_c)}
    guild_officer_kesh_memos = {row.get("memo") for row in relations_for_character(rows, guild_officer_kesh_c)}
    assert SECRET in ren_memos
    assert SECRET not in jordan_memos
    assert SECRET not in guild_officer_kesh_memos
    assert MUTUAL in ren_memos and MUTUAL in jordan_memos
    assert MUTUAL not in guild_officer_kesh_memos


def test_rewrite_without_visibility_keeps_the_audience(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    sid = 13
    ren, jordan, _guild_officer_kesh = _people()
    set_relation(ren, "adores", jordan, memo=SECRET, strength=0.4, session_id=sid, visibility="secret")
    set_relation(ren, "adores", jordan, memo=SECRET, strength=0.6, session_id=sid)
    rows = [row for row in get_active_relations(sid) if row.get("predicate") == "adores"]
    assert len(rows) == 1
    assert rows[0]["visibility"] == "secret"
    assert float(rows[0]["strength"]) == 0.6


def test_widening_visibility_moves_the_edge_into_the_shared_map(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    sid = 14
    ren, _jordan, guild_officer_kesh = _people()
    set_relation(ren, "adores", guild_officer_kesh, memo=SECRET, session_id=sid, visibility="secret")
    ctx = _ctx(sid)
    from engine.private_knowledge import narrator_private_knowledge

    assert SECRET not in _build_scene_social_map(ctx)
    assert SECRET not in narrator_private_knowledge(ctx)
    set_relation(ren, "adores", guild_officer_kesh, memo=SECRET, session_id=sid, visibility="public")
    assert SECRET in _build_scene_social_map(ctx)
    assert SECRET not in narrator_private_knowledge(ctx)


def test_source_turn_stamps_the_write_and_survives_a_quiet_update(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    sid = 15
    ren, jordan, _guild_officer_kesh = _people()
    set_relation(ren, "trusts", jordan, memo=MUTUAL, session_id=sid, source_turn=18)
    rows = [row for row in get_active_relations(sid) if row.get("predicate") == "trusts"]
    assert rows[0]["source_turn"] == 18
    set_relation(ren, "trusts", jordan, memo=MUTUAL, strength=0.7, session_id=sid)
    rows = [row for row in get_active_relations(sid) if row.get("predicate") == "trusts"]
    assert rows[0]["source_turn"] == 18
    set_relation(ren, "trusts", jordan, memo=MUTUAL, session_id=sid, source_turn=30)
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
