"""Narrator output format resolution."""

from engine.narration_output_format import (
    narration_output_format_from_context,
    sync_narration_output_mode,
)
from engine.narration_panels.pacing import resolve_narrator_output_mode


def test_default_is_tagged_prose():
    assert narration_output_format_from_context({}) == "tagged_prose"
    ctx: dict = {}
    assert sync_narration_output_mode(ctx) == "tagged_prose"
    assert ctx["_narration_output_mode"] == "tagged_prose"


def test_session_pref_structured_json_ignored():
    ctx = {"session_prefs": {"narration_output_format": "structured_json"}}
    assert narration_output_format_from_context(ctx) == "tagged_prose"
    assert resolve_narrator_output_mode(ctx) == "tagged_prose"


def test_legacy_structured_output_false_still_tagged():
    ctx = {"narration_structured_output": False}
    assert narration_output_format_from_context(ctx) == "tagged_prose"
    assert resolve_narrator_output_mode(ctx) == "tagged_prose"
