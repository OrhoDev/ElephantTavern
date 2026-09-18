"""Analyst combat_state extraction commits combat_active on context."""

from engine.analyst import _normalize_change_item, execute_analyst_pipeline


def test_normalize_combat_state():
    raw = {"type": "combat_state", "combat_active": True, "evidence": "blow landed", "confidence": 0.9}
    norm = _normalize_change_item(raw)
    assert norm is not None
    assert norm["type"] == "combat_state"
    assert norm["combat_active"] is True


def test_analyst_commits_combat_active():
    calls = []

    def ask_fn(prompt, system="", **kw):
        calls.append(prompt)
        if "Extract durable" in prompt:
            return (
                '{"changes": [{"type": "combat_state", "combat_active": true, '
                '"evidence": "Kim swung and connected.", "confidence": 0.92}]}',
                0,
                0,
                "ACTIVE",
            )
        return ('{"status": "clean"}', 0, 0, "ACTIVE")

    ctx = {
        "characters": [{"name": "Kim", "state": {}}],
        "combat_active": False,
        "memory_session_id": "test-session",
        "turn_count": 3,
        "_dpr_mode": "social",
        "state_manager": type("SM", (), {})(),
    }
    out = execute_analyst_pipeline(
        "User: hi\nNarrator: Kim swung and connected.",
        ctx,
        ask_fn,
        persist_changes=False,
    )
    assert ctx["combat_active"] is True
    committed = [e for e in out.get("extractions") or [] if e.get("type") == "combat_state"]
    assert committed and committed[0].get("committed") is True


def test_strip_defeated_from_narration_document_drops_speaker_and_marker():
    from engine.combat_state import strip_defeated_from_narration_document

    ctx = {
        "user_character": "jordan_reed",
        "characters": [
            {"name": "Jordan Reed", "character_id": "jordan_reed", "is_player": True, "state": {}},
            {
                "name": "Mira Ashford",
                "state": {"stats": {"hp": 0}, "conditions": ["Incapacitated"]},
            },
        ],
    }
    doc = {
        "narration": 'Mira drops. [[D1:Mira Ashford]] The courtyard holds.',
        "dialogue": [{"id": "D1", "speaker": "Mira Ashford", "text": "I am fine."}],
    }
    out = strip_defeated_from_narration_document(doc, ctx)
    assert out["dialogue"] == []
    assert "[[D1:Mira Ashford]]" not in out["narration"]
    assert "I am fine" not in str(out)
