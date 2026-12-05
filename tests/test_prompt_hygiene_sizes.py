"""Prompt size baselines and hygiene contracts for narrator / analyst / intent."""

from __future__ import annotations

from engine.analyst import run_extractor
from engine.context import (
    build_decision_prompt,
    build_prompt,
    create_context,
    normalize_intent_plan,
)
from engine.message_format import format_analyst_turn_message
from engine.state_manager import StateManager


def _ashfallish_ctx(*, combat: bool = False):
    sm = StateManager(world_name="standalone", enable_retriever=False)
    player = {
        "name": "Jordan Reed",
        "character_id": "jordan_reed",
        "is_player": True,
        "appearance": "Travel cloak, mud-caked boots.",
        "personality": "Practical, dry humor under stress.",
        "goals": ["survive the crossing"],
        "speech_style": "Short, concrete sentences.",
        "example_dialogue": [
            {"speaker": "Jordan Reed", "text": "Toll first. Questions later."},
        ],
        "base_techniques": ["caldera-sprint"],
        "state": {
            "stats": {"hp": 100, "max_hp": 100, "energy": 80, "max_energy": 100},
            "relationships": {},
            "inventory": [{"id": "guild-toll-chit", "name": "Guild Toll Chit", "qty": 1}],
            "unlocked_techniques": [],
        },
    }
    mira = {
        "name": "Mira Ashford",
        "character_id": "mira_ashford",
        "appearance": "Scout leathers, ash-filter mask at her belt.",
        "personality": "Careful scout; measures words; protective of ash-lung patients.",
        "goals": ["keep the Chapel quiet", "avoid Guild notice"],
        "enemies": [],
        "combat_behavior": "Opens distance; uses Caldera Sprint to break contact.",
        "speech_style": "Low voice, clipped; rarely jokes.",
        "example_dialogue": [
            {"speaker": "Mira Ashford", "text": "Don't say that name at the gate."},
            {"speaker": "Mira Ashford", "text": "Mask on. Fog thickens north."},
        ],
        "base_techniques": ["ember-lance", "ash-veil", "caldera-sprint"],
        "state": {
            "stats": {"hp": 100, "max_hp": 100, "energy": 90, "max_energy": 100},
            "relationships": {},
            "inventory": [{"id": "ash-filter-mask", "name": "Ash-filter Mask", "qty": 1}],
            "unlocked_techniques": [],
        },
    }
    ren = {
        "name": "Ren Carver",
        "character_id": "ren_carver",
        "appearance": "Market apron, brass scale.",
        "personality": "Restless merchant; hears every rumor twice.",
        "goals": ["keep the stall open"],
        "enemies": [],
        "combat_behavior": "Runs or bargains; does not fight.",
        "speech_style": "Fast talk; market cadence.",
        "example_dialogue": [
            {"speaker": "Ren Carver", "text": "Ash fog hides pickpockets after five meters."},
        ],
        "base_techniques": [],
        "state": {
            "stats": {"hp": 80, "max_hp": 80, "energy": 50, "max_energy": 50},
            "relationships": {},
            "inventory": [],
            "unlocked_techniques": [],
        },
    }
    chars = [player, mira] if not combat else [player, mira, ren]
    ctx = create_context(
        state_manager=sm,
        characters=chars,
        user_character="jordan_reed",
        scene="Crossing Gate",
        mode="api",
        starting_scenario="Ash drifts over the crossing. Toll argument at the gate.",
    )
    ctx["characters"] = chars
    ctx["_dpr_mode"] = "combat" if combat else "social"
    ctx["systems"] = {
        "lore": True,
        "techniques": True,
        "inventory": True,
        "analyst": True,
        "memory": True,
        "npc_intent": True,
    }
    ctx["history"] = [
        {"role": "user", "content": "I nod to Mira at the gate."},
        {"role": "assistant", "content": "Mira adjusts her mask and watches the queue."},
        {"role": "user", "content": "Any word from the Guild scribes?"},
        {
            "role": "assistant",
            "content": 'Ren leans on the booth. "They want names for every cough."',
        },
    ]
    return ctx


def test_intent_prompt_forbids_dialogue_and_stays_compact():
    from engine.context.prompts.system import get_decision_system_prompt

    ctx = _ashfallish_ctx(combat=True)
    prompt = build_decision_prompt(ctx, "I tell Mira to flank while I hold the runner.")
    system = get_decision_system_prompt()
    assert '"beat":' in prompt
    assert '"actions"' in prompt
    assert '"dialogue":' not in prompt
    assert "message_format" not in prompt.lower()
    assert "no spoken lines" in system.lower() or "no dialogue" in system.lower()
    assert "BEAT" in system
    # Soft ceiling after hygiene (was much larger with message_format + essay).
    assert len(prompt) < 5500, f"intent prompt too large: {len(prompt)}"


def test_normalize_intent_still_strips_legacy_dialogue():
    parsed = {
        "Mira Ashford": {
            "action": "steps back",
            "dialogue": "Stay clear!",
            "speech": "Back off",
            "line": "Move!",
            "target": "Jordan Reed",
        }
    }
    normalize_intent_plan(parsed)
    row = parsed["Mira Ashford"]
    assert "dialogue" not in row
    assert "speech" not in row
    assert "line" not in row
    assert "Stay clear!" not in str(row)


def test_narrator_prompt_sizes_and_no_dead_defeated_tag():
    ctx = _ashfallish_ctx(combat=False)
    prompt = build_prompt(ctx, "I ask Mira about the toll argument.")
    assert "<defeated_npcs>" not in prompt
    assert "<combat_status>" not in prompt
    assert "No additional technique constraints loaded." not in prompt
    assert "Scene cast:" in prompt
    assert "Active cast:" not in prompt
    assert "<user_action>" in prompt
    assert "1d. DECISION:" not in prompt
    assert "Kernel law 1" not in prompt
    sample = "Don't say that name at the gate."
    assert "<voice_reference>" in prompt
    assert prompt.count(sample) == 1, "addressed NPC cadence injects once via voice_reference"
    assert "Example dialogue" not in prompt, "examples stay out of per-NPC profile blocks"
    assert prompt.count("**Speech Style:**") >= 1
    assert '<character name="Mira Ashford">' in prompt
    assert "[{'speaker'" not in prompt
    assert "rp_style=" not in prompt
    assert "DIRECTIVE: RESOLVE STATE" not in prompt
    assert "No world-rule context loaded." not in prompt
    assert prompt.count("Focus on 1-2 characters") == 1
    ren_sample = "Ash fog hides pickpockets"
    assert ren_sample not in prompt, "idle NPC already in narrator history should drop voice sample"
    assert len(prompt) < 22000, f"narrator user too large: {len(prompt)}"
    dbg = ctx.get("_last_prompt_budget_debug") or {}
    assert "estimated_tokens" in dbg
    assert "system_chars" in dbg


def test_forbidden_speak_tail_defaults_on_and_drops_when_omitted(monkeypatch):
    """The tail is the only player-autonomy boundary line in the user prompt.

    ET_NARRATOR_OMIT_FORBIDDEN_SPEAK=1 removes that one line and nothing else,
    so a regen of the same beat can show whether the tail changes the prose.
    """
    marker = "Player character (never assign spoken tags or new actions):"
    full_line = f"{marker} Jordan Reed\n"
    monkeypatch.delenv("ET_NARRATOR_OMIT_FORBIDDEN_SPEAK", raising=False)
    social = build_prompt(_ashfallish_ctx(combat=False), "I ask Mira about the toll argument.")
    combat = build_prompt(
        _ashfallish_ctx(combat=True),
        "I hold the runner.",
        npc_decisions="- Mira Ashford: DO flanks | BEAT cover | AT runner",
    )
    for prompt in (social, combat):
        assert prompt.count(marker) == 1
        assert full_line in prompt

    monkeypatch.setenv("ET_NARRATOR_OMIT_FORBIDDEN_SPEAK", "0")
    assert marker in build_prompt(
        _ashfallish_ctx(combat=False), "I ask Mira about the toll argument."
    )

    monkeypatch.setenv("ET_NARRATOR_OMIT_FORBIDDEN_SPEAK", "1")
    social_off = build_prompt(_ashfallish_ctx(combat=False), "I ask Mira about the toll argument.")
    combat_off = build_prompt(
        _ashfallish_ctx(combat=True),
        "I hold the runner.",
        npc_decisions="- Mira Ashford: DO flanks | BEAT cover | AT runner",
    )
    for prompt in (social_off, combat_off):
        assert marker not in prompt
        assert "<user_action>" in prompt
    assert social.replace(full_line, "") == social_off
    assert combat.replace(full_line, "") == combat_off


def test_narrator_combat_with_intent_keeps_allowed_act_line():
    ctx = _ashfallish_ctx(combat=True)
    prompt = build_prompt(
        ctx,
        "I hold the runner.",
        npc_decisions="- Mira Ashford: DO flanks | BEAT cover | AT runner",
    )
    assert "Active cast:" in prompt
    assert "<combat_status>" in prompt
    hist_at = prompt.find("<history>")
    live_at = prompt.find("<live_roster>")
    combat_at = prompt.find("<combat_status>")
    entities_end = prompt.find("</active_entities>")
    assert hist_at >= 0 and live_at > hist_at
    assert combat_at > live_at
    assert entities_end >= 0 and combat_at > entities_end
    mira_open = prompt.find('<character name="Mira Ashford">')
    mira_close = prompt.find("</character>", mira_open)
    mira_card = prompt[mira_open:mira_close]
    assert "**Vitals:**" not in mira_card
    assert "<combat_status>" not in mira_card
    assert "Scene cast:" not in prompt
    assert "Player character (never assign spoken tags or new actions):" in prompt
    # Answering <player_dialogue> lives once in kernel rule 5, not repeated in user prompt.
    assert "1. When <player_dialogue>" not in prompt


_FIGHT_PHYSICS = (
    "The Hanma Demon Back multiplies kinetic power. "
    "The 0.5-Second Rule makes strikes unblockable."
)
_FIGHT_RULES = "Absolute Freedom: biting and eye-gouging are legal in the pit."
_SETTING = "Ashfall Crossing is a fortified caravan hub."
_FACTIONS = "Ash Guild runs the tolls."


def _install_fight_canon(ctx):
    ctx["state_manager"].world_rules = {
        "setting": _SETTING,
        "factions": _FACTIONS,
        "physics_and_anatomy": _FIGHT_PHYSICS,
        "physics-and-combat": "Punches spray coins.",
        "rules_of_the_underground": _FIGHT_RULES,
    }
    return ctx


def _canon_body(prompt: str) -> str:
    start = prompt.find("<canon>")
    end = prompt.find("</canon>")
    assert start >= 0 and end > start
    return prompt[start:end]


def test_social_turn_drops_fight_canon_and_keeps_scene_facts():
    """A social beat does not carry fight-procedure world text or the old contract essay.

    Combat still sees physiology, underground rules, and combat status.
    Who is here, the clock, and the player-autonomy line stay on the social turn.
    Live roster and the clock stay after history.
    """
    from engine.context import compile_system_prompt
    from engine.context.roster_labels import user_character_label_for_prompt

    social_ctx = _install_fight_canon(_ashfallish_ctx(combat=False))
    social = build_prompt(social_ctx, "I ask Mira about the toll argument.")
    combat_ctx = _install_fight_canon(_ashfallish_ctx(combat=True))
    combat = build_prompt(
        combat_ctx,
        "I hold the runner.",
        npc_decisions="- Mira Ashford: DO flanks | BEAT cover | AT runner",
    )

    social_canon = _canon_body(social)
    combat_canon = _canon_body(combat)
    assert _SETTING in social_canon
    assert _FACTIONS in social_canon
    assert _FIGHT_PHYSICS not in social_canon
    assert "Punches spray coins." not in social_canon
    assert _FIGHT_RULES not in social_canon
    assert _FIGHT_PHYSICS in combat_canon
    assert "Punches spray coins." in combat_canon
    assert _FIGHT_RULES in combat_canon
    assert len(social_canon) < len(combat_canon)

    assert "<logic_constraints>" not in social
    assert "<combat_status>" not in social
    assert "**Base Techniques:**" not in social
    assert "**Combat behavior:**" not in social
    assert "no equal airtime" not in social
    assert "The sample's topic is not this scene." not in social
    assert "0s. SITE MOVE" not in social
    assert "<combat_status>" in combat
    assert "**Base Techniques:**" in combat or "ember-lance" in combat

    assert "Player character (never assign spoken tags or new actions): Jordan Reed" in social
    assert "<now>" in social
    assert "Time:" in social
    assert "do not name a weekday" not in social.lower()
    assert "Mira Ashford" in social
    hist = social.find("<history>")
    entities_end = social.find("</active_entities>")
    now = social.find("<now>")
    assert entities_end >= 0 and hist > entities_end and now > hist
    if "<live_roster>" in social:
        assert social.find("<live_roster>") > hist

    label = user_character_label_for_prompt(social_ctx)
    system = compile_system_prompt(
        "tier3", label, social_ctx, social_ctx.get("token_economy") or {}
    )
    assert "PLAYER AUTONOMY" in system
    assert "<ledger>" in system
    assert "<scene_update>" in system
    assert "The radiator just kicked the pipe" not in system
    assert "Cameron House, Ember Market, Chaos Theatre" not in system
    assert "Never a bartender" not in system
    assert "Spoken line here." in system


def test_social_turn_frame_shorter_than_combat_with_intent():
    social = build_prompt(_ashfallish_ctx(combat=False), "I ask Mira about the toll argument.")
    combat = build_prompt(
        _ashfallish_ctx(combat=True),
        "I hold the runner.",
        npc_decisions="- Mira Ashford: DO flanks | BEAT cover | AT runner",
    )
    def _turn_frame_blob(p: str) -> str:
        start = p.find("<turn_frame>")
        end = p.find("</turn_frame>", start)
        assert start >= 0 and end > start
        return p[start:end]

    assert len(_turn_frame_blob(social)) < len(_turn_frame_blob(combat))


def test_defeated_npc_stays_visible_as_incapacitated():
    import re

    from engine.combat_state import sync_incapacitation_from_hp

    ctx = _ashfallish_ctx(combat=True)
    mira = next(c for c in ctx["characters"] if c.get("name") == "Mira Ashford")
    mira["state"]["stats"]["hp"] = 0
    sync_incapacitation_from_hp(mira)
    decision = build_decision_prompt(ctx, "The fight continues.")
    assert "## Mira Ashford" in decision
    assert "incapacitated" in decision.lower() or "DEFEATED" in decision
    assert not re.search(r'"Mira Ashford"\s*:\s*\{\s*"action"', decision)
    acting_line = ""
    if "defeated NPCs cannot act):" in decision:
        acting_line = decision.split("defeated NPCs cannot act):", 1)[1].split("\n", 1)[0]
    assert "Ren Carver" in acting_line
    assert "Mira Ashford" not in acting_line
    prompt = build_prompt(
        ctx,
        "I hold the runner.",
        npc_decisions="- Ren Carver: DO covers | BEAT wary | AT runner",
    )
    assert "Mira Ashford" in prompt
    assert "Incapacitated (present, unable to act or speak):" in prompt
    assert "Active cast:" in prompt
    allowed_line = prompt.split("Active cast:")[1].split("\n")[0]
    before_defeated = allowed_line.split("Incapacitated")[0]
    assert "Ren Carver" in before_defeated
    assert "Mira Ashford" not in before_defeated


def test_analyst_extractor_prompt_is_compact():
    captured = {}

    def _ask(prompt, system, temperature=0.2, max_tokens=512, **kw):
        captured["prompt"] = prompt
        captured["system"] = system
        captured.update(kw)
        return '{"changes": []}', 0, 0, None

    message = format_analyst_turn_message(
        "Jordan Reed",
        "I hand Mira the key.",
        "Mira takes the iron key without smiling.",
    )
    run_extractor(
        message,
        '{"Mira Ashford": {"status.mood": "guarded"}}',
        _ask,
        roster=["Jordan Reed", "Mira Ashford"],
        witnesses=["Jordan Reed", "Mira Ashford"],
        extraction_mode="social",
    )
    prompt = captured["prompt"]
    assert '"changes"' in prompt
    assert "Ren Carver" not in prompt
    assert "Jordan Reed" not in prompt or "SCENE ROSTER" in prompt
    assert len(prompt) < 7000, f"extractor prompt too large: {len(prompt)}"
