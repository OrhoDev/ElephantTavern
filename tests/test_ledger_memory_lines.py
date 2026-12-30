"""Narrator ledger lines that carry memory: new props, promises, facts."""

from __future__ import annotations

from types import SimpleNamespace

from engine.director.promises import open_commitments, session_commitments_list
from engine.memory.identity import ensure_memory_event_id
from engine.memory_store import create_entity, get_active_attributes, get_entity_id_by_name
from engine.narration_panels.ledger_commit import commit_narrator_ledger
import pytest

from engine.analyst.validate_ops import ValidateCtx, dispatch_validate
from engine.narration_panels.ledger_coverage import (
    ledger_needs_analyst,
    unrecorded_sentences,
)
from engine.narration_panels.ledger_tail import peel_ledger_tail
from engine.story_objects import load_cards, render_story_objects_block

WORLD = "ledger-world"
ROSTER = ["Jordan Reed", "Ren Carver"]


def _ctx(turn: int = 3) -> dict:
    ctx = {
        "memory_session_id": "ledger-save",
        "world_name": WORLD,
        "state_manager": SimpleNamespace(world_name=WORLD, items_catalog={}),
        "turn_count": turn,
        "systems": {"inventory": True},
        "user_character": "Jordan Reed",
        "characters": [
            {
                "name": n,
                "state": {"inventory": []},
                **({"is_player": True, "type": "persona"} if n == "Jordan Reed" else {}),
            }
            for n in ROSTER
        ],
    }
    for name in ROSTER:
        if not get_entity_id_by_name(name, world_id=WORLD):
            create_entity(name, "character", world_id=WORLD)
    ensure_memory_event_id(ctx)
    return ctx


def _commit(ctx: dict, user: str, narration: str, *lines: str) -> dict:
    block = "\n".join(lines)
    prose, ledger = peel_ledger_tail(
        f"{narration}\n<ledger>\n{block}\n</ledger>", roster=ctx["characters"]
    )
    ctx["_turn_user_input"] = user
    ctx["_turn_narration"] = prose
    return commit_narrator_ledger(ctx, ledger)


def _pocket(ctx: dict, name: str) -> list:
    char = next(c for c in ctx["characters"] if c["name"] == name)
    return [str(i.get("id")) for i in char["state"]["inventory"]]


def _card(ctx: dict, label: str) -> dict:
    return next(c for c in load_cards(ctx) if c["label"].lower() == label.lower())


def test_quoted_item_is_minted_and_handed_over(fresh_db):
    ctx = _ctx()
    summary = _commit(
        ctx,
        "Ren, take this silver compass.",
        "Ren Carver closes his hand around the compass.",
        'item Jordan Reed "silver compass" drop',
        'item Ren Carver "silver compass" take',
    )
    assert summary["status"] == "applied"
    assert _pocket(ctx, "Ren Carver") == ["session-silver-compass"]
    assert _card(ctx, "Silver Compass")["holder"] == "Ren Carver"

    later = _ctx(turn=9)
    later["characters"] = ctx["characters"]
    later["session_items"] = ctx["session_items"]
    back = _commit(
        later,
        "I ask for the silver compass back.",
        "Ren Carver hands the silver compass over.",
        'item Ren Carver "silver compass" drop',
        'item Jordan Reed "silver compass" take',
    )
    assert back["status"] == "applied"
    assert _pocket(later, "Ren Carver") == []
    assert _card(later, "Silver Compass")["holder"] == "Jordan Reed"
    assert len(load_cards(later)) == 1


def test_six_changes_in_one_beat_all_land(fresh_db):
    ctx = _ctx()
    summary = _commit(
        ctx,
        "Ren, take the rope, the lamp and the map. The rope is hemp, the lamp is "
        "brass and the map is vellum.",
        "Ren Carver gathers them up.",
        'item Ren Carver "rope" take',
        'item Ren Carver "lamp" take',
        'item Ren Carver "map" take',
        'fact "rope" material "hemp"',
        'fact "lamp" material "brass"',
        'fact "map" material "vellum"',
    )
    assert summary["applied"] == 6, summary
    assert len(_pocket(ctx, "Ren Carver")) == 3
    block = render_story_objects_block(ctx, "rope lamp map", current_turn=3)
    assert all(word in block for word in ("hemp", "brass", "vellum"))


def _missed(fresh_ctx: dict, user: str, *lines: str) -> list:
    summary = _commit(fresh_ctx, user, "Ren Carver listens.", *lines)
    return unrecorded_sentences(
        user, "Ren Carver listens.", summary["clues"], saved=summary.get("committed")
    )


def test_each_change_needs_its_own_line(fresh_db):
    said = "I give Ren the silver compass. Turns out the spare key is bone."
    compass = 'item Ren Carver "silver compass" take'
    key = 'fact "spare key" material "bone"'
    assert _missed(_ctx(), said, compass, key) == []
    # Coverage can still see the unrecorded correction. A closed ledger does
    # not reopen the Analyst for that sentence.
    assert _missed(_ctx(turn=4), said, compass) == ["Turns out the spare key is bone."]


def test_one_shared_promise_does_not_cover_a_correction(fresh_db):
    said = (
        "I promise to bring back the brass lantern. "
        "Turns out the spare key is brass."
    )
    assert _missed(
        _ctx(), said,
        'promise Jordan Reed Ren Carver "bring back the brass lantern"',
    ) == ["Turns out the spare key is brass."]


def test_promise_repeated_from_earlier_counts_as_recorded(fresh_db):
    ctx = _ctx()
    said = "I promise to bring back the brass lantern."
    line = 'promise Jordan Reed Ren Carver "bring back the brass lantern"'
    assert _missed(ctx, said, line) == []
    assert _missed(ctx, said, line) == []


def test_promise_echo_is_covered_once_the_oath_is_saved(fresh_db):
    ctx = _ctx()
    said = "I promise to bring back the brass lantern."
    line = 'promise Jordan Reed Ren Carver "bring back the brass lantern"'
    summary = _commit(ctx, said, "Ren Carver nods.", line)
    missed = unrecorded_sentences(
        said,
        '<Ren Carver>That\'s a promise with a clock on it.</>',
        summary["clues"],
        saved=summary["committed"],
    )
    assert missed == []


def test_lied_echo_is_covered_once_the_fact_is_saved(fresh_db):
    ctx = _ctx()
    said = "Wait. Turns out the spare key is bone, not brass. The locksmith lied."
    summary = _commit(ctx, said, "Ren Carver frowns.", 'fact "spare key" material "bone"')
    missed = unrecorded_sentences(
        said,
        "<Ren Carver>So the locksmith lied to your face.</>",
        summary["clues"],
        saved=summary["committed"],
    )
    assert missed == []


def test_handing_echo_is_covered_once_the_take_is_saved(fresh_db):
    ctx = _ctx()
    said = "Ren, take this. This silver compass is a gift from my sister."
    summary = _commit(
        ctx, said, "Ren Carver takes it.", 'item Ren Carver "silver compass" take'
    )
    missed = unrecorded_sentences(
        said,
        "<Ren Carver>You're handing me something that's hers.</>",
        summary["clues"],
        saved=summary["committed"],
    )
    assert missed == []


def test_gift_player_line_without_a_take_still_misses():
    missed = unrecorded_sentences(
        "Ren, take this. This silver compass is a gift from my sister.",
        "Ren Carver waits.",
        [],
    )
    assert missed


def test_description_alone_does_not_call_the_analyst():
    narration = (
        "The old wood took the weight with a creak. "
        "<Ren Carver>You owe me one.</> \u201cI trust you,\u201d she said."
    )
    assert unrecorded_sentences("I sit down.", narration, []) == [
        "You owe me one.",
        "I trust you,",
    ]


def test_thing_that_is_only_mentioned_is_not_put_in_a_pocket(fresh_db):
    # Without an item line, looking at a key does not mint one.
    ctx = _ctx()
    summary = _commit(
        ctx,
        "I look around.",
        "The bone key sits beside a plate. Ren Carver takes a breath and nods.",
        "none",
    )
    assert "bone" not in " ".join(_pocket(ctx, "Jordan Reed") + _pocket(ctx, "Ren Carver"))
    assert summary["status"] in {"none", "dropped", "applied"}
    assert load_cards(ctx) == []


def test_hand_over_told_with_a_pronoun_still_creates_the_item(fresh_db):
    ctx = _ctx()
    summary = _commit(
        ctx,
        "I wait.",
        "The brass whistle catches the light. Ren Carver picks it up.",
        'item Ren Carver "brass whistle" take',
    )
    assert summary["status"] == "applied"
    assert _pocket(ctx, "Ren Carver") == ["session-brass-whistle"]


def test_only_lines_that_lose_something_count_as_lost(fresh_db):
    ctx = _ctx()
    gift = _commit(
        ctx,
        "Ren, take this silver compass.",
        "Ren Carver takes it.",
        'item Ren Carver "silver compass" take',
        'item Jordan Reed "silver compass" drop',
    )
    assert gift["lost"] == 0, gift

    said = "I promise to bring back the brass lantern. The spare key is bone."
    lines = (
        'promise Jordan Reed Ren Carver "bring back the brass lantern"',
        'fact "spare key" material "bone"',
    )
    assert _commit(ctx, said, "Ren Carver nods.", *lines)["lost"] == 0
    assert _commit(ctx, said, "Ren Carver nods.", *lines)["lost"] == 0

    # Character facts and ledger bonds are trusted once tagged. A take of a
    # never-named crown still counts as lost for the analyst callback.
    tagged = _commit(
        ctx,
        "What did you do before?",
        "Ren Carver drove barges.",
        'fact Ren Carver job "bargeman"',
        "rel Ren Carver Jordan Reed trusts",
    )
    assert tagged["applied"] >= 2, tagged
    assert tagged["lost"] == 0, tagged

    crown = _commit(
        ctx,
        "I look around.",
        "Dust motes hang in the light.",
        'item Ren Carver "golden crown" take',
    )
    assert crown["lost"] == 1, crown
    assert ledger_needs_analyst({"closed": True}, signal="stable_turn", missed=[], lost=1)

    # A closed none with nothing refused still skips the analyst.
    quiet = _commit(ctx, "I sit down and listen to the rain.", "Rain ticks on the glass.", "none")
    assert quiet["lost"] == 0, quiet
    assert ledger_needs_analyst(
        {"closed": True, "explicit_none": True},
        signal="stable_turn",
        missed=[],
        lost=quiet["lost"],
    ) is False


def test_a_name_may_stand_in_for_i_or_my(fresh_db):
    ctx = _ctx()
    summary = _commit(
        ctx,
        "Keep the door locked while I am gone. My sister gave me this.",
        "Ren Carver nods.",
        'promise Ren Carver Jordan Reed "keep the door locked while Jordan is gone"',
        'fact "door" origin "gift from Jordan\'s sister"',
    )
    assert summary["applied"] == 2, summary
    assert summary["lost"] == 0, summary


def test_embellished_fact_value_is_kept(fresh_db):
    ctx = _ctx()
    summary = _commit(
        ctx,
        "Wait. Turns out the spare key is bone, not brass. The locksmith lied.",
        "Ren Carver frowns.",
        'fact "spare key" material "bone, not brass as the locksmith claimed"',
    )
    assert summary["applied"] >= 1, summary
    assert summary["lost"] == 0, summary
    assert any(
        str(c.get("label") or "").lower().find("key") >= 0 for c in load_cards(ctx)
    ), load_cards(ctx)


def test_empty_ledger_does_not_mint_from_the_player_line(fresh_db):
    ctx = _ctx()
    ctx["_turn_user_input"] = (
        "Wait. Turns out the spare key is bone, not brass. The locksmith lied."
    )
    ctx["_turn_narration"] = "Ren Carver goes still."
    summary = commit_narrator_ledger(
        ctx, {"rows": [], "rejected_form": 0, "explicit_none": False}
    )
    assert summary["applied"] == 0, summary
    assert load_cards(ctx) == []


def test_ledger_trust_bond_commits(fresh_db):
    ctx = _ctx()
    summary = _commit(
        ctx,
        "I trust you with this.",
        "Ren Carver meets Jordan's eyes.",
        "rel Jordan Reed Ren Carver trusts",
    )
    assert summary["applied"] >= 1, summary
    assert summary["lost"] == 0, summary


def test_one_shared_word_does_not_mint_a_different_key(fresh_db):
    ctx = _ctx()
    summary = _commit(
        ctx,
        "I promise Ren I will bring back the brass lantern.",
        "The key hangs by the door. Ren Carver nods.",
        'item Ren Carver "storeroom key" take',
    )
    assert summary["lost"] == 1, summary
    assert _pocket(ctx, "Ren Carver") == []
    assert load_cards(ctx) == []


def test_fact_on_a_card_this_turn_did_not_name_is_refused(fresh_db):
    ctx = _ctx()
    planted = _commit(
        ctx,
        "Ren, take this storeroom key.",
        "Ren Carver takes the storeroom key.",
        'item Ren Carver "storeroom key" take',
    )
    assert planted["applied"] == 1, planted
    ctx["turn_count"] = 4
    summary = _commit(
        ctx,
        "Wait. Turns out the spare key is bone, not brass. The locksmith lied.",
        "Ren Carver frowns at the spare key.",
        'fact "storeroom key" material "bone"',
    )
    assert summary["applied"] == 0, summary
    assert summary["lost"] == 1, summary
    assert ledger_needs_analyst(
        {"closed": True}, signal="stable_turn", missed=[], lost=summary["lost"]
    )
    spare = _commit(
        ctx,
        "Wait. Turns out the spare key is bone, not brass. The locksmith lied.",
        "Ren Carver frowns at the spare key.",
        'fact "spare key" material "bone"',
    )
    assert spare["applied"] == 1, spare


def test_refused_fact_counts_as_lost_and_can_call_analyst(fresh_db):
    ctx = _ctx()
    summary = _commit(
        ctx,
        "Ren, what did you do before this? Tell me one true thing about yourself.",
        "Ren Carver says he was a lamp-maker's apprentice.",
        'fact "lamp-maker\'s apprenticeship" job "apprentice"',
    )
    assert summary["applied"] == 0, summary
    assert summary["lost"] == 1, summary
    assert ledger_needs_analyst(
        {"closed": True}, signal="material_cue", missed=[], lost=summary["lost"]
    )


def test_promise_needs_the_words_this_beat_used(fresh_db):
    ctx = _ctx()
    summary = _commit(
        ctx,
        "I promise Ren I will bring back the brass lantern.",
        "Ren Carver nods.",
        'promise Jordan Reed Ren Carver "burn the brass hall"',
    )
    assert summary["status"] == "dropped"
    assert session_commitments_list(ctx) == []


def test_item_nobody_named_this_turn_is_refused(fresh_db):
    ctx = _ctx()
    summary = _commit(
        ctx,
        "I look around.",
        "Rain ticks on the glass.",
        'item Ren Carver "golden crown" take',
        'item Ren Carver "key" take',
    )
    assert summary["status"] == "dropped"
    assert _pocket(ctx, "Ren Carver") == []
    assert load_cards(ctx) == []


def test_promise_opens_and_closes(fresh_db):
    ctx = _ctx()
    summary = _commit(
        ctx,
        "I promise Ren I will bring back the brass lantern.",
        "Ren Carver nods.",
        'promise Jordan Reed Ren Carver "bring back the brass lantern"',
    )
    assert summary["status"] == "applied"
    rows = session_commitments_list(ctx)
    assert [(r["who"], r["with"], r["status"]) for r in rows] == [
        ("Jordan Reed", "Ren Carver", "open")
    ]

    # Said again in the same words: still one promise.
    _commit(
        ctx,
        "I will bring back the brass lantern.",
        "Ren Carver shrugs.",
        'promise Jordan Reed Ren Carver "bring back the brass lantern"',
    )
    assert len(session_commitments_list(ctx)) == 1

    closed = _commit(
        ctx,
        "Here is your lantern.",
        "Ren Carver takes it.",
        'promise Jordan Reed Ren Carver "bring back the brass lantern" kept',
    )
    assert closed["status"] == "applied"
    assert session_commitments_list(ctx)[0]["status"] == "kept"


def test_invented_promise_is_refused(fresh_db):
    ctx = _ctx()
    summary = _commit(
        ctx,
        "I look at the window.",
        "Ren Carver says nothing.",
        'promise Jordan Reed Ren Carver "marry him in spring"',
    )
    assert summary["status"] == "dropped"
    assert session_commitments_list(ctx) == []


def test_corrected_fact_keeps_the_earlier_value(fresh_db):
    ctx = _ctx(turn=2)
    first = _commit(
        ctx,
        "I check the spare key.",
        "The spare key is brass.",
        'fact "spare key" material "brass"',
    )
    assert first["status"] == "applied"
    ctx["turn_count"] = 3
    _commit(
        ctx,
        "Turns out the spare key is bone.",
        "The locksmith lied about the spare key.",
        'fact "spare key" material bone',
    )
    block = render_story_objects_block(ctx, "What is the spare key made of?", current_turn=40)
    assert "bone" in block and "brass before that" in block


def test_character_alias_writes_session_alias_not_knowledge(fresh_db):
    ctx = _ctx()
    summary = _commit(
        ctx,
        "Who is Ren?",
        "Ren Carver is the locksmith on this street.",
        'fact Ren Carver alias "the locksmith"',
    )
    assert summary["status"] == "applied"
    eid = get_entity_id_by_name("Ren Carver", world_id=WORLD)
    attrs = get_active_attributes(int(eid), session_id=ensure_memory_event_id(ctx))
    assert attrs.get("alias.locksmith") == "the locksmith"
    assert "knowledge.alias" not in attrs
    assert load_cards(ctx) == []


def test_bare_this_and_another_roster_name_are_refused_as_aliases(fresh_db):
    ctx = _ctx()
    refused_this = _commit(
        ctx,
        "Who is Ren?",
        "Ren Carver waits by the door.",
        'fact Ren Carver alias "this"',
    )
    refused_name = _commit(
        ctx,
        "Who is Ren?",
        "Ren Carver waits by the door.",
        'fact Ren Carver alias "Jordan Reed"',
    )
    eid = get_entity_id_by_name("Ren Carver", world_id=WORLD)
    attrs = get_active_attributes(int(eid), session_id=ensure_memory_event_id(ctx))
    assert refused_this["status"] != "applied" or "alias.this" not in attrs
    assert "alias.jordan-reed" not in attrs
    assert "knowledge.alias" not in attrs
    assert refused_name["refused"] >= 1 or refused_name["status"] != "applied"


def test_fact_about_a_person_and_a_thing_detail(fresh_db):
    ctx = _ctx()
    summary = _commit(
        ctx,
        "What do you do, Ren? And what is that ledger book?",
        "Ren Carver says he is a locksmith. The ledger book has a red cover.",
        'fact Ren Carver job "locksmith"',
        'fact "ledger book" cover "red"',
    )
    assert summary["status"] == "applied"
    eid = get_entity_id_by_name("Ren Carver", world_id=WORLD)
    attrs = get_active_attributes(int(eid), session_id=ensure_memory_event_id(ctx))
    assert attrs.get("knowledge.job") == "locksmith"
    assert attrs.get("alias.locksmith") == "the locksmith"
    block = render_story_objects_block(ctx, "I open the ledger book.", current_turn=40)
    assert "cover: red" in block


def test_fact_with_an_unsaid_value_is_kept_when_subject_is_named(fresh_db):
    # Narrator-tagged facts are trusted on the subject; values are not regex-matched.
    ctx = _ctx()
    summary = _commit(
        ctx,
        "I check the spare key.",
        "The spare key sits on the hook.",
        'fact "spare key" material "obsidian"',
    )
    assert summary["status"] == "applied"
    assert any("key" in str(c.get("label") or "").lower() for c in load_cards(ctx))


def test_curly_quotes_parse():
    _, ledger = peel_ledger_tail(
        "<ledger>\nfact \u201cspare key\u201d material \u201cbone\u201d\n</ledger>",
        roster=ROSTER,
    )
    assert ledger["rows"] == [{
        "kind": "fact",
        "subject": "spare key",
        "topic": "material",
        "value": "bone",
        "character": False,
    }]


def test_copied_template_lines_write_nothing(fresh_db):
    ctx = _ctx()
    _commit(
        ctx,
        "I wait.",
        "Nothing moves.",
        'item Name "rope" take',
        'promise Name Name "mend the sail"',
        'fact "rope" colour "red"',
    )
    # "Name" is not a roster person; rope was never said this turn.
    assert _pocket(ctx, "Jordan Reed") == [] and _pocket(ctx, "Ren Carver") == []
    assert not any(c.get("label") == "rope" for c in load_cards(ctx))
    assert load_cards(ctx) == []
    assert session_commitments_list(ctx) == []


def test_promise_written_with_to_before_the_second_name():
    for line in (
        'promise Jordan Reed ToRen Carver "bring back the lantern"',
        'promise Jordan Reed to Ren Carver "bring back the lantern"',
    ):
        _, ledger = peel_ledger_tail(f"<ledger>\n{line}\n</ledger>", roster=ROSTER)
        assert ledger["rows"][0]["to"] == "Ren Carver", line


def test_narrator_is_told_to_close_every_reply_with_the_block():
    from engine.narration_panels.tagged_prose import compose_tagged_prose_output_contract

    contract = compose_tagged_prose_output_contract(
        [{"name": "Ren Carver"}], player_name="Jordan Reed"
    )
    assert "Every reply ends with one <ledger>" in contract
    assert 'item Ren Carver "silver compass" take' in contract
    assert 'fact "spare key" material "bone"' in contract
    assert 'fact "spare key" alias "the bone key"' in contract
    assert "<ledger>\nnone\n</ledger>" in contract
    assert 'item Name "rope"' not in contract


@pytest.mark.parametrize(
    ("user", "narration", "holder", "committed"),
    [
        # Both seen live: an NPC picks it up and the player gets it.
        ("Tell me.", "They picked up the towel from the tap and folded it.", "Jordan Reed", False),
        ("I sit down.", "Jordan sat. They picked up the towel and set it in the sink.", "Jordan Reed", False),
        ("Tell me.", "They picked up the towel from the tap.", "Ren Carver", True),
        ("Ren, take this towel.", "Ren Carver nods.", "Jordan Reed", False),
        ("I pick up the towel.", "Ren Carver watches.", "Jordan Reed", True),
        ("Well?", "Ren Carver presses the towel into your hands.", "Jordan Reed", True),
        ("Give me that towel.", "Ren Carver nods.", "Jordan Reed", True),
        ("Well?", "The towel hangs on the tap.", "Jordan Reed", False),
    ],
)
def test_analyst_item_has_to_reach_the_one_who_gets_it(fresh_db, user, narration, holder, committed):
    ctx = _ctx()
    ctx["user_character"] = "Jordan Reed"
    ctx["characters"][0]["is_player"] = True
    ctx["_turn_user_input"] = user
    ctx["_turn_narration"] = narration
    results: list = []
    dispatch_validate(
        ValidateCtx(
            ext={"type": "attribute", "entity": holder, "attribute": "inventory.towel",
                 "new_value": True, "confidence": 1.0},
            idx=0,
            results=results,
            context=ctx,
            persist_changes=True,
            dm_firewall=None,
            world_id="ledger-world",
            agenda_allowlist=set(),
            char_entities={
                get_entity_id_by_name(c["name"], world_id="ledger-world"): c["name"]
                for c in ctx["characters"]
            },
            session_id=None,
            turn_number=1,
            turn_witnesses=[],
            validation_status_for=lambda _i, _e: "clean",
            message=f"{user}\n{narration}",
            target_entities={
                get_entity_id_by_name(c["name"], world_id="ledger-world"): c["name"]
                for c in ctx["characters"]
            },
            db_state={},
            place_names=set(),
            resolve_offcast_arrival_location=lambda *a, **k: None,
        ),
        "attribute",
    )
    assert bool(results[0].get("committed")) is committed, results[0]


def test_player_named_metal_prop_binds_when_the_ledger_is_none(fresh_db):
    from engine.story_objects import load_cards

    ctx = _ctx(turn=1)
    summary = _commit(
        ctx,
        "I show Ren the silver necklace I brought for my sister.",
        "Jordan lifts the silver necklace from the small box.",
        "none",
    )
    assert summary["status"] == "none", summary
    cards = load_cards(ctx)
    assert len(cards) == 1, cards
    assert cards[0]["label"].lower() == "silver necklace"
    assert str((cards[0].get("attrs") or {}).get("material", {}).get("value") or "") == "silver"

    later = _ctx(turn=4)
    later["memory_session_id"] = ctx["memory_session_id"]
    later["characters"] = ctx["characters"]
    correction = _commit(
        later,
        "Wait. Turns out the necklace is actually gold.",
        "Ren says the necklace isn't silver after all, it's gold.",
        "none",
    )
    assert correction["status"] == "none", correction
    cards = load_cards(later)
    assert len(cards) == 1, cards
    assert cards[0]["label"].lower() == "gold necklace"
    assert "silver necklace" in [alias.lower() for alias in cards[0]["aliases"]]
    assert str((cards[0].get("attrs") or {}).get("material", {}).get("value") or "") == "gold"


def test_short_subject_updates_the_longer_card(fresh_db):
    from engine.story_objects import ensure_item_card

    ctx = _ctx(turn=4)
    ensure_item_card(ctx, slug="silver-necklace", label="silver necklace")
    summary = _commit(
        ctx,
        "Wait. Turns out the necklace is actually gold.",
        "Ren Carver looks at the necklace.",
        'fact "necklace" colour "gold"',
    )
    assert summary["applied"] >= 1, summary
    cards = load_cards(ctx)
    assert len(cards) == 1, cards
    assert cards[0]["label"].lower() == "gold necklace"
    assert "silver necklace" in [alias.lower() for alias in cards[0]["aliases"]]
    assert str((cards[0].get("attrs") or {}).get("material", {}).get("value") or "") == "gold"


def test_metal_colour_writes_card_material(fresh_db):
    from engine.story_objects import ensure_item_card

    ctx = _ctx(turn=4)
    ensure_item_card(ctx, slug="necklace", label="necklace")
    summary = _commit(
        ctx,
        "Wait. Turns out the necklace is actually gold.",
        "Ren Carver looks at the necklace.",
        'fact "necklace" colour "gold"',
    )
    assert summary["applied"] >= 1, summary
    card = _card(ctx, "necklace")
    assert str((card.get("attrs") or {}).get("material", {}).get("value") or "") == "gold"


def test_gift_take_binds_alias_and_reuses_the_card(fresh_db):
    from engine.story_objects import ensure_item_card, expand_query_with_aliases

    ctx = _ctx(turn=18)
    ensure_item_card(ctx, slug="necklace", label="necklace")
    summary = _commit(
        ctx,
        "Ren, here, take this, it's a gift.",
        "Ren Carver takes the necklace.",
        'item Ren Carver "necklace" take',
        'item Jordan Reed "necklace" drop',
    )
    assert summary["applied"] >= 1, summary
    cards = load_cards(ctx)
    assert len(cards) == 1, cards
    assert "the gift" in cards[0]["aliases"]
    expanded = expand_query_with_aliases("Here, take this, it's a gift.", ctx)
    assert "necklace" in expanded.lower()


def test_alias_fact_binds_an_existing_card(fresh_db):
    from engine.story_objects import ensure_item_card

    ctx = _ctx(turn=18)
    ensure_item_card(ctx, slug="necklace", label="sister gift", catalog_id="necklace")
    summary = _commit(
        ctx,
        "Here, take this, the gift.",
        "Ren Carver holds out the gift.",
        'fact "sister gift" alias "the gift"',
    )
    assert summary["status"] == "applied", summary
    card = _card(ctx, "sister gift")
    assert "the gift" in card["aliases"]
    assert any(
        str(row.get("attribute") or "").startswith("alias.")
        for row in summary.get("committed") or []
    )


def test_alias_fact_does_not_mint_from_take_this(fresh_db):
    ctx = _ctx()
    summary = _commit(
        ctx,
        "take this",
        "Ren Carver waits.",
        'fact "this" alias "the gift"',
    )
    assert summary["applied"] == 0, summary
    assert load_cards(ctx) == []


def test_closed_gift_ledger_without_a_bind_needs_analyst(fresh_db):
    from engine.narration_panels.ledger_coverage import ledger_bound_prop, prop_bind_cue

    ctx = _ctx()
    said = "Ren, take this. This silver compass is a gift from my sister."
    summary = _commit(
        ctx,
        said,
        "Ren Carver takes the silver compass.",
        'item Ren Carver "silver compass" take',
    )
    assert summary["applied"] >= 1, summary
    assert prop_bind_cue(said, "Ren Carver takes the silver compass.")
    assert ledger_bound_prop(summary.get("committed") or []) is False
    assert ledger_needs_analyst(
        {"closed": True},
        signal="material_cue",
        missed=[],
        lost=summary["lost"],
        prop_unbound=True,
    )


def test_closed_ledger_that_wrote_the_alias_skips_analyst(fresh_db):
    from engine.narration_panels.ledger_coverage import ledger_bound_prop
    from engine.story_objects import ensure_item_card

    ctx = _ctx(turn=18)
    ensure_item_card(ctx, slug="necklace", label="sister gift", catalog_id="necklace")
    summary = _commit(
        ctx,
        "Here, take this, the gift.",
        "Ren Carver holds out the gift.",
        'fact "sister gift" alias "the gift"',
    )
    assert ledger_bound_prop(summary.get("committed") or []) is True
    assert ledger_needs_analyst(
        {"closed": True},
        signal="material_cue",
        missed=[],
        lost=summary["lost"],
        prop_unbound=False,
    ) is False


def _open(ctx: dict) -> list:
    return [row["what"] for row in open_commitments(ctx)]


def test_a_new_plan_drops_the_old_promise(fresh_db):
    ctx = _ctx()
    old = "if the alarms go, meet in pump room six after the shutters are down"
    _commit(ctx, "Where do we meet?", f'Ren Carver says, "{old}."', f'promise Ren Carver Jordan Reed "{old}"')
    assert _open(ctx) == [old]
    ctx["turn_count"] = 90
    done = _commit(
        ctx,
        "Pump room six is flooded, forget that. If the alarms go off, meet at the seed vault.",
        "Ren Carver nods. Seed vault, then.",
        f'promise Ren Carver Jordan Reed "{old}" dropped',
        'promise Ren Carver Jordan Reed "if the alarms go off, meet at the seed vault"',
    )
    assert done["status"] == "applied"
    assert _open(ctx) == ["if the alarms go off, meet at the seed vault"]
    assert {r["what"]: r["status"] for r in session_commitments_list(ctx)}[old] == "dropped"


def test_closing_promises_leaves_room_for_new_ones(fresh_db):
    ctx = _ctx()
    old = ["mend the net", "sweep the cellar", "feed the grey cat"]
    for what in old:
        _commit(ctx, f"I will {what}.", "Ren Carver nods.", f'promise Jordan Reed Ren Carver "{what}"')
    assert _open(ctx) == old
    _commit(
        ctx,
        "All three chores are done. I will paint the gate.",
        "Ren Carver laughs.",
        *[f'promise Jordan Reed Ren Carver "{what}" kept' for what in old],
        'promise Jordan Reed Ren Carver "paint the gate"',
    )
    assert _open(ctx) == ["paint the gate"]


def test_a_closing_line_needs_a_promise_that_is_open(fresh_db):
    ctx = _ctx()
    _commit(ctx, "I will mend the net.", "Ren Carver nods.", 'promise Jordan Reed Ren Carver "mend the net"')
    _commit(ctx, "I wait.", "Ren Carver waits.", 'promise Jordan Reed Ren Carver "burn the mill" dropped')
    _commit(ctx, "I wait.", "Ren Carver waits.", 'promise Ren Carver Jordan Reed "mend the net" dropped')
    assert _open(ctx) == ["mend the net"]


def test_the_example_of_a_new_name_cannot_become_story(fresh_db):
    ctx = _ctx()
    _commit(ctx, "Who runs the tannery?", "Ren Carver says Widow Sarn runs the tannery.", 'fact "Old Tess" job "keeps the ferry"', 'fact "Widow Sarn" job "runs the tannery"')
    names = {card["label"] for card in load_cards(ctx)}
    assert "Widow Sarn" in names and "Old Tess" not in names
