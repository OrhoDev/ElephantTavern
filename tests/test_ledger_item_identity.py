"""One thing has one identity, and a fact lands on the person it names.

Every case is ordinary play that once lost, duplicated, or misfiled something.
"""

from types import SimpleNamespace

import pytest

from engine.director.promises import session_commitments_list
from engine.memory.identity import ensure_memory_event_id
from engine.memory_store import (
    create_entity,
    get_active_attributes,
    get_active_relations,
    get_entity_id_by_name,
)
from engine.narration_panels.ledger_commit import commit_narrator_ledger
from engine.narration_panels.ledger_tail import peel_ledger_tail
from engine.presence.carried import apply_carried_sheet, remember_departure
from engine.story_objects import load_cards

WORLD = "identity-world"
JORDAN, REN = "Jordan Reed", "Ren Carver"


def _ctx(names=(JORDAN, REN), pockets=None, catalog=None):
    ctx = {
        "memory_session_id": "save-identity",
        "world_name": WORLD,
        "state_manager": SimpleNamespace(world_name=WORLD, items_catalog=catalog or {}),
        "turn_count": 1,
        "systems": {"inventory": True},
        "user_character": names[0],
        "characters": [
            {
                "name": n,
                "state": {"inventory": [dict(i) for i in (pockets or {}).get(n, [])]},
                **({"is_player": True, "type": "persona"} if n == names[0] else {}),
            }
            for n in names
        ],
    }
    for name in names:
        if not get_entity_id_by_name(name, world_id=WORLD):
            create_entity(name, "character", world_id=WORLD)
    ensure_memory_event_id(ctx)
    return ctx


def _turn(ctx, user, narration, *lines):
    ctx["turn_count"] += 1
    prose, ledger = peel_ledger_tail(
        narration + "\n<ledger>\n" + "\n".join(lines) + "\n</ledger>", roster=ctx["characters"]
    )
    ctx["_turn_user_input"], ctx["_turn_narration"] = user, prose
    return commit_narrator_ledger(ctx, ledger)


def _pocket(ctx, name):
    char = next(c for c in ctx["characters"] if c["name"] == name)
    return {i["name"]: i.get("qty", 1) for i in char["state"]["inventory"]}


def _cards(ctx):
    return {c["label"]: c["holder"] for c in load_cards(ctx)}


def _take(ctx, item):
    _turn(ctx, f"I take the {item} from the bench.", f"Jordan pockets the {item}.",
          f'item {JORDAN} "{item}" take')


def _hand_over(item):
    return f'item {REN} "{item}" take', f'item {JORDAN} "{item}" drop'


@pytest.mark.parametrize(
    ("item", "user", "narration"),
    [
        ("rusted key", "I hand Ren the rusted key.", "Ren Carver takes the rusted key."),
        ("silver compass", "I hand Ren the compass.", "Ren Carver takes the compass."),
        ("silver compass", "I toss Ren the silver compass.", "Ren Carver catches it."),
        ("silver compass", "I slide it across the table.", "Ren Carver nods."),
        ("brass lamp", "I leave the brass lamp with Ren.", "Ren Carver nods."),
        ("traveler's cloak", "I hand Ren the traveler's cloak.", "Ren Carver takes it."),
        ("café menu", "I hand Ren the café menu.", "Ren Carver takes it."),
    ],
)
@pytest.mark.parametrize("order", [1, -1])
def test_a_hand_over_never_loses_the_thing(fresh_db, item, user, narration, order):
    ctx = _ctx()
    _take(ctx, item)
    assert len(_pocket(ctx, JORDAN)) == 1
    _turn(ctx, user, narration, *_hand_over(item)[::order])
    assert _pocket(ctx, JORDAN) == {}
    assert len(_pocket(ctx, REN)) == 1
    assert list(_cards(ctx).values()) == [REN]


def test_item_names_keep_their_letters(fresh_db):
    ctx = _ctx()
    for item in ("traveler's cloak", "épée", "меч", "ключ"):
        _take(ctx, item)
    assert _pocket(ctx, JORDAN) == {"Traveler's Cloak": 1, "Épée": 1, "Меч": 1, "Ключ": 1}
    assert len(_cards(ctx)) == 4


def test_a_short_named_thing_can_be_thrown_away(fresh_db):
    ctx = _ctx()
    _take(ctx, "rusted key")
    _turn(ctx, "I drop the rusted key down the well.", "It is gone.",
          f'item {JORDAN} "rusted key" drop')
    assert _pocket(ctx, JORDAN) == {}


def test_a_drop_copied_from_an_old_block_is_refused_and_counted(fresh_db):
    ctx = _ctx()
    _take(ctx, "rusted key")
    out = _turn(ctx, "I look at the sky.", "Clouds.", f'item {JORDAN} "rusted key" drop')
    assert _pocket(ctx, JORDAN) == {"Rusted Key": 1}
    assert out["lost"] == 1


def test_one_thing_is_not_in_two_pockets_when_only_the_take_is_written(fresh_db):
    ctx = _ctx()
    _take(ctx, "silver compass")
    _turn(ctx, "I give Ren the silver compass.", "Ren Carver takes the silver compass.",
          f'item {REN} "silver compass" take')
    assert (_pocket(ctx, JORDAN), _pocket(ctx, REN)) == ({}, {"Silver Compass": 1})


def _leave(ctx, name):
    gone = next(c for c in ctx["characters"] if c["name"] == name)
    ctx["characters"].remove(gone)
    remember_departure(ctx, gone)


def _come_back(ctx, name):
    char = {"name": name, "state": {"inventory": []}}
    ctx["characters"].append(char)
    apply_carried_sheet(ctx, char)


def test_a_thing_taken_back_from_somebody_away_leaves_their_pocket(fresh_db):
    ctx = _ctx()
    _take(ctx, "brass compass")
    _turn(ctx, "I hand Ren the brass compass.", "Ren Carver takes it.", *_hand_over("brass compass"))
    _leave(ctx, REN)
    _turn(ctx, "I need the brass compass back. I put the brass compass in my coat.",
          "Jordan's coat closed over it.", f'item {JORDAN} "brass compass" take')
    assert _pocket(ctx, JORDAN) == {"Brass Compass": 1}
    _come_back(ctx, REN)
    assert _pocket(ctx, REN) == {}
    assert _cards(ctx) == {"Brass Compass": JORDAN}


def test_a_common_item_stays_with_somebody_away(fresh_db):
    mask = {"id": "ash-mask", "name": "Ash Mask", "qty": 1}
    ctx = _ctx(pockets={REN: [mask]}, catalog={"ash-mask": dict(mask)})
    _leave(ctx, REN)
    _turn(ctx, "I take the ash mask from the shelf.", "Jordan pockets the ash mask.",
          f'item {JORDAN} "ash mask" take')
    _come_back(ctx, REN)
    assert (_pocket(ctx, JORDAN), _pocket(ctx, REN)) == ({"Ash Mask": 1}, {"Ash Mask": 1})


def test_taking_a_common_item_leaves_another_persons_alone(fresh_db):
    mask = {"id": "ash-mask", "name": "Ash Mask", "qty": 1}
    ctx = _ctx(pockets={JORDAN: [mask]}, catalog={"ash-mask": dict(mask)})
    _turn(ctx, "I wait.", "Ren Carver takes the ash mask from the shelf.",
          f'item {REN} "ash mask" take')
    assert (_pocket(ctx, JORDAN), _pocket(ctx, REN)) == ({"Ash Mask": 1}, {"Ash Mask": 1})


@pytest.mark.parametrize(
    ("said", "left", "got"),
    [("a salt vial", 4, 1), ("the salt vial", 4, 1), ("two salt vials", 3, 2),
     ("all the salt vials", 0, 5), ("the salt vials", 0, 5)],
)
def test_giving_some_of_a_stack_keeps_the_rest(fresh_db, said, left, got):
    vial = {"id": "salt-vial", "name": "Salt Vial"}
    ctx = _ctx(pockets={JORDAN: [{**vial, "qty": 5}]}, catalog={"salt-vial": vial})
    _turn(ctx, f"I give Ren {said}.", "Ren Carver nods.", *_hand_over("salt vial"))
    assert _pocket(ctx, JORDAN).get("Salt Vial", 0) == left
    assert _pocket(ctx, REN) == {"Salt Vial": got}


def test_a_necklace_that_turned_out_to_be_gold_is_still_one_necklace(fresh_db):
    ctx = _ctx()
    _take(ctx, "silver necklace")
    _turn(ctx, "Turns out the necklace is gold.", "The tarnish on the silver necklace rubs off.",
          'fact "silver necklace" material "gold"')
    _turn(ctx, "I give Ren the gold necklace.", "Ren Carver takes the gold necklace.",
          *_hand_over("gold necklace"))
    assert _pocket(ctx, JORDAN) == {}
    assert len(_pocket(ctx, REN)) == 1
    assert _cards(ctx) == {"Gold Necklace": REN}


@pytest.mark.parametrize(
    ("user", "line", "label"),
    [
        ("Actually, the necklace is gold, not silver.", 'fact "silver necklace" material "gold"', "Gold Necklace"),
        ("Actually, the necklace is gold, not silver.", "none", "Gold Necklace"),
        ("Actually it's a gold necklace. I thought it was silver.", "none", "Gold Necklace"),
        ("Turns out the necklace isn't gold.", "none", "Silver Necklace"),
    ],
)
def test_a_correction_is_not_read_backwards(fresh_db, user, line, label):
    ctx = _ctx()
    _take(ctx, "silver necklace")
    _turn(ctx, user, "Ren Carver squints at the necklace.", line)
    assert list(_cards(ctx)) == [label]


@pytest.mark.parametrize(("mine", "theirs"), [("letter", "letter opener"), ("silver key", "gold key")])
def test_two_things_keep_two_cards(fresh_db, mine, theirs):
    ctx = _ctx()
    _take(ctx, mine)
    _turn(ctx, "I wait.", f"Ren Carver takes the {theirs}.", f'item {REN} "{theirs}" take')
    assert _cards(ctx) == {mine.title(): JORDAN, theirs.title(): REN}


def test_an_item_outside_every_catalog_can_be_handed_over(fresh_db):
    ctx = _ctx(pockets={JORDAN: [{"id": "silver_compass", "name": "Silver Compass", "qty": 1}]})
    _turn(ctx, "I give Ren the silver compass.", "Ren Carver takes the silver compass.",
          *_hand_over("silver compass"))
    assert (_pocket(ctx, JORDAN), _pocket(ctx, REN)) == ({}, {"Silver Compass": 1})


def test_the_oldest_of_many_items_still_works(fresh_db):
    ctx = _ctx()
    for n in range(52):
        _take(ctx, f"carved token{chr(97 + n // 26)}{chr(97 + n % 26)}")
    _turn(ctx, "I give Ren the carved tokenaa.", "Ren Carver takes the carved tokenaa.",
          *_hand_over("carved tokenaa")[::-1])
    assert len(_pocket(ctx, JORDAN)) == 51
    assert list(_pocket(ctx, REN)) == ["Carved Tokenaa"]


@pytest.mark.parametrize("names", [(JORDAN, "Ren", "Renata"), (JORDAN, "Renata", "Ren")])
def test_a_name_inside_another_name_is_not_that_person(fresh_db, names):
    ctx = _ctx(names)
    _turn(ctx, "I listen to Renata.", "Renata says she was a baker, and that she trusts Jordan.",
          'fact Renata job "baker"', f"rel Renata {JORDAN} trusts")
    sid = ensure_memory_event_id(ctx)
    for name, job in (("Renata", "baker"), ("Ren", None)):
        attrs = get_active_attributes(get_entity_id_by_name(name, world_id=WORLD), session_id=sid)
        assert attrs.get("knowledge.job") == job
    rels = get_active_relations(ctx["memory_session_id"], ctx)
    assert [(r["subject"], r["predicate"]) for r in rels] == [("Renata", "trusts")]


def test_a_first_name_is_the_person_and_not_a_new_thing(fresh_db):
    ctx = _ctx()
    _turn(ctx, "What do you do?", "Ren is a locksmith.", 'fact Ren job "locksmith"')
    sid = ensure_memory_event_id(ctx)
    attrs = get_active_attributes(get_entity_id_by_name(REN, world_id=WORLD), session_id=sid)
    assert attrs.get("knowledge.job") == "locksmith"
    assert load_cards(ctx) == []


def test_a_job_that_mentions_a_thing_stays_with_the_person(fresh_db):
    ctx = _ctx()
    _take(ctx, "harbor map")
    _turn(ctx, "I listen to Ren.", "Ren Carver is a map maker from the harbor.",
          f'fact {REN} job "map maker"', f'fact {REN} home "harbor"')
    sid = ensure_memory_event_id(ctx)
    attrs = get_active_attributes(get_entity_id_by_name(REN, world_id=WORLD), session_id=sid)
    assert (attrs.get("knowledge.job"), attrs.get("knowledge.home")) == ("map maker", "harbor")


def test_two_promises_between_the_same_people_are_both_kept(fresh_db):
    ctx = _ctx()
    wordings = [
        "bring back the brass lantern", "bring back the silver compass",
        "meet at the mill", "meet at the old chapel by the river",
    ]
    for what in wordings:
        _turn(ctx, "I listen.", f"Ren Carver promises to {what}.", f'promise {REN} {JORDAN} "{what}"')
    assert [r["what"] for r in session_commitments_list(ctx)] == wordings
    _turn(ctx, "Thanks.", "Ren Carver hands over the compass.",
          f'promise {REN} {JORDAN} "bring back the silver compass" kept')
    assert [r["status"] for r in session_commitments_list(ctx)] == ["open", "kept", "open", "open"]


def test_the_ninth_open_promise_does_not_erase_the_first(fresh_db):
    from engine.director.stage import build_social_stage

    ctx = _ctx()
    towns = "ashton bromley corwen dunmore elgin fairford grimsby halton ilford".split()
    for town in towns:
        _turn(ctx, "I listen.", f"Ren Carver promises to visit {town}.", f'promise {REN} {JORDAN} "visit {town}"')
    facts = "\n".join(build_social_stage(ctx, "I nod.")["facts"])
    assert all(town in facts for town in towns)


@pytest.mark.parametrize("prose", ["Ren trusts your word.", "Ren trusts Jordan, with no fear in her eyes."])
def test_trust_is_not_refused_over_an_ordinary_word(fresh_db, prose):
    ctx = _ctx()
    _turn(ctx, "I wait.", prose, f"rel {REN} {JORDAN} trusts")
    assert [r["predicate"] for r in get_active_relations(ctx["memory_session_id"], ctx)] == ["trusts"]


@pytest.mark.parametrize(
    "prose",
    ["Ren is not here for the money.", "Ren Carver is tired.", "Ren called the guards over."],
)
def test_prose_about_someone_is_not_their_title(fresh_db, prose):
    ctx = _ctx()
    _turn(ctx, "I wait.", prose, "none")
    sid = ensure_memory_event_id(ctx)
    attrs = get_active_attributes(get_entity_id_by_name(REN, world_id=WORLD), session_id=sid)
    assert [k for k in attrs if k.startswith("alias.")] == []
