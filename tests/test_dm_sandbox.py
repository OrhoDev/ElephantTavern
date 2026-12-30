"""
Tests for per-chat character DM sandboxes (`engine/dm_sandbox.py`).

We monkeypatch the worlds folder onto a temp directory so every test starts
with a clean filesystem and never touches the real `worlds/` tree.
"""

from __future__ import annotations

import json

import pytest

from engine import authoring as authoring_mod
from engine import catalog_resolve
from engine import character_storage as cs
from engine import dm_sandbox
from engine.studio import library_manager
from engine.studio import world_authoring


@pytest.fixture
def isolated_worlds(tmp_path, monkeypatch):
    """Point WORLDS_DIR at a temp folder + seed a source world with one character."""
    worlds = tmp_path / "worlds"
    worlds.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(authoring_mod, "WORLDS_DIR", worlds)
    monkeypatch.setattr(catalog_resolve, "WORLDS_DIR", worlds)
    monkeypatch.setattr(cs, "WORLDS_DIR", worlds)
    monkeypatch.setattr(dm_sandbox, "WORLDS_DIR", worlds)
    monkeypatch.setattr(library_manager, "WORLDS_DIR", worlds)
    monkeypatch.setattr(world_authoring, "WORLDS_DIR", worlds)

    # Library file used by load_character is rooted at worlds.parent / "library".
    lib_dir = tmp_path / "library"
    lib_dir.mkdir(parents=True, exist_ok=True)
    lib_path = lib_dir / "characters.json"
    lib_path.write_text(
        json.dumps(
            {
                "guild_officer_kesh": {
                    "name": "Guild Officer Kesh",
                    "personality": "Sharp, blunt, driven.",
                    "speech_style": "Curt and direct.",
                    "base_techniques": ["ash-veil"],
                    "state": {
                        "form": "base",
                        "unlocked_techniques": ["ember-lance"],
                        "relationships": {"Ren Carver": "owes a stall debt"},
                    },
                }
            }
        ),
        encoding="utf-8",
    )

    ashfall_crossing = worlds / "ashfall_crossing"
    ashfall_crossing.mkdir()
    (ashfall_crossing / "config.json").write_text("{}", encoding="utf-8")
    (ashfall_crossing / "characters.json").write_text("{}", encoding="utf-8")
    (ashfall_crossing / "techniques.json").write_text(
        json.dumps(
            {
                "ash-veil": {"description": "Defensive ash-rite shroud."},
                "ember-lance": {"description": "Short-range ash-rite strike."},
                "rite-of-unbinding": {"description": "Not Kesh's - must not follow him."},
            }
        ),
        encoding="utf-8",
    )

    # Standalone library scaffold so list_studio_characters() doesn't fail.
    standalone = worlds / "standalone"
    standalone.mkdir()
    (standalone / "config.json").write_text("{}", encoding="utf-8")
    (standalone / "characters.json").write_text("{}", encoding="utf-8")

    yield worlds


def test_provision_creates_isolated_sandbox(isolated_worlds):
    out = dm_sandbox.provision_dm_sandbox("ashfall_crossing", "guild_officer_kesh")

    wid = out["world_id"]
    assert wid.startswith("dm_") and len(wid) > 3
    assert out["char_key"] == "guild_officer_kesh"
    assert out["target_name"] == "Guild Officer Kesh"

    root = isolated_worlds / wid
    assert (root / "config.json").is_file()
    assert (root / "world.json").is_file()
    assert (root / "characters" / "guild_officer_kesh.json").is_file()
    assert (root / "meta.json").is_file()

    cfg = json.loads((root / "config.json").read_text(encoding="utf-8"))
    assert cfg["mechanics"] is False
    assert cfg["lore"] is True
    assert not str(cfg.get("system_directive") or "").strip()
    assert cfg["narrator_style"] == (
        "Clear, character-focused narrator. "
        "Stay grounded in what has happened in this chat."
    )

    world = json.loads((root / "world.json").read_text(encoding="utf-8"))
    assert world == {"setting": "", "sections": {}}

    forked = json.loads((root / "characters" / "guild_officer_kesh.json").read_text(encoding="utf-8"))
    assert forked.get("is_override") is True
    # The character's own kit travels with them into the sandbox.
    assert forked["base_techniques"] == ["ash-veil"]
    assert forked["state"]["unlocked_techniques"] == ["ember-lance"]
    # Personality survives the fork so the character still feels right.
    assert forked["name"] == "Guild Officer Kesh"

    meta = json.loads((root / "meta.json").read_text(encoding="utf-8"))
    assert meta["chat_mode"] == "character_dm"
    assert meta["forked_from"] == {"world_id": "ashfall_crossing", "char_key": "guild_officer_kesh"}


def test_sandbox_seeds_only_the_characters_own_techniques(isolated_worlds):
    wid = dm_sandbox.provision_dm_sandbox("ashfall_crossing", "guild_officer_kesh")["world_id"]
    root = isolated_worlds / wid

    techs = json.loads((root / "techniques.json").read_text(encoding="utf-8"))
    assert set(techs) == {"ash-veil", "ember-lance"}
    assert "ash-rite shroud" in techs["ash-veil"]["description"]

    cfg = json.loads((root / "config.json").read_text(encoding="utf-8"))
    assert sorted(cfg["techniques"]) == ["ash-veil", "ember-lance"]
    assert cfg["items"] == []


def test_each_provision_gets_a_fresh_sandbox(isolated_worlds):
    a = dm_sandbox.provision_dm_sandbox("ashfall_crossing", "guild_officer_kesh")["world_id"]
    b = dm_sandbox.provision_dm_sandbox("ashfall_crossing", "guild_officer_kesh")["world_id"]
    assert a != b, "Each new chat must get its own sandbox; no lore sharing"

    # Adding lore to A must not show up in B.
    (isolated_worlds / a / "world.json").write_text(
        json.dumps({"setting": "", "sections": {"t1_lore_0": "Kesh broke a vase"}}),
        encoding="utf-8",
    )
    b_world = json.loads((isolated_worlds / b / "world.json").read_text(encoding="utf-8"))
    assert b_world["sections"] == {}


def test_copy_dm_sandbox_is_independent(isolated_worlds):
    parent = dm_sandbox.provision_dm_sandbox("ashfall_crossing", "guild_officer_kesh")["world_id"]
    (isolated_worlds / parent / "world.json").write_text(
        json.dumps({"setting": "", "sections": {"t1_lore_0": "Parent fact"}}),
        encoding="utf-8",
    )

    child = dm_sandbox.copy_dm_sandbox(parent)
    assert child != parent

    child_world = json.loads(
        (isolated_worlds / child / "world.json").read_text(encoding="utf-8")
    )
    assert child_world["sections"] == {"t1_lore_0": "Parent fact"}

    # Writing to the parent after the copy must not leak into the child.
    (isolated_worlds / parent / "world.json").write_text(
        json.dumps(
            {
                "setting": "",
                "sections": {"t1_lore_0": "Parent fact", "t2_lore_0": "Parent only"},
            }
        ),
        encoding="utf-8",
    )
    child_world_after = json.loads(
        (isolated_worlds / child / "world.json").read_text(encoding="utf-8")
    )
    assert "t2_lore_0" not in child_world_after["sections"]


def test_delete_dm_sandbox_removes_folder(isolated_worlds):
    wid = dm_sandbox.provision_dm_sandbox("ashfall_crossing", "guild_officer_kesh")["world_id"]
    assert (isolated_worlds / wid).is_dir()

    assert dm_sandbox.delete_dm_sandbox(wid) is True
    assert not (isolated_worlds / wid).exists()
    assert dm_sandbox.delete_dm_sandbox(wid) is False  # already gone

    # Refuses to touch non-DM worlds.
    assert dm_sandbox.delete_dm_sandbox("ashfall_crossing") is False
    assert (isolated_worlds / "ashfall_crossing").is_dir()


def test_list_world_ids_excludes_dm_sandboxes(isolated_worlds):
    dm_sandbox.provision_dm_sandbox("ashfall_crossing", "guild_officer_kesh")
    dm_sandbox.provision_dm_sandbox("ashfall_crossing", "guild_officer_kesh")

    public = authoring_mod.list_world_ids()
    assert "ashfall_crossing" in public
    assert "standalone" in public
    assert all(not w.startswith("dm_") for w in public), public

    full = authoring_mod.list_world_ids(include_dm_sandboxes=True)
    assert any(w.startswith("dm_") for w in full)


def test_is_dm_sandbox_world_helper():
    assert dm_sandbox.is_dm_sandbox_world("dm_abc123")
    assert dm_sandbox.is_dm_sandbox_world("DM_ABC")  # case-insensitive
    assert not dm_sandbox.is_dm_sandbox_world("ashfall_crossing")
    assert not dm_sandbox.is_dm_sandbox_world("")
    assert not dm_sandbox.is_dm_sandbox_world(None)


def test_is_character_dm_session_helper():
    assert dm_sandbox.is_character_dm_session({"chat_mode": "character_dm"})
    assert not dm_sandbox.is_character_dm_session({"chat_mode": "world"})
    assert not dm_sandbox.is_character_dm_session({})


def test_promote_sandbox_lore_appends_world_json(isolated_worlds, monkeypatch):
    wid = dm_sandbox.provision_dm_sandbox("ashfall_crossing", "guild_officer_kesh")["world_id"]

    # Skip NCE recompile in tests; it depends on the broader card_ingestor setup.
    import engine.card_ingestor as ci

    monkeypatch.setattr(ci, "_recompile_nce_index", lambda *_a, **_kw: None)

    ctx = {
        "chat_mode": "character_dm",
        "sandbox_world_id": wid,
        "turn_count": 4,
    }
    extractions = [
        {"type": "milestone", "content": "Kesh opened up about her sister", "confidence": 0.9},
        {
            "type": "relation",
            "subject": "Rival",
            "predicate": "attacked",
            "object": "village",
            "confidence": 0.95,
            "flag": "firewalled",
        },
        # Below the confidence threshold - must be ignored.
        {"type": "milestone", "content": "Maybe she liked the tea", "confidence": 0.4},
    ]
    out = dm_sandbox.maybe_promote_sandbox_lore(ctx, extractions)
    assert out["promoted"] == 1
    assert out["turn"] == 4

    world = json.loads(
        (isolated_worlds / wid / "world.json").read_text(encoding="utf-8")
    )
    sections = world["sections"]
    assert any("Kesh opened up" in v for v in sections.values())
    assert not any("Rival" in v and "attacked" in v for v in sections.values())
    # Low-confidence extraction must not have leaked in.
    assert not any("liked the tea" in v for v in sections.values())


def test_lore_from_undone_turns_is_forgotten(isolated_worlds, monkeypatch):
    prov = dm_sandbox.provision_dm_sandbox("ashfall_crossing", "guild_officer_kesh")
    wid = prov["world_id"]
    monkeypatch.setattr("engine.card_ingestor._recompile_nce_index", lambda _w: None)
    ctx = {"chat_mode": "character_dm", "sandbox_world_id": wid, "turn_count": 0}
    world = dm_sandbox.sandbox_path(wid) / "world.json"
    written = json.loads(world.read_text(encoding="utf-8")).get("sections") or {}
    for turn in (1, 2, 10):
        ctx["turn_count"] = turn
        rows = [{"type": "milestone", "content": f"beat {turn}", "confidence": 0.9}]
        assert dm_sandbox.maybe_promote_sandbox_lore(ctx, rows)["promoted"] == 1

    assert dm_sandbox.drop_sandbox_lore(ctx, from_turn=2) == 2
    left = json.loads(world.read_text(encoding="utf-8"))["sections"]
    assert {k: left[k] for k in written} == written
    assert [v for k, v in left.items() if k not in written] == ["t1: beat 1"]


def test_promote_sandbox_lore_skips_non_dm_context(isolated_worlds):
    out = dm_sandbox.maybe_promote_sandbox_lore(
        {"chat_mode": "world", "sandbox_world_id": "dm_abc"},
        [{"type": "milestone", "content": "x", "confidence": 0.99}],
    )
    assert out == {"skipped": True, "reason": "not_character_dm"}


def test_mint_sandbox_location_once_never_writes_source(isolated_worlds, tmp_path, monkeypatch):
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "mem.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    from engine.memory_store import ensure_schema
    from engine.studio.world_authoring import load_locations, save_locations

    ensure_schema()
    save_locations("ashfall_crossing", [{"id": "caldera_rim", "name": "Caldera Rim"}])
    info = dm_sandbox.provision_dm_sandbox("ashfall_crossing", "guild_officer_kesh")
    wid = info["world_id"]
    ctx = {
        "chat_mode": "character_dm",
        "sandbox_world_id": wid,
        "source_world_id": "ashfall_crossing",
        "target_world_id": "ashfall_crossing",
    }
    first = dm_sandbox.maybe_mint_sandbox_location(ctx, "The alley")
    assert first.get("minted") is True
    assert first.get("world_id") == wid
    second = dm_sandbox.maybe_mint_sandbox_location(ctx, "The alley")
    assert second.get("minted") is False
    assert second.get("reason") == "duplicate"
    sandbox_locs = load_locations(wid)
    assert any(str(r.get("name") or "") == "The alley" for r in sandbox_locs)
    source_locs = load_locations("ashfall_crossing")
    assert any(str(r.get("name") or "") == "Caldera Rim" for r in source_locs)
    assert all(str(r.get("name") or "") != "The alley" for r in source_locs)


def test_mint_sandbox_location_skips_world_play(isolated_worlds):
    out = dm_sandbox.maybe_mint_sandbox_location(
        {"chat_mode": "world", "sandbox_world_id": "dm_abc123abc123", "source_world_id": "ashfall_crossing"},
        "Hall",
    )
    assert out.get("skipped") is True
    assert out.get("reason") == "not_character_dm"


def test_analyst_firewall_blocks_third_party_create(isolated_worlds):
    """
    The analyst firewall must keep DM sandboxes from registering new entities
    for anyone besides the player and the target NPC. Third-party relations
    are flagged for lore promotion instead of committed to the entity graph.
    """
    from engine.analyst import _build_dm_firewall, _firewall_blocks

    ctx = {
        "chat_mode": "character_dm",
        "target_character_name": "Guild Officer Kesh",
        "user_character_label": "You",
        "user_character": "you",
    }
    allowed = _build_dm_firewall(ctx)
    assert allowed is not None

    # Player + target are allowed. A token of the allowlisted name matches
    # ("Kesh" vs "Guild Officer Kesh"); a longer label that only contains it does not.
    assert not _firewall_blocks("Kesh", allowed)
    assert not _firewall_blocks("you", allowed)
    assert not _firewall_blocks("You", allowed)

    # Third parties are blocked.
    assert _firewall_blocks("Rival", allowed)
    assert _firewall_blocks("Mira Ashford", allowed)

    # Off-mode: firewall returns None (passes everything through).
    assert _build_dm_firewall({"chat_mode": "world"}) is None


def test_dm_firewall_allows_scene_places_not_extra_people():
    from engine.analyst import (
        _build_dm_firewall,
        _firewall_blocks,
        _firewall_blocks_extra_character,
    )

    ctx = {
        "chat_mode": "character_dm",
        "target_character_name": "Nyx",
        "user_character_label": "Jordan",
        "user_character": "jordan",
        "scene": "Alley",
        "characters": [{"name": "Nyx"}, {"name": "Jordan", "is_player": True}],
    }
    allowed = _build_dm_firewall(ctx)
    assert allowed is not None
    assert not _firewall_blocks("Alley", allowed)
    assert _firewall_blocks("Rival", allowed)
    assert _firewall_blocks("Jordan Reed's Nemesis", {"jordan reed"}) is True
    assert _firewall_blocks("Jordan Reed", {"jordan reed"}) is False
    assert _firewall_blocks("JORDAN REED", {"jordan reed"}) is False
    assert _firewall_blocks("Jordan Reederson", {"jordan reed"}) is True
    places = {"crossing gate", "alley"}
    assert not _firewall_blocks_extra_character("Crossing Gate", allowed, place_names=places)
    assert _firewall_blocks_extra_character("Rival", allowed, place_names=places)


def test_character_dm_milestone_keeps_place_names():
    """Story beats that name a place still commit; extra people stay firewalled."""
    from engine.analyst import execute_analyst_pipeline

    def _ask(prompt: str, _system: str = "", **_kwargs):
        p = prompt.lower()
        if "determine if this message changes" in p:
            return json.dumps({"state_relevant": True, "confidence": 0.99, "categories": ["milestone"]}), 0, 0, ""
        if "extract durable world-state deltas" in p:
            return json.dumps(
                {
                    "changes": [
                        {
                            "type": "milestone",
                            "content": "They left the alley for Crossing Gate.",
                            "confidence": 0.95,
                        }
                    ]
                }
            ), 0, 0, ""
        return json.dumps({"status": "clean"}), 0, 0, ""

    ctx = {
        "memory_session_id": "dm-story-sess",
        "turn_count": 4,
        "scene": "Alley",
        "characters": [{"name": "Nyx"}, {"name": "Jordan", "is_player": True}],
        "chat_mode": "character_dm",
        "target_character_name": "Nyx",
        "target_character_id": "nyx",
        "user_character_label": "Jordan",
        "user_character": "jordan",
        "sandbox_world_id": "dm_storytest",
    }
    out = execute_analyst_pipeline(
        "We leave the alley and walk toward Crossing Gate.",
        ctx,
        _ask,
        persist_changes=False,
    )
    committed = [e for e in (out.get("extractions") or []) if e.get("committed")]
    assert committed
    assert committed[0].get("type") == "milestone"
    assert "Crossing Gate" in str(committed[0].get("content") or "")
    assert committed[0].get("flag") != "firewalled"


def test_a_talk_chat_knows_whom_the_character_answers_to(isolated_worlds):
    from engine.factions import intent_faction_line, narrator_faction_block
    from engine.state_manager import StateManager
    from engine.studio.world_authoring import save_factions, save_secrets

    body = "The Guild sank the convoy itself."
    save_secrets("ashfall_crossing", [{"id": "convoy", "body": body, "audiences": ["Mira Ashford"]}])
    save_factions("ashfall_crossing", [
        {"name": "Ash Guild", "description": f"Runs the gate. {body}", "goals": "Keep every road under its seal",
         "members": ["guild_officer_kesh", "Mira Ashford", "{{user}}"], "enemies": ["rim_runners"]},
        {"id": "rim_runners", "name": "Rim Runners", "description": "They dodge the toll.", "members": ["Pell Dray"]},
        {"name": "Cinder Church", "description": "Healers.", "enemies": ["Ash Guild"]},
        {"name": "Salt Choir", "description": "Nobody here has heard of them.", "allies": ["Cinder Church"]},
    ])
    wid = dm_sandbox.provision_dm_sandbox("ashfall_crossing", "guild_officer_kesh")["world_id"]
    sm = StateManager(wid)
    kesh = {**sm.characters["guild_officer_kesh"], "character_id": "guild_officer_kesh"}
    ctx = {"state_manager": sm, "chat_mode": "character_dm", "characters": [kesh]}
    block = narrator_faction_block(ctx)
    assert "Ash Guild: Runs the gate. Wants: Keep every road under its seal. Against Rim Runners." in block
    assert "Cinder Church counts them an enemy." in block
    assert "Here: Guild Officer Kesh. Not here: Mira Ashford." in block
    assert "Against Rim Runners." in intent_faction_line(ctx, kesh)
    assert [f["name"] for f in sm.factions] == ["Ash Guild", "Rim Runners", "Cinder Church"]
    assert body not in json.dumps(sm.factions) and "secret" not in block.lower()

    save_factions("ashfall_crossing", [])
    assert narrator_faction_block(ctx) == block, "the chat has its own copy"
    other = dm_sandbox.provision_dm_sandbox("ashfall_crossing", "guild_officer_kesh")["world_id"]
    assert StateManager(other).factions == []
