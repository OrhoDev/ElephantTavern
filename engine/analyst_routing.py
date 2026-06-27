"""Shared analyst LLM routing helpers."""

from __future__ import annotations

from typing import Any, Callable


def make_analyst_ask_fns(routing_cfg: Any) -> Callable:
    from engine.llm_router import ask_sync as _llm_ask_sync

    def analyst_fn(prompt, system="", **kw):
        content, _, _, _ = _llm_ask_sync("analyst", prompt, system, routing_config=routing_cfg, **kw)
        return content, 0, 0, ""

    return analyst_fn


def make_classifier_ask_fns(routing_cfg: Any) -> Callable:
    from engine.llm_router import ask_sync as _llm_ask_sync

    def classifier_fn(prompt, system="", **kw):
        content, _, _, _ = _llm_ask_sync("classifier", prompt, system, routing_config=routing_cfg, **kw)
        return content, 0, 0, ""

    return classifier_fn


def apply_classification_to_diagnostics(diagnostics: dict, analyst_out: dict) -> None:
    clf = analyst_out.get("classification")
    if clf:
        diagnostics["classifier"] = clf
