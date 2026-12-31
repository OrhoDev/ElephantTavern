"""Narrator output hardening: tolerant parsing, safe fallbacks, splice edges, stream, hard cap."""

from __future__ import annotations

import asyncio
import json
import re
from unittest.mock import patch

from engine.narration_panels.repair import (
    extract_narration_text_fallback,
    parse_narration_with_repair,
    salvage_narration_document,
    strip_dialogue_markers,
)
from engine.narration_panels.schemas import build_narration_schema, validate_narration_document
from engine.narration_panels.splice import (
    format_narration_document_as_legacy_text,
    splice_narration_and_dialogue,
)
from engine.pipeline.narration import _extract_narration_from_response

ROSTER = [
    {"name": "Jordan Reed", "is_player": True},
    {"name": "Lane Ash"},
    {"name": "Ren Carver"},
]

NARRATION = (
    "Lane Ash stands in the doorway, clipboard clutched in both hands, "
    "glaring at everyone who dares to look up. [[D1:Lane Ash]] "
    "Ren Carver rolls her eyes from the couch. [[D2:Ren Carver]]"
)
DOC = {
    "narration": NARRATION,
    "dialogue": [
        {"id": "D1", "speaker": "Lane Ash", "text": "You think you're so special?"},
        {"id": "D2", "speaker": "Ren Carver", "text": "Here we go again."},
    ],
}


def _assert_player_safe(text: str) -> None:
    assert text.strip()
    assert "{" not in text and "}" not in text
    assert "[[" not in text and "]]" not in text
    assert '"narration"' not in text


def test_parse_strips_json_fence():
    raw = "```json\n" + json.dumps(DOC) + "\n```"
    doc = parse_narration_with_repair(raw, active_roster=ROSTER)
    assert doc is not None
    assert doc["dialogue"][1]["speaker"] == "Ren Carver"


def test_parse_ignores_prose_preamble_and_trailing_junk():
    raw = "Sure! Here is the scene:\n" + json.dumps(DOC) + "\nLet me know if you want more."
    doc = parse_narration_with_repair(raw, active_roster=ROSTER)
    assert doc is not None
    assert len(doc["dialogue"]) == 2


def test_off_roster_partial_name_is_remapped():
    doc = dict(DOC, dialogue=[dict(DOC["dialogue"][0], speaker="Lane"), DOC["dialogue"][1]])
    validated, err = validate_narration_document(doc, active_roster=ROSTER)
    assert err is None
    assert validated["dialogue"][0]["speaker"] == "Lane Ash"
    assert "dropped_dialogue" not in validated


def test_off_roster_speaker_row_and_marker_dropped_rest_kept():
    doc = {
        "narration": NARRATION + " A stranger coughs. [[D3:Mystery Person]]",
        "dialogue": DOC["dialogue"] + [{"id": "D3", "speaker": "Mystery Person", "text": "Ahem."}],
    }
    validated, err = validate_narration_document(doc, active_roster=ROSTER)
    assert err is None
    assert [r["id"] for r in validated["dialogue"]] == ["D1", "D2"]
    assert "[[D3" not in validated["narration"]
    assert "A stranger coughs." in validated["narration"]
    assert validated["dropped_dialogue"][0]["id"] == "D3"
    assert "not on active roster" in validated["dropped_dialogue"][0]["reason"]


def test_player_is_not_a_schema_speaker_and_player_rows_drop():
    enum = build_narration_schema(ROSTER)["properties"]["dialogue"]["items"]["properties"]["speaker"]["enum"]
    assert "Jordan Reed" not in enum
    assert "Ren Carver" in enum
    doc = dict(DOC, dialogue=DOC["dialogue"] + [{"id": "D3", "speaker": "Jordan Reed", "text": "Hey."}])
    validated, _ = validate_narration_document(doc, active_roster=ROSTER)
    assert all(r["speaker"] != "Jordan Reed" for r in validated["dialogue"])


def test_patched_panels_still_accept_player_speaker():
    from engine.narration_panels.schemas import validate_patched_panels

    panels, err = validate_patched_panels(
        [{"type": "dialogue", "speaker": "Jordan Reed", "text": "Hi."}], active_roster=ROSTER
    )
    assert err is None and panels[0]["speaker"] == "Jordan Reed"


def test_raw_json_never_becomes_plain_prose():
    raw = json.dumps({"narration": "Ren looks up. [[D1:Mystery]]", "dialogue": [{"id": "D1", "speaker": "Mystery", "text": "Hi."}]})
    text, diag = _extract_narration_from_response(raw)
    assert diag.get("source") != "plain_prose"
    assert "{" not in text and "[[" not in text


def test_truncated_json_salvages_narration_and_complete_rows():
    raw = json.dumps(DOC)[:-40]
    doc = salvage_narration_document(raw, active_roster=ROSTER)
    assert doc is not None
    text = extract_narration_text_fallback(raw, active_roster=ROSTER)
    _assert_player_safe(text)
    assert "Lane Ash stands" in text


def test_truncated_mid_marker_leaves_no_partial_marker():
    raw = '{"narration": "Ren looks up from the stall, unimpressed and tired. [[D1:Ki'
    text = extract_narration_text_fallback(raw, active_roster=ROSTER)
    _assert_player_safe(text)
    assert text.startswith("Ren looks up")


def test_prose_markers_are_replaced_or_stripped():
    out = strip_dialogue_markers(
        "Ren looks up. [[D1:Ren Carver]] She waits. [[D2:Ren Carver]]",
        [{"id": "D1", "text": "Late again."}],
    )
    assert out == 'Ren looks up. "Late again." She waits.'
    text, diag = _extract_narration_from_response("Ren looks up. [[D1:Ren Carver]] She waits.")
    assert text == "Ren looks up. She waits."
    assert diag["source"] == "structured_fallback"


def test_legacy_text_carries_speaker_names():
    legacy = format_narration_document_as_legacy_text(DOC)
    assert 'Lane Ash: "You think you\'re so special?"' in legacy
    assert 'Ren Carver: "Here we go again."' in legacy


def test_legacy_text_is_readable_by_defeated_dialogue_filter():
    from engine.combat_state import suppress_defeated_dialogue

    legacy = format_narration_document_as_legacy_text(DOC)
    ctx = {
        "characters": [{"name": "Ren Carver", "state": {"conditions": ["defeated"]}, "defeated": True}],
        "user_character": "",
    }
    with patch("engine.combat_state.incapacitation.is_defeated", side_effect=lambda c: c.get("name") == "Ren Carver"):
        out = suppress_defeated_dialogue(legacy, ctx)
    assert "Here we go again." not in out
    assert "You think you're so special?" in out


def test_duplicate_marker_does_not_replay_line():
    segs = splice_narration_and_dialogue(
        "Ren sighs. [[D1:Ren Carver]] Nobody moves. [[D1:Ren Carver]] The lantern hums.",
        [{"id": "D1", "speaker": "Ren Carver", "text": "Great."}],
    )
    assert [s["type"] for s in segs] == ["narration", "dialogue", "narration"]
    assert segs[2]["text"] == "Nobody moves. The lantern hums."


def test_missing_marker_row_keeps_sentence_flow():
    segs = splice_narration_and_dialogue("Ren says [[D4:Ren Carver]] and walks out.", [])
    assert segs == [{"type": "narration", "text": "Ren says and walks out."}]


def test_orphan_rows_already_quoted_in_narration_not_duplicated():
    segs = splice_narration_and_dialogue(
        'Ren leans back. "Hello there," she says, and leaves.',
        [
            {"id": "D1", "speaker": "Ren Carver", "text": "Hello there."},
            {"id": "D2", "speaker": "Lane Ash", "text": "Rude."},
        ],
    )
    dialogue = [s for s in segs if s["type"] == "dialogue"]
    assert [d["text"] for d in dialogue] == ["Rude."]


def _stream_chain():
    from engine.model_config import FallbackChain, ModelAssignment

    return {
        "narrator": FallbackChain(
            [
                ModelAssignment("gemini", "gemini-2.0-flash", max_tokens=100, temperature=0.7),
                ModelAssignment("groq", "llama-3.3-70b-versatile", max_tokens=100, temperature=0.7),
            ]
        )
    }


def _run_stream(first_stream):
    from engine.llm_router import StreamRestart, ask_stream
    from engine.llm_router.cooldowns import clear_provider_cooldown

    clear_provider_cooldown()

    async def groq_ok():
        yield "SECOND ANSWER"

    async def fake_call(assignment, prompt, system, **kw):
        return first_stream() if assignment.provider == "gemini" else groq_ok()

    diagnostics: dict = {}

    async def _run():
        with patch("engine.llm_router._provider_skip_reason", return_value=None), patch(
            "engine.llm_router._call_provider_stream", side_effect=fake_call
        ):
            kept: list = []
            async for piece in ask_stream("narrator", "prompt", routing_config=_stream_chain(), diagnostics=diagnostics):
                if isinstance(piece, StreamRestart):
                    kept.clear()
                else:
                    kept.append(piece)
            return kept

    return asyncio.run(_run()), diagnostics


def test_short_partial_is_discarded_and_the_next_hop_starts_clean():
    async def partial_then_error():
        yield "Ren steps forward."
        yield "\n[Stream Error: 500 upstream]"

    chunks, diag = _run_stream(partial_then_error)
    assert chunks == ["SECOND ANSWER"]
    assert "stream_interrupted" not in diag
    assert diag["stream_partial_discarded"][0]["failed_provider"] == "gemini"


def test_stream_exception_after_short_output_starts_the_next_hop_clean():
    async def partial_then_raise():
        yield "Ren steps forward."
        raise ConnectionError("socket closed")

    chunks, diag = _run_stream(partial_then_raise)
    assert chunks == ["SECOND ANSWER"]
    assert "stream_interrupted" not in diag
    assert "socket closed" in diag["stream_partial_discarded"][0]["error"]


def test_acceptable_partial_is_kept_and_does_not_splice():
    prose = ("Ren steps into the hall and the room goes quiet. " * 6).strip()

    async def partial_then_raise():
        yield prose
        raise ConnectionError("socket closed")

    chunks, diag = _run_stream(partial_then_raise)
    assert chunks == [prose]
    assert "stream_interrupted" not in diag
    assert diag["stream_partial_kept"]["failed_provider"] == "gemini"


def test_stream_failure_before_output_still_falls_back():
    async def fail_first():
        yield "\n[Stream Error: 429]"

    chunks, diag = _run_stream(fail_first)
    assert chunks == ["SECOND ANSWER"]
    assert "stream_interrupted" not in diag


def test_stream_interrupted_is_a_failed_turn_not_saved_prose():
    from types import SimpleNamespace

    from engine.pipeline.turn_narration_stage import NarrationStages

    stage = NarrationStages()
    stage.stream_events = None
    stage.tc = SimpleNamespace(
        context={
            "token_economy": {"skip_narration_few_shot": True},
            "inference": {},
            "characters": [],
            "user_character": "Hero",
            "history": [],
            "scene": "Dojo",
            "system": "",
            "turn_count": 1,
            "important": [],
            "max_his_size": 5,
            "systems": {},
            "state_manager": SimpleNamespace(
                world_name="rewind_world",
                config={},
                world_rules={},
                techniques={},
                characters={},
            ),
        },
        sampling=None,
        routing_config={},
        verdict="",
        tier="social",
        user_input="I wait.",
        npc_decisions="",
        state=SimpleNamespace(),
        diagnostics={},
        narration_document=None,
        response="",
        final_output="",
        result=None,
        early_exit=False,
        turn_p_tokens=0,
        turn_c_tokens=0,
        status="",
    )

    async def _cut(_prompt, _system, _kw):
        stage.tc.diagnostics["stream_interrupted"] = {"error": "socket reset"}
        stage.tc.response = '{"narration": "The gate begins to'
        return stage.tc.response, ""

    stage._narrator_llm_call = _cut
    asyncio.run(stage._stage_llm_narration())
    assert stage.tc.early_exit is True
    assert stage.tc.result["error"] == "Narration was cut off; the turn was not saved."
    assert "gate begins" not in stage.tc.result["error"]


def _tag_balanced(text: str, *names: str) -> bool:
    return all(text.count(f"<{n}>") == text.count(f"</{n}>") for n in names)


def test_hard_cap_turn_frame_split_keeps_tags_balanced():
    from engine.prompt_budget import hard_cap_prompt

    prompt = (
        "<context_manifest>\nworld=test\n</context_manifest>\n"
        "<turn_frame>\nturn=3\n<user_action>\n"
        + ("I keep talking about the sealed door.\n" * 400)
        + "</user_action>\n[DIRECTIVE: RESOLVE STATE]\nReply with the JSON object only.\n</turn_frame>\n"
    )
    for cap in (400, 1_000, 3_000):
        capped, debug = hard_cap_prompt(prompt, cap)
        assert debug["strategy"] == "turn_frame_split"
        assert len(capped) <= cap
        assert _tag_balanced(capped, "turn_frame", "user_action")
        assert capped.index("<user_action>") < capped.index("</user_action>")


def test_hard_cap_split_mid_user_action_closes_it_before_marker():
    from engine.prompt_budget import hard_cap_prompt

    prompt = (
        "<turn_frame>\n<user_action>\n" + ("word " * 2_000) + "\n</user_action>\n"
        "<resolved_npc_actions>\n" + ("npc move\n" * 300) + "</resolved_npc_actions>\n"
        "Final directive.\n</turn_frame>\n"
    )
    capped, _ = hard_cap_prompt(prompt, 1_500)
    assert len(capped) <= 1_500
    assert _tag_balanced(capped, "turn_frame", "user_action", "resolved_npc_actions")
    assert "Final directive." in capped


def test_system_contract_matches_tagged_mode():
    from engine.context.prompt_system import compile_system_prompt

    tagged = compile_system_prompt("tier3", "Jordan Reed", context={})
    assert "roster element tags" in tagged
    assert "Reply with one JSON object only" not in tagged
    assert "hazelnut" not in tagged

    light = compile_system_prompt(
        "tier3",
        "Jordan Reed",
        context={},
        economy={"light_dialogue_contract": True},
    )
    assert "<style_constraints>" not in light
    assert "Write what these people do next." in light
    assert "<world_narrator_orders>" not in light
    assert "The radiator just kicked the pipe" not in tagged
    assert "<Exact display name>Spoken line here.</Exact display name>" in tagged
    assert "<Exact display name>Spoken line here.</Exact display name>" in light
    assert len(light) < len(tagged)


GARAGE_ROSTER = ROSTER + [{"name": "Mira Ashford"}]

MIXED_LEGACY_NARRATION = (
    "Ren stares at the open crate, her face a mask of practiced annoyance as she heaves a sigh "
    "and clambers over a stray stall pole. She doesn't offer a thank-you, but the way she shoves her "
    "tally sticks into her back pocket before sliding into the passenger seat tells Jordan everything "
    "he needs to know about her stance on his logistical meddling.\n\n"
    'Ren Carver: "Don\'t get used to me being easy to manage."\n\n'
    "Mira, you heard the man. Get in before he decides to leave us here to rot at the stall.\n\n"
    'Mira Ashford: "Nobody\'s rotting, Ren. We\'re just... taking a minute."\n\n'
    "Yeah, yeah, I'm going. Just let me grab my crate."
)


def test_normalize_hoists_mixed_legacy_dialogue_in_narration_field():
    doc = {"narration": MIXED_LEGACY_NARRATION, "dialogue": []}
    validated, err = validate_narration_document(doc, active_roster=GARAGE_ROSTER)
    assert err is None, err
    assert len(validated["dialogue"]) == 4
    assert "Ren Carver:" not in validated["narration"]
    assert "Mira Ashford:" not in validated["narration"]
    segs = splice_narration_and_dialogue(validated["narration"], validated["dialogue"])
    dialogue = [s for s in segs if s["type"] == "dialogue"]
    assert len(dialogue) == 2
    assert dialogue[0]["speaker"] == "Ren Carver"
    assert "Don't get used" in dialogue[0]["text"]
    assert "Mira, you heard" in dialogue[0]["text"]
    assert dialogue[1]["speaker"] == "Mira Ashford"
    assert "Nobody's rotting" in dialogue[1]["text"]
    assert "grab my crate" in dialogue[1]["text"]


def test_schema_dialogue_text_rejects_wrapping_quotes():
    schema = build_narration_schema(GARAGE_ROSTER)
    pattern = schema["properties"]["dialogue"]["items"]["properties"]["text"]["pattern"]
    # Portable negated first-char class (no lookarounds — Groq/Cohere reject those).
    # Must be real Unicode chars, not raw-string \uXXXX (RE2 rejects those escapes).
    assert "(?!" not in pattern and "(?<" not in pattern
    assert "\\u" not in pattern
    assert "\u201c" in pattern and "\u00ab" in pattern
    assert re.fullmatch(pattern, "Hello there.") is not None
    assert re.fullmatch(pattern, '"Hello there."') is None
    assert re.fullmatch(pattern, "\u201cHello there.\u201d") is None


def test_normalize_dialogue_row_strips_wrapping_quotes():
    from engine.narration_panels.schemas import normalize_dialogue_row

    row, err = normalize_dialogue_row(
        {"id": "D1", "speaker": "Ren Carver", "text": '"Deal."'},
        active_roster=GARAGE_ROSTER,
    )
    assert err is None
    assert row is not None
    assert row["text"] == "Deal."
