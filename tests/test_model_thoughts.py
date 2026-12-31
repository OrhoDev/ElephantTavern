"""What a model thinks, or how its reply is cut into pieces, must not change the story."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

from engine.llm_router import ask_stream, ask_sync
from engine.llm_router.thoughts import without_thoughts
from engine.model_config import FallbackChain, ModelAssignment

STORY = "Fog rolls in.\n\n<Ren>Hold < this.</Ren>\n\nA think piece."
THOUGHT = ["<think>\nThe player wants <Ren> to speak.\n</think>\n\n", "The player wants rope. <Ren> speaks.\n</think>\n\n", ""]


def _chain(count):
    names = ["gemini", "groq"][:count]
    return names, {"narrator": FallbackChain([ModelAssignment(n, "m", max_tokens=9, temperature=0.1) for n in names])}


def _stream(*sources):
    names, chain = _chain(len(sources))

    async def source(items):
        for item in items:
            if isinstance(item, Exception):
                raise item
            yield item

    async def call(assignment, *_a, **_k):
        return source(sources[names.index(assignment.provider)])

    async def run():
        with patch("engine.llm_router._provider_skip_reason", return_value=None), patch(
            "engine.llm_router._call_provider_stream", side_effect=call
        ):
            return "".join([p async for p in ask_stream("narrator", "x", routing_config=chain)])

    return asyncio.run(run())


@pytest.mark.parametrize("size", [1, 3, 7, 500])
@pytest.mark.parametrize("thought", THOUGHT)
def test_thoughts_stay_out_and_blank_lines_stay_in(thought, size):
    reply = thought + STORY
    assert _stream([reply[i : i + size] for i in range(0, len(reply), size)]) == STORY


@pytest.mark.parametrize("thought", THOUGHT)
def test_a_reply_in_one_piece(thought):
    _names, chain = _chain(1)
    with patch("engine.llm_router._provider_skip_reason", return_value=None), patch(
        "engine.llm_router._call_provider_sync", return_value=(thought + STORY, 1, 1, "ok")
    ):
        assert ask_sync("narrator", "x", routing_config=chain)[0] == STORY


def test_thinking_without_an_answer_counts_as_no_reply():
    assert without_thoughts("<think>Still thinking about the rope") == ""
    assert _stream(["<think>Still", " thinking"], ["Rain falls."]) == "Rain falls."


def test_a_reply_that_breaks_off_keeps_its_story_without_the_thoughts():
    prose = ("Ren steps into the hall and the room goes quiet. " * 6).strip()
    assert _stream(["<think>Hm.</think>\n", prose, ConnectionError("closed")], ["Rain falls."]) == prose
