"""Find backend functions and classes that nothing outside their own module uses.

Reports two buckets:
  UNUSED    - no reference anywhere else, including tests (dead code candidate)
  TEST-ONLY - referenced only by tests (kept alive by its own test)

Names are matched textually, so dynamic dispatch (getattr, router decorators,
string-keyed registries) can produce false positives. Treat this as a triage
list, not a delete list. Run from the repo root:

    python scripts/audit_unused_functions.py
"""

from __future__ import annotations

import ast
import pathlib
import re
import sys

SKIP_DIRS = ("__pycache__", "node_modules", ".venv", "quarantine", "dist")
# Framework entry points and conventional hooks are called by name elsewhere.
EXEMPT_PREFIXES = ("test_", "_pytest", "main")
EXEMPT_EXACT = {"main", "install", "app"}


def _iter_sources(areas):
    for area in areas:
        for path in pathlib.Path(area).rglob("*.py"):
            if any(skip in str(path) for skip in SKIP_DIRS):
                continue
            yield path


def _definitions(path: pathlib.Path):
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
    except SyntaxError:
        return
    for node in tree.body:  # module level only
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            decorators = " ".join(
                ast.unparse(d) for d in getattr(node, "decorator_list", [])
            )
            yield node.name, decorators


def main() -> int:
    backend = list(_iter_sources(("engine", "api")))
    tests = list(_iter_sources(("tests",)))

    backend_text = {p: p.read_text(encoding="utf-8", errors="ignore") for p in backend}
    test_text = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in tests)

    unused, test_only = [], []
    for path, defs in ((p, list(_definitions(p))) for p in backend):
        for name, decorators in defs:
            if name in EXEMPT_EXACT or name.startswith(EXEMPT_PREFIXES):
                continue
            # Route handlers are invoked by the framework, not by name.
            if "router." in decorators or "app." in decorators:
                continue
            word = re.compile(rf"\b{re.escape(name)}\b")
            elsewhere = sum(
                len(word.findall(text)) for other, text in backend_text.items() if other != path
            )
            if elsewhere:
                continue
            own = len(word.findall(backend_text[path]))
            if own > 1:  # used within its own module beyond the definition line
                continue
            (test_only if word.search(test_text) else unused).append(f"{path}::{name}")

    for label, rows in (("UNUSED (no reference anywhere)", unused), ("TEST-ONLY", test_only)):
        print(f"--- {label}: {len(rows)} ---")
        for row in sorted(rows):
            print("   ", row)
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
