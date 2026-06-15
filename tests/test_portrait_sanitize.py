from api.init_runtime import sanitize_characters_for_client, sanitize_turn_log_for_client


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
