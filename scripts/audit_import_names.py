"""Check that every import really resolves, ours and other people's.

Function-level imports only fail when that line runs, so a removed re-export can
hide until a player hits it. This resolves all of them without calling anything.
The same goes for a package that requirements.txt forgot: the code that needs it
only fails for players who pick that provider.

  python scripts/audit_import_names.py
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("api", "engine", "desktop", "scripts", "tests")


# Scripts kept out of git (see .gitignore); tests that need them skip themselves.
LOCAL_ONLY = {"scripts.llm_user_sim", "scripts.narration_format_ab"}
# Nothing imports this module and its prompt getter was removed.
UNUSED_FILES = {"engine/analyst/durable_gate.py"}


def _files() -> list[str]:
    out = subprocess.check_output(["git", "ls-files", "*.py"], cwd=ROOT, text=True)
    return [f for f in out.splitlines() if (ROOT / f).is_file() and f not in UNUSED_FILES]


def _absolute(rel: str, node: ast.ImportFrom) -> str:
    if not node.level:
        return node.module or ""
    package = list(Path(rel).with_suffix("").parts[:-1])
    base = package[: len(package) - (node.level - 1)]
    return ".".join(base + ([node.module] if node.module else []))


def missing_names() -> list[str]:
    sys.path.insert(0, str(ROOT))
    problems: list[str] = []
    for rel in _files():
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8-sig"), filename=rel)
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            target = _absolute(rel, node)
            if target.split(".")[0] not in PACKAGES or target in LOCAL_ONLY:
                continue
            try:
                module = importlib.import_module(target)
            except ImportError as ex:
                problems.append(f"{rel}:{node.lineno}: cannot import {target} ({ex})")
                continue
            for alias in node.names:
                if alias.name == "*" or hasattr(module, alias.name):
                    continue
                try:
                    importlib.import_module(f"{target}.{alias.name}")
                except ImportError:
                    problems.append(f"{rel}:{node.lineno}: {target} has no {alias.name!r}")
    return problems


# The code works without these.
OPTIONAL_PACKAGES = {"psutil", "tkinter"}


def missing_packages() -> list[str]:
    """Packages the app imports that a plain install does not bring."""
    problems: list[str] = []
    for rel in _files():
        if rel.split("/")[0] not in {"api", "engine"}:
            continue
        for node in ast.walk(ast.parse((ROOT / rel).read_text(encoding="utf-8-sig"), filename=rel)):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                names = [node.module or ""]
            else:
                continue
            for name in names:
                top = name.split(".")[0]
                if top in PACKAGES or top in OPTIONAL_PACKAGES or importlib.util.find_spec(top):
                    continue
                problems.append(f"{rel}:{node.lineno}: {top} is not installed; is it in requirements.txt?")
    return problems


def main() -> int:
    problems = missing_names() + missing_packages()
    for line in problems:
        print(line)
    print(f"{len(problems)} unresolved import(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
