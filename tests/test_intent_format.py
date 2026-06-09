"""Intent prompt tightening and compact narrator injection."""

from engine.context import build_decision_prompt, create_context, format_npc_decisions_for_narrator
from engine.state_manager import StateManager


def test_format_npc_decisions_compact():
    parsed = {
        "environment_event": "Dust kicks up from the charge.",
        "Megumi": {"action": "Summons Divine Dog", "dialogue": "Stay back!", "target": "Curse"},
        "Gojo": {"action": "Holds barrier", "dialogue": "", "target": "Megumi"},
    }
    text = format_npc_decisions_for_narrator(parsed)
    assert "ENV: Dust kicks up" in text
    assert 'Megumi: SAY "Stay back!"' in text
    assert "DO Summons Divine Dog" in text
    assert "AT Curse" in text
    assert "Gojo: DO Holds barrier" in text
    assert "{" not in text


def test_build_decision_prompt_includes_full_npc_profiles():
    sm = StateManager(world_name="jjk")
    maki = sm.get_character("maki")
    assert maki is not None
    ctx = create_context(
        state_manager=sm,
        characters=[maki],
        user_character="maki",
        scene="Alley fight",
        mode="api",
    )
    npc = {
        "name": "Test NPC",
        "psychology_and_rp": "Wary, speaks in short sentences.",
        "goals": ["escape"],
        "enemies": ["maki"],
        "combat_behavior": "Keeps distance until cornered.",
        "base_techniques": ["cursed-energy"],
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
    }
    ctx["characters"] = [maki, npc]
    prompt = build_decision_prompt(ctx, "What do we do?")
    assert "## Test NPC" in prompt
    assert "**Psychology:**" in prompt
    assert "**Combat Behavior:**" in prompt
    assert "SPAWNABLE ENTITIES" in prompt
    assert "RELATIONSHIP INSTRUCTIONS" in prompt
