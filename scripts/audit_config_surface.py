"""Report configuration keys that nothing in the codebase reads.

Config knobs that are written but never consumed are the clearest signal of
speculative generality: they look like tuning surface, but turning them does
nothing. Run from the repo root:

    python scripts/audit_config_surface.py
"""

from __future__ import annotations

import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import engine._module_shims  # noqa: F401  (installs quarantined-module aliases)


def _source_text() -> str:
    out = []
    for area in ("engine", "api"):
        for path in pathlib.Path(area).rglob("*.py"):
            if "__pycache__" in str(path):
                continue
            out.append(path.read_text(encoding="utf-8", errors="ignore"))
    return "\n".join(out)


def _report(label: str, keys, src: str, pattern: str, threshold: int = 1) -> list[str]:
    print(f"--- {label} ---")
    dead = []
    for key in sorted(keys):
        hits = len(re.findall(pattern.format(key=re.escape(key)), src))
        if hits <= threshold:
            dead.append(key)
        print(f"{'DEAD' if hits <= threshold else 'ok  '}  {key:<34} {hits}")
    print()
    return dead


def main() -> int:
    src = _source_text()

    from engine.context.runtime import TOKEN_ECONOMY_PRESETS
    from engine.nce.models import NceConfig
    from engine.prompt_budget import WaterfallSettings

    te_keys = set()
    for preset in TOKEN_ECONOMY_PRESETS.values():
        te_keys |= set(preset)

    dead_te = _report("token_economy preset keys", te_keys, src, r"[\"']{key}[\"']")
    dead_nce = _report(
        "NceConfig fields",
        NceConfig.__dataclass_fields__,
        src,
        r"(?:cfg|config|self\.config)\.{key}\b",
        threshold=0,
    )
    dead_wf = _report(
        "WaterfallSettings fields",
        WaterfallSettings.__dataclass_fields__,
        src,
        r"(?:settings|budget|self)\.{key}\b",
        threshold=0,
    )

    total = len(dead_te) + len(dead_nce) + len(dead_wf)
    print(f"unread keys: token_economy={dead_te} nce={dead_nce} waterfall={dead_wf}")
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
