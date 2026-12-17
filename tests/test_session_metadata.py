"""patch_session_metadata label handling and missing-session behavior."""

from unittest.mock import patch


def test_sets_label_preserves_activity_order():
    with patch("engine.context.load_session") as ml, patch("engine.context.persist_session") as pp:
        ml.return_value = {
            "metadata": {"session_id": "s_test", "scene": "Old"},
            "context": {"user_character": "x"},
            "turn_log": [{"turn": 1}],
        }
        from engine.context import patch_session_metadata

        assert patch_session_metadata("s_test", label="  New title  ")
        pkg = pp.call_args[0][0]
        assert pkg["metadata"]["label"] == "New title"
        assert pkg["metadata"]["session_id"] == "s_test"
        assert pp.call_args.kwargs.get("bump_updated_at") is False
        assert pkg["context"] == {"user_character": "x"}
        assert pkg["turn_log"] == [{"turn": 1}]


def test_empty_label_clears():
    with patch("engine.context.load_session") as ml, patch("engine.context.persist_session") as pp:
        ml.return_value = {
            "metadata": {"session_id": "s2", "label": "gone"},
            "context": {},
            "turn_log": [],
        }
        from engine.context import patch_session_metadata

        assert patch_session_metadata("s2", label="   ")
        pkg = pp.call_args[0][0]
        assert "label" not in pkg["metadata"]


def test_missing_session():
    with patch("engine.context.load_session") as ml, patch("engine.context.persist_session") as pp:
        ml.return_value = None
        from engine.context import patch_session_metadata

        assert not patch_session_metadata("nope", label="x")
        pp.assert_not_called()
