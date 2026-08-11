"""Phase 2: corrective memory broaden."""

from unittest.mock import patch

from engine.memory_retrieval import broaden_memory_query, filter_episodic_hits_for_prompt


def test_broaden_prefers_recall_when_different():
    plan = {
        "primary_query": "punch",
        "recall_query": "punch Maki",
        "memory_query": "punch Maki history noise",
    }
    assert broaden_memory_query(plan) == "punch Maki"


def test_broaden_falls_back_to_primary():
    plan = {
        "primary_query": "punch",
        "recall_query": "punch history noise",
        "memory_query": "punch history noise",
    }
    assert broaden_memory_query(plan) == "punch"


def test_broaden_empty_when_identical():
    plan = {
        "primary_query": "same",
        "recall_query": "same",
        "memory_query": "same",
    }
    assert broaden_memory_query(plan) == ""


def test_filter_episodic_drops_graph_and_bad_types():
    hits = [
        {"id": 1, "turn_number": 3, "type": "turn", "source": "bm25", "content": "Good beat"},
        {"id": 2, "turn_number": 3, "type": "turn", "source": "graph", "content": "Rel"},
        {"id": 3, "turn_number": 0, "type": "turn", "source": "bm25", "content": "Skip"},
        {"id": 4, "turn_number": 4, "type": "relation", "source": "bm25", "content": "Skip type"},
    ]
    by_turn = filter_episodic_hits_for_prompt(hits)
    assert list(by_turn.keys()) == [3]
    assert by_turn[3]["content"] == "Good beat"


def test_broaden_re_retrieve_when_empty_after_filter():
    """Simulate build_prompt broaden gate without full prompt assembly."""
    from engine.memory_retrieval import broaden_memory_query, filter_episodic_hits_for_prompt

    plan = {
        "primary_query": "I wait hall",
        "recall_query": "I wait hall Maki",
        "memory_query": "I wait hall Maki history",
    }
    calls = []

    def retrieve(query):
        calls.append(query)
        if query == plan["memory_query"]:
            return [
                {
                    "id": 9,
                    "turn_number": 2,
                    "type": "relation",
                    "source": "graph",
                    "content": "A -> B",
                }
            ]
        return [
            {
                "id": 10,
                "turn_number": 5,
                "type": "turn",
                "source": "bm25",
                "content": "User: I wait. Narrator: The hall goes quiet.",
            }
        ]

    te = {"memory_broaden_once": True}
    hits = retrieve(plan["memory_query"])
    injectable = filter_episodic_hits_for_prompt(hits)
    dbg = {}
    if te.get("memory_broaden_once") and not injectable:
        broad_q = broaden_memory_query(plan)
        assert broad_q
        second = retrieve(broad_q)
        second_inj = filter_episodic_hits_for_prompt(second)
        dbg = {
            "broadened": True,
            "broaden_reason": "empty_after_filter",
            "hit_count_before": len(hits),
        }
        if second_inj:
            hits = second
            injectable = second_inj

    assert len(calls) == 2
    assert dbg.get("broadened") is True
    assert 5 in injectable
    assert len(hits) == 1
