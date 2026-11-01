"""Obsidian vault folder becomes NCE lore entries."""

from __future__ import annotations

import json

from engine.importing.obsidian_vault import import_obsidian_vault, scan_obsidian_vault


def test_obsidian_scan_reads_wikilinks_and_skips_obsidian_dir(tmp_path):
    vault = tmp_path / "vault"
    (vault / ".obsidian").mkdir(parents=True)
    (vault / ".obsidian" / "hidden.md").write_text("do not import", encoding="utf-8")
    (vault / "Ice King.md").write_text(
        "---\naliases: [Simon Petrikov]\ntags:\n  - royalty\n---\n"
        "Kidnaps princesses. See [[Fionna]].\n",
        encoding="utf-8",
    )
    preview = scan_obsidian_vault(str(vault))
    assert preview["counts"]["notes"] == 1
    assert preview["notes"][0]["title"] == "Ice King"


def test_obsidian_import_writes_lorebook(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    world = worlds / "ashfall"
    world.mkdir(parents=True)
    monkeypatch.setattr("engine.authoring.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.importing.card_ingestor.WORLDS_DIR", worlds)
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "Gate.md").write_text(
        "---\naliases: [Crossing Gate]\n---\nJordan waits at the gate.\n",
        encoding="utf-8",
    )
    out = import_obsidian_vault(str(vault), world_id="ashfall")
    assert out["counts"]["notes"] == 1
    lore = json.loads((world / "lorebooks" / "obsidian.json").read_text(encoding="utf-8"))
    entry = lore["entries"][0]
    assert "Jordan waits" in entry["content"]
    keys = [k.lower() for k in entry["keys"]]
    assert "gate" in keys
    assert "crossing gate" in keys
