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
        "Ren Carver": {
            "action": "Summons Divine Dog",
            "beat": "Sharp warning — tells the curse to back off because allies are in danger",
            "target": "Curse",
            "dialogue": "Stay back!",
        },
        "Mira": {"action": "Holds barrier", "beat": "Silent focus", "target": "Ren Carver"},
    })
    text = format_npc_decisions_for_narrator(parsed)
    assert "ENV: Dust kicks up" in text
    assert "Stay back!" not in text
    assert "SAY" not in text
    assert "DO Summons Divine Dog" in text
    assert "BEAT Sharp warning" in text
    assert "AT Curse" in text
    assert "Mira: DO Holds barrier" in text
    assert "BEAT Silent focus" in text
    assert "{" not in text


def test_normalize_intent_plan_drops_dialogue_key():
    parsed = {
        "Ren": {"action": "glares", "dialogue": "Hello there", "target": "You"},
    }
    normalize_intent_plan(parsed)
    assert "dialogue" not in parsed["Ren"]


def test_build_decision_prompt_schema_uses_beat_not_dialogue():
    sm = StateManager(world_name="standalone")
    player = {
        "name": "Kesh",
        "character_id": "guild_officer_kesh",
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
    }
    ctx = create_context(
        state_manager=sm,
        characters=[player],
        user_character="guild_officer_kesh",
        scene="Alley fight",
        mode="api",
    )
    npc = {
        "name": "Test NPC",
        "personality": "Wary, speaks in short sentences.",
        "goals": ["escape"],
        "enemies": ["Kesh"],
        "combat_behavior": "Keeps distance until cornered.",
        "base_techniques": ["ember-lance"],
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
    }
    ctx["characters"] = [player, npc]
    prompt = build_decision_prompt(ctx, "What do we do?")
    assert '"beat":' in prompt
    assert '"actions"' in prompt
    assert '"dialogue":' not in prompt


def test_build_decision_prompt_includes_bounded_history():
    sm = StateManager(world_name="standalone")
    player = {
        "name": "Mira",
        "character_id": "mira",
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
    }
    ctx = create_context(
        state_manager=sm,
        characters=[player],
        user_character="mira",
        scene="Alley fight",
        mode="api",
    )
    npc = {
        "name": "Ren",
        "personality": "Dry wit.",
        "goals": [],
        "enemies": [],
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
    }
    ctx["characters"] = [player, npc]
    ctx["history"] = [
        "Hey, what's up?",
        'Ren: "Not much."',
        "Did you hear about Mira?",
        'Ren: "Yeah, windows again."',
    ]
    prompt = build_decision_prompt(ctx, "What now?")
    assert "<recent_history>" in prompt
    assert "Did you hear about Mira?" in prompt
    assert prompt.index("<recent_history>") < prompt.index("What now?")


def test_decision_history_does_not_label_a_player_row_as_scene():
    from engine.context import user_character_label_for_prompt

    sm = StateManager(world_name="standalone")
    player = {
        "name": "Mira",
        "character_id": "mira",
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
    }
    npc = {
        "name": "Ren",
        "personality": "Dry wit.",
        "goals": [],
        "enemies": [],
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
    }
    ctx = create_context(
        state_manager=sm,
        characters=[player, npc],
        user_character="mira",
        scene="Alley",
        mode="api",
    )
    ctx["characters"] = [player, npc]
    ctx["history"] = [
        {"role": "player", "content": "I look at the door."},
        {"role": "player", "content": "I look at the door again."},
    ]
    prompt = build_decision_prompt(ctx, "What now?")
    hist = prompt.split("<recent_history>", 1)[1].split("</recent_history>", 1)[0]
    label = user_character_label_for_prompt(ctx)
    assert f"{label}: I look at the door." in hist
    assert f"{label}: I look at the door again." in hist
    assert "Scene: I look at the door." not in hist
    assert "Scene: I look at the door again." not in hist
    assert "Scene:" not in hist


def test_build_prompt_gates_voice_sample_to_voice_reference():
    sm = StateManager(world_name="standalone")
    player = {"name": "Jordan Reed", "character_id": "jordan", "state": {"stats": {}, "relationships": {}}}
    ren_line = "Great. Another one of Mira's historical anomalies has arrived to break our windows."
    npc = {
        "name": "Ren Carver",
        "example_dialogue": ren_line,
        "speech_style": "Deadpan, sarcastic.",
        "personality": "Dry.",
        "goals": [],
        "enemies": [],
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
    }
    ctx = create_context(
        state_manager=sm,
        characters=[player, npc],
        user_character="jordan",
        scene="Garage",
        mode="api",
    )
    ctx["chat_mode"] = "character_dm"
    ctx["characters"] = [player, npc]
    beat = "Dismissive sarcasm — needles Jordan Reed for showing up without a real reason"
    prompt = build_prompt(
        ctx,
        "Hey Ren",
        npc_decisions=f"- Ren Carver: DO nods | BEAT {beat} | AT Jordan Reed",
    )
    assert "<voice_reference>" in prompt
    assert ren_line in prompt
    assert "Example dialogue" not in prompt
    assert "Deadpan, sarcastic." in prompt
    assert "BEAT" in prompt.split("<resolved_npc_actions>")[-1]
    assert beat in prompt
