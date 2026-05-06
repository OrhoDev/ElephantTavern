import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENGINE_DIR = ROOT / "engine"

def clean_file(path: Path):
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Match the try/except block
    # Pattern:
    # try:
    #     from engine.XYZ import ABC
    # except ImportError:
    #     from XYZ import ABC
    
    pattern = re.compile(
        r'try:\s*\n(\s+)(from engine\..*|import engine\..*)\n\s*except ImportError:\s*\n(?:\s+.*\n)*',
        re.MULTILINE
    )
    
    def replacer(match):
        indent = match.group(1)
        import_stmt = match.group(2)
        # Remove extra whitespace/indentation from the import stmt inside the try
        clean_stmt = import_stmt.strip()
        # Return it without the try/except, matching the block's start indentation
        # Actually, let's just return the import statement itself.
        return f"{clean_stmt}\n"

    new_content = pattern.sub(replacer, content)
    
    if new_content != content:
        print(f"Cleaning imports in {path.relative_to(ROOT)}")
        with open(path, 'w', encoding='utf-8') as f:
            f.write(new_content)

def run():
    for root, dirs, files in os.walk(ENGINE_DIR):
        for file in files:
            if file.endswith(".py"):
                clean_file(Path(root) / file)

if __name__ == "__main__":
    run()
