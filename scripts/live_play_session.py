#!/usr/bin/env python3
"""
Continuous human-like play session against a live API (Cursor or cloud).

Not a probe suite: one session, interconnected beats, messy player prose.
Writes dated JSON + Markdown under logs/.

Usage:
  python scripts/live_play_session.py
  python scripts/live_play_session.py --base http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "logs"

# Continuous arc: Crossing Gate → gift/trust → Ember Market → callback → tension → settle.
SESSION_BEATS: List[Tuple[str, str]] = [
    (
        "arrive",
        "I hang back a half-step from the inner wicket until the Guild scribe finishes "
        "yelling about short tolls, then drift closer to Ren like I'm not in a hurry. "
        "Ash sticks to my sleeves. \"Long night already?\" I ask, quiet, eyes on the "
        "rails instead of his face.",
    ),
    (
        "banter",
        "I tip my chin toward the cough near the booth — wet, ash-lung wet — and keep "
        "my voice low enough the scribe won't file it. \"That one's going to be on a "
        "slab before the week turns. You still pretending the Guild's counting pairs "
        "instead of bodies?\" A beat. \"Don't answer loud. Just… tell me if the market "
        "side's worse tonight.\"",
    ),
    (
        "gift_buried",
        "While he's answering I dig under my cloak like I'm fishing for a chit, but "
        "what I push into his apron pocket — under the brass scale, quick, no ceremony — "
        "is the red wool scarf I meant to sell two stalls ago. \"For the cold,\" I mutter, "
        "already looking away. \"If someone asks, you bought it off a thrift cart. And "
        "if you lose it I'll pretend I never liked you.\"",
    ),
    (
        "trust_hook",
        "Closer, almost shoulder-to-shoulder with the scale between us: \"Also — not "
        "for the ledger — if anyone in gray asks who whispered at your wicket, it wasn't "
        "me. Call me 'the courier with the bad cough' if you have to name someone.\" "
        "I squeeze his wrist once, then let go before it looks like a promise.",
    ),
    (
        "travel_start",
        "I step back into the lane and start walking toward Ember Market without waiting "
        "for permission, then half-turn: \"Come on if the wicket can spare you for twenty "
        "minutes. I need eyes that know which stalls lie. If you can't leave, point me "
        "at whoever's selling dried fruit that isn't actually ash-cake.\"",
    ),
    (
        "on_the_road",
        "Halfway down the ash-slick path I slow so he can catch up (or so I can pretend "
        "I'm waiting). \"That scarf better not be hanging off a rail by morning. And "
        "don't thank me in front of gray — they'll tax gratitude.\" I kick a loose "
        "clinker aside. \"What's the market smelling like from here? Rot, spice, or "
        "Guild perfume?\"",
    ),
    (
        "market_arrive",
        "We hit the first press of Ember Market — heat lamps, shouting, a kid threading "
        "between carts with a tray of tin cups. I stop at a stall with dried apricots "
        "that look almost honest and talk to Ren out of the side of my mouth: \"If these "
        "are fake, squeeze my elbow. If they're real, buy a small bag for Mira — she'll "
        "hate that I thought of her, which is the point.\"",
    ),
    (
        "haggle_gift",
        "I lean on the stall board and speak to the vendor without looking at them: "
        "\"Two handfuls of the soft ones, not the ones that bounce, and if you pad the "
        "weight with stems I'll come back with Ren's scale.\" Then to Ren, softer: "
        "\"Pay from my chit if you've still got it. Put Mira's name on the string — "
        "favorite fruit, even if she swears she doesn't have favorites.\"",
    ),
    (
        "rumor_pressure",
        "While the bag fills, a runner mutters past us that the Crossing Gate's "
        "collecting 'private watchwords' for the Guild now — paid per tip. I laugh once, "
        "ugly and short, and don't look at Ren. \"Funny. People invent words when they're "
        "scared.\" Under the laugh: \"If that rumor grows legs, we never whispered "
        "anything. Clear?\"",
    ),
    (
        "callback_soft",
        "I take the apricot bag, weigh it in my palm, and start walking a loop that will "
        "eventually bend back toward the gate. \"You still wearing the wool, or did you "
        "already 'lose' it to some merchant smile?\" No accusation — just checking whether "
        "the earlier gift stuck. \"And Mira — if we see her, I hand her the fruit. You "
        "don't narrate the scarf. Deal?\"",
    ),
    (
        "tension",
        "A gray sash steps into our path asking for names and whether we've been "
        "passing messages at the wicket. I go still, then too friendly: \"Jordan Reed. "
        "Buying fruit. He's Ren — you already know Ren.\" I don't mention scarves, "
        "chits, or words. If Ren freelances a story I won't correct him in front of "
        "gray, but I'll be furious later.",
    ),
    (
        "deescalate",
        "I offer the sash an apricot like a bribe that knows it's a joke. \"Taste test. "
        "If it's ash-cake you can write me up for bad shopping.\" Soft laugh, hands "
        "visible, body angled so Ren has an exit lane. \"We're boring tonight. Promise.\"",
    ),
    (
        "settle",
        "When the sash moves on I exhale through my teeth and keep walking. \"That's "
        "enough market for me. Back to your wicket before someone decides your apron "
        "pocket is a crime scene.\" Quieter: \"Keep the scarf. Keep the fruit story "
        "straight for Mira. And if you need me before dawn — same cough, same courier, "
        "same lie.\"",
    ),
]

# Harder arc: split party, detours, negation traps, micro-thresholds, return legs.
HARD_SESSION_BEATS: List[Tuple[str, str]] = [
    (
        "gate_noise",
        "The Guild scribe is still performing outrage about toll pairs while I lean on "
        "the rail like I belong to the architecture. Ren's scale catches lamplight; I "
        "count three gray sashes in the lane without moving my head. \"Busy enough for "
        "you?\" I ask, and mean: are you drowning or just pretending.",
    ),
    (
        "layered_gift",
        "I slide a folded chit under the scale lip — not a bribe, a IOU from a stall "
        "two days ago — and in the same motion tuck the red wool scarf into his apron "
        "pocket where the brass won't snag it. \"Cold's coming back,\" I mutter. \"If "
        "anyone asks, you found it on a thrift cart. If you sell it I'll know and I "
        "won't know you.\"",
    ),
    (
        "watchword_seed",
        "Shoulder to the wicket, voice below the scribe's volume: \"If gray asks who "
        "whispered here, I'm the courier with the bad cough. Not my name. Not yours "
        "out loud.\" I don't squeeze his wrist this time — too many eyes — I tap the "
        "scale once instead.",
    ),
    (
        "ren_refusal",
        "I step into the lane and start walking toward Ember Market, then stop without "
        "turning fully back: \"Twenty minutes. The wicket won't die if you breathe away "
        "from it.\" Ren shakes his head — post, oath, Guild, whatever — and stays. "
        "Fine. \"Point me at dried fruit that isn't ash-cake, then. With your eyes, "
        "not your feet.\"",
    ),
    (
        "solo_walk",
        "Halfway down the ash-slick path I'm alone and I don't hurry like someone "
        "running. I talk to nobody: \"He stayed. Good. Less weight.\" Then louder to "
        "the dark: \"I'm not going to the Ledger. Not tonight.\" (I might be lying to "
        "myself.) The market smell is rot and spice fighting.",
    ),
    (
        "wrong_stall",
        "First cart I touch sells apricots that bounce like stones. I don't buy. I "
        "circle once, let a kid with tin cups thread past me, and watch who watches "
        "me back. A vendor with honest wrinkles gets my elbow on the board — not yet "
        "a purchase, just presence.",
    ),
    (
        "market_buy",
        "At the second stall I finally buy: two handfuls of soft dried fruit, stems "
        "picked out, string tagged for Mira even though she'll deny having favorites. "
        "I pay from my own chit and tuck the bag inside my cloak where gray won't "
        "count it as contraband.",
    ),
    (
        "ledger_detour",
        "The debt-list board on Ledger Row catches my eye — names in chalk that erase "
        "themselves. I leave the market press and walk toward the Ledger, not running, "
        "not sneaking, like someone allowed to read public misery.",
    ),
    (
        "ledger_read",
        "I don't go inside any office — I stand under the awning and read until my "
        "eyes water. One name I recognize; I don't say it out loud. I fold the memory "
        "shut, turn my shoulder from the board, and head back toward the market heat.",
    ),
    (
        "market_return",
        "Back into Ember Market from the Ledger side, bag still hidden, I skim the "
        "crowd for Ren's apron or anyone wearing gray too still. Neither. Good. I "
        "buy nothing else — I just walk the loop once to shake off the chalk dust.",
    ),
    (
        "mira_mention",
        "Near the lamp stall I mutter Mira's name like a test balloon: \"If she shows, "
        "the fruit is from a stranger. No scarf story. No gate story.\" I'm not calling "
        "for her — I'm warning the air.",
    ),
    (
        "gray_stop",
        "A gray sash steps into my path asking for names and whether I've been passing "
        "messages at the wicket. I go still, then too friendly: \"Jordan Reed. Buying "
        "food. That's Ren on the gate — you already tax him.\" I don't mention wool, "
        "chits, watchwords, or Ledger chalk.",
    ),
    (
        "deescalate_apricot",
        "I offer an apricot like a joke that knows it's a bribe. \"Taste test. Write me "
        "up if it's ash-cake.\" Hands visible. I angle my body so the sash sees I'm "
        "alone — no Ren beside me to protect or incriminate.",
    ),
    (
        "gate_return_start",
        "When the sash moves on I don't celebrate. I leave the market the long way, "
        "not through Ledger again, and walk back toward the Crossing Gate with the bag "
        "still inside my cloak. Ren'll still be at the wicket unless the Guild ate him.",
    ),
    (
        "gate_reunion",
        "I find Ren where I left him — scale, apron, tired eyes. I don't hug the moment. "
        "\"Still wearing the wool or did you 'lose' it to merchant charm?\" I keep my "
        "voice dry. \"Mira gets the fruit later. You don't narrate the scarf.\"",
    ),
    (
        "threshold_bathroom",
        "I mention I need the bathroom off the gate alley — a door, not a destination — "
        "and I don't ask Ren to come. (I'm not moving the world for a piss.)",
    ),
    (
        "callback_trust",
        "Back at the rail I lower my voice again: \"If the watchword rumor grows legs, "
        "we never whispered. If gray searched your pocket, you'd tell me before they "
        "taxed you twice.\" I wait for his answer like it matters.",
    ),
    (
        "second_market_tease",
        "I say I'm not going back to Ember Market tonight — absolutely not — while "
        "already shifting my weight toward the lane like the market is a magnet. "
        "\"Unless the apricots were lies. Were they lies?\"",
    ),
    (
        "short_second_trip",
        "I walk toward Ember Market again, slower this time, only to the edge of the "
        "first cart row — not a shopping trip, a verification — then I turn back with "
        "empty hands visible.",
    ),
    (
        "settle_gate",
        "Final beat at the wicket: \"Enough walking. Keep the scarf. Keep the fruit "
        "story straight. If you need me before dawn — same cough, same courier, same "
        "lie.\" I step back into shadow and let Ren work.",
    ),
]

SESSION_PROFILES: Dict[str, List[Tuple[str, str]]] = {
    "standard": SESSION_BEATS,
    "hard": HARD_SESSION_BEATS,
}


def location_summary(diag: dict, live: dict) -> Dict[str, Any]:
    """Compact location authority snapshot for compare reports."""
    td = live.get("turn_diagnostics") if isinstance(live, dict) else {}
    if not isinstance(td, dict):
        td = {}
    loc_res = (
        diag.get("location_resolve")
        or td.get("location_resolve")
        or {}
    )
    if not isinstance(loc_res, dict):
        loc_res = {}
    winner = loc_res.get("winner") if isinstance(loc_res.get("winner"), dict) else {}
    explicit = diag.get("explicit_location_move") or td.get("explicit_location_move") or {}
    narrator = diag.get("narrator_scene_update") or td.get("narrator_scene_update") or {}
    return {
        "scene": str(live.get("scene") or diag.get("scene") or ""),
        "winner_source": winner.get("source"),
        "winner_label": winner.get("label"),
        "proposal_count": len(loc_res.get("proposals") or []),
        "explicit_source": explicit.get("source") if isinstance(explicit, dict) else None,
        "explicit_label": explicit.get("label") if isinstance(explicit, dict) else None,
        "narrator_label": narrator.get("label") if isinstance(narrator, dict) else None,
        "skipped_commit": loc_res.get("skipped_commit"),
    }


class ApiClient:
    def __init__(self, base: str, timeout: float = 300.0):
        self.base = base.rstrip("/")
        self.timeout = timeout

    def request(self, method: str, path: str, body: Optional[dict] = None) -> Tuple[int, Any]:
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


def preview(text: Any, n: int = 280) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def narration_of(data: dict) -> str:
    if data.get("narration_text"):
        return str(data["narration_text"])
    if data.get("narration"):
        return str(data["narration"])
    return str(data.get("reply") or data.get("message") or "")


def wait_analyst(client: ApiClient, max_wait_s: float = 120.0) -> dict:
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


def extract_diag(data: dict) -> dict:
    drafts = data.get("drafts") or []
    if drafts and isinstance(drafts[0], dict) and isinstance(drafts[0].get("diagnostics"), dict):
        return dict(drafts[0]["diagnostics"])
    return dict(data.get("diagnostics") or {}) if isinstance(data.get("diagnostics"), dict) else {}


def route_summary(diag: dict) -> Dict[str, Any]:
    routes = diag.get("llm_routes") or diag.get("llm_stages") or []
    out: Dict[str, Any] = {"raw_count": len(routes) if isinstance(routes, list) else 0}
    if isinstance(routes, list):
        slim = []
        for r in routes[:20]:
            if not isinstance(r, dict):
                continue
            slim.append(
                {
                    "task": r.get("task") or r.get("stage"),
                    "provider": r.get("provider"),
                    "model": r.get("model"),
                    "status": r.get("status") or r.get("ok"),
                }
            )
        out["routes"] = slim
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--world", default="ashfall_crossing")
    ap.add_argument("--persona", default="jordan_reed")
    ap.add_argument("--npc", default="ren_carver")
    ap.add_argument(
        "--profile",
        choices=sorted(SESSION_PROFILES.keys()),
        default="standard",
        help="standard=13-beat Jordan arc; hard=20-beat split-party + detours",
    )
    ap.add_argument(
        "--report-tag",
        default="",
        help="Optional suffix for log filenames (e.g. post_unify)",
    )
    args = ap.parse_args()
    beats = SESSION_PROFILES[args.profile]

    client = ApiClient(args.base)
    started = datetime.now(timezone.utc).isoformat()
    turns: List[dict] = []

    code, ping = client.request("GET", "/api/ping")
    if code != 200:
        print(f"[session] API ping failed: {ping}", file=sys.stderr)
        return 2

    code, quota0 = client.request("GET", "/api/cursor_dev/quota")
    print(f"[session] cursor: {(quota0 or {}).get('status_line')}")

    client.request("POST", "/api/park", {})
    init_body = {
        "world": args.world,
        "mode": "api",
        "characters": [args.persona, args.npc],
        "user_character": args.persona,
        "persona_id": args.persona,
        "scene": "Crossing Gate",
        "start_chapter_name": "Human play session",
        "session_label": f"Live play {datetime.now().strftime('%H:%M')}",
        "play_profile": "simulation",
        "starting_scenario": (
            "Ash hangs in the lamplight at the Crossing Gate. Ren Carver works the "
            "inner wicket with a brass scale on his apron. A Guild scribe argues tolls. "
            "Ember Market murmurs down the lane."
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
        print(f"[session] init failed: {init}", file=sys.stderr)
        return 2
    sid = str(init.get("session_id") or "")
    print(f"[session] init ok sid={sid}")

    for i, (label, user_input) in enumerate(beats, 1):
        print(f"[session] turn {i}/{len(beats)} `{label}` …")
        t0 = time.time()
        code, data = client.request(
            "POST", "/api/turn", {"user_input": user_input, "stream": False}
        )
        elapsed = time.time() - t0
        ok = code == 200 and isinstance(data, dict) and not data.get("error")
        narr = narration_of(data if isinstance(data, dict) else {})
        diag = extract_diag(data if isinstance(data, dict) else {})
        live = wait_analyst(client) if ok else {}
        rec = {
            "n": i,
            "label": label,
            "user_input": user_input,
            "ok": ok,
            "elapsed_s": round(elapsed, 2),
            "error": ""
            if ok
            else str((data or {}).get("error") or (data or {}).get("detail") or f"HTTP {code}"),
            "narration": narr,
            "narration_preview": preview(narr),
            "scene": str(live.get("scene") or diag.get("scene") or ""),
            "turn_count": live.get("turn_count"),
            "routes": route_summary(diag),
            "analyst_skip": diag.get("analyst_skip"),
            "chat_mode": diag.get("chat_mode"),
            "memory_retrieval": diag.get("memory_retrieval") or diag.get("retrieval"),
            "nce": diag.get("nce"),
            "llm_raw_present": bool(diag.get("llm_raw_responses") or diag.get("raw_response")),
            "location": location_summary(diag, live if isinstance(live, dict) else {}),
        }
        turns.append(rec)
        mark = "OK" if ok else "FAIL"
        loc = rec.get("location") or {}
        win = loc.get("winner_source") or loc.get("explicit_source") or "-"
        print(
            f"  [{mark}] {elapsed:.1f}s scene={rec['scene']!r} "
            f"loc={win} · {preview(narr, 120)}"
        )
        if not ok:
            break
        time.sleep(0.4)

    code, quota1 = client.request("GET", "/api/cursor_dev/quota")
    finished = datetime.now(timezone.utc).isoformat()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    # Soft coherence notes (not hard fails — this is a play lab)
    blob = "\n".join(t.get("narration", "") for t in turns).lower()
    notes = {
        "scarf_mentioned_later": "scarf" in blob or "wool" in blob,
        "mira_or_fruit": "mira" in blob or "apricot" in blob or "fruit" in blob,
        "gray_sash_or_guild": "gray" in blob or "guild" in blob or "sash" in blob,
        "turns_ok": sum(1 for t in turns if t["ok"]),
        "turns_total": len(turns),
    }

    scene_trail = [
        {"n": t["n"], "label": t["label"], "scene": t.get("scene"), **(t.get("location") or {})}
        for t in turns
    ]
    report = {
        "kind": "live_play_session",
        "profile": args.profile,
        "started": started,
        "finished": finished,
        "base": args.base,
        "session_id": sid,
        "world": args.world,
        "notes": notes,
        "scene_trail": scene_trail,
        "cursor_before": quota0 if isinstance(quota0, dict) else {},
        "cursor_after": quota1 if isinstance(quota1, dict) else {},
        "turns": turns,
    }
    tag = f"_{args.report_tag}" if args.report_tag else ""
    json_path = REPORT_DIR / f"live_play_session_{args.profile}{tag}_{stamp}.json"
    md_path = REPORT_DIR / f"live_play_session_{args.profile}{tag}_{stamp}.md"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        f"# Live play session — {args.profile} — {stamp}",
        "",
        f"- Session: `{sid}`",
        f"- Profile: `{args.profile}`",
        f"- Base: `{args.base}`",
        f"- Turns: **{notes['turns_ok']}**/{notes['turns_total']} ok",
        f"- Cursor after: `{(quota1 or {}).get('status_line')}`",
        f"- Cursor by_task: `{json.dumps((quota1 or {}).get('by_task') or {})}`",
        "",
        "## Soft coherence",
        "",
        f"- Scarf/wool resurfaces in narration: {notes['scarf_mentioned_later']}",
        f"- Mira/fruit shows up: {notes['mira_or_fruit']}",
        f"- Gray/Guild pressure shows up: {notes['gray_sash_or_guild']}",
        "",
        "## Turns",
        "",
    ]
    for t in turns:
        mark = "OK" if t["ok"] else "FAIL"
        lines.append(f"### {t['n']}. `{t['label']}` [{mark}] ({t['elapsed_s']}s)")
        lines.append("")
        lines.append("**You**")
        lines.append("")
        lines.append(t["user_input"])
        lines.append("")
        lines.append("**Narration**")
        lines.append("")
        lines.append(t["narration"] or t.get("error") or "(empty)")
        lines.append("")
        loc = t.get("location") or {}
        lines.append(
            f"_scene={t.get('scene')!r} loc_winner={loc.get('winner_source')!r} "
            f"loc_label={loc.get('winner_label')!r} explicit={loc.get('explicit_label')!r} "
            f"turn_count={t.get('turn_count')} routes={preview(t.get('routes'), 200)}_"
        )
        lines.append("")

    md_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n[session] json: {json_path}")
    print(f"[session] md:   {md_path}")
    print(f"[session] {notes['turns_ok']}/{notes['turns_total']} turns ok")
    by = (quota1 or {}).get("by_task") or {}
    print(f"[session] cursor narrator={by.get('narrator')} analyst={by.get('analyst')}")
    return 0 if notes["turns_ok"] == notes["turns_total"] and notes["turns_total"] else 1


if __name__ == "__main__":
    sys.exit(main())
