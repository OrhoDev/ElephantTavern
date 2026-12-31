"""The first local model on a new computer: its download is seen to end, and a slow computer is given time."""

from __future__ import annotations

import subprocess
import sys
import time

import pytest
import requests

import engine.local_pull as local_pull
import engine.local_smoke as local_smoke


def test_a_progress_bar_does_not_stop_the_download_from_finishing(monkeypatch, tmp_path):
    real = subprocess.Popen
    script = "import sys; sys.stdout.buffer.write('pulling \\u280f \\u258f\\n'.encode() + b'\\x8f\\xff\\nsuccess\\n')"

    def popen(_command, **kwargs):
        # What Windows uses when nothing is said about the encoding.
        if kwargs.pop("text", None):
            kwargs.setdefault("encoding", "cp1252")
        return real([sys.executable, "-c", script], **kwargs)

    monkeypatch.setattr(local_pull.subprocess, "Popen", popen)
    monkeypatch.setattr(local_pull, "models_dir", lambda: tmp_path)
    monkeypatch.setattr(local_pull, "disk_fits", lambda *_a: True)
    monkeypatch.setattr(local_pull, "resolve_binary", lambda: (tmp_path / "ollama", "fetched"))
    assert local_pull.start_pull("tiny:1b", base_url="http://127.0.0.1:1")["ok"]
    deadline = time.time() + 10
    while local_pull.pull_status()["state"] == "pulling" and time.time() < deadline:
        time.sleep(0.05)
    assert local_pull.pull_status()["state"] == "done"


@pytest.mark.parametrize("stalls,ready", [(1, True), (2, False)])
def test_a_first_load_that_stalls_is_tried_once_more(monkeypatch, stalls, ready):
    monkeypatch.setattr(local_smoke, "cached_smoke", lambda _key: None)
    monkeypatch.setattr(local_smoke, "store_smoke", lambda *_a: None)
    asked = []

    def generate(prompt, **_kwargs):
        asked.append(prompt)
        if len(asked) <= stalls:
            raise requests.exceptions.ReadTimeout("stalled")
        return "ready"

    server = {"kind": "ollama", "base_url": "http://127.0.0.1:1", "id": "x"}
    if ready:
        assert local_smoke.run_smoke(server, "m", generate=generate, context_tokens=512)["ready"]
    else:
        with pytest.raises(requests.exceptions.ReadTimeout):
            local_smoke.run_smoke(server, "m", generate=generate, context_tokens=512)
        assert len(asked) == 2


@pytest.mark.parametrize("stalls,window", [(1, 1024), (2, 512)])
def test_a_long_text_that_takes_too_long_does_not_end_setup(monkeypatch, stalls, window):
    monkeypatch.setattr(local_smoke, "cached_smoke", lambda _key: None)
    monkeypatch.setattr(local_smoke, "store_smoke", lambda *_a: None)
    long_ones = []

    def generate(prompt, **_kwargs):
        if len(prompt) > 3000:
            long_ones.append(prompt)
            if len(long_ones) <= stalls:
                raise requests.exceptions.ReadTimeout("still reading")
        return local_smoke.PLANTED_FACT if "token" in prompt else "ready"

    server = {"kind": "ollama", "base_url": "http://127.0.0.1:1", "id": "x"}
    result = local_smoke.run_smoke(server, "m", generate=generate, context_tokens=1024)
    assert result["ready"] and result["context_tokens"] == window
