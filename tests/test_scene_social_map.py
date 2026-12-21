"""Scene social map must include PC↔NPC hostility and appear in decision prompts."""

from engine.context import _build_scene_social_map, build_decision_prompt


def _ctx(characters, user_character="gate_rival"):
    return {
        "user_character": user_character,
        "user_character_label": "Gate Rival",
        "characters": characters,
        "scene": "Crossing Gate",
        "state_manager": type("SM", (), {"world_name": "ashfall_crossing", "config": {}})(),
    }


def test_social_map_marks_mira_hostile_to_gate_rival_pc():
    chars = [
        {
            "name": "Gate Rival",
            "character_id": "gate_rival",
            "enemies": ["Mira Ashford"],
            "state": {"relationships": {"Mira Ashford": "Gate rival to watch (Enemy)"}},
        },
        {
            "name": "Mira Ashford",
            "character_id": "mira_ashford",
            "enemies": ["Gate Rival"],
            "personality": "Treats Rival as existential threat.",
            "state": {"relationships": {"Gate Rival": "Existential threat (Enemy)"}},
        },
    ]
    smap = _build_scene_social_map(_ctx(chars))
    assert "Gate Rival" in smap
    assert "Mira Ashford" in smap
    assert "Enemy" in smap or "enemy" in smap.lower()


def test_decision_prompt_includes_social_map_block():
    chars = [
        {"name": "Gate Rival", "character_id": "gate_rival", "state": {}},
        {
            "name": "Mira Ashford",
            "character_id": "mira_ashford",
            "goals": ["Protect friends"],
            "state": {"relationships": {"Gate Rival": "Existential threat (Enemy)"}},
        },
    ]
    prompt = build_decision_prompt(_ctx(chars), "Hello.")
    assert "<social_map>" in prompt
    assert "Gate Rival" in prompt


def test_scene_map_shows_a_second_live_predicate(monkeypatch):
    monkeypatch.setattr(
        "engine.context.prompts.blocks.get_active_relations",
        lambda *args, **kwargs: [
            {
                "subject": "Ren Carver",
                "object": "Jordan Reed",
                "predicate": "wary",
                "valence": "neutral",
                "visibility": "public",
            },
            {
                "subject": "Ren Carver",
                "object": "Jordan Reed",
                "predicate": "trusts",
                "valence": "friendly",
                "visibility": "public",
            },
        ],
    )
    monkeypatch.setattr(
        "engine.context.prompts.blocks.world_id_from_context",
        lambda ctx: "standalone",
    )
    ctx = {
        "characters": [
            {"name": "Jordan Reed", "is_player": True, "type": "persona", "state": {}},
            {"name": "Ren Carver", "state": {}},
        ],
        "user_character": "jordan",
        "memory_session_id": "map",
        "scene": "Apartment",
    }
    smap = _build_scene_social_map(ctx)
    assert "wary" in smap
    assert "trusts" in smap


def test_decision_prompt_omits_empty_social_map():
    chars = [
        {"name": "Gate Rival", "character_id": "gate_rival", "state": {}},
        {"name": "Mira Ashford", "character_id": "mira_ashford", "state": {}},
    ]
    prompt = build_decision_prompt(_ctx(chars), "Hello.")
    assert "<social_map>" not in prompt
    assert "Enemies / <social_map>" not in prompt
    assert "Obey <player_directive>" not in prompt
    assert "Only this person knows" not in prompt
