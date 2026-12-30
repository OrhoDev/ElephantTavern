"""The model server that Setup starts itself is on its own port. Stories have to find it there."""

from __future__ import annotations

import json
import subprocess
from urllib.parse import urlparse

import pytest

from tests.helpers.mock_model import MODEL


@pytest.fixture
def own_server(bare_app):
    """What the app writes down after starting its server. The test model answers in its place."""
    app = bare_app
    app.stop()
    app.env = {"OLLAMA_BASE_URL": ""}
    process = subprocess.Popen(["sleep", "300"])  # the app stops this one when it closes
    record = {"pid": process.pid, "port": urlparse(app.mock.url).port}
    (app.data / "ollama_child.json").write_text(json.dumps(record), encoding="utf-8")
    app.start()
    yield app
    process.kill()
    process.wait()


def test_the_model_from_the_one_button_setup_plays_and_survives_a_restart(own_server):
    app = own_server
    server = next(s for s in app.get("/settings/local/discover")["servers"] if s["id"] == "ollama-app")
    picked = {"server_id": server["id"], "model": MODEL}
    smoke = app.post("/settings/local/smoke", picked)
    app.post("/settings/local/accept", {**picked, "smoke": smoke, "structured": "same"})
    app.play_world()
    first = app.turn("I help Ren stack the crates.")
    assert first.get("narration_text"), first.get("error")
    app.settle()
    session = app.post("/save")["session_id"]
    app.restart()
    app.post("/load", {"session_id": session})
    second = app.turn("I look at the carts.")
    assert second.get("narration_text"), second.get("error")
