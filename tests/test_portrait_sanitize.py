from api.init_runtime import sanitize_characters_for_client, sanitize_turn_log_for_client
from api.play_runtime import sanitize_turn_log_for_persistence


def test_sanitize_strips_placeholder_portrait():
    chars = [
        {
            "name": "Maki Zenin",
            "character_id": "maki",
            "portrait": "https://via.placeholder.com/64x64/228B22/FFFFFF?text=MA",
        }
    ]
    out = sanitize_characters_for_client(chars, "jjk")
    assert out[0]["portrait"] == ""


def test_sanitize_turn_log_strips_runtime():
    log = [{"turn": 1, "_runtime": {"draft_contexts": [{"nce_active": []}]}}]
    out = sanitize_turn_log_for_client(log, "jjk")
    assert "_runtime" not in out[0]


def test_sanitize_turn_log_strips_placeholder_portraits():
    log = [
        {
            "turn": 1,
            "characters": [
                {
                    "name": "Maki Zenin",
                    "character_id": "maki",
                    "portrait": "https://via.placeholder.com/64x64/228B22/FFFFFF?text=MA",
                }
            ],
        }
    ]
    out = sanitize_turn_log_for_client(log, "jjk")
    assert out[0]["characters"][0]["portrait"] == ""


def test_persist_sanitize_strips_prompt_dumps_and_runtime():
    log = [
        {
            "turn": 1,
            "_runtime": {"draft_contexts": [{"nce_active": []}]},
            "diagnostics": {
                "command_mode": False,
                "narration_prompt": "<turn_frame>huge</turn_frame>",
                "prompt_blocks": {"history": "x" * 200},
                "system_prompt": "You are a roleplay engine.",
                "waterfall": {"cap_chars": 24000},
            },
            "drafts": [
                {
                    "panels": [{"type": "narration", "text": "The door yields."}],
                    "narration_prompt": "assembled prompt",
                    "diagnostics": {
                        "prompt_blocks": {"state": "[2] DYNAMIC"},
                        "system_prompt": "compiled",
                        "analyst_pipeline": {"extractions": []},
                    },
                }
            ],
        }
    ]
    out = sanitize_turn_log_for_persistence(log)
    assert "_runtime" not in out[0]
    diag = out[0]["diagnostics"]
    assert "narration_prompt" not in diag
    assert "prompt_blocks" not in diag
    assert "system_prompt" not in diag
    assert diag["waterfall"] == {"cap_chars": 24000}
    draft = out[0]["drafts"][0]
    assert "narration_prompt" not in draft
    assert "prompt_blocks" not in draft["diagnostics"]
    assert "system_prompt" not in draft["diagnostics"]
    assert draft["diagnostics"]["analyst_pipeline"] == {"extractions": []}
    assert log[0]["_runtime"]  # live copy is untouched



def test_sanitize_strips_placeholder_portrait():
    chars = [
        {
            "name": "Maki Zenin",
            "character_id": "maki",
            "portrait": "https://via.placeholder.com/64x64/228B22/FFFFFF?text=MA",
        }
    ]
    out = sanitize_characters_for_client(chars, "jjk")
    assert out[0]["portrait"] == ""


def test_sanitize_turn_log_strips_runtime():
    log = [{"turn": 1, "_runtime": {"draft_contexts": [{"nce_active": []}]}}]
    out = sanitize_turn_log_for_client(log, "jjk")
    assert "_runtime" not in out[0]


def test_sanitize_turn_log_strips_placeholder_portraits():
    log = [
        {
            "turn": 1,
            "characters": [
                {
                    "name": "Maki Zenin",
                    "character_id": "maki",
                    "portrait": "https://via.placeholder.com/64x64/228B22/FFFFFF?text=MA",
                }
            ],
        }
    ]
    out = sanitize_turn_log_for_client(log, "jjk")
    assert out[0]["characters"][0]["portrait"] == ""
