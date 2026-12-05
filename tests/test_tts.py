"""Voice span selection and settings stay local. No network."""

from engine.tts import (
    coalesce_segments,
    load_settings,
    save_settings,
    ssml_for_segments,
    synthesize,
    text_for_span,
)


def test_speech_span_keeps_quotes_only():
    text = 'She looked away. "Not tonight." The door shut.'
    assert text_for_span(text, "speech") == "Not tonight."
    assert "door" in text_for_span(text, "narration")
    assert "Not tonight" not in text_for_span(text, "narration")
    assert text_for_span(text, "both") == text


def test_tts_settings_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.tts.data_root", lambda: tmp_path)
    saved = save_settings({
        "provider": "openai",
        "spans": "speech",
        "auto_read": False,
        "narrator_voice": "nova",
        "character_voice": "echo",
    })
    assert saved["provider"] == "openai"
    assert saved["auto_read"] is False
    assert saved["narrator_voice"] == "nova"


def test_character_voices_survive_a_partial_save(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.tts.data_root", lambda: tmp_path)
    save_settings({"character_voices": {"Ren Carver": "RenVoice"}})
    saved = save_settings({"character_voices": None, "auto_read": True})
    assert saved["character_voices"]["Ren Carver"] == "RenVoice"
    assert load_settings()["auto_read"] is True


def test_verbatim_keeps_quote_free_dialogue(monkeypatch):
    monkeypatch.setattr(
        "engine.tts.load_settings",
        lambda: {
            "provider": "system",
            "spans": "speech",
            "narrator_voice": "Narr",
        },
    )
    monkeypatch.setattr(
        "engine.tts._speak_system",
        lambda text, voice: (f"{voice}|{text}".encode(), "audio/wav"),
    )
    audio, _media = synthesize("Not tonight.", voice="RenVoice", verbatim=True)
    assert audio == b"RenVoice|Not tonight."


def test_voice_change_is_one_utterance():
    parts = coalesce_segments([
        ("The hall is quiet.", "Narr"),
        ("She stays.", "Narr"),
        ("Not tonight.", "RenVoice"),
    ])
    assert parts == [
        ("The hall is quiet. She stays.", "Narr"),
        ("Not tonight.", "RenVoice"),
    ]
    ssml = ssml_for_segments([
        ("Tom & Ren <left>.", "Narr"),
        ("Not tonight.", "RenVoice"),
    ])
    assert ssml.count("<voice ") == 2
    assert "Tom &amp; Ren &lt;left&gt;." in ssml
    assert 'name="RenVoice"' in ssml
    assert '<break time="200ms"/>' in ssml
    assert "Ren Carver" not in ssml
