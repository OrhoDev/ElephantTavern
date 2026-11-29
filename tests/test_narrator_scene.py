"""Narrator-owned macro scene updates (JSON field and scene_update tag)."""

from unittest.mock import patch

from engine.location.narrator_scene import (
    apply_narrator_scene_update,
    resolve_and_apply_narrator_scene,
    scene_label_from_narration_document,
    scene_label_from_raw_response,
)


def test_scene_label_from_document_and_tag():
    assert scene_label_from_narration_document({"scene_update": "  Park  "}) == "Park"
    assert scene_label_from_narration_document({"scene": "Alley"}) == "Alley"
    assert scene_label_from_narration_document({"scene_update": "none"}) == ""
    raw = 'Prose here.\n<scene_update>Bus Stop</scene_update>'
    assert scene_label_from_raw_response(raw) == "Bus Stop"


def test_resolve_and_apply_prefers_document_over_tag():
    ctx = {"scene": "Home", "state_manager": type("SM", (), {"locations": []})()}
    events = []
    diag = {}
    with patch("engine.location.narrator_scene.apply_narrator_scene_update") as mock_apply:
        mock_apply.return_value = {"label": "Park"}
        resolve_and_apply_narrator_scene(
            ctx,
            narration_document={"scene_update": "Park"},
            raw_response="<scene_update>Other</scene_update>",
            turn_events=events,
            diagnostics=diag,
        )
        mock_apply.assert_called_once()
        assert mock_apply.call_args.kwargs["label"] == "Park"


class _SM:
    def __init__(self):
        self.characters = {}
        self.world_name = "test"
        self.locations = []


def test_scene_update_mints_named_site_without_player_travel():
    ctx = {
        "scene": "Home",
        "_turn_user_input": "I turn toward the video store and park.",
        "state_manager": _SM(),
        "characters": [],
    }
    diag = {}
    out = apply_narrator_scene_update(ctx, label="Video Store", diagnostics=diag)
    assert out and not out.get("skipped")
    assert ctx["scene"] == "Video Store"


def test_scene_update_refuses_interior_and_abstract():
    ctx = {
        "scene": "Home",
        "_turn_user_input": "Hey, Kim.",
        "state_manager": _SM(),
        "characters": [],
    }
    bath = apply_narrator_scene_update(ctx, label="Kitchen", diagnostics={})
    assert bath and bath.get("reason") == "interior"
    assert ctx["scene"] == "Home"
    quiet = apply_narrator_scene_update(ctx, label="quiet", diagnostics={})
    assert quiet and quiet.get("reason") == "unacceptable_place"
    assert ctx["scene"] == "Home"


def test_scene_update_applies_when_player_walks_there():
    ctx = {
        "scene": "Home",
        "_turn_user_input": "I walk to the video store.",
        "user_character": "Jack Doyle",
        "characters": [{"name": "Jack Doyle", "state": {}, "location": {"current": "Home"}}],
        "state_manager": _SM(),
        "session_locations": [{"name": "Home"}, {"name": "Video Store"}],
    }
    diag = {}
    out = apply_narrator_scene_update(ctx, label="Video Store", diagnostics=diag)
    assert out and not out.get("skipped")
    assert ctx["scene"] == "Video Store"


def test_cafe_reuses_the_live_meal_site():
    ctx = {
        "scene": "The Diner",
        "state_manager": _SM(),
        "characters": [],
        "session_locations": [{"name": "The Diner"}],
    }
    out = apply_narrator_scene_update(ctx, label="cafe", diagnostics={})
    assert out and out.get("reused") is True
    assert ctx["scene"] == "The Diner"


def test_cafe_reuses_second_cup_via_cup_hint():
    ctx = {
        "scene": "Second Cup",
        "state_manager": _SM(),
        "characters": [],
        "session_locations": [{"name": "Second Cup"}],
    }
    out = apply_narrator_scene_update(ctx, label="a cafe", diagnostics={})
    assert out and out.get("reused") is True
    assert ctx["scene"] == "Second Cup"


def test_negated_roster_mention_is_not_an_attach():
    from engine.presence.narrator_cast import roster_names_mentioned_in_text

    class _CastSM(_SM):
        def __init__(self):
            super().__init__()
            self.characters = {
                "scott_pilgrim": {"character_id": "scott_pilgrim", "name": "Scott Pilgrim"},
            }

    ctx = {"state_manager": _CastSM(), "user_character": "Jack Doyle"}
    assert roster_names_mentioned_in_text(
        ctx, 'Two coffees. We are not talking about Scott yet.'
    ) == []
    assert roster_names_mentioned_in_text(
        ctx, "Scott Pilgrim is supposed to be at the door."
    ) == ["Scott Pilgrim"]


def test_place_commit_attaches_roster_name_from_player_line():
    class _CastSM(_SM):
        def __init__(self):
            super().__init__()
            self.characters = {
                "scott_pilgrim": {"character_id": "scott_pilgrim", "name": "Scott Pilgrim"},
            }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Driveway",
        "_turn_user_input": "I walk into Cameron House where Scott is waiting.",
        "state_manager": _CastSM(),
        "characters": [{"name": "Jack Doyle", "state": {}}],
        "user_character": "Jack Doyle",
    }
    diag = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response="You arrive.\n<scene_update>Cameron House</scene_update>\n",
        diagnostics=diag,
    )
    assert ctx["scene"] == "Cameron House"
    assert "Scott Pilgrim" in [c["name"] for c in ctx["characters"]]
    present = diag.get("narrator_present") or {}
    # after_scene_commit may attach first; narrator_present then reports already.
    assert "Scott Pilgrim" in (
        (present.get("spawned") or []) + (present.get("already") or [])
    )


def test_follow_kim_to_cameron_establishes_place():
    """Live phrasing: follow <person> to <site> must parse as travel."""
    from engine.location.travel import turn_establishes_place

    ctx = {
        "scene": "Driveway",
        "session_locations": {"Cameron House": {"name": "Cameron House"}},
    }
    user = (
        "\"We're close.\"\n"
        "*I respond as I exit the car and follow Kim to Cameron House.*"
    )
    assert turn_establishes_place(user, ctx) == "Cameron House"


def test_narrator_prose_scott_without_present_does_not_spawn():
    """Narrator inventing Scott in prose is not a cast write without <present>."""
    class _CastSM(_SM):
        def __init__(self):
            super().__init__()
            self.characters = {
                "scott_pilgrim": {
                    "character_id": "scott_pilgrim",
                    "name": "Scott Pilgrim",
                },
                "kim_pine": {"character_id": "kim_pine", "name": "Kim Pine"},
            }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Driveway",
        "_turn_user_input": (
            "\"We're close.\" "
            "*I respond as I exit the car and follow Kim to Cameron House.*"
        ),
        "state_manager": _CastSM(),
        "characters": [
            {"name": "Jack Doyle", "state": {}},
            {"name": "Kim Pine", "state": {}},
        ],
        "user_character": "Jack Doyle",
    }
    raw = (
        "Kim kicks the door open.\n"
        "<Kim Pine>Rock bottom with a liquor licence.</>\n"
        "Scott spills out with a bass on his back.\n"
        "<Scott Pilgrim>Kim! You came!</>\n"
        "<scene_update>Cameron House</scene_update>\n"
    )
    diag = {}
    resolve_and_apply_narrator_scene(ctx, raw_response=raw, diagnostics=diag)
    assert ctx["scene"] == "Cameron House"
    names = [c["name"] for c in ctx["characters"]]
    assert "Kim Pine" in names
    assert "Scott Pilgrim" not in names


def test_ensure_commit_attaches_scott_when_player_names_him():
    """Ensure/analyst place commit must attach player-named roster (not stamp-only)."""
    from engine.location import ensure_scene_commit_after_analyst

    class _CastSM(_SM):
        def __init__(self):
            super().__init__()
            self.locations = [
                {"id": "driveway", "name": "Driveway", "parent": None},
                {"id": "cameron", "name": "Cameron House", "parent": None},
            ]
            self.characters = {
                "scott_pilgrim": {
                    "character_id": "scott_pilgrim",
                    "name": "Scott Pilgrim",
                },
            }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Driveway",
        "turn_count": 12,
        "_turn_user_input": (
            "*I follow Kim into Cameron House.* "
            '"Scott Pilgrim — if you\'re at the door, we talk."'
        ),
        "session_locations": {
            "Driveway": {"name": "Driveway"},
            "Cameron House": {"name": "Cameron House"},
        },
        "state_manager": _CastSM(),
        "characters": [{"name": "Jack Doyle", "is_player": True, "state": {}}],
        "user_character": "Jack Doyle",
        "systems": {"encounters": True},
        "memory_session_id": "follow-scott",
    }
    extractions = [
        {
            "type": "attribute",
            "entity": "Jack Doyle",
            "attribute": "location.current",
            "new_value": "Cameron House",
            "committed": True,
        }
    ]
    move = ensure_scene_commit_after_analyst(
        ctx,
        user_input=ctx["_turn_user_input"],
        narration="Kim shoulders through the door.",
        extractions=extractions,
    )
    assert move and not move.get("skipped")
    assert ctx["scene"] == "Cameron House"
    assert "Scott Pilgrim" in [c["name"] for c in ctx["characters"]]
    named = (move.get("finalize") or {}).get("named_cast") or {}
    assert "Scott Pilgrim" in (named.get("spawned") or [])


def test_present_spawns_roster_name_and_drops_a_role():
    from engine.location.narrator_scene import resolve_and_apply_narrator_scene

    class _CastSM(_SM):
        def __init__(self):
            super().__init__()
            self.characters = {
                "scott_pilgrim": {"character_id": "scott_pilgrim", "name": "Scott Pilgrim"},
            }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Driveway",
        "_turn_user_input": "I turn toward Cameron House and park.",
        "state_manager": _CastSM(),
        "characters": [{"name": "Jack Doyle", "state": {}}],
        "user_character": "Jack Doyle",
    }
    raw = (
        "Scott is already inside.\n"
        "<scene_update>Cameron House</scene_update>\n"
        "<present>Scott Pilgrim</present>\n"
        "<present>a bouncer</present>"
    )
    diag = {}
    resolve_and_apply_narrator_scene(ctx, raw_response=raw, diagnostics=diag)
    assert ctx["scene"] == "Cameron House"
    names = [c["name"] for c in ctx["characters"]]
    assert "Scott Pilgrim" in names
    assert not any("bouncer" in n.lower() for n in names)
    dropped = diag.get("narrator_present", {}).get("dropped") or []
    assert any(row.get("flag") == "entity_not_in_scene" for row in dropped)


def test_apply_respects_location_lock():
    ctx = {}
    diag = {}
    with patch("engine.session_locks.is_location_locked", return_value=True):
        out = apply_narrator_scene_update(ctx, label="Elsewhere", diagnostics=diag)
    assert out and out.get("skipped") is True
    assert diag.get("narrator_scene_update", {}).get("reason") == "location_locked"


def test_uncued_macro_jump_commits_when_acceptable():
    """Narrator may infer a place move without a travel-extract SITE MOVE cue."""
    class _LocSM(_SM):
        def __init__(self):
            super().__init__()
            self.locations = [
                {"id": "chaos-theatre", "name": "Chaos Theatre", "parent": ""},
                {"id": "cameron", "name": "Cameron House", "parent": ""},
            ]

    ctx = {
        "scene": "Cameron House",
        "_narrator_site_move_cued": False,
        "state_manager": _LocSM(),
        "characters": [{"name": "Jack Doyle", "state": {}}],
        "user_character": "Jack Doyle",
        "session_locations": {},
    }
    diag = {}
    with patch("engine.presence.boundary.apply_scene_side_effects", return_value={}):
        out = apply_narrator_scene_update(
            ctx, label="Chaos Theatre", diagnostics=diag
        )
    assert out and not out.get("skipped")
    assert ctx["scene"] == "Chaos Theatre"


def test_compound_catalog_label_canonicalizes_when_cued():
    class _LocSM(_SM):
        def __init__(self):
            super().__init__()
            self.locations = [
                {"id": "chaos-theatre", "name": "Chaos Theatre", "parent": ""},
            ]

    ctx = {
        "scene": "Driveway",
        "_narrator_site_move_cued": True,
        "state_manager": _LocSM(),
        "characters": [{"name": "Jack Doyle", "state": {}}],
        "user_character": "Jack Doyle",
        "session_locations": {},
    }
    diag = {}
    out = apply_narrator_scene_update(
        ctx, label="Chaos Theatre - back alley load-in", diagnostics=diag
    )
    assert out and not out.get("skipped")
    assert ctx["scene"] == "Chaos Theatre"


def test_party_split_remain_despawns_leavers():
    class _CastSM(_SM):
        def __init__(self):
            super().__init__()
            self.characters = {
                "scott_pilgrim": {"character_id": "scott_pilgrim", "name": "Scott Pilgrim"},
                "stephen_stills": {"character_id": "stephen_stills", "name": "Stephen Stills"},
                "kim_pine": {"character_id": "kim_pine", "name": "Kim Pine"},
            }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Cameron House",
        "_narrator_site_move_cued": False,
        "state_manager": _CastSM(),
        "characters": [
            {"name": "Jack Doyle", "state": {}},
            {"name": "Kim Pine", "character_id": "kim_pine", "state": {}},
            {"name": "Stephen Stills", "character_id": "stephen_stills", "state": {}},
        ],
        "user_character": "Jack Doyle",
    }
    diag = {}
    # Party split: omit scene_update; present = who remains with the player.
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "Stephen heads to Chaos Theatre without you.\n"
            "<present>Kim Pine</present>\n"
        ),
        diagnostics=diag,
    )
    assert ctx["scene"] == "Cameron House"
    names = [c["name"] for c in ctx["characters"]]
    assert "Kim Pine" in names
    assert "Jack Doyle" in names
    assert "Stephen Stills" not in names
    assert "Stephen Stills" in (diag.get("narrator_present", {}).get("left") or [])


def test_same_site_scene_update_uses_remain_not_additive_join():
    """Same-site scene_update + present must not keep leavers via additive join."""
    from engine.location.narrator_scene import resolve_and_apply_narrator_scene

    class _CastSM:
        characters = {
            "wallace_wells": {"character_id": "wallace_wells", "name": "Wallace Wells"},
            "kim_pine": {"character_id": "kim_pine", "name": "Kim Pine"},
        }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Chaos Theatre",
        "_turn_user_input": (
            "*Wallace peels off down the block alone and is gone from this scene.* "
            '"Kim stays with me. Wallace is not here anymore."'
        ),
        "state_manager": _CastSM(),
        "characters": [
            {"name": "Jack Doyle", "state": {}},
            {"name": "Kim Pine", "character_id": "kim_pine", "state": {}},
            {"name": "Wallace Wells", "character_id": "wallace_wells", "state": {}},
        ],
        "user_character": "Jack Doyle",
    }
    diag = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "Kim stays put.\n"
            "<scene_update>Chaos Theatre</scene_update>\n"
            "<present>Kim Pine</present>\n"
            "<present>Wallace Wells</present>\n"
        ),
        diagnostics=diag,
    )
    assert ctx["scene"] == "Chaos Theatre"
    names = [c["name"] for c in ctx["characters"]]
    assert "Kim Pine" in names
    assert "Wallace Wells" not in names
    assert "Wallace Wells" in (diag.get("narrator_present", {}).get("left") or [])


def test_player_leave_language_despawns_without_present_tags():
    """When the narrator omits remain tags, explicit player leave still drops cast."""
    from engine.location.narrator_scene import resolve_and_apply_narrator_scene

    class _CastSM:
        characters = {
            "wallace_wells": {"character_id": "wallace_wells", "name": "Wallace Wells"},
            "kim_pine": {"character_id": "kim_pine", "name": "Kim Pine"},
        }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Chaos Theatre",
        "_narrator_site_move_cued": False,
        "_turn_user_input": (
            "*Wallace peels off down the block alone and is gone from this scene.* "
            '"Kim stays with me. Wallace is not here anymore."'
        ),
        "state_manager": _CastSM(),
        "characters": [
            {"name": "Jack Doyle", "state": {}},
            {"name": "Kim Pine", "character_id": "kim_pine", "state": {}},
            {"name": "Wallace Wells", "character_id": "wallace_wells", "state": {}},
        ],
        "user_character": "Jack Doyle",
    }
    diag = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response="Kim watches him go and stays by the door.\n",
        diagnostics=diag,
    )
    assert ctx["scene"] == "Chaos Theatre"
    names = [c["name"] for c in ctx["characters"]]
    assert "Kim Pine" in names
    assert "Jack Doyle" in names
    assert "Wallace Wells" not in names
    assert "Wallace Wells" in (diag.get("narrator_present", {}).get("left") or [])


def test_same_site_reaffirm_without_split_does_not_wipe_companions():
    """Partial <present> on a same-site reaffirm must not despawn traveling companions."""
    from engine.location.narrator_scene import resolve_and_apply_narrator_scene

    class _CastSM:
        characters = {
            "kim_pine": {"character_id": "kim_pine", "name": "Kim Pine"},
            "knives_chau": {"character_id": "knives_chau", "name": "Knives Chau"},
        }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Lee's Palace",
        "_turn_user_input": (
            "Earlier — Scott. Remind me what you said about him, "
            "without turning it into a comic book."
        ),
        "state_manager": _CastSM(),
        "characters": [
            {"name": "Jack Doyle", "state": {}},
            {"name": "Kim Pine", "character_id": "kim_pine", "state": {}},
            {"name": "Knives Chau", "character_id": "knives_chau", "state": {}},
        ],
        "user_character": "Jack Doyle",
    }
    diag = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "Knives answers about Scott.\n"
            "<scene_update>Lee's Palace</scene_update>\n"
            "<present>Jack Doyle</present>\n"
            "<present>Knives Chau</present>\n"
        ),
        diagnostics=diag,
    )
    assert ctx["scene"] == "Lee's Palace"
    names = [c["name"] for c in ctx["characters"]]
    assert "Kim Pine" in names
    assert "Knives Chau" in names
    assert "Kim Pine" not in (diag.get("narrator_present", {}).get("left") or [])
