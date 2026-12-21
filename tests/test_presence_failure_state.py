"""A failed occupancy, cast, or receipt write must not leave a half-updated scene."""

from __future__ import annotations


class _SM:
    def __init__(self):
        self.world_name = "occ_world"
        self.characters = {
            "clerk": {"name": "Cafe Clerk", "location": "Ember Market"},
        }

    def get_character(self, key):
        return self.characters.get(key)


def _ctx():
    return {
        "scene": "Hall",
        "user_character": "Jordan Reed",
        "turn_count": 2,
        "memory_session_id": "occ-fail",
        "systems": {"encounters": True},
        "characters": [
            {"name": "Jordan Reed", "type": "persona"},
            {
                "name": "Cafe Clerk",
                "character_id": "clerk",
                "_presence_origin": "occupancy",
                "location": {"current": "Ember Market"},
            },
        ],
        "state_manager": _SM(),
    }


def _patch_memory(monkeypatch, *, fail=False):
    writes = []

    def _set(*args, **kwargs):
        if fail:
            raise RuntimeError("disk")
        writes.append(args)
        return None

    monkeypatch.setattr("engine.memory_store.set_attribute", _set)
    monkeypatch.setattr(
        "engine.memory_store.get_entity_id_by_name",
        lambda name, world_id=None: 7 if name == "Cafe Clerk" else None,
    )
    monkeypatch.setattr("engine.memory_store.world_id_from_context", lambda context: "occ_world")
    monkeypatch.setattr("engine.memory_store.ensure_memory_event_id", lambda context: 3)
    return writes


def test_failed_location_record_keeps_the_occupancy_local(monkeypatch):
    from engine.presence.occupancy import drop_old_site_occupants

    _patch_memory(monkeypatch, fail=True)
    ctx = _ctx()
    names = drop_old_site_occupants(ctx, "Ember Market")
    assert names == []
    assert "Cafe Clerk" in [c["name"] for c in ctx["characters"]]
    assert ctx["characters"][1]["location"]["current"] == "Ember Market"


def test_recorded_location_still_drops_the_occupancy_local(monkeypatch):
    from engine.presence.occupancy import drop_old_site_occupants

    writes = _patch_memory(monkeypatch, fail=False)
    ctx = _ctx()
    names = drop_old_site_occupants(ctx, "Ember Market")
    assert names == ["Cafe Clerk"]
    assert "Cafe Clerk" not in [c["name"] for c in ctx["characters"]]
    assert writes and writes[0][1] == "location.current"
    assert writes[0][2] == "Ember Market"


def test_failed_companion_stamp_keeps_the_previous_location(monkeypatch):
    from engine.presence.occupancy import _stamp_companion_location

    _patch_memory(monkeypatch, fail=True)
    row = {"name": "Cafe Clerk", "location": {"current": "Ember Market"}}
    _stamp_companion_location(_ctx(), row, "Hall", promote_session=True)
    assert row["location"]["current"] == "Ember Market"
    assert "_presence_origin" not in row


def test_named_cast_failure_restores_the_roster_and_surfaces(monkeypatch):
    from engine.presence.commit import after_scene_commit, flush_pending_named_cast_attach

    def _boom(context, text="", **kwargs):
        context.setdefault("characters", []).append({"name": "Ghost"})
        context["_turn_allowed_spawns"] = ["ghost"]
        raise RuntimeError("attach broke")

    monkeypatch.setattr("engine.presence.narrator_cast.attach_roster_named_in_turn", _boom)
    pending = {
        "characters": [{"name": "Jordan"}],
        "scene": "Hall",
        "_pending_named_cast_on_place": True,
        "systems": {"encounters": False},
    }
    try:
        flush_pending_named_cast_attach(pending)
    except RuntimeError as ex:
        assert "attach broke" in str(ex)
    else:
        raise AssertionError("cast attach failure must surface")
    assert [c["name"] for c in pending["characters"]] == ["Jordan"]
    assert "_turn_allowed_spawns" not in pending
    assert pending.get("_pending_named_cast_on_place") is True

    live = {
        "characters": [{"name": "Jordan"}],
        "scene": "",
        "systems": {"encounters": False},
    }
    try:
        after_scene_commit(live, previous="", source="slash")
    except RuntimeError as ex:
        assert "attach broke" in str(ex)
    else:
        raise AssertionError("scene commit must surface a failed cast attach")
    assert [c["name"] for c in live["characters"]] == ["Jordan"]


def test_receipt_clear_runs_when_the_helper_fails(monkeypatch):
    from engine.pipeline.turn import begin_turn_receipt_hygiene

    def _boom(_context):
        raise RuntimeError("helper")

    monkeypatch.setattr("engine.location.travel.clear_scene_move_receipt", _boom)
    ctx = {
        "_scene_move": {"label": "Hall"},
        "_turn_witnesses": ["Ren"],
        "_turn_vitals_committed": {"guild officer kesh": ["hp"]},
    }
    begin_turn_receipt_hygiene(ctx)
    assert "_scene_move" not in ctx
    assert "_turn_witnesses" not in ctx
    assert "_turn_vitals_committed" not in ctx


def test_witness_pin_failure_still_drops_the_receipt():
    from engine.pipeline.turn import begin_turn_receipt_hygiene

    class _Bad(dict):
        def pop(self, key, *args):
            if key == "_turn_witnesses":
                raise RuntimeError("pin")
            return dict.pop(self, key, *args)

    ctx = _Bad(_scene_move={"label": "Hall"}, _turn_witnesses=["Ren"])
    begin_turn_receipt_hygiene(ctx)
    assert "_scene_move" not in ctx
