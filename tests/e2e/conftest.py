"""Run the real server process against a throwaway data folder and the mock model."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Iterator, Optional

import httpx
import pytest

from tests.helpers.mock_model import MODEL, MockModel

ROOT = Path(__file__).resolve().parents[2]
CHAT_TASKS = ("narrator", "analyst", "classifier", "referee", "intent")


def seed_data_dir(data: Path) -> None:
    """What a first launch of the desktop build puts in the data folder."""
    tracked = subprocess.check_output(
        ["git", "ls-files", "elephantavern.json", "library", "worlds/ashfall_crossing"], cwd=ROOT, text=True
    ).splitlines()
    for rel in tracked:
        target = data / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, target)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class App:
    """The API server as its own process, so restarts are real."""

    def __init__(
        self, data: Path, mock: MockModel, root: Path = ROOT, packaged: Optional[Path] = None
    ) -> None:
        self.data = data
        self.root = root
        self.packaged = packaged
        self.mock = mock
        self.port = _free_port()
        self.log = data / "server.log"
        self.proc: Optional[subprocess.Popen] = None
        self.env: dict[str, str] = {}
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{self.port}/api", timeout=40)

    def start(self) -> "App":
        env = {k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "_TOKEN"))}
        env.update(
            ELEPHANTTAVERN_DATA_DIR=str(self.data),
            OLLAMA_BASE_URL=self.mock.url,
            PYTHONUNBUFFERED="1",
        )
        env.update(self.env)
        command = [sys.executable, "-m", "uvicorn", "api._app_main:app", "--port", str(self.port)]
        if self.packaged:
            command = [str(self.packaged), "--no-browser", "--port", str(self.port), "--tls-port", "0"]
        with self.log.open("ab") as out:
            self.proc = subprocess.Popen(
                command,
                cwd=self.root, env=env, stdout=out, stderr=out,
            )
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                if self.http.get("/ping", timeout=1).status_code == 200:
                    return self
            except httpx.HTTPError:
                time.sleep(0.1)
            if self.proc.poll() is not None:
                break
        raise RuntimeError("server did not start:\n" + self.log.read_text(errors="replace")[-3000:])

    def stop(self, *, hard: bool = False) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.kill() if hard else self.proc.terminate()
            self.proc.wait(20)

    def restart(self, *, hard: bool = False) -> None:
        self.stop(hard=hard)
        self.start()

    def get(self, path: str, **kw: Any) -> Any:
        return self._ok(self.http.get(path, **kw))

    def post(self, path: str, body: Any = None) -> Any:
        return self._ok(self.http.post(path, json=body or {}))

    def _ok(self, response: httpx.Response) -> Any:
        assert response.status_code == 200, f"{response.request.url}: {response.text[:1500]}"
        return response.json()

    def finish_local_setup(self) -> Any:
        """The Setup sheet's path: save a URL, find the server, smoke test, accept."""
        self.post("/settings/local/url", {"base_url": self.mock.url})
        servers = self.get("/settings/local/discover")["servers"]
        server = next(s for s in servers if s["base_url"] == self.mock.url)
        picked = {"server_id": server["id"], "model": MODEL}
        smoke = self.post("/settings/local/smoke", picked)
        accepted = self.post("/settings/local/accept", {**picked, "smoke": smoke, "structured": "same"})
        return {"smoke": smoke, **accepted}

    def use_ollama_mock(self) -> None:
        """Route every task to the mock over the Ollama protocol (the streaming one)."""
        for task in CHAT_TASKS:
            self.post(f"/settings/models/{task}", {"assignments": [{"provider": "ollama", "model": MODEL, "max_tokens": 900, "temperature": 0.0}]})

    def play_world(self, **extra: Any) -> Any:
        return self.post("/init", {
            "world": "ashfall_crossing",
            "characters": ["jordan_reed", "ren_carver"],
            "user_character": "jordan_reed",
            "persona_id": "jordan_reed",
            "scene": "Crossing Gate",
            "play_profile": "adaptive",
            **extra,
        })

    def turn(self, text: str, **extra: Any) -> Any:
        return self.post("/turn", {"user_input": text, "stream": False, **extra})

    def stream_turn(self, text: str) -> list[dict[str, Any]]:
        events = []
        with self.http.stream("POST", "/turn", json={"user_input": text, "stream": True}) as r:
            assert r.status_code == 200, r.read()
            for line in r.iter_lines():
                if line.strip():
                    events.append(json.loads(line))
        return events

    def settle(self) -> Any:
        """Wait for the background analyst, then return the live session."""
        deadline = time.time() + 30
        while time.time() < deadline:
            live = self.get("/session/live")
            if not live.get("pending_analyst"):
                return live
            time.sleep(0.1)
        raise AssertionError("analyst never finished")


@pytest.fixture
def mock_model() -> Iterator[MockModel]:
    mock = MockModel().start()
    yield mock
    mock.stop()


@pytest.fixture
def bare_app(tmp_path: Path, mock_model: MockModel) -> Iterator[App]:
    """A fresh install: seeded content, no model chosen yet."""
    data = tmp_path / "data"
    data.mkdir()
    seed_data_dir(data)
    app = App(data, mock_model).start()
    yield app
    app.stop()


@pytest.fixture
def app(bare_app: App) -> App:
    bare_app.finish_local_setup()
    return bare_app
