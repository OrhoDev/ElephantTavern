"""Point authoring / import modules at a temp worlds root."""

from __future__ import annotations


def patch_worlds_dir(monkeypatch, worlds_root):
    for mod in (
        "engine.authoring",
        "engine.card_ingestor",
        "engine.character_storage",
        "engine.studio.world_authoring",
        "engine.studio.studio_character_import",
        "engine.studio.library_manager",
        "engine.studio.media_manager",
        "engine.dm_sandbox",
        "engine.catalog_resolve",
    ):
        monkeypatch.setattr(f"{mod}.WORLDS_DIR", worlds_root)


_patch_worlds_dir = patch_worlds_dir
