"""Narrator secret lines: known bodies vs hide-brief. No secret body on the brief."""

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
    jordan = {"name": "Jordan Reed", "character_id": "jordan", "state": {}}
    ren = {"name": "Ren Carver", "character_id": "ren", "state": {}}
    ctx = {
        "state_manager": _sm(audiences),
        "characters": [jordan, ren],
        "user_character": "jordan",
        "scene": "Hallway",
        "memory_isolated": isolated,
    }
    if discoveries:
        ctx["_secret_discoveries"] = discoveries
    return ctx


def test_scene_npc_only_secret_gets_hide_brief_without_body():
    text = narrator_secret_lines(_ctx(["Ren Carver"]))
    assert "Guarded secrets" in text
    assert "Ren Carver knows a private fact" in text
    assert KITCHEN_BODY not in text
    assert "Do not state" in text
    assert "Known secrets" not in text


def test_shared_secret_names_the_group_not_two_solo_facts():
    jordan = {"name": "Jordan Reed", "character_id": "jordan", "state": {}}
    ren = {"name": "Ren Carver", "character_id": "ren", "state": {}}
    mira = {"name": "Mira Ashford", "character_id": "mira", "state": {}}
    ctx = {
        "state_manager": _sm(["Ren Carver", "Mira Ashford"]),
        "characters": [jordan, ren, mira],
        "user_character": "jordan",
        "scene": "Hallway",
    }
    text = narrator_secret_lines(ctx)
    assert "Ren Carver and Mira Ashford share a private fact" in text
    assert text.count("private fact the player does not") == 1
    assert "Ren Carver knows a private fact" not in text
    assert KITCHEN_BODY not in text


def test_player_audience_is_known_not_guarded():
    text = narrator_secret_lines(_ctx(["Jordan Reed"]))
    assert "Known secrets" in text
    assert KITCHEN_BODY in text
    assert "Guarded secrets" not in text
    assert "private fact the player does not" not in text


def test_player_discovery_drops_hide_brief():
    ctx = _ctx(["Ren Carver"])
    record_discovery(ctx, "eviction", "Jordan Reed")
    text = narrator_secret_lines(ctx)
    assert "Known secrets" in text
    assert KITCHEN_BODY in text
    assert "Guarded secrets" not in text


def test_isolated_context_uses_sandbox_secrets():
    """memory_isolated is a cross-world leak firewall, not a secrets off switch."""
    text = narrator_secret_lines(_ctx(["Ren Carver"], isolated=True))
    assert "Guarded secrets" in text
    assert KITCHEN_BODY not in text
