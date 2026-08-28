from api.routers.play import _prior_draft_avoid_snippets


def test_prior_draft_avoid_uses_only_latest_draft():
    entry = {
        "drafts": [
            {"narration_text": "First take with the ember-salt vial."},
            {
                "panels": [
                    {"type": "narration", "text": "Second take steps closer."},
                    {"type": "dialogue", "text": "Get moving."},
                ]
            },
        ]
    }
    snippets = _prior_draft_avoid_snippets(entry)
    assert snippets == ["Second take steps closer. Get moving."]
