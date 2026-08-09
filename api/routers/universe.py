from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException

from api.state import GAME_SESSION
from api.validators import default_world_slug as _default_world_slug
from api.validators import validate_world_slug as _validate_world_slug
from engine.universe_manager import get_universe_state, record_global_event

router = APIRouter(tags=["universe"])

@router.get("/universe")
def get_universe(world: str = ""):
    """Get the current universe state for a world."""
    return get_universe_state(world.strip() or _default_world_slug())

@router.post("/universe/event")
def add_universe_event(description: str, world: str = ""):
    """Record a global event in the universe timeline."""
    world_slug = _validate_world_slug(world.strip() or _default_world_slug())
    record_global_event(world_slug, description, session_id=GAME_SESSION.get("session_id"))
    return {"status": "recorded"}

@router.get("/world_web")
def get_world_web():
    """
    Lightweight world-web graph from current context + universe metadata.
    """
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    ctx = GAME_SESSION["context"]
    sm = ctx.get("state_manager")
    world = getattr(sm, "world_name", None) or _default_world_slug()
    uni = get_universe_state(world)

    chars = ctx.get("characters", []) or []
    nodes = []
    edges = []
    seen = set()

    scene_name = ctx.get("scene") or "Current scene"
    nodes.append({"id": "scene:current", "label": scene_name, "kind": "scene"})
    seen.add("scene:current")

    for c in chars:
        nm = c.get("name") or "Unknown"
        cid = f"char:{nm.lower().replace(' ', '_')}"
        if cid not in seen:
            nodes.append({"id": cid, "label": nm, "kind": "character"})
            seen.add(cid)
        edges.append({"id": f"e:{cid}:scene", "source": cid, "target": "scene:current", "label": "present"})
        rels = (c.get("state", {}).get("relationships") or {})
        if not isinstance(rels, dict):
            rels = {}
        for target, status in rels.items():
            tid = f"char:{str(target).lower().replace(' ', '_')}"
            if tid not in seen:
                nodes.append({"id": tid, "label": str(target), "kind": "character"})
                seen.add(tid)
            edges.append({
                "id": f"e:{cid}:{tid}:{status}",
                "source": cid,
                "target": tid,
                "label": str(status)[:48] or "relationship",
            })

    for i, ev in enumerate((uni.get("global_events") or [])[-20:]):
        eid = f"event:{i}"
        if isinstance(ev, dict):
            label = str(ev.get("description") or "event")
        else:
            label = str(ev or "event")
        nodes.append({"id": eid, "label": label[:80], "kind": "event"})
        edges.append({"id": f"e:scene:{eid}", "source": "scene:current", "target": eid, "label": "timeline"})

    return {
        "world": world,
        "nodes": nodes,
        "edges": edges,
    }

