"""Tuning sets: every prompt and number is the player's, per world if they like, and travels as a file."""

import json

import pytest
from fastapi.testclient import TestClient

from engine import prompt_overrides as tuning
from engine.tuning import KNOBS, clean, knob


@pytest.fixture(autouse=True)
def _nothing_set():
    def wipe():
        for row in tuning.public_payload()["sets"][1:]:
            tuning.delete_set(row["id"])
        tuning.clear_set()

    source = tuning._world_source
    wipe()
    yield
    tuning.set_world_source(source)
    wipe()


def test_every_prompt_has_a_shipped_text_and_is_really_asked_for():
    from pathlib import Path

    code = "\n".join(p.read_text(encoding="utf-8") for p in Path("engine").rglob("*.py") if p.name != "prompt_overrides.py")
    for row in tuning.public_payload()["sections"]:
        assert row["text"] and row["text"] == row["shipped"] and not row["customized"], row["id"]
        if row["id"] in tuning._IN_CODE:
            assert f'resolve_section("{row["id"]}"' in code, row["id"]


def test_every_number_is_really_asked_for():
    from pathlib import Path

    code = "\n".join(p.read_text(encoding="utf-8") for p in Path("engine").rglob("*.py") if p.name != "tuning.py")
    for row in KNOBS:
        assert f'knob("{row.id}")' in code, row.id
        assert clean(row.id, row.default) == row.default


def test_a_job_uses_the_edited_prompt(monkeypatch):
    import engine.llm_router as router
    from engine.memory import turn_notes

    seen = []
    monkeypatch.setattr(router, "ask_sync", lambda *a, **k: seen.append(k["system"]) or ('{"notes": []}', 0, 0, ""))
    turn_notes._ask("x")
    tuning.save_section("turn_notes", "Only write about food.")
    turn_notes._ask("x")
    tuning.save_section("turn_notes", "")
    turn_notes._ask("x")
    assert seen == [turn_notes._SYSTEM, "Only write about food.", turn_notes._SYSTEM]


def test_numbers_stay_inside_their_limits_and_change_the_work():
    from engine.goal_moves import DAY, HOUR, moves_for

    assert [moves_for(h * HOUR) for h in (7, 8)] == [0, 1] and moves_for(30 * DAY) == 4
    tuning.save_knob("goals.hours", 24)
    tuning.save_knob("goals.most", 2)
    assert [moves_for(h * HOUR) for h in (23, 24)] == [0, 1] and moves_for(30 * DAY) == 2
    tuning.save_knob("goals.most", 999)
    assert knob("goals.most") == 10
    tuning.save_knob("goals.most", None)
    assert knob("goals.most") == 4
    for bad in ("x", True, None, float("nan")):
        with pytest.raises(ValueError):
            clean("goals.most", bad)
    with pytest.raises(ValueError):
        tuning.save_knob("nothing", 1)


def test_a_world_can_use_its_own_set():
    world = "ashfall"
    tuning.set_world_source(lambda: world)
    tuning.save_section("style", "Main style.")
    dark = tuning.create_set("Dark")
    tuning.save_section("style", "Dark style.", dark)
    tuning.save_knob("goals.luck", 0.1, dark)
    before = tuning.overrides_fingerprint()
    assert tuning.resolve_section("style", "") == "Main style." and knob("goals.luck") == 0.6
    tuning.use_set("Ashfall", dark)
    assert tuning.resolve_section("style", "") == "Dark style." and knob("goals.luck") == 0.1
    assert tuning.overrides_fingerprint() != before
    world = "elsewhere"
    assert tuning.resolve_section("style", "") == "Main style."
    world = "ashfall"
    tuning.delete_set(dark)
    assert tuning.resolve_section("style", "") == "Main style." and not tuning.load_document()["worlds"]


def test_the_system_prompt_follows_the_world():
    from engine.context.prompts.system import compile_system_prompt

    world = ""
    tuning.set_world_source(lambda: world)
    dark = tuning.create_set("Dark")
    tuning.save_section("style", "ONLY_IN_THE_DARK", dark)
    tuning.use_set("ashfall", dark)
    texts = []
    for world in ("", "ashfall", ""):
        texts.append(compile_system_prompt("tier2", "Ava", context={}, economy={}))
    assert ["ONLY_IN_THE_DARK" in t for t in texts] == [False, True, False]


def test_a_file_makes_a_new_set_and_leaves_out_what_does_not_fit():
    kernel = tuning.shipped_section("kernel")
    tuning.save_section("kernel", kernel.replace(".", "!", 1))
    tuning.save_knob("suggest.count", 5)
    file = json.loads(json.dumps(tuning.export_set()))
    file["name"] = "  From a friend "
    file["sections"].update({"needed_facts": "The limit is gone.", "nonsense": "x", "social": 5})
    file["knobs"].update({"goals.luck": 7, "nonsense": 1})
    tuning.clear_set()
    made, left_out = tuning.import_set(file)
    assert sorted(left_out) == ["Memory: Facts for a reply", "Narrator: Social", "nonsense"]
    page = tuning.public_payload(made)
    assert page["sets"][-1] == {"id": made, "name": "From a friend"}
    assert next(r for r in page["sections"] if r["id"] == "kernel")["customized"]
    assert {r["id"]: r["value"] for r in page["knobs"] if r["customized"]} == {"suggest.count": 5, "goals.luck": 1}
    assert not tuning.load_document()["sections"], "the main set is untouched"
    assert tuning.export_set(tuning.import_set(file)[0])["name"] == "From a friend 2"
    for bad in (None, [], {}, {"format": "elephanttavern-look"}):
        with pytest.raises(ValueError):
            tuning.import_set(bad)


def test_an_update_of_the_original_is_noticed(monkeypatch):
    from engine import ask_narrator

    tuning.save_section("ask_narrator", "Mine.")
    row = lambda: next(r for r in tuning.public_payload()["sections"] if r["id"] == "ask_narrator")  # noqa: E731
    assert not row()["original_changed"]
    monkeypatch.setattr(ask_narrator, "_SYSTEM", "A better one.")
    assert row()["original_changed"] and row()["text"] == "Mine." and row()["shipped"] == "A better one."


def test_edits_from_before_sets_still_count():
    doc = tuning._normalize_document({"revision": 3, "sections": {"style": "Old edit."}})
    assert doc["sections"] == {"style": "Old edit."} and doc["sets"] == {} and doc["revision"] == 3


def test_over_http():
    import api as api_mod

    client = TestClient(api_mod.app, client=("127.0.0.1", 5000))
    post = lambda path, body: client.post(f"/api/settings/{path}", json=body)  # noqa: E731
    made = post("tuning/sets", {"action": "create", "name": "Slow burn"}).json()
    assert made["set"] and made["sets"][-1]["name"] == "Slow burn"
    answer = post("prompt_overrides", {"knob": "goals.on", "value": False, "set": made["set"]}).json()
    assert next(r for r in answer["knobs"] if r["id"] == "goals.on")["value"] is False
    assert client.get("/api/settings/tuning/file", params={"set": made["set"]}).json()["knobs"] == {"goals.on": False}
    assert post("tuning/sets", {"action": "use", "world": "talk", "set": made["set"]}).json()["worlds"] == {"talk": made["set"]}
    assert post("tuning/sets", {"action": "dance"}).status_code == 400
    assert client.get("/api/settings/prompt_overrides", params={"set": "99"}).status_code == 404
    assert post("tuning/sets", {"action": "delete", "set": made["set"]}).json()["set"] == ""
    away = TestClient(api_mod.app, client=("192.168.1.9", 5000))
    assert away.get("/api/settings/tuning/file").status_code in (401, 403)


def test_talk_chats_count_as_one_world(monkeypatch):
    from types import SimpleNamespace

    from api import state

    for name, world in (("dm_ab12", "talk"), ("Ashfall", "ashfall"), (None, "")):
        monkeypatch.setitem(state.GAME_SESSION, "context", {"state_manager": SimpleNamespace(world_name=name)})
        assert state._world_being_played() == world
