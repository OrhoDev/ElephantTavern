import unittest
import os
import json
import shutil
from pathlib import Path
from engine.library_ops import create_technique, list_techniques, delete_technique, ensure_library

class TestLibraryOps(unittest.TestCase):
    def setUp(self):
        # Setup a temporary library directory for testing
        self.test_dir = Path("tests/temp_library")
        self.test_dir.mkdir(parents=True, exist_ok=True)
        
        # Patch library paths (this is tricky without a proper config system, 
        # but we'll try to use env variables or relative paths if code allows)
        # For this test, we assume library_ops uses LIBRARY_DIR defined at module level.
        pass

    def test_technique_lifecycle(self):
        # Basic test of technique creation and deletion
        # Note: This will interact with the real library/ directory unless we mock it.
        # Since I can't easily mock LIBRARY_DIR in library_ops without refactoring it,
        # I'll use a unique name and clean up.
        
        unique_name = "Test Technique " + os.urandom(4).hex()
        entry = create_technique({"name": unique_name, "description": "A test technique"})
        self.assertEqual(entry["name"], unique_name)
        
        # Check it's in the list
        all_t = list_techniques()
        self.assertTrue(any(t["name"] == unique_name for t in all_t))
        
        # Delete it
        delete_technique(entry["id"], force=True)
        
        # Check it's gone
        all_t = list_techniques()
        self.assertFalse(any(t["name"] == unique_name for t in all_t))

if __name__ == "__main__":
    unittest.main()
