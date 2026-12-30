"""People the story made up: who counts as one, what the narrator reads, and keeping them."""

import json
from types import SimpleNamespace

import pytest

from engine import story_people
from engine.memory.events import log_event
from engine.memory.identity import resolve_memory_event_id
from engine.memory.replay import purge_session_memory_after_turn
from engine.story_objects import ensure_item_card, load_cards, render_story_objects_block, set_card_fact

TURN_2 = "Sacristan Pike limps over with the Saint Barbara statue, chewing on every word. 'Freight's mine.'"


@pytest.fixture
def story(fresh_db):
    ctx = {
        "memory_session_id": "people-story", "world_name": "people-world", "turn_count": 4,
        "state_manager": SimpleNamespace(
            world_name="people-world", items_catalog={}, characters={}, invalidate_referenced_entity_index=lambda: None
        ),
        "characters": [{"name": "Dana", "state": {"inventory": []}}, {"name": "Ilse", "state": {"inventory": []}}],
    }
    sid = int(resolve_memory_event_id(ctx))
    log_event(sid, 1, "turn", "Dana walks in.", witnesses=["Dana", "Ilse"])
    log_event(sid, 2, "turn", TURN_2, witnesses=["Dana", "Ilse"])
    log_event(sid, 3, "turn", "Pike's grey beard is wet with rain.", witnesses=["Dana", "Ilse"])
    pike = ensure_item_card(ctx, slug="pike", label="sacristan Pike", turn_number=2)
    set_card_fact(ctx, pike, "detail.job", "runs the chapel's freight", turn_number=2)
    set_card_fact(ctx, pike, "alias.pike", "Pike", turn_number=2)
    statue = ensure_item_card(ctx, slug="statue", label="Saint Barbara statue", turn_number=2)
    return SimpleNamespace(ctx=ctx, sid=sid, pike=pike, statue=statue)


def _answer(**traits):
    """Says that every Pike in the list is a person."""
    asked = []

    def ask(prompt):
        asked.append(prompt)
        names = prompt.split("</names>")[0].splitlines()[1:]
        row = {"looks": "", "manner": "", "wants": "", **traits}
        return json.dumps({"people": [{"n": int(n.split(".")[0]), **row} for n in names if "Pike" in n]})

    ask.asked = asked
    return ask


def test_a_person_gets_their_own_lines_and_a_thing_stays_a_thing(story):
    ask = _answer(manner="chews on every word")
    assert story_people.sort_new_people(story.ctx, 3, ask=ask) == 2
    assert "limps over" in ask.asked[0]

    block = render_story_objects_block(story.ctx, "Where is Pike?", current_turn=4)
    things, people = block.split("<story_people>")
    assert "Saint Barbara statue" in things and "Pike" not in things
    assert "- sacristan Pike (job: runs the chapel's freight; manner: chews on every word)" in people
    assert "statue" not in people
    assert [row["name"] for row in story_people.list_people(story.ctx)] == ["sacristan Pike"]


def test_a_later_turn_fills_in_what_was_missing_and_then_it_stops_asking(story):
    story_people.sort_new_people(story.ctx, 3, ask=_answer(manner="chews on every word"))
    ask = _answer(looks="wet grey beard", manner="something else")
    assert story_people.sort_new_people(story.ctx, 4, ask=ask) == 1
    facts = story_people.list_people(story.ctx)[0]["facts"]
    assert facts["looks"] == "wet grey beard" and facts["manner"] == "chews on every word", "the first word stands"
    assert story_people.sort_new_people(story.ctx, 4, ask=ask) == 0


def test_somebody_never_described_is_asked_about_three_times_at_most(story):
    ask = _answer()
    for turn in range(4, 10):
        log_event(story.sid, turn, "turn", "Pike nods.", witnesses=["Dana", "Ilse"])
        story_people.sort_new_people(story.ctx, turn + 1, ask=ask)
    assert sum("Pike" in prompt.split("</names>")[0] for prompt in ask.asked) == 3


def test_a_silent_turn_does_not_unmake_a_person(story):
    story_people.sort_new_people(story.ctx, 3, ask=_answer())
    story_people.sort_new_people(story.ctx, 4, ask=lambda _p: '{"people": []}')
    assert [row["id"] for row in story_people.list_people(story.ctx)] == [story.pike]


@pytest.mark.parametrize("answer", ["", "Pike is a person.", '{"people": 3}'])
def test_an_unusable_answer_is_tried_again(story, answer):
    assert story_people.sort_new_people(story.ctx, 3, ask=lambda _p: answer) == 0
    assert story_people.sort_new_people(story.ctx, 3, ask=_answer()) == 2


def test_the_newest_turn_waits_and_a_rewind_takes_the_person_back(story):
    assert story_people.sort_new_people(story.ctx, 2, ask=_answer()) == 0
    story_people.sort_new_people(story.ctx, 4, ask=_answer(looks="grey beard"))
    purge_session_memory_after_turn(story.sid, 1)
    assert load_cards(story.ctx) == [] and story_people.list_people(story.ctx) == []


def test_what_people_here_did_not_see_stays_off_the_line(story):
    log_event(story.sid, 3, "turn", "Pike's private word.", witnesses=["Dana", "Tobias"])
    set_card_fact(story.ctx, story.pike, "detail.debt", "owes Tobias", turn_number=3)
    story_people.sort_new_people(story.ctx, 3, ask=_answer())
    story_people.sort_new_people(story.ctx, 4, ask=_answer())
    assert "owes Tobias" not in render_story_objects_block(story.ctx, "Pike?", current_turn=4)


def test_not_a_person(story):
    story_people.sort_new_people(story.ctx, 3, ask=_answer())
    story_people.dismiss_person(story.ctx, story.pike)
    assert story_people.list_people(story.ctx) == []
    assert "Pike" in render_story_objects_block(story.ctx, "Pike?", current_turn=4)
    with pytest.raises(LookupError):
        story_people.dismiss_person(story.ctx, story.statue)


@pytest.fixture
def library(monkeypatch):
    saved = {}
    monkeypatch.setattr("engine.character_storage.save_library_character", saved.__setitem__)
    monkeypatch.setattr("engine.studio.studio_character_import.allocate_unique_char_key", lambda _w, hint: hint)

    def materialize(state, cid):
        if cid in saved:
            state.characters[cid] = saved[cid]
        return saved.get(cid)

    monkeypatch.setattr("engine.runtime_roster.materialize_character_from_library", materialize)
    return saved


def test_keeping_somebody_writes_a_card_from_the_story_and_joins_this_chat(story, library):
    set_card_fact(story.ctx, story.pike, "detail.site", "https://example.com/pike", turn_number=2)
    story_people.sort_new_people(story.ctx, 3, ask=_answer(looks="limps", wants="his freight back"))
    briefs = []

    def write(brief):
        briefs.append(brief)
        return {"name": "Someone Else", "personality": "Sour, exact.", "speaking_style": "Chews words."}

    kept = story_people.keep_person(story.ctx, story.pike, write=write)
    assert kept == {"character_id": "sacristan_pike", "name": "Sacristan Pike"}
    assert "Turn 2: " + TURN_2 in briefs[0] and "Dana walks in" not in briefs[0]
    assert "://" not in briefs[0], "Studio would open the link"
    card = library["sacristan_pike"]
    assert card["name"] == "Sacristan Pike" and card["appearance"] == "limps" and card["goals"] == ["his freight back"]
    assert "sacristan_pike" in story.ctx["state_manager"].characters
    assert "On the roster as Sacristan Pike." in render_story_objects_block(story.ctx, "Pike?", current_turn=4)

    assert story_people.keep_person(story.ctx, story.pike, write=write) == kept and len(briefs) == 1

    story.ctx["characters"].append({"name": "Sacristan Pike"})
    assert "Pike" not in render_story_objects_block(story.ctx, "Pike?", current_turn=4), "the whole card is there now"

    story.ctx["state_manager"].characters = {}
    assert story_people.restore_kept_people(story.ctx) == ["sacristan_pike"], "after a load"
    other = {k: v for k, v in story.ctx.items() if k != "memory_event_id"} | {"memory_session_id": "another-story"}
    other["state_manager"] = SimpleNamespace(characters={}, invalidate_referenced_entity_index=lambda: None)
    assert story_people.restore_kept_people(other) == []


def test_no_card_without_a_usable_answer(story, library):
    story_people.sort_new_people(story.ctx, 3, ask=_answer())
    with pytest.raises(ValueError):
        story_people.keep_person(story.ctx, story.pike, write=lambda _b: {"name": "Pike", "personality": ""})
    assert not library and not story_people.list_people(story.ctx)[0]["character_id"]
