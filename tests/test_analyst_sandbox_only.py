import json

from engine.analyst import execute_analyst_pipeline


def _fake_ask_fn(prompt: str, _system: str = "", **_kwargs):
    p = prompt.lower()
    if "determine if this message changes" in p:
        return json.dumps({"state_relevant": True, "confidence": 0.99, "categories": ["milestone"]}), 0, 0, ""
    if "extract durable world-state deltas" in p:
        return json.dumps({"changes": [{"type": "milestone", "content": "A pact was sworn.", "confidence": 0.95}]}), 0, 0, ""
    return json.dumps({"status": "clean"}), 0, 0, ""


def test_analyst_sandbox_mode_skips_db_persist():
    context = {
        "memory_session_id": "sandbox_session",
        "turn_count": 3,
        "scene": "Shrine",
        "characters": [{"name": "Jordan"}, {"name": "Alex"}],
        "chat_mode": "character_dm",
        "target_character_name": "Jordan",
        "target_character_id": "jordan",
        "user_character_label": "Alex",
        "user_character": "you",
    }

    out = execute_analyst_pipeline(
        "Jordan swears an oath.",
        context,
        _fake_ask_fn,
        persist_changes=False,
    )

    assert out.get("status") == "success"
    assert out.get("persist_changes") is False
    ex = out.get("extractions") or []
    assert ex
    assert ex[0].get("committed") is True
    assert ex[0].get("flag") == "sandbox_only"
    assert out.get("persist_changes") is False
