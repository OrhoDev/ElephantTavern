"""Truncated structured narrator JSON detection and output token budget."""

from engine.narration_pacing import resolve_narrator_max_tokens
from engine.narration_panels.repair import narrator_json_looks_truncated


def test_narrator_json_looks_truncated_incomplete_object():
    raw = '{"narration": "Kim delivers a single'
    assert narrator_json_looks_truncated(raw) is True


def test_narrator_json_looks_truncated_complete_object():
    raw = '{"narration": "Kim delivers a rimshot.", "dialogue": []}'
    assert narrator_json_looks_truncated(raw) is False


def test_resolve_narrator_max_tokens_default_when_unset():
    assert resolve_narrator_max_tokens({}) == 0
    assert resolve_narrator_max_tokens({}, assignment_max=384) == 384
    assert resolve_narrator_max_tokens({}, assignment_max=0) == 0


def test_resolve_narrator_max_tokens_explicit_session_cap():
    ctx = {"token_economy": {"narration_max_tokens": 512}}
    assert resolve_narrator_max_tokens(ctx) == 512


def test_resolve_narrator_max_tokens_zero_means_no_cap():
    ctx = {"token_economy": {"narration_max_tokens": 0}}
    assert resolve_narrator_max_tokens(ctx) == 0
