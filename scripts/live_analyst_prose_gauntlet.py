#!/usr/bin/env python3
"""
Long-form live play focused on analyst durable emits (mood, location, relations,
milestones, inventory, techniques, vitals/status).

Uses literary-length player prose (not probe one-liners). Requires running API.

Usage:
  python scripts/live_analyst_prose_gauntlet.py
  python scripts/live_analyst_prose_gauntlet.py --base http://127.0.0.1:8000 --report-tag run1
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, DefaultDict, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "logs"

# Each beat: (label, user prose, soft targets for scoring notes)
PROSE_BEATS: List[Tuple[str, str, List[str]]] = [
    (
        "gate_weather",
        "The caldera wind has that particular cruelty tonight, the kind that finds every "
        "gap in wool and every old injury you pretend healed months ago. I linger at the "
        "outer rail of the Crossing Gate with my collar turned up, watching ash settle on "
        "Ren Carver's brass scale as if it were snow on a ledger nobody intends to balance. "
        "When he finally glances my way I do not give him the courtesy of a smile; I give "
        "him the truth of my exhaustion instead, because smiles at a wicket read like bribes "
        "and I cannot afford another misunderstanding with gray sashes counting teeth.",
        ["relation"],
    ),
    (
        "ren_anger",
        "Ren's voice comes out sharper than he intends, and I let the silence after it sit "
        "between us the way you let a dropped pan ring until the kitchen forgives you. "
        "\"You think I enjoy being the hinge everyone leans on?\" he says, and there is real "
        "anger in it—not performance for the scribe, not Guild theater—just the brittle fury "
        "of a man who has weighed ash in ounces while others weighed lives in slogans. I "
        "hold his gaze without flinching, because if I look away now he will remember that "
        "I did, and memory at this gate has a longer half-life than any isotope.",
        ["mood"],
    ),
    (
        "scarf_gift",
        "While the scribe argues with a caravan master about pairs and penalties, I slide "
        "the red wool scarf from beneath my cloak—not as flourish, but as contraband with "
        "a heartbeat. I press it into the fold of Ren's apron where the brass scale will "
        "hide it from casual inspection, and I murmur that if anyone asks, he bought it "
        "off a thrift cart and I was never here. The wool is still warm from my body; I "
        "hope he understands that warmth is the only currency I had left that the Guild "
        "has not yet learned to tax.",
        ["inventory", "relation", "milestone"],
    ),
    (
        "walk_market_alone",
        "I leave the wicket without ceremony, because ceremony is how officers decide you "
        "are worth following. My boots find the ash-slick descent toward Ember Market, and "
        "I start walking toward Ember Market with my hands empty and visible, repeating "
        "under my breath the lie I want to become true: that I am only a courier buying "
        "food, that I am not carrying promises in my pockets, that the gate will still "
        "be standing when I return whether or not Ren chooses to trust me.",
        ["location"],
    ),
    (
        "market_stall",
        "The market does not greet you so much as press against you—heat lamps, tin cups, "
        "the sweet rot of fruit that might be fruit and might be ash shaped by optimism. "
        "I stop at a stall where apricots lie in honest disorder, and I set my elbow on "
        "the board without buying yet, because I have learned that merchants read hunger "
        "in the speed of your coin hand and I need this man to see patience instead.",
        [],
    ),
    (
        "buy_apricots",
        "I pay for two handfuls of the soft apricots with stems picked clean, and I ask "
        "the vendor to tie the bag with a string marked for Mira Ashford even though she "
        "will deny wanting gifts when she receives it. The apricots go inside my cloak "
        "where gray sashes cannot count them as evidence; I tuck the guild toll chit back "
        "into my inner pocket when I realize I almost paid twice from nervous habit.",
        ["inventory", "milestone"],
    ),
    (
        "mira_encounter",
        "Near the lamp row I see Mira Ashford threading through the crowd with the posture "
        "of someone who belongs to every shadow and no committee. I call her name softly, "
        "not as summons but as apology in advance, and when she turns I tell her the fruit "
        "is from a stranger because the truth about Ren and the scarf and the gate would "
        "take longer than the market tolerates. She studies my face the way clerks study "
        "forged seals, and I feel the old familiar sting of being known almost well enough "
        "to be condemned.",
        ["relation", "mood"],
    ),
    (
        "ledger_detour",
        "The debt board on Ledger Row catches me the way a sermon catches a drunk—against "
        "my will and with too much clarity. I walk toward the Ledger without running, "
        "because running is confession, and I stand under the awning reading names that "
        "erase themselves in the wet grit until my eyes water. One line looks like a "
        "caravan I once traveled with; I close that memory like a book whose ending I "
        "already hated.",
        ["location", "milestone"],
    ),
    (
        "ren_trust",
        "Back at the gate I find Ren where I left him, and I tell him plainly that I did "
        "not sell him out to the officer at the market, that the watchword rumor can grow "
        "legs without our help, and that if he still has the scarf he should wear it when "
        "the cold returns and not when gray is watching. I mean it as loyalty, not poetry; "
        "loyalty is the only language this place rewards when it is not looking.",
        ["relation", "mood"],
    ),
    (
        "gray_pressure",
        "A gray sash steps into my path with the bored authority of someone who believes "
        "paper can substitute for conscience. He asks for names and whether messages pass "
        "at the wicket; I give him Jordan Reed and the truth that I bought food, and I "
        "offer nothing about wool or whispers or Ledger chalk. Ren stays silent in the "
        "correct way, and I feel a surge of gratitude so fierce it embarrasses me.",
        ["relation"],
    ),
    (
        "minor_harm",
        "On the way out of the market someone shoves past in a hurry and my shoulder "
        "takes the corner of a cart brace hard enough to bloom pain down my arm. I do "
        "not dramatize it; I breathe through it the way you breathe through bad news, "
        "and I keep walking toward the Crossing Gate with the apricots still hidden, "
        "because stopping is how crowds decide you are prey.",
        ["vitals", "status"],
    ),
    (
        "ash_lung_cough",
        "The cough finds me at the wrong moment, the wet ash-lung cough that makes "
        "officers step back as if illness were indictment. I lean on the rail until the "
        "spasm passes, embarrassed and furious at my body for betraying me in public; "
        "Ren pretends not to notice in the way that is its own kind of mercy.",
        ["status", "mood"],
    ),
    (
        "knowledge_guild",
        "When the scribe finally leaves, Ren tells me in a voice stripped of performance "
        "that the Guild is collecting private watchwords now, paid per tip, and that "
        "my courier lie may not be enough if someone decides to profit from imagination. "
        "I commit that to memory the way you commit a warning label to a bottle you still "
        "must drink from: with resentment and no alternative.",
        ["milestone", "knowledge"],
    ),
    (
        "technique_flash",
        "Two drunk caravan guards decide I looked at them wrong near the outer lane, and "
        "one reaches for my collar; I do not draw steel because steel is a story gray "
        "loves to finish. I use caldera-sprint the way my body remembers it—not as heroism "
        "but as geometry, a burst of speed that puts the rail between us before their "
        "hands find purchase. They curse; I do not. Victory here is distance, not honor.",
        ["technique", "vitals"],
    ),
    (
        "ren_soften",
        "Ren's anger drains out of him all at once, the way fever breaks, and he admits "
        "in a rough whisper that he kept the scarf and that he should not have snapped "
        "earlier when I was only trying to keep us both alive. I tell him I know, and "
        "I mean it without making it pretty, because pretty words at this gate are how "
        "people get sold.",
        ["mood", "relation"],
    ),
    (
        "return_market_edge",
        "I walk toward Ember Market once more, only to the first cart row, empty-handed "
        "and visible, to prove to myself the apricots were real and not ash-cake shaped "
        "by wishful thinking. The smell of spice confirms it; I turn back toward the gate "
        "before anyone can ask what I am verifying.",
        ["location"],
    ),
    (
        "settle_night",
        "Night settles on the Crossing Gate with the slow inevitability of debt. I tell "
        "Ren I will not forget what he did not say to the sash, and he tells me he will "
        "not forget the apricots marked for Mira, and we leave it at that—not friendship, "
        "not yet, but the beginning of a ledger written in favors instead of fines.",
        ["milestone", "relation"],
    ),
]

# Second arc: longer sentences, explicit durable cues (mood, inventory, milestones, etc.)
PROSE_BEATS_EXT: List[Tuple[str, str, List[str]]] = [
    (
        "mood_anxiety_spiral",
        "What I feel is not quite fear and not quite anger, though both live in the same "
        "room of my chest when the caldera wind turns the gate lamps into trembling halos. "
        "I am anxious in the way you become anxious after too many small lies stack up "
        "without collapsing—each one harmless alone, together a architecture that could "
        "fall on Ren or on Mira or on the stranger I pretend to be when gray sashes ask "
        "for names, and I hate that my hands still shake even when my voice stays level.",
        ["player_mood"],
    ),
    (
        "inventory_toll_chit",
        "Before I leave the wicket I empty my pockets the way a clerk empties a drawer at "
        "shift change: guild toll chit on top, two ember-salt tokens wrapped in rag, the "
        "apricot bag hidden deepest. I tuck the toll chit back into my inner pocket after "
        "checking the ink has not smeared, because a smeared chit is an excuse for a fine "
        "and I cannot afford another debt line on Ledger Row next to names I used to know.",
        ["inventory"],
    ),
    (
        "relation_mira_apology",
        "When Mira Ashford finally stops long enough to listen, I tell her I am sorry for "
        "using her name on fruit I bought without asking, sorry for dragging her into gate "
        "politics by proximity alone, and I mean the apology in the plain way that does "
        "not ask her to forgive me yet—only to understand I am trying to be loyal to people "
        "who still have futures worth protecting, which is a smaller list every winter.",
        ["relation"],
    ),
    (
        "milestone_caravan_memory",
        "I remember the night the Salt Vein caravan burned on the rim road—not as story but "
        "as smell, wet wool and scorched script, the moment I understood the Guild would "
        "always choose toll ledgers over bodies. I file that memory where I keep the others "
        "that changed what I am willing to do for strangers: not forgotten, not confessed "
        "aloud, but present the way old injuries are present when rain comes.",
        ["milestone"],
    ),
    (
        "location_ledger_row_arrival",
        "Ledger Row receives me under an awning that sags like a tired eyebrow, chalk lines "
        "and scratched-out names competing for the same wet grit. I walk toward Ledger Row "
        "with my hands visible and my pace measured, because the board punishes hurry as "
        "surely as it punishes debt, and when I reach the debt board I let the place name "
        "settle in my mouth the way you taste metal after biting your cheek.",
        ["location"],
    ),
    (
        "technique_caldera_sprint_again",
        "The drunk guards come back with friends and one of them decides my collar is a "
        "handle; I refuse to give them steel, but I give them geometry instead, breaking "
        "into caldera-sprint the way the technique was taught—short burst, lungs burning, "
        "rail between us before their fingers find purchase— and when I stop I am shaking "
        "with adrenaline and the old shame of running, which is still cheaper than bleeding.",
        ["technique", "vitals"],
    ),
    (
        "status_ash_lung_flare",
        "The ash-lung flare takes me without warning, a wet cough that folds me at the waist "
        "while passersby treat illness like guilt. I stay on the rail until the spasm passes, "
        "embarrassed and furious at a body that betrays me in public, and I whisper to Ren "
        "when he pretends not to stare that I am fine in the way everyone here is fine, "
        "which is to say not fine at all but still upright.",
        ["status", "mood"],
    ),
    (
        "mood_gratitude_ren",
        "Gratitude arrives late, the way mercy does in this town—after the danger, not before. "
        "I feel grateful toward Ren Carver for the silence he kept when the sash asked about "
        "wool and whispers, grateful in a fierce embarrassed way that makes my throat tight, "
        "because gratitude at the gate is currency too and I do not want him to think I am "
        "buying forgiveness with sentiment I cannot afford to perform.",
        ["mood", "relation"],
    ),
    (
        "inventory_apricots_deliver",
        "I pull the apricot bag from beneath my cloak and press it into Mira's hands with the "
        "string still marked, two handfuls of soft fruit paid for honestly at Ember Market, "
        "and I ask her to eat them before they turn, because gifts that rot become accusations "
        "in a town where everyone counts what you carry as evidence of what you intend.",
        ["inventory", "relation"],
    ),
    (
        "location_return_gate",
        "Night has thickened by the time I climb back toward the Crossing Gate, boots finding "
        "the ash-slick path by memory more than sight, and I walk toward the Crossing Gate "
        "with nothing hidden in my hands because I want Ren to see that I came back at all, "
        "which is its own kind of promise in a place where people disappear into debt chalk "
        "and caravan smoke without anyone writing their names down twice.",
        ["location", "milestone"],
    ),
]

BEAT_SETS: Dict[str, List[Tuple[str, str, List[str]]]] = {
    "core": PROSE_BEATS,
    "ext": PROSE_BEATS_EXT,
    "all": PROSE_BEATS + PROSE_BEATS_EXT,
}


class ApiClient:
    def __init__(self, base: str, timeout: float = 360.0):
        self.base = base.rstrip("/")
        self.timeout = timeout

    def request(self, method: str, path: str, body: Optional[dict] = None) -> Tuple[int, Any]:
        url = f"{self.base}{path}"
        headers = {"Accept": "application/json"}
        data = json.dumps(body).encode("utf-8") if body is not None else None
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return resp.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as ex:
            raw = ex.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw) if raw else {"detail": str(ex)}
            except json.JSONDecodeError:
                payload = {"detail": raw or str(ex)}
            return int(ex.code), payload
        except Exception as ex:
            return 0, {"detail": f"{type(ex).__name__}: {ex}"}


def preview(text: Any, n: int = 200) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def extract_diag(data: dict) -> dict:
    drafts = data.get("drafts") or []
    if drafts and isinstance(drafts[0], dict):
        d = drafts[0].get("diagnostics")
        if isinstance(d, dict):
            return dict(d)
    d = data.get("diagnostics")
    return dict(d) if isinstance(d, dict) else {}


def wait_analyst(client: ApiClient, max_wait_s: float = 180.0) -> dict:
    deadline = time.time() + max_wait_s
    last: dict = {}
    while time.time() < deadline:
        code, live = client.request("GET", "/api/session/live")
        if code != 200:
            return last
        last = live if isinstance(live, dict) else {}
        if not last.get("pending_analyst"):
            return last
        time.sleep(1.0)
    return last


def analyst_pipeline_from(diag: dict, live: dict) -> dict:
    td = live.get("turn_diagnostics") if isinstance(live, dict) else {}
    if not isinstance(td, dict):
        td = {}
    ap = diag.get("analyst_pipeline")
    if isinstance(ap, dict) and ap.get("extractions") is not None:
        return ap
    ap2 = td.get("analyst_pipeline")
    return ap2 if isinstance(ap2, dict) else {}


def slim_extraction(ext: dict) -> dict:
    if not isinstance(ext, dict):
        return {}
    return {
        "type": ext.get("type"),
        "entity": ext.get("entity"),
        "attribute": ext.get("attribute"),
        "new_value": ext.get("new_value"),
        "subject": ext.get("subject"),
        "object": ext.get("object"),
        "predicate": ext.get("predicate"),
        "content": ext.get("content"),
        "confidence": ext.get("confidence"),
        "committed": ext.get("committed"),
        "flag": ext.get("flag"),
        "validation_status": ext.get("validation_status"),
        "contradiction_reason": ext.get("contradiction_reason"),
    }


def _live_turn_diag(live: dict) -> dict:
    td = live.get("turn_diagnostics") if isinstance(live, dict) else {}
    return td if isinstance(td, dict) else {}


def slim_extract_debug(debug: Any) -> dict:
    if not isinstance(debug, dict):
        return {}
    out = {
        "parse": debug.get("parse"),
        "claimed": debug.get("claimed"),
        "schema_mode": debug.get("schema_mode"),
        "schema_dynamic": debug.get("schema_dynamic"),
    }
    raw = debug.get("raw_response_preview")
    if isinstance(raw, str) and raw.strip():
        out["raw_response_preview"] = raw[:8000]
    return out


def slim_applied_ops(ese: Any) -> List[dict]:
    if not isinstance(ese, dict):
        return []
    ops = ese.get("applied_ops") or []
    slim: List[dict] = []
    for op in ops:
        if not isinstance(op, dict):
            continue
        slim.append(slim_extraction(op))
    return slim[:16]


def failure_stages(pipeline: dict, extractions: List[dict]) -> List[str]:
    """Bucket labels for autopsy rollup. Multiple labels can apply to one turn."""
    if not pipeline:
        return ["no_pipeline"]
    stages: List[str] = []
    debug = pipeline.get("extract_debug") if isinstance(pipeline.get("extract_debug"), dict) else {}
    parse = str(debug.get("parse") or "")
    status = str(pipeline.get("status") or "")
    if parse in ("rejected", "invalid_json"):
        stages.append("parse_rejected")
    if status == "skipped" or parse == "empty":
        if not extractions:
            stages.append("extractor_empty")
    if status == "error" and not extractions:
        stages.append("no_pipeline")
    for ext in extractions:
        if not isinstance(ext, dict):
            continue
        if ext.get("committed"):
            stages.append("committed_true")
        else:
            flag = str(ext.get("flag") or "unflagged").strip() or "unflagged"
            stages.append(f"committed_false:{flag}")
    ese = pipeline.get("ese_ledger") if isinstance(pipeline.get("ese_ledger"), dict) else {}
    if ese.get("applied_ops"):
        stages.append("applied_ops")
    if not stages:
        stages.append("no_pipeline")
    return stages


def dominant_stage(stages: List[str]) -> str:
    priority = (
        "no_pipeline",
        "parse_rejected",
        "extractor_empty",
    )
    for key in priority:
        if key in stages:
            return key
    flags = [s for s in stages if s.startswith("committed_false:")]
    if flags and "committed_true" not in stages:
        return flags[0]
    if "committed_true" in stages:
        return "committed_true"
    if "applied_ops" in stages:
        return "applied_ops"
    return stages[0] if stages else "no_pipeline"


def categorize_committed(ext: dict, player_keys: Optional[set] = None) -> List[str]:
    if not ext.get("committed"):
        return []
    et = str(ext.get("type") or "").strip().lower()
    tags: List[str] = []
    if et == "attribute":
        attr = str(ext.get("attribute") or "").lower()
        if attr in ("location.current", "location") or attr.startswith("location."):
            tags.append("location")
        elif "mood" in attr or "emotional" in attr:
            ent = str(ext.get("entity") or "").strip().lower()
            if player_keys and ent in player_keys:
                tags.append("player_mood")
            else:
                tags.append("mood")
        elif attr.startswith("inventory."):
            tags.append("inventory")
        elif attr.startswith("technique."):
            tags.append("technique")
        elif attr.startswith("knowledge."):
            tags.append("knowledge")
        elif attr.startswith("status.") or attr.startswith("vitals."):
            tags.append("status")
        else:
            tags.append("attribute")
    elif et == "relation":
        tags.append("relation")
    elif et == "milestone":
        tags.append("milestone")
    elif et == "vitals_delta":
        tags.append("vitals")
    elif et == "time_skip":
        tags.append("time")
    return tags


def player_name_keys(persona: str, init: dict) -> set:
    keys = set()
    raw = str(persona or "").replace("_", " ").strip().lower()
    if raw:
        keys.add(raw)
    for char in (init.get("characters") or []) if isinstance(init, dict) else []:
        if not isinstance(char, dict):
            continue
        cid = str(char.get("character_id") or char.get("id") or "").strip()
        if char.get("is_player") or cid == persona:
            name = str(char.get("name") or "").strip().lower()
            if name:
                keys.add(name)
    return keys


def score_targets(targets: List[str], tags: List[str]) -> bool:
    if not targets:
        return True
    want = set(targets)
    got = set(tags)
    if "status" in want and ("status" in got or "vitals" in got):
        return True
    if "vitals" in want and "vitals" in got:
        return True
    return bool(want & got)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--world", default="ashfall_crossing")
    ap.add_argument("--persona", default="jordan_reed")
    ap.add_argument("--npc", default="ren_carver")
    ap.add_argument("--report-tag", default="")
    ap.add_argument(
        "--beat-set",
        choices=tuple(BEAT_SETS.keys()),
        default="all",
        help="core=17 beats, ext=10 extension, all=both",
    )
    ap.add_argument("--max-turns", type=int, default=0, help="0 = all beats")
    args = ap.parse_args()

    beats = list(BEAT_SETS.get(args.beat_set) or PROSE_BEATS)
    if args.max_turns and args.max_turns > 0:
        beats = beats[: args.max_turns]

    client = ApiClient(args.base)
    code, ping = client.request("GET", "/api/ping")
    if code != 200:
        print(f"[prose] API ping failed: {ping}", file=sys.stderr)
        return 2

    client.request("POST", "/api/park", {})
    init_body = {
        "world": args.world,
        "mode": "api",
        "characters": [args.persona, args.npc, "mira_ashford"],
        "user_character": args.persona,
        "persona_id": args.persona,
        "scene": "Crossing Gate",
        "start_chapter_name": "Analyst prose gauntlet",
        "session_label": f"Prose gauntlet {datetime.now().strftime('%H:%M')}",
        "play_profile": "simulation",
        "starting_scenario": (
            "Ash hangs in the lamplight at the Crossing Gate. Ren Carver works the "
            "inner wicket. Ember Market murmurs down the lane."
        ),
        "systems": {
            "lore": True,
            "techniques": True,
            "inventory": True,
            "analyst": True,
            "referee": True,
            "memory": True,
            "referenced_entities": True,
        },
        "use_inventory": True,
    }
    code, init = client.request("POST", "/api/init", init_body)
    if code != 200 or not isinstance(init, dict) or init.get("error"):
        print(f"[prose] init failed: {init}", file=sys.stderr)
        return 2

    sid = str(init.get("session_id") or "")
    player_keys = player_name_keys(args.persona, init)
    print(f"[prose] init ok sid={sid} turns={len(beats)}")

    turns: List[dict] = []
    category_totals: DefaultDict[str, int] = defaultdict(int)
    type_totals: DefaultDict[str, int] = defaultdict(int)
    target_hits = 0
    target_total = 0

    for i, (label, user_input, targets) in enumerate(beats, 1):
        print(f"[prose] turn {i}/{len(beats)} `{label}` …")
        t0 = time.time()
        code, data = client.request(
            "POST", "/api/turn", {"user_input": user_input, "stream": False}
        )
        elapsed = time.time() - t0
        ok = code == 200 and isinstance(data, dict) and not data.get("error")
        diag = extract_diag(data if isinstance(data, dict) else {})
        live = wait_analyst(client) if ok else {}
        live_td = _live_turn_diag(live)
        pipeline = analyst_pipeline_from(diag, live)
        if not pipeline and isinstance(live_td.get("analyst_pipeline"), dict):
            pipeline = live_td["analyst_pipeline"]
        extractions = [
            e for e in (pipeline.get("extractions") or []) if isinstance(e, dict)
        ]
        committed = [e for e in extractions if e.get("committed")]
        stages = failure_stages(pipeline, extractions)
        turn_tags: List[str] = []
        for ext in committed:
            et = str(ext.get("type") or "unknown")
            type_totals[et] += 1
            for tag in categorize_committed(ext, player_keys):
                category_totals[tag] += 1
                turn_tags.append(tag)

        scored = [t for t in targets if t != "player_mood"]
        target_total += 1 if scored else 0
        hit = score_targets(scored, turn_tags) if scored else None
        if scored and hit:
            target_hits += 1

        scene = str(live.get("scene") or "")
        explicit_move = diag.get("explicit_location_move") or live_td.get("explicit_location_move")
        if isinstance(explicit_move, dict) and not scene:
            scene = str(explicit_move.get("label") or "")
        loc_resolve = diag.get("location_resolve") or live_td.get("location_resolve")
        winner = loc_resolve.get("winner") if isinstance(loc_resolve, dict) else None
        rec = {
            "n": i,
            "label": label,
            "targets": targets,
            "targets_hit": hit if targets else None,
            "ok": ok,
            "elapsed_s": round(elapsed, 2),
            "scene": scene,
            "scene_from_travel": (
                str(explicit_move.get("label") or "")
                if isinstance(explicit_move, dict)
                else ""
            ),
            "analyst_status": pipeline.get("status"),
            "analyst_skip": diag.get("analyst_skip") or live_td.get("analyst_skip"),
            "dpr": diag.get("dpr") or live_td.get("dpr"),
            "analyst_material": diag.get("analyst_material") or live_td.get("analyst_material"),
            "extract_debug": slim_extract_debug(pipeline.get("extract_debug")),
            "validation_bypass": pipeline.get("validation_bypass")
            if isinstance(pipeline.get("validation_bypass"), dict)
            else {},
            "failure_stages": stages,
            "dominant_stage": dominant_stage(stages),
            "committed_count": len(committed),
            "committed_tags": sorted(set(turn_tags)),
            "extractions": [slim_extraction(e) for e in extractions[:16]],
            "committed": [slim_extraction(e) for e in committed[:12]],
            "applied_ops": slim_applied_ops(pipeline.get("ese_ledger")),
            "location_resolve": winner,
            "explicit_location_move": explicit_move if isinstance(explicit_move, dict) else None,
            "user_preview": preview(user_input, 160),
            "narration_preview": preview(
                data.get("narration_text") or data.get("narration") if isinstance(data, dict) else "",
                160,
            ),
        }
        turns.append(rec)
        mark = "OK" if ok else "FAIL"
        print(
            f"  [{mark}] {elapsed:.1f}s scene={scene!r} "
            f"committed={len(committed)} tags={rec['committed_tags']} "
            f"stage={rec['dominant_stage']} "
            f"target={'hit' if hit else 'miss' if targets else '-'}"
        )
        if not ok:
            break
        time.sleep(0.35)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    tag = f"_{args.report_tag}" if args.report_tag else ""
    json_path = REPORT_DIR / f"live_analyst_prose_gauntlet{tag}_{stamp}.json"
    md_path = REPORT_DIR / f"live_analyst_prose_gauntlet{tag}_{stamp}.md"

    stage_counts: DefaultDict[str, int] = defaultdict(int)
    for turn in turns:
        for stage in turn.get("failure_stages") or []:
            stage_counts[stage] += 1
    summary = {
        "category_commits": dict(category_totals),
        "type_commits": dict(type_totals),
        "target_beats_with_expectations": target_total,
        "target_beats_hit": target_hits,
        "turns_ok": sum(1 for t in turns if t["ok"]),
        "turns_total": len(turns),
        "failure_stage_counts": dict(stage_counts),
    }
    report = {
        "kind": "live_analyst_prose_gauntlet",
        "beat_set": args.beat_set,
        "session_id": sid,
        "started": datetime.now(timezone.utc).isoformat(),
        "summary": summary,
        "turns": turns,
    }
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        "# Analyst prose gauntlet",
        "",
        f"- Session: `{sid}`",
        f"- Turns: **{summary['turns_ok']}** / {summary['turns_total']}",
        f"- Target beats hit: **{target_hits}** / {target_total}",
        "",
        "## Committed emits by category",
        "",
    ]
    for cat, n in sorted(category_totals.items(), key=lambda x: (-x[1], x[0])):
        lines.append(f"- **{cat}**: {n}")
    lines.append("")
    lines.append(
        "Player-mood beats (`player_mood`) are expected misses: the player owns that state, so they are not scored."
    )
    lines.append("")
    lines.append("## Committed types")
    lines.append("")
    for kind, n in sorted(type_totals.items(), key=lambda x: (-x[1], x[0])):
        lines.append(f"- **{kind}**: {n}")
    lines.append("")
    lines.append("## Failure stages")
    lines.append("")
    for stage, n in sorted(stage_counts.items(), key=lambda x: (-x[1], x[0])):
        lines.append(f"- `{stage}`: {n}")
    lines.append("")
    lines.append("## Turns")
    lines.append("")
    for t in turns:
        lines.append(f"### {t['n']}. `{t['label']}`")
        lines.append("")
        lines.append(
            f"_scene={t['scene']!r} stage={t.get('dominant_stage')} "
            f"committed={t['committed_count']} tags={t['committed_tags']} "
            f"targets={t['targets']} hit={t['targets_hit']}_"
        )
        if t.get("committed"):
            lines.append("")
            lines.append("```json")
            lines.append(json.dumps(t["committed"], indent=2, ensure_ascii=False))
            lines.append("```")
        lines.append("")

    md_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n[prose] json: {json_path}")
    print(f"[prose] md:   {md_path}")
    print(f"[prose] categories: {dict(category_totals)}")
    print(f"[prose] target hits: {target_hits}/{target_total}")
    return 0 if summary["turns_ok"] == summary["turns_total"] else 1


if __name__ == "__main__":
    sys.exit(main())
