"""Arrivals and departures the analyst reports, and memories of people who are away."""

from __future__ import annotations

import re

import pytest

from engine.presence.arrival import cast_in_doubt, keep_shown_cast_changes
from engine.story_objects import alias_attribute_key
from tests.helpers.prompt_ctx import ashfallish_ctx

ROSTER = {
    n.lower().replace(" ", "_"): {"name": n, "character_id": n.lower().replace(" ", "_"), "state": {}}
    for n in ("Jordan Reed", "Ren Carver", "Mira Ashford", "Guild Officer Kesh")
}


@pytest.fixture
def ctx(monkeypatch):
    c = ashfallish_ctx()
    monkeypatch.setattr(c["state_manager"], "characters", dict(ROSTER))
    c["characters"] = [r for r in c["characters"] if r["name"] in {"Jordan Reed", "Ren Carver"}]
    if not any(r["name"] == "Ren Carver" for r in c["characters"]):
        c["characters"].append({"name": "Ren Carver", "character_id": "ren_carver", "state": {}})
    return c


def kept(ctx, move, who, quote, narration, line=""):
    ctx["_turn_user_input"], ctx["_turn_narration"] = line, narration
    row = {"type": f"{move}_entity", "entity_id": who, "evidence": quote, "confidence": 0.9}
    return keep_shown_cast_changes([row], ctx)[0].get("source") == "analyst_cast"


def test_an_arrival_needs_words_from_the_narration(ctx):
    line = "I look for Mira and greet her."
    shown = "She looks up from the brass pan before Jordan gets within two paces."
    assert kept(ctx, "spawn", "Mira Ashford", "She looks up from the brass pan", shown, line)
    assert not kept(ctx, "spawn", "Mira Ashford", "I look for Mira and greet her", shown, line)
    assert not kept(ctx, "spawn", "Mira Ashford", "She looks up", "Nobody answers.", line)
    assert not kept(ctx, "spawn", "Mira Ashford", "", shown, line)
    assert not kept(ctx, "spawn", "Mira Ashford", "looks up from the brass pan", shown, "I look around."), "nobody named her"


def test_being_talked_about_is_not_arriving_or_leaving(ctx):
    said = "Ren shrugs.\n<Ren Carver>Mira Ashford came through here with the salt.</Ren Carver>"
    assert not kept(ctx, "spawn", "Mira Ashford", "Mira Ashford came through here", said)
    own = "<Mira Ashford>You took your time getting here.</>"
    assert kept(ctx, "spawn", "Mira Ashford", "You took your time getting here", own)
    assert not kept(ctx, "despawn", "Ren Carver", "I walk off now", "<Ren Carver>I walk off now.</>")


def test_when_the_cast_is_in_doubt(ctx):
    assert cast_in_doubt(ctx, "I find Mira.", "A figure waves.")
    assert cast_in_doubt(ctx, "I wait.", "A voice. <Mira Ashford>Move over.</>")
    assert cast_in_doubt(ctx, "I wait.", "Ren turns and walks away into the fog.")
    assert cast_in_doubt(ctx, "I wait.", "Ren nods. Then he was gone.")
    for quiet in (
        "Ren counts the sacks. A cart rolls off.",
        "Ren turned back to the board and went on counting.",
        "Ren wrapped the cloth around his left palm.",
    ):
        assert not cast_in_doubt(ctx, "I wait.", quiet)


def test_a_sentence_is_not_a_nickname():
    assert alias_attribute_key("the salt-pincher") == "alias.salt-pincher"
    assert alias_attribute_key("Old Man of the Rim") == "alias.old-man-of-rim"
    assert not alias_attribute_key("Open two days' haul north to the Sour Spring cutoff")
    assert not alias_attribute_key("closed; use the ford")


@pytest.fixture
def remembered(ctx):
    from engine.memory_store import ensure_memory_event_id, replace_turn_episodic_event, resolve_memory_event_id

    ctx["memory_session_id"] = "absent-friends"
    ctx.pop("memory_event_id", None)
    ensure_memory_event_id(ctx)
    ctx["characters"] = [r for r in ctx["characters"] if r["name"] != "Ren Carver"]
    ctx["characters"].append({"name": "Mira Ashford", "character_id": "mira_ashford", "state": {}})
    ctx["turn_count"], ctx["history"] = 40, []
    sid = resolve_memory_event_id(ctx)

    def add(turn, text, *there):
        replace_turn_episodic_event(sid, turn, text, witnesses=list(there), context=ctx)

    add(3, "Jordan Reed: I ask Ren about rope. Narrator: Ren wants forty feet of tarred rope.", "Jordan Reed", "Ren Carver")
    add(4, "Jordan Reed: Between us, Ren, the rope hides a heron map. Narrator: Ren nods.", "Jordan Reed", "Ren Carver")
    add(5, "Narrator: Ren tells Kesh the rope is rotten.", "Ren Carver", "Guild Officer Kesh")
    return ctx


def _memory(ctx, line):
    from engine.context.prompts import build_prompt

    return "".join(re.findall(r"<memory_context>.*?</memory_context>", build_prompt(ctx, line), re.S))


def test_the_player_can_bring_up_a_scene_with_somebody_away(remembered):
    shown = _memory(remembered, "I tell Mira what Ren said about the rope.")
    assert "forty feet of tarred rope" in shown
    assert "Mira Ashford not present and has not heard this" in shown
    assert "heron map" not in shown, "said in confidence"
    assert "rotten" not in shown, "the player was not there"


def test_a_scene_with_somebody_away_stays_out_until_named(remembered):
    assert "forty feet" not in _memory(remembered, "I ask Mira about rope.")


def test_a_newcomer_does_not_erase_what_two_others_share(remembered):
    ren = {"name": "Ren Carver", "character_id": "ren_carver", "state": {}}
    remembered["characters"].append(ren)
    from engine.memory_store import replace_turn_episodic_event, resolve_memory_event_id

    sid = resolve_memory_event_id(remembered)
    here = ["Jordan Reed", "Ren Carver"]
    replace_turn_episodic_event(sid, 6, "Narrator: Ren hangs the rope by the Guild gate.",
                                witnesses=[*here, "Guild Officer Kesh"], context=remembered)
    replace_turn_episodic_event(sid, 7, "Jordan Reed: I whisper that the rope was stolen. Narrator: Ren frowns.",
                                witnesses=[*here, "Mira Ashford"], context=remembered)
    shown = _memory(remembered, "Ren, what about that rope?")
    lines = {n: next((r for r in shown.splitlines() if r.startswith(f"- Turn {n} ") or r.startswith(f"- Turn {n}:")), "")
             for n in (3, 4, 6, 7)}
    for turn in (3, 6):  # seen by two who are here, with and without somebody who left
        assert "(Mira Ashford not present and has not heard this)" in lines[turn]
    assert not lines[4] or "said in confidence" in lines[4]
    assert "said in confidence" in lines[7] and "not present" not in lines[7]


@pytest.mark.parametrize("scene, joins", [("Crossing Gate", True), ("Ember Market", False)])
def test_a_late_arrival_joins_only_if_the_place_is_still_the_same(ctx, scene, joins):
    from api.deferred_analyst import _apply_committed_ledger_to_live

    ctx["scene"], ctx["turn_count"] = scene, 8
    op = {"type": "spawn_entity", "entity_id": "mira_ashford", "source": "analyst_cast", "committed": True}
    _apply_committed_ledger_to_live(ctx, {"ese_ledger": {"applied_ops": [op]}}, turn_no=7, started_scene="Crossing Gate")
    assert ("Mira Ashford" in [c["name"] for c in ctx["characters"]]) is joins
