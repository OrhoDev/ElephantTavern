import os
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND_DIRS = [ROOT / "api", ROOT / "engine", ROOT]
EXCLUDE_DIRS = [ROOT / "tests", ROOT / "node_modules", ROOT / "frontend", ROOT / "venv", ROOT / ".git"]

def should_exclude(path: Path) -> bool:
    for ex in EXCLUDE_DIRS:
        if ex in path.parents or ex == path:
            return True
    return False

def get_py_files():
    py_files = []
    for d in BACKEND_DIRS:
        if d.is_file():
            if d.suffix == ".py" and not should_exclude(d):
                py_files.append(d)
        else:
            for root, _, files in os.walk(d):
                rpath = Path(root)
                if should_exclude(rpath):
                    continue
                for f in files:
                    if f.endswith(".py"):
                        py_files.append(rpath / f)
    return list(set(py_files))

def scan_duplicates_and_syntax():
    files = get_py_files()
    report = []
    
    # Track definitions for orphan detection
    all_defs = {}  # {name: [files]}
    all_calls = set()
    all_imports = {} # {file: [imported_names]}
    
    for f in files:
        rel = f.relative_to(ROOT)
        try:
            with open(f, 'r', encoding='utf-8') as file_obj:
                content = file_obj.read()
        except Exception as e:
            report.append(f"ERROR: Could not read {rel}: {e}")
            continue
            
        # Check for duplicate function/class definitions
        try:
            tree = ast.parse(content)
        except SyntaxError as e:
            report.append(f"SYNTAX ERROR in {rel} at line {e.lineno}, col {e.offset}: {e.text.strip() if e.text else ''} ({e.msg})")
            continue
            
        defined_names = set()
        duplicates = set()
        
        # Simple AST walker for top-level definitions
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = node.name
                if name in defined_names:
                    duplicates.add(name)
                defined_names.add(name)
                all_defs.setdefault(name, []).append((rel, node.lineno))
                
            # Collect imports
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    all_imports.setdefault(rel, []).append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                for alias in node.names:
                    all_imports.setdefault(rel, []).append(f"{module}.{alias.name}")
                    
        if duplicates:
            report.append(f"DUPLICATE DEFINITIONS in {rel}: {', '.join(duplicates)}")
            
        # Collect calls (rough regex approach or AST Name walker)
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                all_calls.add(node.id)
            elif isinstance(node, ast.Attribute):
                all_calls.add(node.attr)
                
    return report, all_defs, all_calls, all_imports

def scan_todos_and_comments():
    files = get_py_files()
    todos = []
    hardcoded = []
    
    todo_re = re.compile(r"#\s*(TODO|FIXME|HACK|BUG)\b", re.IGNORECASE)
    key_re = re.compile(r"(api_key|password|secret|token)\s*=\s*['\"][a-zA-Z0-9_\-]{16,}['\"]", re.IGNORECASE)
    
    for f in files:
        rel = f.relative_to(ROOT)
        try:
            with open(f, 'r', encoding='utf-8') as file_obj:
                for idx, line in enumerate(file_obj, 1):
                    if todo_re.search(line):
                        todos.append((rel, idx, line.strip()))
                    if key_re.search(line):
                        hardcoded.append((rel, idx, line.strip()))
        except Exception:
            pass
            
    return todos, hardcoded

def scan_instructor_usages():
    files = get_py_files()
    instructor_uses = []
    for f in files:
        rel = f.relative_to(ROOT)
        try:
            with open(f, 'r', encoding='utf-8') as file_obj:
                content = file_obj.read()
                if "import instructor" in content or "from instructor" in content:
                    instructor_uses.append(rel)
        except Exception:
            pass
    return instructor_uses

def main():
    print("Starting deep scan of Python backend...")
    dups, defs, calls, imports = scan_duplicates_and_syntax()
    todos, hardcoded = scan_todos_and_comments()
    instructors = scan_instructor_usages()
    
    print("\n--- SYNTAX AND DUPLICATION ISSUES ---")
    for d in dups:
        print(d)
        
    print("\n--- TODOs / FIXMEs ---")
    for f, line, text in todos[:50]:
        print(f"[{f}:{line}] {text}")
    if len(todos) > 50:
        print(f"... and {len(todos)-50} more")
        
    print("\n--- HARDCODED SECRETS ---")
    for f, line, text in hardcoded:
        print(f"[{f}:{line}] {text}")
        
    print("\n--- INSTRUCTOR PACKAGE USAGE ---")
    if instructors:
        print("WARNING: Found 'instructor' package import in:")
        for inst in instructors:
            print(f"  {inst}")
    else:
        print("OK: No 'instructor' package usage found.")
        
    # Find potential orphans
    print("\n--- POTENTIAL ORPHAN FUNCTIONS (DEFINED BUT NOT CALLED ANYWHERE IN BACKEND) ---")
    orphans = []
    for name, locs in defs.items():
        # exclude common python builtins, pytest fixtures, fastapi router, app etc.
        if name.startswith("test_") or name.startswith("fixture_") or name.startswith("_"):
            continue
        if name in {"app", "router", "main", "run", "handler", "get", "post", "put", "delete", "options", "patch"}:
            continue
        if name not in calls:
            for rel, lineno in locs:
                orphans.append((rel, lineno, name))
                
    for rel, line, name in sorted(orphans)[:50]:
         print(f"[{rel}:{line}] {name}")
    if len(orphans) > 50:
        print(f"... and {len(orphans)-50} more potential orphans")

if __name__ == "__main__":
    main()
