"""Dev-only Cursor SDK LLM hook (opt-in env)."""

import os
from unittest.mock import patch

from engine.dev_cursor_llm import (
    cursor_dev_ask,
    cursor_dev_ask_inprocess,
    cursor_dev_llm_enabled,
    cursor_dev_model_id,
    cursor_dev_primary,
    cursor_dev_status_line,
)


def test_cursor_dev_disabled_without_env():
    with patch.dict(os.environ, {}, clear=True):
        assert cursor_dev_llm_enabled("narrator") is False
        assert cursor_dev_primary() is False


def test_cursor_dev_model_per_task(monkeypatch):
    monkeypatch.delenv("ET_CURSOR_LLM_MODEL", raising=False)
    monkeypatch.delenv("ET_CURSOR_LLM_MODEL_ANALYST", raising=False)
    monkeypatch.delenv("ET_CURSOR_LLM_MODEL_NARRATOR", raising=False)
    assert cursor_dev_model_id("narrator") == "auto"
    assert cursor_dev_model_id("analyst") == "auto"
    assert cursor_dev_model_id("architect") == "auto"
    monkeypatch.setenv("ET_CURSOR_LLM_MODEL_ANALYST", "composer-2.5")
    assert cursor_dev_model_id("analyst") == "composer-2.5"
    assert cursor_dev_model_id("architect") == "composer-2.5"
    monkeypatch.setenv("ET_ALLOW_DEV_CURSOR_LLM", "1")
    monkeypatch.setenv("CURSOR_API_KEY", "test-key")
    assert cursor_dev_llm_enabled("architect") is True


def test_cursor_dev_ask_when_enabled(monkeypatch):
    monkeypatch.setenv("ET_ALLOW_DEV_CURSOR_LLM", "1")
    monkeypatch.setenv("CURSOR_API_KEY", "test-key")
    monkeypatch.delenv("ET_CURSOR_LLM_PRIMARY", raising=False)

    class FakeResult:
        result = '{"changes": []}'

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class FakeAgent:
        @staticmethod
        def prompt(body, options=None, client=None):
            return FakeResult()

    class FakeOptions:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    import sys

    monkeypatch.setitem(
        sys.modules,
        "cursor_sdk",
        type(
            "M",
            (),
            {
                "Agent": FakeAgent,
                "AgentOptions": FakeOptions,
                "LocalAgentOptions": FakeOptions,
                "CloudAgentOptions": FakeOptions,
                "CloudRepository": FakeOptions,
                "Client": type(
                    "C",
                    (),
                    {"launch_bridge": staticmethod(lambda **k: FakeClient())},
                )(),
            },
        )(),
    )

    text, p, c, status, _meta = cursor_dev_ask_inprocess("analyst", "prompt", system="sys")
    assert '{"changes": []}' in text
    assert p > 0 and c > 0
    assert status == "cursor_dev_ok"
    assert "armed" in cursor_dev_status_line()
