"""Scene social map must include PC↔NPC hostility and appear in decision prompts."""

from engine.context import _build_scene_social_map, build_decision_prompt


def _ctx(characters, user_character="sukuna"):
    return {
        "user_character": user_character,
        "user_character_label": "Ryomen Sukuna",
        "characters": characters,
        "scene": "Shibuya",
        "state_manager": type("SM", (), {"world_name": "jjk", "config": {}})(),
    }


def test_social_map_marks_yuta_hostile_to_sukuna_pc():
    chars = [
        {
            "name": "Ryomen Sukuna",
            "character_id": "sukuna",
            "enemies": ["Yuta Okkotsu"],
            "state": {"relationships": {"Yuta Okkotsu": "Annoying modern sorcerer to crush (Enemy)"}},
        },
        {
            "name": "Yuta Okkotsu",
            "character_id": "yuta",
            "enemies": ["Ryomen Sukuna"],
            "personality": "Treats Sukuna as existential threat.",
            "state": {"relationships": {"Ryomen Sukuna": "Existential threat (Enemy)"}},
        },
    ]
    smap = _build_scene_social_map(_ctx(chars))
    assert "Ryomen Sukuna" in smap
    assert "Yuta Okkotsu" in smap
    assert "Enemy" in smap or "enemy" in smap.lower()


def test_decision_prompt_includes_social_map_block():
    chars = [
        {"name": "Ryomen Sukuna", "character_id": "sukuna", "state": {}},
        {
            "name": "Yuta Okkotsu",
            "character_id": "yuta",
            "goals": ["Protect friends"],
            "state": {"relationships": {"Ryomen Sukuna": "Existential threat (Enemy)"}},
        },
    ]
    prompt = build_decision_prompt(_ctx(chars), "Hello, boy.")
    assert "<social_map>" in prompt
    assert "Ryomen Sukuna" in prompt
    assert "Enemies / <social_map>" in prompt


def test_scene_map_shows_a_second_live_predicate(monkeypatch):
    monkeypatch.setattr(
        "engine.context.prompts.blocks.get_active_relations",
        lambda *args, **kwargs: [
            {
                "subject": "Kim Pine",
                "object": "Jack Doyle",
                "predicate": "wary",
                "valence": "neutral",
                "visibility": "public",
            },
            {
                "subject": "Kim Pine",
                "object": "Jack Doyle",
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
            {"name": "Jack Doyle", "is_player": True, "type": "persona", "state": {}},
            {"name": "Kim Pine", "state": {}},
        ],
        "user_character": "jack",
        "memory_session_id": "map",
        "scene": "Apartment",
    }
    smap = _build_scene_social_map(ctx)
    assert "wary" in smap
    assert "trusts" in smap


def test_decision_prompt_omits_empty_social_map():
    chars = [
        {"name": "Ryomen Sukuna", "character_id": "sukuna", "state": {}},
        {"name": "Yuta Okkotsu", "character_id": "yuta", "state": {}},
    ]
    prompt = build_decision_prompt(_ctx(chars), "Hello, boy.")
    assert "<social_map>" not in prompt
    assert "Enemies / <social_map>" not in prompt
    assert "Obey <player_directive>" not in prompt
    assert "Only this person knows" not in prompt
