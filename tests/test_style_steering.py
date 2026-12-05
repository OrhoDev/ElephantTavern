"""Style steering: summarizer bullets, raw exemplars, batched refresh."""

from pathlib import Path

from engine.chat_commands import _split_feedback_args
from engine.style_steering import (
    SUMMARIZER_SYSTEM,
    build_style_steering_block,
    build_summarizer_user_prompt,
    note_feedback_recorded,
    parse_summarizer_payload,
    pick_exemplars,
    run_style_steering_refresh,
    sanitize_prefer_bullets,
)


def test_sanitize_keeps_negation_leads():
    bullets = sanitize_prefer_bullets([
        "Use compound sentences with because and while.",
        "Do not chop thoughts into fragments.",
        "Never stack one-word zingers.",
        "Let one character ramble while the other stays flat.",
    ])
    assert bullets == [
        "Use compound sentences with because and while.",
        "Do not chop thoughts into fragments.",
        "Never stack one-word zingers.",
        "Let one character ramble while the other stays flat.",
    ]


def test_parse_summarizer_uses_prefer_array_only():
    raw = '{"prefer":["State the action directly.","Avoid similes."],"avoid":["similes"]}'
    assert parse_summarizer_payload(raw) == [
        "State the action directly.",
        "Avoid similes.",
    ]


def test_exemplars_prefer_session_over_world():
    session = [{
        "id": 2,
        "user_input": "session line",
        "narration_excerpt": "Session narration stays in one compound sentence.",
    }]
    world = [{
        "id": 1,
        "user_input": "world line",
        "narration_excerpt": "World narration is the backup pair.",
    }]
    both = pick_exemplars(session, world, inherit=True, limit=2)
    assert both[0]["user_input"] == "session line"
    assert both[1]["user_input"] == "world line"
    session_only = pick_exemplars(session, world, inherit=False, limit=2)
    assert len(session_only) == 1
    assert session_only[0]["narration"].startswith("Session narration")


def test_block_includes_bullets_and_raw_example():
    block = build_style_steering_block(
        {"session_prefs": {"style_steering_enabled": True}},
        prefer=["Use compound sentences.", "Do not stack three-word zingers."],
        exemplars=[{
            "user_input": "Order the dark roast.",
            "narration": "Dana wipes the counter because the rag is still damp.",
        }],
    )
    assert "<style_steering>" in block
    assert "Player style preferences:" in block
    assert "EXAMPLES" not in block
    assert "Order the dark roast." not in block
    assert "Do not stack three-word zingers." in block
    assert "AVOID" not in block
    assert "DISLIKED" not in block


def test_disabled_steering_emits_nothing():
    block = build_style_steering_block(
        {"session_prefs": {"style_steering_enabled": False}},
        prefer=["Use compound sentences."],
        exemplars=[{"user_input": "x", "narration": "y"}],
    )
    assert block == ""


def test_threshold_queues_at_three(monkeypatch):
    ctx = {"session_prefs": {}}
    monkeypatch.setattr("engine.style_steering.pending_feedback_count", lambda _c: 2)
    quiet = note_feedback_recorded(ctx)
    assert quiet["queued"] is False
    monkeypatch.setattr("engine.style_steering.pending_feedback_count", lambda _c: 3)
    queued = note_feedback_recorded(ctx)
    assert queued["queued"] is True
    assert ctx.get("style_steering_refresh_queued") is True


def test_refresh_stores_all_prefer_bullets(monkeypatch):
    ctx = {
        "world": "ashfall_crossing",
        "session_id": "save-1",
        "session_prefs": {"style_steering_enabled": True, "inherit_world_style_steering": False},
        "style_steering_refresh_queued": True,
    }
    monkeypatch.setattr(
        "engine.session_store.list_narration_feedback",
        lambda *a, **k: [{
            "id": 9,
            "sentiment": "bad",
            "note": "too choppy",
            "user_input": "sit",
            "narration_excerpt": "He sat. He waited. He sighed.",
        }],
    )
    monkeypatch.setattr(
        "engine.session_store.narration_feedback_max_id",
        lambda *a, **k: 9,
    )

    def ask(prompt, system="", **kwargs):
        assert system == SUMMARIZER_SYSTEM
        assert "DISLIKED" in prompt
        assert "too choppy" in prompt
        return (
            '{"prefer":["Keep related actions in one sentence.","Do not use fragments."]}',
            1,
            1,
            "ok",
        )

    out = run_style_steering_refresh(ctx, ask_fn=ask)
    assert out["status"] == "ok"
    assert ctx["style_steering_cache"]["prefer"] == [
        "Keep related actions in one sentence.",
        "Do not use fragments.",
    ]
    assert ctx["style_steering_refresh_queued"] is False


def test_summarizer_user_prompt_shape():
    prompt = build_summarizer_user_prompt([{
        "sentiment": "good",
        "note": "",
        "user_input": "hello",
        "narration_excerpt": "She waved.",
    }])
    assert "LIKED" in prompt
    assert "Return JSON" in prompt


def test_feedback_arg_split():
    assert _split_feedback_args("world refresh the tea was fine") == (
        True, True, None, False, "the tea was fine",
    )
    assert _split_feedback_args("solid voice") == (False, False, None, False, "solid voice")
    assert _split_feedback_args("12 nice pacing") == (False, False, 12, False, "nice pacing")
    assert _split_feedback_args("world @7 refresh note") == (True, True, 7, False, "note")
    assert _split_feedback_args("5 undo") == (False, False, 5, True, "")
    assert _split_feedback_args("@3 undo crisp") == (False, False, 3, True, "crisp")


def test_summarizer_hook_runs_after_analyst_idle():
    src = Path("api/deferred_analyst.py").read_text(encoding="utf-8")
    idle = src.index("mark_analyst_idle(job_id)")
    steer = src.index("schedule_style_steering_refresh")
    assert idle < steer
