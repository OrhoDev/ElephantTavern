"""Entity-linked quote recall over the derived mention index."""

from __future__ import annotations

from types import SimpleNamespace

from engine.memory.entity_aliases import expand_query_with_entity_aliases
from engine.memory.events import log_event, replace_turn_episodic_event
from engine.memory.identity import resolve_memory_event_id
from engine.memory.mentions import collect_known_phrases
from engine.memory.replay import purge_session_memory_after_turn
from engine.memory.retrieval import retrieve_memory_context
from engine.memory.schema import _connect
from engine.memory_store import (
    create_entity,
    delete_session_memory,
    get_active_attributes,
    get_entity_id_by_name,
)
from engine.narration_panels.ledger_commit import commit_narrator_ledger
from engine.narration_panels.ledger_tail import peel_ledger_tail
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


REN_T1 = "Ren Carver oils the lock on the apartment door."
LOCKSMITH_Q = "Ask the locksmith about the apartment."
PLACE_T1 = "The lanterns along Dockside stay lit after rain."
PLACE_Q = "Walk back to the quay."


def _people_ctx(session_key: str, *, world: str = "alias-world", aliases=None, locations=None):
    chars = [
        {"name": "Jordan Reed", "state": {"inventory": []}, "is_player": True, "type": "persona"},
        {"name": "Ren Carver", "state": {"inventory": []}},
    ]
    if aliases:
        chars[1]["aliases"] = list(aliases)
    ctx = {
        "memory_session_id": session_key,
        "world_name": world,
        "turn_count": 8,
        "user_character": "Jordan Reed",
        "state_manager": SimpleNamespace(
            world_name=world,
            items_catalog={},
            locations=list(locations or []),
            characters={"ren": {"name": "Ren Carver", "aliases": list(aliases or [])}},
        ),
        "characters": chars,
        "locations": list(locations or []),
    }
    for name in ("Jordan Reed", "Ren Carver"):
        if not get_entity_id_by_name(name, world_id=world):
            create_entity(name, "character", world_id=world)
    resolve_memory_event_id(ctx)
    return ctx


def _commit_alias(ctx, user: str, narration: str, line: str) -> dict:
    prose, ledger = peel_ledger_tail(
        f"{narration}\n<ledger>\n{line}\n</ledger>",
        roster=ctx["characters"],
    )
    ctx["_turn_user_input"] = user
    ctx["_turn_narration"] = prose
    return commit_narrator_ledger(ctx, ledger)


def _recall_people(ctx, query: str, *, scene=None, current_turn: int = 8):
    expanded = expand_query_with_entity_aliases(query, ctx)
    return retrieve_memory_context(
        expanded,
        session_id=_sid(ctx),
        include_graph=False,
        total_limit=5,
        limit_per_source=5,
        current_turn=current_turn,
        scene_names=scene if scene is not None else ["Jordan Reed", "Ren Carver"],
        allow_embed=False,
        context=ctx,
    )


def test_locksmith_alias_recalls_the_earlier_ren_turn(fresh_db):
    ctx = _people_ctx("save-locksmith")
    sid = _sid(ctx)
    log_event(sid, 1, "turn", REN_T1, witnesses=["Jordan Reed", "Ren Carver"], context=ctx)
    summary = _commit_alias(
        ctx,
        "Who is Ren?",
        "Ren Carver is the locksmith on this street.",
        'fact Ren Carver alias "the locksmith"',
    )
    assert summary["status"] == "applied"
    eid = get_entity_id_by_name("Ren Carver", world_id="alias-world")
    attrs = get_active_attributes(int(eid), session_id=sid)
    assert attrs.get("alias.locksmith") == "the locksmith"
    assert "knowledge.alias" not in attrs
    expanded = expand_query_with_entity_aliases(LOCKSMITH_Q, ctx)
    assert "Ren Carver" in expanded
    hits = _recall_people(ctx, LOCKSMITH_Q)
    quotes = [str(row.get("content") or "") for row in hits]
    assert any(REN_T1 in quote for quote in quotes), hits


def test_authored_card_alias_is_collected_before_a_play_bind(fresh_db):
    ctx = _people_ctx("save-authored", aliases=["Ren", "the bargeman"])
    sid = _sid(ctx)
    phrases = collect_known_phrases(sid, ctx)
    assert "the bargeman" in phrases
    log_event(sid, 1, "turn", REN_T1, witnesses=["Jordan Reed", "Ren Carver"], context=ctx)
    expanded = expand_query_with_entity_aliases("Find the bargeman.", ctx)
    assert "Ren Carver" in expanded
    hits = _recall_people(ctx, "Find the bargeman.")
    quotes = [str(row.get("content") or "") for row in hits]
    assert any(REN_T1 in quote for quote in quotes), hits


def test_place_alias_wakes_the_canonical_place_name(fresh_db):
    locations = [{"name": "Dockside", "aliases": ["the harbour"]}]
    ctx = _people_ctx("save-place", locations=locations)
    ctx["scene"] = "Dockside"
    sid = _sid(ctx)
    create_entity("Dockside", "location", world_id="alias-world")
    log_event(sid, 1, "turn", PLACE_T1, witnesses=["Jordan Reed", "Ren Carver"], context=ctx)
    summary = _commit_alias(
        ctx,
        "Where are we?",
        "Dockside is the quay the boats use.",
        'fact "Dockside" alias "the quay"',
    )
    assert summary["status"] == "applied"
    eid = get_entity_id_by_name("Dockside", world_id="alias-world")
    attrs = get_active_attributes(int(eid), session_id=sid)
    assert attrs.get("alias.quay") == "the quay"
    expanded = expand_query_with_entity_aliases(PLACE_Q, ctx)
    assert "Dockside" in expanded
    hits = _recall_people(ctx, PLACE_Q)
    quotes = [str(row.get("content") or "") for row in hits]
    assert any(PLACE_T1 in quote for quote in quotes), hits


def test_other_save_and_character_dm_do_not_see_the_person_alias(fresh_db):
    world = _people_ctx("save-world-alias")
    other = _people_ctx("save-other-alias")
    dm = _people_ctx("save-dm-alias", world="dm_sandbox")
    dm["memory_isolated"] = True
    dm["chat_mode"] = "character_dm"
    log_event(_sid(world), 1, "turn", REN_T1, witnesses=["Jordan Reed", "Ren Carver"], context=world)
    _commit_alias(
        world,
        "Who is Ren?",
        "Ren Carver is the locksmith on this street.",
        'fact Ren Carver alias "the locksmith"',
    )
    log_event(_sid(other), 1, "turn", REN_T1, witnesses=["Jordan Reed", "Ren Carver"], context=other)
    log_event(_sid(dm), 1, "turn", REN_T1, witnesses=["Jordan Reed", "Ren Carver"], context=dm)

    world_expanded = expand_query_with_entity_aliases(LOCKSMITH_Q, world)
    other_expanded = expand_query_with_entity_aliases(LOCKSMITH_Q, other)
    dm_expanded = expand_query_with_entity_aliases(LOCKSMITH_Q, dm)
    assert "Ren Carver" in world_expanded
    assert "Ren Carver" not in other_expanded
    assert "Ren Carver" not in dm_expanded

    world_hits = _recall_people(world, LOCKSMITH_Q)
    other_hits = _recall_people(other, LOCKSMITH_Q)
    dm_hits = retrieve_memory_context(
        dm_expanded,
        session_id=_sid(dm),
        include_graph=False,
        total_limit=5,
        current_turn=8,
        scene_names=["Jordan Reed", "Ren Carver"],
        allow_embed=False,
        context=dm,
    )
    assert any(REN_T1 in str(row.get("content") or "") for row in world_hits)
    assert all(
        int(row.get("session_id") or 0) == _sid(world)
        for row in world_hits
        if row.get("session_id") is not None
    )
    assert all(
        int(row.get("session_id") or 0) == _sid(other)
        for row in other_hits
        if row.get("session_id") is not None
    )
    assert all(
        int(row.get("session_id") or 0) == _sid(dm)
        for row in dm_hits
        if row.get("session_id") is not None
    )


def test_unique_pairing_binds_when_the_ledger_is_none(fresh_db):
    ctx = _people_ctx("save-bind-none")
    sid = _sid(ctx)
    log_event(sid, 1, "turn", REN_T1, witnesses=["Jordan Reed", "Ren Carver"], context=ctx)
    summary = _commit_alias(
        ctx,
        "Who is Ren?",
        "Ren Carver is the locksmith on this street.",
        "none",
    )
    assert summary["status"] == "none", summary
    eid = get_entity_id_by_name("Ren Carver", world_id="alias-world")
    attrs = get_active_attributes(int(eid), session_id=sid)
    assert attrs.get("alias.locksmith") == "locksmith"
    assert "knowledge.alias" not in attrs
    expanded = expand_query_with_entity_aliases(LOCKSMITH_Q, ctx)
    assert "Ren Carver" in expanded
    hits = _recall_people(ctx, LOCKSMITH_Q)
    quotes = [str(row.get("content") or "") for row in hits]
    assert any(REN_T1 in quote for quote in quotes), hits


def test_job_line_also_writes_the_unique_alias(fresh_db):
    ctx = _people_ctx("save-job-alias")
    sid = _sid(ctx)
    summary = _commit_alias(
        ctx,
        "What do you do?",
        "He says he is a locksmith.",
        'fact Ren Carver job "locksmith"',
    )
    assert summary["status"] == "applied", summary
    eid = get_entity_id_by_name("Ren Carver", world_id="alias-world")
    attrs = get_active_attributes(int(eid), session_id=sid)
    assert attrs.get("knowledge.job") == "locksmith"
    assert attrs.get("alias.locksmith") == "the locksmith"


def test_two_named_people_do_not_bind_a_title(fresh_db):
    ctx = _people_ctx("save-two-hosts")
    sid = _sid(ctx)
    _commit_alias(
        ctx,
        "Who is here?",
        "Jordan Reed and Ren Carver meet the locksmith.",
        "none",
    )
    eid = get_entity_id_by_name("Ren Carver", world_id="alias-world")
    attrs = get_active_attributes(int(eid), session_id=sid)
    assert "alias.locksmith" not in attrs


def test_unpaired_title_does_not_bind(fresh_db):
    ctx = _people_ctx("save-unpaired")
    sid = _sid(ctx)
    _commit_alias(
        ctx,
        "Ask the locksmith about the apartment.",
        "Ren Carver nods.",
        "none",
    )
    eid = get_entity_id_by_name("Ren Carver", world_id="alias-world")
    attrs = get_active_attributes(int(eid), session_id=sid)
    assert "alias.locksmith" not in attrs


def test_place_pairing_binds_when_the_ledger_is_none(fresh_db):
    locations = [{"name": "Dockside"}]
    ctx = _people_ctx("save-place-bind", locations=locations)
    ctx["scene"] = "Dockside"
    sid = _sid(ctx)
    create_entity("Dockside", "location", world_id="alias-world")
    summary = _commit_alias(
        ctx,
        "Where are we?",
        "Dockside is the quay the boats use.",
        "none",
    )
    assert summary["status"] == "none", summary
    eid = get_entity_id_by_name("Dockside", world_id="alias-world")
    attrs = get_active_attributes(int(eid), session_id=sid)
    assert attrs.get("alias.quay") == "quay"


def test_other_save_does_not_see_a_beat_bind(fresh_db):
    world = _people_ctx("save-bind-world")
    other = _people_ctx("save-bind-other")
    dm = _people_ctx("save-bind-dm", world="dm_sandbox")
    dm["memory_isolated"] = True
    dm["chat_mode"] = "character_dm"
    _commit_alias(
        world,
        "Who is Ren?",
        "Ren Carver is the locksmith on this street.",
        "none",
    )
    assert "Ren Carver" in expand_query_with_entity_aliases(LOCKSMITH_Q, world)
    assert "Ren Carver" not in expand_query_with_entity_aliases(LOCKSMITH_Q, other)
    assert "Ren Carver" not in expand_query_with_entity_aliases(LOCKSMITH_Q, dm)
