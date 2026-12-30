"""What others get done while story time passes, and who may know about it."""

import json
import random
from types import SimpleNamespace

import pytest

from engine import goal_moves
from engine.goal_moves import FORWARD, SETBACK, move_goals, news_section, past_moves, pick_moves
from engine.memory.events import log_event
from engine.memory.identity import resolve_memory_event_id
from engine.memory.replay import purge_session_memory_after_turn
from engine.world_events.recall import witnessed_section


def _card(name, *goals):
    return {"name": name, "personality": f"{name} is careful.", "goals": list(goals)}


@pytest.fixture
def world(fresh_db):
    cast = [_card("Jordan"), _card("Mira", "find the ford"), _card("Ren", "keep the stall open"), _card("Kesh")]
    cast[0]["is_player"] = True
    return {
        "memory_session_id": "goal-story", "world_name": "goal-world", "turn_count": 5, "user_character": "Jordan",
        "chrono": {"day": 1, "minutes": 600},
        "state_manager": SimpleNamespace(
            world_name="goal-world", characters={c["name"].lower(): c for c in cast},
            factions=[{"id": "guild", "name": "Toll Guild", "description": "Collects tolls.", "goals": "own the bridge",
                       "members": ["Kesh"], "allies": [], "enemies": ["Free Companies"]}],
        ),
        "characters": [cast[0], cast[1]],
    }


def _model(**row):
    asked = []

    def ask(prompt):
        asked.append(prompt)
        count = prompt.count("\n   Now: ")
        return json.dumps({"moves": [{"n": n, "did": f"Move {n} was made.", "news": "Carts block the bridge.", **row} for n in range(1, count + 1)]})

    ask.asked = asked
    return ask


def _pass(world, days, turn):
    world["chrono"]["day"] += days
    world["turn_count"] = turn


def test_nothing_moves_without_story_time(world):
    ask = _model()
    for turn in range(5, 40):
        world["turn_count"] = turn
        move_goals(world, ask=ask)
    world["chrono"]["minutes"] += 7 * 60
    assert move_goals(world, ask=ask) == {"moved": 0} and not ask.asked


def test_a_week_moves_only_those_who_are_elsewhere(world):
    move_goals(world, ask=_model())
    _pass(world, 7, 6)
    ask = _model()
    report = move_goals(world, ask=ask)
    assert sorted(report["who"]) == ["Ren", "Toll Guild"], "Mira is with the player, Kesh has no goal of his own"
    assert "Time that passed: 7 days." in ask.asked[0] and "Wants: own the bridge" in ask.asked[0]
    assert move_goals(world, ask=ask) == {"moved": 0} and len(ask.asked) == 1, "once per stretch of time"


def test_only_those_who_did_it_can_tell_and_anyone_can_notice(world):
    move_goals(world, ask=_model())
    _pass(world, 7, 6)
    move_goals(world, ask=_model())
    assert "was made" not in witnessed_section(world, ["Jordan", "Mira"])
    assert "Kesh can speak of it." in witnessed_section(world, ["Jordan", "Kesh"])
    assert "While 7 days passed" in news_section(world) and "Carts block the bridge." in news_section(world)
    assert "was made" not in news_section(world)
    world["turn_count"] = 12
    assert news_section(world) == "", "old news"


def test_a_rewind_takes_moves_and_time_back(world):
    sid = int(resolve_memory_event_id(world))
    log_event(sid, 5, "turn", "They talk.", witnesses=["Jordan", "Mira"])
    move_goals(world, ask=_model())
    _pass(world, 7, 6)
    move_goals(world, ask=_model())
    assert len(past_moves(sid)) == 2
    purge_session_memory_after_turn(sid, 5)
    assert past_moves(sid) == [] and goal_moves.moves_due(world), "the same week can pass again"


def test_a_clock_set_back_starts_counting_from_there(world):
    move_goals(world, ask=_model())
    _pass(world, 20, 6)
    move_goals(world, ask=_model())
    _pass(world, -15, 7)
    assert move_goals(world, ask=_model()) == {"moved": 0}
    _pass(world, 1, 8)
    assert move_goals(world, ask=_model())["moved"] == 1


@pytest.mark.parametrize("told", ["Ren hears from Mira about it.", "Ren follows Jordan home.", ""])
def test_a_move_cannot_use_people_who_were_with_the_player(world, told):
    move_goals(world, ask=_model())
    _pass(world, 7, 6)
    assert move_goals(world, ask=_model(did=told))["moved"] == 0


def test_an_unusable_answer_is_tried_again(world):
    move_goals(world, ask=_model())
    _pass(world, 7, 6)
    assert move_goals(world, ask=lambda _p: "They all did well.")["failed"]
    assert move_goals(world, ask=_model())["moved"] == 2


@pytest.mark.parametrize("off", [{"session_prefs": {"offscreen_enabled": False}}, {"chat_mode": "character_dm"}, {"combat_active": True}])
def test_when_it_stays_out(world, off):
    move_goals(world, ask=_model())
    _pass(world, 7, 6)
    ask = _model()
    assert move_goals({**world, **off}, ask=ask) == {"moved": 0} and not ask.asked
    assert not goal_moves.moves_due({**world, **off})


def test_a_goal_stops_short_and_waits_for_the_player():
    goal = {"who": "Ren", "key": "stall", "goal": "x", "weight": 3, "place": "", "about": ""}
    past = [{"who": "Ren", "key": "stall", "result": FORWARD, "did": "a"}] * 4
    assert pick_moves([goal], past, 2, random.Random(1)) == []
    assert len(pick_moves([goal], [*past, {**past[0], "result": SETBACK}], 2, random.Random(1))) == 1


def test_everybody_gets_a_turn():
    goals = [{"who": w, "key": "g", "goal": "x", "weight": 3, "place": "", "about": ""} for w in "ABCDE"]
    past, rng = [], random.Random(3)
    for _ in range(6):
        past += [{**row, "did": "x"} for row in pick_moves(goals, past, 2, rng)]
    assert {row["who"] for row in past} == set("ABCDE")
    assert {row["result"] for row in past} == {FORWARD, SETBACK}
