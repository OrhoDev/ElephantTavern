import ast
from pathlib import Path

source_path = Path(r"d:\OrhoRPEngine\engine\studio_ops.py")
with open(source_path, "r", encoding="utf-8") as f:
    source_code = f.read()

tree = ast.parse(source_code)

def get_node_source(node):
    lines = source_code.splitlines()
    # Handle end_lineno possibly being None
    end_lineno = getattr(node, 'end_lineno', node.lineno)
    node_lines = lines[node.lineno - 1 : end_lineno]
    return "\n".join(node_lines)

media_funcs = {
    "detect_image_ext", "remove_existing_portrait_variants", "library_portraits_dir", 
    "portrait_dir", "world_tracks_dir", "world_cover_dir", "list_world_track_files", 
    "load_music_metadata_file", "save_music_metadata_file", "sanitize_track_filename", 
    "write_world_track_file", "delete_world_track_file", "set_track_mood_tags", 
    "find_portrait_path", "resolve_play_portrait_url", "find_world_cover_path",
    "STANDALONE_SLUG", "PORTRAIT_EXT_RE", "TRACK_AUDIO_EXT", "TRACK_NAME_SAFE_RE", "PORTRAIT_EXTS"
}

library_funcs = {
    "library_characters_path", "migrate_characters_to_library", "list_studio_characters", 
    "list_personas", "find_persona_by_id", "ensure_standalone_character_key", 
    "ensure_standalone_chat_clone", "load_character", "save_studio_character", "unlink_character"
}

world_funcs = {
    "ensure_standalone_world", "world_exists", "mark_studio_dirty_if_active", 
    "reload_game_session_state_from_disk", "load_config", "save_config", 
    "studio_world_payload", "write_techniques_file", "merge_world_lore_chunks"
}

media_code = []
library_code = []
world_code = []

# Global Assignments
for node in tree.body:
    if isinstance(node, ast.Assign):
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id in media_funcs:
                media_code.append(get_node_source(node))
            elif isinstance(target, ast.Name) and target.id in library_funcs:
                library_code.append(get_node_source(node))
            elif isinstance(target, ast.Name) and target.id in world_funcs:
                world_code.append(get_node_source(node))

# Functions
for node in tree.body:
    if isinstance(node, ast.FunctionDef):
        if node.name in media_funcs:
            media_code.append(get_node_source(node))
        elif node.name in library_funcs:
            library_code.append(get_node_source(node))
        elif node.name in world_funcs:
            world_code.append(get_node_source(node))

media_imports = """import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional
from engine.authoring import WORLDS_DIR
"""

library_imports = """import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional
from datetime import datetime
from engine.authoring import WORLDS_DIR, list_world_ids
from engine.studio.media_manager import find_portrait_path, remove_existing_portrait_variants, library_portraits_dir
from engine.studio.world_authoring import ensure_standalone_world
STANDALONE_SLUG = "standalone"
"""

world_imports = """import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from engine.authoring import WORLDS_DIR
from engine.state_manager import StateManager
from engine.studio.media_manager import list_world_track_files, load_music_metadata_file, find_world_cover_path
STANDALONE_SLUG = "standalone"
"""

Path(r"d:\OrhoRPEngine\engine\studio\media_manager.py").write_text(media_imports + "\n\n" + "\n\n".join(media_code), encoding="utf-8")
Path(r"d:\OrhoRPEngine\engine\studio\library_manager.py").write_text(library_imports + "\n\n" + "\n\n".join(library_code), encoding="utf-8")
Path(r"d:\OrhoRPEngine\engine\studio\world_authoring.py").write_text(world_imports + "\n\n" + "\n\n".join(world_code), encoding="utf-8")

print("Studio operations refactored successfully.")
