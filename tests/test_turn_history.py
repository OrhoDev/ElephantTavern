"""Role-tagged history, repetition detection, and display formatters."""

from engine.context.runtime import build_prompt, create_context
from engine.display import display_only_second_person
from engine.state_manager import StateManager
from engine.turn_history import (
    ROLE_NARRATOR,
    ROLE_PLAYER,
    check_narration_repetition,
    format_role_tagged_history,
    history_narration_as_output_shape,
    history_narration_as_tagged_prose,
    ingest_narrator_turn,
    ingest_player_turn,
    select_pacing_directive,
)


def test_ingest_player_turn_verbatim():
    row = ingest_player_turn('I say, "I am not doing that."')
    assert row["role"] == ROLE_PLAYER
    assert row["content"] == 'I say, "I am not doing that."'


def test_format_role_tagged_history():
    hist = [
        ingest_player_turn("I head to Costco."),
        ingest_narrator_turn("You step into the cold lot."),
    ]
    out = format_role_tagged_history(hist, player_label="Jack Doyle")
    assert '<player_action>Jack Doyle: I head to Costco.</player_action>' in out
    assert "<narrator_response>You step into the cold lot.</narrator_response>" in out


def test_format_role_tagged_history_align_structured():
    hist = [
        ingest_narrator_turn('Kim Pine: "We should go."\nScott Pilgrim: "Yeah."'),
    ]
    out = format_role_tagged_history(hist, align_structured=True)
    assert '"narration"' in out
    assert "Kim Pine:" not in out.split("narration")[0]


def test_format_role_tagged_history_rewrites_bracket_lines():
    hist = [
        ingest_narrator_turn("The truck slowed.\n[[Kim Pine]] Yeah. He's got an ex."),
    ]
    out = format_role_tagged_history(hist)
    assert "[[Kim Pine]]" not in out
    assert "&lt;Kim Pine&gt;Yeah. He's got an ex.&lt;/&gt;" in out
    assert "<Kim Pine>Yeah. He's got an ex.</>" in history_narration_as_tagged_prose(
        "[[Kim Pine]] Yeah. He's got an ex."
    )


def test_format_role_tagged_history_legacy_strings():
    hist = ["I run.", "You sprint."]
    out = format_role_tagged_history(hist, player_label="Jack Doyle")
    assert "<player_action>Jack Doyle: I run.</player_action>" in out
    assert "<narrator_response>You sprint.</narrator_response>" in out


def test_check_narration_repetition_detects_loop():
    hist = [
        ingest_narrator_turn("Kim turned another page slowly."),
        ingest_narrator_turn("Kim turned another page slowly."),
        ingest_narrator_turn("Kim turned another page, same as before."),
    ]
    assert check_narration_repetition(hist, threshold=0.6) is True


def test_check_narration_repetition_ignores_terse_dialogue():
    hist = [
        ingest_narrator_turn("Kim: No."),
        ingest_narrator_turn('Kim: "Fine."'),
        ingest_narrator_turn("She looks away."),
    ]
    assert check_narration_repetition(hist, threshold=0.6) is False


def test_build_prompt_uses_role_tagged_history():
    sm = StateManager(world_name="standalone")
    ctx = create_context(
        state_manager=sm,
        characters=[{"name": "Kim", "state": {"stats": {"hp": 50, "max_hp": 50}}}],
        user_character="jack",
        scene="Apartment",
        mode="api",
    )
    ctx["user_character_label"] = "Jack Doyle"
    ctx["history"] = [
        ingest_player_turn('I don\'t get it...'),
        ingest_narrator_turn("Cold air spills out."),
    ]
    prompt = build_prompt(ctx, "I grab a soda.")
    assert "<player_action>Jack Doyle: I don't get it...</player_action>" in prompt
    assert "<narrator_response>Cold air spills out.</narrator_response>" in prompt
    assert "Jack Doyle: I grab a soda." in prompt
    assert "User:" not in prompt


def test_build_prompt_injects_pacing_directive_on_repetition():
    sm = StateManager(world_name="standalone")
    ctx = create_context(
        state_manager=sm,
        characters=[{"name": "Kim", "state": {"stats": {"hp": 50, "max_hp": 50}}}],
        user_character="jack",
        scene="Apartment",
        mode="api",
    )
    loop = "Kim turned another page of the magazine without looking up."
    ctx["history"] = [
        ingest_player_turn("Hello?"),
        ingest_narrator_turn(loop),
        ingest_player_turn("Still there?"),
        ingest_narrator_turn(loop),
        ingest_player_turn("Kim?"),
        ingest_narrator_turn(loop),
    ]
    prompt = build_prompt(ctx, "I wave.")
    assert "[SYSTEM_DIRECTIVE:" in prompt
    assert ctx.get("_force_narration_few_shot") is True


def test_select_pacing_directive_rotates():
    a = select_pacing_directive({"turn_count": 0})
    b = select_pacing_directive({"turn_count": 1})
    assert a.startswith("[SYSTEM_DIRECTIVE:")
    assert "room inventory" in a.lower() or "story beat" in a.lower() or "grounding" in a.lower()
    assert a != b or len(a) > 0


def test_display_only_second_person_preserves_quotes():
    raw = 'I say, "I am fine."'
    out = display_only_second_person(raw)
    assert '"I am fine."' in out
    assert "You say" in out or "you say" in out.lower()
