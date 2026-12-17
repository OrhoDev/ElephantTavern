"""Session exports must not carry a Groq key that the save itself still uses."""

import json


def test_export_omits_the_session_groq_key(monkeypatch):
    secret = "gsk_session_secret"
    package = {
        "metadata": {"session_id": "s1"},
        "context": {
            "scene": "Gate",
            "groq_api_key_override": secret,
            "openai_api_key": "sk_should_not_export",
            "pairing_secret": "pair_should_not_export",
        },
        "turn_log": [
            {
                "turn": 1,
                "context": {"groq_api_key_override": secret},
            }
        ],
    }
    monkeypatch.setattr("engine.context.session_persist.load_session", lambda sid: package)
    monkeypatch.setattr(
        "engine.memory.transfer.dump_session_memory_graph",
        lambda ctx: {"events": []},
    )
    from engine.context.session_persist import export_session

    exported = export_session("s1")
    blob = json.dumps(exported)
    assert secret not in blob
    assert "sk_should_not_export" not in blob
    assert "pair_should_not_export" not in blob
    assert "groq_api_key_override" not in blob
    assert package["context"]["groq_api_key_override"] == secret
    assert package["turn_log"][0]["context"]["groq_api_key_override"] == secret
