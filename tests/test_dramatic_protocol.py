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
    prompt = compile_system_prompt("tier2", "Joh Persona", context=ctx)
    assert "DRAMATIC ACTION" in prompt
    assert "TACTICAL COMBAT" not in prompt
    assert "SOCIAL / DOWNTIME" not in prompt


def test_character_dm_with_mechanics_on_uses_combat_protocol():
    ctx = {"chat_mode": "character_dm", "systems": {"techniques": True, "inventory": True}}
    assert _protocol_key_for_turn("tier2", ctx) == "combat"
    prompt = compile_system_prompt("tier2", "Joh Persona", context=ctx)
    assert "TACTICAL COMBAT" in prompt
    assert "DRAMATIC ACTION" not in prompt


def test_world_combat_still_uses_combat_protocol():
    ctx = {"chat_mode": "world", "systems": {"techniques": True, "inventory": True}}
    assert _protocol_key_for_turn("tier2", ctx) == "combat"
    prompt = compile_system_prompt("tier2", "Player", context=ctx)
    assert "TACTICAL COMBAT" in prompt
    assert "DRAMATIC ACTION" not in prompt
    assert "SOCIAL / DOWNTIME" not in prompt
    assert "[SYS_COMMAND]" not in prompt


def test_social_dpr_injects_only_social_protocol():
    ctx = {
        "chat_mode": "world",
        "_dpr_mode": "social",
        "systems": {"techniques": True, "inventory": True},
    }
    prompt = compile_system_prompt("tier3", "Player", context=ctx, economy={})
    assert "SOCIAL / DOWNTIME" in prompt
    assert "TACTICAL COMBAT" not in prompt
    assert "DRAMATIC ACTION" not in prompt


def test_kernel_is_storyteller_without_sys_command():
    prompt = compile_system_prompt("tier2", "Player", context={})
    assert "STORYTELLER" in prompt
    assert "Irony, sarcasm, metaphor" in prompt
    assert "[SYS_COMMAND]" not in prompt
    assert "<analysis>" not in prompt


def test_world_system_directive_is_injected_into_system_prompt():
    brief = (
        "You simulate comic-book Toronto. Awkward sincerity, deadpan punchlines. "
        "Social consequences outrank punch damage."
    )
    ctx = {
        "_dpr_mode": "social",
        "narrator_brief": brief,
        "systems": {"techniques": True, "inventory": True},
    }
    prompt = compile_system_prompt("tier3", "Scott Pilgrim", context=ctx)
    assert "<world_narrator_orders>" in prompt
    assert "Awkward sincerity" in prompt
    assert "STORYTELLER" in prompt
    # Laws stay ahead of world voice.
    assert prompt.index("STORYTELLER") < prompt.index("<world_narrator_orders>")
    assert prompt.index("</world_narrator_orders>") < prompt.index("SOCIAL / DOWNTIME")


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
