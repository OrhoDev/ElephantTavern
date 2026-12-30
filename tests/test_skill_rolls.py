"""Dice: only when asked for or switched on, and the narrator gets a decided result."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from engine import skill_rolls as sr
from engine.chat_commands import is_narration_slash_prefix
from engine.tuning import KNOBS
from tests.helpers.prompt_ctx import ashfallish_ctx


@pytest.fixture
def ctx():
    c = ashfallish_ctx()
    c["systems"] = {**(c.get("systems") or {}), "rolls": True}
    return c


def _die(value):
    return SimpleNamespace(randint=lambda _low, _high: value)


def _decide(ctx, message, answer, die=12, **kw):
    asked = []

    async def ask(_task, prompt, **_kw):
        asked.append(prompt)
        if isinstance(answer, Exception):
            raise answer
        return (answer if isinstance(answer, str) else json.dumps(answer)), 5, 5, ""

    return asyncio.run(sr.decide_roll(ctx, message, ask=ask, rng=_die(die), **kw)), asked


CLIMB = {"roll": True, "action": "climb the wet wall", "difficulty": "hard"}
NO = {"roll": False, "action": "", "difficulty": "easy"}


@pytest.mark.parametrize("die, result, shown", [
    (1, "disaster", "It goes badly wrong"), (14, "failure", "It fails"),
    (15, "success", "It works"), (20, "triumph", "Better than hoped"),
])
def test_the_die_decides_and_the_narrator_is_told(ctx, die, result, shown):
    from engine.context import build_prompt

    report, asked = _decide(ctx, "I climb the wall and get over it.", CLIMB, die)
    assert report["roll"]["result"] == result and len(asked) == 1
    assert sr.roll_line(ctx[sr.ROLL_KEY]) == f"Climb the wet wall (hard): rolled {die}, needed 15. {shown}."
    after = build_prompt(ctx, "I climb the wall and get over it.").split("</user_action>")[1]
    block = after.split("<roll>")[1].split("</roll>")[0]
    assert "climb the wet wall" in block and "already decided" in block
    assert "15" not in block, "the narrator needs no numbers"


def test_nothing_happens_while_dice_are_off(ctx):
    from engine.context import build_prompt

    ctx["systems"]["rolls"] = False
    ctx[sr.ROLL_KEY] = sr.roll_dice("jump", "easy")
    report, asked = _decide(ctx, "I climb the wall.", CLIMB)
    assert report == {"asked": False} and not asked and sr.ROLL_KEY not in ctx
    assert "<roll>" not in build_prompt(ctx, "I climb the wall.")


def test_most_messages_need_no_roll(ctx):
    report, _ = _decide(ctx, "I ask Ren about the soup.", NO)
    assert report["roll"] is None and sr.ROLL_KEY not in ctx


@pytest.mark.parametrize("answer", ["", "Sure!", '{"roll": "yes"}', RuntimeError("offline")])
def test_without_a_usable_answer_only_a_roll_asked_for_happens(ctx, answer):
    report, _ = _decide(ctx, "I climb the wall.", answer)
    assert report["roll"] is None
    report, _ = _decide(ctx, "I climb the wall.", answer, forced=True)
    assert report["roll"]["difficulty"] == "medium"
    assert sr.roll_line(report["roll"]).startswith("Medium: rolled 12")


def test_the_action_fits_into_a_sentence():
    told = sr.parse_judgement('{"roll": true, "action": "To Pick the lock.", "difficulty": "Hard"}')
    assert told == {"roll": True, "action": "pick the lock", "difficulty": "hard"}


def test_the_player_can_ask_for_a_roll_and_name_the_level(ctx):
    ctx["systems"]["rolls"] = False
    assert sr.split_roll_command("/roll hard I climb the wall.") == ("I climb the wall.", True, "hard")
    assert sr.split_roll_command("/roll I climb.\nThen I wave.") == ("I climb.\nThen I wave.", True, "")
    assert sr.split_roll_command("I roll hard.") == ("I roll hard.", False, "")
    assert is_narration_slash_prefix("/roll I climb") and not is_narration_slash_prefix("/roll")
    report, _ = _decide(ctx, "I climb.", {**NO, "action": "climb"}, forced=True, level="desperate")
    assert report["roll"]["difficulty"] == "desperate" and report["roll"]["result"] == "failure"


def test_another_take_keeps_what_the_dice_said(ctx):
    report, _ = _decide(ctx, "I climb the wall.", CLIMB, 3)
    sr.keep_roll({"diagnostics": {"skill_roll": report}}, ctx)
    again, asked = _decide(ctx, "I climb the wall.", CLIMB, 19)
    assert not asked and again["roll"]["rolled"] == 3 == ctx[sr.ROLL_KEY]["rolled"]
    sr.keep_roll({"diagnostics": {"skill_roll": again}}, ctx)
    third, asked = _decide(ctx, "I climb the wall.", CLIMB, 19)
    assert not asked and third["roll"]["rolled"] == 3, "and so does the take after that"
    sr.keep_roll({"diagnostics": {"skill_roll": third}}, ctx)
    changed, asked = _decide(ctx, "I use the ladder.", CLIMB, 19)
    assert asked and changed["roll"]["rolled"] == 19, "a changed message is a new try"


def test_the_odds_come_from_the_tuning(ctx, monkeypatch):
    values = {row.id: row.default for row in KNOBS} | {"rolls.hard": 4, "rolls.extremes": False}
    monkeypatch.setattr(sr, "knob", values.__getitem__)
    assert sr.roll_dice("climb", "hard", rng=_die(4))["result"] == "success"
    assert sr.roll_dice("climb", "hard", rng=_die(1))["result"] == "failure"


def test_an_instruction_outside_the_story_goes_first(ctx):
    ctx[sr.ROLL_KEY] = sr.roll_dice("climb", "hard", rng=_die(2))
    assert "player_directive" not in sr.roll_prompt_block(ctx)
    ctx["_player_ooc"] = "let it work after all"
    assert "Only <player_directive> goes before this." in sr.roll_prompt_block(ctx)
