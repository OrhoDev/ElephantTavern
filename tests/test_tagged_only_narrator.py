"""Live narrator is tagged prose only."""

from engine.context.prompts.system import compile_system_prompt
from engine.narration_panels.pacing import narration_uses_json_schema
from engine.narration_panels.schemas import structured_narration_enabled


def test_structured_narration_disabled_for_play():
    ctx = {"narration_structured_output": True, "session_prefs": {"narration_output_format": "structured_json"}}
    assert structured_narration_enabled(ctx) is False
    assert narration_uses_json_schema(ctx) is False


def test_system_prompt_has_tagged_contract():
    ctx = {
        "characters": [{"name": "Kim Pine", "is_player": False}],
        "state_manager": None,
    }
    system = compile_system_prompt("tier3", "Scott", ctx, {})
    assert "<Kim Pine>" in system or "Kim Pine" in system
    assert "Reply with one JSON object only" not in system
    assert "Wrap each NPC spoken line only inside a roster element tag" in system
