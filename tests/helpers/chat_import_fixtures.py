"""Sample SillyTavern / CAI Tools bytes for import tests."""

from __future__ import annotations

import json


def st_jsonl() -> bytes:
    header = {
        "user_name": "Jordan",
        "character_name": "Nyx",
        "create_date": 1,
        "chat_metadata": {},
    }
    lines = [
        json.dumps(header),
        json.dumps(
            {
                "name": "Nyx",
                "is_user": False,
                "mes": "The alley is quiet.",
                "send_date": "January 1, 2024 12:00am",
                "swipes": ["ignored swipe"],
                "gen_started": True,
            }
        ),
        json.dumps(
            {
                "name": "Jordan",
                "is_user": True,
                "mes": '*nods* "Just passing through."',
            }
        ),
        json.dumps(
            {
                "name": "Nyx",
                "is_user": False,
                "mes": 'Nyx: "Papers, then."',
            }
        ),
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


def cai_tools_json() -> bytes:
    return json.dumps(
        {
            "histories": {
                "histories": [
                    {
                        "msgs": [
                            {"src": {"is_human": True, "name": "You"}, "text": "Hey."},
                            {
                                "src": {"is_human": False, "name": "Nyx"},
                                "text": "Keep your voice down.",
                            },
                        ]
                    }
                ]
            }
        }
    ).encode("utf-8")


_st_jsonl = st_jsonl
_cai_tools_json = cai_tools_json
