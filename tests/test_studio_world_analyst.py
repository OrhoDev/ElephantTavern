"""Unit tests for studio world analyst coercion (no live LLM)."""

import json

from engine.catalog_text import ensure_root_description
from engine.studio.studio_analyst import (
    PRESET_LORE_SECTION_KEYS,
    _coerce_lore_sections,
    _coerce_suggested_items_list,
    _coerce_suggested_techniques_list,
    _coerce_world_draft,
    _fallback_world_lore_sections,
    run_world_analyst,
)


def test_coerce_world_draft_from_nested_object():
    parsed = {
        "world_draft": {
            "intro_message": "Welcome to Toronto.",
            "system_directive": "Simulate arcade combat.",
            "narrator_style": "Snappy comic-book kinetic.",
            "forbidden_words": ["magic", "mana"],
            "terminology": {
                "magic_system": "Video Game Physics",
                "ultimate_move": "Special Attack",
                "energy": "Willpower",
            },
            "mechanics": True,
            "lore": True,
            "system_math": {
                "health_stat": "HP",
                "energy_stat": "Willpower",
                "ability_tiers": [
                    {"name": "Basic Move", "triggers": "strike, block", "cost": 5, "cooldown": 0},
                ],
            },
        }
    }
    draft = _coerce_world_draft(parsed)
    assert draft["intro_message"] == "Welcome to Toronto."
    assert draft["system_directive"] == "Simulate arcade combat."
    assert draft["terminology"]["energy"] == "Willpower"
    assert draft["forbidden_words"] == ["magic", "mana"]
    assert draft["system_math"]["ability_tiers"][0]["triggers"] == ["strike", "block"]


def test_coerce_lore_sections_keeps_preset_keys_only():
    parsed = {
        "lore_sections": [
            {"key": "setting", "text": "Toronto mid-2000s."},
            {"key": "factions", "text": "The League and the bands."},
            {"key": "custom_psyche", "text": "Psychological manipulation."},
        ]
    }
    rows = _coerce_lore_sections(parsed)
    assert [row["key"] for row in rows] == ["setting", "factions"]


def test_coerce_lore_sections_fallback_from_chunks():
    parsed = {"lore_chunks": ["Paragraph one.", "Paragraph two."]}
    rows = _coerce_lore_sections(parsed)
    assert rows[0]["key"] == "setting"
    assert rows[1]["key"] == "factions"


def test_run_world_analyst_tier_c_returns_empty_structure(monkeypatch):
    monkeypatch.setattr("engine.studio.studio_analyst.resolve_studio_tier", lambda _=None: "C")
    out = run_world_analyst("some prose", "test_world")
    assert out["world_draft"] == {}
    assert out["lore_sections"] == []


def test_run_world_analyst_allows_missing_world_id(monkeypatch):
    """Architect may run before the world folder exists."""
    monkeypatch.setattr("engine.studio.studio_analyst.resolve_studio_tier", lambda _=None: "C")
    out = run_world_analyst("Frieren wiki prose about elven mages.", None)
    assert out["world_draft"] == {}
    assert isinstance(out["lore_sections"], list)


def test_fallback_world_lore_sections_splits_paragraphs():
    seed = "First paragraph about the city.\n\nSecond paragraph about factions."
    rows = _fallback_world_lore_sections(seed)
    assert rows[0]["key"] == "setting"
    assert rows[1]["key"] == "factions"
    assert "city" in rows[0]["text"].lower()


def test_run_world_analyst_converts_locations_and_characters(monkeypatch):
    from engine.studio.studio_analyst import _coerce_suggested_characters, _coerce_suggested_locations

    payload = {
        "suggested_locations": [
            {"name": "Himmel's Hometown", "parent": "", "description": "A quiet village."},
        ],
        "lore_sections": [
            {"key": "locations", "text": "Äußerst — the northern magic city."},
        ],
        "suggested_characters": [
            {
                "name": "Frieren",
                "appearance": "Slight elf with long white hair.",
                "personality": "Quiet, curious about humans.",
                "speaking_style": "Flat, a little late to the feeling.",
                "background": "An elf mage who outlived the hero party.",
            },
        ],
    }
    places = _coerce_suggested_locations(payload)
    people = _coerce_suggested_characters(payload["suggested_characters"])
    assert {row["name"] for row in places} >= {"Himmel's Hometown", "Äußerst"}
    assert people[0]["name"] == "Frieren"
    assert "wiki" not in people[0]["background"].lower()
    assert len(people[0]["background"]) < 400


def test_schema_fields_drop_wiki_publication_labels():
    from engine.studio.studio_analyst import _coerce_schema_fields

    rows = _coerce_schema_fields([
        {"name": "Genre", "type": "text", "values": []},
        {"name": "Publisher", "type": "text", "values": []},
        {"name": "Developer", "type": "text", "values": []},
        {"name": "Edition", "type": "text", "values": []},
        {"name": "S.P.E.C.I.A.L.", "type": "text", "values": []},
    ])
    assert [row["name"] for row in rows] == ["S.P.E.C.I.A.L."]
    from engine.studio.studio_analyst import _ground_world_package

    pages = [{
        "title": "Zoltraak",
        "text": "Zoltraak is the offensive spell Frieren uses.",
        "url": "https://frieren.fandom.com/wiki/Zoltraak",
    }]
    package = {
        "world_draft": {
            "suggested_world_name": "Eldoria",
            "intro_message": "",
            "system_directive": "",
            "narrator_style": "",
        },
        "lore_sections": [{
            "key": "setting",
            "text": "Mages cast Arcane Pulse during the Era Meteor Shower.",
        }],
        "lore_chunks": [],
        "suggested_schema_fields": [],
        "suggested_techniques": [{"name": "Eternal Echo"}, {"name": "Zoltraak"}],
        "suggested_items": [{"name": "Aureole Relic"}],
        "suggested_locations": [],
        "suggested_characters": [],
    }
    out = _ground_world_package(package, pages)
    assert [row["name"] for row in out["suggested_techniques"]] == ["Zoltraak"]
    assert out["suggested_items"] == []
    assert out["lore_sections"] == []
    assert out["world_draft"]["suggested_world_name"] == ""
    kept = _ground_world_package(
        {
            "world_draft": {},
            "lore_sections": [{"key": "setting", "text": "Frieren uses Zoltraak."}],
            "lore_chunks": [],
            "suggested_schema_fields": [],
            "suggested_techniques": [],
            "suggested_items": [],
            "suggested_locations": [],
            "suggested_characters": [],
        },
        pages,
    )
    assert kept["lore_sections"] == [{"key": "setting", "text": "Frieren uses Zoltraak."}]


def test_ground_world_package_clears_cross_page_claims_and_categories():
    from engine.studio.studio_analyst import _ground_world_package

    pages = [
        {
            "title": "Papa Khan Armor",
            "text": "Papa Khan Armor is worn by the leader of the Great Khans.",
            "url": "https://fallout.fandom.com/wiki/Papa_Khan_armor",
        },
        {
            "title": "Vault 101",
            "text": "Vault 101 is a sealed vault in the Capital Wasteland.",
            "url": "https://fallout.fandom.com/wiki/Vault_101",
        },
        {
            "title": "Logan's Loophole",
            "text": "Logan's Loophole halves the level cap and makes chems permanent.",
            "url": "https://fallout.fandom.com/wiki/Logan%27s_Loophole",
        },
        {
            "title": "ED-E",
            "text": "ED-E is an eyebot companion found in Primm.",
            "url": "https://fallout.fandom.com/wiki/ED-E",
        },
        {
            "title": "Apparel",
            "text": "Apparel is the clothing category in the inventory.",
            "url": "https://fallout.fandom.com/wiki/Apparel",
        },
    ]
    package = {
        "world_draft": {
            "suggested_world_name": "",
            "intro_message": "Welcome to the Wastes, a land scarred by fire and ruled by factions.",
            "system_directive": "You are a world builder extracting lore from Fallout.",
            "narrator_style": "",
        },
        "lore_sections": [{
            "key": "factions",
            "text": "Papa Khan Armor is worn by the leader of the Great Khans. The prototype build used a different sign.",
        }],
        "lore_chunks": [],
        "suggested_schema_fields": [],
        "suggested_techniques": [{
            "name": "Logan's Loophole",
            "description": "Exploit that reduces the level cap.",
            "cost": "Perk slot",
            "root_concept": "",
            "mechanism": "",
            "output": "",
            "limitation": "",
            "requirements": "",
        }],
        "suggested_items": [
            {
                "name": "Papa Khan Armor",
                "description": "A sturdy set of armor from Vault 101, still usable.",
                "slot": "Body",
                "prompt_blurb": "",
                "effects": "",
            },
            {"name": "Apparel", "description": "Clothing that modifies skills.", "slot": "armor"},
            {
                "name": "ED-E",
                "description": "ED-E is an eyebot companion found in Primm.",
                "slot": "companion",
                "prompt_blurb": "",
                "effects": "",
            },
        ],
        "suggested_locations": [],
        "suggested_characters": [],
    }
    out = _ground_world_package(package, pages)
    armor = next(row for row in out["suggested_items"] if row["name"] == "Papa Khan Armor")
    assert "Vault 101" not in armor["description"]
    assert all(row["name"] != "Apparel" for row in out["suggested_items"])
    assert all(row["name"] != "ED-E" for row in out["suggested_items"])
    ede = next(row for row in out["suggested_characters"] if row["name"] == "ED-E")
    assert "Primm" in ede["background"]
    loophole = out["suggested_techniques"][0]
    assert loophole["name"] == "Logan's Loophole"
    assert loophole["description"] == ""
    assert loophole["cost"] == ""
    assert armor["description"] == ""
    assert armor["prompt_blurb"] == ""
    assert out["world_draft"]["intro_message"] == ""
    assert out["world_draft"]["system_directive"] == ""
    assert "prototype" not in out["lore_sections"][0]["text"]
    assert "Great Khans" in out["lore_sections"][0]["text"]


def test_dedupe_location_names_prefers_longer_place():
    from engine.studio.studio_analyst import _dedupe_location_names

    rows = [
        {"name": "New Vegas", "parent": "Mojave Desert", "description": ""},
        {"name": "New Vegas Strip", "parent": "Wasteland", "description": ""},
        {"name": "Vault", "parent": "Commonwealth", "description": ""},
        {"name": "Vault City", "parent": "Wasteland", "description": ""},
    ]
    names = [row["name"] for row in _dedupe_location_names(rows)]
    assert "New Vegas Strip" in names
    assert "New Vegas" not in names
    assert "Vault City" in names
    assert "Vault" not in names


def test_collapse_physics_lore_sections():
    from engine.studio.studio_analyst import _collapse_physics_lore_sections

    sections = [
        {"key": "setting", "text": "Wasteland."},
        {"key": "physics", "text": "Radiation rules."},
        {"key": "combat", "text": "Gunplay."},
        {"key": "physics_and_combat", "text": "Combined."},
    ]
    keys = [row["key"] for row in _collapse_physics_lore_sections(sections)]
    assert keys == ["setting", "physics_and_combat"]


def test_coerce_schema_fields_dedupes_by_name():
    from engine.studio.studio_analyst import _coerce_schema_fields

    raw = [
        {"name": "Faction", "type": "text", "values": []},
        {"name": "faction", "type": "text", "values": []},
        {"name": "Location", "type": "text", "values": []},
    ]
    assert len(_coerce_schema_fields(raw)) == 2


def test_merge_world_packages_dedupes_schema_fields():
    from engine.studio.studio_analyst import _merge_world_packages

    merged = _merge_world_packages([
        {"suggested_schema_fields": [{"name": "Faction", "type": "text", "values": []}]},
        {"suggested_schema_fields": [{"name": "Faction", "type": "enum", "values": ["NCR"]}]},
    ])
    assert len(merged["suggested_schema_fields"]) == 1


def test_seed_author_guidance_keeps_notes_beside_url():
    from engine.studio.studio_analyst import _seed_author_guidance

    seed = (
        "https://fallout.fandom.com/wiki/Fallout_Wiki\n"
        "Focus on the timeframe of Fallout 3 and New Vegas"
    )
    assert _seed_author_guidance(seed) == "Focus on the timeframe of Fallout 3 and New Vegas"
    assert _seed_author_guidance("https://example.com/wiki/Only") == ""


def test_run_world_analyst_passes_author_guidance_with_crawl(monkeypatch):
    monkeypatch.setattr("engine.studio.studio_analyst.resolve_studio_tier", lambda *_a, **_k: "A")
    seen_crawl = {}

    def fake_crawl(url, on_progress=None, guidance=""):
        seen_crawl["guidance"] = guidance
        return {
            "ok": True,
            "error": "",
            "pages": [{
                "title": "Fallout Wiki",
                "text": "Fallout 3 and New Vegas are set in the Capital Wasteland and Mojave. " * 8,
                "url": url,
            }],
        }

    monkeypatch.setattr("engine.studio.seed_fetch.crawl_url", fake_crawl)
    seen = {}

    def fake_ask(system, user, **_k):
        seen["user"] = user
        return json.dumps({
            "world_draft": {
                "suggested_world_name": "",
                "intro_message": "",
                "system_directive": "",
                "narrator_style": "",
                "forbidden_words": [],
                "terminology": {"magic_system": "", "ultimate_move": "", "energy": ""},
                "mechanics": True,
                "lore": True,
                "system_math": {
                    "health_stat": "HP",
                    "energy_stat": "Energy",
                    "base_max_health": 100,
                    "base_max_energy": 100,
                    "ability_tiers": [],
                },
            },
            "lore_sections": [],
            "suggested_schema_fields": [],
            "suggested_techniques": [],
            "suggested_items": [],
            "suggested_locations": [],
            "suggested_characters": [],
        })

    monkeypatch.setattr("engine.studio.studio_analyst._ask_architect", fake_ask)
    run_world_analyst(
        "https://fallout.fandom.com/wiki/Fallout_Wiki\nFocus on the timeframe of Fallout 3 and New Vegas",
        "test_world",
    )
    assert "AUTHOR GUIDANCE" in seen["user"]
    assert "Fallout 3 and New Vegas" in seen["user"]
    assert "SOURCE MATERIAL" in seen["user"]
    assert seen_crawl["guidance"] == "Focus on the timeframe of Fallout 3 and New Vegas"


def test_run_world_analyst_drops_techniques_absent_from_crawl(monkeypatch):
    monkeypatch.setattr("engine.studio.studio_analyst.resolve_studio_tier", lambda *_a, **_k: "A")
    monkeypatch.setattr(
        "engine.studio.seed_fetch.crawl_url",
        lambda url, **_kwargs: {
            "ok": True,
            "error": "",
            "pages": [{
                "title": "Forests",
                "text": "The northern forests are cold and quiet for most of the year.",
                "url": url,
            }],
        },
    )

    def fake_ask(*_a, **_k):
        return json.dumps({
            "world_draft": {
                "suggested_world_name": "",
                "intro_message": "",
                "system_directive": "",
                "narrator_style": "",
                "forbidden_words": [],
                "terminology": {"magic_system": "", "ultimate_move": "", "energy": ""},
                "mechanics": True,
                "lore": True,
                "system_math": {
                    "health_stat": "HP",
                    "energy_stat": "Energy",
                    "base_max_health": 100,
                    "base_max_energy": 100,
                    "ability_tiers": [],
                },
            },
            "lore_sections": [],
            "suggested_schema_fields": [],
            "suggested_techniques": [{
                "name": "Eternal Echo",
                "description": "A made-up wave.",
                "root_concept": "Echo",
                "mechanism": "Pulse",
                "output": "Wave",
                "limitation": "None",
                "cost": "30",
                "requirements": "None",
            }],
            "suggested_items": [],
            "suggested_locations": [],
            "suggested_characters": [],
        })

    monkeypatch.setattr("engine.studio.studio_analyst._ask_architect", fake_ask)
    out = run_world_analyst("https://frieren.fandom.com/wiki/Frieren_Wiki", "test_world")
    assert out["suggested_techniques"] == []


def test_run_world_analyst_does_not_paste_fetched_article_into_lore(monkeypatch):
    monkeypatch.setattr("engine.studio.studio_analyst.resolve_studio_tier", lambda *_a, **_k: "A")
    monkeypatch.setattr("engine.studio.studio_analyst._ask_architect", lambda *_a, **_k: "not json")
    article = "Frieren is an elven mage who traveled with the hero party. " * 80
    out = run_world_analyst(article, "test_world")
    assert out["world_draft"] == {}
    assert out["lore_sections"] == []
    assert out["suggested_locations"] == []
    assert out["suggested_characters"] == []


def test_coerce_lore_sections_drops_non_preset_keys():
    rows = _coerce_lore_sections({
        "lore_sections": [
            {"key": "setting", "text": "The continent after the Demon King."},
            {"key": "frierenappearance", "text": "Silver hair."},
            {"key": "heroparty", "text": "Himmel, Heiter, Eisen, Frieren."},
        ],
    })
    assert [row["key"] for row in rows] == ["setting"]


def test_run_world_analyst_uses_seed_fallback_when_llm_unparseable(monkeypatch):
    monkeypatch.setattr("engine.studio.studio_analyst.resolve_studio_tier", lambda _=None: "A")
    monkeypatch.setattr("engine.studio.studio_analyst._ask_architect", lambda *_a, **_k: "not json")
    seed = "Neon City\n\nA sprawling cyberpunk metropolis ruled by megacorps."
    out = run_world_analyst(seed, "test_world")
    assert out["world_draft"]["intro_message"]
    assert out["world_draft"]["system_directive"]
    assert len(out["lore_sections"]) >= 1
    assert out["lore_sections"][0]["key"] == "setting"


SCOTT_PILGRIM_MOCK_JSON = {
    "world_draft": {
        "suggested_world_name": "Toronto Arcade",
        "intro_message": "Welcome to Toronto - where indie rock and boss fights share the same slushy streets.",
        "system_directive": "Simulate video-game-logic combat with visible stats, non-lethal defeats, coin drops, and emotional power-ups.",
        "narrator_style": "Snappy, comic-book kinetic with arcade SFX and dry humor.",
        "forbidden_words": ["magic", "mana", "spellcasting"],
        "terminology": {
            "magic_system": "Video Game Physics",
            "ultimate_move": "Special Attack",
            "energy": "Willpower",
        },
        "mechanics": True,
        "lore": True,
        "system_math": {
            "health_stat": "HP",
            "energy_stat": "Willpower",
            "ability_tiers": [
                {"name": "Basic Move", "triggers": ["strike", "block"], "cost": 5, "cooldown": 0},
                {"name": "Special Attack", "triggers": ["glowing sword", "The Glow"], "cost": 40, "cooldown": 3},
            ],
        },
    },
    "lore_sections": [
        {"key": "setting", "text": "Mid-2000s Toronto indie scene."},
        {"key": "factions", "text": "Sex Bob-omb, Clash at Demonhead, League of Evil Exes."},
        {"key": "physics_and_combat", "text": "Combat drops Canadian coins; defeats are non-lethal."},
        {"key": "locations", "text": "Mapleview Mall and the Chaos Theatre."},
    ],
    "suggested_schema_fields": [
        {"name": "level", "type": "number", "values": []},
        {"name": "band_affiliation", "type": "text", "values": []},
    ],
    "suggested_techniques": [{"name": "The Glow", "description": "Locks target in apathy."}],
    "suggested_items": [{"name": "Canadian Coin", "description": "Dropped after defeats."}],
}


def test_scott_pilgrim_mock_coerces_full_package():
    draft = _coerce_world_draft(SCOTT_PILGRIM_MOCK_JSON)
    sections = _coerce_lore_sections(SCOTT_PILGRIM_MOCK_JSON)
    assert draft["terminology"]["magic_system"] == "Video Game Physics"
    assert draft["suggested_world_name"] == "Toronto Arcade"
    assert "magic" in draft["forbidden_words"]
    assert len(draft["system_math"]["ability_tiers"]) == 2
    # `locations` is structured data (locations.json), never a prose lore section.
    assert {s["key"] for s in sections} >= {"setting", "factions"}
    assert "locations" not in {s["key"] for s in sections}


def test_coerce_suggested_techniques_accepts_strings():
    rows = _coerce_suggested_techniques_list(["Ember Lance", "ember lance"])
    assert len(rows) == 1
    assert rows[0]["name"] == "Ember Lance"


def test_coerce_suggested_techniques_preserves_full_schema():
    rows = _coerce_suggested_techniques_list([
        {
            "id": "ember-lance",
            "name": "Ember Lance",
            "description": "ROOT. Strike.",
            "cost": "15 Stamina",
            "requirements": "Ember-salt",
            "tags": ["offensive"],
        },
    ])
    assert rows[0]["cost"] == "15 Stamina"
    assert rows[0]["tags"] == ["offensive"]


def test_coerce_suggested_items_accepts_strings():
    rows = _coerce_suggested_items_list(["Healing Potion"])
    assert len(rows) == 1
    assert rows[0]["name"] == "Healing Potion"


def test_coerce_suggested_items_preserves_full_schema():
    rows = _coerce_suggested_items_list([
        {
            "name": "Healing Potion",
            "description": "Restores HP.",
            "prompt_blurb": "Red glass vial.",
            "slot": "consumable",
            "effects": "+HP",
            "tags": ["healing"],
            "stackable": True,
            "default_qty": 2,
        },
    ])
    assert rows[0]["slot"] == "consumable"
    assert rows[0]["prompt_blurb"] == "Red glass vial."
    assert rows[0]["default_qty"] == 2


def test_ensure_root_description_keeps_plain_prose():
    out = ensure_root_description("Smoke Step", "Short-range reposition.")
    assert out == "Short-range reposition."
    assert "ROOT." not in out


def test_compile_technique_description_from_structured_fields():
    from engine.catalog_text import compile_technique_description

    out = compile_technique_description({
        "name": "Ember Lance",
        "root_concept": "Short-range ash-rite strike.",
        "mechanism": "Channels ember-salt along a blade.",
        "output": "Piercing heat in a 2m line.",
        "limitation": "15 Stamina; fails without ember-salt.",
        "cost": "15 Stamina",
    })
    assert "ROOT." not in out
    assert "MECHANISM:" not in out
    assert "OUTPUT:" not in out
    assert "LIMITATION:" not in out
    assert "ember-salt" in out.lower()
    assert "2m line" in out


def test_coerce_suggested_techniques_preserves_structured_fields():
    rows = _coerce_suggested_techniques_list([
        {
            "name": "Ember Lance",
            "root_concept": "Ash strike.",
            "mechanism": "Salt channel.",
            "output": "Heat line.",
            "limitation": "15 Stamina.",
            "cost": "15 Stamina",
        },
    ])
    assert rows[0]["root_concept"] == "Ash strike."
    assert rows[0]["mechanism"] == "Salt channel."


def test_run_world_analyst_does_not_fill_when_url_fetch_fails(monkeypatch):
    called = {"n": 0}

    def fake_ask(*_a, **_k):
        called["n"] += 1
        return "{}"

    monkeypatch.setattr("engine.studio.studio_analyst.resolve_studio_tier", lambda *_a, **_k: "A")
    monkeypatch.setattr("engine.studio.studio_analyst._ask_architect", fake_ask)
    monkeypatch.setattr(
        "engine.studio.seed_fetch.socket.getaddrinfo",
        lambda *_a, **_k: [(0, 0, 0, "", ("1.1.1.1", 443))],
    )
    monkeypatch.setattr(
        "engine.studio.seed_fetch.requests.get",
        lambda *_a, **_k: (_ for _ in ()).throw(OSError("nope")),
    )
    out = run_world_analyst(
        "Notes about a specific series.\nhttps://en.wikipedia.org/wiki/Missing_Page",
        "test_world",
    )
    assert called["n"] == 0
    assert out["world_draft"] == {}
    assert out["lore_sections"] == []
    assert out["suggested_techniques"] == []
    assert "Paste the page" in out["seed_error"]


def test_run_character_analyst_does_not_fill_when_url_fetch_fails(monkeypatch):
    from engine.studio.studio_analyst import run_character_analyst

    called = {"n": 0}

    def fake_ask(*_a, **_k):
        called["n"] += 1
        return "{}"

    monkeypatch.setattr("engine.studio.studio_analyst.resolve_studio_tier", lambda *_a, **_k: "A")
    monkeypatch.setattr("engine.studio.studio_analyst._ask_architect", fake_ask)
    monkeypatch.setattr(
        "engine.studio.seed_fetch.socket.getaddrinfo",
        lambda *_a, **_k: [(0, 0, 0, "", ("1.1.1.1", 443))],
    )
    monkeypatch.setattr(
        "engine.studio.seed_fetch.requests.get",
        lambda *_a, **_k: (_ for _ in ()).throw(OSError("nope")),
    )
    out = run_character_analyst("https://en.wikipedia.org/wiki/Missing_Page", None, schema_fields=[])
    assert called["n"] == 0
    assert out["name"] == ""
    assert out["background"] == ""
    assert out["first_message"] == ""
    assert "Paste the page" in out["seed_error"]


def test_run_world_analyst_uses_mock_llm(monkeypatch):
    monkeypatch.setattr("engine.studio.studio_analyst.resolve_studio_tier", lambda _=None: "A")
    monkeypatch.setattr(
        "engine.studio.studio_analyst._ask_architect",
        lambda *_a, **_k: __import__("json").dumps(SCOTT_PILGRIM_MOCK_JSON),
    )
    out = run_world_analyst("Toronto mid-2000s prose…", "test_world")
    assert out["world_draft"]["terminology"]["energy"] == "Willpower"
    # 4 mock sections in, minus `locations` (structured elsewhere).
    assert len(out["lore_sections"]) >= 3
    assert out["suggested_schema_fields"][0]["name"] == "level"
    assert out["suggested_items"][0]["name"] == "Canadian Coin"
