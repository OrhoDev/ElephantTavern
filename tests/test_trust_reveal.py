"""A secret that waits for trust stays closed to somebody the tie is hostile to."""

import pytest

from engine.secrets import _tie_can_be_trust


@pytest.mark.parametrize("kind,valence", [
    ("trusts", None), ("trusts", "positive"), ("lovers", ""), ("allied_with", "neutral"), ("owes", 0.4),
])
def test_a_warm_or_plain_tie_counts(kind, valence):
    assert _tie_can_be_trust({"predicate": kind, "valence": valence})


@pytest.mark.parametrize("kind,valence", [
    ("hates", ""), ("sworn enemies", None), ("terrified of", "positive"), ("knows", "negative"), ("knows", -0.6),
    ("neutral", ""), ("distrusts", ""), ("wary_of", ""), ("mistrust", None),
])
def test_a_hostile_or_empty_tie_does_not(kind, valence):
    assert not _tie_can_be_trust({"predicate": kind, "valence": valence})


@pytest.mark.parametrize("kind,comes_out", [("hates", False), ("trusts", True)])
def test_in_a_real_save(fresh_db, kind, comes_out):
    from types import SimpleNamespace

    from engine.memory.attributes import set_relation
    from engine.memory.identity import create_entity, resolve_memory_event_id
    from engine.memory_store import world_id_from_context
    from engine.secrets import tick_secret_reveals

    jordan = {"name": "Jordan", "is_player": True}
    context = {
        "memory_session_id": "trust-story", "world_name": "trust-world", "turn_count": 3, "user_character": "Jordan",
        "characters": [jordan],
        "secrets": [{"id": "ford", "body": "There is a ford.", "audiences": ["Mira"], "reveal": {"trust": {"target": "Mira", "min": 0.6}}}],
    }
    context["state_manager"] = SimpleNamespace(
        world_name="trust-world", characters={"jordan": jordan, "mira": {"name": "Mira"}}, secrets=context["secrets"],
    )
    world_id = world_id_from_context(context)
    one, other = (create_entity(name, "character", world_id=world_id) for name in ("Jordan", "Mira"))
    set_relation(one, kind, other, strength=0.9, session_id=resolve_memory_event_id(context))
    assert tick_secret_reveals(context) == (["ford"] if comes_out else [])
