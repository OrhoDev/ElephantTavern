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
    assert scene_label_from_raw_response("<scene_update>Ember Market</>\nThe awning sags.") == "Ember Market"
    assert (
        scene_label_from_raw_response("<scene_update>Ember Market\nThe awning sags.")
        == "Ember Market"
    )
    assert scene_label_from_raw_response("The awning sags.\n<scene_update>Ember Market") == ""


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

    def get_character(self, ref):
        key = str(ref or "").strip().lower()
        for cid, data in (self.characters or {}).items():
            if not isinstance(data, dict):
                continue
            if key in (str(cid).lower(), str(data.get("name") or "").lower()):
                return data
        return None


def test_scene_commit_follows_the_beat_after_a_social_take():
    """A place tag inside the peeled social take is not the committed site."""
    from unittest.mock import MagicMock

    from engine.pipeline.turn import TurnContextState
    from engine.pipeline.turn_narration_stage import NarrationStages

    raw = (
        "<social_take><scene_update>Wrong Site</scene_update>\nnone\n</social_take>\n"
        "<scene_update>Ember Market</scene_update>\n"
        "<Ren Carver>Quieter, sure.</>\n"
    )
    tc = TurnContextState(
        user_input="hello",
        context={
            "scene": "Home",
            "characters": [{"name": "Ren Carver"}],
            "user_character": "Jordan Reed",
            "state_manager": _SM(),
            "turn_count": 1,
        },
        diagnostics={},
    )
    tc.response = raw
    host = MagicMock()
    host.tc = tc
    host.stream_events = None
    stage = NarrationStages.__new__(NarrationStages)
    stage.__dict__.update(host.__dict__)
    stage._adopt_tagged_prose(raw)
    assert scene_label_from_raw_response(raw) == "Wrong Site"
    assert scene_label_from_raw_response(stage._scene_raw_for_commit()) == "Ember Market"
    resolve_and_apply_narrator_scene(
        tc.context,
        raw_response=stage._scene_raw_for_commit(),
        diagnostics=tc.diagnostics,
        turn_events=tc.turn_events,
    )
    assert tc.context["scene"] == "Ember Market"


def test_a_later_conflicting_site_does_not_commit():
    """The place is the tag that survives the tail drop, not a later correction."""
    raw = (
        "<scene_update>Ember Market</scene_update>\n"
        "<present>Ren Carver</present>\n"
        "<Ren Carver>Quieter, sure.</>\n"
        "<scene_update>Crossing Gate</scene_update>\n"
        "<present>Guild Officer Kesh</present>\n"
        "At the gate, Guild Officer Kesh came up the lane."
    )
    ctx = {
        "scene": "Home",
        "state_manager": _SM(),
        "characters": [{"name": "Ren Carver"}],
        "user_character": "Jordan Reed",
    }
    diag = {}
    resolve_and_apply_narrator_scene(ctx, raw_response=raw, diagnostics=diag)
    assert ctx["scene"] == "Ember Market"
    assert "Guild Officer Kesh" not in str(diag.get("narrator_present") or {})
    assert "later_scene_tag:Crossing Gate" in (diag.get("later_scene_tag_dropped") or [])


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
        "_turn_user_input": "Hey, Ren.",
        "state_manager": _SM(),
        "characters": [],
    }
    kitchen = apply_narrator_scene_update(ctx, label="Kitchen", diagnostics={})
    assert kitchen and not kitchen.get("skipped")
    assert ctx["scene"] == "Kitchen"
    bath = apply_narrator_scene_update(ctx, label="Bathroom", diagnostics={})
    assert bath and bath.get("skipped")
    assert ctx["scene"] == "Kitchen"
    quiet = apply_narrator_scene_update(ctx, label="quiet", diagnostics={})
    assert quiet and quiet.get("reason") == "unacceptable_place"
    assert ctx["scene"] == "Kitchen"


def test_scene_update_applies_when_player_walks_there():
    ctx = {
        "scene": "Home",
        "_turn_user_input": "I walk to the video store.",
        "user_character": "Jordan Reed",
        "characters": [{"name": "Jordan Reed", "state": {}, "location": {"current": "Home"}}],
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


def test_cafe_reuses_cinder_cup_via_cup_hint():
    ctx = {
        "scene": "Cinder Cup",
        "state_manager": _SM(),
        "characters": [],
        "session_locations": [{"name": "Cinder Cup"}],
    }
    out = apply_narrator_scene_update(ctx, label="a cafe", diagnostics={})
    assert out and out.get("reused") is True
    assert ctx["scene"] == "Cinder Cup"


def test_negated_roster_mention_is_not_an_attach():
    from engine.presence.narrator_cast import roster_names_mentioned_in_text

    class _CastSM(_SM):
        def __init__(self):
            super().__init__()
            self.characters = {
                "mira_ashford": {"character_id": "mira_ashford", "name": "Mira Ashford"},
            }

    ctx = {"state_manager": _CastSM(), "user_character": "Jordan Reed"}
    assert roster_names_mentioned_in_text(
        ctx, 'Two coffees. We are not talking about Mira yet.'
    ) == []
    assert roster_names_mentioned_in_text(
        ctx, "Mira Ashford is supposed to be at the door."
    ) == ["Mira Ashford"]
    assert roster_names_mentioned_in_text(
        ctx, "Mira stayed inside."
    ) == []


def test_place_commit_does_not_attach_a_player_mention_without_present():
    class _CastSM(_SM):
        def __init__(self):
            super().__init__()
            self.characters = {
                "mira_ashford": {"character_id": "mira_ashford", "name": "Mira Ashford"},
            }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Driveway",
        "_turn_user_input": "I walk into Crossing Gate where Mira is waiting.",
        "state_manager": _CastSM(),
        "characters": [{"name": "Jordan Reed", "state": {}}],
        "user_character": "Jordan Reed",
    }
    diag = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response="You arrive.\n<scene_update>Crossing Gate</scene_update>\n",
        diagnostics=diag,
    )
    assert ctx["scene"] == "Crossing Gate"
    assert "Mira Ashford" not in [c["name"] for c in ctx["characters"]]
    assert "_narrator_travel_company" not in ctx
    assert ctx.get("_narrator_place_committed_last_beat") is True


def test_a_place_tag_that_repeats_the_open_site_is_not_a_commit():
    ctx = {"scene": "Crossing Gate", "characters": [], "user_character": "Jordan Reed"}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response="<scene_update>Crossing Gate</scene_update>\nRen stays at the wicket.",
        diagnostics={},
    )
    assert ctx["scene"] == "Crossing Gate"
    assert ctx.get("_narrator_place_committed_last_beat") is False


def test_a_reply_with_no_place_tag_is_remembered_as_uncommitted():
    ctx = {"scene": "Crossing Gate", "characters": [], "user_character": "Jordan Reed"}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response="Ren stays at the wicket and does not walk.",
        diagnostics={},
    )
    assert ctx["scene"] == "Crossing Gate"
    assert ctx.get("_narrator_place_committed_last_beat") is False


def test_follow_ren_to_crossing_gate_does_not_move_until_the_tag():
    """A follow line does not move the scene. The narrator tag does."""
    from engine.location import resolve_turn_scene_move

    ctx = {
        "scene": "Driveway",
        "turn_count": 3,
        "session_locations": {"Crossing Gate": {"name": "Crossing Gate"}},
        "characters": [],
    }
    user = (
        "\"We're close.\"\n"
        "*I respond as I exit the car and follow Ren to Crossing Gate.*"
    )
    resolved = resolve_turn_scene_move(ctx, user_input=user)
    assert resolved["winner"] is None
    assert ctx["scene"] == "Driveway"
    out = apply_narrator_scene_update(ctx, label="Crossing Gate", diagnostics={})
    assert out and not out.get("skipped")
    assert ctx["scene"] == "Crossing Gate"


def test_narrator_prose_mira_without_present_keeps_the_companion():
    """A site change with no <present> tags keeps who was already walking along.

    Speech does not spawn Mira. She was not in the company.
    """
    class _CastSM(_SM):
        def __init__(self):
            super().__init__()
            self.characters = {
                "mira_ashford": {
                    "character_id": "mira_ashford",
                    "name": "Mira Ashford",
                },
                "ren_carver": {"character_id": "ren_carver", "name": "Ren Carver"},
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
            "*I respond as I exit the car and follow Ren to Crossing Gate.*"
        ),
        "state_manager": _CastSM(),
        "characters": [
            {"name": "Jordan Reed", "state": {}},
            {"name": "Ren Carver", "state": {}},
        ],
        "user_character": "Jordan Reed",
    }
    raw = (
        "Ren kicks the door open.\n"
        "<Ren Carver>Rock bottom with a liquor licence.</>\n"
        "Mira spills out with a crate on his back.\n"
        "<Mira Ashford>Ren! You came!</>\n"
        "<scene_update>Crossing Gate</scene_update>\n"
    )
    diag = {}
    resolve_and_apply_narrator_scene(ctx, raw_response=raw, diagnostics=diag)
    assert ctx["scene"] == "Crossing Gate"
    names = [c["name"] for c in ctx["characters"]]
    assert "Jordan Reed" in names
    assert "Ren Carver" in names
    assert "Mira Ashford" not in names


def test_ensure_does_not_move_from_a_player_line():
    """A player line and an analyst location row do not open the place."""
    from engine.location import ensure_scene_commit_after_analyst

    class _CastSM(_SM):
        def __init__(self):
            super().__init__()
            self.locations = [
                {"id": "driveway", "name": "Driveway", "parent": None},
                {"id": "crossing-gate", "name": "Crossing Gate", "parent": None},
            ]
            self.characters = {
                "mira_ashford": {
                    "character_id": "mira_ashford",
                    "name": "Mira Ashford",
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
            "*I follow Ren into Crossing Gate.* "
            '"Mira Ashford — if you\'re at the door, we talk."'
        ),
        "session_locations": {
            "Driveway": {"name": "Driveway"},
            "Crossing Gate": {"name": "Crossing Gate"},
        },
        "state_manager": _CastSM(),
        "characters": [{"name": "Jordan Reed", "is_player": True, "state": {}}],
        "user_character": "Jordan Reed",
        "systems": {"encounters": True},
        "memory_session_id": "follow-mira",
    }
    extractions = [
        {
            "type": "attribute",
            "entity": "Jordan Reed",
            "attribute": "location.current",
            "new_value": "Crossing Gate",
            "committed": True,
        }
    ]
    move = ensure_scene_commit_after_analyst(
        ctx,
        user_input=ctx["_turn_user_input"],
        narration="Ren shoulders through the door.",
        extractions=extractions,
    )
    assert not move or move.get("skipped")
    assert ctx["scene"] == "Driveway"
    assert "Mira Ashford" not in [c["name"] for c in ctx["characters"]]


def test_present_spawns_roster_name_and_drops_a_role():
    from engine.location.narrator_scene import resolve_and_apply_narrator_scene

    class _CastSM(_SM):
        def __init__(self):
            super().__init__()
            self.characters = {
                "mira_ashford": {"character_id": "mira_ashford", "name": "Mira Ashford"},
            }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Driveway",
        "_turn_user_input": "I turn toward Crossing Gate and park.",
        "state_manager": _CastSM(),
        "characters": [{"name": "Jordan Reed", "state": {}}],
        "user_character": "Jordan Reed",
    }
    raw = (
        "Mira is already inside.\n"
        "<scene_update>Crossing Gate</scene_update>\n"
        "<present>Mira Ashford</present>\n"
        "<present>a bouncer</present>"
    )
    diag = {}
    resolve_and_apply_narrator_scene(ctx, raw_response=raw, diagnostics=diag)
    assert ctx["scene"] == "Crossing Gate"
    names = [c["name"] for c in ctx["characters"]]
    assert "Mira Ashford" in names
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


def test_minor_exterior_stays_on_the_place_and_a_lane_does_not():
    """A curb or alley of Cinder Chapel is still Cinder Chapel. A lane is a waypoint."""
    ctx = {
        "scene": "Cinder Chapel",
        "state_manager": _SM(),
        "characters": [{"name": "Mira Ashford", "state": {}}],
        "user_character": "Mira Ashford",
        "session_locations": [],
    }
    ctx["state_manager"].locations = [
        {"id": "cinder-chapel", "name": "Cinder Chapel", "parent": ""},
    ]
    diag = {}
    with patch("engine.presence.boundary.apply_scene_side_effects", return_value={}):
        alley = apply_narrator_scene_update(ctx, label="Alley", diagnostics=diag)
        curb = apply_narrator_scene_update(
            ctx, label="curb outside Cinder Chapel", diagnostics={}
        )
    assert alley and not alley.get("skipped")
    assert ctx["scene"] == "Cinder Chapel"
    assert curb and ctx["scene"] == "Cinder Chapel"
    minted = [str(row.get("name") or "") for row in ctx.get("session_locations") or []]
    assert not any("alley" in name.lower() or "curb" in name.lower() for name in minted)
    lane_ctx = dict(ctx)
    lane_ctx["scene"] = "Cinder Chapel"
    lane_ctx["session_locations"] = []
    lane = apply_narrator_scene_update(lane_ctx, label="Lane", diagnostics={})
    assert lane and lane.get("skipped") is True
    assert lane.get("reason") == "waypoint_or_fixture"
    assert lane_ctx["scene"] == "Cinder Chapel"


def test_sidewalk_stays_put_and_a_shop_can_mint():
    sm = _SM()
    sm.locations = [
        {"id": "cinder-cup", "name": "Cinder Cup", "parent": ""},
        {"id": "cinder-chapel", "name": "Cinder Chapel", "parent": ""},
    ]
    ctx = {
        "scene": "Cinder Cup",
        "state_manager": sm,
        "characters": [],
        "session_locations": [{"name": "Cinder Cup"}],
    }
    with patch("engine.presence.boundary.apply_scene_side_effects", return_value={}):
        sidewalk = apply_narrator_scene_update(ctx, label="Crossing Road sidewalk", diagnostics={})
        assert ctx["scene"] == "Cinder Cup"
        assert sidewalk and not sidewalk.get("skipped")
        names = [str(row.get("name") or "") for row in ctx.get("session_locations") or []]
        assert not any("sidewalk" in name.lower() for name in names)
        shop = apply_narrator_scene_update(ctx, label="Copy shop on Crossing Road", diagnostics={})
    assert shop and not shop.get("skipped")
    assert ctx["scene"] == "Copy shop on Crossing Road"


def test_alley_behind_the_venue_stays_the_current_place():
    ctx = {
        "scene": "Variety Store",
        "state_manager": _SM(),
        "characters": [],
        "session_locations": [{"name": "Variety Store"}],
    }
    with patch("engine.presence.boundary.apply_scene_side_effects", return_value={}):
        alley = apply_narrator_scene_update(
            ctx, label="Alley behind the venue", diagnostics={}
        )
        pointer = apply_narrator_scene_update(ctx, label="the venue", diagnostics={})
    assert ctx["scene"] == "Variety Store"
    assert alley and not alley.get("skipped")
    assert pointer and not pointer.get("skipped")
    names = [str(row.get("name") or "") for row in ctx.get("session_locations") or []]
    assert names == ["Variety Store"]


def test_uncued_macro_jump_commits_when_acceptable():
    """Narrator may infer a place move without a travel-extract SITE MOVE cue."""
    class _LocSM(_SM):
        def __init__(self):
            super().__init__()
            self.locations = [
                {"id": "ember-market", "name": "Ember Market", "parent": ""},
                {"id": "crossing-gate", "name": "Crossing Gate", "parent": ""},
            ]

    ctx = {
        "scene": "Crossing Gate",
        "_narrator_site_move_cued": False,
        "state_manager": _LocSM(),
        "characters": [{"name": "Jordan Reed", "state": {}}],
        "user_character": "Jordan Reed",
        "session_locations": {},
    }
    diag = {}
    with patch("engine.presence.boundary.apply_scene_side_effects", return_value={}):
        out = apply_narrator_scene_update(
            ctx, label="Ember Market", diagnostics=diag
        )
    assert out and not out.get("skipped")
    assert ctx["scene"] == "Ember Market"


def test_character_dm_narrator_cannot_mint_a_new_site():
    class _LocSM(_SM):
        def __init__(self):
            super().__init__()
            self.locations = []

    ctx = {
        "scene": "A quiet corner of a tea house",
        "chat_mode": "character_dm",
        "sandbox_world_id": "dm_testdm01",
        "state_manager": _LocSM(),
        "characters": [{"name": "Jordan", "state": {}}],
        "user_character": "Jordan",
        "session_locations": {},
    }
    diag = {}
    out = apply_narrator_scene_update(ctx, label="Cafe Ember", diagnostics=diag)
    assert out and out.get("skipped") is True
    assert out.get("reason") == "character_dm_uncatalogued"
    assert ctx["scene"] == "A quiet corner of a tea house"


def test_compound_catalog_label_canonicalizes_when_cued():
    class _LocSM(_SM):
        def __init__(self):
            super().__init__()
            self.locations = [
                {"id": "ember-market", "name": "Ember Market", "parent": ""},
            ]

    ctx = {
        "scene": "Driveway",
        "_narrator_site_move_cued": True,
        "state_manager": _LocSM(),
        "characters": [{"name": "Jordan Reed", "state": {}}],
        "user_character": "Jordan Reed",
        "session_locations": {},
    }
    diag = {}
    out = apply_narrator_scene_update(
        ctx, label="Ember Market - back alley load-in", diagnostics=diag
    )
    assert out and not out.get("skipped")
    assert ctx["scene"] == "Ember Market"


def test_party_split_remain_despawns_leavers():
    class _CastSM(_SM):
        def __init__(self):
            super().__init__()
            self.characters = {
                "mira_ashford": {"character_id": "mira_ashford", "name": "Mira Ashford"},
                "toll_clerk": {"character_id": "toll_clerk", "name": "Toll Clerk"},
                "ren_carver": {"character_id": "ren_carver", "name": "Ren Carver"},
            }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Crossing Gate",
        "_narrator_site_move_cued": False,
        "state_manager": _CastSM(),
        "characters": [
            {"name": "Jordan Reed", "state": {}},
            {"name": "Ren Carver", "character_id": "ren_carver", "state": {}},
            {"name": "Toll Clerk", "character_id": "toll_clerk", "state": {}},
        ],
        "user_character": "Jordan Reed",
    }
    diag = {}
    # Party split: omit scene_update; present = who remains with the player.
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "Toll heads to Ember Market without you.\n"
            "<present>Ren Carver</present>\n"
        ),
        diagnostics=diag,
    )
    assert ctx["scene"] == "Crossing Gate"
    names = [c["name"] for c in ctx["characters"]]
    assert "Ren Carver" in names
    assert "Jordan Reed" in names
    assert "Toll Clerk" not in names
    assert "Toll Clerk" in (diag.get("narrator_present", {}).get("left") or [])


def test_same_site_scene_update_uses_remain_not_additive_join():
    """Same-site scene_update + present must not keep leavers via additive join."""
    from engine.location.narrator_scene import resolve_and_apply_narrator_scene

    class _CastSM:
        characters = {
            "guild_officer_kesh": {"character_id": "guild_officer_kesh", "name": "Guild Officer Kesh"},
            "ren_carver": {"character_id": "ren_carver", "name": "Ren Carver"},
        }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Ember Market",
        "_turn_user_input": (
            "*Kesh peels off down the block alone and is gone from this scene.* "
            '"Ren stays with me. Kesh is not here anymore."'
        ),
        "state_manager": _CastSM(),
        "characters": [
            {"name": "Jordan Reed", "state": {}},
            {"name": "Ren Carver", "character_id": "ren_carver", "state": {}},
            {"name": "Guild Officer Kesh", "character_id": "guild_officer_kesh", "state": {}},
        ],
        "user_character": "Jordan Reed",
    }
    diag = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "Ren stays put.\n"
            "<scene_update>Ember Market</scene_update>\n"
            "<present>Ren Carver</present>\n"
        ),
        diagnostics=diag,
    )
    assert ctx["scene"] == "Ember Market"
    names = [c["name"] for c in ctx["characters"]]
    assert "Ren Carver" in names
    assert "Guild Officer Kesh" not in names
    assert "Guild Officer Kesh" in (diag.get("narrator_present", {}).get("left") or [])


def test_player_leave_language_without_present_keeps_the_company():
    """A leave phrase without <present> does not drop anyone."""
    from engine.location.narrator_scene import resolve_and_apply_narrator_scene

    class _CastSM:
        characters = {
            "guild_officer_kesh": {"character_id": "guild_officer_kesh", "name": "Guild Officer Kesh"},
            "ren_carver": {"character_id": "ren_carver", "name": "Ren Carver"},
        }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Ember Market",
        "_narrator_site_move_cued": False,
        "_turn_user_input": (
            "*Kesh peels off down the block alone and is gone from this scene.* "
            '"Ren stays with me. Kesh is not here anymore."'
        ),
        "state_manager": _CastSM(),
        "characters": [
            {"name": "Jordan Reed", "state": {}},
            {"name": "Ren Carver", "character_id": "ren_carver", "state": {}},
            {"name": "Guild Officer Kesh", "character_id": "guild_officer_kesh", "state": {}},
        ],
        "user_character": "Jordan Reed",
    }
    diag = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response="Ren watches him go and stays by the door.\n",
        diagnostics=diag,
    )
    assert ctx["scene"] == "Ember Market"
    names = [c["name"] for c in ctx["characters"]]
    assert "Ren Carver" in names
    assert "Jordan Reed" in names
    assert "Guild Officer Kesh" in names
    assert "Guild Officer Kesh" not in (diag.get("narrator_present", {}).get("left") or [])


def test_placeholder_present_tags_do_not_empty_the_cast():
    """Prompt placeholder names are not a party-split list."""
    from engine.location.narrator_scene import resolve_and_apply_narrator_scene

    class _CastSM:
        characters = {
            "mira_ashford": {"character_id": "mira_ashford", "name": "Mira Ashford"},
            "ren_carver": {"character_id": "ren_carver", "name": "Ren Carver"},
        }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Ember Market",
        "_turn_user_input": "I ask Mira if Kesh ever comes down from the gate.",
        "state_manager": _CastSM(),
        "characters": [
            {"name": "Jordan Reed", "state": {}},
            {"name": "Mira Ashford", "character_id": "mira_ashford", "state": {}},
            {"name": "Ren Carver", "character_id": "ren_carver", "state": {}},
        ],
        "user_character": "Jordan Reed",
    }
    diag = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "We need to produce the next scene beat.\n"
            "<present>Roster Name</present>\n"
            "<present>Roster Name</present>\n"
        ),
        diagnostics=diag,
    )
    names = [c["name"] for c in ctx["characters"]]
    assert "Mira Ashford" in names
    assert "Ren Carver" in names
    assert "Jordan Reed" in names
    assert not (diag.get("narrator_present", {}).get("left") or [])


def test_same_site_present_of_one_person_drops_the_others():
    """An emitted same-site <present> list is who remains."""
    from engine.location.narrator_scene import resolve_and_apply_narrator_scene

    class _CastSM:
        characters = {
            "ren_carver": {"character_id": "ren_carver", "name": "Ren Carver"},
            "young_courier": {"character_id": "young_courier", "name": "Young Courier"},
        }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Cinder Chapel",
        "_turn_user_input": (
            "Earlier — Mira. Remind me what you said about him, "
            "without turning it into a comic book."
        ),
        "state_manager": _CastSM(),
        "characters": [
            {"name": "Jordan Reed", "state": {}},
            {"name": "Ren Carver", "character_id": "ren_carver", "state": {}},
            {"name": "Young Courier", "character_id": "young_courier", "state": {}},
        ],
        "user_character": "Jordan Reed",
    }
    diag = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "Young answers about Mira.\n"
            "<scene_update>Cinder Chapel</scene_update>\n"
            "<present>Jordan Reed</present>\n"
            "<present>Young Courier</present>\n"
        ),
        diagnostics=diag,
    )
    assert ctx["scene"] == "Cinder Chapel"
    names = [c["name"] for c in ctx["characters"]]
    assert "Ren Carver" not in names
    assert "Young Courier" in names
    assert "Ren Carver" in (diag.get("narrator_present", {}).get("left") or [])


def _band_at_lees(user_line: str) -> dict:
    class _CastSM(_SM):
        def __init__(self):
            super().__init__()
            self.characters = {
                "ren_carver": {"character_id": "ren_carver", "name": "Ren Carver"},
                "toll_clerk": {
                    "character_id": "toll_clerk",
                    "name": "Toll Clerk",
                },
            }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    return {
        "scene": "Cinder Chapel",
        "user_character": "Mira Ashford",
        "state_manager": _CastSM(),
        "characters": [
            {
                "name": "Mira Ashford",
                "character_id": "mira_ashford",
                "state": {},
                "location": {"current": "Cinder Chapel"},
            },
            {
                "name": "Ren Carver",
                "character_id": "ren_carver",
                "state": {},
                "location": {"current": "Cinder Chapel"},
            },
            {
                "name": "Toll Clerk",
                "character_id": "toll_clerk",
                "state": {},
                "location": {"current": "Cinder Chapel"},
            },
        ],
        "_turn_user_input": user_line,
    }


def _record_location_writes(monkeypatch):
    calls = []
    ids = {"Ren Carver": 1, "Toll Clerk": 2, "Mira Ashford": 3}
    monkeypatch.setattr("engine.memory_store.world_id_from_context", lambda ctx: 1)
    monkeypatch.setattr(
        "engine.memory_store.get_entity_id_by_name",
        lambda name, **kwargs: ids.get(str(name)),
    )
    monkeypatch.setattr("engine.memory_store.ensure_memory_event_id", lambda ctx: 3)

    def _set(eid, key, value, *args, **kwargs):
        calls.append((eid, key, value))

    monkeypatch.setattr("engine.memory_store.set_attribute", _set)
    return calls


def test_narrator_move_without_present_keeps_the_band(monkeypatch):
    calls = _record_location_writes(monkeypatch)
    ctx = _band_at_lees("I head out. Ren and Toll, I'll be back by nine.")
    diag = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "The door shuts. Mira is on the sidewalk.\n"
            "<scene_update>Ashfall Crossing</scene_update>\n"
        ),
        diagnostics=diag,
    )
    assert ctx["scene"] == "Ashfall Crossing"
    names = [c["name"] for c in ctx["characters"]]
    assert "Mira Ashford" in names
    assert "Ren Carver" in names
    assert "Toll Clerk" in names
    assert "_narrator_travel_company" not in ctx
    left = ((diag.get("scene_move") or {}).get("finalize") or {}).get(
        "cast_left_behind"
    ) or []
    assert "Ren Carver" not in left
    assert "Toll Clerk" not in left
    written = {(eid, key, value) for eid, key, value in calls}
    assert (1, "location.current", "Ashfall Crossing") in written
    assert (2, "location.current", "Ashfall Crossing") in written
    assert (1, "location.current", "Cinder Chapel") not in written
    assert (2, "location.current", "Cinder Chapel") not in written


def test_narrator_move_present_list_keeps_only_who_was_named(monkeypatch):
    calls = _record_location_writes(monkeypatch)
    ctx = _band_at_lees("Ren, come with me. Toll, hold the room.")
    diag = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "Ren follows Mira out. Toll stays with the kit.\n"
            "<scene_update>Ashfall Crossing</scene_update>\n"
            "<present>Ren Carver</present>\n"
        ),
        diagnostics=diag,
    )
    assert ctx["scene"] == "Ashfall Crossing"
    names = [c["name"] for c in ctx["characters"]]
    assert "Mira Ashford" in names
    assert "Ren Carver" in names
    assert "Toll Clerk" not in names
    ren = next(c for c in ctx["characters"] if c["name"] == "Ren Carver")
    assert (ren.get("location") or {}).get("current") == "Ashfall Crossing"
    assert "_narrator_travel_company" not in ctx
    left = ((diag.get("scene_move") or {}).get("finalize") or {}).get(
        "cast_left_behind"
    ) or []
    assert "Toll Clerk" in left
    assert "Ren Carver" not in left
    written = {(eid, key, value) for eid, key, value in calls}
    assert (1, "location.current", "Ashfall Crossing") in written
    assert (2, "location.current", "Cinder Chapel") in written
    assert (2, "location.current", "Ashfall Crossing") not in written


def test_narrator_move_present_list_can_bring_the_whole_band(monkeypatch):
    calls = _record_location_writes(monkeypatch)
    ctx = _band_at_lees("Let's all go.")
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "The three of them step out together.\n"
            "<scene_update>Ashfall Crossing</scene_update>\n"
            "<present>Ren Carver</present>\n"
            "<present>Toll Clerk</present>\n"
        ),
        diagnostics={},
    )
    assert ctx["scene"] == "Ashfall Crossing"
    by_name = {c["name"]: c for c in ctx["characters"]}
    assert "Mira Ashford" in by_name
    assert (by_name["Ren Carver"].get("location") or {}).get("current") == "Ashfall Crossing"
    assert (by_name["Toll Clerk"].get("location") or {}).get("current") == (
        "Ashfall Crossing"
    )
    assert "_narrator_travel_company" not in ctx
    written = {(eid, key, value) for eid, key, value in calls}
    assert (1, "location.current", "Ashfall Crossing") in written
    assert (2, "location.current", "Ashfall Crossing") in written
    assert (1, "location.current", "Cinder Chapel") not in written
    assert (2, "location.current", "Cinder Chapel") not in written


def _gate_market_context(user_line: str) -> dict:
    class _GateSM:
        def __init__(self):
            self.locations = [
                {"id": "crossing-gate", "name": "Crossing Gate", "parent": ""},
                {"id": "ember-market", "name": "Ember Market", "parent": ""},
            ]
            self.characters = {
                "ren_carver": {
                    "character_id": "ren_carver",
                    "name": "Ren Carver",
                    "state": {"stats": {"hp": 40, "max_hp": 40}},
                },
                "guild_officer_kesh": {
                    "character_id": "guild_officer_kesh",
                    "name": "Guild Officer Kesh",
                    "work_location": "Crossing Gate",
                    "state": {"stats": {"hp": 40, "max_hp": 40}},
                },
                "mira_ashford": {
                    "character_id": "mira_ashford",
                    "name": "Mira Ashford",
                    "work_location": "Ember Market",
                    "state": {"stats": {"hp": 40, "max_hp": 40}},
                },
            }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    return {
        "scene": "Crossing Gate",
        "user_character": "Jordan Reed",
        "systems": {"encounters": True},
        "state_manager": _GateSM(),
        "characters": [
            {"name": "Jordan Reed", "character_id": "jordan_reed", "state": {}},
            {
                "name": "Ren Carver",
                "character_id": "ren_carver",
                "state": {},
                "_presence_origin": "session",
            },
            {
                "name": "Guild Officer Kesh",
                "character_id": "guild_officer_kesh",
                "state": {},
                "_presence_origin": "occupancy",
            },
        ],
        "_turn_user_input": user_line,
    }


def _met(ctx) -> list:
    from engine.presence import may_be_met_here

    return [name for _key, name in may_be_met_here(ctx)]


def test_somebody_of_the_new_place_who_talks_is_there(monkeypatch):
    _record_location_writes(monkeypatch)
    for listed in ("", "<present>none</present>\n", "<present>Ren Carver</present>\n"):
        ctx = _gate_market_context("We have reached Ember Market.")
        reply = f"<scene_update>Ember Market</scene_update>\n{listed}<Mira Ashford>Mind the step.</Mira Ashford>\n"
        resolve_and_apply_narrator_scene(ctx, raw_response=reply, diagnostics={}, spoke=["Mira Ashford"])
        assert "Mira Ashford" in [c["name"] for c in ctx["characters"]] and not _met(ctx)


def test_a_local_who_is_off_stage_does_not_come_along_unasked(monkeypatch):
    _record_location_writes(monkeypatch)
    ctx = _gate_market_context("We have reached Ember Market.")
    ctx["characters"].pop()  # Kesh is somewhere at the gate
    ctx["_encounter_last_location"] = "crossinggate"
    resolve_and_apply_narrator_scene(
        ctx, raw_response="<scene_update>Ember Market</scene_update>\n<present>Guild Officer Kesh</present>\n", diagnostics={}
    )
    assert [c["name"] for c in ctx["characters"]] == ["Jordan Reed", "Ren Carver"]
    assert ctx["_encounter_last_location"] == "embermarket", "one roll per visit"


def test_present_list_drops_an_unasked_gate_local(monkeypatch):
    _record_location_writes(monkeypatch)
    ctx = _gate_market_context("We have reached Ember Market.")
    diag: dict = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "The awning sags.\n"
            "<Guild Officer Kesh>Stall permit.</>\n"
            "<Ren Carver>It's in the tin.</>\n"
            "<scene_update>Ember Market</scene_update>\n"
            "<present>Ren Carver</present>\n"
            "<present>Guild Officer Kesh</present>\n"
        ),
        diagnostics=diag,
    )
    assert ctx["scene"] == "Ember Market"
    names = [c["name"] for c in ctx["characters"]]
    assert "Jordan Reed" in names
    assert "Ren Carver" in names
    assert "Guild Officer Kesh" not in names
    assert "Mira Ashford" not in names and _met(ctx) == ["Mira Ashford"]
    assert "Guild Officer Kesh" in (diag.get("present_unasked_locals") or [])


def test_present_list_of_only_an_unasked_local_keeps_the_companion(monkeypatch):
    _record_location_writes(monkeypatch)
    ctx = _gate_market_context("We have reached Ember Market.")
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "<scene_update>Ember Market</scene_update>\n"
            "<present>Guild Officer Kesh</present>\n"
        ),
        diagnostics={},
    )
    names = [c["name"] for c in ctx["characters"]]
    assert ctx["scene"] == "Ember Market"
    assert "Ren Carver" in names
    assert "Guild Officer Kesh" not in names
    assert "Mira Ashford" not in names and _met(ctx) == ["Mira Ashford"]


def test_present_list_of_only_the_brought_local_leaves_the_companion(monkeypatch):
    _record_location_writes(monkeypatch)
    ctx = _gate_market_context("Kesh, come with us. We have reached Ember Market.")
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "<scene_update>Ember Market</scene_update>\n"
            "<present>Guild Officer Kesh</present>\n"
        ),
        diagnostics={},
    )
    names = [c["name"] for c in ctx["characters"]]
    assert ctx["scene"] == "Ember Market"
    assert "Ren Carver" not in names
    assert "Guild Officer Kesh" in names
    assert "Mira Ashford" not in names and _met(ctx) == ["Mira Ashford"]


def test_present_list_keeps_the_gate_local_when_the_player_brought_them(monkeypatch):
    _record_location_writes(monkeypatch)
    ctx = _gate_market_context("Kesh, come with us. We have reached Ember Market.")
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "<scene_update>Ember Market</scene_update>\n"
            "<present>Ren Carver</present>\n"
            "<present>Guild Officer Kesh</present>\n"
        ),
        diagnostics={},
    )
    assert ctx["scene"] == "Ember Market"
    names = [c["name"] for c in ctx["characters"]]
    assert "Ren Carver" in names
    assert "Guild Officer Kesh" in names
    assert "Mira Ashford" not in names and _met(ctx) == ["Mira Ashford"]
    kesh = next(c for c in ctx["characters"] if c["name"] == "Guild Officer Kesh")
    assert kesh.get("_presence_origin") == "session"


def test_arriving_puts_nobody_of_that_place_on_stage(monkeypatch):
    _record_location_writes(monkeypatch)

    ctx = _gate_market_context("We have reached Ember Market.")
    diag: dict = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "The awning sags. Ren sets the scale down.\n"
            "<scene_update>Ember Market</scene_update>\n"
        ),
        diagnostics=diag,
    )
    assert ctx["scene"] == "Ember Market"
    names = [c["name"] for c in ctx["characters"]]
    assert "Ren Carver" in names
    assert "Guild Officer Kesh" not in names
    assert "Mira Ashford" not in names and _met(ctx) == ["Mira Ashford"]
    encounter = ((diag.get("scene_move") or {}).get("finalize") or {}).get("encounter") or {}
    assert encounter.get("reason") == "may_be_met"
    assert "Mira Ashford" in (encounter.get("names") or [])


def test_an_explicit_company_list_is_everybody(monkeypatch):
    _record_location_writes(monkeypatch)

    ctx = _gate_market_context("We have reached Ember Market.")
    diag: dict = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "<scene_update>Ember Market</scene_update>\n"
            "<present>Ren Carver</present>\n"
            "Ren sets the scale under the awning.\n"
        ),
        diagnostics=diag,
    )
    names = [c["name"] for c in ctx["characters"]]
    assert ctx["scene"] == "Ember Market"
    assert "Ren Carver" in names
    assert "Guild Officer Kesh" not in names
    assert "Mira Ashford" not in names and _met(ctx) == ["Mira Ashford"]
    encounter = ((diag.get("scene_move") or {}).get("finalize") or {}).get("encounter") or {}
    assert encounter.get("reason") == "may_be_met"
    assert "Mira Ashford" in (encounter.get("names") or [])


def test_speech_after_the_place_tag_keeps_the_gate_local(monkeypatch):
    _record_location_writes(monkeypatch)
    ctx = _gate_market_context("Kesh, come with us. We have reached Ember Market.")
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "<scene_update>Ember Market</scene_update>\n"
            "Kesh stops at the first awning.\n"
            "<Guild Officer Kesh>Market's not my jurisdiction past the wicket.</>\n"
            "<Ren Carver>He's not buying.</>\n"
        ),
        diagnostics={},
    )
    names = [c["name"] for c in ctx["characters"]]
    assert ctx["scene"] == "Ember Market"
    assert "Ren Carver" in names
    assert "Guild Officer Kesh" in names
    assert "Mira Ashford" not in names and _met(ctx) == ["Mira Ashford"]
    kesh = next(c for c in ctx["characters"] if c["name"] == "Guild Officer Kesh")
    assert kesh.get("_presence_origin") == "session"


def test_speech_after_the_place_tag_does_not_keep_an_unasked_local(monkeypatch):
    _record_location_writes(monkeypatch)
    ctx = _gate_market_context("We have reached Ember Market.")
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "<scene_update>Ember Market</scene_update>\n"
            "Kesh stops at the first awning.\n"
            "<Guild Officer Kesh>Market's not my jurisdiction past the wicket.</>\n"
            "<Ren Carver>He's not buying.</>\n"
        ),
        diagnostics={},
    )
    names = [c["name"] for c in ctx["characters"]]
    assert ctx["scene"] == "Ember Market"
    assert "Ren Carver" in names
    assert "Guild Officer Kesh" not in names
    assert "Mira Ashford" not in names and _met(ctx) == ["Mira Ashford"]


def test_speech_before_the_place_tag_does_not_keep_the_gate_local(monkeypatch):
    _record_location_writes(monkeypatch)
    ctx = _gate_market_context("We have reached Ember Market.")
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "<Guild Officer Kesh>I'll stay at the wicket.</>\n"
            "<scene_update>Ember Market</scene_update>\n"
            "The awning sags.\n"
        ),
        diagnostics={},
    )
    names = [c["name"] for c in ctx["characters"]]
    assert "Ren Carver" in names
    assert "Guild Officer Kesh" not in names


def test_explicit_present_ignores_a_speech_tag_for_someone_left_off(monkeypatch):
    _record_location_writes(monkeypatch)
    ctx = _gate_market_context("We have reached Ember Market.")
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "<scene_update>Ember Market</scene_update>\n"
            "<present>Ren Carver</present>\n"
            "<Guild Officer Kesh>I came anyway.</>\n"
        ),
        diagnostics={},
    )
    names = [c["name"] for c in ctx["characters"]]
    assert "Ren Carver" in names
    assert "Guild Officer Kesh" not in names


def test_a_bring_from_the_previous_beat_survives_a_late_place_tag(monkeypatch):
    _record_location_writes(monkeypatch)
    from engine.narration_panels.tagged_prose import drop_unknown_speaker_spans
    from engine.presence.occupancy import PENDING_BROUGHT

    ctx = _gate_market_context("Kesh, come with us. We have reached Ember Market.")
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "Kesh follows as far as the lane.\n"
            "<Guild Officer Kesh>The market is that way.</>\n"
        ),
        diagnostics={},
    )
    assert ctx["scene"] == "Crossing Gate"
    assert "guild officer kesh" in (ctx.get(PENDING_BROUGHT) or [])
    assert "Guild Officer Kesh" in [c["name"] for c in ctx["characters"]]

    late = (
        "<scene_update>Ember Market</scene_update>\n"
        "Kesh turns the ledger board to the light.\n"
        "<Guild Officer Kesh>Stall fee, four chits a week.</>\n"
        "<Ren Carver>Two weeks short.</>\n"
    )
    ctx["_turn_user_input"] = (
        "Still at Ember Market. Kesh, if you're here, what does this stall owe?"
    )
    resolve_and_apply_narrator_scene(ctx, raw_response=late, diagnostics={})
    names = [c["name"] for c in ctx["characters"]]
    assert ctx["scene"] == "Ember Market"
    assert "Ren Carver" in names
    assert "Guild Officer Kesh" in names
    assert PENDING_BROUGHT not in ctx
    kesh = next(c for c in ctx["characters"] if c["name"] == "Guild Officer Kesh")
    assert kesh.get("_presence_origin") == "session"
    cleaned, warnings = drop_unknown_speaker_spans(late, ctx["characters"])
    assert "Stall fee, four chits a week." in cleaned
    assert warnings == []


def test_an_explicit_present_list_still_leaves_a_pending_bring_behind(monkeypatch):
    _record_location_writes(monkeypatch)
    from engine.presence.occupancy import PENDING_BROUGHT

    ctx = _gate_market_context("Kesh, come with us. We have reached Ember Market.")
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response="Kesh walks as far as the lane and stops.",
        diagnostics={},
    )
    assert "guild officer kesh" in (ctx.get(PENDING_BROUGHT) or [])
    ctx["_turn_user_input"] = "We have reached Ember Market."
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "<scene_update>Ember Market</scene_update>\n"
            "<present>Ren Carver</present>\n"
        ),
        diagnostics={},
    )
    names = [c["name"] for c in ctx["characters"]]
    assert ctx["scene"] == "Ember Market"
    assert "Ren Carver" in names
    assert "Guild Officer Kesh" not in names
    assert PENDING_BROUGHT not in ctx


def test_leave_behind_clears_a_pending_bring(monkeypatch):
    _record_location_writes(monkeypatch)
    from engine.presence.occupancy import PENDING_BROUGHT

    ctx = _gate_market_context("Kesh, come with us. We have reached Ember Market.")
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response="Kesh closes the ledger and waits.",
        diagnostics={},
    )
    ctx["_turn_user_input"] = "Kesh stays. We have reached Ember Market."
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "<scene_update>Ember Market</scene_update>\n"
            "<Guild Officer Kesh>I'll keep the wicket.</>\n"
            "<Ren Carver>Then it's the two of us.</>\n"
        ),
        diagnostics={},
    )
    names = [c["name"] for c in ctx["characters"]]
    assert ctx["scene"] == "Ember Market"
    assert "Ren Carver" in names
    assert "Guild Officer Kesh" not in names
    assert PENDING_BROUGHT not in ctx


def test_agree_with_does_not_hold_a_companion_for_the_next_site_change(monkeypatch):
    _record_location_writes(monkeypatch)
    from engine.presence.occupancy import PENDING_BROUGHT

    ctx = _gate_market_context("I agree with Kesh about the fee.")
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response="Kesh closes the ledger. The fee stands.",
        diagnostics={},
    )
    assert ctx["scene"] == "Crossing Gate"
    assert "Guild Officer Kesh" in [c["name"] for c in ctx["characters"]]
    assert "guild officer kesh" not in (ctx.get(PENDING_BROUGHT) or [])

    ctx["_turn_user_input"] = "We head to Ember Market."
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "<scene_update>Ember Market</scene_update>\n"
            "Kesh stops at the first awning.\n"
            "<Guild Officer Kesh>Market's not my jurisdiction past the wicket.</>\n"
            "<Ren Carver>He's not buying.</>\n"
        ),
        diagnostics={},
    )
    names = [c["name"] for c in ctx["characters"]]
    assert ctx["scene"] == "Ember Market"
    assert "Ren Carver" in names
    assert "Guild Officer Kesh" not in names
    assert "Mira Ashford" not in names and _met(ctx) == ["Mira Ashford"]
    assert PENDING_BROUGHT not in ctx


def test_stale_encounter_site_is_cleared_when_omitted_present_already_departed(monkeypatch):
    """The move stamps the new site; a later check must not re-drop travelers."""
    _record_location_writes(monkeypatch)
    from engine.location import location_index_from_context, site_key
    from engine.presence.occupancy import try_schedule_encounter

    ctx = _gate_market_context("Kesh, come with us. We have reached Ember Market.")
    ctx["_encounter_last_location"] = site_key(
        "Crossing Gate", location_index_from_context(ctx)
    )
    diag: dict = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "The awning sags. Ren sets the scale down.\n"
            "<scene_update>Ember Market</scene_update>\n"
        ),
        diagnostics=diag,
    )
    names = [c["name"] for c in ctx["characters"]]
    assert ctx["scene"] == "Ember Market"
    assert "Guild Officer Kesh" in names
    assert "Mira Ashford" not in names and _met(ctx) == ["Mira Ashford"]
    encounter = ((diag.get("scene_move") or {}).get("finalize") or {}).get("encounter") or {}
    assert encounter.get("reason") == "may_be_met"
    assert "Mira Ashford" in (encounter.get("names") or [])
    assert ctx.get("_encounter_last_location") == site_key(
        "Ember Market", location_index_from_context(ctx)
    )

    ctx["_turn_user_input"] = "The awning sags."
    ctx["combat_active"] = True
    blocked = try_schedule_encounter(ctx)
    assert blocked.get("reason") == "same_site"
    assert "Guild Officer Kesh" not in (blocked.get("departed") or [])
    assert "Guild Officer Kesh" in [c["name"] for c in ctx["characters"]]
    assert _met(ctx) == ["Mira Ashford"]


def test_company_list_keeps_named_travelers(monkeypatch):
    _record_location_writes(monkeypatch)
    from engine.location import location_index_from_context, site_key

    ctx = _gate_market_context("Kesh, come with us. We have reached Ember Market.")
    ctx["_encounter_last_location"] = site_key(
        "Crossing Gate", location_index_from_context(ctx)
    )
    diag: dict = {}
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "<scene_update>Ember Market</scene_update>\n"
            "<present>Ren Carver</present>\n"
            "<present>Guild Officer Kesh</present>\n"
        ),
        diagnostics=diag,
    )
    assert ctx["scene"] == "Ember Market"
    assert "Guild Officer Kesh" in [c["name"] for c in ctx["characters"]]
    assert _met(ctx) == ["Mira Ashford"]
    encounter = ((diag.get("scene_move") or {}).get("finalize") or {}).get("encounter") or {}
    assert encounter.get("reason") == "may_be_met"
    assert "Mira Ashford" in (encounter.get("names") or [])
    assert "Guild Officer Kesh" not in (encounter.get("departed") or [])


def test_hallway_does_not_fold_to_hall_and_a_real_hall_does():
    """Length order is not enough: Hall is a substring of hallway."""
    from engine.location.travel import authored_or_current_for_minor

    sm = _SM()
    sm.locations = [
        {"id": "hallway-market", "name": "Hallway Market", "parent": ""},
        {"id": "hall", "name": "Hall", "parent": ""},
    ]
    ctx = {
        "scene": "Apartment",
        "state_manager": sm,
        "characters": [{"name": "Jordan Reed", "state": {}}],
        "user_character": "Jordan Reed",
        "session_locations": [],
    }
    assert authored_or_current_for_minor("hallway", ctx) == ""
    assert authored_or_current_for_minor("Hallway Shop", ctx) == ""
    assert authored_or_current_for_minor("Hall", ctx) == "Hall"
    assert authored_or_current_for_minor("the Hall", ctx) == "Hall"
    assert authored_or_current_for_minor("outside the Hall", ctx) == "Hall"
    assert authored_or_current_for_minor("Hallway Market door", ctx) == "Hallway Market"

    from engine.location import commit_scene_move

    moved = commit_scene_move(ctx, "hallway", source="narrator")
    assert moved and ctx["scene"] == "Hallway"
    assert ctx["scene"] != "Hall"
    hall = commit_scene_move(ctx, "the Hall", source="narrator")
    assert hall and ctx["scene"] == "Hall"


def test_speech_tag_does_not_summon_someone_who_was_not_there(monkeypatch):
    _record_location_writes(monkeypatch)
    ctx = _gate_market_context("The awning is ahead.")
    resolve_and_apply_narrator_scene(
        ctx,
        raw_response=(
            "<scene_update>Ember Market</scene_update>\n"
            "<Toll Clerk>I'm at the stall.</>\n"
        ),
        diagnostics={},
    )
    names = [c["name"] for c in ctx["characters"]]
    assert "Mira Ashford" not in names and _met(ctx) == ["Mira Ashford"]
    assert "Toll Clerk" not in names
    assert "Ren Carver" in names
    assert "Guild Officer Kesh" not in names
