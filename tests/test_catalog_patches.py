"""World catalog patches and technique progression display."""

from __future__ import annotations

import json

from engine.catalog_patches import (
    format_technique_id_list,
    merge_technique_patches,
    technique_levels_from_attrs,
)
from engine.catalog_resolve import resolve_techniques_catalog


def test_technique_levels_from_attrs():
    attrs = {
        "technique.smoke-step.level": 3,
        "technique.air-juggle.level": "2",
        "profile.guild_standing": "officer",
    }
    levels = technique_levels_from_attrs(attrs)
    assert levels["smoke-step"] == 3
    assert levels["air-juggle"] == "2"


def test_format_technique_id_list_with_levels():
    text = format_technique_id_list(
        ["smoke-step", "rite-of-unbinding"],
        {"technique.smoke-step.level": 5},
        catalog={
            "smoke-step": {"id": "smoke-step", "name": "Smoke Step"},
            "rite-of-unbinding": {"id": "rite-of-unbinding", "name": "Rite of Unbinding"},
        },
    )
    assert "Smoke Step (Lv 5)" in text
    assert "Rite of Unbinding" in text
    assert "smoke-step" not in text


def test_format_technique_id_list_humanizes_without_catalog():
    text = format_technique_id_list(["defensive-ash-rite"])
    assert text == "Defensive Ash Rite"


def test_merge_technique_patch_applies_at_runtime(tmp_path, monkeypatch):
    from engine import authoring
    from engine import catalog_resolve as cr
    from engine import library_ops as lo

    world = "patchworld"
    lib_dir = tmp_path / "library"
    lib_dir.mkdir()
    wdir = tmp_path / "worlds" / world
    wdir.mkdir(parents=True)
    (wdir / "config.json").write_text(
        json.dumps({"techniques": ["smoke-step"], "mechanics": True}),
        encoding="utf-8",
    )
    (lib_dir / "techniques.json").write_text(
        json.dumps({
            "smoke-step": {
                "id": "smoke-step",
                "name": "Smoke Step",
                "description": "Global description.",
            }
        }),
        encoding="utf-8",
    )
    (wdir / "techniques.json").write_text("{}", encoding="utf-8")

    from engine import catalog_patches as cp
    from engine import library_io as lib_io

    worlds_root = tmp_path / "worlds"
    monkeypatch.setattr(authoring, "WORLDS_DIR", worlds_root)
    monkeypatch.setattr(cr, "WORLDS_DIR", worlds_root)
    monkeypatch.setattr(cp, "WORLDS_DIR", worlds_root)
    monkeypatch.setattr(cr, "TECHNIQUES_FILE", lib_dir / "techniques.json")
    monkeypatch.setattr(lo, "LIBRARY_DIR", lib_dir)
    monkeypatch.setattr(lib_io, "LIBRARY_DIR", lib_dir)
    monkeypatch.setattr(lo, "TECHNIQUES_FILE", lib_dir / "techniques.json")
    monkeypatch.setattr(lib_io, "TECHNIQUES_FILE", lib_dir / "techniques.json")

    merge_technique_patches(world, {
        "smoke-step": {"description": "Patched campaign description."},
    })

    resolved = resolve_techniques_catalog(world)
    assert resolved["smoke-step"]["description"] == "Patched campaign description."

    from engine.state_manager import StateManager

    sm = StateManager(world_name=world, enable_retriever=True)
    hits = sm.retrieve_knowledge("smoke step reposition", ["smoke-step"], top_k=3, max_chars=500)
    titles = [h["title"] for h in hits]
    assert "smoke-step" in titles
    body = sm.techniques.get("smoke-step", "")
    assert "Patched campaign" in body
