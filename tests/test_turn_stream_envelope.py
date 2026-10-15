"""NDJSON stream envelope for /api/turn replay path."""

from __future__ import annotations

import asyncio
import json

from api.routers import play as play_mod


def test_replay_completed_turn_emits_sync_complete_ndjson():
    payload = {"panels": [{"kind": "system", "text": "ok"}], "request_id": "r1"}

    async def _collect():
        return [chunk async for chunk in play_mod._replay_completed_turn(payload)]

    lines = asyncio.run(_collect())
    assert len(lines) == 1
    assert lines[0].endswith("\n")
    row = json.loads(lines[0])
    assert row["type"] == "sync_complete"
    assert row["panels"][0]["text"] == "ok"


def test_turn_regenerate_request_accepts_stream_flag():
    req = play_mod.TurnRegenerateRequest(stream=True, user_input="hello")
    assert req.stream is True
    assert req.user_input == "hello"


def test_play_stream_ndjson_order_chunk_before_content_ready():
    """Contract: narrator chunks must precede content_ready (then API adds sync_complete)."""

    async def _collect_types():
        from engine.pipeline.turn import TurnPipeline

        tp = TurnPipeline.__new__(TurnPipeline)
        queue: asyncio.Queue = asyncio.Queue()
        tp.stream_events = queue
        await tp._emit_play_stream_phase("preparing", "Preparing turn…")
        await tp._emit_stream_event("chunk", text="Hello")
        await tp._emit_stream_event(
            "content_ready",
            narration_text="Hello",
            panels=[{"type": "narration", "text": "Hello"}],
        )
        types = []
        while not queue.empty():
            types.append((await queue.get()).get("type"))
        return types

    types = asyncio.run(_collect_types())
    assert types.index("chunk") < types.index("content_ready")
    assert types[0] == "stream_phase"
