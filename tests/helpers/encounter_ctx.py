"""Occupancy / cafe encounter fixtures shared by presence tests."""

from __future__ import annotations

import copy

ROSTER = {
    "tollkeep_vane": {
        "character_id": "tollkeep_vane",
        "name": "Tollkeep Vane",
        "location": "The Gatehouse",
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    },
    "wanderer_sel": {
        "character_id": "wanderer_sel",
        "name": "Wanderer Sel",
        "location": "Ash Flats",
        "state": {"stats": {"hp": 30, "max_hp": 30}},
    },
}


class SM:
    locations = [{"id": "gatehouse", "name": "The Gatehouse", "parent": None}]

    def __init__(self):
        self.characters = copy.deepcopy(ROSTER)

    def get_character(self, ref):
        key = str(ref or "").strip().lower()
        for cid, data in self.characters.items():
            if key in (cid.lower(), str(data.get("name") or "").lower()):
                return data
        return None


def context(scene="gatehouse", **overrides):
    ctx = {
        "characters": [{"name": "Jordan Reed", "type": "persona", "state": {}}],
        "user_character": "Jordan Reed",
        "scene": scene,
        "turn_count": 12,
        "systems": {"encounters": True},
        "state_manager": SM(),
    }
    ctx.update(overrides)
    return ctx


CAFE = {
    "clerk": {
        "character_id": "clerk",
        "name": "Cafe Clerk",
        "location": "Ember Market",
        "state": {"stats": {"hp": 30, "max_hp": 30}},
    },
    "ren_carver": {
        "character_id": "ren_carver",
        "name": "Ren Carver",
        "location": "Apartment",
        "encounter_chance": 0.0,
        "state": {"stats": {"hp": 50, "max_hp": 50}},
    },
    "tollkeep_vane": {
        **copy.deepcopy(ROSTER["tollkeep_vane"]),
        "encounter_chance": 0.0,
    },
}


class CafeSM(SM):
    locations = [
        {"id": "ember-market", "name": "Ember Market", "parent": ""},
        {"id": "apartment", "name": "Apartment", "parent": ""},
        {"id": "living-room", "name": "Living Room", "parent": "Apartment"},
        {"id": "kitchen", "name": "Kitchen", "parent": "Apartment"},
        {"id": "gatehouse", "name": "The Gatehouse", "parent": ""},
    ]

    def __init__(self):
        self.characters = copy.deepcopy(CAFE)


def cafe_context(scene="Ember Market", **overrides):
    jordan = {"name": "Jordan Reed", "type": "persona", "state": {}}
    ren = copy.deepcopy(CAFE["ren_carver"])
    ctx = context(scene=scene, **overrides)
    ctx["state_manager"] = CafeSM()
    ctx["characters"] = [jordan, ren]
    return ctx


# Back-compat aliases for call sites that still use underscore names.
_ROSTER = ROSTER
_SM = SM
_context = context
_CAFE = CAFE
_CafeSM = CafeSM
_cafe_context = cafe_context
