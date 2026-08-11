"""Measure the back-compat surface: code kept alive only by tests or by nothing.

A closed single-app codebase has no external API consumers, so aliases and
modules retained "for backward compatibility" are pure carrying cost. This
prints how much of the tree falls into that category. Run from the repo root:

    python scripts/audit_legacy_surface.py
"""

from __future__ import annotations

import pathlib
import re

SKIP = ("__pycache__", "node_modules", ".venv", "quarantine", "dist")
ALIAS_RE = re.compile(r"^(\w+)\s*=\s*(\w+)\s*$")
LEGACY_MARKER = re.compile(r"legacy|backward|back-compat|deprecated", re.IGNORECASE)


def _files(area: str):
    for path in pathlib.Path(area).rglob("*.py"):
        if not any(skip in str(path) for skip in SKIP):
            yield path


def main() -> int:
    backend = {p: p.read_text(encoding="utf-8", errors="ignore") for p in _files("engine")}
    backend.update({p: p.read_text(encoding="utf-8", errors="ignore") for p in _files("api")})
    tests = {p: p.read_text(encoding="utf-8", errors="ignore") for p in _files("tests")}
    test_text = "\n".join(tests.values())

    print("--- module-level aliases under a legacy/deprecated comment ---")
    live = dead = 0
    for path, text in backend.items():
        lines = text.splitlines()
        for i, line in enumerate(lines):
            match = ALIAS_RE.match(line)
            if not match:
                continue
            context = "\n".join(lines[max(0, i - 2) : i])
            if not LEGACY_MARKER.search(context):
                continue
            name = match.group(1)
            word = re.compile(rf"\b{re.escape(name)}\b")
            elsewhere = sum(
                len(word.findall(t)) for other, t in backend.items() if other != path
            )
            in_tests = bool(word.search(test_text))
            status = "live" if elsewhere else ("test-only" if in_tests else "DEAD")
            live += 1 if elsewhere else 0
            dead += 0 if elsewhere else 1
            print(f"{status:<10} {path}::{name}  (refs elsewhere={elsewhere})")

    print(f"\nlegacy aliases: {live} live, {dead} dead/test-only\n")

    print("--- modules whose only consumers are tests ---")
    total_dead_lines = 0
    for path, text in backend.items():
        module = ".".join(path.with_suffix("").parts)
        stem = path.stem
        imported_by = [
            other
            for other, t in backend.items()
            if other != path and re.search(rf"\b{re.escape(stem)}\b", t)
        ]
        if imported_by:
            continue
        if re.search(rf"\b{re.escape(stem)}\b", test_text):
            n = len(text.splitlines())
            total_dead_lines += n
            print(f"test-only module  {module:<44} {n:>5} lines")

    print(f"\nlines of production code kept alive only by tests: {total_dead_lines}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
