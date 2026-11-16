"""Play-surface projection of live systems. Not a second store. No secret bodies."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def project_play_systems(
    context: Optional[dict],
    diagnostics: Optional[dict] = None,
) -> Dict[str, Any]:
    ctx = context if isinstance(context, dict) else {}
    diag = diagnostics if isinstance(diagnostics, dict) else {}
    systems = ctx.get("systems") if isinstance(ctx.get("systems"), dict) else {}
    stage = _stage(ctx, diag)
    take = diag.get("social_take") if isinstance(diag.get("social_take"), dict) else {}
    raw = str(take.get("raw") or "none").strip() or "none"
    kept = str(take.get("kept") or "none").strip() or "none"
    skip = diag.get("analyst_skip") if isinstance(diag.get("analyst_skip"), dict) else {}
    material = diag.get("analyst_material") if isinstance(diag.get("analyst_material"), dict) else {}
    if not material:
        material = ctx.get("_analyst_material") if isinstance(ctx.get("_analyst_material"), dict) else {}
    return {
        "profile": str(ctx.get("play_profile") or "adaptive"),
        "toggles": {
            key: bool(value)
            for key, value in systems.items()
            if isinstance(value, bool)
        },
        "dpr_mode": str(ctx.get("_dpr_mode") or (diag.get("dpr") or {}).get("mode") or "").strip(),
        "combat_active": bool(ctx.get("combat_active")),
        "social": {
            "enabled": bool(stage.get("enabled")),
            "quiet": bool(stage.get("quiet", True)),
            "facts": list(stage.get("facts") or []),
            "legal": list(stage.get("legal") or []),
            "illegal": list(stage.get("illegal") or []),
            "not_true": list(stage.get("not_true") or []),
            "take": {
                "raw": raw,
                "kept": kept,
                "applied": take.get("applied"),
                "vetoed": raw != kept,
            },
        },
        "analyst": {
            "skipped": bool(skip.get("skipped")),
            "reason": str(skip.get("reason") or ""),
            "material": bool(material.get("hit")),
            "material_reason": str(material.get("reason") or ""),
        },
        "secrets": _secrets_firewall(ctx),
        "private_relations": _private_relation_rows(ctx),
        "occupancy": _occupancy(ctx, diag),
        "retrieval": _retrieval(diag),
    }


def snapshot_social_stage(stage: Optional[dict]) -> Dict[str, Any]:
    if not isinstance(stage, dict):
        return {
            "enabled": False,
            "quiet": True,
            "facts": [],
            "legal": ["none"],
            "illegal": [],
            "not_true": [],
        }
    return {
        "enabled": bool(stage.get("enabled")),
        "quiet": bool(stage.get("quiet", True)),
        "facts": [str(x).strip() for x in (stage.get("facts") or []) if str(x).strip()],
        "legal": [str(x).strip() for x in (stage.get("legal") or []) if str(x).strip()] or ["none"],
        "illegal": [str(x).strip() for x in (stage.get("illegal") or []) if str(x).strip()],
        "not_true": [str(x).strip() for x in (stage.get("not_true") or []) if str(x).strip()],
    }


def _stage(ctx: dict, diag: dict) -> Dict[str, Any]:
    raw = diag.get("social_stage")
    if isinstance(raw, dict) and raw:
        return snapshot_social_stage(raw)
    live = ctx.get("_social_stage")
    if isinstance(live, dict) and live:
        return snapshot_social_stage(live)
    from engine.director.stage import social_stage_enabled

    return snapshot_social_stage({"enabled": social_stage_enabled(ctx), "quiet": True})


def _secrets_firewall(ctx: dict) -> List[Dict[str, Any]]:
    from engine.context.runtime import is_session_player
    from engine.secrets import (
        authored_secrets,
        character_is_audience,
        discoveries_from_context,
        effective_audiences,
        is_world_audience,
        session_player_character,
    )

    player = session_player_character(ctx)
    discoveries = discoveries_from_context(ctx)
    out: List[Dict[str, Any]] = []
    for secret in authored_secrets(ctx):
        sid = str(secret.get("id") or "").strip()
        if not sid:
            continue
        audiences = effective_audiences(secret, discoveries)
        player_knows = is_world_audience(audiences) or character_is_audience(
            secret, player, discoveries=discoveries
        )
        holders: List[str] = []
        for char in ctx.get("characters") or []:
            if not isinstance(char, dict) or is_session_player(char, ctx):
                continue
            if not character_is_audience(secret, char, discoveries=discoveries):
                continue
            name = str(char.get("name") or "").strip()
            if name:
                holders.append(name)
        out.append({
            "id": sid,
            "audiences": list(audiences),
            "player_knows": bool(player_knows),
            "holders": holders,
            "guarded": (not player_knows) and bool(holders),
        })
    return out[:24]


def _private_relation_rows(ctx: dict) -> List[Dict[str, Any]]:
    from engine.context.runtime import is_session_player
    from engine.private_knowledge import private_relations_for_character

    out: List[Dict[str, Any]] = []
    for char in ctx.get("characters") or []:
        if not isinstance(char, dict) or is_session_player(char, ctx):
            continue
        holder = str(char.get("name") or "").strip()
        if not holder:
            continue
        for row in private_relations_for_character(ctx, char):
            out.append({
                "holder": holder,
                "predicate": str(row.get("predicate") or "").strip(),
                "object": str(row.get("object") or "").strip(),
                "visibility": str(row.get("visibility") or "").strip(),
                "memo": str(row.get("memo") or "").strip(),
            })
    return out[:16]


def _occupancy(ctx: dict, diag: dict) -> Dict[str, Any]:
    present = []
    for char in ctx.get("characters") or []:
        if not isinstance(char, dict):
            continue
        name = str(char.get("name") or "").strip()
        if name:
            present.append(name)
    enc = diag.get("encounter") if isinstance(diag.get("encounter"), dict) else {}
    names = [str(n).strip() for n in (enc.get("names") or []) if str(n).strip()]
    departed = [str(n).strip() for n in (enc.get("departed") or []) if str(n).strip()]
    return {
        "scene": str(ctx.get("scene") or "").strip(),
        "present": present,
        "encounters_on": bool((ctx.get("systems") or {}).get("encounters", True)),
        "applied": bool(enc.get("applied")),
        "reason": str(enc.get("reason") or ""),
        "arrived": names,
        "departed": departed,
        "eligible": list(enc.get("eligible") or [])[:12],
        "rolled_in": list(enc.get("rolled_in") or [])[:8],
        "rolled_out": list(enc.get("rolled_out") or [])[:8],
    }


def _retrieval(diag: dict) -> Dict[str, Any]:
    mem = diag.get("memory_retrieval") if isinstance(diag.get("memory_retrieval"), dict) else {}
    recall = diag.get("recall") if isinstance(diag.get("recall"), dict) else {}
    nce = diag.get("nce") if isinstance(diag.get("nce"), dict) else {}
    selected = nce.get("selected") if isinstance(nce.get("selected"), list) else []
    titles: List[str] = []
    for row in selected[:8]:
        if isinstance(row, dict):
            title = str(row.get("title") or row.get("id") or "").strip()
        else:
            title = str(row).strip()
        if title:
            titles.append(title)
    mem_hits = mem.get("hits") if isinstance(mem.get("hits"), list) else []
    recall_hits = recall.get("selected") if isinstance(recall.get("selected"), list) else []
    return {
        "memory_hits": int(mem.get("hit_count") or len(mem_hits) or 0),
        "recall_hits": int(recall.get("hit_count") or len(recall_hits) or 0),
        "nce_titles": titles,
    }
