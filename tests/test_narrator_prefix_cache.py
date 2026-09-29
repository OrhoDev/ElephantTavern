"""Narrator user-prompt split and prefix-cache helpers."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest


def test_split_at_turn_frame_regen_nonce_in_volatile():
    from engine.prompt_budget import split_narrator_prompt_at_turn_frame

    stable_body = "<history>\nold\n</history>\n"
    volatile_body = "<turn_frame>\n_regen_nonce=abc\n</turn_frame>"
    full = stable_body + volatile_body
    stable, volatile, dbg = split_narrator_prompt_at_turn_frame(full)
    assert dbg["found"] is True
    assert stable == stable_body
    assert volatile == volatile_body
    assert "_regen_nonce=abc" in volatile
    assert "_regen_nonce" not in stable


def test_split_missing_marker_all_volatile():
    from engine.prompt_budget import split_narrator_prompt_at_turn_frame

    text = "no turn frame here"
    stable, volatile, dbg = split_narrator_prompt_at_turn_frame(text)
    assert stable == ""
    assert volatile == text
    assert dbg.get("reason") == "marker_missing"


def test_hard_cap_then_split_preserves_turn_frame():
    from engine.prompt_budget import hard_cap_prompt, split_narrator_prompt_at_turn_frame

    marker = "<turn_frame>\nvolatile tail\n</turn_frame>"
    prefix = "x" * 500 + "<history>\nh\n</history>\n"
    full = prefix + marker
    capped, _ = hard_cap_prompt(full, len(full) - 50)
    stable, volatile, dbg = split_narrator_prompt_at_turn_frame(capped)
    assert dbg["found"] is True
    assert volatile.startswith("<turn_frame>")


def test_fingerprint_stable_for_same_prefix_changes_with_history():
    from engine.prompt_prefix_cache import prefix_cache_fingerprint

    sys = "system"
    model = "gemini-3.5-flash"
    a = prefix_cache_fingerprint(
        provider="gemini",
        model=model,
        system=sys,
        stable_prefix="<history>\nA\n</history>",
    )
    b = prefix_cache_fingerprint(
        provider="gemini",
        model=model,
        system=sys,
        stable_prefix="<history>\nA\n</history>",
    )
    c = prefix_cache_fingerprint(
        provider="gemini",
        model=model,
        system=sys,
        stable_prefix="<history>\nB\n</history>",
    )
    assert a == b
    assert a != c


def test_regen_same_stable_different_volatile():
    from engine.prompt_budget import split_narrator_prompt_at_turn_frame

    base = "<history>\n</history>\n<turn_frame>\n"
    s1, v1, _ = split_narrator_prompt_at_turn_frame(base + "nonce=1\n</turn_frame>")
    s2, v2, _ = split_narrator_prompt_at_turn_frame(base + "nonce=2\n</turn_frame>")
    assert s1 == s2
    assert v1 != v2


def test_narrator_prefix_kwargs_for_hop_resplit():
    from engine.prompt_prefix_cache import narrator_prefix_kwargs_for_hop

    hop = "sim<history></history><turn_frame>x</turn_frame>"
    kw = narrator_prefix_kwargs_for_hop("narrator", hop)
    assert kw["prompt_stable"] == "sim<history></history>"
    assert kw["prompt_volatile"] == "<turn_frame>x</turn_frame>"
    assert kw["enable_prefix_cache"] is True
    empty = narrator_prefix_kwargs_for_hop("intent", hop)
    assert empty == {}


def test_should_use_prefix_cache_disabled_with_few_shot():
    from engine.prompt_prefix_cache import should_use_prefix_cache

    assert should_use_prefix_cache(
        enabled=True,
        stable="a",
        volatile="<turn_frame>b",
        few_shot={"input": "i", "output": "o"},
    ) is False


def test_anthropic_user_blocks_with_cache_control():
    from engine.engine_anthropic import _build_user_content

    blocks = _build_user_content(
        "ignored",
        prompt_stable="STABLE",
        prompt_volatile="<turn_frame>V</turn_frame>",
        enable_cache=True,
    )
    assert isinstance(blocks, list)
    assert blocks[0]["cache_control"] == {"type": "ephemeral"}
    assert blocks[0]["text"] == "STABLE"
    assert blocks[1]["text"] == "<turn_frame>V</turn_frame>"
    assert "cache_control" not in blocks[1]


def test_gemini_registry_reuses_fingerprint(monkeypatch):
    from engine.prompt_prefix_cache import clear_gemini_registry_for_tests, gemini_cached_content_name

    clear_gemini_registry_for_tests()
    client = MagicMock()
    cache_obj = MagicMock(name="cachedContents/abc")
    client.caches.create.return_value = cache_obj

    stable = "s" * 9000
    fp = "f" * 64
    name1, dbg1 = gemini_cached_content_name(
        client,
        model_id="gemini-3.5-flash",
        system="sys",
        stable_prefix=stable,
        fingerprint=fp,
    )
    assert name1
    assert dbg1.get("cache_hit") is False
    name2, dbg2 = gemini_cached_content_name(
        client,
        model_id="gemini-3.5-flash",
        system="sys",
        stable_prefix=stable,
        fingerprint=fp,
    )
    assert name2 == name1
    assert dbg2.get("cache_hit") is True
    assert client.caches.create.call_count == 1
    clear_gemini_registry_for_tests()


def test_openai_cache_status_json():
    from engine.prompt_prefix_cache import openai_cache_status_json

    usage = MagicMock()
    usage.prompt_tokens_details = MagicMock(cached_tokens=512)
    status = openai_cache_status_json(usage)
    data = json.loads(status)
    assert data["cache_read_tokens"] == 512
