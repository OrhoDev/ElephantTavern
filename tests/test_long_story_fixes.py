"""Bugs found by playing a long story with a real model."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from engine.ledger_view import known_facts_for_prompt
from engine.memory.identity import normalize_memory_event_id
from engine.memory_store import create_entity, get_active_attributes, set_attribute
from engine.narration_panels.ledger_repair import prepare_repaired_ledger, repair_prompt
from engine.narration_panels.ledger_tail import peel_ledger_tail
from engine.narration_panels.pacing import narration_max_chars, narration_runaway_chars
from engine.narration_panels.tagged_prose import tagged_prose_to_segments
from engine.narration_panels.tagged_prose_repair import repair_tagged_narrator_raw
import engine.pipeline.turn_narration_stage as stage_module
from engine.llm_router import EMPTY_REPLY, EMPTY_STREAM
from engine.pipeline import TurnContextState
from engine.pipeline.turn_narration_stage import NarrationStages
from engine.providers.openai_compat import _apply_openrouter_deepseek_thinking
from engine.secrets import narrator_secret_lines
from engine.witness_utils import event_shared_with_present

ROSTER = [{"name": "Jordan Reed"}, {"name": "Ren Carver"}, {"name": "Mira Ashford"}]
LEDGER_SPOT = "Just between us, Mira: I buried the old ledger under the third fence post at Dorrin farm."


def _ctx(names, key="long-fixes", **extra):
    chars = [{"name": n, "is_user": n == "Jordan Reed", "state": {}, "tier": "agent"} for n in names]
    ctx = {
        "scene": "Ember Market",
        "turn_count": 40,
        "memory_session_id": key,
        "character_name": "Jordan Reed",
        "user_character": "Jordan Reed",
        "characters": chars,
        "history": [],
        "state_manager": type("SM", (), {"world_name": "test", "config": {}, "characters": {}, "secrets": []})(),
        **extra,
    }
    return ctx


def _line(prompt, needle):
    rows = [row for row in prompt.splitlines() if needle in row]
    return rows[0] if rows else ""


@pytest.mark.parametrize(
    "seen_by, scene, shared",
    [
        (["Jordan", "Ren", "Kesh"], ["Jordan", "Ren", "Mira"], True),
        (["Jordan", "Kesh"], ["Jordan", "Mira"], False),  # nobody here shared it
        (["Ren", "Kesh"], ["Jordan", "Ren", "Mira"], False),  # the player was not there
        ([], ["Jordan", "Ren"], False),
        (None, ["Jordan", "Ren"], False),
    ],
)
def test_a_scene_is_shared_with_whoever_is_still_here(seen_by, scene, shared):
    assert event_shared_with_present(seen_by, scene, player="Jordan") is shared


def test_a_secret_says_who_knows_it():
    ctx = _ctx(["Jordan Reed", "Ren Carver", "Mira Ashford"])
    ctx["_session_secrets"] = [
        {"id": "sess_1", "body": "The watchword for the postern is cinder-nine.", "audiences": ["Guild Officer Kesh"]},
        {"id": "sess_2", "body": LEDGER_SPOT, "audiences": ["Mira Ashford"]},
        {"id": "sess_3", "body": "The bell tower has been empty for years.", "audiences": ["world"]},
    ]
    ctx["_secret_discoveries"] = {"sess_1": ["Jordan Reed"], "sess_2": ["Jordan Reed"]}
    text = narrator_secret_lines(ctx)
    assert "Ren Carver and Mira Ashford must not know or mention it" in _line(text, "watchword")
    spot = _line(text, "ledger")
    assert "known here to Jordan Reed and Mira Ashford; Ren Carver must not" in spot
    assert _line(text, "bell tower").endswith("for years.")


def test_settled_facts_leave_secrets_out_and_passing_moods_last(fresh_db):
    ctx = _ctx(["Jordan Reed", "Ren Carver", "Mira Ashford"], key="long-facts")
    ctx["_session_secrets"] = [{"id": "sess_2", "body": LEDGER_SPOT, "audiences": ["Mira Ashford"]}]
    sid = normalize_memory_event_id(ctx["memory_session_id"], ctx)
    jordan = create_entity("Jordan Reed", "character", world_id="test")

    def fact(topic, value, turn):
        set_attribute(jordan, f"knowledge.{topic}", value, "text", session_id=sid, turn_number=turn)

    fact("home", "Vellmouth", 1)
    for n in range(2, 16):
        fact(f"topic_{n}", f"detail number {n}", n)
    fact("ledger", "buried under the third fence post from the gate, wet side, at Dorrin farm", 20)
    fact("condition", "leaning on the salt seller's post", 21)
    lines = known_facts_for_prompt(ctx, ["Jordan Reed"])
    assert "Jordan Reed, home: Vellmouth" in lines
    assert not any("fence post" in line for line in lines)
    assert "condition" in lines[-1]


COPIED = """<ledger>
item {a} "silver compass" take
item {b} "silver compass" drop
promise {b} {a} "bring back the brass lantern"
fact "spare key" material "bone"
fact "spare key" alias "the bone key"
rel {a} {b} trusts
</ledger>"""


def test_the_retry_cannot_turn_its_own_examples_into_story():
    system, prompt = repair_prompt(user_input="I wait.", narration="Ren Carver counts carts.", roster=ROSTER)
    examples = prompt.split("Draft lines already written:")[1]
    assert not any(row["name"] in examples for row in ROSTER)
    ctx = {"characters": ROSTER, "_turn_user_input": "I wait.", "_turn_narration": "Ren Carver counts carts."}
    _prose, copied = peel_ledger_tail(COPIED.format(a="Person Two", b="Person One"), roster=ROSTER)
    assert (prepare_repaired_ledger({}, copied, ctx) or {}).get("rows", []) == []
    _prose, real_names = peel_ledger_tail(COPIED.format(a="Ren Carver", b="Jordan Reed"), roster=ROSTER)
    kept = {row["kind"] for row in prepare_repaired_ledger({}, real_names, ctx)["rows"]}
    assert not kept & {"item", "fact"}


def test_short_jobs_do_not_think_on_deepseek_through_openrouter():
    def extra(model, cap, provider="openrouter", off=False):
        params = {"model": model, "max_tokens": cap}
        _apply_openrouter_deepseek_thinking(params, provider=provider, off=off)
        return params.get("extra_body")

    assert extra("deepseek/deepseek-v4.1-flash", 220) == {"reasoning": {"enabled": False}}
    from engine.memory.lasting_facts import _ANSWER_TOKENS

    assert extra("deepseek/deepseek-v4.1-flash", _ANSWER_TOKENS) == {"reasoning": {"enabled": False}}
    assert extra("deepseek/deepseek-v4.1-flash", 2816) is None
    assert extra("deepseek/deepseek-r1", 220) is None
    assert extra("mistralai/mistral-small", 220) is None
    assert extra("deepseek/deepseek-v4.1-flash", 2816, off=True) == {"reasoning": {"enabled": False}}
    assert extra("deepseek/deepseek-r1", 2816, off=True) is None
    assert extra("deepseek-chat", 220, "deepseek") is None


def test_an_ordinary_long_reply_keeps_its_ending():
    ctx = {"session_prefs": {"narration_verbosity": "normal"}}
    assert narration_max_chars(ctx) == 1200, "still the length we ask for"
    assert narration_runaway_chars(ctx) >= 2400


def test_a_forgotten_close_does_not_swallow_the_same_speakers_next_line():
    raw = (
        "<Mira Ashford>I'll stand two behind you. A friend complaining is a page.\n\n"
        "Mira stepped off the awning post and started down the row, unhurried.\n\n"
        "<Mira Ashford>Come on, then.</Mira Ashford>"
    )
    fixed, _diag = repair_tagged_narrator_raw(raw, ROSTER)
    rows, _parse = tagged_prose_to_segments(fixed, active_roster=ROSTER)
    assert not any("<" in row["text"] for row in rows)
    assert [r["text"] for r in rows if r["type"] == "dialogue"] == [
        "I'll stand two behind you. A friend complaining is a page.", "Come on, then."]
    assert any("awning post" in r["text"] for r in rows if r["type"] == "narration")


def test_a_place_before_a_comma_is_not_a_nickname(fresh_db):
    from engine.memory.entity_aliases import bind_beat_entity_aliases

    ctx = _ctx(["Jordan Reed", "Ren Carver"], key="long-alias")
    ctx["_turn_narration"] = "Back down the lane, Ren had stopped hauling. Ren Carver, the handcart beside him, waited."
    normalize_memory_event_id(ctx["memory_session_id"], ctx)
    bind_beat_entity_aliases(ctx, turn_number=3)
    ren = create_entity("Ren Carver", "character", world_id="test")
    sid = normalize_memory_event_id(ctx["memory_session_id"], ctx)
    assert not [k for k in get_active_attributes(int(ren), session_id=sid) if k.startswith("alias.")]


def test_scenes_found_by_meaning_are_added_after_the_cut():
    from engine.memory.retrieval_fuse import add_meaning_matches

    def rows(*turns):
        return [{"id": n, "session_id": 1, "turn_number": n, "type": "turn", "content": f"t{n}"} for n in turns]

    def turns(found):
        return [row["turn_number"] for row in found]

    kept = rows(1, 2, 3)
    assert turns(add_meaning_matches(kept, rows(2, 9, 8, 7, 6), 4, rows(3, 5, 9, 4))) == [1, 5, 2, 9, 3, 8, 7]
    assert turns(add_meaning_matches(kept, rows(9, 8, 7), 2)) == [1, 9, 2, 8, 3]  # no notes yet
    assert add_meaning_matches(kept, rows(9), 0, rows(8)) == kept


def test_untouched_old_budget_numbers_move_up_but_chosen_ones_stay(tmp_path, monkeypatch):
    import json

    from engine import model_config as mc

    old = {"history_turns": 7, "prompt_total_max_chars": 24000, "waterfall_tier1_history_chars": 2000,
           "waterfall_nce_share": 0.7, "waterfall_memory_share": 0.3}
    for stored, total in ((old, 46000), ({**old, "prompt_total_max_chars": 18000}, 18000)):
        conn = mc._get_db()
        mc._ensure_model_config_table()
        conn.execute("INSERT OR REPLACE INTO model_config (task, config_json, updated_at) VALUES ('budget', ?, 0)",
                     (json.dumps(stored),))
        conn.commit()
        conn.close()
        got = mc.load_budget_config()
        assert (got.prompt_total_max_chars, got.history_turns) == (total, 7)
        assert got.waterfall_tier1_history_chars == (16000 if total == 46000 else 2000)


@pytest.mark.parametrize("streaming", [False, True])
def test_a_reply_lost_to_thinking_is_asked_for_again_without_it(monkeypatch, streaming):
    """Three replies in a row came back empty: each retry only gave the model more room to think."""
    stage = NarrationStages.__new__(NarrationStages)
    stage.tc = TurnContextState(user_input="I wait.", context={"characters": ROSTER, "turn_count": 1}, diagnostics={})
    stage.stream_events = object() if streaming else None
    stage._emit_stream_event = AsyncMock()
    calls = []

    async def ask(_task, _prompt, **kw):
        calls.append(kw.get("enable_thinking"))
        if kw.get("enable_thinking") is False:
            return "Ren Carver counts the carts while the ash settles on the rail. " * 4 + "\n<ledger>\nnone\n</ledger>", 1, 1, ""
        return f"[All providers failed for task 'narrator']\nFailed: x: {EMPTY_REPLY}", 0, 0, ""

    async def stream(_task, _prompt, **kw):
        calls.append(kw.get("enable_thinking"))
        yield f"[All providers failed for task 'narrator']\nFailed: x: {EMPTY_STREAM}"

    monkeypatch.setattr(stage_module, "llm_ask", ask)
    monkeypatch.setattr(stage_module, "llm_ask_stream", stream)
    accepted, reason = asyncio.run(stage._narrator_with_quality_gate("prompt", "sys", {}, 2816))
    assert (accepted, reason) == (True, "")
    assert calls == [None, False], "one lost try, then no more thinking"


FULL = "Ren Carver counts the carts while the ash settles on the rail. " * 4
CUT = FULL + "<Ren Carver>Six chits. That is all of it.</Ren Carver>\n\n<Ren Carver>Mind the rung. Mind the one under"


def _stage_that_answers(monkeypatch, *replies, provider="openrouter"):
    stage = NarrationStages.__new__(NarrationStages)
    stage.tc = TurnContextState(user_input="I wait.", context={"characters": ROSTER, "turn_count": 1}, diagnostics={})
    stage.stream_events = None
    stage._emit_stream_event = AsyncMock()
    left, calls = list(replies), []

    async def ask(_task, _prompt, **kw):
        calls.append(kw.get("enable_thinking"))
        return left.pop(0), 1, 1, ""

    monkeypatch.setattr(stage_module, "llm_ask", ask)
    monkeypatch.setattr("engine.llm_router.get_last_llm_route", lambda: {"provider": provider})
    result = asyncio.run(stage._narrator_with_quality_gate("prompt", "sys", {}, 2816))
    return result, calls, stage.tc.final_output


def test_a_reply_cut_mid_sentence_is_written_again(monkeypatch):
    done = FULL + "\n<ledger>\nnone\n</ledger>"
    result, calls, shown = _stage_that_answers(monkeypatch, CUT, done)
    assert result == (True, "") and calls == [None, False]
    assert "Mind the one" not in shown


@pytest.mark.parametrize("provider, replies", [("ollama", [CUT]), ("openrouter", [CUT, CUT]), ("openrouter", [CUT, "", ""])])
def test_a_reply_that_stays_cut_ends_at_a_full_sentence(monkeypatch, provider, replies):
    result, calls, shown = _stage_that_answers(monkeypatch, *replies, provider=provider)
    assert result == (True, "") and len(calls) == len(replies)
    assert "Mind the rung." in shown and "Mind the one" not in shown
    assert shown.endswith("Mind the rung.</>") and shown.count("<Ren Carver>") == shown.count("</>")


def test_only_a_broken_end_counts_as_cut():
    cut = stage_module._cut_mid_sentence
    for whole in (FULL, "He nods.\n<Ren Carver>Six ch—</Ren Carver>", "「行こう」と彼は言った。", "He sat down\n<ledger>\nnone\n</ledger>", ""):
        assert not cut(whole), whole
    assert cut("The skin goes pink, then")
