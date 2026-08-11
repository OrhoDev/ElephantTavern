import re

from engine.chat import normalize_sys_command
from engine.context import (
    _protocol_key_for_turn,
    compile_system_prompt,
    sanitize_kinetic_narration,
)


def test_character_dm_uses_dramatic_protocol_when_mechanics_off():
    ctx = {"chat_mode": "character_dm", "systems": {"techniques": False, "inventory": False}}
    assert _protocol_key_for_turn("tier2", ctx) == "dramatic"
    prompt = compile_system_prompt("tier2", "Joh Persona", context=ctx)
    assert "DRAMATIC_KINETIC" in prompt
    assert "KINETIC_RESOLUTION" not in prompt
    assert "INTERPERSONAL_DYNAMICS" not in prompt
    assert "SOUND/IMPACT" not in prompt or "never" in prompt.lower()


def test_character_dm_with_mechanics_on_uses_combat_protocol():
    ctx = {"chat_mode": "character_dm", "systems": {"techniques": True, "inventory": True}}
    assert _protocol_key_for_turn("tier2", ctx) == "combat"
    prompt = compile_system_prompt("tier2", "Joh Persona", context=ctx)
    assert "KINETIC_RESOLUTION" in prompt
    assert "DRAMATIC_KINETIC" not in prompt


def test_world_combat_still_uses_combat_protocol():
    ctx = {"chat_mode": "world", "systems": {"techniques": True, "inventory": True}}
    assert _protocol_key_for_turn("tier2", ctx) == "combat"
    prompt = compile_system_prompt("tier2", "Player", context=ctx)
    assert "KINETIC_RESOLUTION" in prompt
    assert "DRAMATIC_KINETIC" not in prompt
    assert "INTERPERSONAL_DYNAMICS" not in prompt
    assert "***SOUND/IMPACT***" not in prompt


def test_social_tier_injects_only_social_protocol():
    ctx = {"chat_mode": "world", "systems": {"techniques": True, "inventory": True}}
    prompt = compile_system_prompt("tier3", "Player", context=ctx, economy={})
    assert "INTERPERSONAL_DYNAMICS" in prompt
    assert "KINETIC_RESOLUTION" not in prompt
    assert "DRAMATIC_KINETIC" not in prompt
    assert "Contrastive Style" in prompt
    # Social turns get a dialogue-driven example, never the kinetic combat one.
    assert "<example_output>" in prompt
    assert "Nanami" not in prompt


def test_kinetic_protocols_include_library_example():
    combat = compile_system_prompt("tier2", "Player", context={"systems": {"techniques": True}})
    assert "<example_output>" in combat
    assert "Nanami" in combat

    dramatic = compile_system_prompt(
        "tier2",
        "Joh",
        context={"systems": {"techniques": False, "inventory": False}},
    )
    assert "<example_output>" in dramatic


def test_kernel_is_cinematic_director_without_sys_command():
    prompt = compile_system_prompt("tier2", "Player", context={})
    assert "CINEMATIC_DIRECTOR" in prompt
    assert "target=Name, stat=HP/CE, delta=-Value" not in prompt
    assert "[SYS_COMMAND]" not in prompt
    assert "<analysis>" not in prompt


def test_normalize_sys_command_key_value_format():
    assert normalize_sys_command("target=Geto, stat=HP, delta=-10, condition=None") == "/damage 10 Geto"
    assert normalize_sys_command("target=Hiroto, stat=CE, delta=-10, condition=None") == "/stat ce -10 Hiroto"
    assert normalize_sys_command("/damage 20 maki") == "/damage 20 maki"


def test_sanitize_kinetic_narration_replaces_placeholder():
    raw = (
        'Hajime Kashimo: "You cannot block me."\n'
        "The air crackles, releasing a *SOUND/IMPACT* as his hands descend."
    )
    cleaned = sanitize_kinetic_narration(raw)
    assert "SOUND/IMPACT" not in cleaned
    assert re.search(r"violent crack|with a violent crack", cleaned, re.I)
