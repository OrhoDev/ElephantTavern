"""Ashfall Crossing ships with the app: it has to be whole, and it never edits a copy somebody has."""

from __future__ import annotations

import json
import re

import pytest

from engine import factions as fx
from engine.location.place_facts import current_place_text
from engine.paths import ensure_data_layout, resource_root
from engine.secrets import live_secrets
from engine.studio.world_linter import lint_world
from tests.test_desktop_paths import _demo_install

ROOT = resource_root()  # before a test pretends to be an installed app
WORLD = ROOT / "worlds" / "ashfall_crossing"


def _read(name):
    return json.loads((WORLD / name).read_text(encoding="utf-8"))


def _cards():
    return {
        path.stem: json.loads((ROOT / "library" / "characters" / path.name).read_text(encoding="utf-8"))
        for path in sorted((WORLD / "characters").glob("*.json"))
    }


def _context(scene="Crossing Gate", minutes=22 * 60):
    cards = _cards()
    sm = type("SM", (), {
        "locations": _read("locations.json"), "secrets": _read("secrets.json"), "characters": cards,
        "factions": fx.normalize_factions_list(_read("factions.json")), "config": {}, "world_name": "ashfall_crossing",
    })()
    return {"state_manager": sm, "scene": scene, "chrono": {"minutes": minutes},
            "characters": [dict(card, char_key=cid) for cid, card in cards.items()]}


def test_the_world_check_finds_nothing():
    assert lint_world("ashfall_crossing")["issues"] == []


def test_the_installer_carries_every_card_the_world_links_to():
    listed = set(re.findall(r'"(\w+)\.json",\n', (ROOT / "desktop" / "pyi_common.py").read_text(encoding="utf-8")))
    assert set(_cards()) <= listed
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert all(f"!library/characters/{cid}.json" in ignore for cid in _cards())


def test_every_secret_has_a_holder_and_openings_use_real_people_and_places():
    names = {card["name"] for card in _cards().values()}
    for secret in live_secrets(_context()):
        assert names & set(secret["audiences"]), secret["id"]
        assert len(secret["body"].split()) <= 32, secret["id"]
    places = {row["name"] for row in _read("locations.json")}
    for opening in _read("scenarios.json")["scenarios"]:
        assert opening["location"] in places and set(opening["characters"]) <= names, opening["title"]


@pytest.mark.parametrize("place", [row["name"] for row in _read("locations.json")])
def test_each_place_is_told_whole(place):
    text = current_place_text(_context(place))
    for part in ("House rules:", "It is dark now:", "Ways out:"):
        assert part in text, part
    own = next(line for line in text.splitlines() if line.startswith(f"{place}:"))
    assert "…" not in own and not any("…" in line for line in text.splitlines() if not line.startswith("It is inside"))


def test_nobody_belongs_to_a_room_inside_another_place():
    """Walking into the outer place would bring them on stage: a room counts as the same site."""
    rooms = {row["name"] for row in _read("locations.json") if row["parent"]}
    for path in (WORLD / "characters").glob("*.json"):
        assert json.loads(path.read_text(encoding="utf-8"))["_patch"].get("location") not in rooms, path.stem


def test_public_text_gives_no_secret_away():
    context = _context()
    # The block shows four groups at most, and there are four.
    block = fx.narrator_faction_block(context)
    assert block.count("\n- ") == 4 and "…" not in block
    public = " ".join([block, *(current_place_text(_context(row["name"])) for row in _read("locations.json")),
                       (WORLD / "world.json").read_text(encoding="utf-8"), (WORLD / "world_lore.json").read_text(encoding="utf-8"),
                       (WORLD / "scenarios.json").read_text(encoding="utf-8")]).casefold()
    for told in ("gray sand", "nine days", "staged", "third stall", "forty coin", "cut with ember-salt", "true page", "roake's mark"):
        assert told not in public, told


def _install(monkeypatch, tmp_path):
    data = _demo_install(monkeypatch, tmp_path)
    ensure_data_layout()
    return data, data / "worlds" / "ashfall_crossing", data / "library" / "characters"


def test_an_update_leaves_an_existing_world_its_own_people(monkeypatch, tmp_path):
    data, world, _library = _install(monkeypatch, tmp_path)
    for gone in ("factions.json", "secrets.json", "techniques.json", "characters/pell_dray.json", "characters/mira_ashford.json"):
        (world / gone).unlink()
    ensure_data_layout()
    assert (world / "techniques.json").is_file(), "a missing rules file still comes back"
    assert not (world / "factions.json").exists() and not (world / "secrets.json").exists()
    assert sorted(p.stem for p in (world / "characters").glob("*.json")) == sorted(set(_cards()) - {"pell_dray", "mira_ashford"})


def test_a_fresh_copy_brings_its_cards_into_an_older_library(monkeypatch, tmp_path):
    import shutil

    _data, world, library = _install(monkeypatch, tmp_path)
    shutil.rmtree(world)
    (library / "pell_dray.json").unlink()
    (library / "mira_ashford.json").write_text('{"name": "My Mira"}', encoding="utf-8")
    ensure_data_layout()
    assert (library / "pell_dray.json").is_file() and (world / "secrets.json").is_file()
    assert json.loads((library / "mira_ashford.json").read_text(encoding="utf-8")) == {"name": "My Mira"}
