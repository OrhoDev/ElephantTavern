"""Live relations.memo is selected and injected into social / relations blocks."""

from engine.context import _build_active_relations_block, _build_scene_social_map
from engine.memory_store import (
    create_entity,
    get_active_relations,
    normalize_memory_event_id,
    set_relation,
)

MEMO = "A well-meaning prairie transplant who talks too much, but at least he bought the river-mint tea."


def _ctx(session_id, characters, user_character="jordan"):
    return {
        "user_character": user_character,
        "memory_session_id": session_id,
        "characters": characters,
        "scene": "Kitchen",
        "state_manager": type("SM", (), {"world_name": "test", "config": {}})(),
    }


def test_get_active_relations_includes_memo():
    sid = normalize_memory_event_id("memo-select")
    ren = create_entity("Ren Carver", "character", world_id="test")
    jordan = create_entity("Jordan Reed", "character", world_id="test")
    set_relation(
        ren,
        "tolerates",
        jordan,
        strength=0.7,
        valence="complex",
        memo=MEMO,
        session_id=sid,
    )
    rels = get_active_relations(sid)
    assert rels
    assert any(str(r.get("memo") or "") == MEMO for r in rels)


def test_social_map_and_relations_block_render_memo():
    sid = normalize_memory_event_id("memo-prompt")
    ren = create_entity("Ren Carver", "character", world_id="test")
    jordan = create_entity("Jordan Reed", "character", world_id="test")
    set_relation(
        ren,
        "tolerates",
        jordan,
        strength=0.7,
        valence="complex",
        memo=MEMO,
        session_id=sid,
    )
    chars = [
        {
            "name": "Jordan Reed",
            "character_id": "jordan",
            "state": {"relationships": {"Ren Carver": "Roommate"}},
        },
        {
            "name": "Ren Carver",
            "character_id": "ren",
            "state": {"relationships": {"Jordan Reed": "Roommate / Handler"}},
        },
    ]
    ctx = _ctx(sid, chars)
    smap = _build_scene_social_map(ctx)
    assert MEMO in smap
    assert "Roommate / Handler" not in smap
    rel_block = _build_active_relations_block(ctx)
    assert MEMO not in rel_block
    assert "No off-scene relations tracked." in rel_block
