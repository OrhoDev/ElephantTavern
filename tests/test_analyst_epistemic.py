"""Analyst secret_discover vs knowledge and lore_invalidate catalog validation."""

from __future__ import annotations

import json
from pathlib import Path

from engine.analyst.extract import parse_analyst_extraction
from engine.analyst import execute_analyst_pipeline
from engine.nce.engine import NceEngine
from engine.nce.models import LoreEntry, NceConfig
from engine.nce.session_overrides import resolve_lore_mentions


def _nce_with_entries():
    return NceEngine(
        Path("."),
        entries=[
            LoreEntry(
                id="gate_lore",
                title="Crossing Gate",
                keys=["gate", "Crossing Gate"],
                content="Guards patrol at dawn.",
            ),
            LoreEntry(
                id="ash_lore",
                title="Ash Veil",
                keys=["Ash Veil"],
                content="Smoke blinds foes.",
            ),
        ],
        chunks=[],
        graph={},
        config=NceConfig(),
    )


def test_authored_secret_catalog_is_token_only():
    from engine.analyst.epistemic_context import (
        authored_secret_catalog,
        build_secrets_prompt_block,
    )

    body = "REN_STASH_BODY_MUST_NOT_REACH_EXTRACTOR"
    ctx = {
        "state_manager": type(
            "SM",
            (),
            {"secrets": [{"id": "kitchen-stash", "body": body, "audiences": ["Ren Carver"]}]},
        )(),
        "characters": [],
    }
    rows = authored_secret_catalog(ctx)
    assert rows == [{"id": "kitchen-stash", "token": "s1"}]
    block = build_secrets_prompt_block(ctx)
    assert "s1" not in block
    assert "kitchen-stash" not in block
    assert body not in block


def test_a_secret_the_player_knows_is_listed_with_its_text_until_everybody_here_knows_it():
    from engine.analyst.epistemic_context import build_secrets_prompt_block

    body = "The spare key hangs behind the flour bin."
    ctx = {
        "state_manager": type("SM", (), {"secrets": [
            {"id": "other", "body": "Kesh keeps two sets of books.", "audiences": ["Guild Officer Kesh"]},
            {"id": "kitchen-stash", "body": body, "audiences": ["Jordan Reed"]},
        ]})(),
        "characters": [{"name": "Jordan Reed", "character_id": "jordan"}, {"name": "Ren Carver", "character_id": "ren"}],
        "user_character": "jordan",
    }
    block = build_secrets_prompt_block(ctx)
    assert f"- s2: {body}" in block
    assert "two sets of books" not in block
    ctx["_secret_discoveries"] = {"kitchen-stash": ["Ren Carver"]}
    assert body not in build_secrets_prompt_block(ctx)


def test_knowledge_freeform_not_secret_slug():
    rows = parse_analyst_extraction(
        json.dumps(
            {
                "changes": [
                    {
                        "type": "attribute",
                        "entity": "Ren Carver",
                        "attribute": "knowledge.favorite_sweater",
                        "new_value": "red wool",
                        "confidence": 0.85,
                    }
                ]
            }
        ),
        known_entities=["Ren Carver"],
        context={"state_manager": type("SM", (), {"secrets": []})()},
    )
    assert len(rows) == 1
    assert rows[0]["type"] == "attribute"
    assert rows[0]["attribute"] == "knowledge.favorite_sweater"


def test_strict_lore_mention_caps_matches():
    engine = _nce_with_entries()
    ids = resolve_lore_mentions(engine, ["gate"], strict=True, max_per_mention=2)
    assert ids == ["gate_lore"]
    short_key_hits = resolve_lore_mentions(engine, ["Ash"], strict=True)
    assert "ash_lore" in short_key_hits


def test_lore_invalidate_unknown_entry_id(monkeypatch):
    nce = _nce_with_entries()
    sm = type("SM", (), {"nce": nce, "secrets": [], "characters": {}, "world_name": "standalone"})()
    ctx = {
        "state_manager": sm,
        "characters": [{"name": "Jordan Reed"}],
        "user_character": "jordan",
        "scene": "Road",
        "memory_session_id": "epistemic_lore",
        "_dpr_mode": "social",
        "nce_muted_entries": {},
    }
    payload = json.dumps(
        {
            "changes": [
                {
                    "type": "lore_invalidate",
                    "entry_ids": ["not_a_real_entry"],
                    "confidence": 0.9,
                }
            ]
        }
    )

    def ask_fn(prompt, system="", **kw):
        if "durable world-state" in prompt or "Extract durable" in prompt:
            return payload, 0, 0, ""
        return '{"validations":[]}', 0, 0, ""

    out = execute_analyst_pipeline("The gate is gone forever.", ctx, ask_fn, persist_changes=False)
    assert out.get("status") == "success"
    flags = [e.get("flag") for e in out.get("extractions") or []]
    assert "unknown_lore_id" in flags
