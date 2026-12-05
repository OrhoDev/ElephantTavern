"""Live narrator is tagged prose only."""

from engine.context.prompts.system import compile_system_prompt


def test_system_prompt_stays_tagged_when_old_json_prefs_are_set():
    ctx = {
        "characters": [{"name": "Ren Carver", "is_player": False}],
        "state_manager": None,
        "narration_structured_output": True,
        "session_prefs": {"narration_output_format": "structured_json"},
        "_narration_output_mode": "structured_json",
    }
    system = compile_system_prompt("tier3", "Mira", ctx, {})
    kernel, _, contract = system.partition("<output_contract>")
    assert "exact display name" in kernel.lower()
    assert "<Ren Carver>Spoken line here.</Ren Carver>" in contract
    assert "Ren Carver" not in kernel
    assert "<Name>Spoken line here.</>" not in system
    assert "[[Ren Carver]]" not in system
    assert "JSON object" not in system
