from engine.music_mood_tags import normalize_track_mood_tags
from engine.pipeline import derive_music_mood


def test_derive_music_mood_combat_active():
    assert derive_music_mood({"combat_active": True, "_dpr_mode": "social"}) == "combat"


def test_derive_music_mood_dpr_combat():
    assert derive_music_mood({"combat_active": False, "_dpr_mode": "combat"}) == "combat"


def test_derive_music_mood_social():
    assert derive_music_mood({"combat_active": False, "_dpr_mode": "social"}) == "social"


def test_derive_music_mood_downtime_default():
    assert derive_music_mood({}) == "downtime"
    assert derive_music_mood({"_dpr_mode": "tier3"}) == "downtime"


def test_normalize_track_mood_tags_allowlist_only():
    assert normalize_track_mood_tags(["combat", "tense", "COMBAT", "social"]) == [
        "combat",
        "social",
    ]
    assert normalize_track_mood_tags(["travel", "calm"]) == []
