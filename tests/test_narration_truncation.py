"""Truncated structured narrator JSON detection and output token budget."""

from engine.narration_pacing import resolve_narrator_max_tokens
from engine.narration_panels.repair import narrator_json_looks_truncated


def test_narrator_json_looks_truncated_incomplete_object():
    raw = '{"narration": "Ren delivers a single'
    assert narrator_json_looks_truncated(raw) is True


def test_narrator_json_looks_truncated_complete_object():
    raw = '{"narration": "Ren delivers a rimshot.", "dialogue": []}'
    assert narrator_json_looks_truncated(raw) is False


def test_resolve_narrator_max_tokens_default_when_unset():
    from engine.narration_pacing import narration_max_completion_tokens

    assert resolve_narrator_max_tokens({}) == narration_max_completion_tokens({})
    assert resolve_narrator_max_tokens({}) == 2560 + 256
    assert resolve_narrator_max_tokens({}, assignment_max=384) == 384
    assert resolve_narrator_max_tokens({}, assignment_max=0) == narration_max_completion_tokens({})


def test_resolve_narrator_max_tokens_follows_prose_tier_and_combat():
    brief = {"session_prefs": {"narration_verbosity": "brief"}}
    assert resolve_narrator_max_tokens(brief) == 2048 + 256
    fight = {"session_prefs": {"narration_verbosity": "brief"}, "combat_active": True}
    assert resolve_narrator_max_tokens(fight) == 3072 + 256


def test_resolve_narrator_max_tokens_explicit_session_cap():
    ctx = {"token_economy": {"narration_max_tokens": 512}}
    assert resolve_narrator_max_tokens(ctx) == 512


def test_resolve_narrator_max_tokens_zero_means_no_cap():
    ctx = {"token_economy": {"narration_max_tokens": 0}}
    assert resolve_narrator_max_tokens(ctx) == 0
