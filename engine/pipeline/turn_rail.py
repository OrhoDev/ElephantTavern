from typing import Any, Dict, List, Optional

def build_turn_rail(diagnostics: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Ordered occupancy → referee → intent → narration → analyst chips.

    Each chip is ``{id, ran, reason, detail}``. Occupancy is not an LLM stage.
    Analyst ``reason`` is ``world`` | ``sandbox`` | ``skipped`` | ``deferred``.
    """
    diag = diagnostics if isinstance(diagnostics, dict) else {}
    return [
        _occupancy_rail_chip(diag),
        _referee_rail_chip(diag),
        _intent_rail_chip(diag),
        _narration_rail_chip(diag),
        _analyst_rail_chip(diag),
    ]


def patch_turn_rail_analyst(
    diagnostics: Dict[str, Any],
    identity: str,
) -> List[Dict[str, Any]]:
    """Flip the analyst chip after a deferred commit (``deferred`` → world/sandbox)."""
    reason = identity if identity in ("world", "sandbox") else "world"
    rail = [
        dict(chip) if isinstance(chip, dict) else chip
        for chip in (diagnostics.get("turn_rail") or [])
    ]
    patched = False
    for chip in rail:
        if isinstance(chip, dict) and chip.get("id") == "analyst":
            chip["ran"] = True
            chip["reason"] = reason
            chip["detail"] = reason
            patched = True
    if not patched:
        rail.append({"id": "analyst", "ran": True, "reason": reason, "detail": reason})
    diagnostics["turn_rail"] = rail
    return rail


def _occupancy_rail_chip(diag: Dict[str, Any]) -> Dict[str, Any]:
    came = diag.get("narrator_present")
    joined = [*((came or {}).get("spawned") or []), *(diag.get("narrator_speakers_joined") or [])]
    if joined:
        return {"id": "occupancy", "ran": True, "reason": "arrived", "detail": ", ".join(map(str, joined))}
    enc = diag.get("encounter")
    if not isinstance(enc, dict) or not enc:
        return {"id": "occupancy", "ran": False, "reason": "off", "detail": ""}
    if enc.get("applied"):
        names = ", ".join(str(n).strip() for n in (enc.get("names") or []) if str(n).strip())
        return {"id": "occupancy", "ran": True, "reason": "arrived", "detail": names}
    reason = str(enc.get("reason") or "").strip()
    if reason == "may_be_met":
        return {"id": "occupancy", "ran": False, "reason": reason, "detail": ", ".join(enc.get("names") or [])}
    if reason == "same_site":
        return {"id": "occupancy", "ran": False, "reason": "same_site", "detail": str(enc.get("site") or "")}
    if reason in ("no_authored_occupants", "empty_pool"):
        return {
            "id": "occupancy",
            "ran": False,
            "reason": "empty",
            "detail": str(enc.get("location") or ""),
        }
    if reason in ("combat_active", "dpr_combat", "cooldown"):
        return {"id": "occupancy", "ran": False, "reason": "combat", "detail": reason}
    if reason == "present_omitted":
        return {"id": "occupancy", "ran": False, "reason": reason, "detail": str(enc.get("location") or "")}
    return {"id": "occupancy", "ran": False, "reason": "off", "detail": reason}


def _referee_rail_chip(diag: Dict[str, Any]) -> Dict[str, Any]:
    ref = diag.get("referee_skip") if isinstance(diag.get("referee_skip"), dict) else {}
    reason = str(ref.get("reason") or "").strip()
    if reason == "code_referee_block" or diag.get("code_referee"):
        return {"id": "referee", "ran": False, "reason": "blocked", "detail": reason or "code_referee"}
    if ref.get("skipped"):
        if reason == "dpr_social_mode":
            return {"id": "referee", "ran": False, "reason": "social", "detail": reason}
        return {"id": "referee", "ran": False, "reason": "skipped", "detail": reason}
    return {"id": "referee", "ran": True, "reason": "ran", "detail": reason}


def _intent_rail_chip(diag: Dict[str, Any]) -> Dict[str, Any]:
    intent = diag.get("intent_skip") if isinstance(diag.get("intent_skip"), dict) else {}
    reason = str(intent.get("reason") or "").strip()
    if intent.get("skipped", True):
        return {"id": "intent", "ran": False, "reason": "skipped", "detail": reason}
    return {"id": "intent", "ran": True, "reason": "ran", "detail": reason}


def _narration_rail_chip(diag: Dict[str, Any]) -> Dict[str, Any]:
    failed = diag.get("narration_failed")
    if isinstance(failed, dict) and failed:
        return {
            "id": "narration",
            "ran": False,
            "reason": "failed",
            "detail": str(failed.get("reason") or ""),
        }
    stages = diag.get("llm_stages") if isinstance(diag.get("llm_stages"), dict) else {}
    if stages.get("narrator") is False:
        return {"id": "narration", "ran": False, "reason": "failed", "detail": "skipped"}
    return {"id": "narration", "ran": True, "reason": "ran", "detail": ""}


def _analyst_rail_chip(diag: Dict[str, Any]) -> Dict[str, Any]:
    ap = diag.get("analyst_pipeline") if isinstance(diag.get("analyst_pipeline"), dict) else {}
    skip = diag.get("analyst_skip") if isinstance(diag.get("analyst_skip"), dict) else {}
    if ap.get("deferred") or ap.get("reason") == "queued_background":
        return {"id": "analyst", "ran": False, "reason": "deferred", "detail": "queued_background"}
    if skip.get("skipped") or ap.get("skipped"):
        return {
            "id": "analyst",
            "ran": False,
            "reason": "skipped",
            "detail": str(skip.get("reason") or ap.get("reason") or ""),
        }
    if ap.get("persist_changes") is False:
        return {"id": "analyst", "ran": True, "reason": "sandbox", "detail": "sandbox"}
    if ap.get("status") == "success" or ap.get("ese_ledger") or ap.get("extractions") is not None:
        return {"id": "analyst", "ran": True, "reason": "world", "detail": "world"}
    if diag.get("llm_stages", {}).get("analyst"):
        return {"id": "analyst", "ran": True, "reason": "world", "detail": "world"}
    return {"id": "analyst", "ran": False, "reason": "skipped", "detail": ""}
