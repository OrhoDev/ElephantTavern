"""Campaign fact lines: cards, ledger override, and the subject query."""

from engine.context import build_prompt
from engine.memory.campaign_facts import (
    build_named_packets,
    build_subject_query,
    load_session_ledger,
    names_in_text,
    resolve_fact_subjects,
)


SCOTT = {
    "name": "Scott Pilgrim",
    "relationship_triples": [
        {
            "object": "Knives Chau",
            "predicate": "Ex / Complicated",
            "context": "High-schooler he dated poorly; still cares.",
        },
        {
            "object": "Ramona Flowers",
            "predicate": "Girlfriend / Obsession",
            "context": "Moved for her; fighting her seven evil exes.",
        },
        {
            "object": "Kim Pine",
            "predicate": "Ex / Bandmate",
            "context": "Shared history; low tolerance for Scott's nonsense.",
        },
    ],
}

PLAYER = {
    "memory_session_id": "save-a",
    "user_character": "Jack Doyle",
    "characters": [{"name": "Jack Doyle", "is_player": True}],
}

TRUCK = "The truck idled at the stop sign, wipers dragging a wet arc across the glass."


def _texts(rows):
    return [row["text"] for row in rows]


def _packet(characters, subjects, scene, ledger_rows=None):
    return build_named_packets(
        characters=characters,
        ledger_rows=ledger_rows or [],
        context=PLAYER,
        subjects=subjects,
        scene_names=scene,
    )


def test_card_lines_and_ledger_replaces_the_same_pair():
    facts = _packet(
        {"scott": SCOTT},
        ["Scott Pilgrim"],
        ["Jack Doyle"],
        ledger_rows=[
            {
                "subject": "Scott Pilgrim",
                "object": "Knives Chau",
                "predicate": "Ex",
                "memo": "They broke up last winter.",
                "visibility": "public",
            }
        ],
    )
    knives = [row for row in facts if "Knives Chau" in row["text"]]
    assert len(knives) == 1
    assert knives[0]["kind"] == "ledger"
    assert "last winter" in knives[0]["text"]
    assert "dated poorly" not in knives[0]["text"]
    blob = " ".join(_texts(facts))
    assert "Ramona Flowers" in blob
    assert "Kim Pine" in blob
    assert "seven evil exes" in blob


def test_secret_relation_is_omitted():
    facts = _packet(
        {"scott": SCOTT},
        ["Scott Pilgrim"],
        ["Jack Doyle"],
        ledger_rows=[
            {
                "subject": "Scott Pilgrim",
                "object": "Knives Chau",
                "predicate": "Ex",
                "memo": "still a secret between them",
                "visibility": "secret",
            }
        ],
    )
    blob = " ".join(_texts(facts))
    assert "still a secret" not in blob
    assert "dated poorly" in blob


def test_continuation_keeps_the_named_person():
    from engine.memory.campaign_facts import packet_subjects_for_turn

    assert packet_subjects_for_turn([], ["Scott Pilgrim"], continuation=True) == ["Scott Pilgrim"]
    assert packet_subjects_for_turn([], ["Scott Pilgrim"], continuation=False) == []
    assert packet_subjects_for_turn(["Ramona Flowers"], ["Scott Pilgrim"], continuation=True) == [
        "Ramona Flowers"
    ]
    roster = ["Kim Pine", "Scott Pilgrim", "Jack Doyle", "Wallace Wells"]
    subjects = resolve_fact_subjects(
        "Kim, what's the deal with Scott?",
        "",
        roster,
        ["Kim Pine", "Jack Doyle"],
    )
    assert subjects == ["Scott Pilgrim"]


def test_sticky_subjects_clear_on_nameless_non_continue():
    """Mirrors assemble: nameless non-continue clears; continue keeps remembered."""
    from engine.memory.campaign_facts import packet_subjects_for_turn, resolve_fact_subjects

    roster = ["Kim Pine", "Scott Pilgrim", "Jack Doyle"]
    scene = ["Kim Pine", "Jack Doyle"]
    remembered = ["Scott Pilgrim"]
    resolved = resolve_fact_subjects("I nod and sip my coffee.", "", roster, scene)
    assert resolved == []
    # Non-continue with empty resolve → clear remembered (assemble pops).
    remembered = [] if not resolved else list(resolved)
    assert packet_subjects_for_turn(resolved, remembered, continuation=False) == []
    # Continue with empty resolve keeps prior remembered.
    remembered = ["Scott Pilgrim"]
    assert packet_subjects_for_turn([], remembered, continuation=True) == ["Scott Pilgrim"]


def test_continuation_soft_subjects_prefer_offstage_from_last_narration():
    """When sticky was cleared, continue prefers off-scene names from the last beat."""
    from engine.memory.campaign_facts import names_in_text, packet_subjects_for_turn

    roster = ["Kim Pine", "Jack Doyle", "Scott Pilgrim"]
    scene = ["Kim Pine", "Jack Doyle"]
    last_narr = (
        "Kim watches Scott on stage miss the crash while Jack stays quiet."
    )
    sticky = packet_subjects_for_turn([], [], continuation=True)
    assert sticky == []
    named = names_in_text(last_narr, roster)
    scene_l = {n.lower() for n in scene}
    offstage = [n for n in named if n.lower() not in scene_l]
    assert offstage == ["Scott Pilgrim"]


def test_wheel_wells_does_not_mean_wallace():
    roster = ["Wallace Wells", "Scott Pilgrim"]
    assert names_in_text(
        "Snow sloshed against the wheel wells every time the tires dropped.",
        roster,
    ) == []


def test_pronoun_stays_on_the_person_just_asked_about():
    roster = ["Kim Pine", "Scott Pilgrim", "Jack Doyle", "Wallace Wells"]
    subjects = resolve_fact_subjects(
        "He's got an ex?",
        "He lives in Wallace's apartment and plays bass badly.",
        roster,
        ["Kim Pine", "Jack Doyle"],
        previous_player_line="Kim, what's the deal with Scott?",
    )
    assert subjects == ["Scott Pilgrim"]
    roster = ["Kim Pine", "Scott Pilgrim", "Jack Doyle"]
    last = f"{TRUCK} Because he's Scott. If he starts talking about his ex, leave."
    player = "He's got an ex?\n*I ask while making a right turn.*"
    subjects = resolve_fact_subjects(player, last, roster, ["Kim Pine", "Jack Doyle"])
    assert subjects == ["Scott Pilgrim"]
    query = build_subject_query(player, subjects)
    assert "Scott Pilgrim" in query
    assert "wipers" not in query
    assert "truck" not in query


def test_ramona_packet_keeps_her_relationships_and_drops_other_cards():
    ramona = {
        "name": "Ramona Flowers",
        "appearance": "Dyed hair and a delivery jacket.",
        "personality": "Wry and guarded.",
        "background": "Trying to outrun her exes.",
        "relationship_triples": [
            {
                "object": "Scott Pilgrim",
                "predicate": "Boyfriend / Project",
                "context": "Curious if he is worth the League gauntlet.",
            },
            {
                "object": "Gideon Graves",
                "predicate": "Dangerous Ex",
                "context": "Founded the League.",
            },
        ],
    }
    gideon = {
        "name": "Gideon Graves",
        "appearance": "Club owner in a sharp coat.",
        "relationship_triples": [
            {
                "object": "Ramona Flowers",
                "predicate": "Ex",
                "context": "GIDEON_CARD_SHOULD_STAY_OUT",
            }
        ],
    }
    jack = {
        "name": "Jack Doyle",
        "relationship_triples": [
            {
                "object": "Ramona Flowers",
                "predicate": "Curious",
                "context": "JACK_KNOWS_HER_FROM_THE_HOSPITAL",
            }
        ],
    }
    facts = _packet(
        {"ramona": ramona, "gideon": gideon, "jack": jack},
        ["Ramona Flowers"],
        ["Jack Doyle", "Kim Pine"],
    )
    blob = " ".join(_texts(facts))
    assert "Ramona Flowers — Appearance: Dyed hair" in blob
    assert "Wry and guarded" in blob
    assert "outrun her exes" in blob
    assert "Ramona Flowers → Gideon Graves" in blob
    assert "Ramona Flowers → Scott Pilgrim" in blob
    assert "JACK_KNOWS_HER_FROM_THE_HOSPITAL" in blob
    assert "GIDEON_CARD_SHOULD_STAY_OUT" not in blob
    assert "Club owner" not in blob


def test_loader_asks_only_this_session(monkeypatch):
    seen = {}

    def fake_relations(session_id, context=None):
        seen["session_id"] = session_id
        if session_id != "save-a":
            return [{
                "subject": "Scott Pilgrim",
                "object": "Envy Adams",
                "predicate": "Ex",
                "memo": "other save",
                "visibility": "public",
            }]
        return [{
            "subject": "Scott Pilgrim",
            "object": "Knives Chau",
            "predicate": "Ex",
            "memo": "this save",
            "visibility": "public",
        }]

    monkeypatch.setattr(
        "engine.memory.attributes.get_active_relations",
        fake_relations,
    )
    rows = load_session_ledger({"memory_session_id": "save-a"})
    facts = _packet(
        {},
        ["Scott Pilgrim"],
        ["Jack Doyle"],
        ledger_rows=rows,
    )
    assert seen["session_id"] == "save-a"
    blob = " ".join(_texts(facts))
    assert "this save" in blob
    assert "other save" not in blob
    assert load_session_ledger({}) == []


class _RosterState:
    def __init__(self):
        self.world_name = "TestWorld"
        self.world_rules = {"setting": "Toronto is cold."}
        self.config = {}
        self.techniques = {}
        self.nce = None
        self.characters = {
            "scott": SCOTT,
            "kim": {"name": "Kim Pine", "relationship_triples": []},
            "jack": {"name": "Jack Doyle", "relationship_triples": []},
        }

    def retrieve_knowledge(self, *args, **kwargs):
        return []

    def get_retrieval_debug(self):
        return {}

    def select_dialogue_exchanges(self, *args, **kwargs):
        return []

    def get_dialogue_bank_debug(self):
        return {}


def test_narrator_prompt_includes_scott_card_lines_for_a_pronoun():
    prompt = build_prompt(
        {
            "state_manager": _RosterState(),
            "characters": [
                {"name": "Kim Pine", "state": {"stats": {}, "relationships": {}}},
                {"name": "Jack Doyle", "is_player": True, "state": {"stats": {}, "relationships": {}}},
            ],
            "history": [
                {"role": "narrator", "content": f"{TRUCK} Because he's Scott."},
            ],
            "scene": "Truck",
            "important": [],
            "user_character": "Jack Doyle",
            "max_his_size": 5,
            "turn_count": 9,
        },
        "He's got an ex?",
    )
    assert "[FACTS]" in prompt
    assert "public record for this beat" in prompt
    assert "Do not invent extra named people" in prompt
    assert "Scott Pilgrim → Knives Chau" in prompt
    assert "Scott Pilgrim → Ramona Flowers" in prompt
    assert "seven evil exes" in prompt
    assert "wipers dragging" not in prompt.split("[FACTS]", 1)[1].split("[EPISODIC]", 1)[0]


class _GenericRosterState:
    def __init__(self):
        self.world_name = "Standalone"
        self.world_rules = {"setting": "A quiet town."}
        self.config = {}
        self.techniques = {}
        self.nce = None
        self.characters = {
            "mira": {
                "name": "Mira Ashford",
                "appearance": "Grey coat, ink-stained fingers.",
                "personality": "Dry and exacting.",
                "background": "Keeps the guild ledger.",
                "relationship_triples": [
                    {
                        "object": "Ren Carver",
                        "predicate": "Colleague",
                        "context": "Shares the wicket shift.",
                    }
                ],
            },
            "jordan": {"name": "Jordan Reed", "relationship_triples": []},
        }

    def retrieve_knowledge(self, *args, **kwargs):
        return []

    def get_retrieval_debug(self):
        return {}

    def select_dialogue_exchanges(self, *args, **kwargs):
        return []

    def get_dialogue_bank_debug(self):
        return {}


def test_facts_authority_line_only_when_a_named_packet_is_present():
    with_facts = build_prompt(
        {
            "state_manager": _GenericRosterState(),
            "characters": [
                {"name": "Jordan Reed", "is_player": True, "state": {"stats": {}, "relationships": {}}},
            ],
            "history": [],
            "scene": "Gate",
            "important": [],
            "user_character": "Jordan Reed",
            "max_his_size": 5,
            "turn_count": 2,
        },
        "What do you know about Mira?",
    )
    assert "[FACTS]" in with_facts
    assert "Mira Ashford → Ren Carver" in with_facts
    assert "public record for this beat" in with_facts
    assert "Do not invent extra named people, groups or factions" in with_facts

    without_facts = build_prompt(
        {
            "state_manager": _GenericRosterState(),
            "characters": [
                {"name": "Jordan Reed", "is_player": True, "state": {"stats": {}, "relationships": {}}},
            ],
            "history": [],
            "scene": "Gate",
            "important": [],
            "user_character": "Jordan Reed",
            "max_his_size": 5,
            "turn_count": 2,
        },
        "I stamp my boots and wait.",
    )
    assert "[FACTS]" not in without_facts
    assert "public record for this beat" not in without_facts
