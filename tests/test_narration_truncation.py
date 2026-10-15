"""Truncated structured narrator JSON detection and output token budget."""

from engine.narration_pacing import (
    NARRATOR_MAX_TOKENS_DEFAULT,
    narration_max_completion_tokens,
    resolve_narrator_max_tokens,
)
from engine.narration_panels.repair import narrator_json_looks_truncated


def test_narrator_json_looks_truncated_incomplete_object():
    raw = '{"narration": "Kim delivers a single'
    assert narrator_json_looks_truncated(raw) is True


def test_narrator_json_looks_truncated_complete_object():
    raw = '{"narration": "Kim delivers a rimshot.", "dialogue": []}'
    assert narrator_json_looks_truncated(raw) is False


def test_resolve_narrator_max_tokens_default_when_unset():
    tier_cap = narration_max_completion_tokens({})
    assert resolve_narrator_max_tokens({}) == min(NARRATOR_MAX_TOKENS_DEFAULT, tier_cap)
    assert resolve_narrator_max_tokens({}, assignment_max=384) == 384
    assert resolve_narrator_max_tokens({}, assignment_max=8192) == tier_cap


def test_resolve_narrator_max_tokens_explicit_session_cap():
    ctx = {"token_economy": {"narration_max_tokens": 512}}
    assert resolve_narrator_max_tokens(ctx) == 512


def test_resolve_narrator_max_tokens_zero_means_generous_default():
    ctx = {"token_economy": {"narration_max_tokens": 0}}
    tier_cap = narration_max_completion_tokens(ctx)
    assert resolve_narrator_max_tokens(ctx) == min(NARRATOR_MAX_TOKENS_DEFAULT, tier_cap)
