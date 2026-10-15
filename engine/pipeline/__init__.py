"""Turn pipeline package.

Public API stays on ``engine.pipeline``: TurnPipeline, TurnContextState, DPR
helpers, narration extract, and turn-rail chips. Implementation is split across
``turn``, ``turn_combat``, ``turn_referee_intent``, ``turn_narration_stage``,
``turn_post_sync``, ``dpr``, ``narration``, and ``turn_rail``.

Harnesses and tests that patch ``engine.pipeline.llm_ask`` (and the other names
in ``_TURN_PATCH_POINTS``) still hit TurnPipeline: those attributes live on this
package, and turn-stage modules resolve them here at call time.
"""

from __future__ import annotations

import sys

from engine.pipeline.dpr import (
    _apply_dpr_to_context,
    _is_fast_path_eligible,
    _should_skip_analyst,
    _should_skip_intent,
    _should_skip_referee,
    _turn_has_material_state_signal,
    resolve_dpr,
)
from engine.pipeline.narration import (
    _extract_narration_from_response,
    wrap_narration_prose,
)
from engine.pipeline.turn import TurnContextState, TurnPipeline, derive_music_mood
from engine.pipeline.turn_rail import build_turn_rail, patch_turn_rail_analyst
import engine.pipeline.turn as _turn
import engine.pipeline.turn_combat as _turn_combat
import engine.pipeline.turn_narration_stage as _turn_narration
import engine.pipeline.turn_post_sync as _turn_post
import engine.pipeline.turn_referee_intent as _turn_referee

_TURN_PATCH_POINTS = (
    "llm_ask",
    "llm_ask_stream",
    "make_analyst_ask_fns",
    "make_classifier_ask_fns",
    "build_prompt",
    "build_decision_prompt",
    "get_decision_system_prompt",
    "_build_referee_world_context",
    "_rules_world_entity_id",
    "_rules_character_entity_ids",
    "compile_system_prompt",
    "get_active_character",
    "handle_command",
    "execute_analyst_pipeline",
)

_TURN_PATCH_MODULES = (
    _turn,
    _turn_combat,
    _turn_narration,
    _turn_post,
    _turn_referee,
)


def _install_turn_patch_bridge() -> None:
    pkg = sys.modules[__name__]
    for name in _TURN_PATCH_POINTS:
        orig = getattr(_turn, name)
        setattr(pkg, name, orig)

        def _bridge(*args, _name=name, **kwargs):
            return getattr(pkg, _name)(*args, **kwargs)

        _bridge.__name__ = name
        _bridge.__qualname__ = name
        for mod in _TURN_PATCH_MODULES:
            setattr(mod, name, _bridge)


_install_turn_patch_bridge()

__all__ = [
    "TurnContextState",
    "TurnPipeline",
    "derive_music_mood",
    "_apply_dpr_to_context",
    "_extract_narration_from_response",
    "_is_fast_path_eligible",
    "_should_skip_analyst",
    "_should_skip_intent",
    "_should_skip_referee",
    "_turn_has_material_state_signal",
    "build_turn_rail",
    "patch_turn_rail_analyst",
    "resolve_dpr",
    "wrap_narration_prose",
]
