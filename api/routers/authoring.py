from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api.state import GAME_SESSION
from api.validators import validate_world_slug as _validate_world_slug
from engine import authoring as world_authoring
from engine.paths import data_root

_PROJECT_ROOT = data_root()

router = APIRouter(tags=["authoring"])

class AuthoringCreateWorld(BaseModel):
    world_slug: str
    display_name: str
    system_directive: str = ""
    narrator_style: str = ""
    setting_blob: str = ""
    world_json_key: str = "setting"
    magic_system_label: str = "special ability"
    ultimate_label: str = "ultimate move"
    health_label: str = "HP"
    resource_label: str = "Stamina"
    include_second_resource: bool = True
    overwrite: bool = False

class AuthoringCharacterBody(BaseModel):
    world: str
    name: str
    slug: Optional[str] = None
    portrait: Optional[str] = None
    age: Optional[Any] = None
    gender: Optional[str] = None
    height: Optional[str] = None
    species: Optional[str] = None
    eye_color: Optional[str] = None
    fav_food: Optional[str] = None
    appearance: Optional[str] = None
    personality: Optional[str] = None
    psychology_and_rp: Optional[str] = None
    speech_style: Optional[str] = None
    combat_behavior: Optional[str] = None
    activity_style: Optional[str] = None
    goals: Optional[str] = None
    enemies: Optional[str] = None
    relationships: Optional[str] = None
    conditions: Optional[str] = None
    base_techniques: Optional[str] = None
    unlocked_techniques: Optional[str] = None
    form: Optional[str] = None
    dialogue_templates: Optional[str] = None

class AuthoringTechniquesBody(BaseModel):
    world: str
    text: str
    replace: bool = False

@router.post("/authoring/create-world")
def authoring_create_world(body: AuthoringCreateWorld):
    """
    Create worlds/<slug>/ with config.json, world.json, empty characters/techniques,
    starter examples.json, and universe.json. Pure JSON - no LLM.
    """
    slug = _validate_world_slug(body.world_slug)
    root = os.path.join(str(_PROJECT_ROOT), "worlds", slug)
    cfg = os.path.join(root, "config.json")
    if os.path.exists(cfg) and not body.overwrite:
        raise HTTPException(
            status_code=409,
            detail="That world id already exists. Choose another id or pass overwrite=true (rewrites core files).",
        )
    try:
        world_authoring.create_world_bundle(
            body.world_slug.strip().lower(),
            body.display_name.strip(),
            system_directive=body.system_directive,
            narrator_style=body.narrator_style,
            setting_blob=body.setting_blob,
            world_json_key=body.world_json_key or "setting",
            magic_system_label=body.magic_system_label,
            ultimate_label=body.ultimate_label,
            health_label=body.health_label,
            resource_label=body.resource_label,
            include_second_resource=body.include_second_resource,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "created", "world": body.world_slug.strip().lower()}

@router.post("/authoring/character")
def authoring_upsert_character(body: AuthoringCharacterBody):
    """Merge one character into worlds/<world>/characters.json from form-shaped fields."""
    w = _validate_world_slug(body.world)
    data = body.model_dump(exclude={"world"})
    try:
        key, char = world_authoring.build_character_record(data)
        world_authoring.merge_character_into_file(w, key, char)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    from engine.studio.world_authoring import safe_mark_studio_dirty_if_active

    safe_mark_studio_dirty_if_active(GAME_SESSION, body.world.strip().lower())
    return {"status": "saved", "world": body.world, "key": key, "name": char["name"]}

@router.post("/authoring/techniques")
def authoring_merge_techniques(body: AuthoringTechniquesBody):
    """Parse free text into techniques.json entries."""
    try:
        world_slug = _validate_world_slug(body.world)
        parsed = world_authoring.parse_techniques_blob(body.text)
        if not parsed:
            raise HTTPException(status_code=400, detail="No techniques parsed. Use 'Name | description' per line or blocks separated by blank lines.")
        n = world_authoring.merge_techniques_into_file(world_slug, parsed, replace=body.replace)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    from engine.studio.world_authoring import safe_mark_studio_dirty_if_active

    safe_mark_studio_dirty_if_active(GAME_SESSION, body.world.strip().lower())
    return {"status": "saved", "world": body.world, "count": n}

