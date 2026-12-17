"""Stub deferred analyst LLM / thread-pool so workers run inline in tests."""

from __future__ import annotations


def patch_deferred_llm_stubs(monkeypatch):
    monkeypatch.setattr(
        "engine.llm_router.make_analyst_ask_fns",
        lambda *a, **k: (lambda *_a, **_k: ""),
    )
    monkeypatch.setattr(
        "engine.llm_router.make_classifier_ask_fns",
        lambda *a, **k: None,
    )

    class _InlineExecutor:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def submit(self, fn, *args, **kwargs):
            class _Fut:
                def result(self, timeout=None):
                    return fn(*args, **kwargs)

            return _Fut()

        def shutdown(self, wait=True, cancel_futures=False):
            return None

    monkeypatch.setattr(
        "concurrent.futures.ThreadPoolExecutor",
        lambda *a, **k: _InlineExecutor(),
    )


# Back-compat alias used by older call sites during migration.
_patch_deferred_llm_stubs = patch_deferred_llm_stubs
