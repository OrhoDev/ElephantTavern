"""Narrator secret lines: known facts vs NPC hide-directives. No prompts.py edits."""

from engine.secrets import narrator_secret_lines, record_discovery

KITCHEN_BODY = "Received an eviction notice yesterday for unpaid rent."


def _sm(audiences):
    return type(
        "SM",
        (),
        {
            "secrets": [
                {
                    "id": "eviction",
                    "body": KITCHEN_BODY,
                    "audiences": audiences,
                }
            ],
            "characters": {},
            "world_name": "standalone",
            "config": {},
        },
    )()


def _ctx(audiences, *, isolated=False, discoveries=None):
    joh = {"name": "Joh", "character_id": "joh", "state": {}}
    kim = {"name": "Kim Pine", "character_id": "kim", "state": {}}
    ctx = {
        "state_manager": _sm(audiences),
        "characters": [joh, kim],
        "user_character": "joh",
        "scene": "Hallway",
        "memory_isolated": isolated,
    }
    if discoveries:
        ctx["_secret_discoveries"] = discoveries
    return ctx


def test_scene_npc_only_secret_gets_hide_directive():
    text = narrator_secret_lines(_ctx(["Kim Pine"]))
    assert "Guarded secrets" in text
    assert "Kim Pine is actively hiding" in text
    assert KITCHEN_BODY not in text
    assert "must NOT reveal" in text
    assert "Known secrets" not in text


def test_player_audience_is_known_not_guarded():
    text = narrator_secret_lines(_ctx(["Joh"]))
    assert "Known secrets" in text
    assert KITCHEN_BODY in text
    assert "must NOT reveal" not in text
    assert "Guarded secrets" not in text


def test_player_discovery_drops_guardrail():
    ctx = _ctx(["Kim Pine"])
    record_discovery(ctx, "eviction", "Joh")
    text = narrator_secret_lines(ctx)
    assert "Known secrets" in text
    assert KITCHEN_BODY in text
    assert "must NOT reveal" not in text


def test_isolated_context_uses_sandbox_secrets():
    """memory_isolated is a cross-world leak firewall, not a secrets off switch."""
    text = narrator_secret_lines(_ctx(["Kim Pine"], isolated=True))
    assert "Guarded secrets" in text
    assert KITCHEN_BODY not in text
    assert "must NOT reveal" in text
