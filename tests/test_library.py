import unittest
import os
import json
import shutil
from pathlib import Path
from engine.library_ops import create_technique, list_techniques, delete_technique, ensure_library

class TestLibraryOps(unittest.TestCase):
    def setUp(self):
        self.test_dir = Path("tests/temp_library")
        self.test_dir.mkdir(parents=True, exist_ok=True)

    def test_technique_lifecycle(self):
        # Unique name: this hits the real library/ directory.
        unique_name = "Test Technique " + os.urandom(4).hex()
        entry = create_technique({"name": unique_name, "description": "A test technique"})
        self.assertEqual(entry["name"], unique_name)

        all_t = list_techniques()
        self.assertTrue(any(t["name"] == unique_name for t in all_t))

        delete_technique(entry["id"], force=True)

        all_t = list_techniques()
        self.assertFalse(any(t["name"] == unique_name for t in all_t))

if __name__ == "__main__":
    unittest.main()
