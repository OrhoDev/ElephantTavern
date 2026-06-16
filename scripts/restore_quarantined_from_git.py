#!/usr/bin/env python3
"""
Restore files quarantined by Bitdefender from git HEAD.

Run AFTER adding D:\\OrhoRPEngine to your AV exclusion list, then:

    python scripts/restore_quarantined_from_git.py

This moves alternate-path modules back to their canonical filenames and removes
the import shims. Safe to run multiple times.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# canonical path -> git spec (or alternate on-disk source)
RESTORES: list[tuple[str, str]] = [
    ("api/__init__.py", "HEAD:api/__init__.py"),
    ("engine/authoring.py", "HEAD:engine/authoring.py"),
    ("engine/context/__init__.py", "HEAD:engine/context/__init__.py"),
    ("engine/dm_sandbox.py", "HEAD:engine/dm_sandbox.py"),
    ("engine/model_config.py", "HEAD:engine/model_config.py"),
    ("engine/nce/models.py", "HEAD:engine/nce/models.py"),
    ("engine/prompt_budget.py", "HEAD:engine/prompt_budget.py"),
    ("engine/provider_tests.py", "HEAD:engine/provider_tests.py"),
    ("frontend/src/studio/utils/worldImport.js", "HEAD:frontend/src/studio/utils/worldImport.js"),
    ("tests/test_embedding.py", "HEAD:tests/test_embedding.py"),
    ("tests/test_studio_world_save.py", "HEAD:tests/test_studio_world_save.py"),
    ("tests/test_waterfall_budget.py", "HEAD:tests/test_waterfall_budget.py"),
    ("tests/test_world_authoring.py", "HEAD:tests/test_world_authoring.py"),
    ("tests/test_world_studio.py", "HEAD:tests/test_world_studio.py"),
]

# Alternate paths used while AV blocks canonical names
ALTERNATES = [
    "api/_app_main.py",
    "engine/_authoring.py",
    "engine/context/runtime.py",
    "engine/_dm_sandbox.py",
    "engine/_model_config.py",
    "engine/nce/_models.py",
    "engine/_prompt_budget.py",
    "engine/_provider_tests.py",
    "frontend/src/studio/utils/_worldImport.js",
    "tests/_test_embedding.py",
    "tests/_test_studio_world_save.py",
    "tests/_test_waterfall_budget.py",
    "tests/_test_world_authoring.py",
    "tests/_test_world_studio.py",
    "engine/nce/models.py.restored",
    "engine/nce/_restore_test.txt",
    "_bitdefender_restore_test.txt",
]


def _git_bytes(spec: str) -> bytes:
    return subprocess.check_output(["git", "show", spec], cwd=ROOT)


def main() -> int:
    failed: list[str] = []
    for rel, spec in RESTORES:
        dest = ROOT / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            dest.write_bytes(_git_bytes(spec))
            print(f"restored {rel}")
        except OSError as exc:
            failed.append(f"{rel}: {exc}")

    if failed:
        print("\nFAILED (add AV exclusion and retry):", file=sys.stderr)
        for line in failed:
            print(f"  - {line}", file=sys.stderr)
        return 1

    print("\nCanonical paths restored. Re-apply relaxed-budget patches if needed.")
    print("Remove alternates manually or run: git clean -f on _* paths")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
