"""Gemini SDK safety threshold.

ElephantTavern does not host a content classifier. Gemini calls always use the
SDK's least-restrictive threshold (BLOCK_NONE). Google may still refuse at the
account or model layer.
"""

from __future__ import annotations

THRESHOLD_NONE = "none"
THRESHOLD_HIGH = "high"
VALID_THRESHOLDS = frozenset({THRESHOLD_NONE, THRESHOLD_HIGH})
DEFAULT_THRESHOLD = THRESHOLD_NONE


def normalize_gemini_safety_threshold(_raw=None) -> str:
    """Always least-restrictive — the UI no longer exposes a tighter setting."""
    return THRESHOLD_NONE


def load_gemini_safety_threshold() -> str:
    return THRESHOLD_NONE


def save_gemini_safety_threshold(_raw=None) -> str:
    """No-op persistence; product policy is fixed to least-restrictive."""
    return THRESHOLD_NONE
