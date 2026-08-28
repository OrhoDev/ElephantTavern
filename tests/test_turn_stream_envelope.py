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
