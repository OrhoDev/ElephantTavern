"""Session Cursor dev usage counters."""

import pytest

from engine.cursor_dev_usage import record_cursor_dev_call, reset_session, snapshot


@pytest.fixture(autouse=True)
def _clean_cursor_model_env(monkeypatch):
    monkeypatch.delenv("ET_CURSOR_LLM_MODEL", raising=False)
    monkeypatch.delenv("ET_CURSOR_LLM_MODEL_ANALYST", raising=False)
    monkeypatch.delenv("ET_CURSOR_LLM_MODEL_NARRATOR", raising=False)


def test_cursor_dev_usage_snapshot():
    reset_session()
    record_cursor_dev_call(
        task="analyst",
        model="composer-2.5",
        ok=True,
        usage={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
        duration_ms=1200,
    )
    snap = snapshot()
    assert snap["calls"] == 1
    assert snap["total_tokens"] == 15
    assert snap["by_task"]["analyst"]["calls"] == 1
    assert snap["models"]["analyst"] == "composer-2.5"
