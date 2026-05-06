import os
import re
from pathlib import Path

def fix_imports_in_file(filepath: Path):
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()

    # We want to replace this pattern:
    # try:
    #     from engine.XYZ import ABC
    # except ImportError:
    #     from XYZ import ABC
    
    # Or variations like:
    # try:
    #     from engine.XYZ import ABC
    # except ImportError:
    #     from XYZ import ABC  # type: ignore
    
    # We will look for try blocks that contain 'from engine.' and an 'except ImportError:' block.
    # We will use regex to find and replace.
    
    pattern = re.compile(
        r'([ \t]*)try:\n[ \t]+(from engine\.[^\n]+|import engine\.[^\n]+)\n[ \t]*except ImportError:\n(?:[ \t]+[^\n]+\n)*',
        re.MULTILINE
    )
    
    def replacer(match):
        indent = match.group(1)
        import_stmt = match.group(2)
        # Just return the original import statement with the correct indentation
        return f"{indent}{import_stmt}\n"

    new_content = pattern.sub(replacer, content)
    
    if new_content != content:
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(new_content)
        print(f"Fixed imports in {filepath.name}")

if __name__ == '__main__':
    engine_dir = Path(r'd:\OrhoRPEngine\engine')
    for f in engine_dir.rglob('*.py'):
        fix_imports_in_file(f)
    
    # Also check api.py and main.py
    for f in [Path(r'd:\OrhoRPEngine\api.py'), Path(r'd:\OrhoRPEngine\main.py')]:
        if f.exists():
            fix_imports_in_file(f)
