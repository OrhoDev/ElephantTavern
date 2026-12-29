"""What the author wrote about a place reaches the narrator while the scene is there."""

from __future__ import annotations

from types import SimpleNamespace

from engine.context.prompts.blocks import build_now_read
from engine.location import build_location_index, resolve_location_node
from engine.location.place_facts import current_place_text
from engine.studio.world_authoring import normalize_locations_list

GATE = {
    "name": "Crossing Gate", "description": "Toll booths and Guild scribes", "held_by": "Ash Guild",
    "house_rules": "No blade past the booths", "after_dark": "The bell-ringer takes bribes",
    "leads_to": ["Ember Market: ten minutes down the ramp"],
}
BOOTH = {"name": "Toll Booth", "parent": "Crossing Gate", "description": "A stool and a cash drawer"}
MARKET = {"name": "Ember Market", "description": "Open-air stalls."}


def _ctx(scene, *rows, minutes=600):
    sm = SimpleNamespace(locations=normalize_locations_list(list(rows) or [GATE, BOOTH, MARKET]), secrets=[], characters={}, world_name="w")
    return {"state_manager": sm, "scene": scene, "characters": [], "chrono": {"minutes": minutes}}


def test_the_narrator_reads_the_description_of_where_the_scene_is():
    now = build_now_read(_ctx("Crossing Gate"))
    assert "Crossing Gate: Toll booths and Guild scribes." in now
    assert "Anything the story has changed since then wins" in now
    assert "Held by Ash Guild." in now
    assert "House rules: No blade past the booths." in now
    assert "Inside it: Toll Booth." in now
    assert "Ways out: Ember Market (ten minutes down the ramp)." in now


def test_a_room_takes_what_it_lacks_from_the_place_around_it():
    text = current_place_text(_ctx("Toll Booth"))
    assert "Toll Booth: A stool and a cash drawer." in text
    assert "It is inside Crossing Gate: Toll booths and Guild scribes." in text
    assert "Held by Ash Guild." in text
    assert "Ways out: Ember Market" in text


def test_after_dark_waits_for_the_dark():
    assert "bribes" not in current_place_text(_ctx("Crossing Gate", minutes=600))
    assert "It is dark now: The bell-ringer takes bribes." in current_place_text(_ctx("Crossing Gate", minutes=1300))
    no_clock = _ctx("Crossing Gate")
    del no_clock["chrono"]
    assert "After dark: The bell-ringer takes bribes." in current_place_text(no_clock)


def test_a_road_written_on_one_end_leads_back():
    assert "Ways out: Crossing Gate (ten minutes down the ramp)." in current_place_text(_ctx("Ember Market"))


def test_nothing_is_said_about_a_place_nobody_wrote():
    assert current_place_text(_ctx("Transit Office")) == ""
    assert current_place_text(_ctx("Yard", {"name": "Yard"})) == ""
    assert current_place_text({"scene": "Yard"}) == ""


def test_places_inside_each_other_do_not_hang():
    rows = ({"name": "A", "parent": "B", "description": "a"}, {"name": "B", "parent": "A", "description": "b"})
    assert "It is inside B: b." in current_place_text(_ctx("A", *rows))


def test_a_secret_written_into_a_description_stays_out():
    ctx = _ctx("Yard", {"name": "Yard", "description": "Quiet. The body is under the third stone."})
    ctx["state_manager"].secrets = [{"id": "b", "body": "The body is under the third stone.", "audiences": ["Ren"]}]
    assert "third stone" not in current_place_text(ctx)


def test_only_filled_in_details_are_stored():
    rows = normalize_locations_list([{"name": "Yard", "held_by": " ", "leads_to": ["", {"to": "Gate"}, "gate: again"]}, MARKET])
    assert rows[0] == {"id": "yard", "name": "Yard", "parent": "", "description": "", "leads_to": [{"to": "Gate"}]}
    assert set(rows[1]) == {"id", "name", "parent", "description"}
    assert normalize_locations_list(rows) == rows


def test_places_named_in_any_alphabet_are_kept_and_found():
    rows = normalize_locations_list([{"name": "Старый порт"}, {"name": "Рынок"}, {"name": "古い港"}, {"name": "Café Noir"}])
    assert [row["name"] for row in rows] == ["Старый порт", "Рынок", "古い港", "Café Noir"]
    index = build_location_index(rows)
    assert resolve_location_node("рынок", index)["name"] == "Рынок"
    assert resolve_location_node("Рынок - дальний ряд", index)["name"] == "Рынок"


def test_a_mentioned_place_says_who_holds_it():
    from engine.referenced_entities import ReferencedEntityIndex

    index = ReferencedEntityIndex.build(_ctx("Ember Market")["state_manager"])
    gate = next(entry for entry in index.entries if entry["id"] == "crossing_gate")
    assert gate["blurb"] == "Toll booths and Guild scribes. Held by Ash Guild. House rules: No blade past the booths."
