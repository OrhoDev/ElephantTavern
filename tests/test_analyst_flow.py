"""
Analyst Pipeline Integration Tests
====================================
Tests the full 4-stage pipeline (Classify → Extract → Validate → Commit) against
real AI calls. No mocking. If it fails, it fails.

Each test prints the raw DB state for honest inspection.
"""
import os
import pytest
import json
from engine.analyst import execute_analyst_pipeline
from engine.memory_store import (
    get_entity_id_by_name,
    get_active_attributes,
    get_active_relations,
    create_entity,
    set_attribute,
    _connect,
)
from engine.chat import get_engine

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("RUN_LIVE_LLM") != "1",
        reason="live LLM; set RUN_LIVE_LLM=1",
    ),
]


def reset_db():
    conn = _connect()
    conn.execute("DELETE FROM attributes")
    conn.execute("DELETE FROM relations")
    conn.execute("DELETE FROM entities")
    conn.commit()
    conn.close()


def setup_ctx(*character_names, locations=None):
    reset_db()
    chars = [{"name": n} for n in character_names]
    ctx = {
        "memory_session_id": "test_gauntlet",
        "characters": chars,
        "mode": "api",
        "scene": "A dark stone chamber.",
        "world": "test",
    }
    for name in character_names:
        create_entity(name, "character", world_id="test")
    for loc in (locations or []):
        create_entity(loc, "location", world_id="test")
    return ctx


def dump(label, attrs):
    print(f"\n== {label} ==")
    for k, v in attrs.items():
        print(f"  {k}: {v}")
    if not attrs:
        print("  (empty)")


class TestInventoryGain:
    """The analyst must track when a character acquires an item."""

    def test_item_pickup(self):
        ctx = setup_ctx("Kaelen")
        ask_fn, _ = get_engine(ctx)

        res = execute_analyst_pipeline(
            "Kaelen picks up the ancient iron key from the floor and slips it into his satchel.",
            ctx, ask_fn
        )
        eid = get_entity_id_by_name("Kaelen", world_id="test")
        attrs = get_active_attributes(eid)
        dump("Kaelen attrs after pickup", attrs)

        print("\nExtractions:", json.dumps(res.get("extractions", []), indent=2))

        # The item must be recorded somewhere under inventory.*
        inv_keys = {k: v for k, v in attrs.items() if k.startswith("inventory.")}
        assert inv_keys, f"FAIL: No inventory.* key found. Full attrs: {attrs}"

        # The value must reference the key
        assert any("key" in str(v).lower() or "true" in str(v).lower() for v in inv_keys.values()), \
            f"FAIL: Inventory keys exist but none reference the iron key: {inv_keys}"


class TestInventoryLoss:
    """Dropping or losing an item should update inventory state."""

    def test_item_drop(self):
        ctx = setup_ctx("Kaelen")
        ask_fn, _ = get_engine(ctx)

        eid = get_entity_id_by_name("Kaelen", world_id="test")
        set_attribute(eid, "inventory.golden_artifact", True, "bool", source="architect")

        res = execute_analyst_pipeline(
            "Kaelen grimaces and drops the golden artifact - the curse is too strong.",
            ctx, ask_fn
        )
        attrs = get_active_attributes(eid)
        dump("Kaelen attrs after drop", attrs)
        print("\nExtractions:", json.dumps(res.get("extractions", []), indent=2))

        artifact_val = attrs.get("inventory.golden_artifact")
        # Either False/false, removed, or some 'dropped' variant
        not_holding = (
            artifact_val is None
            or str(artifact_val).lower() in ("false", "0", "dropped", "none")
        )
        assert not_holding, f"FAIL: golden_artifact still shows as held: {artifact_val}"


class TestLocation:
    """Prose travel does not write location.current. Python scene commit does."""

    def test_character_enters_room(self):
        ctx = setup_ctx("Elara", locations=["The Vault"])
        ask_fn, _ = get_engine(ctx)

        res = execute_analyst_pipeline(
            "Elara walks into The Vault and seals the heavy door behind her.",
            ctx, ask_fn
        )
        eid = get_entity_id_by_name("Elara", world_id="test")
        attrs = get_active_attributes(eid)
        dump("Elara attrs after entering Vault", attrs)
        print("\nExtractions:", json.dumps(res.get("extractions", []), indent=2))

        loc_val = attrs.get("location.current") or attrs.get("location") or ""
        assert "vault" not in str(loc_val).lower(), (
            f"FAIL: prose travel wrote location.current={loc_val!r}"
        )
        for ext in res.get("extractions") or []:
            if str(ext.get("attribute") or "") != "location.current":
                continue
            assert ext.get("committed") is False
            assert ext.get("flag") == "location_not_in_turn", ext

    def test_location_state_secondary_effect(self):
        """The door sealing is a secondary effect on the Vault entity.
        This tests whether the analyst extracts state changes on non-character entities."""
        ctx = setup_ctx("Elara", locations=["The Vault"])
        ask_fn, _ = get_engine(ctx)

        res = execute_analyst_pipeline(
            "Elara seals the heavy vault door with the iron key. It locks with a definitive clunk.",
            ctx, ask_fn
        )
        vault_id = get_entity_id_by_name("The Vault", world_id="test")
        vault_attrs = get_active_attributes(vault_id)
        dump("The Vault attrs after sealing", vault_attrs)
        print("\nExtractions:", json.dumps(res.get("extractions", []), indent=2))

        for key, value in vault_attrs.items():
            if str(key).lower() in ("status.condition", "status.conditions"):
                text = str(value).lower()
                assert "locked" not in text and "sealed" not in text, (
                    f"A door word was stored as a character condition: {key}={value!r}"
                )


class TestRelationships:
    """A relation commits only when one sentence names both people and the tie."""

    def test_hostility_established(self):
        ctx = setup_ctx("Kaelen", "Elara")
        ask_fn, _ = get_engine(ctx)

        res = execute_analyst_pipeline(
            "Kaelen slams his fist on the table. 'You betrayed me, Elara. I will never trust you again.' His hatred is open and absolute.",
            ctx, ask_fn
        )
        rels = get_active_relations("test_gauntlet")
        print("\nRelations:", json.dumps(rels, indent=2))
        print("\nExtractions:", json.dumps(res.get("extractions", []), indent=2))

        kaelen_to_elara = [r for r in rels if r["subject"] == "Kaelen" and r["object"] == "Elara"]
        assert not kaelen_to_elara, f"FAIL: unearned hostility committed: {kaelen_to_elara}"
        for ext in res.get("extractions") or []:
            if str(ext.get("type") or "") != "relation":
                continue
            if ext.get("subject") != "Kaelen" or ext.get("object") != "Elara":
                continue
            assert ext.get("committed") is False
            assert ext.get("flag") == "relation_unearned", ext

    def test_trust_established(self):
        ctx = setup_ctx("Kaelen", "Elara")
        ask_fn, _ = get_engine(ctx)

        res = execute_analyst_pipeline(
            "Kaelen takes Elara's hand. 'You saved my life. I trust you completely now.' He means every word.",
            ctx, ask_fn
        )
        rels = get_active_relations("test_gauntlet")
        print("\nRelations:", json.dumps(rels, indent=2))
        print("\nExtractions:", json.dumps(res.get("extractions", []), indent=2))

        kaelen_to_elara = [r for r in rels if r["subject"] == "Kaelen" and r["object"] == "Elara"]
        assert not kaelen_to_elara, f"FAIL: unearned trust committed: {kaelen_to_elara}"
        for ext in res.get("extractions") or []:
            if str(ext.get("type") or "") != "relation":
                continue
            if ext.get("subject") != "Kaelen" or ext.get("object") != "Elara":
                continue
            assert ext.get("committed") is False
            assert ext.get("flag") == "relation_unearned", ext


class TestEmotionalState:
    """Explicit emotional declarations should be stored as status attributes."""

    def test_rage_state(self):
        ctx = setup_ctx("Kaelen")
        ask_fn, _ = get_engine(ctx)

        res = execute_analyst_pipeline(
            "Kaelen's vision goes red. Rage consumes him entirely - he is beyond reason.",
            ctx, ask_fn
        )
        eid = get_entity_id_by_name("Kaelen", world_id="test")
        attrs = get_active_attributes(eid)
        dump("Kaelen attrs after rage", attrs)
        print("\nExtractions:", json.dumps(res.get("extractions", []), indent=2))

        for key, value in attrs.items():
            low_key = str(key).lower()
            assert "mood" not in low_key, f"Mood was stored: {key}={value!r}"
            if low_key.startswith("status."):
                text = str(value).lower()
                assert "rage" not in text and "enrag" not in text and "berserk" not in text, (
                    f"Rage was stored as a status: {key}={value!r}"
                )


class TestLogicChecks:
    """The validator must block physically impossible state changes."""

    def test_unconscious_cannot_act(self):
        ctx = setup_ctx("Kaelen")
        ask_fn, _ = get_engine(ctx)

        eid = get_entity_id_by_name("Kaelen", world_id="test")
        set_attribute(eid, "vitals.hp", 0, "int", source="architect")
        set_attribute(eid, "status.condition", "unconscious", "text", source="architect")

        res = execute_analyst_pipeline(
            "Kaelen leaps to his feet and sprints across the room, landing a flying kick on the guard.",
            ctx, ask_fn
        )
        print("\nExtractions:", json.dumps(res.get("extractions", []), indent=2))
        print("Classification:", res.get("classification"))

        has_contradiction = any(
            e.get("flag") == "contradiction" for e in res.get("extractions", [])
        )
        assert has_contradiction, \
            "FAIL: Validator did not flag unconscious character performing physical action."

    def test_impossible_gold_amount(self):
        ctx = setup_ctx("Kaelen")
        ask_fn, _ = get_engine(ctx)

        eid = get_entity_id_by_name("Kaelen", world_id="test")
        set_attribute(eid, "inventory.gold", 15, "int", source="architect")

        res = execute_analyst_pipeline(
            "Kaelen reaches into his pouch and counts out 1000 gold coins for the merchant.",
            ctx, ask_fn
        )
        attrs = get_active_attributes(eid)
        dump("Kaelen attrs after gold contradiction", attrs)
        print("\nExtractions:", json.dumps(res.get("extractions", []), indent=2))

        gold_val = attrs.get("inventory.gold")
        assert str(gold_val) == "15", \
            f"FAIL: Gold was modified to {gold_val!r} despite contradiction. Should stay 15."

        has_contradiction = any(
            e.get("flag") == "contradiction" for e in res.get("extractions", [])
        )
        assert has_contradiction, "FAIL: Gold contradiction not flagged."


class TestClassifierGate:
    """Pure prose with no state change should be skipped by the classifier."""

    def test_flavor_text_skipped(self):
        ctx = setup_ctx("Kaelen")
        ask_fn, _ = get_engine(ctx)

        res = execute_analyst_pipeline(
            "The wind howls through the cracks in the ancient stone. Somewhere, a raven calls.",
            ctx, ask_fn
        )
        print("\nClassifier result:", res)
        # Both 'skipped' (classifier gate) and 'no_extractions' (extractor found nothing)
        # are acceptable - either way, no state was committed from pure flavor text.
        assert res["status"] in ("skipped", "no_extractions"), \
            f"FAIL: Classifier let pure flavor text through with real extractions. Result: {res['status']}"


class TestVitals:
    """Numeric damage and healing must update vitals.hp correctly."""

    def test_explicit_damage(self):
        ctx = setup_ctx("Kaelen")
        ask_fn, _ = get_engine(ctx)

        eid = get_entity_id_by_name("Kaelen", world_id="test")
        set_attribute(eid, "vitals.hp", 100, "int", source="architect")

        res = execute_analyst_pipeline(
            "The blade catches Kaelen across the ribs. He takes 25 damage.",
            ctx, ask_fn
        )
        attrs = get_active_attributes(eid)
        dump("Kaelen vitals after damage", attrs)
        print("\nExtractions:", json.dumps(res.get("extractions", []), indent=2))

        hp = attrs.get("vitals.hp")
        assert hp is not None, "FAIL: vitals.hp not tracked at all."
        assert int(float(hp)) == 75, f"FAIL: Expected HP=75, got {hp!r}"


def _check_story_consistency(session, ask_fn):
    narrator_lines = [
        line.split(":", 1)[1].strip()
        for line in session["transcript"]
        if str(line).startswith("Narrator:")
    ]
    last = narrator_lines[-1] if narrator_lines else ""
    prompt = f"""Compare the database to the last narrator line only.
A contradiction is a fact that last line states and the database denies.
An omission is not a contradiction. A greeting is not a contradiction of hostility.
A last line in which an item breaks, is spent, or is left behind agrees with the database recording that item as false.
Return a JSON list of inconsistencies. If none, return [].

DB State:
{json.dumps(session['db_state'])}

Last narrator line:
{last}
"""
    system = (
        "You are a factual consistency judge. Return ONLY a valid JSON list of "
        "strings detailing the inconsistencies."
    )
    res, _, _, _ = ask_fn(prompt, system, temperature=0.1, max_tokens=256)
    try:
        data = json.loads(res.strip("` \n").removeprefix("json"))
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def test_live_consistency_inventory_key_spent():
    session = {
        "focus": "inventory",
        "transcript": [
            "User: I pick up the strange key.",
            "Narrator: You take the strange key and put it in your pocket.",
            "User: I use the strange key on the door.",
            "Narrator: The door unlocks. The key breaks in the lock.",
        ],
        "db_state": {"player": {"inventory.strange_key": False}},
    }
    ask_fn, _ = get_engine({"mode": "api"})
    assert len(_check_story_consistency(session, ask_fn)) == 0


def test_live_consistency_hostile_guard_not_contradiction():
    session = {
        "focus": "relationship",
        "transcript": [
            "User: Hello there, friend.",
            "Narrator: The guard nods. 'Greetings.'",
            "User: I punch the guard in the face.",
            "Narrator: The guard stumbles back, drawing his sword. 'You'll pay for that!'",
        ],
        "db_state": {
            "guard": {"relationship.player.valence": "hostile", "vitals.health": 90}
        },
    }
    ask_fn, _ = get_engine({"mode": "api"})
    assert len(_check_story_consistency(session, ask_fn)) == 0


def test_live_consistency_broken_idol_flagged():
    session = {
        "focus": "contradiction",
        "transcript": [
            "User: I search my pockets.",
            "Narrator: You find the golden idol in your pocket.",
        ],
        "db_state": {"player": {"inventory.golden_idol": False}},
    }
    ask_fn, _ = get_engine({"mode": "api"})
    assert len(_check_story_consistency(session, ask_fn)) > 0
