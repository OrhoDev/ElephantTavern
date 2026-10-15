"""Anthropic ask_stream: incremental tool input_json deltas for structured narrator."""

from __future__ import annotations

import asyncio
import sys
import types
from types import SimpleNamespace

from engine.engine_anthropic import _stream_delta_piece, ask_stream


def _delta_event(partial_json: str):
    return {
        "type": "content_block_delta",
        "delta": {"type": "input_json_delta", "partial_json": partial_json},
    }


def test_stream_delta_piece_accumulates_tool_json_fragments():
    parts = []
    for frag in ('{"narration":"Hello', ' world"}'):
        piece = _stream_delta_piece(_delta_event(frag))
        assert piece == frag
        parts.append(piece)
    assert "".join(parts) == '{"narration":"Hello world"}'


def test_stream_delta_piece_ignores_non_delta_events():
    assert _stream_delta_piece({"type": "message_start"}) == ""
    assert _stream_delta_piece(SimpleNamespace(type="ping")) == ""


async def _collect_ask_stream(**kwargs):
    out = []
    async for chunk in ask_stream("prompt", system="sys", api_key="test-key", **kwargs):
        out.append(chunk)
    return out


def test_ask_stream_yields_multiple_tool_deltas_before_final(monkeypatch):
    events = [
        _delta_event('{"narration":"A'),
        _delta_event(' chunk"}'),
    ]
    final_doc = {"narration": "A chunk"}

    class FakeStream:
        def __init__(self):
            self._i = 0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def __aiter__(self):
            return self

        async def __anext__(self):
            if self._i >= len(events):
                raise StopAsyncIteration
            ev = events[self._i]
            self._i += 1
            return ev

        async def get_final_message(self):
            return SimpleNamespace(
                content=[
                    SimpleNamespace(
                        type="tool_use",
                        input=final_doc,
                    )
                ],
                usage=SimpleNamespace(
                    cache_creation_input_tokens=0,
                    cache_read_input_tokens=0,
                ),
            )

    class FakeMessages:
        def stream(self, **_kw):
            return FakeStream()

    class FakeClient:
        messages = FakeMessages()

    fake_anthropic = types.ModuleType("anthropic")
    fake_anthropic.AsyncAnthropic = lambda api_key: FakeClient()
    monkeypatch.setitem(sys.modules, "anthropic", fake_anthropic)

    schema = {
        "type": "object",
        "properties": {"narration": {"type": "string"}},
        "required": ["narration"],
    }
    chunks = asyncio.run(
        _collect_ask_stream(
            json_schema=schema,
            json_schema_name="narration_spliced",
        )
    )
    assert len(chunks) >= 2
    assert chunks[0] == '{"narration":"A'
    assert "".join(chunks) == '{"narration":"A chunk"}'
