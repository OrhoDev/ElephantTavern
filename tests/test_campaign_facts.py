"""Campaign fact lines: cards, ledger override, and the subject query."""

from engine.context import build_prompt
from engine.memory.campaign_facts import (
    build_named_packets,
    build_subject_query,
    load_session_ledger,
    names_in_text,
    resolve_fact_subjects,
)


MIRA = {
    "name": "Mira Ashford",
    "relationship_triples": [
        {
            "object": "Young Courier",
            "predicate": "Ex / Complicated",
            "context": "Ash-season courier he dated poorly; still cares.",
        },
        {
            "object": "Sera Voss",
            "predicate": "Girlfriend / Obsession",
            "context": "Moved for her; running rim escort contracts.",
        },
        {
            "object": "Ren Carver",
            "predicate": "Ex / Stallmate",
            "context": "Shared history; low tolerance for Mira's nonsense.",
        },
    ],
}

PLAYER = {
    "memory_session_id": "save-a",
    "user_character": "Jordan Reed",
    "characters": [{"name": "Jordan Reed", "is_player": True}],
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
        {"mira": MIRA},
        ["Mira Ashford"],
        ["Jordan Reed"],
        ledger_rows=[
            {
                "subject": "Mira Ashford",
                "object": "Young Courier",
                "predicate": "Ex",
                "memo": "They broke up last winter.",
                "visibility": "public",
            }
        ],
    )
    courier = [row for row in facts if "Young Courier" in row["text"]]
    assert len(courier) == 1
    assert courier[0]["kind"] == "ledger"
    assert "last winter" in courier[0]["text"]
    assert "dated poorly" not in courier[0]["text"]
    blob = " ".join(_texts(facts))
    assert "Sera Voss" in blob
    assert "Ren Carver" in blob
    assert "rim escort contracts" in blob


def test_secret_relation_is_omitted():
    facts = _packet(
        {"mira": MIRA},
        ["Mira Ashford"],
        ["Jordan Reed"],
        ledger_rows=[
            {
                "subject": "Mira Ashford",
                "object": "Young Courier",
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

    assert packet_subjects_for_turn([], ["Mira Ashford"], continuation=True) == ["Mira Ashford"]
    assert packet_subjects_for_turn([], ["Mira Ashford"], continuation=False) == []
    assert packet_subjects_for_turn(["Sera Voss"], ["Mira Ashford"], continuation=True) == [
        "Sera Voss"
    ]
    roster = ["Ren Carver", "Mira Ashford", "Jordan Reed", "Guild Officer Kesh"]
    subjects = resolve_fact_subjects(
        "Ren, what's the deal with Mira?",
        "",
        roster,
        ["Ren Carver", "Jordan Reed"],
    )
    assert subjects == ["Mira Ashford"]


def test_sticky_subjects_clear_on_nameless_non_continue():
    """Mirrors assemble: nameless non-continue clears; continue keeps remembered."""
    from engine.memory.campaign_facts import packet_subjects_for_turn, resolve_fact_subjects

    roster = ["Ren Carver", "Mira Ashford", "Jordan Reed"]
    scene = ["Ren Carver", "Jordan Reed"]
    remembered = ["Mira Ashford"]
    resolved = resolve_fact_subjects("I nod and sip my coffee.", "", roster, scene)
    assert resolved == []
    # Non-continue with empty resolve → clear remembered (assemble pops).
    remembered = [] if not resolved else list(resolved)
    assert packet_subjects_for_turn(resolved, remembered, continuation=False) == []
    # Continue with empty resolve keeps prior remembered.
    remembered = ["Mira Ashford"]
    assert packet_subjects_for_turn([], remembered, continuation=True) == ["Mira Ashford"]


def test_continuation_soft_subjects_prefer_offstage_from_last_narration():
    """When sticky was cleared, continue prefers off-scene names from the last beat."""
    from engine.memory.campaign_facts import names_in_text, packet_subjects_for_turn

    roster = ["Ren Carver", "Jordan Reed", "Mira Ashford"]
    scene = ["Ren Carver", "Jordan Reed"]
    last_narr = (
        "Ren watches Mira on stage miss the crash while Jordan stays quiet."
    )
    sticky = packet_subjects_for_turn([], [], continuation=True)
    assert sticky == []
    named = names_in_text(last_narr, roster)
    scene_l = {n.lower() for n in scene}
    offstage = [n for n in named if n.lower() not in scene_l]
    assert offstage == ["Mira Ashford"]


def test_wheel_wells_does_not_mean_kesh():
    roster = ["Guild Officer Kesh", "Mira Ashford"]
    assert names_in_text(
        "Snow sloshed against the wheel wells every time the tires dropped.",
        roster,
    ) == []


def test_pronoun_stays_on_the_person_just_asked_about():
    roster = ["Ren Carver", "Mira Ashford", "Jordan Reed", "Guild Officer Kesh"]
    subjects = resolve_fact_subjects(
        "He's got an ex?",
        "He lives above Kesh's stall and haggles badly.",
        roster,
        ["Ren Carver", "Jordan Reed"],
        previous_player_line="Ren, what's the deal with Mira?",
    )
    assert subjects == ["Mira Ashford"]
    roster = ["Ren Carver", "Mira Ashford", "Jordan Reed"]
    last = f"{TRUCK} Because he's Mira. If he starts talking about his ex, leave."
    player = "He's got an ex?\n*I ask while making a right turn.*"
    subjects = resolve_fact_subjects(player, last, roster, ["Ren Carver", "Jordan Reed"])
    assert subjects == ["Mira Ashford"]
    query = build_subject_query(player, subjects)
    assert "Mira Ashford" in query
    assert "wipers" not in query
    assert "truck" not in query


def test_sera_packet_keeps_her_relationships_and_drops_other_cards():
    sera = {
        "name": "Sera Voss",
        "appearance": "Dyed hair and a delivery jacket.",
        "personality": "Wry and guarded.",
        "background": "Trying to outrun her exes.",
        "relationship_triples": [
            {
                "object": "Mira Ashford",
                "predicate": "Boyfriend / Project",
                "context": "Curious if he is worth the rim escort.",
            },
            {
                "object": "Guild Warden",
                "predicate": "Dangerous Ex",
                "context": "Founded the wardens.",
            },
        ],
    }
    warden = {
        "name": "Guild Warden",
        "appearance": "Warden in a sharp coat.",
        "relationship_triples": [
            {
                "object": "Sera Voss",
                "predicate": "Ex",
                "context": "WARDEN_CARD_SHOULD_STAY_OUT",
            }
        ],
    }
    jordan = {
        "name": "Jordan Reed",
        "relationship_triples": [
            {
                "object": "Sera Voss",
                "predicate": "Curious",
                "context": "JORDAN_KNOWS_HER_FROM_THE_HOSPITAL",
            }
        ],
    }
    facts = _packet(
        {"sera": sera, "warden": warden, "jordan": jordan},
        ["Sera Voss"],
        ["Jordan Reed", "Ren Carver"],
    )
    blob = " ".join(_texts(facts))
    assert "Sera Voss — Appearance: Dyed hair" in blob
    assert "Wry and guarded" in blob
    assert "outrun her exes" in blob
    assert "Sera Voss → Guild Warden" in blob
    assert "Sera Voss → Mira Ashford" in blob
    assert "JORDAN_KNOWS_HER_FROM_THE_HOSPITAL" in blob
    assert "WARDEN_CARD_SHOULD_STAY_OUT" not in blob
    assert "Club owner" not in blob


def test_loader_asks_only_this_session(monkeypatch):
    seen = {}

    def fake_relations(session_id, context=None):
        seen["session_id"] = session_id
        if session_id != "save-a":
            return [{
                "subject": "Mira Ashford",
                "object": "Sable Quinn",
                "predicate": "Ex",
                "memo": "other save",
                "visibility": "public",
            }]
        return [{
            "subject": "Mira Ashford",
            "object": "Young Courier",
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
        ["Mira Ashford"],
        ["Jordan Reed"],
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
        self.world_rules = {"setting": "Ashfall is cold."}
        self.config = {}
        self.techniques = {}
        self.nce = None
        self.characters = {
            "mira": MIRA,
            "ren": {"name": "Ren Carver", "relationship_triples": []},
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


def test_narrator_prompt_includes_mira_card_lines_for_a_pronoun():
    prompt = build_prompt(
        {
            "state_manager": _RosterState(),
            "characters": [
                {"name": "Ren Carver", "state": {"stats": {}, "relationships": {}}},
                {"name": "Jordan Reed", "is_player": True, "state": {"stats": {}, "relationships": {}}},
            ],
            "history": [
                {"role": "narrator", "content": f"{TRUCK} Because he's Mira."},
            ],
            "scene": "Truck",
            "important": [],
            "user_character": "Jordan Reed",
            "max_his_size": 5,
            "turn_count": 9,
        },
        "He's got an ex?",
    )
    assert "[FACTS]" in prompt
    assert "public record for this beat" in prompt
    assert "Do not invent extra named people" in prompt
    assert "Mira Ashford → Young Courier" in prompt
    assert "Mira Ashford → Sera Voss" in prompt
    assert "rim escort contracts" in prompt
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


def test_a_name_the_player_already_used_is_not_completed_in_the_search():
    ask = "What was my grey mare called, Ren?"
    assert build_subject_query(ask, ["Ren Carver"]) == ask
    assert build_subject_query("Did she ever ride?", ["Mira Ashford"]) == "Did she ever ride? Mira Ashford"
