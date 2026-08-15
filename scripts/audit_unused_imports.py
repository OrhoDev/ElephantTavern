"""Report imported names that never appear again in the same module.

Star imports and re-export modules (anything defining __all__) are skipped, since
an unreferenced name there is deliberate public surface. Run from the repo root:

    python scripts/audit_unused_imports.py [path ...]
"""

from __future__ import annotations

import ast
import pathlib
import sys

SKIP = ("__pycache__", "node_modules", ".venv", "quarantine", "dist")


def _targets(argv):
    roots = argv or ["engine", "api"]
    for root in roots:
        path = pathlib.Path(root)
        if path.is_file():
            yield path
        else:
            for found in path.rglob("*.py"):
                if not any(skip in str(found) for skip in SKIP):
                    yield found


def main(argv) -> int:
    findings = 0
    for path in _targets(argv):
        text = path.read_text(encoding="utf-8", errors="ignore")
        try:
            tree = ast.parse(text, str(path))
        except SyntaxError as exc:
            print(f"SYNTAX  {path}: {exc}")
            findings += 1
            continue
        if any(
            isinstance(node, ast.Assign)
            and any(getattr(t, "id", "") == "__all__" for t in node.targets)
            for node in tree.body
        ):
            continue

        imported: dict[str, int] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported[(alias.asname or alias.name).split(".")[0]] = node.lineno
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name != "*":
                        imported[alias.asname or alias.name] = node.lineno

        used = {
            node.id for node in ast.walk(tree) if isinstance(node, ast.Name)
        } | {
            node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
        }
        # attribute bases (module.thing) and string annotations
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                base = node
                while isinstance(base, ast.Attribute):
                    base = base.value
                if isinstance(base, ast.Name):
                    used.add(base.id)

        for name, lineno in sorted(imported.items(), key=lambda kv: kv[1]):
            if name in used or name == "annotations":
                continue
            # conservative: a bare textual mention (annotations, docstrings) counts
            if text.count(name) > 1:
                continue
            print(f"UNUSED  {path}:{lineno}  {name}")
            findings += 1

    print(f"\n{findings} finding(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
