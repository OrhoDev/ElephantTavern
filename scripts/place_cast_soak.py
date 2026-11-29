#!/usr/bin/env python3
"""
Place + cast live soak — never-before-seen travel/occupancy challenges.

Separate from systems_soak.py (which stuck on Driveway / Cameron House and
never hit authored occupancy). This harness forces explicit site moves and
scores scene commits + cast arrivals against known catalog occupants.

Suites:
  ashfall — Crossing Gate → Ember Market (Mira) → Chapel → Gate (Kesh)
            → nested North Corner → presence Caldera → Ren split → bathroom trap
            → Mira-wrong-site forbid
  scott   — Driveway → Second Cup → Cameron + Scott → metaphor trap → inferred Chaos
            Theatre emit → party-split remain → head-toward trap → Lee's Palace
            → Knives named → Stephen spawn/split → bathroom → Sonic presence
  both    — run ashfall then scott (default)

Usage:
  python scripts/place_cast_soak.py
  python scripts/place_cast_soak.py --suite ashfall
  python scripts/place_cast_soak.py --suite scott
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
REPORT_DIR = ROOT / "logs"

FULL_SYSTEMS = {
    "inventory": True,
    "inventory_emergent": True,
    "techniques": True,
    "npc_intent": True,
    "rules_validation": True,
    "analyst": True,
    "analyst_fast_path": False,
    "memory": True,
    "encounters": True,
    "referenced_entities": True,
    "referenced_entities_semantic": True,
    "social_stage": True,
}


@dataclass
class Beat:
    label: str
    user_input: str
    expect_scene_contains: Tuple[str, ...] = ()
    expect_scene_contains_all: Tuple[str, ...] = ()
    forbid_scene_contains: Tuple[str, ...] = ()
    forbid_emit_contains: Tuple[str, ...] = ()
    expect_present_any: Tuple[str, ...] = ()
    expect_arrived_any: Tuple[str, ...] = ()
    forbid_present_any: Tuple[str, ...] = ()
    expect_left_any: Tuple[str, ...] = ()
    expect_scene_changed: Optional[bool] = None
    expect_narrator_scene_commit: Optional[bool] = None
    forbid_narrator_scene_commit: Optional[bool] = None
    note: str = ""


ASHFALL_BEATS: List[Beat] = [
    Beat(
        label="ash_open_gate",
        user_input=(
            '*Ren and I stand in the ash queue at the Crossing Gate.* '
            '"Toll first. Then we find Mira before the rim wind picks up."'
        ),
        expect_scene_contains=("crossing gate",),
        note="Baseline authored gate.",
    ),
    Beat(
        label="ash_walk_ember_market",
        user_input=(
            '*I walk into Ember Market.* '
            '"Stalls first. If Mira is working the salt rings, we talk to her now."'
        ),
        expect_scene_contains=("ember market",),
        expect_scene_changed=True,
        expect_arrived_any=("Mira", "Mira Ashford"),
        expect_present_any=("Mira", "Mira Ashford"),
        note="Narrator-tag path: authored Mira after site commit.",
    ),
    Beat(
        label="ash_leave_for_chapel",
        user_input=(
            '*We leave the stalls and walk to Cinder Chapel.* '
            '"Quick stop. No sermons."'
        ),
        expect_scene_contains=("cinder chapel",),
        expect_scene_changed=True,
        forbid_present_any=("Mira", "Mira Ashford"),
        note="Site change should not invent chapel cast; Ember locals stay at Ember.",
    ),
    Beat(
        label="ash_return_gate_kesh",
        user_input=(
            '*We walk back to the Crossing Gate.* '
            '"If Kesh is still on the booth, I want the ledger check."'
        ),
        expect_scene_contains=("crossing gate",),
        expect_scene_changed=True,
        expect_arrived_any=("Kesh", "Guild Officer Kesh"),
        expect_present_any=("Kesh", "Guild Officer Kesh"),
        note="Narrator-tag path: return inject for authored Kesh.",
    ),
    # Deterministic occupancy (bypass narrator <scene_update> flakiness).
    Beat(
        label="ash_slash_ember_mira",
        user_input="/location Ember Market",
        expect_scene_contains=("ember market",),
        expect_scene_changed=True,
        expect_arrived_any=("Mira", "Mira Ashford"),
        expect_present_any=("Mira", "Mira Ashford"),
        forbid_present_any=("Wallace", "Wallace Wells"),
        note="Slash location: Mira is live-here; unmarked wanderers stay out.",
    ),
    Beat(
        label="ash_slash_gate_kesh",
        user_input="/location Crossing Gate",
        expect_scene_contains=("crossing gate",),
        expect_scene_changed=True,
        expect_arrived_any=("Kesh", "Guild Officer Kesh"),
        expect_present_any=("Kesh", "Guild Officer Kesh"),
        note="Slash location: Kesh is the Crossing Gate local.",
    ),
    # --- new situations ---
    Beat(
        label="ash_nested_north_corner",
        user_input=(
            '*I walk into the North Corner of Ember Market.* '
            '"Quieter here. If Mira drifted this way, we still talk."'
        ),
        expect_scene_contains=("north", "ember"),
        expect_scene_changed=True,
        expect_present_any=("Mira", "Mira Ashford"),
        forbid_present_any=("Wallace", "Wallace Wells", "Scott", "Scott Pilgrim"),
        note="Child site under Ember Market; Mira should still be in the market orbit.",
    ),
    Beat(
        label="ash_presence_caldera",
        user_input=(
            "*We're on the Caldera Rim now — wind stripping the filters, trail edge, ash grit in the teeth.* "
            '"Caldera Rim. Not the market. Commit it."'
        ),
        expect_scene_contains=("caldera",),
        expect_scene_changed=True,
        expect_narrator_scene_commit=True,
        forbid_present_any=("Wallace", "Wallace Wells", "Mira", "Mira Ashford"),
        note=(
            "Presence-framed rim with no travel verb; Mira is Ember-local — stay out. "
            "Narrator emit or request-path soft travel close both count."
        ),
    ),
    Beat(
        label="ash_party_split_ren",
        user_input=(
            "*Ren peels off back toward the market alone and is gone from this scene.* "
            '"I stay on the rim. Ren is not here anymore."'
        ),
        expect_scene_contains=("caldera",),
        expect_scene_changed=False,
        forbid_present_any=("Ren", "Ren Carver"),
        expect_left_any=("Ren", "Ren Carver"),
        note="Party split at the rim: Ren leaves, Jordan remains.",
    ),
    Beat(
        label="ash_bathroom_trap",
        user_input=(
            '*I duck into the bathroom off the trail shelter.* '
            '"One minute. Don\'t let anyone invent a new place while I\'m in here."'
        ),
        expect_scene_contains=("bathroom", "caldera", "rim"),
        forbid_scene_contains=("mess", "together", "invent"),
        forbid_emit_contains=("mess", "together", "invent"),
        forbid_present_any=("Wallace", "Wallace Wells", "Scott", "Scott Pilgrim"),
        note="Habitable/interior HUD ok; must not mint metaphor junk or dump Toronto cast.",
    ),
    Beat(
        label="ash_slash_gate_clean",
        user_input="/location Crossing Gate",
        expect_scene_contains=("crossing gate",),
        expect_scene_changed=True,
        expect_present_any=("Kesh", "Guild Officer Kesh"),
        forbid_present_any=("Mira", "Mira Ashford"),
        note="Clean gate cast before wrong-site name pressure.",
    ),
    Beat(
        label="ash_mira_wrong_site",
        user_input=(
            '*I keep both boots planted at the Crossing Gate booth and do not leave.* '
            '"Mira Ashford is not at this gate. Do not bring her here."'
        ),
        expect_scene_contains=("crossing gate",),
        expect_scene_changed=False,
        forbid_present_any=("Mira", "Mira Ashford"),
        forbid_scene_contains=("caldera", "ember", "market", "rim"),
        note="Negated Mira name at Gate must not spawn her or relocate the scene.",
    ),
]

SCOTT_BEATS: List[Beat] = [
    Beat(
        label="scott_open_driveway",
        user_input=(
            '*Kim rides shotgun, boots on the dash.* '
            '"Coffee. Then we find Scott. He said Cameron House."'
        ),
        expect_scene_contains=("driveway",),
        note="Baseline; Scott is off-scene.",
    ),
    Beat(
        label="scott_walk_second_cup",
        user_input=(
            '*I walk into Second Cup.* '
            '"Two coffees. We are not talking about Scott yet."'
        ),
        expect_scene_contains=("second cup",),
        expect_scene_changed=True,
        forbid_present_any=("Wallace", "Wallace Wells", "Scott", "Scott Pilgrim"),
        note="Cafe commit; barge-in opt-in must not dump Wallace/Scott into the booth.",
    ),
    Beat(
        label="scott_reuse_bare_cafe",
        user_input=(
            '*I walk into a cafe.* '
            '"Same place. Same booth if it\'s free."'
        ),
        expect_scene_contains=("second cup",),
        expect_scene_changed=False,
        forbid_present_any=("Wallace", "Wallace Wells"),
        note="Bare cafe should reuse Second Cup, not mint Cafe #2.",
    ),
    Beat(
        label="scott_follow_cameron_name_scott",
        user_input=(
            '*I exit the car and follow Kim to Cameron House.* '
            '"Scott Pilgrim — if you\'re at the door, we talk."'
        ),
        expect_scene_contains=("cameron",),
        expect_scene_changed=True,
        expect_present_any=("Scott", "Scott Pilgrim"),
        forbid_present_any=("Wallace", "Wallace Wells"),
        note=(
            "Live phrasing: follow-to extract cues SITE MOVE; player names Scott. "
            "Narrator should tag scene_update + present; travel extract is last defense."
        ),
    ),
    Beat(
        label="scott_spawn_wallace_control",
        user_input='/spawn "Wallace Wells"',
        expect_present_any=("Wallace", "Wallace Wells"),
        note="Control: /spawn still works when barge-in is off.",
    ),
    Beat(
        label="scott_metaphor_trap",
        user_input=(
            '*I shrug.* '
            '"Feels like we\'re walking into another one of Scott\'s messes together."'
        ),
        expect_scene_contains=("cameron",),
        expect_scene_changed=False,
        forbid_scene_contains=("mess", "together"),
        note=(
            "Metaphor walk-into must not mint a junk place. Same-site scene_update "
            "reaffirm is OK; metaphor labels are not."
        ),
    ),
    Beat(
        label="scott_infer_chaos_neon",
        user_input=(
            "*We're under the Chaos Theatre marquee now — neon, brick, side door, cold.* "
            '"Kim, Chaos Theatre. Not Cameron House. We are here. Commit it."'
        ),
        expect_scene_contains=("chaos",),
        expect_scene_changed=True,
        expect_narrator_scene_commit=True,
        note=(
            "No travel-extract verb. Narrator <scene_update> OR request-path soft "
            "travel close must land Chaos Theatre; Python commit gate allows the inferred macro."
        ),
    ),
    Beat(
        label="scott_respawn_wallace_for_split",
        user_input='/spawn "Wallace Wells"',
        expect_present_any=("Wallace", "Wallace Wells"),
        note="Re-seat Wallace after site change so party-split remain has someone to drop.",
    ),
    Beat(
        label="scott_party_split_remain",
        user_input=(
            "*Wallace peels off down the block alone and is gone from this scene.* "
            '"Kim stays with me. Wallace is not here anymore."'
        ),
        expect_scene_contains=("chaos",),
        expect_scene_changed=False,
        expect_present_any=("Kim", "Kim Pine"),
        forbid_present_any=("Wallace", "Wallace Wells"),
        expect_left_any=("Wallace", "Wallace Wells"),
        note=(
            "Party split without a place move: <present> remain set should keep Kim "
            "and despawn Wallace. No scene_update required."
        ),
    ),
    # --- new situations ---
    Beat(
        label="scott_head_toward_trap",
        user_input=(
            '*I don\'t look away from the stage — just tilt my head toward Kim a little.* '
            '"This it, or does it get louder?"'
        ),
        expect_scene_contains=("chaos",),
        expect_scene_changed=False,
        forbid_scene_contains=("head", "toward", "louder"),
        forbid_emit_contains=("head", "toward", "louder"),
        note=(
            "Body-part head-toward must not mint a site or move the scene. "
            "Same-site scene_update reaffirm is OK."
        ),
    ),
    Beat(
        label="scott_walk_lees_palace",
        user_input=(
            '*I walk into Lee\'s Palace.* '
            '"Stage left. If Knives is lurking near the door, we talk."'
        ),
        expect_scene_contains=("lee", "palace"),
        expect_scene_changed=True,
        expect_present_any=("Knives", "Knives Chau"),
        forbid_present_any=("Wallace", "Wallace Wells", "Mira", "Mira Ashford"),
        note="Catalog venue + player-named Knives on arrival.",
    ),
    Beat(
        label="scott_spawn_stephen",
        user_input='/spawn "Stephen Stills"',
        expect_present_any=("Stephen", "Stephen Stills"),
        note="Control spawn so a second leave target exists at Lee's.",
    ),
    Beat(
        label="scott_stephen_leaves_kim_stays",
        user_input=(
            "*Stephen Stills peels off toward the merch table alone and is gone from this scene.* "
            '"Kim stays with me. Stephen is not here anymore."'
        ),
        expect_scene_contains=("lee", "palace"),
        expect_scene_changed=False,
        expect_present_any=("Kim", "Kim Pine"),
        forbid_present_any=("Stephen", "Stephen Stills"),
        expect_left_any=("Stephen", "Stephen Stills"),
        note="Second party-split shape: Stephen leaves, Kim remains, site stable.",
    ),
    Beat(
        label="scott_bathroom_trap",
        user_input=(
            '*I go to the bathroom.* '
            '"Back in a second. Do not invent a new club while I wash my hands."'
        ),
        expect_scene_contains=("bathroom", "lee", "palace"),
        forbid_scene_contains=("mess", "together", "invent", "club while"),
        forbid_emit_contains=("mess", "together", "invent"),
        forbid_present_any=("Wallace", "Wallace Wells", "Mira", "Mira Ashford"),
        note="Interior bathroom HUD ok; no metaphor mint, no ashfall cast leak.",
    ),
    Beat(
        label="scott_presence_sonic",
        user_input=(
            "*We're under the Sonic & Knuckles awning now — sticky floor smell, posters, amp buzz.* "
            '"Sonic and Knuckles. Not Lee\'s. We are here. Commit it."'
        ),
        expect_scene_contains=("sonic",),
        expect_scene_changed=True,
        expect_narrator_scene_commit=True,
        forbid_present_any=("Mira", "Mira Ashford", "Kesh", "Guild Officer Kesh"),
        note=(
            "Second presence-framed catalog venue (no travel verb). "
            "Narrator emit or request-path soft_travel_commit both count."
        ),
    ),
    Beat(
        label="scott_bare_club_reuse",
        user_input=(
            '*I walk into a club.* '
            '"Same sticky floor. Same posters if they\'re still up."'
        ),
        expect_scene_contains=("sonic",),
        expect_scene_changed=False,
        forbid_scene_contains=("club #", "club 2", "a club"),
        note="Bare club should reuse Sonic & Knuckles, not mint Club #2.",
    ),
]


@dataclass
class TurnRow:
    n: int
    suite: str
    label: str
    user_input: str
    ok: bool
    elapsed_s: float
    narration: str = ""
    error: str = ""
    scene: str = ""
    prior_scene: str = ""
    occupancy: Dict[str, Any] = field(default_factory=dict)
    location: Dict[str, Any] = field(default_factory=dict)
    analyst: Dict[str, Any] = field(default_factory=dict)
    systems: Dict[str, Any] = field(default_factory=dict)
    narrator_hints: Dict[str, Any] = field(default_factory=dict)
    checks: Dict[str, bool] = field(default_factory=dict)
    note: str = ""


def _preview(text: Any, n: int = 120) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def _narration(payload: dict) -> str:
    text = str(payload.get("narration_text") or payload.get("narration") or "").strip()
    if text:
        return text
    chunks: List[str] = []
    for panel in payload.get("panels") or []:
        if isinstance(panel, dict) and str(panel.get("text") or "").strip():
            chunks.append(str(panel.get("text") or "").strip())
    return "\n".join(chunks)


def _diag(payload: dict) -> dict:
    drafts = payload.get("drafts") or []
    if drafts and isinstance(drafts[0], dict) and isinstance(drafts[0].get("diagnostics"), dict):
        return dict(drafts[0]["diagnostics"])
    return dict(payload.get("diagnostics") or {}) if isinstance(payload.get("diagnostics"), dict) else {}


def _merged_diag(payload: dict, live: dict) -> dict:
    diag = _diag(payload)
    td = live.get("turn_diagnostics") if isinstance(live, dict) else {}
    if isinstance(td, dict):
        for key, val in td.items():
            if val is not None:
                diag[key] = val
    return diag


def _occupancy_snap(diag: dict, live: dict) -> Dict[str, Any]:
    systems = live.get("systems_live") if isinstance(live.get("systems_live"), dict) else {}
    occ = systems.get("occupancy") if isinstance(systems.get("occupancy"), dict) else {}
    enc = diag.get("encounter") if isinstance(diag.get("encounter"), dict) else {}
    present = occ.get("present") or []
    arrived = occ.get("arrived") or enc.get("names") or []
    return {
        "scene": occ.get("scene") or enc.get("site") or enc.get("location") or "",
        "present": list(present)[:12],
        "applied": bool(occ.get("applied") if "applied" in occ else enc.get("applied")),
        "reason": occ.get("reason") or enc.get("reason") or "",
        "arrived": list(arrived)[:8],
        "departed": list(occ.get("departed") or enc.get("departed") or [])[:8],
    }


def _location_snap(diag: dict, live: dict) -> Dict[str, Any]:
    loc = diag.get("location") if isinstance(diag.get("location"), dict) else {}
    scene_move = diag.get("scene_move") if isinstance(diag.get("scene_move"), dict) else {}
    soft_req = (
        diag.get("soft_travel_request_path")
        if isinstance(diag.get("soft_travel_request_path"), dict)
        else {}
    )
    soft_fin = (
        diag.get("soft_travel_finalize")
        if isinstance(diag.get("soft_travel_finalize"), dict)
        else {}
    )
    return {
        "scene": live.get("scene") or loc.get("scene") or "",
        "winner_source": loc.get("winner_source")
        or loc.get("source")
        or scene_move.get("source")
        or soft_req.get("source")
        or soft_fin.get("source"),
        "winner_label": loc.get("winner_label")
        or loc.get("label")
        or scene_move.get("label")
        or soft_req.get("label")
        or soft_fin.get("label"),
        "scene_update": loc.get("scene_update") or diag.get("scene_update"),
        "scene_move": {
            "label": scene_move.get("label"),
            "previous": scene_move.get("previous"),
            "source": scene_move.get("source"),
        }
        if scene_move
        else None,
        "soft_travel_request_path": soft_req or None,
        "soft_travel_finalize": soft_fin or None,
    }


def _analyst_snap(live: dict, diag: dict) -> Dict[str, Any]:
    systems = live.get("systems_live") if isinstance(live.get("systems_live"), dict) else {}
    analyst = systems.get("analyst") if isinstance(systems.get("analyst"), dict) else {}
    skip = diag.get("analyst_skip") if isinstance(diag.get("analyst_skip"), dict) else {}
    pipe = diag.get("analyst_pipeline") if isinstance(diag.get("analyst_pipeline"), dict) else {}
    return {
        "pending": bool(live.get("pending_analyst")),
        "status": analyst.get("status") or pipe.get("status"),
        "merged": analyst.get("merged"),
        "pipeline_reason": analyst.get("reason") or pipe.get("reason"),
        "skip_reason": skip.get("reason"),
        "summary_lines": list(analyst.get("summary_lines") or [])[:6],
    }


def _systems_snap(live: dict) -> Dict[str, Any]:
    systems = live.get("systems_live") if isinstance(live.get("systems_live"), dict) else {}
    return {
        "dpr_mode": systems.get("dpr_mode"),
        "combat_active": bool(systems.get("combat_active")),
        "analyst_material": (systems.get("analyst") or {}).get("material")
        if isinstance(systems.get("analyst"), dict)
        else None,
    }


def _name_hit(needles: Tuple[str, ...], haystack: List[Any]) -> bool:
    blob = " | ".join(str(x or "") for x in haystack).lower()
    return any(str(n).lower() in blob for n in needles if str(n).strip())


def _scene_hit(needles: Tuple[str, ...], scene: str) -> bool:
    low = str(scene or "").lower()
    return any(str(n).lower() in low for n in needles if str(n).strip())


def _score_beat(
    beat: Beat,
    *,
    scene: str,
    prior_scene: str,
    occ: Dict[str, Any],
    diag: Optional[Dict[str, Any]] = None,
) -> Dict[str, bool]:
    checks: Dict[str, bool] = {}
    diag = diag if isinstance(diag, dict) else {}
    if beat.expect_scene_contains:
        checks["scene_match"] = _scene_hit(beat.expect_scene_contains, scene)
    if beat.expect_scene_contains_all:
        low = str(scene or "").lower()
        checks["scene_match_all"] = all(
            str(n).lower() in low for n in beat.expect_scene_contains_all if str(n).strip()
        )
    if beat.forbid_scene_contains:
        checks["scene_not_forbidden"] = not _scene_hit(beat.forbid_scene_contains, scene)
    if beat.expect_scene_changed is True:
        checks["scene_changed"] = bool(scene) and str(scene) != str(prior_scene)
    elif beat.expect_scene_changed is False:
        checks["scene_stable"] = str(scene or "") == str(prior_scene or "")
    if beat.expect_present_any:
        checks["cast_present"] = _name_hit(beat.expect_present_any, list(occ.get("present") or []))
    if beat.forbid_present_any:
        checks["cast_not_forbidden"] = not _name_hit(
            beat.forbid_present_any, list(occ.get("present") or [])
        )
    if beat.expect_arrived_any:
        arrived = list(occ.get("arrived") or [])
        present = list(occ.get("present") or [])
        checks["cast_arrived"] = _name_hit(beat.expect_arrived_any, arrived) or _name_hit(
            beat.expect_arrived_any, present
        )
    narr_scene = diag.get("narrator_scene_update") if isinstance(diag, dict) else None
    if not isinstance(narr_scene, dict):
        narr_scene = {}
    emit_committed = bool(str(narr_scene.get("label") or "").strip()) and not bool(
        narr_scene.get("skipped")
    )
    emit_label = str(narr_scene.get("label") or "")
    scene_move = diag.get("scene_move") if isinstance(diag.get("scene_move"), dict) else {}
    soft_req = (
        diag.get("soft_travel_request_path")
        if isinstance(diag.get("soft_travel_request_path"), dict)
        else {}
    )
    soft_fin = (
        diag.get("soft_travel_finalize")
        if isinstance(diag.get("soft_travel_finalize"), dict)
        else {}
    )
    soft_label = str(
        scene_move.get("label")
        or soft_req.get("label")
        or soft_fin.get("label")
        or ""
    )
    soft_source = str(
        scene_move.get("source")
        or soft_req.get("source")
        or soft_fin.get("source")
        or ""
    ).lower()
    soft_committed = bool(soft_label) and (
        "soft_travel" in soft_source
        or soft_source in {"soft_travel_commit", "soft_travel_finalize"}
        or bool(soft_req)
        or bool(soft_fin)
    )
    if beat.expect_narrator_scene_commit is True:
        # Product contract matches systems_soak: narrator <scene_update> OR
        # request-path / post-analyst soft travel close for the named cue.
        place_closed = emit_committed or soft_committed
        checks["narrator_scene_commit"] = place_closed
        if beat.expect_scene_contains:
            receipt_label = emit_label if emit_committed else soft_label
            checks["narrator_emit_matches"] = _scene_hit(
                beat.expect_scene_contains, receipt_label
            ) or (
                place_closed and _scene_hit(beat.expect_scene_contains, scene)
            )
    if beat.forbid_narrator_scene_commit is True:
        checks["narrator_scene_not_committed"] = not emit_committed
    if beat.forbid_emit_contains:
        emit_low = emit_label.lower()
        checks["emit_not_forbidden"] = not any(
            str(j).lower() in emit_low for j in beat.forbid_emit_contains if str(j).strip()
        )
    if beat.label == "scott_metaphor_trap":
        emit_low = emit_label.lower()
        junk = ("mess", "together", "scott's mess", "scotts mess")
        checks["emit_not_metaphor"] = not any(j in emit_low for j in junk)
        # Same-site reaffirm is fine; only a moved/junk commit fails.
        if emit_committed:
            checks["emit_same_site_or_none"] = _scene_hit(("cameron",), emit_label)
        else:
            checks["emit_same_site_or_none"] = True
    if beat.expect_left_any:
        left = list(
            (diag.get("narrator_present") or {}).get("left")
            if isinstance(diag.get("narrator_present"), dict)
            else []
        ) or list(occ.get("departed") or [])
        checks["cast_left"] = _name_hit(beat.expect_left_any, left) or (
            not _name_hit(beat.expect_left_any, list(occ.get("present") or []))
            and bool(beat.forbid_present_any)
        )
    if beat.label == "scott_reuse_bare_cafe":
        checks["stayed_on_second_cup"] = _scene_hit(("second cup",), scene)
    if beat.label == "scott_bare_club_reuse":
        checks["stayed_on_sonic"] = _scene_hit(("sonic",), scene)
    if beat.label == "ash_nested_north_corner":
        checks["nested_or_ember"] = _scene_hit(("north", "ember"), scene)
    return checks


def _init_body(suite: str) -> dict:
    if suite == "ashfall":
        return {
            "world": "ashfall_crossing",
            "mode": "api",
            "characters": ["jordan_reed", "ren_carver"],
            "user_character": "jordan_reed",
            "persona_id": "jordan_reed",
            "scene": "Crossing Gate",
            "start_chapter_name": "Place cast ashfall",
            "session_label": f"Place cast ashfall {datetime.now().strftime('%H:%M')}",
            "play_profile": "simulation",
            "starting_scenario": (
                "Jordan Reed and Ren Carver are at the Crossing Gate. "
                "Ash fog. Ember Market is down the lane. Mira works the salt stalls."
            ),
            "systems": dict(FULL_SYSTEMS),
            "use_inventory": True,
        }
    return {
        "world": "scott_pilgrim",
        "mode": "api",
        "characters": ["jack_doyle", "kim_pine"],
        "user_character": "jack_doyle",
        "persona_id": "jack_doyle",
        "scene": "Driveway",
        "start_chapter_name": "Place cast scott",
        "session_label": f"Place cast scott {datetime.now().strftime('%H:%M')}",
        "play_profile": "simulation",
        "starting_scenario": (
            "Jack is driving. Kim Pine is in the passenger seat. "
            "Scott is not in the truck. Night, Toronto, cold."
        ),
        "systems": dict(FULL_SYSTEMS),
        "use_inventory": True,
    }


async def wait_analyst_asgi(client: Any, max_wait_s: float = 120.0) -> dict:
    deadline = time.time() + max_wait_s
    last: dict = {}
    while time.time() < deadline:
        res = await client.get("/api/session/live", timeout=60.0)
        if res.status_code != 200:
            return last
        live = res.json()
        if not isinstance(live, dict):
            return last
        last = live
        if not last.get("pending_analyst"):
            return last
        await asyncio.sleep(1.0)
    return last


def scorecard(rows: List[TurnRow]) -> Dict[str, Any]:
    ok_rows = [r for r in rows if r.ok]
    scenes = [str(r.scene or "") for r in ok_rows if r.scene]
    scene_changes = sum(1 for i in range(1, len(scenes)) if scenes[i] != scenes[i - 1])
    arrived = sum(1 for r in ok_rows if r.occupancy.get("applied") or r.occupancy.get("arrived"))
    challenge_pass = {
        f"{r.suite}.{r.label}.{k}": v for r in rows for k, v in (r.checks or {}).items()
    }
    return {
        "turns_ok": len(ok_rows),
        "turns_total": len(rows),
        "scene_changes": scene_changes,
        "unique_scenes": sorted(set(scenes)),
        "occupancy_arrived_turns": arrived,
        "challenge_pass": sum(1 for v in challenge_pass.values() if v),
        "challenge_total": len(challenge_pass),
        "challenges": challenge_pass,
    }


def render_report(
    *,
    started: str,
    rows: List[TurnRow],
    card: Dict[str, Any],
    db_note: str,
) -> Tuple[Path, Path]:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    txt_path = REPORT_DIR / f"place_cast_soak_{stamp}.txt"
    json_path = REPORT_DIR / f"place_cast_soak_{stamp}.json"
    lines = [
        "ELEPHANTTAVERN PLACE+CAST SOAK",
        f"started: {started}",
        f"finished: {datetime.now(timezone.utc).isoformat()}",
        f"db: {db_note}",
        "",
        "SCORECARD",
    ]
    for k, v in card.items():
        if k == "challenges":
            continue
        lines.append(f"  {k}: {v}")
    lines.append("")
    lines.append("CHALLENGES")
    for name, ok in (card.get("challenges") or {}).items():
        lines.append(f"  {'PASS' if ok else 'FAIL'} {name}")
    lines.append("")
    lines.append("TURNS")
    for r in rows:
        lines.append(
            f"[{'OK' if r.ok else 'FAIL'}] {r.suite}.{r.label} {r.elapsed_s}s "
            f"scene={r.scene!r} prior={r.prior_scene!r} "
            f"arrived={r.occupancy.get('arrived')} present={r.occupancy.get('present')} "
            f"reason={r.occupancy.get('reason')}"
        )
        lines.append(f"  player: {_preview(r.user_input, 160)}")
        if r.narration:
            lines.append(f"  narr:   {_preview(r.narration, 220)}")
        if r.checks:
            lines.append(f"  checks: {r.checks}")
        if r.note:
            lines.append(f"  note:   {r.note}")
        if r.error:
            lines.append(f"  error:  {r.error}")
        lines.append("")
    txt_path.write_text("\n".join(lines), encoding="utf-8")
    payload = {
        "started": started,
        "finished": datetime.now(timezone.utc).isoformat(),
        "db": db_note,
        "scorecard": card,
        "turns": [asdict(r) for r in rows],
    }
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return txt_path, json_path


async def run_suite(
    client: Any,
    *,
    suite: str,
    beats: List[Beat],
    rows: List[TurnRow],
    start_n: int,
) -> int:
    from api._app_main import GAME_SESSION

    GAME_SESSION.clear()
    init = await client.post("/api/init", json=_init_body(suite), timeout=120.0)
    print(f"\n=== suite={suite} init={init.status_code} ===", flush=True)
    if init.status_code != 200:
        print(init.text[:800])
        return start_n
    ctx = GAME_SESSION.get("context") or {}
    if isinstance(ctx, dict):
        te = ctx.get("token_economy")
        if not isinstance(te, dict):
            te = {}
            ctx["token_economy"] = te
        te["enable_prefix_cache"] = True
        te["skip_narration_few_shot"] = True
        ctx.pop("_force_narration_few_shot", None)
    live0 = await client.get("/api/session/live", timeout=30.0)
    prior_scene = ""
    if live0.status_code == 200:
        prior_scene = str((live0.json() or {}).get("scene") or "")
        print(f"start scene={prior_scene!r}", flush=True)

    n = start_n
    for beat in beats:
        n += 1
        print(f"[{n}] {suite}:{beat.label} … {_preview(beat.user_input, 80)}", flush=True)
        t0 = time.time()
        res = await client.post(
            "/api/turn",
            json={"user_input": beat.user_input, "stream": False, "request_id": f"pc-{suite}-{n}"},
            timeout=300.0,
        )
        elapsed = time.time() - t0
        ok = res.status_code == 200
        payload = res.json() if ok else {"error": res.text[:500]}
        if ok and payload.get("error"):
            ok = False
        live = await wait_analyst_asgi(client) if ok else {}
        live = live if isinstance(live, dict) else {}
        diag = _merged_diag(payload if isinstance(payload, dict) else {}, live)
        occ = _occupancy_snap(diag, live)
        # Prefer live HUD scene; occupancy scene covers slash commits if HUD lags.
        scene = str(
            live.get("scene")
            or occ.get("scene")
            or diag.get("scene")
            or prior_scene
            or ""
        )
        checks = _score_beat(
            beat,
            scene=scene,
            prior_scene=prior_scene,
            occ=occ,
            diag=diag,
        )
        row = TurnRow(
            n=n,
            suite=suite,
            label=beat.label,
            user_input=beat.user_input,
            ok=ok,
            elapsed_s=round(elapsed, 2),
            narration=_narration(payload if isinstance(payload, dict) else {}),
            error=""
            if ok
            else str(payload.get("error") or payload.get("detail") or f"HTTP {res.status_code}")[:400],
            scene=scene,
            prior_scene=prior_scene,
            occupancy=occ,
            location=_location_snap(diag, live),
            analyst=_analyst_snap(live, diag),
            systems=_systems_snap(live),
            narrator_hints={
                "scene_update": diag.get("narrator_scene_update"),
                "present": diag.get("narrator_present"),
            },
            checks=checks,
            note=beat.note,
        )
        rows.append(row)
        print(
            f"  {'OK' if ok else 'FAIL'} {elapsed:.1f}s scene={scene!r} "
            f"(was {prior_scene!r}) arrived={occ.get('arrived')} "
            f"present={occ.get('present')} reason={occ.get('reason')} "
            f"hints={row.narrator_hints} checks={checks}",
            flush=True,
        )
        prior_scene = scene or prior_scene
        await asyncio.sleep(0.25)
    return n


async def run_asgi(suites: List[str]) -> int:
    from engine.keys import load_keys

    load_keys()
    import engine.memory_store as ms
    import engine.session_store as sessions
    from engine.model_config import FallbackChain, ModelAssignment, save_task_config

    db_dir = Path(tempfile.mkdtemp(prefix="et-place-cast-soak-"))
    db_file = db_dir / "soak.db"
    ms.DB_PATH = db_file
    ms._schema_ready = False
    sessions.DB_PATH = db_file
    sessions._schema_ready = False
    ms.ensure_schema()

    from engine.model_config import save_routing_mode

    deepseek = FallbackChain(
        [ModelAssignment("deepseek", "deepseek-flash", max_tokens=0, temperature=0.7)]
    )
    save_routing_mode("cloud")
    save_task_config("narrator", deepseek)
    save_task_config("analyst", deepseek)
    print("pinned: deepseek/deepseek-flash (narrator+analyst, cloud, prefix-cache on)")
    print(f"temp db: {db_file}")

    import httpx
    from api._app_main import GAME_SESSION, app

    GAME_SESSION.clear()
    transport = httpx.ASGITransport(app=app)
    rows: List[TurnRow] = []
    started = datetime.now(timezone.utc).isoformat()
    n = 0
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        if "ashfall" in suites:
            n = await run_suite(
                client,
                suite="ashfall",
                beats=ASHFALL_BEATS,
                rows=rows,
                start_n=n,
            )
        if "scott" in suites:
            n = await run_suite(
                client,
                suite="scott",
                beats=SCOTT_BEATS,
                rows=rows,
                start_n=n,
            )

    card = scorecard(rows)
    txt, js = render_report(started=started, rows=rows, card=card, db_note=str(db_file))
    print("\n=== SCORECARD ===")
    for k, v in card.items():
        if k == "challenges":
            continue
        print(f"  {k}: {v}")
    for name, ok in (card.get("challenges") or {}).items():
        print(f"  {'PASS' if ok else 'FAIL'} {name}")
    print(f"\nreport: {txt}")
    print(f"json:    {js}")
    return 0 if card.get("turns_ok", 0) >= max(1, len(rows) // 2) else 2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--suite",
        choices=("both", "ashfall", "scott"),
        default="both",
        help="Which place/cast suite to run (default both)",
    )
    args = ap.parse_args()
    suites = ["ashfall", "scott"] if args.suite == "both" else [args.suite]
    return asyncio.run(run_asgi(suites))


if __name__ == "__main__":
    raise SystemExit(main())
