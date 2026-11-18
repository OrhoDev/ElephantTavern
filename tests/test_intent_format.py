"""Intent prompt tightening and compact narrator injection."""

from engine.context import (
    build_decision_prompt,
    build_prompt,
    create_context,
    format_npc_decisions_for_narrator,
    normalize_intent_plan,
)
from engine.state_manager import StateManager


def test_format_npc_decisions_includes_beat_not_dialogue():
    parsed = normalize_intent_plan({
        "environment_event": "Dust kicks up from the charge.",
        "Megumi": {
            "action": "Summons Divine Dog",
            "beat": "Sharp warning — tells the curse to back off because allies are in danger",
            "target": "Curse",
            "dialogue": "Stay back!",
        },
        "Gojo": {"action": "Holds barrier", "beat": "Silent focus", "target": "Megumi"},
    })
    text = format_npc_decisions_for_narrator(parsed)
    assert "ENV: Dust kicks up" in text
    assert "Stay back!" not in text
    assert "SAY" not in text
    assert "DO Summons Divine Dog" in text
    assert "BEAT Sharp warning" in text
    assert "AT Curse" in text
    assert "Gojo: DO Holds barrier" in text
    assert "BEAT Silent focus" in text
    assert "{" not in text


def test_normalize_intent_plan_drops_dialogue_key():
    parsed = {
        "Kim": {"action": "glares", "dialogue": "Hello there", "target": "You"},
    }
    normalize_intent_plan(parsed)
    assert "dialogue" not in parsed["Kim"]


def test_build_decision_prompt_schema_uses_beat_not_dialogue():
    sm = StateManager(world_name="standalone")
    player = {
        "name": "Maki",
        "character_id": "maki",
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
    }
    ctx = create_context(
        state_manager=sm,
        characters=[player],
        user_character="maki",
        scene="Alley fight",
        mode="api",
    )
    npc = {
        "name": "Test NPC",
        "personality": "Wary, speaks in short sentences.",
        "goals": ["escape"],
        "enemies": ["Maki"],
        "combat_behavior": "Keeps distance until cornered.",
        "base_techniques": ["cursed-energy"],
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
    }
    ctx["characters"] = [player, npc]
    prompt = build_decision_prompt(ctx, "What do we do?")
    assert '"beat":' in prompt
    assert '"actions"' in prompt
    assert '"dialogue":' not in prompt
    assert "BEAT" in prompt


def test_build_decision_prompt_includes_bounded_history():
    sm = StateManager(world_name="standalone")
    player = {
        "name": "Scott",
        "character_id": "scott",
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
    }
    ctx = create_context(
        state_manager=sm,
        characters=[player],
        user_character="scott",
        scene="Alley fight",
        mode="api",
    )
    npc = {
        "name": "Kim",
        "personality": "Dry wit.",
        "goals": [],
        "enemies": [],
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
    }
    ctx["characters"] = [player, npc]
    ctx["history"] = [
        "Hey, what's up?",
        'Kim: "Not much."',
        "Did you hear about Scott?",
        'Kim: "Yeah, windows again."',
    ]
    prompt = build_decision_prompt(ctx, "What now?")
    assert "<recent_history>" in prompt
    assert "Did you hear about Scott?" in prompt
    assert prompt.index("<recent_history>") < prompt.index("What now?")


def test_build_prompt_gates_voice_sample_to_voice_reference():
    sm = StateManager(world_name="standalone")
    player = {"name": "Joh", "character_id": "joh", "state": {"stats": {}, "relationships": {}}}
    kim_line = "Great. Another one of Scott's historical anomalies has arrived to break our windows."
    npc = {
        "name": "Kim Pine",
        "example_dialogue": kim_line,
        "speech_style": "Deadpan, sarcastic.",
        "personality": "Dry.",
        "goals": [],
        "enemies": [],
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
    }
    ctx = create_context(
        state_manager=sm,
        characters=[player, npc],
        user_character="joh",
        scene="Garage",
        mode="api",
    )
    ctx["chat_mode"] = "character_dm"
    ctx["characters"] = [player, npc]
    beat = "Dismissive sarcasm — needles Joh for showing up without a real reason"
    prompt = build_prompt(
        ctx,
        "Hey Kim",
        npc_decisions=f"- Kim Pine: DO nods | BEAT {beat} | AT Joh",
    )
    assert "<voice_reference>" in prompt
    assert kim_line in prompt
    assert "Example dialogue" not in prompt
    assert "Deadpan, sarcastic." in prompt
    assert "BEAT" in prompt.split("<resolved_npc_actions>")[-1]
    assert beat in prompt
