"""Gemini SDK safety threshold. Host never adds a content classifier of its own."""

from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)

THRESHOLD_NONE = "none"
THRESHOLD_HIGH = "high"
VALID_THRESHOLDS = frozenset({THRESHOLD_NONE, THRESHOLD_HIGH})
DEFAULT_THRESHOLD = THRESHOLD_NONE
_TASK_KEY = "gemini_safety"


def normalize_gemini_safety_threshold(raw: Any) -> str:
    v = str(raw or "").strip().lower()
    if v in {"block_none", "off", "least", "least-restrictive", "unrestricted"}:
        return THRESHOLD_NONE
    if v in {"block_only_high", "block_high", "only_high"}:
        return THRESHOLD_HIGH
    if v in VALID_THRESHOLDS:
        return v
    return DEFAULT_THRESHOLD


def load_gemini_safety_threshold() -> str:
    try:
        from engine.model_config import _ensure_model_config_table, _get_db

        _ensure_model_config_table()
        conn = _get_db()
        try:
            row = conn.execute(
                "SELECT config_json FROM model_config WHERE task = ?",
                (_TASK_KEY,),
            ).fetchone()
        finally:
            conn.close()
        if not row:
            return DEFAULT_THRESHOLD
        data = json.loads(row["config_json"] if isinstance(row, dict) else row[0])
        if isinstance(data, dict):
            return normalize_gemini_safety_threshold(data.get("threshold"))
    except Exception as ex:
        logger.warning("[gemini_safety] Could not load threshold: %s", ex)
    return DEFAULT_THRESHOLD


def save_gemini_safety_threshold(raw: Any) -> str:
    value = normalize_gemini_safety_threshold(raw)
    from engine.model_config import _ensure_model_config_table, _get_db

    _ensure_model_config_table()
    payload = json.dumps({"threshold": value})
    conn = _get_db()
    try:
        conn.execute(
            """
            INSERT INTO model_config (task, config_json, updated_at)
            VALUES (?, ?, unixepoch())
            ON CONFLICT(task) DO UPDATE SET
                config_json = excluded.config_json,
                updated_at  = excluded.updated_at
            """,
            (_TASK_KEY, payload),
        )
        conn.commit()
    finally:
        conn.close()
    return value
