"""Off-screen beats: relation and place authorize a witnessed sentence."""

from engine.memory.events import log_event
from engine.memory.schema import _connect, ensure_schema
from engine.world_events.blocks import (
    CONDITION_BLOCKS,
    accept_consequence,
    card_relation_rows,
    compose_beat,
    cooldown_blocks,
    find_event_seeds,
    fallback_sentence,
    select_firing_atoms,
    split_consequences,
)
from engine.world_events.places import reachable_place_names, roll_offscreen_places
from engine.world_events.recall import (
    add_event_witness,
    select_witnessed,
    witnessed_event_lines,
    witnessed_section,
)
from engine.world_events.run import offscreen_due, run_offscreen_events


def _people():
    return [
        {"name": "Mira", "stats": {"hp": 30, "max_hp": 100, "energy": 80, "max_energy": 100}},
        {"name": "Kesh", "stats": {"hp": 90, "max_hp": 100, "energy": 10, "max_energy": 100}},
        {"name": "Sera", "stats": {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100}},
        {"name": "Rowan", "stats": {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100}},
    ]


def _hostile():
    return [{
        "subject": "Mira",
        "object": "Kesh",
        "predicate": "hates",
        "strength": 0.8,
        "valence": "negative",
    }]


def _places():
    return {
        "Mira": "Ember Market",
        "Kesh": "Ember Market",
        "Sera": "Ember Market",
        "Rowan": "Salt Pier",
    }


def _seeds(**overrides):
    payload = dict(
        people=_people(),
        relations=_hostile(),
        places=_places(),
        scene_names=["Rowan"],
        player_names=["Rowan"],
        player_place="Salt Pier",
    )
    payload.update(overrides)
    return find_event_seeds(**payload)


def test_catalog_has_no_lore_block():
    assert "relation_hostile" in CONDITION_BLOCKS
    assert "same_place" in CONDITION_BLOCKS
    assert "stat_injured" in CONDITION_BLOCKS
    assert "has_condition" in CONDITION_BLOCKS
    assert not any("lore" in block for block in CONDITION_BLOCKS)


def test_hostile_pair_at_one_place_is_a_seed():
    seeds = _seeds()
    seed = seeds[0]
    assert seed["people"] == ["Mira", "Kesh"]
    assert seed["place"] == "Ember Market"
    assert "relation_hostile" in seed["blocks"]
    assert "same_place" in seed["blocks"]
    assert "stat_injured" in seed["blocks"]
    assert "stat_exhausted" in seed["blocks"]
    assert "Sera" in seed["witnesses"]
    assert "Rowan" not in seed["witnesses"]
    sentence = fallback_sentence(seed)
    assert sentence == (
        "They hate each other. Mira was already hurt. Kesh was worn out. "
        "Mira and Kesh argued at Ember Market. Kesh had the worse of the argument."
    )
    assert "Sera" not in sentence


def test_different_places_do_not_authorize():
    places = _places()
    places["Kesh"] = "Crossing Gate"
    seeds = _seeds(places=places)
    assert not any(set(seed["people"]) == {"Mira", "Kesh"} for seed in seeds)


def test_both_on_stage_are_left_to_the_narrator():
    assert _seeds(scene_names=["Mira", "Kesh", "Rowan"]) == []


def test_the_player_is_not_a_participant():
    relations = [{
        "subject": "Rowan",
        "object": "Kesh",
        "predicate": "hates",
        "strength": 0.9,
        "valence": "negative",
    }]
    seeds = _seeds(relations=relations)
    assert all("Rowan" not in seed["people"] for seed in seeds)


def test_a_weak_label_does_not_authorize():
    relations = [{
        "subject": "Mira",
        "object": "Kesh",
        "predicate": "friend",
        "strength": 0.2,
        "valence": "neutral",
    }]
    seeds = _seeds(relations=relations)
    assert seeds
    assert all("relation_close" not in seed["blocks"] for seed in seeds)


def test_close_pair_gets_a_meeting_sentence():
    relations = [{
        "subject": "Mira",
        "object": "Kesh",
        "predicate": "friends",
        "strength": 0.7,
        "valence": "positive",
    }]
    seeds = _seeds(relations=relations)
    assert seeds[0]["people"] == ["Mira", "Kesh"]
    assert "relation_close" in seeds[0]["blocks"]
    assert fallback_sentence(seeds[0]) == (
        "They are friends. Mira was already hurt. Kesh was worn out. "
        "Mira and Kesh met at Ember Market. They parted on good terms."
    )


def test_a_stat_pair_is_its_own_beat():
    seeds = _seeds(relations=[])
    assert seeds[0]["people"] == ["Mira", "Kesh"]
    assert "relation_hostile" not in seeds[0]["blocks"]
    assert "stat_injured" in seeds[0]["blocks"]
    assert seeds[0]["result"] == "Mira and Kesh were at Ember Market."
    assert "fought" not in fallback_sentence(seeds[0])


def _healthy():
    return [
        {"name": "Mira", "stats": {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100}},
        {"name": "Kesh", "stats": {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100}},
        {"name": "Sera", "stats": {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100}},
        {"name": "Rowan", "stats": {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100}},
    ]


def _apart():
    return {
        "Mira": "Ember Market",
        "Kesh": "Crossing Gate",
        "Sera": "Caldera Rim",
        "Rowan": "Salt Pier",
    }


def test_a_live_status_is_its_own_beat():
    people = _healthy()
    people[0]["status_effects"] = {"bleeding": 3, "poisoned": 2, "stunned": 1, "ash-lung": -1}
    people[1]["conditions"] = ["Ash Mark"]
    seeds = _seeds(people=people, relations=[])
    seed = seeds[0]
    assert seed["people"] == ["Mira", "Kesh"]
    assert "has_condition" in seed["blocks"]
    assert "relation_hostile" not in seed["blocks"]
    text = fallback_sentence(seed)
    assert "Mira was Stunned." in text
    assert "Mira was Bleeding." in text
    assert "Mira was Poisoned." in text
    assert "Mira had Ash Lung." in text
    assert "Kesh had Ash Mark." in text
    assert "Mira and Kesh were at Ember Market." in text
    assert text.endswith("Mira was still down.")


def test_an_expired_status_does_not_authorize():
    people = _healthy()
    people[0]["status_effects"] = {"bleeding": 0}
    assert _seeds(people=people, relations=[]) == []


def _together():
    places = _apart()
    places["Kesh"] = "Ember Market"
    return places


def test_relation_kinds_each_have_their_own_line():
    cases = [
        ("loves", "positive", "They are lovers.", "were together at", "They parted unwillingly."),
        ("friends", "positive", "They are friends.", "met at", "They parted on good terms."),
        ("married", "positive", "They are married.", "were together at", "They parted for now."),
        ("engaged", "positive", "They are engaged.", "were together at", "They parted for now."),
        ("allies", "positive", "They are allies.", "met at", "They kept to the same side."),
        ("trusts", "positive", "They trust each other.", "met at", "That trust held."),
        ("fond", "positive", "They are fond of each other.", "met at", "They parted warmly."),
        ("family", "positive", "They are family.", "met at", "They parted as family."),
        ("rivals", "negative", "They are rivals.", "competed at", "Neither of them yielded."),
        ("enemies", "negative", "They are enemies.", "fought at", "Neither of them yielded."),
        ("ex", "negative", "They used to be together.", "met at", "It was not easy."),
        ("mentor", "positive", "Mira teaches Kesh.", "met at", "The lesson held."),
        ("fears", "negative", "Mira fears Kesh.", "crossed paths at", "Mira kept their distance."),
        ("owes", "neutral", "Mira owes Kesh.", "met at", "The debt stood."),
        ("crush", "positive", "Mira has a crush on Kesh.", "met at", "Nothing was settled."),
    ]
    for predicate, valence, reason, result, people_line in cases:
        seeds = _seeds(
            people=_healthy(),
            places=_together(),
            relations=[{
                "subject": "Mira",
                "object": "Kesh",
                "predicate": predicate,
                "strength": 0.8,
                "valence": valence,
            }],
        )
        text = fallback_sentence(seeds[0])
        assert text.startswith(reason), predicate
        assert result in text, predicate
        assert text.endswith(people_line), predicate
        assert "fought" not in text or predicate in {"enemies"}


def test_a_student_is_taught_by_the_other():
    seeds = _seeds(
        people=_healthy(),
        places=_together(),
        relations=[{
            "subject": "Mira",
            "object": "Kesh",
            "predicate": "student",
            "strength": 0.8,
            "valence": "positive",
        }],
    )
    assert fallback_sentence(seeds[0]).startswith("Kesh teaches Mira.")


def test_extra_conditions_face_a_rising_roll():
    people = _people()
    people[0]["status_effects"] = {"bleeding": 2}
    seed = _seeds(people=people)[0]
    assert [atom["reason"] for atom in seed["atoms"]][:4] == [
        "They hate each other.",
        "Mira was Bleeding.",
        "Mira was already hurt.",
        "Kesh was worn out.",
    ]

    class _Rolls:
        def __init__(self, values):
            self.values = list(values)

        def random(self):
            return self.values.pop(0)

    kept = select_firing_atoms(seed, _Rolls([0.90, 0.60, 0.20]))
    assert kept["reasons"] == [
        "They hate each other.",
        "Mira was Bleeding.",
        "Mira was already hurt.",
    ]
    assert kept["result"] == "Mira and Kesh argued at Ember Market."
    assert fallback_sentence(kept).endswith("Kesh had the worse of the argument.")

    lead_only = select_firing_atoms(seed, _Rolls([0.0, 0.0, 0.0]))
    assert lead_only["reasons"] == ["They hate each other."]


def test_a_phrase_relation_still_counts():
    relations = [{
        "subject": "Mira",
        "object": "Kesh",
        "predicate": "hostile_toward",
        "strength": 0.8,
        "valence": "negative",
    }]
    people = _healthy()
    places = _apart()
    places["Kesh"] = "Ember Market"
    seeds = _seeds(people=people, relations=relations, places=places)
    assert seeds[0]["people"] == ["Mira", "Kesh"]
    assert "relation_hostile" in seeds[0]["blocks"]


def test_unknown_person_is_rejected():
    relations = [{
        "subject": "Mira",
        "object": "Nobody",
        "predicate": "hates",
        "strength": 0.9,
        "valence": "negative",
    }]
    seeds = _seeds(relations=relations)
    assert all("Nobody" not in seed["people"] for seed in seeds)
    places = _places()
    places["Rowan"] = "Ember Market"
    assert _seeds(places=places, player_place="Ember Market") == []


def test_one_person_already_on_stage_is_not_in_the_beat():
    seeds = _seeds(scene_names=["Mira", "Rowan"])
    assert all("Mira" not in seed["people"] for seed in seeds)


def test_consequence_names_a_change_and_not_a_bystander():
    seed = _seeds()[0]
    roster = ["Mira", "Kesh", "Sera", "Rowan"]
    assert accept_consequence("Kesh came off worse.", seed, roster)
    assert not accept_consequence("Sera kept the ledger.", seed, roster)
    assert not accept_consequence("They hate each other.", seed, roster)


def test_a_place_line_keeps_their_consequence():
    seed = _seeds()[0]
    roster = ["Mira", "Kesh", "Sera", "Rowan"]
    place, people = split_consequences(
        "The market closed early that day.",
        seed,
        roster,
    )
    assert place == "The market closed early that day."
    assert people == "Kesh had the worse of the argument."
    assert compose_beat(seed, place, people).endswith(
        "The market closed early that day. Kesh had the worse of the argument."
    )


def test_strangers_cannot_retrieve_the_beat():
    rows = [{
        "content": "Mira and Kesh fought at Ember Market.",
        "witnesses": ["Kesh", "Mira"],
    }]
    assert select_witnessed(rows, ["Mira"]) == [
        "Mira and Kesh fought at Ember Market. Mira can speak of it."
    ]
    assert select_witnessed(rows, ["Rowan"]) == []


def test_cooldown_holds_the_same_pair():
    signature = "kesh|mira@ember market"
    recent = [{"signature": signature, "turn_number": 10}]
    assert cooldown_blocks(signature, recent, 12)
    assert not cooldown_blocks(signature, recent, 18)


class _State:
    def __init__(self, characters):
        self.characters = characters


def _context():
    return {
        "memory_session_id": "4",
        "memory_event_id": 4,
        "user_character_label": "Rowan",
        "user_character": "rowan",
        "characters": [{"name": "Rowan"}],
        "scene": "Salt Pier",
        "history": [{"role": "player", "content": "I wait."}],
        "turn_count": 12,
        "state_manager": _State({
            "mira": {"name": "Mira", "state": {"stats": {"hp": 30, "max_hp": 100}}},
            "kesh": {"name": "Kesh", "state": {"stats": {"hp": 90, "max_hp": 100}}},
            "sera": {"name": "Sera", "state": {"stats": {"hp": 100, "max_hp": 100}}},
            "rowan": {"name": "Rowan", "state": {"stats": {"hp": 100, "max_hp": 100}}},
        }),
    }


def test_run_stores_the_sentence_and_leaves_the_transcript_alone():
    context = _context()
    history = context["history"]
    stored = {}

    def _log(session_id, turn_number, event_type, content, extractions=None, witnesses=None, **_kwargs):
        stored.update(
            session_id=session_id,
            turn_number=turn_number,
            event_type=event_type,
            content=content,
            extractions=extractions,
            witnesses=witnesses,
        )
        return 11

    result = run_offscreen_events(
        context,
        user_input="I wait by the pier.",
        ask=lambda _seed: "Mira and Kesh fought at Ember Market while Sera watched.",
        relations=_hostile(),
        places=_places(),
        recent=[],
        log=_log,
        stamp=False,
    )
    assert result["fired"] is True
    assert stored["event_type"] == "world_event"
    assert stored["content"] == (
        "They hate each other. Mira was already hurt. "
        "Mira and Kesh argued at Ember Market. Kesh had the worse of the argument."
    )
    assert "Sera" not in stored["content"]
    assert stored["witnesses"][0:2] == ["Mira", "Kesh"]
    assert "Sera" in stored["witnesses"]
    assert "Rowan" not in stored["witnesses"]
    assert stored["extractions"]["blocks"]
    assert "lore" not in stored["extractions"]["blocks"]
    assert context["history"] is history
    assert context["history"] == [{"role": "player", "content": "I wait."}]


def test_a_thin_model_line_falls_back_to_the_script():
    context = _context()
    result = run_offscreen_events(
        context,
        ask=lambda _seed: "Kesh came off worse.",
        relations=_hostile(),
        places=_places(),
        recent=[],
        log=lambda *_args, **_kwargs: 12,
        stamp=False,
    )
    assert result["content"].startswith("They hate each other.")
    assert "argued at Ember Market" in result["content"]


def test_a_model_event_is_kept_when_it_uses_the_facts():
    context = _context()
    prose = "Mira and Kesh bickered over a stall fee at Ember Market, and Kesh walked off first."
    result = run_offscreen_events(
        context,
        ask=lambda _seed: prose,
        relations=_hostile(),
        places=_places(),
        recent=[],
        log=lambda *_args, **_kwargs: 12,
        stamp=False,
    )
    assert result["content"] == prose
    assert "They hate each other." not in result["content"]


def test_a_failed_roll_does_not_call_the_model():
    def _ask(_seed):
        raise AssertionError("model called")

    result = run_offscreen_events(
        _context(),
        user_input="I wait.",
        ask=_ask,
        relations=[],
        places=_apart(),
        stamp=False,
        index={},
    )
    assert result["fired"] is False
    assert result["reason"] == "no_seed"


def test_talk_combat_and_commands_do_not_run():
    def _boom(_seed):
        raise AssertionError("the model should not be asked")

    context = _context()
    context["chat_mode"] = "character_dm"
    assert run_offscreen_events(context, ask=_boom, relations=_hostile(), places=_places(), stamp=False)["reason"] == "character_dm"
    context = _context()
    context["combat_active"] = True
    assert run_offscreen_events(context, ask=_boom, relations=_hostile(), places=_places(), stamp=False)["reason"] == "combat"
    assert run_offscreen_events(
        _context(),
        user_input="/pass",
        ask=_boom,
        relations=_hostile(),
        places=_places(),
        stamp=False,
    )["reason"] == "command"


def test_cooldown_skips_the_model():
    def _boom(_seed):
        raise AssertionError("cooldown should win before the model")

    context = _context()
    result = run_offscreen_events(
        context,
        ask=_boom,
        relations=_hostile(),
        places=_places(),
        recent=[
            {"signature": "kesh|mira@ember market", "turn_number": 12},
            {"signature": "mira|sera@ember market", "turn_number": 12},
            {"signature": "kesh|sera@ember market", "turn_number": 12},
        ],
        stamp=False,
    )
    assert result == {"fired": False, "reason": "cooldown"}


def test_a_check_waits_out_the_player_interval():
    context = _context()
    context["turn_count"] = 4

    def _keep(*_args, **_kwargs):
        return 1

    early = run_offscreen_events(
        context,
        ask=lambda _seed: "Kesh came off worse.",
        relations=_hostile(),
        places=_places(),
        recent=[],
        log=_keep,
        stamp=False,
    )
    assert early["reason"] == "interval"
    assert early["every_turns"] == 12
    assert "_offscreen_checked_turn" not in context
    context["turn_count"] = 12
    due = run_offscreen_events(
        context,
        ask=lambda _seed: "Kesh came off worse.",
        relations=_hostile(),
        places=_places(),
        recent=[],
        log=_keep,
        stamp=False,
    )
    assert due["fired"] is True
    assert context["_offscreen_checked_turn"] == 12
    again = run_offscreen_events(
        context,
        ask=lambda _seed: "Kesh came off worse.",
        relations=_hostile(),
        places=_places(),
        recent=[],
        log=_keep,
        stamp=False,
    )
    assert again["reason"] == "interval"


def test_the_player_can_choose_a_shorter_gap():
    context = _context()
    context["turn_count"] = 5
    context["session_prefs"] = {"offscreen_every_turns": 5}
    assert offscreen_due(5, 5, None) is True
    assert offscreen_due(4, 5, None) is False
    result = run_offscreen_events(
        context,
        ask=lambda _seed: "Kesh came off worse.",
        relations=_hostile(),
        places=_places(),
        recent=[],
        log=lambda *_args, **_kwargs: 1,
        stamp=False,
    )
    assert result["fired"] is True


def test_turning_beats_off_skips_the_roll_and_the_model():
    context = _context()
    context["session_prefs"] = {"offscreen_enabled": False}

    def _boom(*_args, **_kwargs):
        raise AssertionError("off means no roll and no model")

    result = run_offscreen_events(
        context,
        ask=_boom,
        relations=_hostile(),
        places=_places(),
        stamp=_boom,
    )
    assert result == {"fired": False, "reason": "off"}
    assert "_offscreen_checked_turn" not in context


def test_the_beat_calls_the_world_event_model(monkeypatch):
    called = {}

    def fake_ask(task, prompt, system="", **kwargs):
        called["task"] = task
        called["kwargs"] = kwargs
        return (
            "Mira and Kesh lingered by a stall at Ember Market, and Mira kept looking over.",
            1,
            1,
            "ok",
        )

    monkeypatch.setattr("engine.llm_router.ask_sync", fake_ask)
    from engine.world_events.run import propose_event_prose

    text = propose_event_prose(
        {
            "people": ["Mira", "Kesh"],
            "place": "Ember Market",
            "reasons": ["Mira has a crush on Kesh."],
            "result": "Mira and Kesh met at Ember Market.",
        },
        ["Mira", "Kesh", "Sera"],
    )
    assert called["task"] == "world_event"
    assert "temperature" not in called["kwargs"]
    assert text.startswith("Mira and Kesh lingered")


def test_the_offscreen_model_is_cheap_and_hot(monkeypatch):
    from engine.model_config import DEFAULT_ROUTING, build_free_tier_routing, build_local_routing

    primary = DEFAULT_ROUTING["world_event"].primary()
    assert primary.temperature == 1.1
    assert primary.max_tokens == 160
    assert primary.model == "llama3.2:3b"
    assert build_local_routing()["world_event"].primary().temperature == 1.1
    monkeypatch.setattr("engine.keys.get_key", lambda *a, **k: None)
    monkeypatch.setattr(
        "engine.local_backends.probe_ollama",
        lambda **k: {"ok": False, "models": []},
    )
    assert build_free_tier_routing()["world_event"].primary().temperature == 1.1


def test_the_off_switch_round_trips():
    from api.routers.session_prefs import (
        SessionPlayPrefsBody,
        _apply_play_prefs_patch,
        _default_session_prefs,
        _play_prefs_from_context,
    )

    ctx = {"session_prefs": _default_session_prefs(), "chrono": {}}
    assert _play_prefs_from_context(ctx)["offscreen_enabled"] is True
    _apply_play_prefs_patch(ctx, SessionPlayPrefsBody(offscreen_enabled=False))
    assert ctx["session_prefs"]["offscreen_enabled"] is False
    assert _play_prefs_from_context(ctx)["offscreen_enabled"] is False


def _card_people():
    return [
        {
            "name": "Mira",
            "stats": {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100},
            "relationship_triples": [{
                "object": "Kesh",
                "predicate": "crush",
                "context": "She would never say this aloud.",
                "strength": 0.8,
            }],
        },
        {
            "name": "Kesh",
            "stats": {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100},
            "relationship_triples": [],
        },
    ]


def test_a_numbered_card_relationship_opens_a_beat_when_the_save_is_empty():
    people = _card_people()
    rows = card_relation_rows(people, [])
    assert rows == [{
        "subject": "Mira",
        "object": "Kesh",
        "predicate": "crush",
        "strength": 0.8,
        "note": "She would never say this aloud.",
    }]
    seeds = find_event_seeds(
        people=people,
        relations=rows,
        places={"Mira": "Ember Market", "Kesh": "Ember Market"},
        scene_names=["Rowan"],
        player_names=["Rowan"],
        player_place="Salt Pier",
    )
    assert len(seeds) == 1
    assert seeds[0]["reasons"] == ["Mira has a crush on Kesh."]
    assert "never say this aloud" not in " ".join(seeds[0]["reasons"])
    assert "Label: crush." in seeds[0]["guides"]
    assert "Note: She would never say this aloud." in seeds[0]["guides"]
    assert seeds[0]["tone"] == "steady"


def test_a_hot_rivalry_can_clash_and_a_cooler_number_cannot():
    def _pair(strength, valence=None):
        row = {
            "subject": "Young Courier",
            "object": "Sera Voss",
            "predicate": "Romantic rival",
            "strength": strength,
            "note": "Blames her for Mira leaving.",
        }
        if valence is not None:
            row["valence"] = valence
        people = [
            {"name": "Young Courier", "stats": {"hp": 100, "max_hp": 100}},
            {"name": "Sera Voss", "stats": {"hp": 100, "max_hp": 100}},
        ]
        seeds = find_event_seeds(
            people=people,
            relations=[row],
            places={"Young Courier": "Cinder Cup", "Sera Voss": "Cinder Cup"},
            scene_names=["Mira Ashford"],
            player_names=["Mira Ashford"],
            player_place="Mira and Kesh's Apartment",
        )
        return seeds[0]

    hot = _pair(0.8)
    assert hot["tone"] == "hostile"
    assert "Label: Romantic rival." in hot["guides"]
    assert "Heat: 0.80, hostile." in hot["guides"]
    assert "competed at" in hot["result"]
    cool = _pair(0.4)
    assert cool["tone"] == "cooled"
    assert "Heat: 0.40, cooled." in cool["guides"]
    assert cool["result"] == "Young Courier and Sera Voss met at Cinder Cup."
    assert fallback_sentence(cool).endswith("The heat had gone out of it.")
    warm = _pair(0.9, "positive")
    assert warm["tone"] == "warm"
    assert "met at" in warm["result"]


def test_a_card_without_a_strength_does_not_open_a_beat():
    people = _card_people()
    people[0]["relationship_triples"][0].pop("strength")
    assert card_relation_rows(people, []) == []
    people[0]["relationship_triples"][0]["strength"] = 0.2
    assert card_relation_rows(people, []) == []


def test_a_live_row_blocks_the_card_for_that_pair():
    people = _card_people()
    live = [{
        "subject": "Kesh",
        "object": "Mira",
        "predicate": "hates",
        "strength": 0.9,
        "valence": "negative",
    }]
    assert card_relation_rows(people, live) == []
    seeds = find_event_seeds(
        people=people,
        relations=live + card_relation_rows(people, live),
        places={"Mira": "Ember Market", "Kesh": "Ember Market"},
        scene_names=["Rowan"],
        player_names=["Rowan"],
        player_place="Salt Pier",
    )
    text = fallback_sentence(seeds[0])
    assert text.startswith("They hate each other.")
    assert "crush" not in text.casefold()


def test_the_check_reads_the_card_and_does_not_write_a_relation():
    context = _context()
    context["state_manager"] = _State({
        "mira": {
            "name": "Mira",
            "state": {"stats": {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100}},
            "relationship_triples": [{
                "object": "Kesh",
                "predicate": "crush",
                "context": "She would never say this aloud.",
                "strength": 0.8,
            }],
        },
        "kesh": {
            "name": "Kesh",
            "state": {"stats": {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100}},
        },
    })
    stored = {}

    def _log(*args, **_kwargs):
        stored["content"] = args[3]
        return 1

    result = run_offscreen_events(
        context,
        ask=lambda _seed: "Mira kept glancing at Kesh across Ember Market.",
        relations=[],
        places={"Mira": "Ember Market", "Kesh": "Ember Market", "Rowan": "Salt Pier"},
        recent=[],
        log=_log,
        stamp=False,
    )
    assert result["fired"] is True
    assert "crush" not in stored["content"].casefold()
    assert "never say" not in stored["content"].casefold()
    assert "Ember Market" in stored["content"]


_TREE = [
    {"id": "ember_market", "name": "Ember Market", "parent": ""},
    {"id": "ember_market_north", "name": "North Corner (Ember Market)", "parent": "Ember Market"},
    {"id": "crossing_gate", "name": "Crossing Gate", "parent": ""},
]


class _PickLast:
    def choice(self, seq):
        return list(seq)[-1]


def test_a_step_stays_inside_the_site():
    from engine.location.tree import build_location_index

    index = build_location_index(_TREE)
    market = reachable_place_names("Ember Market", index)
    assert market[0] == "Ember Market"
    assert "North Corner (Ember Market)" in market
    assert "Crossing Gate" not in market
    assert reachable_place_names("Crossing Gate", index) == ["Crossing Gate"]


def test_a_roll_can_meet_in_a_child_room_and_not_across_sites():
    from engine.location.tree import build_location_index

    index = build_location_index(_TREE)
    rolled = roll_offscreen_places(
        _places(),
        index,
        scene_names=["Rowan"],
        player_names=["Rowan"],
        rng=_PickLast(),
    )
    assert rolled["Mira"] == "North Corner (Ember Market)"
    assert rolled["Kesh"] == "North Corner (Ember Market)"
    assert rolled["Rowan"] == "Salt Pier"
    seeds = find_event_seeds(
        people=_people(),
        relations=_hostile(),
        places=rolled,
        scene_names=["Rowan"],
        player_names=["Rowan"],
        player_place="Salt Pier",
    )
    assert seeds[0]["place"] == "North Corner (Ember Market)"
    apart = dict(_places())
    apart["Kesh"] = "Crossing Gate"
    apart["kesh"] = "Crossing Gate"
    split = roll_offscreen_places(
        apart,
        index,
        scene_names=["Rowan"],
        player_names=["Rowan"],
        rng=_PickLast(),
    )
    apart_seeds = find_event_seeds(
        people=_people(),
        relations=_hostile(),
        places=split,
        scene_names=["Rowan"],
        player_names=["Rowan"],
        player_place="Salt Pier",
    )
    assert apart_seeds
    assert not any(set(seed["people"]) == {"Mira", "Kesh"} for seed in apart_seeds)


def test_parent_and_child_rooms_still_seed_the_same_site():
    from engine.location.tree import build_location_index

    index = build_location_index(_TREE)
    seeds = find_event_seeds(
        people=_people(),
        relations=_hostile(),
        places={
            "Mira": "North Corner (Ember Market)",
            "Kesh": "Ember Market",
            "Sera": "Ember Market",
            "Rowan": "Salt Pier",
        },
        scene_names=["Rowan"],
        player_names=["Rowan"],
        player_place="Salt Pier",
        index=index,
    )
    assert seeds
    assert set(seeds[0]["people"]) == {"Mira", "Kesh"}
    assert seeds[0]["place"] == "Ember Market"


def test_witnessed_section_is_the_narrator_block(monkeypatch):
    def _lines(_context, _scene):
        return ["Mira and Kesh fought at Ember Market."]

    monkeypatch.setattr("engine.world_events.recall.witnessed_event_lines", _lines)
    text = witnessed_section({"memory_session_id": "4"}, ["Kesh"])
    assert text.startswith("[WITNESSED]\n")
    assert "able to speak of a beat" in text
    assert "Mira and Kesh fought at Ember Market." in text


def test_stored_beat_is_visible_to_one_witness_and_to_someone_later_told(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "events.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    ensure_schema()
    event_id = log_event(
        4,
        3,
        "world_event",
        "Mira and Kesh fought at Ember Market.",
        extractions={"signature": "kesh|mira@ember market", "blocks": ["relation_hostile", "same_place"]},
        witnesses=["Kesh", "Mira"],
        is_milestone=False,
    )
    context = {"memory_session_id": "4", "memory_event_id": 4}
    assert witnessed_event_lines(context, ["Mira"]) == [
        "Mira and Kesh fought at Ember Market. Mira can speak of it."
    ]
    assert witnessed_event_lines(context, ["Rowan"]) == []
    told = add_event_witness(event_id, "Rowan")
    assert "Rowan" in told
    assert witnessed_event_lines(context, ["Rowan"]) == [
        "Mira and Kesh fought at Ember Market. Rowan can speak of it."
    ]
    conn = _connect()
    try:
        row = conn.execute("SELECT type, is_milestone, content FROM events WHERE id = ?", (event_id,)).fetchone()
    finally:
        conn.close()
    assert row["type"] == "world_event"
    assert int(row["is_milestone"]) == 0
    assert "fought" in row["content"]


def test_somebody_killed_in_play_has_no_off_screen_life():
    context = _context()
    context["carried_sheets"] = {"kesh": {"name": "Kesh", "away": True, "dead": True}}
    rolled = {}
    result = run_offscreen_events(
        context,
        ask=lambda _seed: "",
        relations=_hostile(),
        places=_places(),
        recent=[],
        log=lambda *_args, **_kwargs: 12,
        stamp=lambda _ctx, places, **_kwargs: rolled.update(places),
    )
    assert "Kesh" not in rolled and "Mira" in rolled
    assert "Kesh" not in str(result)
