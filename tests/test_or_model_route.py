"""OpenRouter per-assignment model route stack."""

from __future__ import annotations

from engine.model_config import (
    ModelAssignment,
    normalize_or_model_route,
    openrouter_models_payload,
)


def test_normalize_or_model_route_dedupes_and_caps():
    route = normalize_or_model_route(
        ["b/slug", "b/slug", "c/slug"],
        primary="a/slug",
        provider="openrouter",
    )
    assert route == ["a/slug", "b/slug", "c/slug"]


def test_openrouter_auto_cannot_mix_with_other_slugs():
    route = normalize_or_model_route(
        ["openrouter/auto", "meta-llama/x"],
        primary="openrouter/auto",
        provider="openrouter",
    )
    assert route == ["openrouter/auto"]


def test_openrouter_models_payload_multi():
    extra = openrouter_models_payload(["a", "b"])
    assert extra["model"] == "a"
    assert extra["models"] == ["a", "b"]


def test_openrouter_models_payload_single():
    assert openrouter_models_payload(["only"]) == {"model": "only"}


def test_apply_openrouter_route_in_compat_payload():
    from engine.engine_openai_compat import _apply_openrouter_route

    params = {"model": "primary", "messages": []}
    _apply_openrouter_route(
        params,
        provider="openrouter",
        model_id="primary",
        or_model_route=["primary", "fallback/free"],
    )
    assert params["model"] == "primary"
    assert params["extra_body"]["models"] == ["primary", "fallback/free"]
    assert "models" not in params


def test_non_openrouter_ignores_route():
    route = normalize_or_model_route(["x"], primary="y", provider="groq")
    assert route == []
