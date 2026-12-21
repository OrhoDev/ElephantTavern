"""Intent disclose unlocks a body for the same-turn narrator."""

from engine.pipeline import TurnContextState, _apply_dpr_to_context, _should_skip_intent
from engine.secrets import (
    apply_intent_discloses,
    narrator_secret_lines,
    scene_has_unrevealed_holder_secret,
)

KITCHEN_BODY = "Received an eviction notice yesterday for unpaid rent."


def _ctx():
    sm = type(
        "SM",
        (),
        {
            "secrets": [
                {
                    "id": "eviction",
                    "body": KITCHEN_BODY,
                    "audiences": ["Ren Carver"],
                }
            ],
            "characters": {},
            "world_name": "standalone",
            "config": {},
        },
    )()
    return {
        "state_manager": sm,
        "characters": [
            {"name": "Jordan Reed", "character_id": "jordan", "is_player": True, "state": {}},
            {"name": "Ren Carver", "character_id": "ren", "state": {}},
        ],
        "user_character": "jordan",
        "scene": "Hallway",
        "systems": {"npc_intent": True},
    }


def test_unrevealed_holder_secret_is_detected():
    assert scene_has_unrevealed_holder_secret(_ctx()) is True


def test_social_turn_still_skips_intent_when_a_holder_secret_is_unrevealed():
    ctx = _ctx()
    tc = TurnContextState(
        user_input="Hey Ren, what's going on?",
        context=ctx,
    )
    _apply_dpr_to_context(tc)
    skip, reason = _should_skip_intent(tc)
    assert skip is True
    assert reason == "dpr_social_mode"


def test_disclose_token_unlocks_body_for_narrator():
    ctx = _ctx()
    locked = narrator_secret_lines(ctx)
    assert KITCHEN_BODY not in locked
    assert "Guarded secrets" in locked
    unlocked = apply_intent_discloses(
        ctx,
        {
            "environment_event": "",
            "actions": [
                {
                    "actor_id": "ren",
                    "actor_name": "Ren Carver",
                    "action": "looks at Jordan Reed",
                    "beat": "finally tells the truth",
                    "target": "Jordan Reed",
                    "disclose": "s1",
                }
            ],
        },
    )
    assert unlocked == ["eviction"]
    text = narrator_secret_lines(ctx)
    assert KITCHEN_BODY in text
    assert "Known secrets" in text
    assert "Guarded secrets" not in text


def test_non_holder_cannot_disclose():
    ctx = _ctx()
    ctx["characters"].append({"name": "Guild Officer Kesh", "character_id": "guild_officer_kesh", "state": {}})
    unlocked = apply_intent_discloses(
        ctx,
        {
            "actions": [
                {
                    "actor_id": "guild_officer_kesh",
                    "actor_name": "Guild Officer Kesh",
                    "action": "shrugs",
                    "beat": "guessing",
                    "disclose": "s1",
                }
            ],
        },
    )
    assert unlocked == []
    assert KITCHEN_BODY not in narrator_secret_lines(ctx)
