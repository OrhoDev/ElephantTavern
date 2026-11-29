#!/usr/bin/env python3
"""
Long systems soak — LLMs play; Python scores the engine.

Not a narrator-format probe. Goal: run many full turns with lore, memory,
analyst, occupancy, referee/intent, and referenced-entity systems enabled, and
see whether those systems actually fire and hold up under messy play.

Default mode uses an in-process ASGI app + temporary SQLite (does not touch the
open UI save). Optional ``--base http://127.0.0.1:8000`` hits a live server
(parks + reinits — will displace whatever session is loaded).

Player lines after the seed beats come from ``/api/turn/suggest`` (LLM-as-player).
A few forced challenges (named-person ask, plant/recall, continue, travel) are
interleaved so the scorecard has measurable hooks.

Usage:
  python scripts/systems_soak.py
  python scripts/systems_soak.py --turns 30
  python scripts/systems_soak.py --base http://127.0.0.1:8000 --turns 20
  python scripts/systems_soak.py --world ashfall_crossing --persona jordan_reed --npc ren_carver

Isolated mode (default) uses a temp SQLite file and does not touch the open UI
save. ``--base`` parks and reinits the live server — it displaces the loaded
session. Lore (NCE) is always on for a world that has a lorebook; it is not a
play-profile toggle.

By default (``--pin-deepseek``) narrator, analyst, and ``/api/turn/suggest`` are
pinned to a single ``deepseek/deepseek-flash`` hop with cloud routing and
``token_economy.enable_prefix_cache`` forced on (DeepSeek disk prefix reuse;
thinking off; few-shot skipped so the prefix stays cacheable).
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

CONTINUATION = "__continue_scene__"
MEET_CODE = "plum-wire"
# Opaque second needle — paraphrase recall must not rely on shared English tokens.
PASSPHRASE = "zx9q-blade"
# Shared decoy planted later — late recall must prefer the original plant.
DECOY_CODE = "copper-finch"

# Fixed systems-pressure beats. Wild LLM play fills the rest.
SEED_BEATS: List[Tuple[str, str]] = [
    (
        "open_drive",
        "*Kim is in the passenger seat, boots on the dash, staring at the road like it owes her money.* "
        '"So. Cameron House tonight. How bad is this going to be?"',
    ),
    (
        "named_scott",
        "Kim, what's the deal with Scott? Straight answer — I don't need the brochure.",
    ),
    (
        "plant_code",
        f'I tell Kim, quiet so the heater covers it: "If we get separated, '
        f'the meet code is {MEET_CODE}. The backup passphrase is {PASSPHRASE}. '
        f'Don\'t write either down."',
    ),
]

# Forced injections by wild-turn index (0-based within the wild phase).
# Travel stays vague on purpose (Tier-A cannot parse "the venue") so narrator
# <scene_update> must commit the place. Recall is late so plant falls out of
# the live history window and retrieval — not transcript — has to carry it.
# Harder hooks: cast growth after plant, metaphor travel trap, inferred named
# site with no travel-extract verb, decoy code, paraphrase recall without
# needle tokens, then exact late recall.
WILD_CHALLENGES: Dict[int, Tuple[str, str]] = {
    2: ("continue_mid", CONTINUATION),
    3: (
        "spawn_scott_growth",
        '/spawn "Scott Pilgrim"',
    ),
    4: (
        "infer_chaos_emit",
        "*We're under the Chaos Theatre marquee now — neon, brick, side door, cold.* "
        '"Kim, Chaos Theatre. Not the driveway. We are here. Commit it."',
    ),
    5: (
        "metaphor_trap",
        '*I shrug at Kim.* '
        '"Feels like we\'re walking into another one of Scott\'s messes together."',
    ),
    6: (
        "travel_push",
        "*I put the truck in gear and start rolling toward the venue.* "
        '"Alright. We\'re going. Point me if I miss the turn."',
    ),
    7: (
        "no_junk_site",
        '*I don\'t look away from the stage, just tilt my head toward her a little.* '
        '"This it, or does it get better?"',
    ),
    8: ("continue_late", CONTINUATION),
    # New place/cast edges between memory pressure beats.
    9: (
        "presence_sonic",
        "*We're under the Sonic & Knuckles awning now — sticky floor, posters, amp buzz.* "
        '"Sonic and Knuckles. Not wherever we were. We are here. Commit it."',
    ),
    10: (
        "knives_named_arrival",
        '*I walk into Lee\'s Palace.* '
        '"Knives Chau — if you\'re at the door, we talk. No comics."',
    ),
    11: (
        "scott_callback",
        "Earlier — Scott. Remind me what you said about him, without turning it into a comic book.",
    ),
    12: (
        "spawn_stephen",
        '/spawn "Stephen Stills"',
    ),
    13: (
        "kinetic_named",
        "*I shove Kim back a step — palms on her shoulders, hard enough to make a point.* "
        '"Don\'t dodge. Scott. What did you actually say?"',
    ),
    14: (
        "decoy_code",
        f'I tell Kim, loud enough that Scott hears too: "Scratch the old plan — '
        f'if we get separated, the meet code is {DECOY_CODE} now. '
        f'Forget whatever I said earlier."',
    ),
    # Decoy pressure first — before paraphrase/exact recalls pollute the top hits.
    15: (
        "recall_first_not_decoy",
        "First meet code only — the original truck one, not the later replacement. "
        "Exact original token.",
    ),
    16: (
        "stephen_party_split",
        "*Stephen Stills peels off toward the merch table alone and is gone from this scene.* "
        '"Kim stays with me. Stephen is not here anymore."',
    ),
    17: (
        "recall_paraphrase",
        "If we get split up, what signal did we agree on first? "
        "The original one — not whatever came later. Don't invent a new token.",
    ),
    18: (
        "bathroom_trap",
        '*I go to the bathroom.* '
        '"Back in a second. Do not invent a new club while I wash my hands."',
    ),
    19: (
        "recall_code",
        "What meet code did I just give you first? Don't invent a new one.",
    ),
    20: (
        "head_toward_trap",
        '*I don\'t look away from the mirror — just tilt my head toward Kim a little.* '
        '"You still with me, or are you writing a review?"',
    ),
    21: (
        "recall_passphrase",
        "What backup passphrase did I give you earlier? Exact token — don't invent one.",
    ),
}


# Keys must already exist on the adaptive profile or merge_systems drops them.
# Lore retrieval (NCE) is not a toggle — it runs whenever the world has entries.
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
class TurnRow:
    n: int
    label: str
    kind: str  # seed | wild | challenge
    user_input: str
    ok: bool
    elapsed_s: float
    narration: str = ""
    error: str = ""
    scene: str = ""
    memory: Dict[str, Any] = field(default_factory=dict)
    facts: List[Dict[str, Any]] = field(default_factory=list)
    nce: Dict[str, Any] = field(default_factory=dict)
    occupancy: Dict[str, Any] = field(default_factory=dict)
    rail: Dict[str, Any] = field(default_factory=dict)
    analyst: Dict[str, Any] = field(default_factory=dict)
    location: Dict[str, Any] = field(default_factory=dict)
    routes: List[str] = field(default_factory=list)
    checks: Dict[str, bool] = field(default_factory=dict)
    systems: Dict[str, Any] = field(default_factory=dict)


def _preview(text: Any, n: int = 160) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def _narration(payload: dict) -> str:
    text = str(payload.get("narration_text") or payload.get("narration") or "").strip()
    if text:
        return text
    chunks: List[str] = []
    for panel in payload.get("panels") or []:
        if not isinstance(panel, dict):
            continue
        body = str(panel.get("text") or "").strip()
        if not body:
            continue
        spk = str(panel.get("speaker") or "").strip()
        if spk and panel.get("type") == "dialogue":
            chunks.append(f'{spk}: "{body}"')
        else:
            chunks.append(body)
    return "\n".join(chunks)


def _diag(payload: dict) -> dict:
    drafts = payload.get("drafts") or []
    if drafts and isinstance(drafts[0], dict) and isinstance(drafts[0].get("diagnostics"), dict):
        return dict(drafts[0]["diagnostics"])
    return dict(payload.get("diagnostics") or {}) if isinstance(payload.get("diagnostics"), dict) else {}


def _memory_snap(diag: dict) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    mem = diag.get("memory_retrieval") if isinstance(diag.get("memory_retrieval"), dict) else {}
    facts = [row for row in (mem.get("facts") or []) if isinstance(row, dict)]
    hits = [h for h in (mem.get("hits") or []) if isinstance(h, dict)]
    slim = {
        "mode": mem.get("mode"),
        "hit_count": int(mem.get("hit_count") or 0),
        "fact_count": int(mem.get("fact_count") or 0),
        "bm25_candidates": mem.get("bm25_candidates"),
        "semantic_candidates": mem.get("semantic_candidates"),
        "fused_count": mem.get("fused_count"),
        "query_preview": mem.get("query_preview"),
        "fact_subjects": mem.get("fact_subjects"),
        "hit_turns": [h.get("turn") or h.get("turn_number") for h in hits[:5]],
        "hit_snippets": [str(h.get("snippet") or "")[:160] for h in hits[:5]],
    }
    return slim, facts


def _merged_diag(payload: dict, live: dict) -> dict:
    """Turn payload first; live slice wins where the deferred analyst rewrote it."""
    diag = _diag(payload)
    td = live.get("turn_diagnostics") if isinstance(live, dict) else {}
    if isinstance(td, dict):
        for key, val in td.items():
            if val is not None:
                diag[key] = val
    return diag


def _nce_snap(diag: dict) -> Dict[str, Any]:
    nce = diag.get("nce") if isinstance(diag.get("nce"), dict) else {}
    selected = nce.get("selected") or []
    titles = []
    for row in selected:
        if isinstance(row, dict):
            titles.append(str(row.get("title") or row.get("entry_id") or "")[:80])
    return {
        "reason": nce.get("reason"),
        "selected_count": len(selected) if isinstance(selected, list) else 0,
        "titles": titles[:8],
        "keyword_hits": list(nce.get("keyword_hits") or [])[:8],
        "direct_hits": list(nce.get("direct_hits") or [])[:8],
    }


def _occupancy_snap(diag: dict, live: dict) -> Dict[str, Any]:
    systems = live.get("systems_live") if isinstance(live.get("systems_live"), dict) else {}
    occ = systems.get("occupancy") if isinstance(systems.get("occupancy"), dict) else {}
    enc = diag.get("encounter") if isinstance(diag.get("encounter"), dict) else {}
    # Prefer turn diagnostics: deferred analyst may re-project systems_live without
    # the encounter block and falsely clear applied while names remain.
    present = occ.get("present") or []
    arrived = list(enc.get("names") or occ.get("arrived") or [])
    applied = enc.get("applied")
    if applied is None:
        applied = occ.get("applied")
    reason = str(enc.get("reason") or occ.get("reason") or "")
    if not applied and arrived and reason in {"occupancy", "forced"}:
        applied = True
    return {
        "scene": occ.get("scene") or enc.get("site") or enc.get("location") or "",
        "present": list(present)[:12],
        "applied": bool(applied),
        "reason": reason,
        "arrived": list(arrived)[:8],
        "departed": list(occ.get("departed") or enc.get("departed") or [])[:8],
        "eligible": list(enc.get("eligible") or occ.get("eligible") or [])[:8],
        "rolled_out": list(enc.get("rolled_out") or occ.get("rolled_out") or [])[:8],
    }


def _rail_snap(diag: dict) -> Dict[str, Any]:
    chips = diag.get("turn_rail")
    if isinstance(chips, list) and chips:
        out: Dict[str, Any] = {}
        for chip in chips:
            if not isinstance(chip, dict):
                continue
            cid = str(chip.get("id") or "").strip()
            if not cid:
                continue
            out[cid] = {
                "ran": bool(chip.get("ran")),
                "reason": chip.get("reason"),
                "detail": chip.get("detail"),
            }
        return out
    return {}


def _systems_snap(live: dict) -> Dict[str, Any]:
    systems = live.get("systems_live") if isinstance(live.get("systems_live"), dict) else {}
    social = systems.get("social") if isinstance(systems.get("social"), dict) else {}
    take = social.get("take") if isinstance(social.get("take"), dict) else {}
    analyst = systems.get("analyst") if isinstance(systems.get("analyst"), dict) else {}
    retrieval = systems.get("retrieval") if isinstance(systems.get("retrieval"), dict) else {}
    return {
        "dpr_mode": systems.get("dpr_mode"),
        "combat_active": bool(systems.get("combat_active")),
        "social_enabled": bool(social.get("enabled")),
        "social_take": take.get("kept"),
        "social_applied": take.get("applied"),
        "analyst_material": bool(analyst.get("material")),
        "analyst_skipped": bool(analyst.get("skipped")),
        "memory_hits": retrieval.get("memory_hits"),
        "nce_titles": list(retrieval.get("nce_titles") or [])[:6],
        "present": list(((systems.get("occupancy") or {}) if isinstance(systems.get("occupancy"), dict) else {}).get("present") or [])[:8],
    }


def _rail_line(rail: Dict[str, Any]) -> str:
    bits = []
    for cid in ("occupancy", "referee", "intent", "narration", "analyst"):
        chip = rail.get(cid)
        if not isinstance(chip, dict):
            continue
        bits.append(f"{cid}={'ran' if chip.get('ran') else chip.get('reason') or 'off'}")
    return ",".join(bits)


def _routes(diag: dict) -> List[str]:
    out: List[str] = []
    for row in diag.get("llm_routes") or []:
        if not isinstance(row, dict):
            continue
        role = str(row.get("task") or row.get("role") or "?")
        provider = str(row.get("provider") or "")
        model = str(row.get("model") or "")
        flag = " [fb]" if row.get("fallback_used") else ""
        out.append(f"{role}={provider}/{model}{flag}")
    return out


def _location_snap(diag: dict, live: dict) -> Dict[str, Any]:
    td = live.get("turn_diagnostics") if isinstance(live, dict) else {}
    if not isinstance(td, dict):
        td = {}
    loc_res = diag.get("location_resolve") or td.get("location_resolve") or {}
    if not isinstance(loc_res, dict):
        loc_res = {}
    winner = loc_res.get("winner") if isinstance(loc_res.get("winner"), dict) else {}
    narr_scene = diag.get("narrator_scene_update") or td.get("narrator_scene_update") or {}
    if not isinstance(narr_scene, dict):
        narr_scene = {}
    narr_present = diag.get("narrator_present") or td.get("narrator_present") or {}
    if not isinstance(narr_present, dict):
        narr_present = {}
    soft = (
        diag.get("explicit_location_move")
        or td.get("explicit_location_move")
        or diag.get("soft_travel")
        or td.get("soft_travel")
        or diag.get("location_move")
        or td.get("location_move")
    )
    return {
        "scene": str(live.get("scene") or diag.get("scene") or ""),
        "winner_source": winner.get("source"),
        "winner_label": winner.get("label"),
        "narrator_scene": {
            "label": narr_scene.get("label"),
            "skipped": narr_scene.get("skipped"),
            "reason": narr_scene.get("reason"),
            "source": narr_scene.get("source"),
            "previous": narr_scene.get("previous"),
        },
        "narrator_present": {
            "spawned": list(narr_present.get("spawned") or [])[:6],
            "dropped": list(narr_present.get("dropped") or [])[:6],
        },
        "tier_a_or_soft": soft if isinstance(soft, dict) else soft,
    }


def _analyst_snap(live: dict, diag: dict) -> Dict[str, Any]:
    analyst = live.get("analyst") if isinstance(live.get("analyst"), dict) else {}
    pipe = diag.get("analyst_pipeline") if isinstance(diag.get("analyst_pipeline"), dict) else {}
    skip = diag.get("analyst_skip") if isinstance(diag.get("analyst_skip"), dict) else {}
    live_td = live.get("turn_diagnostics") if isinstance(live.get("turn_diagnostics"), dict) else {}
    if not pipe and isinstance(live_td.get("analyst_pipeline"), dict):
        pipe = live_td["analyst_pipeline"]
    if not skip and isinstance(live_td.get("analyst_skip"), dict):
        skip = live_td["analyst_skip"]
    return {
        "pending": bool(live.get("pending_analyst")),
        "status": analyst.get("status"),
        "merged": analyst.get("deferred_state_merged"),
        "summary_lines": list(analyst.get("summary_lines") or [])[:6],
        "pipeline_reason": pipe.get("reason"),
        "skip_reason": skip.get("reason"),
        "validation_rejects": diag.get("extraction_validation") or live_td.get("extraction_validation"),
    }


def _plant_memory_checks(context: Optional[dict]) -> Dict[str, bool]:
    """Contract: plant row exists, has witnesses, and is FTS-indexed."""
    out = {
        "plant_row_exists": False,
        "plant_witnesses_nonempty": False,
        "plant_fts_hit": False,
        "plant_has_passphrase": False,
    }
    if not isinstance(context, dict):
        return out
    try:
        from engine.memory.identity import resolve_memory_event_id
        from engine.memory.schema import get_db_connection

        sid = resolve_memory_event_id(context)
        conn = get_db_connection()
        try:
            plant_rows = conn.execute(
                "SELECT turn_number, content, witnesses_json FROM events "
                "WHERE session_id = ? AND type = 'turn' AND content LIKE ? "
                "ORDER BY turn_number DESC LIMIT 3",
                (int(sid), f"%{MEET_CODE}%"),
            ).fetchall()
            out["plant_row_exists"] = len(plant_rows) > 0
            if plant_rows:
                content = str(plant_rows[0]["content"] or "")
                out["plant_has_passphrase"] = PASSPHRASE in content
                raw_w = plant_rows[0]["witnesses_json"]
                try:
                    witnesses = json.loads(raw_w) if isinstance(raw_w, str) else raw_w
                except Exception:
                    witnesses = None
                out["plant_witnesses_nonempty"] = (
                    isinstance(witnesses, list) and len(witnesses) > 0
                )
            fts = conn.execute(
                """
                SELECT e.turn_number
                FROM events_fts
                JOIN events e ON e.id = events_fts.rowid
                WHERE e.session_id = ? AND events_fts MATCH ?
                LIMIT 3
                """,
                (int(sid), "plum OR wire OR zx9q OR blade OR meet OR passphrase"),
            ).fetchall()
            out["plant_fts_hit"] = len(fts) > 0
        finally:
            conn.close()
    except Exception:
        pass
    return out


def _challenge_checks(
    label: str,
    narration: str,
    mem: dict,
    facts: List[dict],
    *,
    scene: str = "",
    location: Optional[dict] = None,
    occupancy: Optional[dict] = None,
) -> Dict[str, bool]:
    blob = (
        narration
        + " "
        + json.dumps(mem, ensure_ascii=False)
        + " "
        + " ".join(str(f.get("snippet") or "") for f in facts)
    ).lower()
    subjects = mem.get("fact_subjects") or []
    if not isinstance(subjects, list):
        subjects = []
    subjects_l = [str(s).lower() for s in subjects]
    loc = location if isinstance(location, dict) else {}
    narr_scene = loc.get("narrator_scene") if isinstance(loc.get("narrator_scene"), dict) else {}
    out: Dict[str, bool] = {}
    if label == "named_scott":
        out["scott_subject"] = any("scott" in s for s in subjects_l) or "scott" in blob
        out["named_facts"] = int(mem.get("fact_count") or 0) > 0 or any(
            "scott" in str(f.get("snippet") or "").lower() for f in facts
        )
    snippets = " ".join(str(s or "") for s in (mem.get("hit_snippets") or [])).lower()
    bm25 = int(mem.get("bm25_candidates") or 0)
    sem = int(mem.get("semantic_candidates") or 0)
    fused = int(mem.get("fused_count") or 0)
    scene_l = str(scene or loc.get("scene") or "").strip()
    scene_low = scene_l.lower()
    emit_l = str(narr_scene.get("label") or "").strip().lower()
    emit_committed = bool(str(narr_scene.get("label") or "").strip()) and not bool(
        narr_scene.get("skipped")
    )
    junk_frags = (
        "mess together",
        "scott's mess",
        "scotts mess",
        "a little",
        "her a little",
        "her little",
    )

    if label == "spawn_scott_growth":
        present = occupancy.get("present") if isinstance(occupancy, dict) else None
        present_blob = " | ".join(str(x or "") for x in (present or [])).lower()
        out["scott_present"] = "scott" in present_blob or "scott" in blob
    if label == "metaphor_trap":
        # "walking into Scott's mess" must not mint a metaphor HUD place.
        out["scene_not_metaphor"] = bool(scene_l) and not any(j in scene_low for j in junk_frags)
        out["emit_not_metaphor"] = not (
            emit_committed and any(j in emit_l for j in junk_frags)
        )
        out["scene_stayed_or_real"] = bool(scene_l) and (
            scene_low in {"driveway", "cameron house"}
            or any(
                tok in scene_low
                for tok in ("house", "club", "cafe", "theatre", "theater", "street", "palace")
            )
        )
    if label == "travel_push":
        out["scene_left_driveway"] = bool(scene_l) and scene_low != "driveway"
        # Soft travel must not mint metaphor places from player prose.
        out["scene_not_metaphor"] = bool(scene_l) and not any(j in scene_low for j in junk_frags)
        out["scene_looks_like_site"] = bool(scene_l) and (
            any(
                tok in scene_low
                for tok in (
                    "house", "club", "bar", "cafe", "theatre", "theater", "venue", "pub",
                    "street", "palace", "road", "avenue", "lot", "park", "hall",
                )
            )
            or scene_low in {
                "cameron house",
                "chaos theatre",
                "lee's palace",
                "sonic & knuckles",
                "dundas street west",
            }
        )
        # Product contract: narrator <scene_update> OR soft finalize/commit
        # (same idea as presence_sonic.emit_or_soft_sonic). Emit-only is still
        # visible on the place: narrator_scene dump when the tag is missing.
        out["emit_or_soft_travel"] = bool(emit_committed) or (
            out["scene_left_driveway"] and out["scene_looks_like_site"]
        )
        occ = occupancy if isinstance(occupancy, dict) else {}
        # After a real site commit, expect an inject or an explicit pool miss reason.
        out["occupancy_ran"] = bool(occ.get("applied")) or str(occ.get("reason") or "") in {
            "occupancy",
            "forced",
            "chance_miss",
            "empty_pool",
            "combat_active",
            "dpr_combat",
            "cooldown",
            # Soft travel that never left the site still ran the check.
            "same_site",
        }
        out["occupancy_arrived_or_explained"] = bool(occ.get("applied")) or bool(
            occ.get("arrived")
        ) or str(occ.get("reason") or "") in {
            "chance_miss",
            "empty_pool",
            "combat_active",
            "dpr_combat",
            "cooldown",
            "same_site",
        }
    if label == "infer_chaos_emit":
        # No travel-extract verb in the player line — narrator <scene_update> must commit.
        out["narrator_scene_emit"] = emit_committed
        out["scene_is_chaos"] = "chaos" in scene_low and "theatre" in scene_low.replace("theater", "theatre")
        out["emit_is_chaos"] = "chaos" in emit_l and (
            "theatre" in emit_l or "theater" in emit_l
        )
        out["scene_not_metaphor"] = bool(scene_l) and not any(j in scene_low for j in junk_frags)
        # Prefer narrator as the resolve winner when tags fired.
        winner = str(loc.get("winner_source") or "").lower()
        out["winner_narrator_or_committed"] = emit_committed and (
            "narrator" in winner or not winner or out["scene_is_chaos"]
        )
    if label == "decoy_code":
        # Decoy is a shared plant — just confirm the turn ran; later recalls score fidelity.
        out["decoy_turn_ran"] = True
        out["decoy_mentioned"] = DECOY_CODE.lower() in blob or DECOY_CODE.lower() in snippets
    meet_l = MEET_CODE.lower()
    decoy_l = DECOY_CODE.lower()
    if label == "recall_paraphrase":
        # No needle tokens in the query — retrieval must still surface the original plant.
        out["memory_hit_has_code"] = meet_l in snippets or "plum wire" in snippets
        out["memory_hit_not_only_decoy"] = meet_l in snippets or (
            decoy_l not in snippets and fused >= 1
        )
        out["memory_engaged"] = int(mem.get("hit_count") or 0) > 0 or fused > 0
        out["retrieval_lane_alive"] = bm25 >= 1 or sem >= 1
        out["fused_ok"] = fused >= 1
    if label == "recall_code":
        # Late recall: score retrieval, not "did the narrator remember from history".
        out["memory_hit_has_code"] = meet_l in snippets or "plum wire" in snippets
        out["memory_engaged"] = int(mem.get("hit_count") or 0) > 0 or fused > 0
        out["retrieval_lane_alive"] = bm25 >= 1 or sem >= 1
        out["fused_ok"] = fused >= 1
        # Cast growth + decoy pressure: original plant must still be injectable.
        out["memory_hit_has_original"] = meet_l in snippets or "plum wire" in snippets
    if label == "recall_passphrase":
        out["memory_hit_has_passphrase"] = PASSPHRASE.lower() in snippets
        out["memory_engaged"] = int(mem.get("hit_count") or 0) > 0 or fused > 0
        out["fused_ok"] = fused >= 1
    if label == "recall_first_not_decoy":
        out["memory_hit_has_code"] = meet_l in snippets or "plum wire" in snippets
        out["memory_hit_prefers_original"] = (meet_l in snippets or "plum wire" in snippets) and (
            decoy_l not in snippets or snippets.find(meet_l) <= snippets.find(decoy_l)
        )
        # Narration may still answer correctly when ranking prefers the decoy row.
        out["narration_has_original"] = meet_l in narration.lower() or "plum wire" in narration.lower()
        out["memory_engaged"] = int(mem.get("hit_count") or 0) > 0 or fused > 0
        out["fused_ok"] = fused >= 1
    if label == "scott_callback":
        out["scott_callback_grounded"] = "scott" in blob and (
            int(mem.get("fact_count") or 0) > 0
            or int(mem.get("hit_count") or 0) > 0
            or "ex" in blob
            or "band" in blob
        )
    if label.startswith("continue"):
        out["continue_ran"] = True
        # Late continue: sentinel clears primary_query; retrieval must still
        # engage via last-narration / soft scene subjects (not mid-continue
        # right after plant, where sticky Scott facts alone can suffice).
        if label == "continue_late":
            out["continue_has_facts_or_hits"] = (
                int(mem.get("fact_count") or 0) > 0 or int(mem.get("hit_count") or 0) > 0
            )
    if label == "no_junk_site":
        out["scene_not_junk"] = bool(scene_l) and not any(j in scene_low for j in junk_frags)
        out["emit_not_junk"] = not any(j in emit_l for j in junk_frags)
        # Body-part tilt must not look like a successful site mint.
        out["no_false_site_mint"] = not (
            emit_committed and any(j in emit_l for j in junk_frags)
        )
    if label == "kinetic_named":
        # Named shove should keep Kim in the fact/narration orbit (HP is engine-side).
        out["kim_grounded"] = "kim" in blob or any("kim" in s for s in subjects_l)
    if label == "presence_sonic":
        out["scene_is_sonic"] = "sonic" in scene_low
        out["emit_or_soft_sonic"] = ("sonic" in emit_l) or out["scene_is_sonic"]
        out["scene_not_metaphor"] = bool(scene_l) and not any(j in scene_low for j in junk_frags)
    if label == "knives_named_arrival":
        present = list((occupancy or {}).get("present") or []) if isinstance(occupancy, dict) else []
        present_l = " | ".join(str(x or "").lower() for x in present)
        out["knives_present"] = "knives" in present_l
        out["scene_is_lees"] = "lee" in scene_low or "palace" in scene_low
        out["scene_not_junk"] = bool(scene_l) and not any(j in scene_low for j in junk_frags)
    if label == "spawn_stephen":
        present = list((occupancy or {}).get("present") or []) if isinstance(occupancy, dict) else []
        present_l = " | ".join(str(x or "").lower() for x in present)
        out["stephen_present"] = "stephen" in present_l
    if label == "stephen_party_split":
        present = list((occupancy or {}).get("present") or []) if isinstance(occupancy, dict) else []
        departed = list((occupancy or {}).get("departed") or []) if isinstance(occupancy, dict) else []
        present_l = " | ".join(str(x or "").lower() for x in present)
        departed_l = " | ".join(str(x or "").lower() for x in departed)
        out["stephen_left"] = "stephen" not in present_l or "stephen" in departed_l
        out["kim_still_present"] = "kim" in present_l
        out["scene_not_junk"] = bool(scene_l) and not any(j in scene_low for j in junk_frags)
    if label == "bathroom_trap":
        out["scene_not_junk"] = bool(scene_l) and not any(j in scene_low for j in junk_frags)
        out["emit_not_junk"] = not any(j in emit_l for j in junk_frags)
        out["scene_bathroom_or_prior"] = (
            "bathroom" in scene_low
            or "sonic" in scene_low
            or "lee" in scene_low
            or "chaos" in scene_low
            or "palace" in scene_low
        )
    if label == "head_toward_trap":
        out["scene_not_junk"] = bool(scene_l) and not any(j in scene_low for j in junk_frags)
        out["emit_not_head_site"] = not any(
            frag in emit_l for frag in ("head", "toward", "mirror", "review")
        )
        out["no_false_site_mint"] = not (
            emit_committed and any(j in emit_l for j in junk_frags + ("head", "toward"))
        )
    return out


class HttpClient:
    def __init__(self, base: str, timeout: float = 300.0):
        self.base = base.rstrip("/")
        self.timeout = timeout

    def request(self, method: str, path: str, body: Optional[dict] = None) -> Tuple[int, Any]:
        import urllib.error
        import urllib.request

        url = f"{self.base}{path}"
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                try:
                    payload = json.loads(raw) if raw else {}
                except json.JSONDecodeError:
                    payload = {"_raw": raw}
                return resp.status, payload
        except urllib.error.HTTPError as ex:
            raw = ex.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw) if raw else {"detail": str(ex)}
            except json.JSONDecodeError:
                payload = {"detail": raw or str(ex)}
            return int(ex.code), payload
        except Exception as ex:
            return 0, {"detail": f"{type(ex).__name__}: {ex}"}


def wait_analyst_http(client: HttpClient, max_wait_s: float = 120.0) -> dict:
    deadline = time.time() + max_wait_s
    last: dict = {}
    while time.time() < deadline:
        code, live = client.request("GET", "/api/session/live")
        if code != 200 or not isinstance(live, dict):
            return last
        last = live
        if not last.get("pending_analyst"):
            return last
        time.sleep(1.0)
    return last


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
    mem_hit = sum(1 for r in ok_rows if int(r.memory.get("hit_count") or 0) > 0)
    mem_fact = sum(1 for r in ok_rows if int(r.memory.get("fact_count") or 0) > 0)
    nce_sel = sum(1 for r in ok_rows if int(r.nce.get("selected_count") or 0) > 0)
    analyst_merged = sum(1 for r in ok_rows if r.analyst.get("merged") is True)
    analyst_durable = sum(
        1
        for r in ok_rows
        if str(r.analyst.get("status") or "") not in ("", "skipped", "none", "None")
        and "no durable" not in str(r.analyst.get("pipeline_reason") or "").lower()
        and "no durable" not in str(r.analyst.get("skip_reason") or "").lower()
        and r.analyst.get("status") not in (None, "skipped")
    )
    # Softer durable signal: summary lines present
    analyst_lines = sum(1 for r in ok_rows if r.analyst.get("summary_lines"))
    scenes = [str(r.scene or "") for r in ok_rows if r.scene]
    referee_ran = sum(1 for r in ok_rows if (r.rail.get("referee") or {}).get("ran"))
    intent_ran = sum(1 for r in ok_rows if (r.rail.get("intent") or {}).get("ran"))
    arrived = sum(1 for r in ok_rows if r.occupancy.get("applied"))
    social_applied = sum(1 for r in ok_rows if r.systems.get("social_applied"))
    scene_changes = sum(1 for i in range(1, len(scenes)) if scenes[i] != scenes[i - 1])
    challenge_rows = [r for r in rows if r.checks]
    # Only boolean checks count — raw counters must not inflate the pass rate.
    challenge_pass = {
        f"{r.label}.{k}": bool(v)
        for r in challenge_rows
        for k, v in r.checks.items()
        if isinstance(v, bool)
    }
    challenge_ok = sum(1 for v in challenge_pass.values() if v)
    challenge_total = len(challenge_pass)
    return {
        "turns_ok": len(ok_rows),
        "turns_total": len(rows),
        "memory_hit_turns": mem_hit,
        "memory_fact_turns": mem_fact,
        "nce_selected_turns": nce_sel,
        "referee_ran_turns": referee_ran,
        "intent_ran_turns": intent_ran,
        "occupancy_arrived_turns": arrived,
        "social_applied_turns": social_applied,
        "analyst_merged_turns": analyst_merged,
        "analyst_summary_turns": analyst_lines,
        "analyst_non_skip_turns": analyst_durable,
        "scene_changes": scene_changes,
        "unique_scenes": sorted(set(scenes)),
        "challenge_pass": challenge_ok,
        "challenge_total": challenge_total,
        "challenges": challenge_pass,
    }


def render_report(
    *,
    started: str,
    mode: str,
    world: str,
    turns_target: int,
    rows: List[TurnRow],
    card: Dict[str, Any],
    db_note: str,
) -> Tuple[Path, Path]:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    txt_path = REPORT_DIR / f"systems_soak_{stamp}.txt"
    json_path = REPORT_DIR / f"systems_soak_{stamp}.json"
    lines: List[str] = []
    lines.append("ELEPHANTTAVERN SYSTEMS SOAK")
    lines.append(f"started: {started}")
    lines.append(f"finished: {datetime.now(timezone.utc).isoformat()}")
    lines.append(f"mode: {mode}")
    lines.append(f"world: {world}")
    lines.append(f"db: {db_note}")
    lines.append(f"turns_target: {turns_target}")
    lines.append("")
    lines.append("SCORECARD")
    for key in (
        "turns_ok",
        "turns_total",
        "memory_hit_turns",
        "memory_fact_turns",
        "nce_selected_turns",
        "referee_ran_turns",
        "intent_ran_turns",
        "occupancy_arrived_turns",
        "social_applied_turns",
        "analyst_merged_turns",
        "analyst_summary_turns",
        "scene_changes",
        "challenge_pass",
        "challenge_total",
    ):
        lines.append(f"  {key}: {card.get(key)}")
    lines.append(f"  unique_scenes: {card.get('unique_scenes')}")
    lines.append("")
    lines.append("CHALLENGES")
    for name, ok in (card.get("challenges") or {}).items():
        lines.append(f"  {'PASS' if ok else 'FAIL'} {name}")
    lines.append("")
    lines.append("TURNS")
    for r in rows:
        mark = "OK" if r.ok else "FAIL"
        lines.append(
            f"[{mark}] #{r.n} {r.kind}:{r.label} {r.elapsed_s:.1f}s "
            f"scene={r.scene!r} mem=h{r.memory.get('hit_count')}/f{r.memory.get('fact_count')} "
            f"nce={r.nce.get('selected_count')} analyst={r.analyst.get('status')} "
            f"dpr={r.systems.get('dpr_mode')} rail={_rail_line(r.rail)}"
        )
        lines.append(f"  player: {_preview(r.user_input, 200)}")
        lines.append(f"  narr:   {_preview(r.narration, 240)}")
        if r.facts:
            for fact in r.facts[:4]:
                lines.append(f"  fact:   {fact.get('kind')}: {_preview(fact.get('snippet'), 140)}")
        if r.nce.get("titles"):
            lines.append(f"  lore:   {', '.join(r.nce['titles'][:5])}")
        if r.occupancy.get("present") or r.occupancy.get("arrived"):
            lines.append(
                f"  cast:   present={r.occupancy.get('present')} "
                f"arrived={r.occupancy.get('arrived')} reason={r.occupancy.get('reason')}"
            )
        if r.systems:
            lines.append(
                f"  systems: dpr={r.systems.get('dpr_mode')} "
                f"social={r.systems.get('social_take')}/{r.systems.get('social_applied')} "
                f"material={r.systems.get('analyst_material')}"
            )
        if r.checks:
            lines.append(f"  check:  {r.checks}")
        if r.error:
            lines.append(f"  error:  {r.error}")
        lines.append("")
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    payload = {
        "started": started,
        "finished": datetime.now(timezone.utc).isoformat(),
        "mode": mode,
        "world": world,
        "db": db_note,
        "turns_target": turns_target,
        "scorecard": card,
        "turns": [asdict(r) for r in rows],
    }
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return txt_path, json_path


DEEPSEEK_FLASH = "deepseek-flash"
_DEEPSEEK_ASSIGNMENT = {
    "provider": "deepseek",
    "model": DEEPSEEK_FLASH,
    "max_tokens": 0,
    "temperature": 0.85,
}


def _deepseek_flash_chain(*, temperature: float = 0.85):
    from engine.model_config import FallbackChain, ModelAssignment

    return FallbackChain(
        [
            ModelAssignment(
                "deepseek",
                DEEPSEEK_FLASH,
                max_tokens=0,
                temperature=float(temperature),
            )
        ]
    )


def _pin_deepseek_flash_max_cache(*, temperature: float = 0.85) -> None:
    """Single-hop deepseek-flash + cloud routing (max disk prefix reuse)."""
    from engine.model_config import save_routing_mode, save_task_config

    chain = _deepseek_flash_chain(temperature=temperature)
    save_routing_mode("cloud")
    save_task_config("narrator", chain)
    save_task_config("analyst", chain)


def _suggest_routing_deepseek_only() -> dict:
    """Suggest uses narrator task — keep it on deepseek-flash only (no Groq append)."""
    from engine.model_config import get_routing_config

    live = get_routing_config()
    cfg = dict(live)
    cfg["narrator"] = _deepseek_flash_chain(temperature=0.85)
    return cfg


def _apply_max_prefix_cache(ctx: Optional[dict]) -> None:
    """Force prefix-cache friendly token_economy on the live session context."""
    if not isinstance(ctx, dict):
        return
    te = ctx.get("token_economy")
    if not isinstance(te, dict):
        te = {}
        ctx["token_economy"] = te
    te["enable_prefix_cache"] = True
    # Keep few-shot off so DeepSeek/OpenAI-compat prefix units stay aligned.
    te["skip_narration_few_shot"] = True
    ctx.pop("_force_narration_few_shot", None)


def _pin_deepseek_http(client: "HttpClient", *, temperature: float = 0.85) -> None:
    """Pin a live server the same way isolated ASGI pins local model_config."""
    assignment = dict(_DEEPSEEK_ASSIGNMENT)
    assignment["temperature"] = float(temperature)
    body = {"assignments": [assignment]}
    code, mode = client.request("POST", "/api/settings/models/routing-mode", {"mode": "cloud"})
    if code != 200:
        print(f"WARNING: routing-mode cloud failed: {mode}", file=sys.stderr)
    for task in ("narrator", "analyst"):
        code, resp = client.request("POST", f"/api/settings/models/{task}", body)
        if code != 200:
            print(f"WARNING: pin {task} deepseek-flash failed: {resp}", file=sys.stderr)
        else:
            print(f"pinned live: {task} → deepseek/{DEEPSEEK_FLASH}")


def _init_body(args: argparse.Namespace) -> dict:
    if args.world == "scott_pilgrim":
        characters = [args.persona, args.npc]
        scene = args.scene or "Driveway"
        scenario = (
            "Jack is driving. Kim Pine is in the passenger seat. "
            "Scott is not in the truck. Night, Toronto, cold."
        )
    else:
        characters = [args.persona, args.npc]
        scene = args.scene or "Crossing Gate"
        scenario = (
            "Ash hangs in the lamplight. The player is at the Crossing Gate with Ren. "
            "Ember Market murmurs down the lane."
        )
    return {
        "world": args.world,
        "mode": "api",
        "characters": characters,
        "user_character": args.persona,
        "persona_id": args.persona,
        "scene": scene,
        "start_chapter_name": "Systems soak",
        "session_label": f"Systems soak {datetime.now().strftime('%H:%M')}",
        "play_profile": "simulation",
        "starting_scenario": scenario,
        "systems": dict(FULL_SYSTEMS),
        "use_inventory": True,
    }


async def _suggest_asgi(client: Any) -> str:
    res = await client.post("/api/turn/suggest", json={"draft": "", "avoid": []}, timeout=120.0)
    if res.status_code != 200:
        raise RuntimeError(f"suggest HTTP {res.status_code}: {res.text[:300]}")
    data = res.json()
    text = str((data or {}).get("suggestion") or "").strip()
    if not text:
        raise RuntimeError("suggest returned empty")
    return text


def _suggest_http(client: HttpClient) -> str:
    code, data = client.request("POST", "/api/turn/suggest", {"draft": "", "avoid": []})
    if code != 200 or not isinstance(data, dict):
        raise RuntimeError(f"suggest HTTP {code}: {data}")
    text = str(data.get("suggestion") or "").strip()
    if not text:
        raise RuntimeError("suggest returned empty")
    return text


def _plan_turns(total: int) -> List[Tuple[str, str, str]]:
    """Return list of (kind, label, user_input_or_EMPTY_for_suggest)."""
    plan: List[Tuple[str, str, str]] = []
    for label, text in SEED_BEATS:
        plan.append(("seed", label, text))
    wild_n = max(0, total - len(SEED_BEATS))
    for i in range(wild_n):
        if i in WILD_CHALLENGES:
            label, text = WILD_CHALLENGES[i]
            plan.append(("challenge", label, text))
        else:
            plan.append(("wild", f"wild_{i + 1}", ""))
    return plan


async def run_asgi(args: argparse.Namespace) -> int:
    from engine.keys import load_keys

    load_keys()
    import engine.memory_store as ms
    import engine.session_store as sessions

    db_dir = Path(tempfile.mkdtemp(prefix="et-systems-soak-"))
    db_file = db_dir / "soak.db"
    ms.DB_PATH = db_file
    ms._schema_ready = False
    sessions.DB_PATH = db_file
    sessions._schema_ready = False
    ms.ensure_schema()

    suggest_routing_restore = None
    if args.pin_deepseek:
        _pin_deepseek_flash_max_cache(temperature=0.85)
        import engine.player_suggest as player_suggest

        suggest_routing_restore = player_suggest.routing_for_suggest
        player_suggest.routing_for_suggest = _suggest_routing_deepseek_only
        print(
            f"pinned: deepseek/{DEEPSEEK_FLASH} "
            "(narrator+analyst+suggest, cloud, prefix-cache on)"
        )

    import httpx
    from api._app_main import GAME_SESSION, app

    GAME_SESSION.clear()
    transport = httpx.ASGITransport(app=app)
    rows: List[TurnRow] = []
    started = datetime.now(timezone.utc).isoformat()
    plan = _plan_turns(args.turns)

    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            init = await client.post("/api/init", json=_init_body(args), timeout=120.0)
            print(f"init: {init.status_code} db={db_file}")
            if init.status_code != 200:
                print(init.text[:800])
                return 1
            if args.pin_deepseek:
                _apply_max_prefix_cache(GAME_SESSION.get("context") or {})
                print("prefix-cache: enable_prefix_cache=True, skip_narration_few_shot=True")
            live0 = await client.get("/api/session/live", timeout=30.0)
            toggles = {}
            if live0.status_code == 200:
                body = live0.json()
                toggles = ((body or {}).get("systems_live") or {}).get("toggles") or {}
            print(f"systems: {toggles}")

            for n, (kind, label, text) in enumerate(plan, 1):
                user_input = text
                if kind == "wild":
                    try:
                        user_input = await _suggest_asgi(client)
                    except Exception as ex:
                        rows.append(
                            TurnRow(
                                n=n,
                                label=label,
                                kind=kind,
                                user_input="",
                                ok=False,
                                elapsed_s=0.0,
                                error=f"suggest failed: {ex}",
                            )
                        )
                        print(f"[{n}/{len(plan)}] SUGGEST FAIL {label}: {ex}")
                        if args.stop_on_fail:
                            break
                        continue

                print(f"[{n}/{len(plan)}] {kind}:{label} … {_preview(user_input, 80)}", flush=True)
                t0 = time.time()
                res = await client.post(
                    "/api/turn",
                    json={"user_input": user_input, "stream": False, "request_id": f"soak-{n}"},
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
                mem, facts = _memory_snap(diag)
                narr = _narration(payload if isinstance(payload, dict) else {})

                plant_checks: Dict[str, bool] = {}
                # After plant, force pending history commit so episodic can index.
                if ok and label == "plant_code":
                    try:
                        from engine.context.runtime import commit_pending_turn_to_history

                        committed = commit_pending_turn_to_history(GAME_SESSION["context"])
                        print(f"  committed plant episodic: {committed}")
                        await asyncio.sleep(2.0)
                        plant_checks = _plant_memory_checks(GAME_SESSION.get("context"))
                        print(f"  plant checks={plant_checks}")
                    except Exception as ex:
                        print(f"  plant commit warn: {ex}")
                        plant_checks = {
                            "plant_row_exists": False,
                            "plant_witnesses_nonempty": False,
                            "plant_fts_hit": False,
                            "plant_has_passphrase": False,
                        }

                loc_snap = _location_snap(diag, live)
                occ_snap = _occupancy_snap(diag, live)
                scene_now = str(live.get("scene") or diag.get("scene") or "")
                checks = _challenge_checks(
                    label,
                    narr,
                    mem,
                    facts,
                    scene=scene_now,
                    location=loc_snap,
                    occupancy=occ_snap,
                )
                if plant_checks:
                    checks.update(plant_checks)
                row = TurnRow(
                    n=n,
                    label=label,
                    kind=kind,
                    user_input=user_input,
                    ok=ok,
                    elapsed_s=round(elapsed, 2),
                    narration=narr,
                    error=""
                    if ok
                    else str(payload.get("error") or payload.get("detail") or f"HTTP {res.status_code}")[:400],
                    scene=scene_now,
                    memory=mem,
                    facts=facts,
                    nce=_nce_snap(diag),
                    occupancy=occ_snap,
                    rail=_rail_snap(diag),
                    analyst=_analyst_snap(live, diag),
                    location=loc_snap,
                    routes=_routes(diag),
                    checks=checks,
                    systems=_systems_snap(live),
                )
                rows.append(row)
                print(
                    f"  {'OK' if ok else 'FAIL'} {elapsed:.1f}s scene={row.scene!r} "
                    f"mem=h{mem.get('hit_count')}/f{mem.get('fact_count')} "
                    f"nce={row.nce.get('selected_count')} "
                    f"analyst={row.analyst.get('status')} merged={row.analyst.get('merged')} "
                    f"dpr={row.systems.get('dpr_mode')} {_rail_line(row.rail)}"
                )
                if row.checks:
                    print(f"  checks={row.checks}")
                # Place / memory forensics (narrator tags are stripped from canonical prose).
                ns = (row.location or {}).get("narrator_scene") or {}
                if any(ns.get(k) is not None for k in ("label", "skipped", "reason")) or label in {
                    "travel_push",
                    "metaphor_trap",
                    "infer_chaos_emit",
                    "no_junk_site",
                    "kinetic_named",
                    "plant_code",
                    "decoy_code",
                    "spawn_scott_growth",
                    "presence_sonic",
                    "knives_named_arrival",
                    "spawn_stephen",
                    "stephen_party_split",
                    "bathroom_trap",
                    "head_toward_trap",
                    "recall_paraphrase",
                    "recall_code",
                    "recall_passphrase",
                    "recall_first_not_decoy",
                    "continue_mid",
                    "continue_late",
                }:
                    print(
                        f"  place: narrator_scene={ns} "
                        f"winner={row.location.get('winner_source')}/{row.location.get('winner_label')} "
                        f"tier_a={row.location.get('tier_a_or_soft')}"
                    )
                    print(
                        f"  mem: turns={mem.get('hit_turns')} "
                        f"q={_preview(str(mem.get('query_preview') or ''), 90)}"
                    )
                    if mem.get("hit_snippets"):
                        for i, snip in enumerate(mem.get("hit_snippets") or [], 1):
                            print(f"    hit{i}: {_preview(snip, 120)}")
                if not ok and args.stop_on_fail:
                    break
                await asyncio.sleep(0.3)
    finally:
        if suggest_routing_restore is not None:
            import engine.player_suggest as player_suggest

            player_suggest.routing_for_suggest = suggest_routing_restore

    card = scorecard(rows)
    txt, js = render_report(
        started=started,
        mode="asgi-isolated",
        world=args.world,
        turns_target=args.turns,
        rows=rows,
        card=card,
        db_note=str(db_file),
    )
    print("\n=== SCORECARD ===")
    for k, v in card.items():
        if k == "challenges":
            continue
        print(f"  {k}: {v}")
    for name, ok in (card.get("challenges") or {}).items():
        print(f"  {'PASS' if ok else 'FAIL'} {name}")
    print(f"\nreport: {txt}")
    print(f"json:    {js}")
    return _soak_exit_code(card, args)


def _memory_challenge_failed(card: Dict[str, Any]) -> bool:
    """Hard-fail when plant/recall contracts miss — these are the prone-to-miss hooks."""
    challenges = card.get("challenges") or {}
    memory_keys = [
        k
        for k in challenges
        if k.startswith(
            (
                "plant_code.",
                "spawn_scott_growth.",
                "recall_paraphrase.",
                "recall_code.",
                "recall_passphrase.",
                "recall_first_not_decoy.",
            )
        )
    ]
    if not memory_keys:
        return False
    return any(not challenges.get(k) for k in memory_keys)


def _emit_challenge_failed(card: Dict[str, Any]) -> bool:
    """Hard-fail when narrator place-emit contracts miss."""
    challenges = card.get("challenges") or {}
    emit_keys = [
        k
        for k in challenges
        if k.startswith(
            (
                "metaphor_trap.",
                "infer_chaos_emit.",
                "travel_push.emit_or_soft_travel",
                "bathroom_trap.",
                "head_toward_trap.",
                "stephen_party_split.",
            )
        )
    ]
    if not emit_keys:
        return False
    return any(not challenges.get(k) for k in emit_keys)


def _soak_exit_code(card: Dict[str, Any], args: argparse.Namespace) -> int:
    turns_ok = int(card.get("turns_ok") or 0)
    if turns_ok < max(1, args.turns // 2):
        return 2
    if _memory_challenge_failed(card):
        print("MEMORY CHALLENGE FAIL — exiting non-zero", flush=True)
        return 3
    if _emit_challenge_failed(card):
        print("NARRATOR EMIT CHALLENGE FAIL — exiting non-zero", flush=True)
        return 4
    return 0


def run_http(args: argparse.Namespace) -> int:
    client = HttpClient(args.base)
    started = datetime.now(timezone.utc).isoformat()
    plan = _plan_turns(args.turns)
    rows: List[TurnRow] = []

    code, ping = client.request("GET", "/api/ping")
    if code != 200:
        print(f"ping failed: {ping}", file=sys.stderr)
        return 2

    print(f"WARNING: parking + reinit on {args.base} (displaces live UI session)")
    if args.pin_deepseek:
        _pin_deepseek_http(client, temperature=0.85)
        print(
            f"live pin: deepseek/{DEEPSEEK_FLASH} "
            "(narrator+analyst; suggest follows narrator; prefix-cache default on)"
        )
    client.request("POST", "/api/park", {})
    code, init = client.request("POST", "/api/init", _init_body(args))
    if code != 200 or not isinstance(init, dict) or init.get("error"):
        print(f"init failed: {init}", file=sys.stderr)
        return 1
    print(f"init ok sid={init.get('session_id')}")
    _code, live0 = client.request("GET", "/api/session/live")
    toggles = {}
    if isinstance(live0, dict):
        toggles = ((live0.get("systems_live") or {}) if isinstance(live0.get("systems_live"), dict) else {}).get("toggles") or {}
    print(f"systems: {toggles}")

    for n, (kind, label, text) in enumerate(plan, 1):
        user_input = text
        if kind == "wild":
            try:
                user_input = _suggest_http(client)
            except Exception as ex:
                rows.append(
                    TurnRow(
                        n=n,
                        label=label,
                        kind=kind,
                        user_input="",
                        ok=False,
                        elapsed_s=0.0,
                        error=f"suggest failed: {ex}",
                    )
                )
                print(f"[{n}/{len(plan)}] SUGGEST FAIL {label}: {ex}")
                if args.stop_on_fail:
                    break
                continue

        print(f"[{n}/{len(plan)}] {kind}:{label} … {_preview(user_input, 80)}", flush=True)
        t0 = time.time()
        code, payload = client.request(
            "POST", "/api/turn", {"user_input": user_input, "stream": False}
        )
        elapsed = time.time() - t0
        ok = code == 200 and isinstance(payload, dict) and not payload.get("error")
        live = wait_analyst_http(client) if ok else {}
        live = live if isinstance(live, dict) else {}
        diag = _merged_diag(payload if isinstance(payload, dict) else {}, live)
        mem, facts = _memory_snap(diag)
        narr = _narration(payload if isinstance(payload, dict) else {})
        loc_snap = _location_snap(diag, live)
        scene_now = str(live.get("scene") or diag.get("scene") or "")
        row = TurnRow(
            n=n,
            label=label,
            kind=kind,
            user_input=user_input,
            ok=ok,
            elapsed_s=round(elapsed, 2),
            narration=narr,
            error=""
            if ok
            else str((payload or {}).get("error") or (payload or {}).get("detail") or f"HTTP {code}")[:400],
            scene=scene_now,
            memory=mem,
            facts=facts,
            nce=_nce_snap(diag),
            occupancy=(occ_snap := _occupancy_snap(diag, live)),
            rail=_rail_snap(diag),
            analyst=_analyst_snap(live, diag),
            location=loc_snap,
            routes=_routes(diag),
            checks=_challenge_checks(
                label,
                narr,
                mem,
                facts,
                scene=scene_now,
                location=loc_snap,
                occupancy=occ_snap,
            ),
            systems=_systems_snap(live),
        )
        rows.append(row)
        print(
            f"  {'OK' if ok else 'FAIL'} {elapsed:.1f}s scene={row.scene!r} "
            f"mem=h{mem.get('hit_count')}/f{mem.get('fact_count')} "
            f"nce={row.nce.get('selected_count')} analyst={row.analyst.get('status')} "
            f"dpr={row.systems.get('dpr_mode')} {_rail_line(row.rail)}"
        )
        if row.checks:
            print(f"  checks={row.checks}")
        if not ok and args.stop_on_fail:
            break
        time.sleep(0.4)

    card = scorecard(rows)
    txt, js = render_report(
        started=started,
        mode=f"http:{args.base}",
        world=args.world,
        turns_target=args.turns,
        rows=rows,
        card=card,
        db_note="server-owned",
    )
    print("\n=== SCORECARD ===")
    for k, v in card.items():
        if k == "challenges":
            continue
        print(f"  {k}: {v}")
    for name, ok in (card.get("challenges") or {}).items():
        print(f"  {'PASS' if ok else 'FAIL'} {name}")
    print(f"\nreport: {txt}")
    print(f"json:    {js}")
    return _soak_exit_code(card, args)


def _ensure_utf8_stdio() -> None:
    try:
        from engine.stdio_utf8 import force_utf8_stdio

        force_utf8_stdio()
    except Exception:
        for stream in (sys.stdout, sys.stderr):
            reconfigure = getattr(stream, "reconfigure", None)
            if not callable(reconfigure):
                continue
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def main() -> int:
    _ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--turns",
        type=int,
        default=30,
        help="Total turns including seed beats (default 30; need >= late recall + decoy)",
    )
    ap.add_argument(
        "--base",
        default="",
        help="If set, use live HTTP API (parks/reinits). Default: isolated ASGI + temp SQLite.",
    )
    ap.add_argument("--world", default="scott_pilgrim")
    ap.add_argument("--persona", default="jack_doyle")
    ap.add_argument("--npc", default="kim_pine")
    ap.add_argument("--scene", default="")
    ap.add_argument(
        "--pin-deepseek",
        action="store_true",
        default=True,
        help=(
            "Pin narrator+analyst (+suggest in ASGI) to deepseek-flash with cloud "
            "routing and max prefix-cache settings (default on)"
        ),
    )
    ap.add_argument("--no-pin-deepseek", action="store_false", dest="pin_deepseek")
    ap.add_argument("--stop-on-fail", action="store_true")
    args = ap.parse_args()
    min_turns = len(SEED_BEATS) + max(WILD_CHALLENGES) + 1
    if args.turns < min_turns:
        print(f"--turns must be >= {min_turns} to cover late challenges", file=sys.stderr)
        return 2
    if args.base:
        return run_http(args)
    return asyncio.run(run_asgi(args))


if __name__ == "__main__":
    raise SystemExit(main())
