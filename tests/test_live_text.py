"""A reply reaches the player while it is being written, and Stop reaches the model."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from engine.llm_router import StreamRestart, ask_stream, get_last_stream_usage
from engine.llm_router.thoughts import without_thoughts
from engine.model_config import FallbackChain, ModelAssignment
from engine.providers import local, local_openai

PIECES = ["Fog", " rolls in.", "\n\n", "Ren", " waits."]


@pytest.fixture
def server():
    """A local model in both dialects. ``steps`` lets one more piece out at a time."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        steps, plain, status, read_first = threading.Semaphore(0), False, 200, 0.0
        left, asked = threading.Event(), {}

        def do_POST(self):
            Handler.asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            openai = "chat" in self.path
            gone = threading.Thread(target=self._watch, daemon=True)
            gone.start()
            if Handler.read_first:
                Handler.left.wait(Handler.read_first)
                return
            self.send_response(Handler.status)
            self.send_header("Connection", "close")
            self.end_headers()
            if Handler.plain:
                self.wfile.write(json.dumps({"choices": [{"message": {"content": "".join(PIECES)}}]}).encode())
                return
            for piece in PIECES:
                if not Handler.steps.acquire(timeout=5):
                    return
                row = {"choices": [{"delta": {"content": piece}}]} if openai else {"response": piece}
                self._send(row, openai)
            usage = {"prompt_tokens": 7, "completion_tokens": 5}
            self._send({"choices": [], "usage": usage} if openai else
                       {"response": "", "done": True, "prompt_eval_count": 7, "eval_count": 5}, openai)
            if openai:
                self.wfile.write(b"data: [DONE]\n\n")

        def _send(self, row, openai):
            text = json.dumps(row)
            self.wfile.write((f"data: {text}\n\n" if openai else text + "\n").encode())
            self.wfile.flush()

        def _watch(self):
            try:
                if self.connection.recv(1) == b"":
                    Handler.left.set()
            except OSError:
                Handler.left.set()

        def log_message(self, *_a):
            pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    http.daemon_threads = True
    threading.Thread(target=http.serve_forever, daemon=True).start()
    Handler.url = f"http://127.0.0.1:{http.server_port}"
    yield Handler
    http.shutdown()
    http.server_close()


def _routed(monkeypatch, server, provider):
    monkeypatch.setattr("engine.llm_router._provider_skip_reason", lambda *_a, **_k: "")
    monkeypatch.setattr("engine.local_accept.base_url_for", lambda *_a: server.url)
    return {"narrator": FallbackChain([ModelAssignment(provider=provider, model="small", max_tokens=0, temperature=0.1)])}


@pytest.mark.parametrize("provider", ["ollama", "local_openai"])
def test_each_piece_arrives_before_the_next_one_is_written(server, monkeypatch, provider):
    chain = _routed(monkeypatch, server, provider)

    async def read():
        got = []
        server.steps.release()
        async for piece in ask_stream("narrator", "Go on.", routing_config=chain):
            got.append(piece)
            server.steps.release()
        return got, get_last_stream_usage()

    got, usage = asyncio.run(asyncio.wait_for(read(), 10))
    assert got == PIECES, "a blank line is part of the reply"
    assert usage == (7, 5)


@pytest.mark.parametrize("module", [local, local_openai])
@pytest.mark.parametrize("reading", [True, False])
def test_stop_hangs_up_on_the_model(server, module, reading):
    """Also while it still reads the prompt and has not sent a word."""
    server.read_first = 8.0 if reading else 0.0
    server.steps.release()

    async def stop():
        async def read():
            async for _ in module.ask_stream("Hello?", model="small", base_url=server.url):
                pass

        task = asyncio.create_task(read())
        await asyncio.sleep(0.3)
        began = time.monotonic()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await asyncio.to_thread(server.left.wait, 3), "the model was left working"
        return time.monotonic() - began

    assert asyncio.run(stop()) < 2


def test_a_server_that_cannot_stream_or_refuses_is_still_understood(server):
    async def read():
        return [p async for p in local_openai.ask_stream("Hello?", model="small", base_url=server.url)]

    server.plain = True
    assert "".join(asyncio.run(read())) == "".join(PIECES)
    server.status = 500
    assert asyncio.run(read()) == ["API Error: HTTP 500"]


def _pieces(sources):
    """The router's pieces, with one provider per source."""
    names = ["gemini", "groq"][: len(sources)]
    chain = {"narrator": FallbackChain([ModelAssignment(n, "m", max_tokens=9, temperature=0.1) for n in names])}

    async def source(items):
        for item in items:
            if isinstance(item, Exception):
                raise item
            yield item

    async def call(assignment, *_a, **_k):
        return source(sources[names.index(assignment.provider)])

    return chain, call


def test_the_screen_is_cleared_when_another_model_starts_over():
    from engine.pipeline.turn_narration_stage import NarrationStages

    chain, call = _pieces([["Ren steps", ConnectionError("socket closed")], ["Rain ", "falls."]])
    stage = NarrationStages()

    async def run():
        stage.stream_events = asyncio.Queue()
        stage.tc = SimpleNamespace(context={"turn_count": 1}, user_input="I wait.", routing_config=chain,
                                   diagnostics={}, turn_p_tokens=0, turn_c_tokens=0)
        with patch("engine.llm_router._provider_skip_reason", return_value=None), patch(
            "engine.llm_router._call_provider_stream", side_effect=call
        ):
            text, _status = await stage._narrator_llm_call("prompt", "", {})
        events = [stage.stream_events.get_nowait() for _ in range(stage.stream_events.qsize())]
        return text, [e.get("text") or e["type"] for e in events]

    text, events = asyncio.run(run())
    assert text == "Rain falls."
    assert events == ["meta", "Ren steps", "stream_clear", "Rain ", "falls."]


def test_a_story_may_speak_of_a_rate_limit():
    chain, call = _pieces([["The guild has", " a rate limit", " on salt."]])

    async def run():
        with patch("engine.llm_router._provider_skip_reason", return_value=None), patch(
            "engine.llm_router._call_provider_stream", side_effect=call
        ):
            return [p async for p in ask_stream("narrator", "x", routing_config=chain)]

    assert "".join(asyncio.run(run())) == "The guild has a rate limit on salt."


STORY = "Fog rolls in.\n\n<Ren>Hold < this.</Ren> A think piece."


@pytest.mark.parametrize("size", [1, 3, 7, 500])
@pytest.mark.parametrize("reply, restarts", [
    ("<think>\nThe player wants <Ren> to speak.\n</think>\n\n" + STORY, 0),
    ("The player wants rope. <Ren> speaks.\n</think>\n\n" + STORY, 1),  # the prompt opened the tag
    (STORY, 0),
])
def test_a_model_s_thoughts_stay_out_of_the_story(reply, restarts, size):
    pieces = [reply[i : i + size] for i in range(0, len(reply), size)]
    chain, call = _pieces([pieces])

    async def run():
        kept, count = [], 0
        with patch("engine.llm_router._provider_skip_reason", return_value=None), patch(
            "engine.llm_router._call_provider_stream", side_effect=call
        ):
            async for piece in ask_stream("narrator", "x", routing_config=chain):
                if isinstance(piece, StreamRestart):
                    kept.clear()
                    count += 1
                else:
                    kept.append(piece)
        return "".join(kept), count

    text, count = asyncio.run(run())
    assert text == STORY
    assert count == (restarts if size < len(reply) else 0)
    assert without_thoughts(reply) == STORY


def test_thinking_without_an_answer_counts_as_no_reply():
    assert without_thoughts("<think>Still thinking about the rope") == ""
    chain, call = _pieces([["<think>Still", " thinking"], ["Rain falls."]])

    async def run():
        with patch("engine.llm_router._provider_skip_reason", return_value=None), patch(
            "engine.llm_router._call_provider_stream", side_effect=call
        ):
            return [p async for p in ask_stream("narrator", "x", routing_config=chain)]

    assert asyncio.run(run()) == ["Rain falls."]
