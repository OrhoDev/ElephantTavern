"""Public v2 intent contract plus the temporary legacy migration parser."""

from engine.intent_plan import parse_intent_output_v2


ACTORS = [
    {"actor_id": "ren_carver", "name": "Ren Carver"},
    {"actor_id": "guild_officer_kesh", "name": "Guild Officer Kesh"},
]


def test_parse_v2_actions_array():
    raw = """{"environment":"A crate tips.","actions":[
      {"actor_id":"ren_carver","action":"dives for cover","beat":"panic","target_id":"crate"},
      {"actor_id":"guild_officer_kesh","action":"raises baton","beat":"duty","target_id":"jordan_reed"}
    ]}"""
    plan, kind, issues = parse_intent_output_v2(raw, actors=ACTORS)
    assert kind == "contract"
    assert not issues
    assert plan["environment_event"] == "A crate tips."
    assert plan["actions"][0]["actor_name"] == "Ren Carver"
    assert plan["actions"][0]["action"] == "dives for cover"
    assert plan["actions"][1]["target"] == "jordan_reed"


def test_parse_legacy_name_keys():
    raw = {
        "environment_event": "ash shifts",
        "Ren Carver": {"action": "flanks", "beat": "cover", "target": "Kesh"},
    }
    plan, kind, issues = parse_intent_output_v2(raw, actors=ACTORS)
    assert kind == "legacy"
    assert not issues
    assert plan["Ren Carver"]["action"] == "flanks"


def test_parse_drops_defeated_or_unknown_who():
    raw = {
        "environment": "",
        "actions": [
            {"actor_id": "mira_ashford", "action": "stands up", "beat": "fine", "target_id": "self"},
            {"actor_id": "ren_carver", "action": "stays down", "beat": "fear", "target_id": "crate"},
        ],
    }
    plan, kind, issues = parse_intent_output_v2(raw, actors=[ACTORS[0]])
    assert kind == "contract"
    assert issues == ["unknown_actor"]
    assert [row["actor_name"] for row in plan["actions"]] == ["Ren Carver"]
    assert plan["actions"][0]["action"] == "stays down"


def test_parse_rejects_duplicate_actor_actions():
    raw = {
        "environment": "",
        "actions": [
            {"actor_id": "ren_carver", "action": "ducks", "beat": "wary", "target_id": None},
            {"actor_id": "ren_carver", "action": "charges", "beat": "rash", "target_id": "jordan_reed"},
        ],
    }
    plan, kind, issues = parse_intent_output_v2(raw, actors=ACTORS)
    assert kind == "contract"
    assert issues == ["duplicate_actor"]
    assert plan["actions"][0]["action"] == "ducks"
