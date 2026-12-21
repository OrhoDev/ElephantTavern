"""Narrator system compile: protocol selection + world directive injection."""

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
    prompt = compile_system_prompt("tier2", "Jordan Reed Persona", context=ctx)
    assert "SCENE: DRAMATIC" in prompt
    assert "SCENE: COMBAT" not in prompt
    assert "SCENE: SOCIAL" not in prompt


def test_character_dm_with_mechanics_on_uses_combat_protocol():
    ctx = {"chat_mode": "character_dm", "systems": {"techniques": True, "inventory": True}}
    assert _protocol_key_for_turn("tier2", ctx) == "combat"
    prompt = compile_system_prompt("tier2", "Jordan Reed Persona", context=ctx)
    assert "SCENE: COMBAT" in prompt
    assert "SCENE: DRAMATIC" not in prompt


def test_world_combat_still_uses_combat_protocol():
    ctx = {"chat_mode": "world", "systems": {"techniques": True, "inventory": True}}
    assert _protocol_key_for_turn("tier2", ctx) == "combat"
    prompt = compile_system_prompt("tier2", "Player", context=ctx)
    assert "SCENE: COMBAT" in prompt
    assert "SCENE: DRAMATIC" not in prompt
    assert "SCENE: SOCIAL" not in prompt
    assert "[SYS_COMMAND]" not in prompt


def test_social_dpr_injects_only_social_protocol():
    ctx = {
        "chat_mode": "world",
        "_dpr_mode": "social",
        "systems": {"techniques": True, "inventory": True},
    }
    prompt = compile_system_prompt("tier3", "Player", context=ctx, economy={})
    assert "SCENE: SOCIAL" in prompt
    assert "SCENE: COMBAT" not in prompt
    assert "SCENE: DRAMATIC" not in prompt


def test_kernel_is_storyteller_without_sys_command():
    prompt = compile_system_prompt("tier2", "Player", context={})
    assert "storyteller" in prompt.lower()
    assert "PLAYER AUTONOMY" in prompt
    assert "gear stays stowed" in prompt.lower()
    assert "[SYS_COMMAND]" not in prompt
    assert "<analysis>" not in prompt


def test_world_system_directive_is_injected_into_system_prompt():
    brief = (
        "You simulate comic-book Ashfall Crossing. Awkward sincerity, deadpan punchlines. "
        "Social consequences outrank punch damage."
    )
    ctx = {
        "_dpr_mode": "social",
        "narrator_brief": brief,
        "systems": {"techniques": True, "inventory": True},
    }
    prompt = compile_system_prompt("tier3", "Mira Ashford", context=ctx)
    assert "<world_narrator_orders>" in prompt
    assert "Awkward sincerity" in prompt
    assert "storyteller" in prompt.lower()
    # Laws and protocol stay ahead of the world-orders block; format contract stays last.
    # Kernel names the tag before the wrapper exists, so match the closing tag.
    assert prompt.lower().index("storyteller") < prompt.index("</world_narrator_orders>")
    assert prompt.index("SCENE: SOCIAL") < prompt.index("</world_narrator_orders>")
    assert prompt.index("</world_narrator_orders>") < prompt.index("<output_contract>")


def test_normalize_sys_command_key_value_format():
    assert normalize_sys_command("target=Kesh, stat=HP, delta=-10, condition=None") == "/damage 10 Kesh"
    assert normalize_sys_command("target=Ren, stat=CE, delta=-10, condition=None") == "/stat energy -10 Ren"
    assert normalize_sys_command("target=Ren, stat=ENERGY, delta=-10, condition=None") == "/stat energy -10 Ren"
    assert normalize_sys_command("/damage 20 guild_officer_kesh") == "/damage 20 guild_officer_kesh"


def test_sanitize_kinetic_narration_replaces_placeholder():
    raw = (
        'Guild Officer Kesh: "You cannot block me."\n'
        "The air crackles, releasing a *SOUND/IMPACT* as his hands descend."
    )
    cleaned = sanitize_kinetic_narration(raw)
    assert "SOUND/IMPACT" not in cleaned
    assert re.search(r"violent crack|with a violent crack", cleaned, re.I)
