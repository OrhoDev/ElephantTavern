"""Library technique create/list/delete lifecycle against the real library directory."""

import os

from engine.library_ops import create_technique, delete_technique, list_techniques


def test_technique_lifecycle():
    # Unique name: this hits the real library/ directory.
    unique_name = "Test Technique " + os.urandom(4).hex()
    entry = create_technique({"name": unique_name, "description": "A test technique"})
    assert entry["name"] == unique_name

    all_t = list_techniques()
    assert any(t["name"] == unique_name for t in all_t)

    delete_technique(entry["id"], force=True)

    all_t = list_techniques()
    assert not any(t["name"] == unique_name for t in all_t)
