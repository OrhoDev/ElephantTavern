"""Ask the narrator, and the numbers behind the prompt gauge, in the real app."""

from __future__ import annotations

from tests.helpers.mock_model import beat


def test_a_question_passes_no_turn(app):
    app.play_world()
    turn = app.turn("I help Ren stack the crates.")
    app.settle()
    budget = turn["diagnostics"]["prompt_budget"]
    assert budget["cap_chars"] >= budget["final_chars"] > 0 and budget["system_chars"] > 0
    assert sum(budget["shares"].values()) == budget["final_chars"]
    assert budget["shares"]["turn"] > 0

    count = len(app.mock.requests)
    app.mock.narrate = lambda _p: "Kesh does, as far as you know."
    answer = app.post("/turn/ask", {"question": "Who runs the toll guild?"})
    app.mock.narrate = lambda _p: beat("The carts roll on.")
    assert answer["answer"].strip()
    asked = app.mock.requests[count:]
    assert len(asked) == 1 and "The player asks: Who runs the toll guild?" in asked[0]["prompt"]
    app.turn("I look at the carts.")
    assert "Who runs the toll guild" not in app.mock.narrator_prompts()[-1]
