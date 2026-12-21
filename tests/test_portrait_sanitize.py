from api.init_runtime import sanitize_characters_for_client, sanitize_turn_log_for_client
from api.play_runtime import sanitize_turn_log_for_persistence


def test_sanitize_strips_placeholder_portrait():
    chars = [
        {
            "name": "Guild Officer Kesh",
            "character_id": "guild_officer_kesh",
            "portrait": "https://via.placeholder.com/64x64/228B22/FFFFFF?text=MA",
        }
    ]
    out = sanitize_characters_for_client(chars, "ashfall_crossing")
    assert out[0]["portrait"] == ""


def test_sanitize_turn_log_strips_runtime():
    log = [{"turn": 1, "_runtime": {"draft_contexts": [{"nce_active": []}]}}]
    out = sanitize_turn_log_for_client(log, "ashfall_crossing")
    assert "_runtime" not in out[0]


def test_sanitize_turn_log_strips_placeholder_portraits():
    log = [
        {
            "turn": 1,
            "characters": [
                {
                    "name": "Guild Officer Kesh",
                    "character_id": "guild_officer_kesh",
                    "portrait": "https://via.placeholder.com/64x64/228B22/FFFFFF?text=MA",
                }
            ],
        }
    ]
    out = sanitize_turn_log_for_client(log, "ashfall_crossing")
    assert out[0]["characters"][0]["portrait"] == ""


def test_persist_sanitize_strips_prompt_dumps_and_runtime():
    log = [
        {
            "turn": 1,
            "_runtime": {"draft_contexts": [{"nce_active": []}]},
            "diagnostics": {
                "command_mode": False,
                "narration_prompt": "<turn_frame>huge</turn_frame>",
                "decision_prompt": "Only this person knows:\nGAUNTLET_REN_BASS_STASH_ZX9",
                "prompt_blocks": {"history": "x" * 200},
                "system_prompt": "You are a roleplay engine.",
                "waterfall": {"cap_chars": 24000},
            },
            "drafts": [
                {
                    "panels": [{"type": "narration", "text": "The door yields."}],
                    "narration_prompt": "assembled prompt",
                    "decision_prompt": "Private knowledge:\nGAUNTLET_REN_BASS_STASH_ZX9",
                    "diagnostics": {
                        "prompt_blocks": {"state": "[2] DYNAMIC"},
                        "system_prompt": "compiled",
                        "decision_prompt": "Private knowledge:\nGAUNTLET_REN_BASS_STASH_ZX9",
                        "analyst_pipeline": {"extractions": []},
                    },
                }
            ],
        }
    ]
    out = sanitize_turn_log_for_persistence(log)
    assert "_runtime" in out[0]
    assert isinstance(out[0]["_runtime"].get("draft_contexts"), list)
    diag = out[0]["diagnostics"]
    assert "narration_prompt" not in diag
    assert "decision_prompt" not in diag
    assert "prompt_blocks" not in diag
    assert "system_prompt" not in diag
    assert diag["waterfall"] == {"cap_chars": 24000}
    draft = out[0]["drafts"][0]
    assert "narration_prompt" not in draft
    assert "decision_prompt" not in draft
    assert "prompt_blocks" not in draft["diagnostics"]
    assert "system_prompt" not in draft["diagnostics"]
    assert "decision_prompt" not in draft["diagnostics"]
    assert draft["diagnostics"]["analyst_pipeline"] == {"extractions": []}
    assert log[0]["_runtime"]  # live copy is untouched


def test_public_turn_payload_drops_assembled_prompts_keeps_prompt_blocks():
    from api.play_runtime import public_turn_payload

    entry = {
        "turn": 1,
        "panels": [{"type": "narration", "text": "The door yields."}],
        "diagnostics": {
            "narration_prompt": "<known_secrets>hidden</known_secrets>",
            "decision_prompt": "Only this person knows:\nGAUNTLET_REN_BASS_STASH_ZX9",
            "system_prompt": "compiled",
            "prompt_blocks": {"history": "Ren bought coffee."},
            "waterfall": {"cap_chars": 24000},
        },
        "drafts": [
            {
                "panels": [{"type": "narration", "text": "The door yields."}],
                "decision_prompt": "Private knowledge:\nGAUNTLET_REN_BASS_STASH_ZX9",
                "diagnostics": {
                    "decision_prompt": "Private knowledge:\nGAUNTLET_REN_BASS_STASH_ZX9",
                    "prompt_blocks": {"active_entities": "## Ren Carver"},
                    "analyst_pipeline": {"extractions": []},
                },
            }
        ],
        "active_draft_index": 0,
        "_runtime": {"draft_contexts": [{}]},
    }
    out = public_turn_payload(entry)
    assert "_runtime" not in out
    # Active draft is promoted onto the entry, so top-level diagnostics match it.
    assert "decision_prompt" not in out["diagnostics"]
    assert "narration_prompt" not in out["diagnostics"]
    assert "system_prompt" not in out["diagnostics"]
    assert out["diagnostics"]["prompt_blocks"] == {"active_entities": "## Ren Carver"}
    draft = out["drafts"][0]
    assert "decision_prompt" not in draft
    assert "decision_prompt" not in draft["diagnostics"]
    assert draft["diagnostics"]["prompt_blocks"] == {"active_entities": "## Ren Carver"}
    assert entry["diagnostics"]["decision_prompt"]  # live copy is untouched
