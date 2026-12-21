"""Story choices stay composer text. A scene plan stays untrusted prompt text."""

from engine.context.runtime import build_prompt, create_context
from engine.player_suggest import parse_story_choices
from engine.scene_plan import (
    _plan_source,
    apply_scene_plan,
    sanitize_scene_plan,
    scene_plan_prompt_block,
)
from engine.state_manager import StateManager
from engine.turn_history import ingest_narrator_turn, ingest_player_turn


def test_parse_story_choices_tags_backticks_and_bullets():
    tagged = "<suggestion_1>Wait.</suggestion_1>\n<choice_2>Leave.</choice_2>"
    assert parse_story_choices(tagged) == ["Wait.", "Leave."]
    ticked = "`Ask her name.` `Step back.`"
    assert parse_story_choices(ticked) == ["Ask her name.", "Step back."]
    bullets = "- Knock.\n- Stay quiet."
    assert parse_story_choices(bullets) == ["Knock.", "Stay quiet."]


def test_parse_story_choices_strips_player_xml_tags():
    raw = (
        "`<player_thought>I need water.</player_thought> \"Anyone home?\"` "
        "`<player_thought>Leave it.</player_thought> *I walk past.*`"
    )
    out = parse_story_choices(raw, markers={"action": "*", "dialogue": '"', "thought": "'"})
    assert out
    assert all("<player_thought>" not in line for line in out)
    assert any("Anyone home?" in line for line in out)


def test_parse_story_choices_empty_and_duplicates():
    assert parse_story_choices("") == []
    assert parse_story_choices("   ") == []
    assert parse_story_choices("`Wait.`\n`wait.`\n`Leave.`") == ["Wait.", "Leave."]


def test_scene_plan_is_in_the_prompt_and_not_in_history():
    sm = StateManager(world_name="standalone")
    ctx = create_context(
        state_manager=sm,
        characters=[{"name": "Ren", "state": {"stats": {"hp": 50, "max_hp": 50}}}],
        user_character="jordan",
        scene="Apartment",
        mode="api",
    )
    ctx["history"] = [
        ingest_player_turn("Hello?"),
        ingest_narrator_turn("Cold air spills out."),
    ]
    ctx["_scene_plan"] = "Ren wants the door shut. Do not invent a visitor."
    prompt = build_prompt(ctx, "I grab a soda.")
    assert "<scene_plan>" in prompt
    assert "Do not invent a visitor." in prompt
    history = prompt.split("<history>", 1)[1].split("</history>", 1)[0]
    assert "Do not invent a visitor." not in history
    assert "Cold air spills out." in history


def test_failed_scene_plan_clears_and_does_not_raise():
    def _down(_instruction, _text):
        raise RuntimeError("down")

    ctx = {
        "systems": {"scene_plan": True},
        "history": [],
        "_turn_user_input": "I wait.",
        "_extension_quiet": _down,
        "_scene_plan": "stale plan that must not survive",
    }
    assert apply_scene_plan(ctx) == ""
    assert "_scene_plan" not in ctx
    assert scene_plan_prompt_block(ctx) == ""


def test_apply_scene_plan_rejects_a_table_from_quiet():
    ctx = {
        "systems": {"scene_plan": True},
        "scene": "Kitchen",
        "user_character_label": "Jordan",
        "characters": [{"name": "Warden", "present": True}],
        "history": [],
        "_turn_user_input": "Hello.",
        "_extension_quiet": lambda _i, _t: (
            "| Character | Wants |\n|---|---|\n| Garrick | Keep order |"
        ),
    }
    assert apply_scene_plan(ctx) == ""
    assert "_scene_plan" not in ctx


def test_disabled_scene_plan_drops_a_stale_note():
    ctx = {"systems": {"scene_plan": False}, "_scene_plan": "old"}
    assert apply_scene_plan(ctx) == ""
    assert "_scene_plan" not in ctx


def test_scene_plan_source_names_the_live_scene():
    src = _plan_source({
        "scene": "Kitchen",
        "user_character_label": "Jordan",
        "user_character": "jordan",
        "characters": [
            {"name": "Jordan", "is_player": True},
            {"name": "Warden", "present": True},
            {"name": "Liora", "present": False},
        ],
        "history": [{"role": "narrator", "content": "Warden watches from the counter."}],
        "_turn_user_input": "Hello.",
    })
    assert "place: Kitchen" in src
    assert "Warden" in src
    assert "Liora" not in src
    assert "player this turn: Hello." in src


def test_sanitize_scene_plan_drops_markdown_tables():
    table = (
        "**Beat Plan – Player said Hello**\n"
        "| Character | Wants | Must Not Happen |\n"
        "|---|---|\n"
        "| Town Guard (Garrick) | Keep order | Accuse the player |\n"
    )
    assert sanitize_scene_plan(table) == ""
    assert sanitize_scene_plan("Warden wants the kitchen to himself. Do not invent a guest.") == (
        "Warden wants the kitchen to himself. Do not invent a guest."
    )

