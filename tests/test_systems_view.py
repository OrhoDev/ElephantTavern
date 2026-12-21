"""Live systems HUD must not carry authored secret bodies."""

from __future__ import annotations

from engine.systems_view import project_play_systems, snapshot_social_stage


SECRET_BODY = "SYSTEMS_VIEW_MUST_NOT_LEAK_REN_STASH"


def _ctx():
    return {
        "play_profile": "adaptive",
        "scene": "The garage",
        "combat_active": False,
        "_dpr_mode": "social",
        "user_character": "jordan_reed",
        "systems": {
            "social_stage": True,
            "analyst": True,
            "encounters": True,
            "memory": True,
        },
        "_social_stage": {
            "enabled": True,
            "quiet": False,
            "facts": ["They promised Thursday; due around turn 12."],
            "legal": ["none", "remind", "offer_promise"],
            "illegal": ["dating", "friend", "enemy", "invent a new promise"],
            "not_true": ["dating", "enemy"],
        },
        "state_manager": type(
            "SM",
            (),
            {
                "secrets": [
                    {
                        "id": "kitchen-stash",
                        "body": SECRET_BODY,
                        "audiences": ["Ren Carver"],
                    }
                ]
            },
        )(),
        "characters": [
            {"name": "Jordan Reed", "char_key": "jordan_reed"},
            {"name": "Ren Carver", "char_key": "ren_carver"},
        ],
        "_secret_discoveries": {},
    }


def test_systems_projection_is_id_only():
    snap = project_play_systems(
        _ctx(),
        {
            "social_take": {"raw": "dating", "kept": "none", "applied": None},
            "analyst_skip": {"skipped": True, "reason": "social_take_speech"},
            "memory_retrieval": {"hit_count": 2, "hits": []},
            "encounter": {"applied": False, "reason": "chance_miss"},
        },
    )
    blob = str(snap)
    assert SECRET_BODY not in blob
    assert snap["social"]["take"]["vetoed"] is True
    assert snap["social"]["take"]["kept"] == "none"
    assert snap["analyst"]["skipped"] is True
    rows = snap["secrets"]
    assert rows[0]["id"] == "kitchen-stash"
    assert rows[0]["guarded"] is True
    assert "Ren Carver" in rows[0]["holders"]
    assert rows[0]["player_knows"] is False
    assert "body" not in rows[0]


def test_snapshot_social_stage_strips_blank():
    out = snapshot_social_stage({
        "enabled": True,
        "quiet": False,
        "facts": [" Thursday. ", ""],
        "legal": ["none", "remind"],
        "illegal": ["dating"],
        "not_true": ["enemy"],
    })
    assert out["facts"] == ["Thursday."]
    assert out["legal"] == ["none", "remind"]
