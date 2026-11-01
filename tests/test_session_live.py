"""GET /api/session/live — roster + deferred analyst sync for play UI."""

import pytest

import api._app_main as api_mod
from api._app_main import GAME_SESSION, _analyst_live_summary, session_live


@pytest.fixture(autouse=True)
def clear_session():
    from api.state import mark_analyst_idle

    GAME_SESSION.clear()
    mark_analyst_idle()
    yield
    mark_analyst_idle()
    GAME_SESSION.clear()


def test_analyst_live_summary_pending():
    info = _analyst_live_summary({"deferred": True, "reason": "queued_background"})
    assert info["pending"] is True
    assert info["status"] == "pending"


def test_analyst_live_summary_success_with_vitals():
    info = _analyst_live_summary({
        "status": "success",
        "deferred_state_merged": True,
        "extractions": [
            {"type": "vitals_delta", "entity": "hero", "applied_kinds": ["hp"], "committed": True},
        ],
    })
    assert info["pending"] is False
    assert info["summary_lines"] == ["hero: hp"]


def test_analyst_live_summary_reads_merged_flag_from_diagnostics_root():
    info = _analyst_live_summary(
        {"status": "success", "extractions": []},
        diagnostics={"deferred_state_merged": True},
    )
    assert info["deferred_state_merged"] is True
    assert info["pending"] is False


def test_session_live_requires_init():
    with pytest.raises(Exception) as exc:
        session_live()
    assert getattr(exc.value, "status_code", None) == 400


def test_session_live_pending_analyst_and_diagnostics():
    from api.state import mark_analyst_busy, mark_analyst_idle

    GAME_SESSION["context"] = {
        "scene": "Test",
        "turn_count": 1,
        "user_character": "hero",
        "characters": [{"name": "Hero", "char_key": "hero", "hp": 80, "max_hp": 100}],
        "global_inventory": [],
        "chrono": {"day": 1, "minutes": 480},
        "play_profile": "casual",
        "_rehydrate_world": "standalone",
        "standalone": True,
    }
    GAME_SESSION["turn_log"] = [
        {
            "turn": 1,
            "active_draft_index": 0,
            "diagnostics": {
                "analyst_pipeline": {"deferred": True, "reason": "queued_background"},
                "memory_retrieval": {
                    "bm25_hits": 2,
                    "hit_count": 2,
                    "mode": "hybrid",
                    "hits": [{"id": 1, "turn_number": 1, "source": "bm25", "snippet": "Hero entered the chapel."}],
                },
                "recall": {"hit_count": 1, "selected": [{"turn_number": 1, "snippet": "Earlier: doors sealed."}]},
                "waterfall": {"total_cap": 24000, "nce_budget": 4000, "memory_budget": 1200},
                "nce": {"intent_forced": ["ash_veil"]},
            },
        },
    ]
    GAME_SESSION["session_id"] = "test-session"

    idle_body = session_live()
    assert idle_body["pending_analyst"] is False
    assert idle_body["analyst"]["status"] == "pending"
    assert idle_body["active_draft_index"] == 0

    job = mark_analyst_busy()
    try:
        body = session_live()
        assert body["pending_analyst"] is True
        assert body["play_profile"] == "casual"
        assert len(body["characters"]) == 1
        assert body["turn_diagnostics"]["memory_retrieval"]["bm25_hits"] == 2
        assert "systems_live" in body
        assert "social" in body["systems_live"]
        assert body["turn_diagnostics"]["memory_retrieval"]["hits"][0]["snippet"].startswith("Hero entered")
        assert body["turn_diagnostics"]["waterfall"]["nce_budget"] == 4000
        assert body["analyst"]["status"] == "pending"
    finally:
        mark_analyst_idle(job)


def test_session_live_pending_analyst_is_scoped_to_active_draft():
    from api.state import mark_analyst_busy, mark_analyst_idle

    GAME_SESSION["context"] = {
        "scene": "Test",
        "turn_count": 1,
        "user_character": "hero",
        "characters": [{"name": "Hero", "char_key": "hero", "hp": 80, "max_hp": 100}],
        "global_inventory": [],
        "chrono": {"day": 1, "minutes": 480},
        "play_profile": "casual",
        "_rehydrate_world": "standalone",
        "standalone": True,
    }
    GAME_SESSION["turn_log"] = [
        {
            "turn": 1,
            "active_draft_index": 1,
            "drafts": [{}, {}],
            "diagnostics": {
                "analyst_pipeline": {"status": "success"},
            },
        },
    ]
    GAME_SESSION["session_id"] = "test-session"
    GAME_SESSION["analyst_generation"] = 0

    job = mark_analyst_busy(draft_index=0, generation=0)
    try:
        body = session_live()
        assert body["pending_analyst"] is False
        assert body["active_draft_index"] == 1
    finally:
        mark_analyst_idle(job)


def test_session_live_analyst_complete():
    GAME_SESSION["context"] = {
        "scene": "Test",
        "turn_count": 1,
        "user_character": "hero",
        "characters": [],
        "play_profile": "casual",
        "_rehydrate_world": "standalone",
        "standalone": True,
    }
    GAME_SESSION["turn_log"] = [
        {
            "turn": 1,
            "diagnostics": {
                "analyst_pipeline": {
                    "status": "success",
                    "deferred_state_merged": True,
                    "extractions": [
                        {
                            "type": "vitals_delta",
                            "entity": "hero",
                            "applied_kinds": ["hp"],
                            "committed": True,
                        },
                    ],
                },
            },
        },
    ]

    body = session_live()
    assert body["pending_analyst"] is False
    assert body["analyst"]["deferred_state_merged"] is True
    assert body["analyst"]["summary_lines"] == ["hero: hp"]
