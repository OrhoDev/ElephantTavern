"""Scratchpad capture and the open-sim text that must stay whole."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from engine.providers.openai_compat import _message_reasoning, take_reasoning, _pending_reasoning


def test_message_reasoning_reads_the_compat_scratchpad():
    assert _message_reasoning(None) == ""
    assert _message_reasoning(SimpleNamespace(content="prose")) == ""
    assert _message_reasoning(
        SimpleNamespace(content="prose", reasoning_content="  the sidewalk is still the Chapel  ")
    ).strip() == "the sidewalk is still the Chapel"
    assert _message_reasoning(
        SimpleNamespace(content="prose", model_extra={"reasoning": "kept the band"})
    ) == "kept the band"


def test_take_reasoning_clears_the_pending_pad():
    _pending_reasoning.set("once")
    assert take_reasoning() == "once"
    assert take_reasoning() == ""


def test_open_sim_keeps_the_system_prompt_whole():
    path = Path(__file__).resolve().parents[1] / "scripts" / "open_play_sim.py"
    if not path.is_file():
        pytest.skip("local open-sim script is not in this checkout")
    spec = importlib.util.spec_from_file_location("open_play_sim_trace", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    law = "SITE MOVE " + ("x" * 13000)
    packed = mod._jsonable({
        "narrator_system": law,
        "narration_prompt": "y" * 13000,
        "note": "z" * 13000,
    })
    assert packed["narrator_system"] == law
    assert packed["narration_prompt"] == "y" * 13000
    assert packed["note"].endswith("…[truncated]")
