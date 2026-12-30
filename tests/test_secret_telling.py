"""Somebody can tell a secret in an ordinary scene, when the story has earned it."""

from __future__ import annotations

import asyncio
import json

import pytest

from engine import secret_telling as st
from engine.secrets import discoveries_from_context, narrator_secret_lines
from tests.test_secret_disclose import KITCHEN_BODY, _ctx


@pytest.fixture(autouse=True)
def _cloud_model(monkeypatch):
    monkeypatch.setattr(st, "_due", lambda _context, _routing: True)


def _decide(ctx, answer, message="I hand Ren the rent money. \"Talk to me.\""):
    asked = []

    async def ask(_task, prompt, **kw):
        asked.append(prompt)
        if isinstance(answer, Exception):
            raise answer
        return (answer if isinstance(answer, str) else json.dumps(answer)), 10, 5, "ok"

    return asyncio.run(st.decide_telling(ctx, message, ask=ask)), asked


def test_a_yes_unlocks_it_for_this_reply_and_names_who_tells():
    ctx = _ctx()
    report, asked = _decide(ctx, {"tell": 1, "who": "Ren Carver"})
    assert (report["told"], report["who"]) == ("eviction", "Ren Carver")
    assert KITCHEN_BODY in asked[0] and "rent money" in asked[0]
    text = narrator_secret_lines(ctx)
    assert "Ren Carver tells Jordan Reed" in text and text.count(KITCHEN_BODY) == 1
    assert "Guarded secrets" not in text

    report, asked = _decide(ctx, {"tell": 1, "who": "Ren Carver"})
    assert report == {"asked": False} and not asked, "nothing is left to tell, so nothing is spent"
    text = narrator_secret_lines(ctx)
    assert "Known secrets" in text and KITCHEN_BODY in text and "tells Jordan Reed" not in text


@pytest.mark.parametrize("answer", [
    {"tell": 0, "who": ""}, {"tell": 2, "who": "Ren Carver"}, {"tell": -1, "who": ""}, "", "no", "[]", '{"tell": null}',
    RuntimeError("down"),
])
def test_anything_but_a_clear_yes_keeps_it_locked(answer):
    ctx = _ctx()
    report, _asked = _decide(ctx, answer)
    assert report["asked"] and "told" not in report and KITCHEN_BODY not in json.dumps(report)
    assert KITCHEN_BODY not in narrator_secret_lines(ctx) and not discoveries_from_context(ctx)


def test_only_a_holder_who_is_here_and_able_to_speak_counts():
    away = _ctx()
    away["characters"] = away["characters"][:1]
    down = _ctx()
    down["characters"][1]["state"] = {"conditions": ["Incapacitated"]}
    for ctx in (away, down):
        report, asked = _decide(ctx, {"tell": 1, "who": "Ren Carver"})
        assert report == {"asked": False} and not asked


def test_with_two_holders_the_model_has_to_name_one():
    ctx = _ctx()
    ctx["characters"].append({"name": "Mira Ashford", "character_id": "mira", "state": {}})
    ctx["state_manager"].secrets[0]["audiences"].append("Mira Ashford")
    assert "told" not in _decide(ctx, {"tell": 1, "who": "Kesh"})[0]
    assert _decide(ctx, {"tell": 1, "who": "mira ashford"})[0]["who"] == "Mira Ashford"


def test_a_slow_answer_does_not_hold_up_the_reply(monkeypatch):
    monkeypatch.setattr(st, "_SECONDS", 0.05)

    async def ask(*_a, **_k):
        await asyncio.sleep(5)

    ctx = _ctx()
    assert asyncio.run(st.decide_telling(ctx, "Well?", ask=ask))["failed"]
    assert KITCHEN_BODY not in narrator_secret_lines(ctx)
