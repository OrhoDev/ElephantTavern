from engine.context.runtime import commit_episodic_for_pending_turn, set_pending_turn
from engine.message_format import (
    format_analyst_turn_message,
    format_episodic_turn_content,
    format_user_action_for_prompt,
    prefix_player_content_for_prompt,
)


def test_prefix_player_content_replaces_user_tag():
    assert prefix_player_content_for_prompt('User: "Hi"', "Jordan Reed") == 'Jordan Reed: "Hi"'
    assert prefix_player_content_for_prompt('"Hi"', "Jordan Reed") == 'Jordan Reed: "Hi"'
    assert prefix_player_content_for_prompt("Jordan Reed: Hi", "Jordan Reed") == "Jordan Reed: Hi"


def test_format_user_action_uses_display_label():
    out = format_user_action_for_prompt("Jordan Reed", '"I don\'t get it..."')
    assert "Jordan Reed:" in out
    assert "I don't get it..." in out
    assert "User:" not in out


def test_format_episodic_turn_content_uses_display_label():
    out = format_episodic_turn_content("Jordan Reed", '"Wait."', "Ren nods.")
    assert out.startswith('Jordan Reed: "Wait."\nNarrator: Ren nods.')


def test_format_analyst_turn_message_uses_display_label():
    out = format_analyst_turn_message(
        "Jordan Reed",
        '"I don\'t get it..."',
        "Ren shrugs.",
        intent_plan="Ren: BEAT skeptical",
    )
    assert out.startswith('Jordan Reed: "I don\'t get it..."')
    assert "Intent: Ren: BEAT skeptical" in out
    assert "User:" not in out


def test_commit_episodic_for_pending_turn_uses_display_label(monkeypatch):
    stored = {}

    def fake_replace(mem_sid, turn_no, content, witnesses=None, context=None):
        stored["content"] = content
        return 1

    monkeypatch.setattr(
        "engine.memory_store.replace_turn_episodic_event",
        fake_replace,
    )
    monkeypatch.setattr(
        "engine.memory_store.resolve_memory_event_id",
        lambda _ctx: 42,
    )
    monkeypatch.setattr(
        "engine.memory.retrieval._embed_and_store_event",
        lambda *args, **kwargs: None,
    )

    ctx = {
        "memory_isolated": False,
        "systems": {"memory": True},
        "user_character_label": "Jordan Reed",
        "turn_count": 1,
        "characters": [],
    }
    set_pending_turn(ctx, '"I don\'t get it..."', "Ren looks away.", turn_number=1)
    assert commit_episodic_for_pending_turn(ctx) is True
    assert stored["content"].startswith('Jordan Reed: "I don\'t get it..."')
    assert "User:" not in stored["content"]
