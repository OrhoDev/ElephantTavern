"""Live narrator is tagged prose only."""

from engine.context.prompts.system import compile_system_prompt


def test_system_prompt_stays_tagged_when_old_json_prefs_are_set():
    ctx = {
        "characters": [{"name": "Kim Pine", "is_player": False}],
        "state_manager": None,
        "narration_structured_output": True,
        "session_prefs": {"narration_output_format": "structured_json"},
        "_narration_output_mode": "structured_json",
    }
    system = compile_system_prompt("tier3", "Scott", ctx, {})
    assert "roster element tags" in system
    assert (
        "<Kim Pine>The radiator just kicked the pipe. I'm not getting up. "
        "Pass me the tape before it rolls under the couch.</>"
    ) in system
    assert "[[Kim Pine]]" not in system
    assert "JSON object" not in system
