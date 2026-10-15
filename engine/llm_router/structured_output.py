"""Structured narration request/stream helpers layered on llm_router."""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Dict, List, Optional

from engine.llm_router.capabilities import (
    resolve_tier,
    tier_supports_incremental_stream,
    weakest_tier,
)
from engine.narration_panels.few_shot import narration_few_shot_from_world
from engine.narration_panels.splice import format_narration_document_as_legacy_text
from engine.narration_panels.narration_stream import (
    DialogueFilledEvent,
    MarkerEvent,
    NarrationDialogueStreamParser,
    NarrationTextEvent,
    StreamEvent,
    StreamPhaseEvent,
)
from engine.narration_panels.repair import parse_narration_with_repair
from engine.narration_panels.schemas import build_narration_schema, validate_narration_document
from engine.narration_panels.splice import splice_narration_and_dialogue

logger = logging.getLogger(__name__)


def narrator_structured_kwargs(
    active_roster: List[dict],
    context: Optional[dict] = None,
) -> Dict[str, Any]:
    return {
        "json_schema": build_narration_schema(active_roster, context=context),
        "json_schema_name": "narration_spliced",
        "json_schema_strict": True,
    }


def parse_narration_response(
    raw: str,
    *,
    active_roster: Optional[List[dict]] = None,
) -> Optional[Dict[str, Any]]:
    doc = parse_narration_with_repair(raw, active_roster=active_roster)
    if doc is None:
        text = str(raw or "").strip()
        if text and not text.startswith("API Error"):
            logger.warning("narration_parse_failed: could not parse narrator JSON")
    return doc


def narration_few_shot_from_world_entry(
    example: Optional[Dict[str, str]],
    *,
    tier: str = "",
    roster: Optional[List[dict]] = None,
    allow_generic_fallback: bool = False,
    fallback_generic_on_reject: bool = True,
    prefer_generic: bool = False,
) -> Optional[Dict[str, str]]:
    return narration_few_shot_from_world(
        example,
        tier=tier,
        roster=roster,
        allow_generic_fallback=allow_generic_fallback,
        fallback_generic_on_reject=fallback_generic_on_reject,
        prefer_generic=prefer_generic,
    )


def _reachable_tier(
    chain: Any,
    provider: Optional[str],
    model: Optional[str],
    kwargs: Dict[str, Any],
):
    """
    Structured-output guarantee for a streaming call, across every provider it may reach.

    The router silently falls through the chain on failure, so the tier must be the
    weakest of the reachable providers rather than the primary's. Resolving it from the
    primary (or worse, from the previous call's route) lets an incremental JSON parser be
    pointed at a fallback provider that was never sent the schema.
    """
    from engine.llm_router import _provider_available

    if provider:
        return resolve_tier(provider, model or "")

    assignments = list(getattr(chain, "assignments", None) or [])
    reachable = [a for a in assignments if _provider_available(a.provider, kwargs)]
    if not reachable:
        reachable = assignments
    return weakest_tier(resolve_tier(a.provider, a.model) for a in reachable)


async def stream_structured_narration(
    *,
    task: str,
    prompt: str,
    system: str,
    active_roster: List[dict],
    on_event: Optional[Callable[[StreamEvent], Any]] = None,
    routing_config: Optional[dict] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    diagnostics: Optional[dict] = None,
    **kwargs,
) -> tuple[Optional[Dict[str, Any]], str]:
    """
    Stream marker-spliced narrator JSON.
    Returns (document, raw_json_text).
    """
    from engine.llm_router import ask_stream, ask_sync, get_routing_config

    merged = {**kwargs, **narrator_structured_kwargs(active_roster)}
    if diagnostics is not None:
        merged["diagnostics"] = diagnostics

    if routing_config is None:
        routing_config = get_routing_config()
    chain = routing_config.get(task)
    tier = _reachable_tier(chain, provider, model, merged)

    async def _dispatch(event: StreamEvent) -> None:
        if on_event is None:
            return
        result = on_event(event)
        if hasattr(result, "__await__"):
            await result  # type: ignore[misc]

    if not tier_supports_incremental_stream(tier):
        content, _p, _c, _s = ask_sync(
            task,
            prompt,
            system=system,
            routing_config=routing_config,
            **merged,
        )
        doc = parse_narration_response(content, active_roster=active_roster)
        if doc:
            segments = splice_narration_and_dialogue(doc["narration"], doc["dialogue"])
            dialogue_phase_sent = False
            for seg in segments:
                if seg.get("type") == "narration":
                    await _dispatch(NarrationTextEvent(text=str(seg.get("text") or "")))
                elif seg.get("type") == "dialogue":
                    if not dialogue_phase_sent:
                        await _dispatch(StreamPhaseEvent(phase="dialogue"))
                        dialogue_phase_sent = True
                    did = str(seg.get("id") or "")
                    speaker = str(seg.get("speaker") or "")
                    if did:
                        await _dispatch(MarkerEvent(id=did, speaker_hint=speaker))
                    await _dispatch(
                        DialogueFilledEvent(
                            id=did or f"D{segments.index(seg)+1}",
                            speaker=speaker,
                            text=str(seg.get("text") or ""),
                        )
                    )
        return doc, content

    parser = NarrationDialogueStreamParser(active_roster=active_roster)
    chunks: List[str] = []

    async for piece in ask_stream(
        task,
        prompt,
        system=system,
        routing_config=routing_config,
        **merged,
    ):
        text = str(piece or "")
        if not text or text.startswith("[All providers failed"):
            continue
        chunks.append(text)
        for event in parser.feed(text):
            await _dispatch(event)

    raw = "".join(chunks)
    doc = parse_narration_response(raw, active_roster=active_roster)
    if doc is None:
        doc = parser.finalize_document()
        if doc:
            validated, err = validate_narration_document(doc, active_roster=active_roster)
            if err:
                logger.warning("narration_finalize_validation_failed: %s", err)
                doc = None
            else:
                doc = validated
    return doc, raw


def document_to_legacy_text(doc: Optional[dict]) -> str:
    if not doc:
        return ""
    return format_narration_document_as_legacy_text(doc)
