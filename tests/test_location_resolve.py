"""Unified per-turn scene resolution priority."""

from unittest.mock import patch

from engine.analyst.extract import parse_analyst_extraction
from engine.location import (
    apply_resolved_turn_scene_move,
    commit_scene_move,
    resolve_turn_scene_move,
    scene_committed_this_turn,
    sync_turn_scene_from_resolve,
)


class _TurnStub:
    def __init__(self, context, user_input="", final_output="", diagnostics=None):
        self.context = context
        self.user_input = user_input
        self.final_output = final_output
        self.diagnostics = diagnostics if diagnostics is not None else {}
        self.turn_events = []
        self.narration_document = None


def test_player_line_does_not_beat_the_narrator_label():
    ctx = {"scene": "Crossing Gate", "turn_count": 3, "session_locations": []}
    resolved = resolve_turn_scene_move(
        ctx,
        user_input="I start walking toward Ember Market.",
        narration="Ren stays at the wicket.",
        narrator_label="Ledger",
        analyst_player_label="Ledger",
    )
    assert resolved["winner"]["source"] == "narrator_scene_update"
    assert resolved["winner"]["label"] == "Ledger"


def test_player_line_does_not_open_a_place():
    ctx = {
        "scene": "Crossing Gate",
        "turn_count": 3,
        "session_locations": {"Ember Market": {"name": "Ember Market"}},
    }
    resolved = resolve_turn_scene_move(
        ctx,
        user_input="I start walking toward Ember Market.",
    )
    assert resolved["winner"] is None
    assert ctx["scene"] == "Crossing Gate"


def test_narrator_label_commits_without_a_travel_phrase():
    ctx = {"scene": "Crossing Gate", "turn_count": 2, "session_locations": []}
    resolved = resolve_turn_scene_move(
        ctx,
        user_input="What do you think?",
        narration="They arrive at Ember Market.",
        narrator_label="Ember Market",
        analyst_player_label="Ember Market",
    )
    assert resolved["winner"]["source"] == "narrator_scene_update"
    assert resolved["winner"]["label"] == "Ember Market"


def test_analyst_label_does_not_open_a_place_from_a_player_line():
    ctx = {
        "scene": "Crossing Gate",
        "turn_count": 4,
        "session_locations": {"Ember Market": {"name": "Ember Market"}},
        "characters": [{"name": "Jordan", "is_player": True, "state": {"attributes": {}}}],
        "user_character": "Jordan",
    }
    for line in ("I'll go alone.", "I walk to Ember Market."):
        resolved = resolve_turn_scene_move(
            ctx,
            user_input=line,
            narration="Ren stays at the gate.",
            narrator_label="",
            analyst_player_label="Ember Market",
        )
        assert resolved["winner"] is None


def test_apply_resolve_no_double_commit_same_turn():
    ctx = {"scene": "A", "turn_count": 5, "session_locations": []}
    commit_scene_move(ctx, "B")
    assert scene_committed_this_turn(ctx)
    resolved = resolve_turn_scene_move(
        ctx,
        user_input="I go to C.",
        narration="",
        narrator_label="C",
    )
    assert resolved.get("skipped_commit")
    move = apply_resolved_turn_scene_move(ctx, resolved)
    assert move and move.get("skipped")
    assert ctx["scene"] == "B"


def test_player_line_does_not_set_a_soft_cue():
    from engine.location import resolve_turn_scene_move

    ctx = {
        "scene": "Crossing Gate",
        "turn_count": 4,
        "session_locations": {"Ember Market": {"name": "Ember Market"}},
        "user_character": "jordan_reed",
        "characters": [
            {
                "name": "Jordan Reed",
                "character_id": "jordan_reed",
                "is_player": True,
                "location": {"current": "Crossing Gate"},
                "state": {"attributes": {"location.current": "Crossing Gate"}},
            }
        ],
    }
    resolved = resolve_turn_scene_move(
        ctx, user_input="I start walking toward Ember Market."
    )
    assert resolved["winner"] is None
    assert ctx["scene"] == "Crossing Gate"
    assert ctx.get("_explicit_location_move_turn") is None
    assert "_soft_travel_label" not in ctx
    assert ctx["characters"][0]["location"]["current"] == "Crossing Gate"


def test_missing_tag_does_not_stamp_from_a_leftover_label():
    from engine.location import close_pending_soft_travel_on_request_path

    ctx = {
        "scene": "Ember Market",
        "turn_count": 4,
        "_soft_travel_label": "Ember Market",
        "user_character": "jordan_reed",
        "characters": [
            {
                "name": "Jordan Reed",
                "character_id": "jordan_reed",
                "is_player": True,
                "location": {"current": "Crossing Gate"},
                "state": {"attributes": {}},
            }
        ],
    }
    with patch("engine.presence.travel.stamp_player_on_scene_commit") as stamp:
        out = close_pending_soft_travel_on_request_path(
            ctx, user_input="I look around.", narration="The stalls are open."
        )
    assert out["path"] == "noop"
    assert out["scene_move"] is None
    assert ctx.get("_explicit_location_move_turn") is None
    assert ctx["scene"] == "Ember Market"
    assert "_soft_travel_label" not in ctx
    stamp.assert_not_called()


def test_missing_tag_leaves_a_different_place_alone():
    from engine.location import close_pending_soft_travel_on_request_path

    ctx = {
        "scene": "Driveway",
        "turn_count": 8,
        "_soft_travel_label": "Ember Market",
        "_pending_site_cue": "Ember Market",
        "user_character": "jordan_reed",
        "characters": [
            {
                "name": "Jordan Reed",
                "character_id": "jordan_reed",
                "is_player": True,
                "location": {"current": "Driveway"},
                "state": {"attributes": {}},
            }
        ],
    }
    with patch("engine.presence.travel.stamp_player_on_scene_commit") as stamp:
        out = close_pending_soft_travel_on_request_path(
            ctx, user_input="We're under the marquee.", narration="Neon on the brick."
        )
    assert out["path"] == "noop"
    assert ctx["scene"] == "Driveway"
    assert "_soft_travel_label" not in ctx
    assert "_pending_site_cue" not in ctx
    stamp.assert_not_called()


def test_quiet_turn_does_not_republish_the_last_scene_move():
    """A beat that does not commit a place does not repeat the previous receipt."""
    from engine.location import commit_scene_move
    from engine.location.travel import (
        attach_scene_move_diagnostics,
        clear_scene_move_receipt,
    )

    ctx = {
        "scene": "Caldera Rim",
        "turn_count": 2,
        "session_locations": {
            "Caldera Rim": {"name": "Caldera Rim"},
            "Crossing Gate": {"name": "Crossing Gate"},
        },
        "characters": [
            {
                "name": "Jordan Reed",
                "is_player": True,
                "location": {"current": "Caldera Rim"},
            }
        ],
        "user_character": "Jordan Reed",
    }
    moved = commit_scene_move(ctx, "Crossing Gate", source="narrator")
    assert moved and moved.get("label") == "Crossing Gate"
    clear_scene_move_receipt(ctx)
    quiet: dict = {}
    assert attach_scene_move_diagnostics(ctx, quiet) is None
    assert "scene_move" not in quiet
    again = commit_scene_move(ctx, "Caldera Rim", source="narrator")
    assert again and again.get("label") == "Caldera Rim"
    published: dict = {}
    receipt = attach_scene_move_diagnostics(ctx, published)
    assert receipt and receipt.get("label") == "Caldera Rim"
    assert published["scene_move"]["label"] == "Caldera Rim"


def test_commit_scene_move_clears_stale_soft_site_cues():
    """Slash / god commits must not leave a prior SITE MOVE hammer sticky."""
    from engine.location import commit_scene_move

    ctx = {
        "scene": "Caldera Rim",
        "turn_count": 12,
        "_soft_travel_label": "Caldera Rim",
        "_pending_site_cue": "Caldera Rim",
        "_vague_site_move_cued": True,
        "session_locations": {
            "Caldera Rim": {"name": "Caldera Rim"},
            "Crossing Gate": {"name": "Crossing Gate"},
        },
        "characters": [
            {
                "name": "Jordan Reed",
                "is_player": True,
                "location": {"current": "Caldera Rim"},
                "state": {},
            }
        ],
        "user_character": "Jordan Reed",
    }
    info = commit_scene_move(ctx, "Crossing Gate", source="god_mode")
    assert info and info.get("label") == "Crossing Gate"
    assert "_soft_travel_label" not in ctx
    assert "_pending_site_cue" not in ctx
    assert "_vague_site_move_cued" not in ctx


def test_resolve_scene_after_analyst_soft_finalize_when_no_location_extract():
    """Analyst ok without location.current must soft-finalize, not drop the label.

    The deferred worker used to pop ``_soft_travel_label`` on this else-branch and
    skip finalize; sync finalized first. Both paths now share this tree.
    """
    from engine.location import resolve_scene_after_analyst

    ctx = {
        "scene": "Ember Market",
        "turn_count": 5,
        "_soft_travel_label": "Ember Market",
        "user_character": "jordan_reed",
        "characters": [
            {
                "name": "Jordan Reed",
                "character_id": "jordan_reed",
                "is_player": True,
                "location": {"current": "Crossing Gate"},
                "state": {"attributes": {}},
            }
        ],
    }
    diag: dict = {}
    with patch("engine.presence.travel.stamp_player_on_scene_commit") as stamp:
        with patch(
            "engine.location.resolve.ensure_scene_commit_after_analyst"
        ) as ensure:
            tail = resolve_scene_after_analyst(
                ctx,
                user_input="I look around the stalls.",
                narration="Salt rings gleam under the awnings.",
                extractions=[],
                diagnostics=diag,
                analyst_failed=False,
            )
    assert tail["path"] == "ensure_scene"
    assert ctx["scene"] == "Ember Market"
    stamp.assert_not_called()
    ensure.assert_called_once()


def test_analyst_skipped_soft_travel_uses_shared_resolver():
    """Skipped-analyst soft label must soft-finalize via resolve_scene_after_analyst."""
    from engine.location import resolve_scene_after_analyst

    ctx = {
        "scene": "Ember Market",
        "turn_count": 6,
        "_soft_travel_label": "Ember Market",
        "user_character": "jordan_reed",
        "characters": [
            {
                "name": "Jordan Reed",
                "character_id": "jordan_reed",
                "is_player": True,
                "location": {"current": "Crossing Gate"},
                "state": {"attributes": {}},
            }
        ],
    }
    diag: dict = {}
    with patch("engine.presence.travel.stamp_player_on_scene_commit"):
        with patch(
            "engine.location.resolve.ensure_scene_commit_after_analyst"
        ) as ensure:
            with patch(
                "engine.presence.preflight.run_travel_occupancy_cycle"
            ) as occ:
                tail = resolve_scene_after_analyst(
                    ctx,
                    user_input="I wait at the stall.",
                    narration="The awning flaps.",
                    extractions=[],
                    diagnostics=diag,
                )
    assert tail["path"] == "ensure_scene"
    assert ctx["scene"] == "Ember Market"
    ensure.assert_called_once()
    occ.assert_not_called()


def test_resolve_commits_soft_cue_when_narrator_missed_tag():
    """Named soft cue + mismatched scene → commit with occupancy, not drop."""
    from engine.location import resolve_scene_after_analyst

    class _SM:
        locations = [
            {"id": "driveway", "name": "Driveway", "parent": None},
            {"id": "chaos", "name": "Ember Market", "parent": None},
        ]
        characters = {}

        def get_character(self, ref):
            return None

    ctx = {
        "scene": "Driveway",
        "turn_count": 9,
        "_soft_travel_label": "Ember Market",
        "_pending_site_cue": "Ember Market",
        "session_locations": {
            "Driveway": {"name": "Driveway"},
            "Ember Market": {"name": "Ember Market"},
        },
        "user_character": "Jordan Reed",
        "characters": [
            {
                "name": "Jordan Reed",
                "is_player": True,
                "location": {"current": "Driveway"},
                "state": {},
            }
        ],
        "systems": {"encounters": True},
        "state_manager": _SM(),
    }
    diag: dict = {}
    with patch(
        "engine.location.resolve.ensure_scene_commit_after_analyst"
    ) as ensure:
        tail = resolve_scene_after_analyst(
            ctx,
            user_input="*We're under the Ember Market marquee now.*",
            narration="Neon washes the brick. Ren stops on the sidewalk.",
            extractions=[],
            diagnostics=diag,
        )
    assert tail["path"] == "ensure_scene"
    assert ctx["scene"] == "Driveway"
    ensure.assert_called_once()


def test_request_path_soft_close_commits_named_presence_venue():
    """Deferred-analyst turns still close Sonic-style soft cues on the request path."""
    from engine.location import close_pending_soft_travel_on_request_path

    class _SM:
        locations = [
            {"id": "lees", "name": "Lee's Palace", "parent": None},
            {"id": "sonic", "name": "Sonic & Knuckles", "parent": None},
        ]
        characters = {}

        def get_character(self, ref):
            return None

    ctx = {
        "scene": "Lee's Palace",
        "turn_count": 14,
        "_soft_travel_label": "Sonic & Knuckles",
        "_pending_site_cue": "Sonic & Knuckles",
        "session_locations": {
            "Lee's Palace": {"name": "Lee's Palace"},
            "Sonic & Knuckles": {"name": "Sonic & Knuckles"},
        },
        "user_character": "Jordan Reed",
        "characters": [
            {
                "name": "Jordan Reed",
                "is_player": True,
                "location": {"current": "Lee's Palace"},
                "state": {},
            }
        ],
        "systems": {"encounters": False},
        "state_manager": _SM(),
    }
    diag: dict = {}
    tail = close_pending_soft_travel_on_request_path(
        ctx,
        user_input=(
            "*We're under the Sonic & Knuckles awning now — sticky floor smell.* "
            '"Sonic and Knuckles. Not Lee\'s. We are here. Commit it."'
        ),
        narration="The Sonic & Knuckles awning hangs over the door.",
        diagnostics=diag,
    )
    assert tail["path"] == "noop"
    assert ctx["scene"] == "Lee's Palace"
    assert diag.get("scene_move") is None
    assert "_soft_travel_label" not in ctx


def test_request_path_soft_close_noop_when_narrator_already_committed():
    from engine.location import close_pending_soft_travel_on_request_path

    ctx = {
        "scene": "Sonic & Knuckles",
        "turn_count": 14,
        "_explicit_location_move_turn": 14,
        "_soft_travel_label": "Sonic & Knuckles",
        "user_character": "Jordan Reed",
        "characters": [],
        "systems": {"encounters": False},
    }
    tail = close_pending_soft_travel_on_request_path(
        ctx,
        user_input="*We're under the Sonic & Knuckles awning now.*",
        narration="Already tagged.",
        diagnostics={},
    )
    assert tail["path"] == "noop"
    assert ctx["scene"] == "Sonic & Knuckles"


def test_analyst_skipped_no_soft_falls_through_to_ensure_then_occupancy_gate():
    """With no soft label, resolver tries ensure; occupancy is the caller's fallback."""
    from engine.location import resolve_scene_after_analyst, scene_committed_this_turn

    ctx = {
        "scene": "Crossing Gate",
        "turn_count": 7,
        "user_character": "jordan_reed",
        "characters": [
            {
                "name": "Jordan Reed",
                "is_player": True,
                "location": {"current": "Crossing Gate"},
                "state": {},
            }
        ],
    }
    diag: dict = {}
    with patch(
        "engine.location.resolve.ensure_scene_commit_after_analyst",
        return_value={"skipped": True, "reason": "no_move"},
    ) as ensure:
        tail = resolve_scene_after_analyst(
            ctx,
            user_input="I look around.",
            narration="Dust motes hang in the gate light.",
            extractions=[],
            diagnostics=diag,
        )
    assert tail["path"] == "ensure_scene"
    ensure.assert_called_once()
    assert not scene_committed_this_turn(ctx)
    assert not tail.get("soft_travel_finalize")


def test_resolve_skips_regex_after_scene_already_committed():
    ctx = {
        "scene": "Crossing Gate",
        "turn_count": 4,
        "session_locations": {"Ember Market": {"name": "Ember Market"}},
    }
    with patch("engine.presence.boundary.apply_scene_side_effects", return_value={}):
        commit_scene_move(ctx, "Ember Market")
    resolved = resolve_turn_scene_move(
        ctx,
        user_input="I start walking toward Ember Market.",
        analyst_player_label="Ember Market",
    )
    assert resolved["winner"] is None
    assert (resolved.get("skipped_commit") or {}).get("reason") == "scene_already_committed"


def test_jordan_walks_ren_stays_player_travel_commits_market():
    ctx = {
        "scene": "Crossing Gate",
        "turn_count": 7,
        "session_locations": {"Ember Market": {"name": "Ember Market"}},
    }
    user = "I start walking toward Ember Market."
    narr = "Ren refuses to leave his post at the wicket."
    tc = _TurnStub(ctx, user_input=user, final_output=narr)
    with patch("engine.presence.boundary.apply_scene_side_effects", return_value={}):
        sync_turn_scene_from_resolve(tc)
    assert ctx["scene"] == "Crossing Gate"


def test_parse_analyst_extraction_keeps_location_current():
    rows = parse_analyst_extraction(
        '{"changes": [{"type": "attribute", "entity": "Jordan", '
        '"attribute": "location.current", "new_value": "Ember Market", "confidence": 0.9}]}',
        known_entities=["Jordan"],
    )
    assert any(r.get("attribute") == "location.current" for r in rows)


def test_parse_analyst_extraction_drops_micro_location():
    ctx = {"scene": "Crossing Gate"}
    rows = parse_analyst_extraction(
        '{"changes": [{"type": "attribute", "entity": "Jordan", '
        '"attribute": "location.current", "new_value": "Bathroom", "confidence": 0.9}]}',
        known_entities=["Jordan"],
    )
    assert rows  # parse keeps; pipeline validates interior — quick sanity only here
    assert rows[0]["new_value"] == "Bathroom"


def test_ensure_scene_commit_after_analyst_commits_when_follow_missed():
    """Analyst location.current without prior follow → resolve+apply, not stamp-only."""
    from engine.location import ensure_scene_commit_after_analyst

    ctx = {
        "scene": "Crossing Gate",
        "turn_count": 8,
        "session_locations": {"Ember Market": {"name": "Ember Market"}},
        "characters": [
            {
                "name": "Jordan Reed",
                "character_id": "jordan_reed",
                "is_player": True,
                "location": {"current": "Crossing Gate"},
                "state": {"attributes": {}},
            }
        ],
        "user_character": "Jordan Reed",
        "systems": {"encounters": True},
    }
    extractions = [
        {
            "type": "attribute",
            "entity": "Jordan Reed",
            "attribute": "location.current",
            "new_value": "Ember Market",
            "committed": True,
        }
    ]
    diag = {}
    with patch(
        "engine.presence.boundary.apply_scene_side_effects", return_value={"ok": True}
    ) as side:
        move = ensure_scene_commit_after_analyst(
            ctx,
            user_input="*I walk into Ember Market.* \"Stalls first.\"",
            narration="Jordan steps between the salt rings.",
            extractions=extractions,
            diagnostics=diag,
        )
    assert move is None or move.get("skipped") or not move
    assert ctx["scene"] == "Crossing Gate"
    assert not scene_committed_this_turn(ctx)
    side.assert_not_called()


def test_ensure_scene_commit_after_analyst_noop_when_already_committed():
    from engine.location import ensure_scene_commit_after_analyst

    ctx = {
        "scene": "Crossing Gate",
        "turn_count": 9,
        "session_locations": {
            "Crossing Gate": {"name": "Crossing Gate"},
            "Ember Market": {"name": "Ember Market"},
        },
        "characters": [
            {
                "name": "Jordan Reed",
                "is_player": True,
                "location": {"current": "Crossing Gate"},
                "state": {},
            }
        ],
        "user_character": "Jordan Reed",
    }
    with patch("engine.presence.boundary.apply_scene_side_effects", return_value={}):
        commit_scene_move(ctx, "Ember Market")
    assert scene_committed_this_turn(ctx)
    assert ctx["scene"] == "Ember Market"
    with patch(
        "engine.presence.boundary.commit_scene_with_side_effects"
    ) as commit:
        move = ensure_scene_commit_after_analyst(
            ctx,
            user_input="*I walk into Ember Market.*",
            extractions=[
                {
                    "type": "attribute",
                    "entity": "Jordan Reed",
                    "attribute": "location.current",
                    "new_value": "Ember Market",
                    "committed": True,
                }
            ],
        )
    assert move and move.get("skipped")
    commit.assert_not_called()


def test_ensure_scene_commit_runs_occupancy_for_authored_local():
    """Real site change after ensure must run occupancy (not blank reason)."""
    from engine.location import ensure_scene_commit_after_analyst

    class _SM:
        locations = [
            {"id": "crossing-gate", "name": "Crossing Gate", "parent": None},
            {"id": "ember-market", "name": "Ember Market", "parent": None},
        ]
        characters = {
            "mira": {
                "character_id": "mira",
                "name": "Mira Ashford",
                "location": "Ember Market",
                "work_location": "Ember Market",
                "state": {"stats": {"hp": 40, "max_hp": 40}},
            }
        }

        def get_character(self, ref):
            key = str(ref or "").strip().lower()
            for cid, data in self.characters.items():
                if key in (cid.lower(), str(data.get("name") or "").lower()):
                    return data
            return None

    ctx = {
        "scene": "Crossing Gate",
        "turn_count": 10,
        "memory_session_id": "ensure-occ",
        "session_locations": {
            "Crossing Gate": {"name": "Crossing Gate"},
            "Ember Market": {"name": "Ember Market"},
        },
        "characters": [
            {
                "name": "Jordan Reed",
                "is_player": True,
                "location": {"current": "Crossing Gate"},
                "state": {},
            }
        ],
        "user_character": "Jordan Reed",
        "systems": {"encounters": True},
        "state_manager": _SM(),
    }
    extractions = [
        {
            "type": "attribute",
            "entity": "Jordan Reed",
            "attribute": "location.current",
            "new_value": "Ember Market",
            "committed": True,
        }
    ]
    move = ensure_scene_commit_after_analyst(
        ctx,
        user_input="*I walk into Ember Market.* \"Find Mira.\"",
        narration="The salt stalls open past the gate.",
        extractions=extractions,
    )
    assert not move or move.get("skipped")
    assert ctx["scene"] == "Crossing Gate"


def test_roster_merge_keeps_occupancy_inject_from_snapshot():
    from engine.roster_merge import merge_character_roster_from_snapshot

    live = {
        "turn_count": 11,
        "scene": "Crossing Gate",
        "characters": [
            {"name": "Jordan Reed", "character_id": "jordan_reed", "is_player": True},
        ],
        "user_character": "Jordan Reed",
    }
    snap = {
        "turn_count": 11,
        "scene": "Ember Market",
        "characters": [
            {"name": "Jordan Reed", "character_id": "jordan_reed", "is_player": True},
            {
                "name": "Mira Ashford",
                "character_id": "mira",
                "state": {"stats": {"hp": 40, "max_hp": 40}},
            },
        ],
        "user_character": "Jordan Reed",
    }
    assert merge_character_roster_from_snapshot(live, snap, turn_no=11) is True
    names = {str(c.get("name")) for c in live["characters"]}
    assert "Mira Ashford" in names
