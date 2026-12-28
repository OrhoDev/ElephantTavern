"""What a player sees when the model misbehaves. The story must never be damaged."""

from __future__ import annotations

import json
import threading
import time

import httpx
import pytest

from tests.helpers.mock_model import beat


@pytest.fixture
def playing(app):
    app.use_ollama_mock()
    app.play_world()
    app.turn("I look around.")
    app.settle()
    return app


def _transcript(app):
    sid = app.get("/session/live")["session_id"]
    return [t["user_input"] for t in app.post("/load", {"session_id": sid})["turn_log"]]


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("fault", ["error", "drop"])
def test_failed_reply_reports_an_error_and_the_retry_works(playing, fault, stream):
    before = playing.get("/session/live")["turn_count"]
    playing.mock.fault = fault
    playing.mock.narrate = lambda _p: beat("The gate opens a crack and")
    if stream:
        last = playing.stream_turn("I open the gate.")[-1]
        assert last["type"] == "error", last
    else:
        error = playing.turn("I open the gate.").get("error")
        assert error and "rate limited" not in error
    assert playing.get("/session/live")["turn_count"] == before

    # Straight away: a player who restarts their model should not be locked out.
    playing.mock.fault = None
    playing.mock.narrate = lambda _p: beat()
    assert playing.turn("I open the gate.")["turn_count"] == before + 1
    assert _transcript(playing).count("I open the gate.") == 1


def test_malformed_reply_never_leaks_wire_format(playing):
    playing.mock.fault = "malformed"
    result = playing.turn("I open the gate.")
    shown = str(result.get("narration_text") or "") + json.dumps(result.get("panels") or [])
    assert "<ledger" not in shown and "<present" not in shown
    playing.mock.fault = None
    playing.settle()
    assert not playing.turn("I wait.").get("error")


def test_stalled_model_leaves_the_app_responsive_and_stoppable(playing):
    before = playing.get("/session/live")["turn_count"]
    asked = len(playing.mock.narrator_prompts())
    playing.mock.fault = "stall"
    url = f"http://127.0.0.1:{playing.port}/api"

    def _watch() -> None:
        # A short read timeout drops the connection, which is what Stop does.
        try:
            with httpx.stream(
                "POST", url + "/turn", json={"user_input": "I open the gate.", "stream": True},
                timeout=httpx.Timeout(10, read=6),
            ) as response:
                for _ in response.iter_lines():
                    pass
        except httpx.TimeoutException:
            pass

    reader = threading.Thread(target=_watch, daemon=True)
    reader.start()
    deadline = time.time() + 20
    while len(playing.mock.narrator_prompts()) == asked and time.time() < deadline:
        time.sleep(0.05)
    assert len(playing.mock.narrator_prompts()) > asked, "the model was never asked"
    time.sleep(0.5)
    assert httpx.get(url + "/ping", timeout=3).status_code == 200
    reader.join(20)

    playing.mock.fault = None
    deadline = time.time() + 10
    while True:
        retry = playing.http.post("/turn", json={"user_input": "I step back."})
        if retry.status_code != 409 or time.time() > deadline:
            break
        time.sleep(0.2)
    assert retry.status_code == 200, retry.text
    assert retry.json()["turn_count"] == before + 1


def test_short_replies_do_not_end_in_a_context_window_error(app):
    """Each retry asks for a longer reply. On an 8K model that used to leave no room for the story."""
    app.play_world()
    replies = iter(["Fog.", "Fog, still."])
    app.mock.narrate = lambda _p: beat(next(replies)) if replies.__length_hint__() else beat()
    reply = app.turn("I wait.")
    assert "error" not in reply, reply["error"]
    assert len(app.mock.narrator_prompts()) == 3
