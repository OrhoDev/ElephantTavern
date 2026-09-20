import json

from engine.studio import studio_analyst


def test_character_analyst_fills_core_fields_without_llm(monkeypatch):
    monkeypatch.setattr(studio_analyst, "resolve_studio_tier", lambda *_args, **_kwargs: "C")
    seed = """
Name: Mira Kade
Personality: Stoic, blunt, and protective.
Background: Former city guard turned wandering fixer.
"""
    out = studio_analyst.run_character_analyst(seed, world_id=None, schema_fields=[])
    assert out["name"] == "Mira Kade"
    assert "Stoic" in out["personality"]
    assert "Former city guard" in out["background"]
    assert out["first_message"]
    fm = out["first_message"]
    assert not (fm.startswith('"') and fm.endswith('"') and fm.count('"') == 2)
    assert '"' in fm
    assert out["example_dialogue"] == ""
    assert out["suggested_relationships"] == []
    assert "suggested_techniques" not in out
    assert "inventory" not in out


def test_relationships_and_dialogue_require_explicit_seed(monkeypatch):
    monkeypatch.setattr(studio_analyst, "resolve_studio_tier", lambda *_args, **_kwargs: "B")
    payload = {
        "name": "Mira",
        "appearance": "Tall, scarred jaw.",
        "personality": "Calm",
        "speaking_style": "Direct",
        "background": "A veteran.",
        "first_message": "",
        "example_dialogue": "<START>\n{{user}}: hi\n{{char}}: hello",
        "world_fields": {},
        "suggested_relationships": [{"predicate": "ally", "object": "Rin"}],
    }
    monkeypatch.setattr(studio_analyst, "_ask_architect", lambda *_args, **_kwargs: json.dumps(payload))

    out_plain = studio_analyst.run_character_analyst(
        "Mira is a veteran mercenary who keeps to herself.",
        world_id=None,
        schema_fields=[],
    )
    assert out_plain["suggested_relationships"] == []
    assert out_plain["example_dialogue"] == ""

    seeded = """
Name: Mira
Relationship: ally with Rin.
Example dialogue:
Mira: Stay close.
Rin: Right behind you.
"""
    out_explicit = studio_analyst.run_character_analyst(seeded, world_id=None, schema_fields=[])
    assert out_explicit["suggested_relationships"] == [{"predicate": "Ally", "object": "Rin"}]
    assert out_explicit["example_dialogue"]


def test_character_analyst_normalizes_appearance_and_ignores_mechanics(monkeypatch):
    monkeypatch.setattr(studio_analyst, "resolve_studio_tier", lambda *_args, **_kwargs: "B")
    payload = {
        "name": "mira kade",
        "appearance": "lean build, ash-stained coat, short black hair.",
        "personality": "quiet but loyal",
        "speaking_style": "clipped",
        "background": "former guard from the lower ring.",
        "first_message": "",
        "example_dialogue": "",
        "world_fields": {},
        "suggested_relationships": [],
        "suggested_techniques": [{"name": "Shadow Step", "mechanism": "blink"}],
        "suggested_items": [{"name": "Rope"}],
        "inventory": ["rope"],
        "base_techniques": ["shadow step"],
        "goals": ["survive"],
        "enemies": ["Guild"],
    }
    monkeypatch.setattr(studio_analyst, "_ask_architect", lambda *_args, **_kwargs: json.dumps(payload))
    out = studio_analyst.run_character_analyst("Mira carries rope.", None, schema_fields=[])
    assert out["name"] == "Mira Kade"
    assert "ash-stained coat" in out["appearance"].lower()
    assert "suggested_techniques" not in out
    assert "inventory" not in out
    assert "goals" not in out
