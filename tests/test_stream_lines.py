"""Provider streams are read off the event loop."""

from __future__ import annotations

import asyncio
import threading

import pytest

from engine.providers.stream_lines import iter_lines_off_loop


class _Response:
    def __init__(self, lines):
        self._lines = lines
        self.closed = threading.Event()

    def iter_lines(self):
        yield from self._lines()

    def close(self):
        self.closed.set()


def test_loop_keeps_running_while_the_server_stalls():
    release = threading.Event()

    def lines():
        yield b"one"
        release.wait(5)
        yield b"two"

    async def run():
        got = []

        async def read():
            async for line in iter_lines_off_loop(lambda: _Response(lines)):
                got.append(line)

        task = asyncio.create_task(read())
        await asyncio.sleep(0.05)
        assert got == [b"one"]  # the loop got control back mid-stream
        release.set()
        await asyncio.wait_for(task, 5)
        return got

    assert asyncio.run(run()) == [b"one", b"two"]


def test_error_after_some_lines_reaches_the_caller():
    def lines():
        yield b"one"
        raise ConnectionError("reset")

    async def run():
        async for _ in iter_lines_off_loop(lambda: _Response(lines)):
            pass

    with pytest.raises(ConnectionError):
        asyncio.run(run())


def test_stopping_early_closes_the_response():
    def lines():
        while True:
            yield b"more"

    response = _Response(lines)

    async def run():
        stream = iter_lines_off_loop(lambda: response)
        await stream.__anext__()
        await stream.aclose()

    asyncio.run(run())
    assert response.closed.wait(5)
