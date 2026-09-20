"""Unit tests for studio world analyst coercion (no live LLM)."""

from engine.catalog_text import ensure_root_description
from engine.studio.studio_analyst import (
    PRESET_LORE_SECTION_KEYS,
    _coerce_lore_sections,
    _coerce_suggested_items_list,
    _coerce_suggested_techniques_list,
    _coerce_world_draft,
    _fallback_world_lore_sections,
    run_world_analyst,
)


def test_coerce_world_draft_from_nested_object():
    parsed = {
        "world_draft": {
            "intro_message": "Welcome to Toronto.",
            "system_directive": "Simulate arcade combat.",
            "narrator_style": "Snappy comic-book kinetic.",
            "forbidden_words": ["magic", "mana"],
            "terminology": {
                "magic_system": "Video Game Physics",
                "ultimate_move": "Special Attack",
                "energy": "Willpower",
            },
            "mechanics": True,
            "lore": True,
            "system_math": {
                "health_stat": "HP",
                "energy_stat": "Willpower",
                "ability_tiers": [
                    {"name": "Basic Move", "triggers": "strike, block", "cost": 5, "cooldown": 0},
                ],
            },
        }
    }
    draft = _coerce_world_draft(parsed)
    assert draft["intro_message"] == "Welcome to Toronto."
    assert draft["system_directive"] == "Simulate arcade combat."
    assert draft["terminology"]["energy"] == "Willpower"
    assert draft["forbidden_words"] == ["magic", "mana"]
    assert draft["system_math"]["ability_tiers"][0]["triggers"] == ["strike", "block"]


def test_coerce_lore_sections_prefers_keyed_sections():
    parsed = {
        "lore_sections": [
            {"key": "setting", "text": "Toronto mid-2000s."},
            {"key": "custom_psyche", "text": "Psychological manipulation."},
        ]
    }
    rows = _coerce_lore_sections(parsed)
    assert len(rows) == 2
    assert rows[0]["key"] == "setting"
    assert rows[1]["key"] == "custom_psyche"


def test_coerce_lore_sections_fallback_from_chunks():
    parsed = {"lore_chunks": ["Paragraph one.", "Paragraph two."]}
    rows = _coerce_lore_sections(parsed)
    assert rows[0]["key"] == "setting"
    assert rows[1]["key"] == "factions"


def test_run_world_analyst_tier_c_returns_empty_structure(monkeypatch):
    monkeypatch.setattr("engine.studio.studio_analyst.resolve_studio_tier", lambda _=None: "C")
    out = run_world_analyst("some prose", "test_world")
    assert out["world_draft"] == {}
    assert out["lore_sections"] == []


def test_fallback_world_lore_sections_splits_paragraphs():
    seed = "First paragraph about the city.\n\nSecond paragraph about factions."
    rows = _fallback_world_lore_sections(seed)
    assert rows[0]["key"] == "setting"
    assert rows[1]["key"] == "factions"
    assert "city" in rows[0]["text"].lower()


def test_run_world_analyst_uses_seed_fallback_when_llm_unparseable(monkeypatch):
    monkeypatch.setattr("engine.studio.studio_analyst.resolve_studio_tier", lambda _=None: "A")
    monkeypatch.setattr("engine.studio.studio_analyst._ask_architect", lambda *_a, **_k: "not json")
    seed = "Neon City\n\nA sprawling cyberpunk metropolis ruled by megacorps."
    out = run_world_analyst(seed, "test_world")
    assert out["world_draft"]["intro_message"]
    assert out["world_draft"]["system_directive"]
    assert len(out["lore_sections"]) >= 1
    assert out["lore_sections"][0]["key"] == "setting"


SCOTT_PILGRIM_MOCK_JSON = {
    "world_draft": {
        "suggested_world_name": "Toronto Arcade",
        "intro_message": "Welcome to Toronto - where indie rock and boss fights share the same slushy streets.",
        "system_directive": "Simulate video-game-logic combat with visible stats, non-lethal defeats, coin drops, and emotional power-ups.",
        "narrator_style": "Snappy, comic-book kinetic with arcade SFX and dry humor.",
        "forbidden_words": ["magic", "mana", "spellcasting"],
        "terminology": {
            "magic_system": "Video Game Physics",
            "ultimate_move": "Special Attack",
            "energy": "Willpower",
        },
        "mechanics": True,
        "lore": True,
        "system_math": {
            "health_stat": "HP",
            "energy_stat": "Willpower",
            "ability_tiers": [
                {"name": "Basic Move", "triggers": ["strike", "block"], "cost": 5, "cooldown": 0},
                {"name": "Special Attack", "triggers": ["glowing sword", "The Glow"], "cost": 40, "cooldown": 3},
            ],
        },
    },
    "lore_sections": [
        {"key": "setting", "text": "Mid-2000s Toronto indie scene."},
        {"key": "factions", "text": "Sex Bob-omb, Clash at Demonhead, League of Evil Exes."},
        {"key": "physics_and_combat", "text": "Combat drops Canadian coins; defeats are non-lethal."},
        {"key": "locations", "text": "Mapleview Mall and the Chaos Theatre."},
    ],
    "suggested_schema_fields": [
        {"name": "level", "type": "number", "values": []},
        {"name": "band_affiliation", "type": "text", "values": []},
    ],
    "suggested_techniques": [{"name": "The Glow", "description": "Locks target in apathy."}],
    "suggested_items": [{"name": "Canadian Coin", "description": "Dropped after defeats."}],
}


def test_scott_pilgrim_mock_coerces_full_package():
    draft = _coerce_world_draft(SCOTT_PILGRIM_MOCK_JSON)
    sections = _coerce_lore_sections(SCOTT_PILGRIM_MOCK_JSON)
    assert draft["terminology"]["magic_system"] == "Video Game Physics"
    assert draft["suggested_world_name"] == "Toronto Arcade"
    assert "magic" in draft["forbidden_words"]
    assert len(draft["system_math"]["ability_tiers"]) == 2
    # `locations` is structured data (locations.json), never a prose lore section.
    assert {s["key"] for s in sections} >= {"setting", "factions"}
    assert "locations" not in {s["key"] for s in sections}


def test_coerce_suggested_techniques_accepts_strings():
    rows = _coerce_suggested_techniques_list(["Ember Lance", "ember lance"])
    assert len(rows) == 1
    assert rows[0]["name"] == "Ember Lance"


def test_coerce_suggested_techniques_preserves_full_schema():
    rows = _coerce_suggested_techniques_list([
        {
            "id": "ember-lance",
            "name": "Ember Lance",
            "description": "ROOT. Strike.",
            "cost": "15 Stamina",
            "requirements": "Ember-salt",
            "tags": ["offensive"],
        },
    ])
    assert rows[0]["cost"] == "15 Stamina"
    assert rows[0]["tags"] == ["offensive"]


def test_coerce_suggested_items_accepts_strings():
    rows = _coerce_suggested_items_list(["Healing Potion"])
    assert len(rows) == 1
    assert rows[0]["name"] == "Healing Potion"


def test_coerce_suggested_items_preserves_full_schema():
    rows = _coerce_suggested_items_list([
        {
            "name": "Healing Potion",
            "description": "Restores HP.",
            "prompt_blurb": "Red glass vial.",
            "slot": "consumable",
            "effects": "+HP",
            "tags": ["healing"],
            "stackable": True,
            "default_qty": 2,
        },
    ])
    assert rows[0]["slot"] == "consumable"
    assert rows[0]["prompt_blurb"] == "Red glass vial."
    assert rows[0]["default_qty"] == 2


def test_ensure_root_description_keeps_plain_prose():
    out = ensure_root_description("Smoke Step", "Short-range reposition.")
    assert out == "Short-range reposition."
    assert "ROOT." not in out


def test_compile_technique_description_from_structured_fields():
    from engine.catalog_text import compile_technique_description

    out = compile_technique_description({
        "name": "Ember Lance",
        "root_concept": "Short-range ash-rite strike.",
        "mechanism": "Channels ember-salt along a blade.",
        "output": "Piercing heat in a 2m line.",
        "limitation": "15 Stamina; fails without ember-salt.",
        "cost": "15 Stamina",
    })
    assert "ROOT." not in out
    assert "MECHANISM:" not in out
    assert "OUTPUT:" not in out
    assert "LIMITATION:" not in out
    assert "ember-salt" in out.lower()
    assert "2m line" in out


def test_coerce_suggested_techniques_preserves_structured_fields():
    rows = _coerce_suggested_techniques_list([
        {
            "name": "Ember Lance",
            "root_concept": "Ash strike.",
            "mechanism": "Salt channel.",
            "output": "Heat line.",
            "limitation": "15 Stamina.",
            "cost": "15 Stamina",
        },
    ])
    assert rows[0]["root_concept"] == "Ash strike."
    assert rows[0]["mechanism"] == "Salt channel."


def test_run_world_analyst_uses_mock_llm(monkeypatch):
    monkeypatch.setattr("engine.studio.studio_analyst.resolve_studio_tier", lambda _=None: "A")
    monkeypatch.setattr(
        "engine.studio.studio_analyst._ask_architect",
        lambda *_a, **_k: __import__("json").dumps(SCOTT_PILGRIM_MOCK_JSON),
    )
    out = run_world_analyst("Toronto mid-2000s prose…", "test_world")
    assert out["world_draft"]["terminology"]["energy"] == "Willpower"
    # 4 mock sections in, minus `locations` (structured elsewhere).
    assert len(out["lore_sections"]) >= 3
    assert out["suggested_schema_fields"][0]["name"] == "level"
    assert out["suggested_items"][0]["name"] == "Canadian Coin"
