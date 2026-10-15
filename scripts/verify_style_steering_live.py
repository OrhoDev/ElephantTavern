"""Live style-steering summarizer smoke test (routing chain + Cursor dev fallback)."""

from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.keys import load_keys

load_keys()

from engine.dev_cursor_llm import cursor_dev_status_line
from engine.llm_router import ask_sync, make_style_steering_ask_fn
from engine.style_steering import (
    SUMMARIZER_SYSTEM,
    build_style_steering_block,
    build_summarizer_user_prompt,
    parse_summarizer_payload,
    sanitize_prefer_bullets,
)


def main() -> int:
    rows = [
        {
            "id": 101,
            "sentiment": "good",
            "note": "mundane dialogue",
            "user_input": "I ask about the dark roast.",
            "narration_excerpt": (
                "Dana wipes the laminate counter with a damp rag before she answers, "
                "because the filter basket is already loaded and she does not want to brew twice."
            ),
        },
        {
            "id": 102,
            "sentiment": "bad",
            "note": "too choppy",
            "user_input": "We sit in silence.",
            "narration_excerpt": "Kim stares. Ramona waits. Scott fidgets. Nobody speaks.",
        },
    ]
    user_prompt = build_summarizer_user_prompt(rows)
    print("=== cursor dev ===")
    print(cursor_dev_status_line())
    print("\n=== system ===")
    print(SUMMARIZER_SYSTEM)
    print("\n=== user prompt ===")
    print(user_prompt)

    from engine.style_steering import PREFER_SCHEMA

    content, p_tok, c_tok, status = ask_sync(
        "style_steering",
        user_prompt,
        SUMMARIZER_SYSTEM,
        json_schema=PREFER_SCHEMA,
        max_tokens=384,
        temperature=0.2,
    )
    print("\n=== llm response ===")
    print(f"status={status!r} prompt_tokens={p_tok} completion_tokens={c_tok}")
    print(content)

    prefer = sanitize_prefer_bullets(parse_summarizer_payload(content))
    print("\n=== parsed prefer ===")
    print(json.dumps(prefer, indent=2, ensure_ascii=False))

    ctx = {
        "session_prefs": {"style_steering_enabled": True},
        "style_steering_cache": {"prefer": prefer, "refreshed_at": "live-smoke"},
    }
    block = build_style_steering_block(
        ctx,
        exemplars=[{
            "user_input": rows[0]["user_input"],
            "narration": rows[0]["narration_excerpt"][:420],
        }],
    )
    print("\n=== narrator style_steering block ===")
    print(block)

    if not prefer:
        print("\nFAIL: empty prefer list", file=sys.stderr)
        return 1
    blob = str(content or "").strip()
    if blob.startswith("[All providers failed") or blob.startswith("ERROR"):
        print("\nFAIL: LLM call did not succeed", file=sys.stderr)
        return 1
    print("\nOK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
