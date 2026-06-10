import json

from engine import studio_analyst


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


def test_relationships_and_dialogue_require_explicit_seed(monkeypatch):
    monkeypatch.setattr(studio_analyst, "resolve_studio_tier", lambda *_args, **_kwargs: "B")
    payload = {
        "name": "Mira",
        "personality": "Calm",
        "background": "A veteran.",
        "first_message": "",
        "example_dialogue": "<START>\n{{user}}: hi\n{{char}}: hello",
        "suggested_relationships": [{"predicate": "ally", "object": "Rin"}],
    }
    monkeypatch.setattr(studio_analyst, "_ask_architect", lambda *_args, **_kwargs: json.dumps(payload))

    # No explicit relationship or dialogue cues in the seed -> cleared.
    out_plain = studio_analyst.run_character_analyst(
        "Mira is a veteran mercenary who keeps to herself.",
        world_id=None,
        schema_fields=[],
    )
    assert out_plain["suggested_relationships"] == []
    assert out_plain["example_dialogue"] == ""

    # Explicit relationship + dialogue cues with mentioned object -> allowed.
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


def test_character_analyst_normalizes_labels_and_splits_compound_lists(monkeypatch):
    monkeypatch.setattr(studio_analyst, "resolve_studio_tier", lambda *_args, **_kwargs: "B")
    payload = {
        "name": "mira kade",
        "personality": "quiet but loyal",
        "background": "former guard from the lower ring.",
        "first_message": "",
        "example_dialogue": "<START>\n{{char}}: yes\n{{user}}: ok",
        "suggested_relationships": [{"predicate": "has a begrudging girlfriend relationship with", "object": "rin"}],
        "inventory": ["rope, lantern and medkit"],
        "base_techniques": ["shadow step; iron stance"],
    }
    monkeypatch.setattr(studio_analyst, "_ask_architect", lambda *_args, **_kwargs: json.dumps(payload))
    seed = """
Name: Mira Kade
Relationship: Mira and Rin are dating but it is tense.
Example dialogue:
Mira: Move.
Rin: Fine.
"""
    out = studio_analyst.run_character_analyst(seed, world_id=None, schema_fields=[])
    assert out["name"] == "Mira Kade"
    assert out["personality"].startswith("Quiet")
    assert out["background"].startswith("Former")
    assert out["suggested_relationships"] == [{"predicate": "Begrudging Girlfriend", "object": "Rin"}]
    assert out["inventory"] == ["Rope", "Lantern", "Medkit"]
    assert out["base_techniques"] == ["Shadow Step", "Iron Stance"]
