"""Enable Cursor dev LLM primary mode in data .env (no secrets printed)."""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from dotenv import dotenv_values

from engine.paths import env_path


def main() -> None:
    p = env_path()
    existing = {k: v for k, v in dotenv_values(p).items() if v is not None} if p.exists() else {}
    existing["ET_ALLOW_DEV_CURSOR_LLM"] = "1"
    existing["ET_CURSOR_LLM_PRIMARY"] = "1"
    lines = []
    for key, value in existing.items():
        safe = str(value).replace('"', '\\"')
        lines.append(f'{key}="{safe}"')
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        f"Updated {p} (ET_CURSOR_LLM_PRIMARY=1). "
        "The Play router no longer calls Cursor; this flag is unused."
    )


if __name__ == "__main__":
    main()
