"""Client turn_log windowing and lazy slice helpers."""

from api.init_runtime import (
    CLIENT_TURN_WINDOW,
    build_state_proof,
    build_turn_log_pagination,
    package_client_turn_log,
    sanitize_turn_log_for_client,
    slice_turn_log_before_turn,
    turn_engine_number,
    window_turn_log_entries,
)


def test_turn_engine_number_prefers_turn_field():
    assert turn_engine_number({"turn": 5, "turn_count": 9}) == 5
    assert turn_engine_number({"turn_count": 3}) == 3


def test_window_turn_log_entries():
    log = [{"turn": i} for i in range(1, 51)]
    win = window_turn_log_entries(log, window=10)
    assert len(win) == 10
    assert win[0]["turn"] == 41
    assert win[-1]["turn"] == 50


def test_package_client_turn_log_pagination():
    log = [{"turn": i, "panels": [], "diagnostics": {"x": 1}} for i in range(1, 6)]
    pkg = package_client_turn_log(log, window=3)
    assert len(pkg["turn_log"]) == 3
    assert pkg["turn_log"][0]["turn"] == 3
    pag = pkg["turn_log_pagination"]
    assert pag["total"] == 5
    assert pag["first_turn_no"] == 3
    assert pag["has_older"] is True
    assert pkg["turn_log"][-1].get("diagnostics") == {"x": 1}
    assert pkg["turn_log"][0].get("diagnostics") is None
    # Older turns keep a slim state_proof even after diagnostics are stripped.
    assert "state_proof" in pkg["turn_log"][0]
    assert "state_proof" in pkg["turn_log"][-1]


def test_slice_turn_log_before_turn():
    log = [{"turn": i, "panels": []} for i in range(1, 11)]
    out = slice_turn_log_before_turn(log, before_turn=8, limit=3, world_id="")
    turns = out["turns"]
    assert [t["turn"] for t in turns] == [5, 6, 7]
    assert out["pagination"]["has_older"] is True
    out2 = slice_turn_log_before_turn(log, before_turn=2, limit=CLIENT_TURN_WINDOW, world_id="")
    assert [t["turn"] for t in out2["turns"]] == [1]
    assert out2["pagination"]["has_older"] is False


def test_build_turn_log_pagination_no_older():
    full = [{"turn": 1}, {"turn": 2}]
    assert build_turn_log_pagination(full, full)["has_older"] is False


def test_package_client_turn_log_sanitizes_window_only():
    """Turn 1 marker must not appear in packaged window when log exceeds window size."""
    log = []
    for i in range(1, 51):
        entry = {"turn": i, "panels": []}
        if i == 1:
            entry["characters"] = [{"name": "OnlyOnTurnOne", "portrait": "http://via.placeholder.com/x"}]
        log.append(entry)
    pkg = package_client_turn_log(log, window=10, world_id="ashfall_crossing")
    assert len(pkg["turn_log"]) == 10
    assert pkg["turn_log"][0]["turn"] == 41
    for row in pkg["turn_log"]:
        chars = row.get("characters") or []
        for c in chars:
            assert c.get("name") != "OnlyOnTurnOne"
    assert not any(t.get("turn") == 1 for t in pkg["turn_log"])


def test_sanitize_turn_log_for_client_keeps_diagnostics_on_all_turns():
    log = [
        {"turn": 1, "diagnostics": {"a": 1}},
        {"turn": 2, "diagnostics": {"b": 2}},
    ]
    out = sanitize_turn_log_for_client(log, world_id="")
    assert out[0].get("diagnostics") == {"a": 1}
    assert out[1].get("diagnostics") == {"b": 2}


def test_package_client_turn_log_keeps_state_proof_on_older_turns():
    log = [
        {
            "turn": 1,
            "panels": [],
            "diagnostics": {
                "analyst_pipeline": {
                    "extractions": [
                        {
                            "type": "attribute",
                            "entity": "Jordan Reed",
                            "attribute": "inventory.sword",
                            "new_value": True,
                            "committed": True,
                            "evidence": "x" * 400,
                        }
                    ],
                    "deferred": False,
                    "reason": "",
                    "status": "success",
                },
                "scene_move": {
                    "label": "Market",
                    "previous": "Gate",
                    "source": "narrator",
                },
                "prompt_blocks": {"huge": "drop me"},
            },
            "drafts": [
                {
                    "narration_text": "Take A",
                    "diagnostics": {
                        "analyst_pipeline": {
                            "extractions": [
                                {
                                    "type": "relation",
                                    "subject": "Ren",
                                    "predicate": "trusts",
                                    "object": "Jordan",
                                    "committed": True,
                                }
                            ],
                        }
                    },
                }
            ],
        },
        {
            "turn": 2,
            "panels": [],
            "diagnostics": {
                "analyst_pipeline": {
                    "extractions": [
                        {
                            "type": "milestone",
                            "content": "They argued.",
                            "committed": True,
                        }
                    ],
                }
            },
        },
    ]
    pkg = package_client_turn_log(log, window=10)
    older, latest = pkg["turn_log"]
    assert older.get("diagnostics") is None
    proof = older.get("state_proof") or {}
    pipe = proof.get("analyst_pipeline") or {}
    assert pipe.get("extractions")
    assert pipe["extractions"][0]["attribute"] == "inventory.sword"
    assert len(pipe["extractions"][0]["evidence"]) <= 241
    assert proof.get("scene_move", {}).get("label") == "Market"
    assert proof.get("explicit_location_move", {}).get("label") == "Market"
    draft0 = (older.get("drafts") or [None])[0]
    assert draft0 and draft0.get("diagnostics") is None
    draft_proof = draft0.get("state_proof") or {}
    assert (draft_proof.get("analyst_pipeline") or {}).get("extractions")[0]["type"] == "relation"
    assert latest.get("diagnostics")
    assert latest.get("state_proof")


def test_build_state_proof_marks_queued_stub():
    proof = build_state_proof({
        "analyst_pipeline": {
            "deferred": True,
            "reason": "queued_background",
            "extractions": [
                {"type": "attribute", "entity": "Ren", "attribute": "status.mood", "new_value": "mad", "committed": True}
            ],
        }
    })
    assert proof["analyst_pipeline"]["deferred"] is True
    assert proof["analyst_pipeline"]["reason"] == "queued_background"
    assert len(proof["analyst_pipeline"]["extractions"]) == 1
