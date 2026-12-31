"""Lore the player names reaches the narrator, however much other lore a world has."""

from __future__ import annotations

import json
import random

import pytest

from tests.helpers.mock_model import beat

NAMED = {
    "Harrow Keep": ("Harrow", "Harrow Keep fell nine years ago.", "I ask Ren about Harrow."),
    "Bo": ("Bo", "Bo poles boats across at night.", "Where is Bo?"),
    "灰の渡し": ("灰の渡し", "灰の渡しは川の唯一の橋である。", "I ask about 灰の渡し today."),
}
WORDS = (
    "river stone lantern harbor ledger winter copper market bridge shadow orchard barrel tallow rope mill cellar "
    "anchor saddle garrison chapel ferry smoke iron gate salt reed hollow bell tower candle wagon kiln furnace"
).split()


@pytest.mark.parametrize("title", list(NAMED))
def test_named_lore_reaches_the_narrator_in_a_big_world(app, title):
    rng = random.Random(3)
    rows = [{"id": f"n{i}", "comment": t, "keys": [k], "content": text} for i, (t, (k, text, _)) in enumerate(NAMED.items())]
    for i in range(50):
        name = "".join(rng.choice("bcdfgklmnprstv") + rng.choice("aeiou") for _ in range(3)).title()
        rows.append({"id": f"f{i}", "comment": name, "keys": [name], "content": f"{name}: {' '.join(rng.sample(WORDS, 20))}."})
    books = app.data / "worlds" / "ashfall_crossing" / "lorebooks"
    books.mkdir(exist_ok=True)
    (books / "world.json").write_text(json.dumps({"entries": rows}, ensure_ascii=False), encoding="utf-8")
    app.restart()
    app.play_world()
    app.mock.narrate = lambda _p: beat(" ".join(rng.sample(WORDS, 33)).capitalize() + ".")
    for n in range(3):
        app.turn(f"I wait and look around the stalls near the old quay, number {n}.")
    app.turn(NAMED[title][2])
    prompt = app.mock.narrator_prompts()[-1]
    assert NAMED[title][1] in prompt
    assert not any(text in prompt for t, (_k, text, _q) in NAMED.items() if t != title), "nobody named the others"
