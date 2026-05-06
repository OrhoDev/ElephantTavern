import unittest
from unittest.mock import patch


class TestPatchSessionMetadata(unittest.TestCase):
    def test_sets_label_preserves_activity_order(self):
        with patch("engine.context.load_session") as ml, patch("engine.context.persist_session") as pp:
            ml.return_value = {
                "metadata": {"session_id": "s_test", "scene": "Old"},
                "context": {"user_character": "x"},
                "turn_log": [{"turn": 1}],
            }
            from engine.context import patch_session_metadata

            self.assertTrue(patch_session_metadata("s_test", label="  New title  "))
            pkg = pp.call_args[0][0]
            self.assertEqual(pkg["metadata"]["label"], "New title")
            self.assertEqual(pkg["metadata"]["session_id"], "s_test")
            self.assertEqual(pp.call_args.kwargs.get("bump_updated_at"), False)
            self.assertEqual(pkg["context"], {"user_character": "x"})
            self.assertEqual(pkg["turn_log"], [{"turn": 1}])

    def test_empty_label_clears(self):
        with patch("engine.context.load_session") as ml, patch("engine.context.persist_session") as pp:
            ml.return_value = {
                "metadata": {"session_id": "s2", "label": "gone"},
                "context": {},
                "turn_log": [],
            }
            from engine.context import patch_session_metadata

            self.assertTrue(patch_session_metadata("s2", label="   "))
            pkg = pp.call_args[0][0]
            self.assertNotIn("label", pkg["metadata"])

    def test_missing_session(self):
        with patch("engine.context.load_session") as ml, patch("engine.context.persist_session") as pp:
            ml.return_value = None
            from engine.context import patch_session_metadata

            self.assertFalse(patch_session_metadata("nope", label="x"))
            pp.assert_not_called()


if __name__ == "__main__":
    unittest.main()
