"""A fresh install through setup, Talk, Play, drafts and saves, with no API key."""

from __future__ import annotations

import json

import pytest

from tests.helpers.mock_model import MODEL, beat

TALK = {
    "world": "ashfall_crossing",
    "user_character": "sam",
    "user_character_label": "Sam",
    "characters": [],
    "chat_mode": "character_dm",
    "target_character_id": "mira_ashford",
    "target_world_id": "ashfall_crossing",
    "scene": "Open scene",
    "play_profile": "adaptive",
}


def test_fresh_install_asks_for_a_model_then_setup_unlocks_play(bare_app):
    bare_app.play_world()
    refused = bare_app.http.post("/turn", json={"user_input": "Hello."})
    assert refused.status_code == 503
    assert "local setup" in refused.json()["detail"]

    result = bare_app.finish_local_setup()
    assert result["smoke"]["ready"] and result["smoke"]["schema_ok"]
    assert result["acceptance"]["model"] == MODEL
    assert bare_app.turn("Hello.")["narration_text"]


def test_streamed_turn_sends_text_and_hides_the_ledger(app):
    app.use_ollama_mock()
    app.play_world()
    events = app.stream_turn("I look at the gate.")
    chunks = [e for e in events if e["type"] == "chunk"]
    assert len(chunks) > 5
    assert events[-1]["type"] == "sync_complete"
    assert "Ash drifts across the crossing" in events[-1]["narration_text"]
    assert "ledger>" not in events[-1]["narration_text"]


def test_talk_remembers_after_a_restart(app):
    app.post("/init", TALK)
    app.mock.narrate = lambda _p: beat("Mira laughs, wipes the counter, and slides a cup over. " * 5)
    app.turn("My sister is called Oona.")
    app.settle()
    sid = app.get("/session/live")["session_id"]
    app.restart()
    loaded = app.post("/load", {"session_id": sid})
    assert "Oona" in str(loaded)
    app.turn("What was my sister's name?")
    prompt = app.mock.narrator_prompts()[-1]
    assert "Oona" in prompt
    assert "Ash Guild: " in prompt and "Rim Runners" in prompt, "whom Mira answers to"


def test_switching_drafts_while_the_analyst_runs(app):
    app.play_world()
    app.mock.narrate = lambda _p: beat("The first telling: rain on the gate. " * 8)
    app.turn("I hand Ren my silver compass.")
    app.settle()
    app.mock.structured_delay_s = 2.0
    app.mock.narrate = lambda _p: beat("The second telling: ash on the gate. " * 8)
    regenerated = app.post("/turn/regenerate", {})
    assert regenerated["active_draft_index"] == 1
    assert app.get("/session/live")["pending_analyst"] is True

    picked = app.post("/turn/draft/select", {"draft_index": 0})
    assert picked["active_draft_index"] == 0
    assert "first telling" in picked["narration_text"]
    app.mock.structured_delay_s = 0.0
    app.settle()
    app.mock.narrate = lambda _p: beat()
    app.turn("I wait.")
    prompt = app.mock.narrator_prompts()[-1]
    assert "first telling" in prompt and "second telling" not in prompt


def test_a_crash_right_after_a_turn_loses_nothing(app):
    app.play_world()
    app.mock.structured_delay_s = 20.0
    app.mock.narrate = lambda _p: beat("The bell rings twice over the crossing. " * 7)
    sid = app.turn("I hand Ren my silver compass and ring the bell.")["session_id"]
    app.restart(hard=True)
    app.mock.structured_delay_s = 0.0
    loaded = app.post("/load", {"session_id": sid})
    assert "bell rings twice" in str(loaded)
    assert app.turn("I wait.")["turn_count"] == 3


def test_the_demo_techniques_work_on_a_fresh_install(app):
    app.play_world()
    app.turn("I use Caldera Sprint to get past Ren Carver.")
    live = app.settle()
    sheets = {c["name"]: c["state"] for c in live["characters"]}
    assert sheets["Jordan Reed"]["cooldowns"] == {"caldera-sprint": 1}
    assert sheets["Ren Carver"]["stats"]["hp"] == 100, "running past somebody does not hurt them"


@pytest.mark.parametrize("ollama", [True, False])
def test_the_player_reads_along_while_the_model_still_writes(app, ollama):
    if ollama:
        app.use_ollama_mock()
    app.play_world()
    app.mock.fault = "stall"  # half a reply, then silence until released
    seen = ""
    with app.http.stream("POST", "/turn", json={"user_input": "I look at the gate.", "stream": True}) as r:
        for line in r.iter_lines():
            event = json.loads(line) if line.strip() else {}
            if event.get("type") == "chunk":
                seen += event["text"]
                if len(seen.split()) > 5 and not app.mock.release_stall.is_set():
                    app.mock.release_stall.set()
                    early = seen
        last = event
    assert last["type"] == "sync_complete", last
    assert early and len(early) < len(seen)


@pytest.mark.parametrize("opened", ["<think>\n", ""])
def test_a_thinking_model_s_notes_never_reach_the_story(app, opened):
    app.play_world()
    app.mock.narrate = lambda _p: f"{opened}The player wants rope. <Ren Carver> speaks.\n</think>\n\n{beat()}"
    events = app.stream_turn("I look at the gate.")
    done = events[-1]
    assert done["type"] == "sync_complete", done
    cleared = [i for i, e in enumerate(events) if e["type"] == "stream_clear"]
    shown = "".join(e["text"] for e in events[cleared[-1] if cleared else 0 :] if e["type"] == "chunk")
    for text in (shown, done["narration_text"], app.turn("I wait.")["narration_text"]):
        assert text and "wants rope" not in text and "think>" not in text
