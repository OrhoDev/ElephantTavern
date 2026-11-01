from __future__ import annotations

from fastapi import APIRouter, HTTPException

from api.state import GAME_SESSION
from api.validators import default_world_slug as _default_world_slug

router = APIRouter(tags=["universe"])


@router.get("/world_web")
def get_world_web():
    """Scene and cast graph for the live session."""
    if "context" not in GAME_SESSION:
        raise HTTPException(status_code=400, detail="Game not initialized")
    ctx = GAME_SESSION["context"]
    sm = ctx.get("state_manager")
    world = getattr(sm, "world_name", None) or _default_world_slug()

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

    return {
        "world": world,
        "nodes": nodes,
        "edges": edges,
    }
