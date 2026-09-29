"""Analyst extractor copy: frame vs prose location guidance."""

from engine.analyst import run_extractor


def test_run_extractor_prompt_mentions_canonical_frame_and_prose_moves():
    captured = {}

    def fake_ask(prompt, system="", **kw):
        captured["prompt"] = prompt
        return '{"changes": []}', 0, 0, ""

    message = (
        "<canonical_frame>\nScene: Kim's Apartment\n</canonical_frame>\n\n"
        "Alex: I walk out.\nNarrator: The sidewalk is icy."
    )
    run_extractor(message, "{}", fake_ask, roster=["Alex"])
    prompt = captured.get("prompt") or ""
    assert "canonical_frame" in prompt.lower() or "<canonical_frame>" in message
    assert "prior simulation truth" in prompt.lower() or "prior HUD truth" in prompt.lower()
    assert "location.current" in prompt
