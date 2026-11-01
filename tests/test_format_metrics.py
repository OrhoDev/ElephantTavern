"""Narrator wire-format scorecard metrics."""

from engine.narration_panels.format_metrics import compute_format_scorecard, shadow_format_compare

_ROSTER = [{"name": "Kim Pine"}, {"name": "Jack Doyle", "is_player": True}]


def test_tagged_scorecard_ok():
    raw = (
        "Kim taps the amp.\n"
        "<Kim Pine>You're late.</Kim Pine>\n"
        "She looks away."
    )
    card = compute_format_scorecard("tagged", raw, _ROSTER, expect_dialogue=True)
    assert card["adopt_ok"]
    assert card["format_ok"]
    assert card["dialogue_count"] == 1
    assert not card["leaked_roster_tags"]


def test_screenplay_scorecard_line():
    raw = 'Kim taps the amp.\n\nKim Pine: "You\'re late."\n\nShe looks away.'
    card = compute_format_scorecard("screenplay", raw, _ROSTER, expect_dialogue=True)
    assert card["adopt_ok"]
    assert card["format_ok"]
    assert card["dialogue_count"] == 1


def test_shadow_compare_both_arms():
    raw = 'Kim Pine: "Hey."\n\nMore prose.'
    shadow = shadow_format_compare(raw, _ROSTER)
    assert "tagged" in shadow and "screenplay" in shadow
    assert shadow["screenplay"]["format_ok"]
