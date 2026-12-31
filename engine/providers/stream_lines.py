"""Read a provider's stream without blocking the event loop.

``iter_lines`` of a ``requests`` response waits between lines. Read on the loop, a model
that stalls freezes every other request for as long as it stalls, Stop and the health
check included.
"""

from __future__ import annotations

import asyncio
import threading
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Callable, Tuple

import httpx


@asynccontextmanager
async def post_local(url: str, payload: dict, timeout: Tuple[float, float]) -> AsyncIterator[httpx.Response]:
    """Open a reply from a model on the player's own machine. ``timeout`` is ``(connect, silence)``.

    Leaving the block hangs up, also while the model still reads the prompt. That is how
    it learns that nobody waits any more, and is free for the next question.
    """
    connect, silence = timeout
    async with httpx.AsyncClient(timeout=httpx.Timeout(silence, connect=connect)) as client:
        async with client.stream("POST", url, json=payload) as response:
            yield response


async def iter_lines_off_loop(open_response: Callable[[], Any]) -> AsyncIterator[bytes]:
    """Yield the non-empty lines of the response ``open_response`` returns.

    Both the open and the reads happen on one daemon thread, so a stalled server
    cannot hold up shutdown. Errors from either are raised here.
    """
    loop = asyncio.get_running_loop()
    lines: asyncio.Queue = asyncio.Queue()
    stopped = threading.Event()
    done = object()

    def _put(item: Any) -> None:
        try:
            loop.call_soon_threadsafe(lines.put_nowait, item)
        except RuntimeError:
            stopped.set()  # the loop closed

    def _read() -> None:
        response = None
        try:
            response = open_response()
            for line in response.iter_lines():
                if stopped.is_set():
                    return
                if line:
                    _put(line)
            _put(done)
        except Exception as exc:
            _put(exc)
        finally:
            close = getattr(response, "close", None)
            if close:
                close()

    threading.Thread(target=_read, name="provider-stream", daemon=True).start()
    try:
        while True:
            item = await lines.get()
            if item is done:
                return
            if isinstance(item, Exception):
                raise item
            yield item
    finally:
        stopped.set()
