"""Combat flag: DPR sets sticky mode; ESE still applies combat_state for replay."""

from engine.analyst import _normalize_change_item
from engine.ese_apply import apply_ese_ops
from engine.pipeline.dpr import _apply_dpr_to_context
from engine.pipeline.turn import TurnContextState


def test_normalize_combat_state():
    raw = {"type": "combat_state", "combat_active": True, "evidence": "blow landed", "confidence": 0.9}
    norm = _normalize_change_item(raw)
    assert norm is not None
    assert norm["type"] == "combat_state"
    assert norm["combat_active"] is True


def test_dpr_unnamed_attack_leaves_combat_active_false_without_extract():
    tc = TurnContextState(
        user_input="I punch him in the jaw.",
        context={
            "characters": [{"name": "Ren", "state": {}}],
            "combat_active": False,
        },
        diagnostics={},
        is_combat=False,
    )
    _apply_dpr_to_context(tc)
    assert tc.context.get("combat_active") is not True


def test_milestone_fight_text_does_not_derive_combat_active():
    from engine.ese_apply import _derive_combat_active

    applied = [
        {
            "type": "milestone",
            "content": "The brawl spills into the street.",
            "committed": True,
        }
    ]
    assert _derive_combat_active(applied, {"characters": []}, social_mode=False) is None


def test_hostile_predicate_without_valence_does_not_derive_combat():
    from engine.ese_apply import _derive_combat_active

    applied = [
        {
            "type": "relation",
            "predicate": "hostile_toward",
            "object": "Jordan",
            "committed": True,
        }
    ]
    assert _derive_combat_active(applied, {"characters": []}, social_mode=False) is None


def test_ese_apply_commits_combat_state_for_replay_path():
    ctx = {
        "characters": [{"name": "Ren", "state": {}}],
        "combat_active": False,
        "turn_count": 3,
        "_dpr_mode": "social",
    }
    apply_ese_ops(
        [
            {
                "type": "combat_state",
                "combat_active": True,
                "evidence": "Ren swung and connected.",
                "confidence": 0.92,
                "committed": True,
            }
        ],
        ctx,
        persist_changes=False,
    )
    assert ctx["combat_active"] is True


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
