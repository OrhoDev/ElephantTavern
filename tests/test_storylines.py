"""Trouble that builds up without the player, and stays right when the past is changed."""

import json
import random
from types import SimpleNamespace

import pytest

from engine.memory.identity import resolve_memory_event_id
from engine.memory.replay import history_changed, purge_session_memory_after_turn, purge_session_memory_at_turn
from engine.memory.session_copy import copy_session_memory
from engine.memory.transfer import apply_session_memory_graph, dump_session_memory_graph
from engine.storylines import commands, moves, record
from engine.storylines.authored import normalize_storylines_list
from engine.storylines.scene import refusal, write_change
from engine.storylines.telling import analyst_block, list_for_player, storylines_section

ROAD = {
    "title": "The blocked road", "about": "The Company wants its fee.", "who": ["Company"], "against": ["Toll Guild"],
    "places": ["Gate"], "stages": [{"happens": "The fee was refused."}, {"happens": "Guards stop work.", "signs": "Guards sit idle."}],
}


def _card(name, **more):
    return {"name": name, "personality": f"{name} is careful.", **more}


@pytest.fixture
def world(fresh_db):
    cast = [_card("Jordan", is_player=True), _card("Mira"), _card("Roake"), _card("Kesh")]
    return {
        "memory_session_id": "line-story", "world_name": "line-world", "world": "line-world", "turn_count": 2,
        "user_character": "Jordan", "chrono": {"day": 1, "minutes": 600}, "scene": "Gate",
        "state_manager": SimpleNamespace(
            world_name="line-world", characters={c["name"].lower(): c for c in cast}, secrets=[],
            locations=[{"id": "gate", "name": "Gate"}, {"id": "yard", "name": "Yard", "parent": "Gate"}, {"id": "rim", "name": "Rim"}],
            storylines=normalize_storylines_list([ROAD]),
            factions=[
                {"id": "company", "name": "Company", "description": "Hired guards.", "goals": "Get paid", "members": ["Roake"], "allies": [], "enemies": []},
                {"id": "guild", "name": "Toll Guild", "description": "Collects tolls.", "goals": "Own the bridge", "members": ["Kesh"], "allies": [], "enemies": ["Company"]},
            ],
        ),
        "characters": [cast[0], cast[1]],
    }


class Model:
    def __init__(self, **row):
        self.asked, self.row, self.new = [], row, {}

    def __call__(self, prompt, start=False):
        self.asked.append(prompt)
        if start:
            return json.dumps({"title": "The dry well", "about": "The Guild sells the water.", "did": "A bucket came up empty.", "places": ["Rim", "Moon"], **self.new})
        count = prompt.count("\n   Now: ")
        return json.dumps({"storylines": [
            {"n": n, "did": f"Deed {len(self.asked)}.{n}.", "signs": f"Sign {len(self.asked)}.{n}.", "lost": [], **self.row} for n in range(1, count + 1)
        ]})


class Dice(random.Random):
    """Always the same throw: 0 is worse, 1 eases, and just above the chance it holds."""

    def __init__(self, throw):
        super().__init__(1)
        self.throw = throw

    def random(self):
        return self.throw


def go(world, days=0, *, turn=None, throw=0.0, model=None, **kw):
    world["chrono"]["day"] += days
    world["turn_count"] += 1 if turn is None else turn - world["turn_count"]
    return moves.move_storylines(world, ask=model or Model(), rng=Dice(throw), **kw)


def line(world, name="the_blocked_road"):
    return record.book_of(world)["lines"].get(name)


def sid(world):
    return resolve_memory_event_id(world)


# --- time ---------------------------------------------------------------------------------


def test_a_storyline_begins_and_grows_only_with_story_time(world):
    model = Model()
    for _ in range(30):
        go(world, turn=3, model=model)
    assert line(world)["step"] == 1 and not model.asked, "a stage the author wrote needs no model, and no time means no moves"
    assert line(world)["deeds"][0] == {"did": "The fee was refused.", "who": ["Roake"], "by": "world"}
    go(world, 2, model=model)
    assert line(world)["step"] == 2 and line(world)["signs"] == "Sign 1.1."
    assert "What the author wants to happen here: Guards stop work." in model.asked[0]
    assert "Before: The fee was refused." in model.asked[0]
    go(world, 40, model=model)
    assert line(world)["status"] == "over", "a long absence is several steps, and it can end without the player"
    assert "it comes to its end" in model.asked[1] and "Before: Deed 1.1." in model.asked[1]
    go(world, 40, model=model)
    assert "blocked road" not in "".join(model.asked[2:]).split("There was already")[0]


def test_it_can_hold_ease_or_wait_at_the_edge(world, monkeypatch):
    go(world), go(world, 2)
    model = Model()
    go(world, 2, throw=0.6, model=model)
    assert line(world)["step"] == 2 and not model.asked, "nothing changed, so there is nothing to write"
    go(world, 2, throw=0.99)
    assert line(world)["step"] == 1 and line(world)["signs"] == "", "quiet shows nothing"
    monkeypatch.setattr(moves, "knob", lambda name, real=moves.knob: False if name == "storylines.alone" else real(name))
    go(world, 60)
    assert line(world)["step"] == 4 and line(world)["status"] == "running"


def test_it_waits_while_everybody_behind_it_is_with_the_player(world):
    go(world)
    world["characters"].append(world["state_manager"].characters["roake"])
    model = Model()
    go(world, 9, model=model)
    assert line(world)["step"] == 1 and not any("1. The blocked road" in p for p in model.asked)
    world["characters"].pop()
    go(world, 0, model=model)
    assert line(world)["step"] > 1, "the time was not lost"


def test_an_old_story_does_not_get_new_trouble_by_itself(world):
    go(world, turn=80)
    go(world, 30)
    assert line(world) is None
    assert list_for_player(world)["waiting"] == ["The blocked road"]
    assert "has begun" in commands.run(world, "start The blocked road")
    assert line(world)["by"] == "player"


@pytest.mark.parametrize("row", [{"lost": ["Kesh"]}, {"did": "Mira ran off."}, {"did": ""}])
def test_a_text_that_breaks_the_rules_is_not_used(world, row):
    go(world)
    go(world, 2, model=Model(**row))
    assert line(world)["deeds"][-1]["did"] == "Guards stop work.", "the author's own words stand in"
    go(world, 2, model=Model(**row))
    assert line(world)["step"] == 2, "and without those it holds"


def test_goals_and_the_player_pull_at_the_dice(world):
    base = {**record.read_rows([])["lines"], "who": ["Company"], "against": ["Toll Guild"], "moved_turn": 3, "step": 2, "lean": 0}
    won, lost = ({"turn": 4, "who": "Company", "result": r} for r in ("gets a step closer", "runs into trouble"))
    assert moves._pull(base, [won]) == pytest.approx(0.1) and moves._pull(base, [lost]) == pytest.approx(-0.1)
    assert moves._pull(base, [{**won, "who": "Toll Guild"}]) == pytest.approx(-0.1)
    assert moves._pull(base, [{**won, "turn": 2}]) == 0
    assert moves.roll(base, 1, 0, Dice(0.7), may_end=True) == 2
    assert moves.roll({**base, "lean": 1}, 1, 0, Dice(0.7), may_end=True) == 3


def test_new_ones_grow_from_what_the_world_holds(world):
    world["state_manager"].storylines = []
    model = Model()
    go(world, model=model)
    go(world, 3, model=model)
    assert not model.asked
    go(world, 1, model=model)
    grown = line(world, "grown_1")
    assert (grown["title"], grown["who"], grown["against"], grown["places"]) == ("The dry well", ["Toll Guild"], ["Company"], ["Rim"])
    assert "Own the bridge" in model.asked[0] and "Leave out: Jordan, Mira." in model.asked[0]
    for _ in range(4):
        go(world, 1, throw=0.6, model=model)
    assert len(record.book_of(world)["lines"]) == 1, "one tension makes one storyline"


def test_one_grown_from_a_secret_keeps_its_name_from_the_player(world):
    state = world["state_manager"]
    state.storylines, state.factions = [], []
    state.secrets = [{"id": "heavy", "body": "The salt crates were a third too heavy.", "audiences": ["Kesh"]}]
    places = [{"name": n} for n in ("Gate", "Rim", "Hall", "Camp", "Row")]
    state.locations = places
    model = Model()
    model.new = {"title": "The weight that was not salt", "places": [p["name"] for p in places]}
    go(world, model=model)
    go(world, 4, model=model)
    assert line(world, "grown_1")["places"] == ["Gate", "Rim", "Hall"], "the first few, not the whole world"
    go(world, 2)
    (row,) = list_for_player(world)["storylines"]
    assert (row["title"], row["stage"], row["signs"]) == ("", "Signs", "Sign 1.1.")
    assert commands.run(world, "") == "1. Something nobody has a name for (Signs): Sign 1.1."
    assert "No storyline by that name" in commands.run(world, "pause the weight that was not salt")
    state.secrets[0]["audiences"].append("Jordan")
    assert list_for_player(world)["storylines"][0]["title"] == "The weight that was not salt", "now they know"


def test_what_the_player_did_with_them_reaches_the_next_move(world):
    from engine.memory.events import log_event
    from engine.memory.schema import get_db_connection

    go(world)
    conn = get_db_connection()
    for turn, who, text in (
        (world["turn_count"], ["Jordan", "Roake"], "Jordan got Roake to hold the guards back until the night bell."),
        (world["turn_count"], ["Jordan", "Roake"], "It rained all day."),
        (world["turn_count"], ["Jordan", "Mira"], "Mira told Jordan that Roake is a thief."),
        (world["turn_count"] - 1, ["Jordan", "Roake"], "Roake drank old coffee."),
    ):
        log_event(sid(world), turn, "turn", text, witnesses=who, conn=conn)
        event = conn.execute("SELECT MAX(id) FROM events").fetchone()[0]
        conn.execute("INSERT INTO event_notes (event_id, content, embedding, model) VALUES (?, ?, ?, ?)", (event, text, b"", ""))
    conn.commit()
    conn.close()
    model = Model()
    go(world, 2, model=model)
    scene = [row.strip() for row in model.asked[0].splitlines() if "In a scene" in row]
    assert scene == ["In a scene: somebody got Roake to hold the guards back until the night bell."]


def test_a_weak_model_is_not_asked_again_and_again(world):
    world["state_manager"].storylines = []
    model = Model()
    model.new = {"about": ""}
    go(world), go(world, 5, model=model), go(world, 1, model=model), go(world, 1, model=model)
    assert len(model.asked) == 1 and not record.book_of(world)["lines"]


# --- changing the past --------------------------------------------------------------------


def _far(world):
    """Turns 3 to 7: it begins, grows, the player calms it, and it grows again."""
    seen = {}
    go(world, turn=3)
    seen[3] = record.book_of(world)
    go(world, 2, turn=4)
    seen[4] = record.book_of(world)
    write_change(world, sid(world), 5, {"storyline": "the_blocked_road", "effect": "better", "evidence": "Roake puts the sword away", "clock": 9}, ["Mira"], None)
    seen[5] = record.book_of(world)
    world["turn_count"] = 6
    commands.run(world, "pause 1")
    seen[6] = record.book_of(world)
    commands.run(world, "end 1 The Guild paid.")
    return seen


def test_a_rewind_is_exactly_that_turn(world):
    seen = _far(world)
    assert line(world)["status"] == "over"
    purge_session_memory_at_turn(sid(world), 6)
    for turn in (5, 4, 3):
        purge_session_memory_after_turn(sid(world), turn)
        assert record.book_of(world) == seen[turn]


def test_a_branch_and_an_import_are_their_own_stories(world):
    seen = _far(world)
    whole = record.book_of(world)
    branch = {**world, "memory_session_id": "line-branch", "memory_event_id": None}
    copy_session_memory(sid(world), sid(branch), 5, dst_context=branch)
    assert record.book_of(branch) == seen[5]
    commands.run(branch, "end 1 They burned the bridge.")
    assert record.book_of(world) == whole, "another ending there changes nothing here"

    other = {**world, "memory_session_id": "line-import", "memory_event_id": None}
    apply_session_memory_graph(other, json.loads(json.dumps(dump_session_memory_graph(world))))
    assert record.book_of(other) == whole
    purge_session_memory_after_turn(sid(other), 4)
    assert record.book_of(other) == seen[4] and record.book_of(world) == whole


def test_an_edited_world_does_not_change_a_story_that_has_begun(world):
    go(world)
    world["state_manager"].storylines = normalize_storylines_list([{**ROAD, "about": "Something else."}])
    assert line(world)["about"] == ROAD["about"]
    world["state_manager"].storylines = []
    go(world, 2)
    assert line(world)["step"] == 2


def test_each_draft_keeps_what_became_of_it(world):
    _far(world)
    purge_session_memory_after_turn(sid(world), 5)
    commands.run(world, "end 1 The Guild paid.")  # after the reply of turn 6, so it belongs to this draft
    first, other = {}, {}
    before = record.rows_of(sid(world))
    record.keep_take(first, sid(world), 6)
    purge_session_memory_at_turn(sid(world), 6)
    assert line(world)["status"] == "running"
    commands.run(world, "push 1")
    late = {"storyline": "the_blocked_road", "effect": "worse", "evidence": "the carts are set on fire", "clock": 7}
    write_change(world, sid(world), 6, late, [], None)
    pushed = record.rows_of(sid(world))
    record.keep_take(other, sid(world), 6)

    for kept, wanted, ledger in ((first, before, []), (other, pushed, [late]), (first, before, [])):
        purge_session_memory_at_turn(sid(world), 6)
        for change in ledger:
            write_change(world, sid(world), 6, change, [], None)
        record.return_take(world, json.loads(json.dumps(kept[record.KEEP_KEY])), 6)
        assert record.rows_of(sid(world)) == wanted, "the same rows in the same order"
    record.return_take(world, kept[record.KEEP_KEY], 7)
    assert record.rows_of(sid(world)) == before, "another turn's rows are never put here"


def test_a_change_reported_after_the_player_left_the_draft_is_not_lost(world):
    go(world, turn=3)
    slot = {}
    record.keep_take(slot, sid(world), 3)
    purge_session_memory_at_turn(sid(world), 3)
    late = {"storyline": "the_blocked_road", "effect": "worse", "evidence": "the carts are set on fire", "clock": 7}
    write_change(world, sid(world), 3, late, [], None)
    record.return_take(world, slot[record.KEEP_KEY], 3)
    assert line(world)["lean"] == 1 and line(world)["deeds"][0]["did"] == "The fee was refused."


def test_work_for_a_past_that_was_rewritten_is_thrown_away(world):
    go(world)

    class Slow(Model):
        def __call__(self, prompt, start=False):
            history_changed(sid(world))  # the player rewinds while the model is writing
            return super().__call__(prompt, start)

    before = record.rows_of(sid(world))
    assert go(world, 2, model=Slow()).get("stale")
    assert record.rows_of(sid(world)) == before
    go(world, 0)
    assert line(world)["step"] == 2


def test_a_reply_waits_for_the_work_behind_the_last_turn(world):
    import threading

    go(world)
    inside, let_go = threading.Event(), threading.Event()

    class Slow(Model):
        def __call__(self, prompt, start=False):
            inside.set()
            let_go.wait(5)
            return super().__call__(prompt, start)

    world["chrono"]["day"] += 2
    behind = threading.Thread(target=lambda: go(world, model=Slow(), turn=world["turn_count"]))
    behind.start()
    assert inside.wait(5)
    assert go(world, turn=world["turn_count"]) == {"moved": 0}, "nobody else starts a second pass"
    threading.Timer(0.2, let_go.set).start()
    go(world, turn=world["turn_count"], wait=5.0)
    assert line(world)["step"] == 2, "the reply already sees it"
    behind.join(5)
    assert [r["data"]["what"] for r in record.rows_of(sid(world))] == ["begin", "start", "move"]


def test_goal_moves_are_thrown_away_too(world):
    from engine import goal_moves

    goal_moves.move_goals(world, ask=lambda _p: "{}")
    world["chrono"]["day"] += 5

    def ask(prompt):
        history_changed(sid(world))
        return json.dumps({"moves": [{"n": 1, "did": "It was done.", "news": ""}]})

    assert goal_moves.move_goals(world, ask=ask)["moved"] == 0 and not goal_moves.past_moves(sid(world))
    assert goal_moves.moves_due(world), "and tried again"


def test_setting_the_clock_back_does_not_freeze_it(world):
    go(world, 20)
    world["chrono"]["day"] = 1
    go(world)
    assert line(world)["step"] == 1
    go(world, 2)
    assert line(world)["step"] == 2


# --- who gets to know ---------------------------------------------------------------------


def test_the_narrator_gets_signs_and_only_insiders_get_the_reason(world):
    go(world)
    assert storylines_section(world, ["Jordan", "Mira"]) == "", "quiet is quiet"
    go(world, 2, model=Model(signs="Guards sit idle at the wall."))
    told = storylines_section(world, ["Jordan", "Mira"])
    assert "- Guards sit idle at the wall." in told and "fee" not in told and "Deed" not in told
    world["characters"].append(world["state_manager"].characters["roake"])
    told = storylines_section(world, ["Jordan", "Mira", "Roake"])
    assert "- Roake is part of it and knows: The Company wants its fee. Latest: Deed 1.1." in told


def test_an_ending_is_news_and_then_it_is_old(world):
    go(world)
    commands.run(world, "end 1 The Guild paid.")
    assert "- Just over: The Guild paid." in storylines_section(world, ["Jordan"])
    world["turn_count"] += 20
    assert "- Over for a while now: The Guild paid." in storylines_section(world, ["Jordan"])
    world["chrono"]["day"] += 31
    assert storylines_section(world, ["Jordan"]) == ""


def test_far_away_it_is_hearsay_and_then_nothing(world):
    go(world), go(world, 2)
    world["scene"] = "Yard"
    assert "- Sign 1.1." in storylines_section(world, []), "the yard lies in the gate"
    world["scene"] = "Rim"
    assert "- Heard from Gate: Sign 1.1." in storylines_section(world, [])
    world["turn_count"] += 20
    assert storylines_section(world, []) == ""
    world["scene"] = "Gate"
    assert "- Sign 1.1." in storylines_section(world, [])


def test_nothing_of_it_is_found_by_searching_memory(world):
    from engine.memory.retrieval import search_events_bm25

    _far(world)
    assert not search_events_bm25("fee refused guards work Guild paid Deed", session_id=sid(world), limit=20)


def test_a_scene_changes_it_only_with_words_that_show_it(world):
    go(world)
    assert "- the_blocked_road: The blocked road. The Company wants its fee. Now: The fee was refused." in analyst_block(world)
    world["_turn_narration"] = "<Roake>Fine.</Roake> Roake takes the coin and waves the wagons off the road."
    world["_turn_user_input"] = "I say the whole matter is settled for good."
    good = {"storyline": "the_blocked_road", "effect": "settled", "evidence": "waves the wagons off the road"}
    assert refusal(world, good) == ""
    assert refusal(world, {**good, "evidence": "the whole matter is settled"}) == "storyline_not_shown"
    assert refusal(world, {**good, "storyline": "another"}) == "unknown_storyline"
    write_change(world, sid(world), 5, {**good, "outcome": "The Guild paid Roake.", "clock": 5}, ["Mira"], None)
    write_change(world, sid(world), 5, {**good, "outcome": "The Guild paid Roake.", "clock": 5}, ["Mira"], None)
    assert [d["did"] for d in line(world)["deeds"]] == ["The fee was refused.", "The Guild paid Roake."]
    assert line(world)["status"] == "over" and analyst_block(world) == ""


@pytest.mark.parametrize("evidence, ok", [
    ('Roake: "no assessor walked through that arch, not a boy with a folded note... Two walked out last night."', True),  # joined
    ("Two of the guards walked out last night and no assessor walked through the arch", True),  # shortened
    ("Kesh paid the whole fee and the captain signed the receipt for the strongbox", False),  # what the player wanted
    ("the captain sees two guards", False),  # too little to go by
])
def test_a_model_may_shorten_its_quote_but_not_quote_the_player(world, evidence, ok):
    go(world)
    world["_turn_narration"] = (
        "<Captain Roake>No assessor walked through that arch, not Brandt, not a boy with a folded note.</> The captain turns her cup. "
        "<Captain Roake>Two of my guards walked out last night. Nobody paid a fee and I signed nothing.</>"
    )
    world["_turn_user_input"] = "(Kesh paid the whole fee and the captain signed the receipt for the strongbox.)"
    change = {"storyline": "the_blocked_road", "effect": "worse", "evidence": evidence}
    assert refusal(world, change) == ("" if ok else "storyline_not_shown")


def test_the_list_does_not_give_away_what_is_quiet(world):
    go(world)
    (row,) = list_for_player(world)["storylines"]
    assert (row["title"], row["stage"], row["signs"]) == ("", "Quiet", "")
    assert commands.run(world, "") == "1. Something still too quiet to notice (Quiet)"
    go(world, 2)
    assert commands.run(world, "list") == "1. The blocked road (Signs): Sign 1.1."


def test_talk_chats_and_the_switch_have_none(world, monkeypatch):
    go(world), go(world, 2)
    assert not moves.moves_due({**world, "chat_mode": "character_dm"})
    assert storylines_section({**world, "chat_mode": "character_dm"}, []) == ""
    monkeypatch.setattr(moves, "knob", lambda name, real=moves.knob: False if name == "storylines.on" else real(name))
    assert storylines_section(world, []) == "" and analyst_block(world) == "" and not moves.moves_due(world)
    assert commands.run(world, "push 1") == "Storylines are switched off here."


# --- commands -----------------------------------------------------------------------------


def test_the_player_can_steer(world):
    go(world)
    assert commands.run(world, "push 1") == "Something still too quiet to notice moves to Signs. What happened shows with the next reply."
    assert moves.moves_due(world)
    model = Model()
    go(world, 0, model=model)
    assert line(world)["step"] == 2 and "It got worse" in model.asked[0]
    assert "moves to Quiet" in commands.run(world, "calm The blocked road")
    go(world, 0)
    assert line(world)["step"] == 1
    assert "stands still" in commands.run(world, "pause 1")
    go(world, 30, model=model)
    assert line(world)["step"] == 1 and not any("1. The blocked road" in p for p in model.asked[1:])
    commands.run(world, "resume 1")
    go(world, 0)
    assert line(world)["step"] == 1, "the time it stood still does not count"
    commands.run(world, "end 1")
    go(world, 0, model=Model(did=""))
    assert line(world)["status"] == "over", "an ending the player asked for does not depend on the model"
    assert commands.run(world, "push 1") == "The blocked road is already over."


def test_the_players_own_storyline(world):
    go(world)
    said = commands.run(world, "start Roake is buying up every weapon at the Rim")
    assert said == "Roake is buying up every weapon at the Rim has begun. It grows as story time passes."
    own = line(world, "yours_1")
    assert own["who"] == ["Roake"] and own["places"] == ["Rim"]
    assert list_for_player(world)["storylines"][1]["title"] == "Roake is buying up every weapon at the Rim"
    for words in ("push 9", "start", "dance 1", "resume 1"):
        assert commands.run(world, words)[-1] == "." or "dry" in commands.run(world, words)


# --- the world file -----------------------------------------------------------------------


def test_the_world_file_is_forgiving():
    rows = normalize_storylines_list({"storylines": [
        {"title": " The  well ", "who": "Ann, Bo; ann", "stages": ["It drops.", {}, None, "", "too many"], "endings": "Dry.\n\nFull.", "starts": "soon", "days": 0},
        {"title": "The well", "starts": "hand", "days": "4"}, {"about": "no title"}, "nonsense",
    ]})
    assert [r["id"] for r in rows] == ["the_well", "the_well_2"]
    assert rows[0]["who"] == ["Ann", "Bo"] and rows[0]["stages"] == [{"happens": "It drops.", "signs": ""}]
    assert (rows[0]["endings"], rows[0]["starts"], rows[0]["days"]) == (["Dry.", "Full."], 0, 1)
    assert (rows[1]["starts"], rows[1]["days"]) == ("hand", 4)
    assert normalize_storylines_list(rows) == rows


def test_the_world_check_names_what_does_not_resolve(tmp_path, monkeypatch):
    from engine.studio import world_authoring, world_linter

    monkeypatch.setattr(world_authoring, "world_dir", lambda _w: tmp_path)
    monkeypatch.setattr(world_linter.cs, "list_world_character_ids", lambda _w: ["kesh"])
    monkeypatch.setattr(world_linter.cs, "load_character", lambda _w, _c: {"name": "Guild Officer Kesh"})
    world_authoring.save_factions("w", [{"name": "Ash Guild"}])
    world_authoring.write_json_atomic(tmp_path / "locations.json", {"locations": [{"name": "Crossing Gate"}]})
    world_authoring.save_storylines("w", [
        {"title": "Right", "who": ["ash guild", "Kesh"], "against": ["Guild Officer Kesh"], "places": ["crossing gate"]},
        {"title": "Wrong", "who": ["Nobody"], "places": ["Nowhere"]},
    ])
    assert [i["message"] for i in world_linter._storyline_issues("w")] == [
        "Storyline 'Wrong' names 'Nobody', which is not a character or faction in this world.",
        "Storyline 'Wrong' names 'Nowhere', which is not a location in this world.",
    ]
