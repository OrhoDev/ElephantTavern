"""Studio world JSON import helpers (frontend parity via duplicated logic tests)."""

import json

import pytest

# Mirror frontend module paths for any future Python port; test JS helpers via subprocess if needed.
# For now validate the patch merge contract used by WorldEditor draft saves.


def test_merge_patch_entries_shape():
    from engine.catalog_patches import merge_technique_patches

    world_id = "patch_test_world"
    from engine.authoring import WORLDS_DIR

    root = WORLDS_DIR / world_id
    root.mkdir(parents=True, exist_ok=True)
    (root / "config.json").write_text(json.dumps({"world_name": "Patch Test"}), encoding="utf-8")

    out = merge_technique_patches(world_id, {"smoke-step": {"description": "Override prose."}})
    assert "smoke-step" in out["merged"]
    patches = json.loads((root / "techniques.json").read_text(encoding="utf-8"))
    assert patches["smoke-step"]["description"] == "Override prose."

    # cleanup
    import shutil

    shutil.rmtree(root, ignore_errors=True)
