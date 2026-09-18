import pytest
from engine.analyst import (
    is_valid_attribute_key,
    get_confidence_tier,
    calculate_relation_valence
)
from engine.context import advance_chrono, _clamp_plain_text

def test_is_valid_attribute_key():
    assert is_valid_attribute_key("vitals.health") is True
    assert is_valid_attribute_key("inventory.has_sword") is True
    assert is_valid_attribute_key("status.is_poisoned") is True

    assert is_valid_attribute_key("health") is False  # Missing category
    assert is_valid_attribute_key("vitals.health.max") is False  # Too many parts (per our regex)
    assert is_valid_attribute_key("vitals-health") is False
    assert is_valid_attribute_key("") is False

def test_get_confidence_tier():
    assert get_confidence_tier(0.95) == 'auto_commit'
    assert get_confidence_tier(0.85) == 'auto_commit'
    assert get_confidence_tier(0.84) == 'flag'
    assert get_confidence_tier(0.60) == 'flag'
    assert get_confidence_tier(0.59) == 'reject'
    assert get_confidence_tier(0.10) == 'reject'

def test_calculate_relation_valence():
    assert calculate_relation_valence(0.8) == 'friendly'
    assert calculate_relation_valence(0.6) == 'friendly'
    assert calculate_relation_valence(0.1) == 'neutral'
    assert calculate_relation_valence(-0.1) == 'neutral'
    assert calculate_relation_valence(-0.6) == 'hostile'
    assert calculate_relation_valence(-0.9) == 'hostile'

def test_advance_chrono():
    ctx = {
        "chrono": {
            "enabled": True,
            "minutes_per_turn": 5,
            "tick_opt_in": True,
            "minutes": 100,
            "day": 1
        }
    }
    
    res = advance_chrono(ctx, turns=1)
    assert res["minutes"] == 105
    assert res["day"] == 1
    
    # Time skip that rolls over a day (24 * 60 = 1440)
    ctx["chrono"]["minutes"] = 1438
    res = advance_chrono(ctx, turns=1)
    assert res["minutes"] == 3  # 1438 + 5 = 1443 -> 1443 - 1440 = 3
    assert res["day"] == 2
    
    # Large skip (e.g. sleep 8 hours = 480 minutes)
    ctx["chrono"]["minutes_per_turn"] = 480
    res = advance_chrono(ctx, turns=1)
    assert res["minutes"] == 483
    assert res["day"] == 2


def test_advance_chrono_stays_put_when_rate_is_zero():
    ctx = {
        "chrono": {
            "enabled": True,
            "minutes_per_turn": 0,
            "minutes": 9 * 60,
            "day": 5,
        }
    }
    res = advance_chrono(ctx, turns=1)
    assert res["minutes"] == 9 * 60
    assert res["day"] == 5


def test_advance_chrono_retires_legacy_five_minute_default():
    ctx = {
        "chrono": {
            "enabled": True,
            "minutes_per_turn": 5,
            "minutes": 9 * 60,
            "day": 5,
        }
    }
    res = advance_chrono(ctx, turns=1)
    assert res["minutes"] == 9 * 60
    assert res["day"] == 5
    assert res["minutes_per_turn"] == 0
    assert res["tick_opt_in"] is False


def test_advance_chrono_honors_opt_in_five_minute_rate():
    ctx = {
        "chrono": {
            "enabled": True,
            "minutes_per_turn": 5,
            "tick_opt_in": True,
            "minutes": 9 * 60,
            "day": 5,
        }
    }
    res = advance_chrono(ctx, turns=1)
    assert res["minutes"] == 9 * 60 + 5
    assert res["day"] == 5


def test_clamp_plain_text():
    text = "A" * 100
    
    assert _clamp_plain_text(text, None) == text
    assert _clamp_plain_text(text, 200) == text
    
    clamped = _clamp_plain_text(text, 50)
    assert len(clamped) <= 50
    assert "[… truncated …]" in clamped
