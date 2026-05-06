import re
from pathlib import Path

media_funcs = {
    "detect_image_ext", "remove_existing_portrait_variants", "library_portraits_dir", 
    "portrait_dir", "world_tracks_dir", "world_cover_dir", "list_world_track_files", 
    "load_music_metadata_file", "save_music_metadata_file", "sanitize_track_filename", 
    "write_world_track_file", "delete_world_track_file", "set_track_mood_tags", 
    "find_portrait_path", "resolve_play_portrait_url", "find_world_cover_path"
}

library_funcs = {
    "library_characters_path", "migrate_characters_to_library", "list_studio_characters", 
    "list_personas", "find_persona_by_id", "ensure_standalone_character_key", 
    "ensure_standalone_chat_clone", "load_character", "save_studio_character", "unlink_character",
    "load_config" # imported into library manager, although originally in world authoring, wait, actually I should check where it went in the target files.
}

world_funcs = {
    "ensure_standalone_world", "world_exists", "mark_studio_dirty_if_active", 
    "reload_game_session_state_from_disk", "load_config", "save_config", 
    "studio_world_payload", "write_techniques_file", "merge_world_lore_chunks"
}

def fix_imports_in_file(path):
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Find all "from engine.studio_ops import XXX"
    def replacer(match):
        imports_str = match.group(1)
        imports = [x.strip() for x in imports_str.split(',') if x.strip()]
        
        media_i = []
        lib_i = []
        world_i = []
        for imp in imports:
            # handle cases where there might be parentheses or backslashes
            imp = imp.replace('(', '').replace(')', '').strip()
            if not imp: continue
            
            if imp in media_funcs: media_i.append(imp)
            elif imp in world_funcs: world_i.append(imp)
            elif imp in library_funcs: lib_i.append(imp)
            else:
                # Fallback to library manager if unsure
                lib_i.append(imp)
                
        out = []
        if media_i: out.append(f"from engine.studio.media_manager import {', '.join(media_i)}")
        if lib_i: out.append(f"from engine.studio.library_manager import {', '.join(lib_i)}")
        if world_i: out.append(f"from engine.studio.world_authoring import {', '.join(world_i)}")
        
        return "\n".join(out)

    # We need to handle multi-line imports too.
    # regex to match "from engine.studio_ops import A, B, C"
    # taking into account possible newlines inside parens.
    new_content = re.sub(r'from engine\.studio_ops import \(([^)]+)\)', replacer, content)
    new_content = re.sub(r'from engine\.studio_ops import ([^\n]+)', replacer, new_content)
    
    # fix the specific error in home_catalog.py
    new_content = re.sub(r'from studio_ops import ([^\n]+)', replacer, new_content)
    
    with open(path, 'w', encoding='utf-8') as f:
        f.write(new_content)

for p in [Path('d:/OrhoRPEngine/api.py'), Path('d:/OrhoRPEngine/engine/home_catalog.py'), Path('d:/OrhoRPEngine/engine/state_manager.py')]:
    fix_imports_in_file(p)
