"""How long to wait for a model on the player's own machine.

It can read a long prompt for minutes without a word, and it answers one request at a
time: a question nobody waits for any more still holds up the reply behind it.
"""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple

# The browser stops a turn after ten silent minutes. Ending first gives the clearer message.
SILENCE_S = 580.0
# Reading one finished turn for memory, and how long the next turn waits for that.
ANALYST_S = 900.0
ANALYST_WAIT_S = 580.0
TOO_SLOW = "The local model gave no answer for 10 minutes. A smaller model or a shorter context is faster."

_MISSES_IN_A_ROW = 2
_QUESTIONS_SKIPPED = 20
_missed: Dict[str, int] = {}


def request_timeout(seconds: Any = None) -> Tuple[float, float]:
    """``(connect, silence)`` for one request. When it runs out the model stops working on it."""
    return 10.0, float(seconds or SILENCE_S)


def local_model(task: str, routing_config: Optional[dict] = None) -> str:
    """The model on this machine that does ``task``, or '' when a service does it."""
    from engine.llm_router import get_routing_config
    from engine.llm_router.cooldowns import is_local_provider

    chain = (routing_config or get_routing_config()).get(task)
    first = chain.primary() if chain else None
    return f"{first.provider}/{first.model}" if first and is_local_provider(first.provider) else ""


def _worth_asking(key: str) -> bool:
    """False for a while after this model twice missed this question."""
    missed = _missed.get(key, 0)
    if missed < _MISSES_IN_A_ROW:
        return True
    _missed[key] = missed + 1 if missed < _MISSES_IN_A_ROW + _QUESTIONS_SKIPPED else _MISSES_IN_A_ROW - 1
    return False


async def ask_before_reply(
    ask: Callable[..., Awaitable[tuple]],
    name: str,
    prompt: str,
    *,
    seconds: float,
    local_seconds: float,
    routing_config: Optional[dict] = None,
    **kwargs: Any,
) -> tuple:
    """A small question the player waits for. Raises ``TimeoutError`` when no answer came in time.

    A model on this machine that keeps missing it is left alone for a while: every
    miss is a wait for nothing.
    """
    local = local_model("analyst", routing_config)
    key, limit = f"{local} {name}", local_seconds if local else seconds
    if local and not _worth_asking(key):
        raise asyncio.TimeoutError
    try:
        answer = await asyncio.wait_for(
            ask("analyst", prompt, routing_config=routing_config, local_seconds=limit, **kwargs), limit
        )
    except asyncio.TimeoutError:
        _missed[key] = _missed.get(key, 0) + 1
        raise
    _missed[key] = _missed.get(key, 0) + 1 if TOO_SLOW in str(answer[0]) else 0
    return answer
