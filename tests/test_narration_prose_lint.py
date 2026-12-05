"""Unit tests for narrator prose lint."""

from engine.narration_prose_lint import lint_narrator_prose
from engine.turn_history import ingest_narrator_turn


def test_em_dash_rewritten():
    text, diag = lint_narrator_prose("She waits — then leaves.")
    assert "—" not in text
    assert diag["changed"] is True
    assert any(h.startswith("em_dash:") for h in diag["hits"])


def test_em_dash_interruption_before_close_tag_becomes_ellipsis():
    text, diag = lint_narrator_prose("<Ren Carver>it's a—</>")
    assert "—" not in text
    assert "it's a…" in text
    assert ", </>" not in text
    assert diag["changed"] is True


def test_not_x_but_y_stripped():
    text, diag = lint_narrator_prose("It was not anger, but fear that moved her.")
    assert "not anger" not in text.lower()
    assert "fear that moved her" in text
    assert any(h.startswith("not_x_but_y:") for h in diag["hits"])


def test_ingest_narrator_applies_lint():
    row = ingest_narrator_turn("A pause — then the door.")
    assert "—" not in row["content"]
