"""Local setup: catalog certification, probe shape, smoke cache, composer gate."""

import pytest
from fastapi.testclient import TestClient

import api as api_mod
from engine.local_catalog import FALLBACK_TIERS, recommend_tier
from engine.local_discover import is_loopback_url, ollama_tags, openai_model_ids, openai_v1_answers
from engine.local_hardware import disk_fits
from engine.local_smoke import recall_hit, recall_prompt, run_smoke, schema_hit
from engine.local_state import PLANTED_FACT, local_ready, save_acceptance, smoke_cache_key


def test_small_tier_is_not_certified_and_not_recommended_on_a_small_pc():
    small = next(row for row in FALLBACK_TIERS if row["id"] == "small")
    assert small["certified_structured"] is False
    assert recommend_tier(ram_gb=8, vram_gb=0) is None
    picked = recommend_tier(ram_gb=16, vram_gb=0)
    assert picked is not None
    assert picked["tag"] == "llama3.1:8b"


def test_probe_requires_response_shape_and_loopback():
    assert is_loopback_url("http://127.0.0.1:1234/v1")
    assert is_loopback_url("http://localhost:5001")
    assert not is_loopback_url("https://openrouter.ai/api/v1")
    assert ollama_tags.__doc__
    assert openai_v1_answers.__doc__


def test_openai_and_ollama_parsers_reject_the_wrong_body(monkeypatch):
    class Resp:
        ok = True
        content = b"{}"

        def json(self):
            return {"status": "up"}

    monkeypatch.setattr("engine.local_discover.requests.get", lambda *a, **k: Resp())
    assert ollama_tags("http://127.0.0.1:11434") == []
    assert openai_model_ids("http://127.0.0.1:1234") == []

    class Models:
        ok = True
        content = b"{}"

        def json(self):
            return {"data": [{"id": "local-model"}]}

    monkeypatch.setattr("engine.local_discover.requests.get", lambda *a, **k: Models())
    assert openai_model_ids("http://127.0.0.1:1234") == ["local-model"]
    assert openai_v1_answers("http://127.0.0.1:5001") is True


def test_recall_and_schema_checks():
    prompt = recall_prompt(128)
    assert prompt.startswith("Remember this token")
    assert prompt.strip().endswith("only.")
    assert PLANTED_FACT in prompt
    assert recall_hit(f"the token is {PLANTED_FACT}")
    assert not recall_hit("I forgot")
    assert schema_hit('{"ok": true}')
    assert not schema_hit('{"ok": false}')


def test_smoke_cache_uses_schema_version(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.local_state.data_root", lambda: tmp_path)
    monkeypatch.setattr("engine.paths.data_root", lambda: tmp_path)
    calls = {"n": 0}

    def generate(prompt, schema=None, num_ctx=0):
        calls["n"] += 1
        if schema is not None:
            return '{"ok": true}'
        if "Remember this token" in prompt:
            return PLANTED_FACT
        return "ready"

    server = {"id": "ollama", "kind": "ollama", "base_url": "http://127.0.0.1:11434"}
    first = run_smoke(server, "llama3.1:8b", generate=generate, context_tokens=512, digest="abc")
    second = run_smoke(server, "llama3.1:8b", generate=generate, context_tokens=512, digest="abc")
    assert first["schema_ok"] is True
    assert first["recall_ok"] is True
    assert second["schema_ok"] is True
    assert calls["n"] == 3
    assert smoke_cache_key(digest="abc", model="llama3.1:8b").endswith("|v2")


def test_disk_guard_rejects_a_tight_volume(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.local_hardware.shutil.disk_usage", lambda path: type("U", (), {"free": 1})())
    assert disk_fits(tmp_path, 5) is False


def test_health_ignores_an_open_ollama_until_smoke_is_accepted(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.local_state.data_root", lambda: tmp_path)
    monkeypatch.setattr("api.routers.health.get_key", lambda *a, **k: None)
    monkeypatch.setattr("api.routers.health.has_groq_session_override", lambda: False)
    monkeypatch.setattr("api.routers.health.probe_ollama", lambda **k: {"ok": True, "models": ["llama3.1:8b"]})
    monkeypatch.setattr("api.routers.health.local_ready", lambda: False)
    body = TestClient(api_mod.app).get("/api/health").json()
    assert body["has_any_backend"] is False

    save_acceptance({
        "ready": True,
        "provider": "ollama",
        "model": "llama3.1:8b",
        "schema_ok": True,
        "prose_ok": True,
        "context_tokens": 4096,
    })
    assert local_ready() is True


def _server_with_window(tokens):
    """An OpenAI-compatible server: no reported window, a refusal past the real one."""

    def generate(prompt, schema=None, num_ctx=0):
        if schema is not None:
            return '{"ok": true}'
        if "Remember this token" in prompt:
            return PLANTED_FACT if len(prompt.split()) <= tokens else ""
        return "ready"

    return generate


@pytest.mark.parametrize("window", [32768, 8192, 4096, 2048])
def test_smoke_measures_a_window_the_server_does_not_report(tmp_path, monkeypatch, window):
    monkeypatch.setattr("engine.local_state.data_root", lambda: tmp_path)
    server = {"id": "custom", "kind": "openai", "base_url": "http://127.0.0.1:1234/v1"}
    result = run_smoke(server, f"m{window}", generate=_server_with_window(window))
    assert result["context_tokens"] == min(window, 8192)


def test_a_window_guessed_by_an_older_version_is_not_a_limit(tmp_path, monkeypatch):
    from engine.model_context import context_window_tokens

    monkeypatch.setattr("engine.local_state.data_root", lambda: tmp_path)
    row = {"ready": True, "provider": "local_openai", "model": "story", "context_tokens": 2048}
    save_acceptance(row)
    assert context_window_tokens("local_openai", "story") == 8192
    save_acceptance({**row, "smoke_version": 2})
    assert context_window_tokens("local_openai", "story") == 2048


def test_a_window_with_no_room_for_the_story_is_an_error_not_a_blank_prompt():
    from engine.model_context import ContextWindowTooSmall, fit_prompt_for_hop

    with pytest.raises(ContextWindowTooSmall, match="too small"):
        fit_prompt_for_hop(
            "<turn_frame>I open the gate.</turn_frame>" * 40,
            "narrator",
            provider="ollama",
            model="tinyllama",
            system_text="rule " * 1800,
            max_tokens=900,
        )


@pytest.mark.parametrize("reported, fits", [(15.8, True), (13.9, True), (11.7, False), (7.8, False)])
def test_a_computer_reports_less_memory_than_it_was_sold_with(reported, fits):
    """A 16 GB computer was told that it is too small for a local model."""
    assert bool(recommend_tier(ram_gb=reported, vram_gb=0)) is fits


def test_trying_a_model_out_never_loads_its_largest_window(monkeypatch):
    """Asking for all 131072 tokens took 11 GB for a 2 GB model, and the system killed it."""
    asked = []

    def answer(_base, _model, prompt, *, schema, num_ctx):
        asked.append(num_ctx)
        return '{"ok": true}' if schema else f"ready {PLANTED_FACT}"

    monkeypatch.setattr("engine.local_smoke._ollama_show_context", lambda *_a: (131072, "large-window"))
    monkeypatch.setattr("engine.local_smoke._post_ollama", answer)
    monkeypatch.setattr("engine.local_smoke.cached_smoke", lambda _key: None)
    monkeypatch.setattr("engine.local_smoke.store_smoke", lambda *_a: None)
    result = run_smoke({"kind": "ollama", "base_url": "http://127.0.0.1:1"}, "llama3.2:3b")
    assert result["ready"] and result["context_tokens"] == 8192
    assert set(asked) == {8192}, "one size, so the model is loaded only once"


CHILD = "http://127.0.0.1:11435"


@pytest.fixture
def own_choice(monkeypatch, tmp_path):
    monkeypatch.setattr("engine.local_state.data_root", lambda: tmp_path)


def _chosen(**extra):
    save_acceptance({"ready": True, "provider": "ollama", "model": "m", "base_url": CHILD, **extra})


def test_the_server_from_setup_counts_as_available(own_choice, monkeypatch):
    """It runs on port 11435, and only 11434 was asked, so every turn said "not configured"."""
    from engine import llm_router
    from engine.keys import get_ollama_base_url

    asked = []

    def get(url, **_kw):
        asked.append(url)
        if not url.startswith(CHILD):
            raise OSError("nobody there")
        return type("R", (), {"ok": True})()

    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    monkeypatch.setattr("requests.get", get)
    assert not llm_router._probe_ollama()
    _chosen()
    assert llm_router._probe_ollama() and asked[-1] == f"{CHILD}/api/tags"
    assert get_ollama_base_url() == CHILD
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9999")
    assert get_ollama_base_url().endswith(":9999") and llm_router._probe_ollama()


def test_our_server_starts_again_with_the_app(own_choice, monkeypatch, tmp_path):
    from engine import ollama_supervisor as sup
    from engine.local_state import acceptance

    started = []
    monkeypatch.setattr(sup, "resolve_binary", lambda: (tmp_path / "ollama", "fetched"))
    monkeypatch.setattr(sup, "_spawn", lambda *_a: started.append(1) or {"ok": True, "base_url": "http://127.0.0.1:11436"})
    assert not sup.resume_child(), "no local model was chosen"
    _chosen(base_url="http://127.0.0.1:11434")
    assert not sup.resume_child() and not started, "somebody else's Ollama is left alone"
    _chosen()
    assert sup.resume_child() and acceptance()["base_url"] == "http://127.0.0.1:11436"
    monkeypatch.setattr(sup, "resolve_binary", lambda: (None, ""))
    assert not sup.resume_child() and len(started) == 1, "and nothing is downloaded at the start"
