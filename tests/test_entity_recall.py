"""Entity-linked quote recall over the derived mention index."""

from __future__ import annotations

from types import SimpleNamespace

from engine.memory.events import log_event, replace_turn_episodic_event
from engine.memory.identity import resolve_memory_event_id
from engine.memory.replay import purge_session_memory_after_turn
from engine.memory.retrieval import retrieve_memory_context
from engine.memory.schema import _connect
from engine.memory_store import delete_session_memory
from engine.story_objects import (
    ensure_item_card,
    expand_query_with_aliases,
    set_card_fact,
)


T1 = "I have this silver necklace for my sister."
T4 = "Turns out it's actually gold."
T18 = "Here, take this, it's a gift."
WITNESSES = ["Ren", "Sera"]


def _ctx(session_key: str, *, world: str = "card-world"):
    return {
        "memory_session_id": session_key,
        "world_name": world,
        "turn_count": 18,
        "state_manager": SimpleNamespace(
            world_name=world,
            items_catalog={"necklace": {"id": "necklace", "name": "Sister gift"}},
        ),
        "characters": [
            {"name": name, "state": {"inventory": []}}
            for name in ("Ren", "Sera")
        ],
    }


def _sid(ctx) -> int:
    return int(resolve_memory_event_id(ctx))


def _mention_count(session_id: int) -> int:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM event_mentions WHERE session_id = ?",
            (int(session_id),),
        ).fetchone()
        return int(row["n"] or 0)
    finally:
        conn.close()


def _bind_necklace(ctx) -> None:
    eid = ensure_item_card(ctx, slug="necklace", label="Sister gift", catalog_id="necklace")
    set_card_fact(ctx, eid, "alias.gift", "the gift", turn_number=4)
    set_card_fact(ctx, eid, "material", "gold", turn_number=4)


def _recall(ctx, query: str, *, scene=None, current_turn: int = 18):
    expanded = expand_query_with_aliases(query, ctx)
    return retrieve_memory_context(
        expanded,
        session_id=_sid(ctx),
        include_graph=False,
        total_limit=5,
        limit_per_source=5,
        current_turn=current_turn,
        scene_names=scene if scene is not None else ["Ren", "Sera"],
        allow_embed=False,
        context=ctx,
    )


def test_gift_query_returns_the_necklace_turn(fresh_db):
    ctx = _ctx("save-recall")
    sid = _sid(ctx)
    log_event(sid, 1, "turn", T1, witnesses=WITNESSES, context=ctx)
    log_event(sid, 4, "turn", T4, witnesses=WITNESSES, context=ctx)
    for turn in (2, 3, 5, 6, 7):
        log_event(
            sid,
            turn,
            "turn",
            f"The weather at the market tavern stayed damp number {turn}.",
            witnesses=WITNESSES,
            context=ctx,
        )
    _bind_necklace(ctx)
    hits = _recall(ctx, T18)
    quotes = [str(row.get("content") or "") for row in hits]
    assert any(T1 in quote for quote in quotes), hits
    assert any(T4 in quote for quote in quotes), hits


def test_private_necklace_turn_stays_off_the_shared_scene(fresh_db):
    ctx = _ctx("save-private")
    sid = _sid(ctx)
    log_event(sid, 1, "turn", T1, witnesses=["Ren"], context=ctx)
    _bind_necklace(ctx)
    hits = _recall(ctx, T18, scene=["Ren", "Sera"])
    quotes = [str(row.get("content") or "") for row in hits]
    assert all(T1 not in quote for quote in quotes)


def test_other_save_and_character_dm_do_not_see_the_necklace(fresh_db):
    world = _ctx("save-world")
    other = _ctx("save-other")
    dm = _ctx("save-dm", world="dm_sandbox")
    dm["memory_isolated"] = True
    dm["chat_mode"] = "character_dm"
    log_event(_sid(world), 1, "turn", T1, witnesses=WITNESSES, context=world)
    _bind_necklace(world)
    _bind_necklace(other)
    log_event(_sid(dm), 1, "turn", T1, witnesses=["Nyx", "Jordan"], context=dm)
    _bind_necklace(dm)

    other_hits = _recall(other, T18)
    assert all(T1 not in str(row.get("content") or "") for row in other_hits)

    dm_hits = retrieve_memory_context(
        expand_query_with_aliases(T18, dm),
        session_id=_sid(dm),
        include_graph=False,
        total_limit=5,
        current_turn=18,
        scene_names=["Nyx", "Jordan"],
        allow_embed=False,
        context=dm,
    )
    world_hits = _recall(world, T18)
    assert any(T1 in str(row.get("content") or "") for row in world_hits)
    assert all(
        int(row.get("session_id") or 0) == _sid(dm)
        for row in dm_hits
        if row.get("session_id") is not None
    )
    assert all(
        int(row.get("session_id") or 0) == _sid(world)
        for row in world_hits
        if row.get("session_id") is not None
    )


def test_replace_rewind_and_delete_drop_mention_rows(fresh_db):
    ctx = _ctx("save-clean")
    sid = _sid(ctx)
    log_event(sid, 1, "turn", T1, witnesses=WITNESSES, context=ctx)
    log_event(sid, 4, "turn", "Turns out the necklace is gold.", witnesses=WITNESSES, context=ctx)
    _bind_necklace(ctx)
    assert _mention_count(sid) > 0

    replace_turn_episodic_event(
        sid,
        4,
        "The rain kept on.",
        witnesses=WITNESSES,
        context=ctx,
    )
    conn = _connect()
    try:
        leftover = conn.execute(
            """
            SELECT COUNT(*) AS n FROM event_mentions
            WHERE session_id = ? AND turn_number = 4 AND entity_key = 'necklace'
            """,
            (sid,),
        ).fetchone()["n"]
    finally:
        conn.close()
    assert leftover == 0

    purge_session_memory_after_turn(sid, 1)
    conn = _connect()
    try:
        later = conn.execute(
            "SELECT COUNT(*) AS n FROM event_mentions WHERE session_id = ? AND turn_number > 1",
            (sid,),
        ).fetchone()["n"]
    finally:
        conn.close()
    assert later == 0

    delete_session_memory("save-clean", ctx)
    assert _mention_count(sid) == 0
