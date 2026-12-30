"""A slow model on the player's own machine is waited for, and not kept busy for nothing."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from engine import local_pace
from engine.llm_router import _is_transient_transport_failure, ask_sync
from engine.model_config import FallbackChain, ModelAssignment
from engine.providers import local, local_openai


@pytest.fixture
def slow_server():
    """Answers after ``wait`` seconds, in both local dialects, and notices who hangs up."""

    class Handler(BaseHTTPRequestHandler):
        wait, asked, left = 0.0, 0, 0

        def do_POST(self):
            Handler.asked += 1
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            time.sleep(Handler.wait)
            body = json.dumps({"response": "Ready.", "done": True, "choices": [{"message": {"content": "Ready."}}]}).encode()
            try:
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                Handler.left += 1

        def log_message(self, *_a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Handler.url = f"http://127.0.0.1:{server.server_port}"
    yield Handler
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(local_pace, "_missed", {})


def _chain(provider="ollama"):
    return {"analyst": FallbackChain([ModelAssignment(provider=provider, model="small", max_tokens=0, temperature=0.1)])}


def test_a_local_model_gets_nearly_as_long_as_the_browser_waits():
    assert local_pace.request_timeout() == (10.0, 580.0)
    assert local_pace.ANALYST_S > local_pace.ANALYST_WAIT_S >= 580


@pytest.mark.parametrize("provider", ["ollama", "local_openai"])
def test_a_silent_model_is_not_asked_the_same_thing_twice(slow_server, monkeypatch, provider):
    monkeypatch.setattr(local_pace, "SILENCE_S", 0.2)
    monkeypatch.setattr("engine.llm_router._provider_skip_reason", lambda *_a, **_k: "")
    monkeypatch.setattr("engine.local_accept.base_url_for", lambda *_a: slow_server.url)
    slow_server.wait = 0.6
    answer = ask_sync("analyst", "Hello?", routing_config=_chain(provider))[0]
    assert local_pace.TOO_SLOW in answer and not _is_transient_transport_failure(local_pace.TOO_SLOW)
    assert slow_server.asked == 1


@pytest.mark.parametrize("module", [local, local_openai])
def test_a_question_nobody_waits_for_is_dropped(slow_server, module):
    slow_server.wait = 0.5
    text, *_ = module.ask("Hello?", model="small", base_url=slow_server.url, local_seconds=0.1)
    assert local_pace.TOO_SLOW in text
    slow_server.wait = 0.0
    assert module.ask("Hello?", model="small", base_url=slow_server.url)[0] == "Ready."


def test_a_question_the_local_model_keeps_missing_is_left_alone_for_a_while():
    async def slow(*_a, **_k):
        await asyncio.sleep(1)

    async def quick(*_a, **_k):
        return "yes", 1, 1, "ok"

    def put(ask, provider="ollama", name="rolls"):
        try:
            return asyncio.run(local_pace.ask_before_reply(
                ask, name, "?", seconds=0.02, local_seconds=0.02, routing_config=_chain(provider)
            ))[0]
        except asyncio.TimeoutError:
            return None

    assert [put(slow), put(slow)] == [None, None]
    assert put(quick, name="secrets") == "yes", "another question may be smaller"
    skipped = 0
    while put(quick) is None:
        skipped += 1
    assert skipped == 21
    assert put(slow) is None and put(quick) == "yes", "one miss is no pattern"
    for _ in range(3):
        assert put(slow, "openrouter") is None
    assert put(quick, "openrouter") == "yes", "a service has no queue of ours"


def test_an_online_service_never_sees_the_local_limit(monkeypatch):
    from engine.llm_router import _provider_call_kwargs

    kwargs = {"local_seconds": 5, "temperature": 0.1}
    chain = lambda provider: _chain(provider)["analyst"].primary()  # noqa: E731
    assert "local_seconds" not in _provider_call_kwargs(chain("openrouter"), kwargs)
    assert _provider_call_kwargs(chain("ollama"), kwargs)["local_seconds"] == 5


def test_the_next_line_waits_for_a_slow_local_model_and_keeps_its_work(monkeypatch):
    from fastapi import HTTPException

    from api.routers import play
    from api.state import GAME_SESSION, current_analyst_generation

    monkeypatch.setitem(GAME_SESSION, "analyst_generation", 3)
    monkeypatch.setattr(local_pace, "local_model", lambda *_a: "ollama/small")
    monkeypatch.setattr(local_pace, "ANALYST_WAIT_S", 3)
    waits = []

    async def busy(seconds):
        waits.append(seconds)
        await asyncio.sleep(0)
        return len(waits) == 9

    monkeypatch.setattr(play, "await_idle_analyst", busy)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(play._await_prior_analyst())
    assert caught.value.status_code == 409 and "this computer" in caught.value.detail
    assert waits == [1.0] * 3 and current_analyst_generation() == 3

    class Gone:
        async def receive(self):
            return {"type": "http.disconnect"}

    with pytest.raises(HTTPException) as caught:
        asyncio.run(play._await_prior_analyst(Gone()))
    assert caught.value.status_code == 499
