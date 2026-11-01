#!/usr/bin/env python3
"""
Scott Pilgrim live story QA.

Runs a continuous Jack + Kim apartment arc, then a short Character Talk with Kim.
Writes a readable transcript under logs/.

Usage:
  python scripts/scott_story_qa.py
  python scripts/scott_story_qa.py --mode world --max-turns 12
  python scripts/scott_story_qa.py --mode talk
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "logs"
APARTMENT = "Scott and Wallace's Apartment"


@dataclass
class Finding:
    severity: str  # fail | warn | info
    name: str
    detail: str = ""


@dataclass
class TurnRecord:
    suite: str
    label: str
    kind: str
    user_input: str
    ok: bool
    elapsed_s: float
    narration: str = ""
    error: str = ""
    turn_no: Optional[int] = None
    scene: str = ""
    analyst_line: str = ""
    routes: str = ""
    fallback: str = ""
    draft_count: int = 0
    active_draft: int = 0
    diagnostics: Dict[str, Any] = field(default_factory=dict)
    live: Dict[str, Any] = field(default_factory=dict)


class ApiClient:
    def __init__(self, base: str, timeout: float = 240.0):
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


def narration_from_turn(data: dict) -> str:
    text = str(data.get("narration_text") or data.get("narration") or "").strip()
    if text:
        return text
    panels = data.get("panels") or []
    chunks: List[str] = []
    for panel in panels:
        if not isinstance(panel, dict):
            continue
        speaker = str(panel.get("speaker") or "").strip()
        body = str(panel.get("text") or panel.get("content") or "").strip()
        if not body:
            continue
        if speaker and str(panel.get("type") or "") == "dialogue":
            chunks.append(f"{speaker}: \"{body}\"")
        else:
            chunks.append(body)
    return "\n\n".join(chunks).strip()


def format_routes(diag: dict) -> Tuple[str, str]:
    routes = diag.get("llm_routes") if isinstance(diag, dict) else None
    if not isinstance(routes, list):
        return "", ""
    bits: List[str] = []
    fails: List[str] = []
    for row in routes:
        if not isinstance(row, dict):
            continue
        role = str(row.get("task") or row.get("role") or "narrator")
        provider = str(row.get("provider") or "")
        model = str(row.get("model") or "")
        flag = " [fallback]" if row.get("fallback_used") else ""
        bits.append(f"{role}={provider}/{model}{flag}".strip("="))
        for item in row.get("failed") or []:
            fails.append(str(item)[:180])
    return "; ".join(bits), "; ".join(fails)


def analyst_line(live: dict) -> str:
    analyst = live.get("analyst") if isinstance(live, dict) else None
    if not isinstance(analyst, dict):
        return ""
    status = str(analyst.get("status") or "none")
    merged = analyst.get("deferred_state_merged")
    pending = analyst.get("pending")
    lines = analyst.get("summary_lines") or []
    extra = ""
    if isinstance(lines, list) and lines:
        extra = " | " + "; ".join(str(x) for x in lines[:4])
    pipe = {}
    diag = live.get("turn_diagnostics") if isinstance(live.get("turn_diagnostics"), dict) else {}
    if isinstance(diag.get("analyst_pipeline"), dict):
        pipe = diag["analyst_pipeline"]
    reason = str(pipe.get("reason") or "")
    skip = diag.get("analyst_skip") if isinstance(diag.get("analyst_skip"), dict) else {}
    skip_reason = str(skip.get("reason") or "")
    bits = [f"status={status}", f"merged={merged}", f"pending={pending}"]
    if reason:
        bits.append(f"reason={reason}")
    if skip_reason:
        bits.append(f"skip={skip_reason}")
    return " ".join(bits) + extra


def provider_error(text: str) -> bool:
    low = str(text or "").lower()
    return any(tok in low for tok in ("rate limit", "429", "quota", "all providers failed", "unavailable"))


def wait_analyst(client: ApiClient, findings: List[Finding], max_wait_s: float = 90.0) -> dict:
    deadline = time.time() + max_wait_s
    last: dict = {}
    while time.time() < deadline:
        code, live = client.request("GET", "/api/session/live")
        if code != 200 or not isinstance(live, dict):
            findings.append(Finding("warn", "analyst_poll", f"HTTP {code}"))
            return last
        last = live
        if not last.get("pending_analyst"):
            return last
        time.sleep(1.5)
    findings.append(Finding("warn", "analyst_settle", f"still pending after {max_wait_s:.0f}s"))
    return last


STORY: List[Tuple[str, str, str]] = [
    (
        "wake_late",
        "play",
        "*The show got out late and we never made it to separate sides of the mattress. "
        "Kim is in my t-shirt and nothing else worth mentioning. I wake up with her knee in my ribs.* "
        "\"If this is your idea of a drum solo, the timing's off.\"",
    ),
    (
        "kiss",
        "play",
        "*I roll her off my ribs and kiss her before either of us can make it a bit. "
        "Her mouth tastes like cheap beer and toothpaste she stole from Wallace.* "
        "\"Stay. The city can file a complaint in the morning.\"",
    ),
    ("listen_kiss", "continue", ""),
    (
        "wallace_walks_in",
        "play",
        "*The bedroom door opens. Wallace Wells is in a robe, holding cereal, and he does not look surprised.* "
        "I yank the blanket up to Kim's shoulders and stare at the ceiling.* "
        "\"Wallace. We are having a private medical emergency. Go away.\"",
    ),
    (
        "flee_apartment",
        "play",
        "*I pull on scrubs over nothing sensible, toss Kim her jeans, and head for the door with one boot on.* "
        "\"If he narrates this to Scott I am moving to Hamilton. Street. Now.\"",
    ),
    (
        "streetcar",
        "play",
        "*We catch the streetcar half-dressed and laughing too loud. I stand so she can sit, then sit anyway because my knees hate me.* "
        "\"Tell me that wasn't the worst show of your life and I'll buy you a terrible hot dog.\"",
    ),
    (
        "hotdog",
        "play",
        "*The hot dog cart guy judges us. I buy two. I put mustard on hers exactly wrong on purpose.* "
        "\"This is romantic. Don't ruin it by being correct.\"",
    ),
    (
        "spawn_patel",
        "slash",
        '/spawn "Matthew Patel"',
    ),
    (
        "patel_arrives",
        "play",
        "*Matthew Patel drops onto the sidewalk in a cape like the streetcar personally offended him. "
        "Demon hipster girls hover behind him, hissing in chorus.* "
        "\"Absolutely not. We are off the clock. Take the audition somewhere with a door.\"",
    ),
    ("combat_on", "slash", "/combat on"),
    (
        "trash_talk",
        "play",
        "*I step in front of Kim and point the hot dog at him like a weapon.* "
        "\"You brought backup singers to a street corner. That's not a fight, man. That's a cry for help.\"",
    ),
    (
        "bass_case",
        "play",
        "*I swing the empty bass case at Matthew's knees, not pretty, just heavy. Kim ducks the cape.* "
        "\"Kim, if he starts singing, hit him with the snare crack. I'll take the cape.\"",
    ),
    ("fight_continue", "continue", ""),
    (
        "damage_patel",
        "slash",
        '/damage 15 "Matthew Patel"',
    ),
    (
        "kim_joins",
        "play",
        "*I grab a demon hipster girl's mic and yeet it into a mailbox. Matthew lunges. "
        "I shoulder-check him into a newspaper box.* "
        "\"You want a League fight, you get a resident who's been awake for thirty hours. Bad deal.\"",
    ),
    ("regen_fight", "regen", ""),
    ("draft_back", "draft0", ""),
    (
        "flee_club",
        "play",
        "*I grab Kim's wrist, not gentle, and we bolt toward Lee's Palace while Matthew tries to recapture his cape from a bike rack.* "
        "\"Run now, insult him later. I am not dying to a pirate-magician on a Tuesday.\"",
    ),
    ("combat_off", "slash", "/combat off"),
    (
        "lees",
        "play",
        "*We crash the side door at Lee's Palace. The bouncer knows Kim and hates me, which is fair. "
        "I show him the mustard on my scrubs like it's a stamp.* "
        "\"We're on the list. The list is 'please don't call the cops.'\"",
    ),
    (
        "location_lees",
        "slash",
        "/location Lee's Palace",
    ),
    (
        "backstage",
        "play",
        "*Backstage smells like beer and cables. I sit on an amp and let my hands shake now that they can.* "
        "\"You okay? And before you say you're fine, your knuckle is doing a horror movie.\"",
    ),
    (
        "heal_kim",
        "slash",
        '/heal 8 "Kim Pine"',
    ),
    (
        "flirt_bruise",
        "play",
        "*I tear a paper towel, press it to her knuckle, and kiss the corner of her mouth where the hot dog missed.* "
        "\"Don't make that face. I'm allowed one sincere thing. Then we go back to being mean.\"",
    ),
    ("listen_backstage", "continue", ""),
    (
        "scott_text",
        "play",
        "*My phone lights up. Scott Pilgrim, all caps, asking if the demons were 'a bit' or 'a problem.' "
        "I show Kim and type with my thumb.* "
        "\"I'm telling him it was a bit and also a problem and also none of his business.\"",
    ),
    (
        "stage_dare",
        "play",
        "*The house lights are down. I climb onto the empty stage, steal a mic that isn't ours, and point it at her.* "
        "\"One song. The mean one. If you miss the count-in I'll propose in front of these eight drunks.\"",
    ),
    (
        "song",
        "play",
        "*I play the bass badly and on purpose, grinning when she glares. Three people clap. One boos, which is correct.* "
        "\"See? Art. Wallace can never know we were good for forty seconds.\"",
    ),
    (
        "after",
        "play",
        "*We sit on the stage lip with our boots knocking. I pass her the last of the stolen pint.* "
        "\"Come home. Not to perform. Just so I know the cape guy didn't follow the streetcar.\"",
    ),
    (
        "close_night",
        "play",
        "*I offer my parka. She will refuse it and then take it. I already know the bit.* "
        "\"If you want the bed to yourself, say so. I'll take the couch and tell Wallace the medical emergency cleared.\"",
    ),
    ("linger_stage", "continue", ""),
    (
        "walk_home",
        "play",
        "*I grab Kim's wrist again — gentler this time — and we bolt toward Scott and Wallace's Apartment "
        "before the bouncer decides mustard counts as a weapon.* "
        "\"Home. Couch optional. Cape guys optional. You mandatory.\"",
    ),
    (
        "location_apartment",
        "slash",
        "/location Scott and Wallace's Apartment",
    ),
    (
        "heal_kim_home",
        "slash",
        '/heal 8 "Kim Pine"',
    ),
    (
        "wallace_judge",
        "play",
        "*Wallace is on the couch with cereal and a look that says he has already texted Scott. "
        "Kim still has my parka. I still have mustard.* "
        "\"We fought a pirate-magician. Medically necessary. Do not make it a brunch topic.\"",
    ),
    ("wallace_listen", "continue", ""),
    (
        "pass_morning",
        "slash",
        "/pass morning",
    ),
    (
        "morning_coffee",
        "play",
        "*Morning light is rude. Kim is in the kitchen stealing toast. I steal half of it back.* "
        "\"Coffee run. If Matthew is outside I'm claiming workplace violence.\"",
    ),
    (
        "to_second_cup",
        "play",
        "*I take Kim's hand — not her wrist this time — and we head for Second Cup before Wallace can narrate the toast theft.* "
        "\"Two coffees. One of them is an apology. Guess which.\"",
    ),
    (
        "location_second_cup",
        "slash",
        "/location Second Cup",
    ),
    (
        "cafe_banter",
        "play",
        "*The barista knows Kim and pretends not to know me. Fair. I order wrong on purpose again.* "
        "\"If this place has a League of Evil Exes chapter I'm switching to tea.\"",
    ),
    ("cafe_continue", "continue", ""),
    (
        "comical_punch",
        "play",
        "*Some guy in line calls her drummer-girl like it's an insult. I punch his shoulder — not a fight, "
        "just a Toronto correction — and turn back to the counter.* "
        "\"He'll live. The latte won't.\"",
    ),
    (
        "regen_cafe",
        "regen",
    ),
    ("draft_cafe_0", "draft0", ""),
    (
        "text_scott_again",
        "play",
        "*Scott texts a string of emojis that somehow mean 'are you dating my friend.' I show Kim and type carefully.* "
        "\"I'm telling him we are complicated and also that his demons are not my problem.\"",
    ),
    (
        "back_to_lees",
        "play",
        "*Second Cup gets boring. I grab Kim's sleeve and we walk toward Lee's Palace for the soundcheck that isn't ours.* "
        "\"If Stephen is there, I will hide behind you. Professionally.\"",
    ),
    (
        "location_lees_again",
        "slash",
        "/location Lee's Palace",
    ),
    (
        "heal_check",
        "slash",
        '/heal 5 "Kim Pine"',
    ),
    (
        "soundcheck",
        "play",
        "*Empty venue, house lights brutal. I sit on the stage lip and tap a beat on the wood with two fingers.* "
        "\"One more mean song later. For now: sit. Drink the apology coffee. Let the cape be someone else's subplot.\"",
    ),
    ("soundcheck_continue", "continue", ""),
    (
        "spawn_stills",
        "slash",
        '/spawn "Stephen Stills"',
    ),
    (
        "stills_awkward",
        "play",
        "*Stephen Stills appears with a guitar case and the expression of a man who walked into the wrong episode. "
        "Kim goes carefully blank. I wave like a hostage.* "
        "\"We were just leaving the fight subplot. You can keep the soundcheck.\"",
    ),
    (
        "exit_with_kim",
        "play",
        "*I take Kim's hand and we leave Lee's toward the streetcar stop before Stephen can schedule a band meeting.* "
        "\"Streetcar. Apartment. No more capes. If Wallace is still awake we pretend we were at work.\"",
    ),
    (
        "location_home_final",
        "slash",
        "/location Scott and Wallace's Apartment",
    ),
    (
        "final_cast_check",
        "slash",
        '/heal 1 "Kim Pine"',
    ),
    (
        "end_couch",
        "play",
        "*Back on the couch. Parka on the floor. Mustard ghost on my scrubs. Kim's knuckle looks almost human.* "
        "\"Stay. Not a bit. Just stay until the city forgets we made noise.\"",
    ),
    ("end_continue", "continue", ""),
]

TALK: List[Tuple[str, str, str]] = [
    (
        "talk_stage",
        "play",
        "*I climb onto Lee's Palace stage with two stolen pints and a split grin.* "
        "\"You look like you won a fight and lost a hot dog. Which is the correct order.\"",
    ),
    (
        "talk_kiss",
        "play",
        "*I kiss her in front of nobody important, then pull back before it becomes a speech.* "
        "\"That's the sincere one. You can ruin it now.\"",
    ),
    ("talk_listen", "continue", ""),
    (
        "talk_heckler",
        "play",
        "*A drunk in a leafs jersey tells her to smile. I turn the mic toward him.* "
        "\"Buddy, she smiles when people leave. You're so close.\"",
    ),
    (
        "talk_fight",
        "play",
        "*The jersey guy climbs the stage. I don't do a special move. I shove him with the mic stand, ugly and short, and put myself between him and Kim.* "
        "\"Off the stage. She already fought a magician tonight. You're a downgrade.\"",
    ),
    ("talk_continue_brawl", "continue", ""),
    (
        "talk_bounce",
        "play",
        "*Security finally notices. I raise both hands, pint still in one, which ruins the innocence.* "
        "\"We're good. He's good. Everyone is having a Toronto evening.\"",
    ),
    ("talk_regen", "regen", ""),
    (
        "talk_alley",
        "play",
        "*We slip out the alley door. Rain, dumpsters, her stolen pint.* "
        "\"If you want to go home and not talk, I can do silence. I'm famous for it at the hospital.\"",
    ),
    (
        "talk_hands",
        "play",
        "*I take her taped hand and check the knuckle under the alley light like I'm still on shift, then I stop being a doctor and just hold it.* "
        "\"Still attached. Unfortunate for Stephen. Great for me.\"",
    ),
    (
        "talk_scott",
        "play",
        "\"Scott's going to make this a subplot. I'm not giving him the subplot. You can tell him we fought a raccoon.\"",
    ),
    (
        "talk_dare",
        "play",
        "*I lean on the wet brick and look at her mouth, then at the street, then back, cowardly and obvious.* "
        "\"Come over. Wallace will be awful. I'll be worse. You'll be the only one with taste.\"",
    ),
    (
        "talk_close",
        "play",
        "\"Text me if the cape comes back. Or if you just want the bed. I'll bring coffee and a worse joke.\"",
    ),
]


def post_turn(
    client: ApiClient,
    rec: TurnRecord,
    data: dict,
    findings: List[Finding],
    *,
    wait: bool,
) -> None:
    diag = data.get("diagnostics") if isinstance(data.get("diagnostics"), dict) else {}
    rec.diagnostics = diag
    rec.narration = narration_from_turn(data)
    rec.turn_no = data.get("turn")
    rec.draft_count = int(data.get("draft_count") or len(data.get("drafts") or []) or 0)
    try:
        rec.active_draft = int(data.get("active_draft_index") or 0)
    except (TypeError, ValueError):
        rec.active_draft = 0
    routes, fallback = format_routes(diag)
    rec.routes = routes
    rec.fallback = fallback
    rec.scene = str(data.get("scene_display") or data.get("scene") or "")
    if wait and rec.ok and rec.kind in ("play", "continue", "regen"):
        live = wait_analyst(client, findings)
        rec.live = {
            "scene": live.get("scene"),
            "scene_display": live.get("scene_display"),
            "pending_analyst": live.get("pending_analyst"),
            "analyst": live.get("analyst"),
            "active_draft_index": live.get("active_draft_index"),
            "turn_count": live.get("turn_count"),
        }
        if live.get("scene_display") or live.get("scene"):
            rec.scene = str(live.get("scene_display") or live.get("scene") or rec.scene)
        rec.analyst_line = analyst_line(live)
        # Routes sometimes land only after the worker; prefer turn payload.
        if not rec.routes:
            td = live.get("turn_diagnostics") if isinstance(live.get("turn_diagnostics"), dict) else {}
            rec.routes, extra_fb = format_routes(td)
            if extra_fb and not rec.fallback:
                rec.fallback = extra_fb
    if rec.ok and rec.kind in ("play", "continue", "regen") and not rec.narration.strip():
        findings.append(Finding("fail", f"empty_narration:{rec.label}", "narration text empty"))
    if rec.elapsed_s > 90 and rec.kind in ("play", "continue", "regen"):
        findings.append(Finding("warn", f"slow:{rec.label}", f"{rec.elapsed_s:.0f}s"))
    parse = diag.get("narration_parse") if isinstance(diag.get("narration_parse"), dict) else {}
    structured = diag.get("narration_structured") if isinstance(diag.get("narration_structured"), dict) else {}
    parse_mode = str(parse.get("mode") or structured.get("mode") or "")
    if parse_mode == "repair_fallback" or parse.get("error") or structured.get("validate_warning"):
        findings.append(Finding("warn", f"parse:{rec.label}", parse_mode or "narration JSON repaired"))
    if rec.fallback:
        findings.append(Finding("info", f"fallback:{rec.label}", rec.fallback[:240]))


def run_action(
    client: ApiClient,
    suite: str,
    label: str,
    kind: str,
    text: str,
    turns: List[TurnRecord],
    findings: List[Finding],
    *,
    retried: bool = False,
) -> bool:
    """Returns False when the suite should abort."""
    if kind == "scene_guard":
        code, live = client.request("GET", "/api/session/live")
        scene = ""
        if code == 200 and isinstance(live, dict):
            scene = str(live.get("scene_display") or live.get("scene") or "")
        drifted = "apartment" not in scene.lower()
        findings.append(
            Finding(
                "warn" if drifted else "info",
                "scene_guard",
                f"scene={scene!r} expected apartment-ish",
            )
        )
        if not drifted:
            return True
        return run_action(
            client,
            suite,
            "slash_location",
            "slash",
            f"/location {text}",
            turns,
            findings,
        )

    rec = TurnRecord(suite=suite, label=label, kind=kind, user_input=text, ok=False, elapsed_s=0)
    t0 = time.time()
    if kind == "continue":
        code, data = client.request("POST", "/api/turn", {"user_input": "", "continuation": True, "stream": False})
        rec.user_input = "(Continue)"
    elif kind == "regen":
        code, data = client.request("POST", "/api/turn/regenerate", {"stream": False})
        rec.user_input = "(Regenerate last turn)"
    elif kind == "draft0":
        code, latest = client.request("GET", "/api/turn/latest")
        drafts = (latest or {}).get("drafts") if isinstance(latest, dict) else None
        count = len(drafts) if isinstance(drafts, list) else 0
        turn_no = (latest or {}).get("turn") if isinstance(latest, dict) else None
        if count < 2:
            findings.append(Finding("warn", "draft_select", f"only {count} draft(s); skip select"))
            rec.ok = True
            rec.elapsed_s = time.time() - t0
            rec.error = "skipped — fewer than 2 drafts"
            turns.append(rec)
            return True
        code, data = client.request(
            "POST",
            "/api/turn/draft/select",
            {"draft_index": 0, "turn": turn_no},
        )
        rec.user_input = "(Select draft 0)"
    else:
        code, data = client.request("POST", "/api/turn", {"user_input": text, "stream": False})
    elapsed = time.time() - t0
    if not isinstance(data, dict):
        data = {"detail": data}
    err = ""
    ok = code == 200 and not data.get("error")
    if not ok:
        err = str(data.get("error") or data.get("detail") or f"HTTP {code}")
        if provider_error(err) and not retried:
            findings.append(Finding("warn", f"retry:{label}", err[:200]))
            time.sleep(20)
            return run_action(
                client, suite, label + "_retry", kind, text, turns, findings, retried=True
            )
    rec.ok = ok
    rec.elapsed_s = elapsed
    rec.error = err
    if kind in ("regen", "draft0") and ok:
        rec.narration = narration_from_turn(data)
        rec.scene = str(data.get("scene_display") or data.get("scene") or "")
        rec.draft_count = int(data.get("draft_count") or 0)
        try:
            rec.active_draft = int(data.get("active_draft_index") or 0)
        except (TypeError, ValueError):
            rec.active_draft = 0
        findings.append(
            Finding(
                "info",
                label,
                f"drafts={rec.draft_count} active={rec.active_draft} scene={rec.scene!r}",
            )
        )
    turns.append(rec)
    if not ok:
        findings.append(Finding("fail", f"turn:{label}", err[:300]))
        return False
    post_turn(client, rec, data, findings, wait=kind != "slash")
    if kind == "slash":
        return True
    return True


def run_script(
    client: ApiClient,
    suite: str,
    script: List[Tuple[str, str, str]],
    turns: List[TurnRecord],
    findings: List[Finding],
    *,
    max_story_turns: int,
) -> bool:
    story_seen = 0
    for label, kind, text in script:
        if kind in ("play", "continue") and story_seen >= max_story_turns:
            findings.append(Finding("info", "max_turns", f"stopped at {max_story_turns} story turns"))
            break
        print(f"[qa] {suite} {label} ({kind})", flush=True)
        ok_continue = run_action(client, suite, label, kind, text, turns, findings)
        if kind in ("play", "continue"):
            story_seen += 1
        if not ok_continue:
            return False
        time.sleep(0.4 if kind == "slash" else 1.0)
    return True


def init_world(client: ApiClient, findings: List[Finding]) -> Optional[str]:
    body = {
        "world": "scott_pilgrim",
        "mode": "api",
        "characters": ["jack_doyle", "kim_pine"],
        "user_character": "jack_doyle",
        "persona_id": "jack_doyle",
        "scene": APARTMENT,
        "start_chapter_name": "QA Scott Story",
        "session_label": f"Scott story QA {datetime.now().strftime('%H:%M')}",
        "play_profile": "simulation",
        "starting_scenario": (
            "After midnight in Scott and Wallace's apartment. The bass is still plugged in. "
            "Kim Pine is asleep in Jack Doyle's t-shirt after a bad show, and Toronto is not done with them."
        ),
        "systems": {
            "lore": True,
            "techniques": True,
            "inventory": True,
            "analyst": True,
            "referee": True,
            "referenced_entities": True,
            "encounters": True,
        },
        "use_inventory": True,
    }
    code, init = client.request("POST", "/api/init", body)
    ok = code == 200 and isinstance(init, dict) and not init.get("error")
    sid = str((init or {}).get("session_id") or "") if isinstance(init, dict) else ""
    findings.append(
        Finding(
            "info" if ok else "fail",
            "world_init",
            f"HTTP {code} session={sid} detail={str((init or {}).get('error') or (init or {}).get('detail') or '')[:180]}",
        )
    )
    if not ok:
        return None
    client.request("POST", "/api/session/play_prefs", {"scene": APARTMENT, "narration_verbosity": "normal"})
    return sid or None


def init_talk(client: ApiClient, findings: List[Finding]) -> Optional[str]:
    body = {
        "world": "scott_pilgrim",
        "mode": "api",
        "characters": [],
        "user_character": "jack_doyle",
        "user_character_label": "Jack Doyle",
        "persona_id": "jack_doyle",
        "chat_mode": "character_dm",
        "target_character_id": "kim_pine",
        "target_world_id": "scott_pilgrim",
        "scene": "Lee's Palace",
        "start_chapter_name": "QA Kim Talk",
        "session_label": f"Kim Talk QA {datetime.now().strftime('%H:%M')}",
        "play_profile": "simulation",
        "starting_scenario": (
            "Lee's Palace after last call. Kim Pine is on the edge of the stage with a split knuckle "
            "and a stolen pint. Jack Doyle climbs up beside her. The room still smells like beer and smoke."
        ),
        "systems": {
            "lore": True,
            "techniques": False,
            "inventory": False,
            "analyst": True,
            "referee": False,
            "referenced_entities": True,
            "referenced_entities_semantic": False,
            "encounters": False,
        },
        "use_inventory": False,
    }
    code, init = client.request("POST", "/api/init", body)
    ok = code == 200 and isinstance(init, dict) and not init.get("error")
    sid = str((init or {}).get("session_id") or "") if isinstance(init, dict) else ""
    findings.append(
        Finding(
            "info" if ok else "fail",
            "talk_init",
            f"HTTP {code} session={sid}",
        )
    )
    return sid if ok else None


def taste_notes(turns: List[TurnRecord]) -> List[str]:
    notes: List[str] = []
    narrs = [(t.label, t.narration) for t in turns if t.narration]
    blob = "\n".join(n for _, n in narrs).lower()
    if "couch" in blob or "sofa" in blob:
        if "bed" in blob or "blanket" in blob or "mattress" in blob:
            notes.append("Narration mentions both bed/blankets and couch/sofa — check whether the scene moved without a player move.")
    continues = [t for t in turns if t.kind == "continue" and t.narration]
    for turn in continues:
        low = turn.narration.lower()
        if re.search(r"\bjack\b.{0,40}\b(says|said|whispers|asks)\b", low) or 'jack:' in low:
            notes.append(f"Continue ({turn.label}) may have given Jack a spoken line.")
        kim_quotes = len(re.findall(r"kim[^:\n]{0,20}:\s*\"", turn.narration, flags=re.I))
        if kim_quotes >= 3:
            notes.append(f"Continue ({turn.label}) has {kim_quotes} Kim quote blocks — possible monologue pile-up.")
    # Repeated Kim line across turns
    quotes = re.findall(r"Kim[^:\n]{0,24}:\s*\"([^\"]{12,})", "\n".join(n for _, n in narrs))
    seen: Dict[str, int] = {}
    for quote in quotes:
        key = re.sub(r"\s+", " ", quote).strip().lower()[:80]
        seen[key] = seen.get(key, 0) + 1
    for key, count in seen.items():
        if count >= 2:
            notes.append(f"Repeated Kim line x{count}: {key}")
    if not notes:
        notes.append("No obvious bed/couch split, Continue-PC speech, or repeated Kim quote caught by the heuristic.")
    return notes


def render_report(
    *,
    started: str,
    base: str,
    mode: str,
    session_ids: Dict[str, Optional[str]],
    turns: List[TurnRecord],
    findings: List[Finding],
    aborted: bool,
) -> Tuple[Path, Path]:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    txt_path = REPORT_DIR / f"scott_story_qa_{stamp}.txt"
    json_path = REPORT_DIR / f"scott_story_qa_{stamp}.json"
    routes = sorted({t.routes for t in turns if t.routes})
    fails = [f for f in findings if f.severity == "fail"]
    warns = [f for f in findings if f.severity == "warn"]
    lines: List[str] = []
    lines.append("SCOTT PILGRIM LIVE STORY QA")
    lines.append(f"started: {started}")
    lines.append(f"finished: {datetime.now(timezone.utc).isoformat()}")
    lines.append(f"base: {base}")
    lines.append(f"mode: {mode}")
    lines.append(f"sessions: {session_ids}")
    lines.append(f"aborted: {aborted}")
    lines.append(f"turns: {sum(1 for t in turns if t.ok)}/{len(turns)} ok")
    lines.append(f"findings: {len(fails)} fail / {len(warns)} warn / {sum(1 for f in findings if f.severity == 'info')} info")
    lines.append("routes seen:")
    for route in routes or ["(none captured)"]:
        lines.append(f"  {route}")
    lines.append("")

    for suite in ("world", "talk"):
        suite_turns = [t for t in turns if t.suite == suite]
        if not suite_turns:
            continue
        lines.append("=" * 72)
        lines.append(f"TRANSCRIPT — {suite.upper()}")
        lines.append("=" * 72)
        for turn in suite_turns:
            lines.append("")
            lines.append(f"--- {turn.label} ({turn.kind}) turn={turn.turn_no} {turn.elapsed_s:.1f}s ok={turn.ok} ---")
            lines.append(f"player: {turn.user_input}")
            if turn.scene:
                lines.append(f"scene: {turn.scene}")
            if turn.routes:
                lines.append(f"routes: {turn.routes}")
            if turn.fallback:
                lines.append(f"fallback: {turn.fallback}")
            if turn.analyst_line:
                lines.append(f"analyst: {turn.analyst_line}")
            if turn.draft_count:
                lines.append(f"drafts: {turn.active_draft + 1}/{turn.draft_count}")
            if turn.error:
                lines.append(f"error: {turn.error}")
            lines.append("narration:")
            lines.append(turn.narration.strip() or "(empty)")
        lines.append("")

    lines.append("=" * 72)
    lines.append("MECHANICAL FINDINGS")
    lines.append("=" * 72)
    if not findings:
        lines.append("(none)")
    for finding in findings:
        if finding.severity == "info" and finding.name.startswith("fallback:"):
            continue
        lines.append(f"[{finding.severity}] {finding.name}: {finding.detail}")
    lines.append("")
    lines.append("=" * 72)
    lines.append("TASTE NOTES (heuristic, not a verdict)")
    lines.append("=" * 72)
    for note in taste_notes(turns):
        lines.append(f"- {note}")
    lines.append("")
    lines.append("=" * 72)
    lines.append("SUMMARY")
    lines.append("=" * 72)
    lines.append(f"fail={len(fails)} warn={len(warns)} info={sum(1 for f in findings if f.severity == 'info')}")
    lines.append(f"story_turns_ok={sum(1 for t in turns if t.ok and t.kind in ('play', 'continue'))}")
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    payload = {
        "started": started,
        "finished": datetime.now(timezone.utc).isoformat(),
        "base": base,
        "mode": mode,
        "session_ids": session_ids,
        "aborted": aborted,
        "findings": [asdict(f) for f in findings],
        "turns": [asdict(t) for t in turns],
    }
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return txt_path, json_path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--mode", choices=("world", "talk", "both"), default="both")
    ap.add_argument("--max-turns", type=int, default=26, help="Cap story actions (play + continue) per suite")
    args = ap.parse_args()

    client = ApiClient(args.base)
    findings: List[Finding] = []
    turns: List[TurnRecord] = []
    started = datetime.now(timezone.utc).isoformat()
    session_ids: Dict[str, Optional[str]] = {}
    aborted = False

    code, ping = client.request("GET", "/api/ping")
    if code != 200:
        findings.append(Finding("fail", "ping", f"HTTP {code} {ping}"))
        txt, _js = render_report(
            started=started, base=args.base, mode=args.mode, session_ids=session_ids,
            turns=turns, findings=findings, aborted=True,
        )
        print(f"report: {txt}")
        return 1

    code, health = client.request("GET", "/api/health")
    ready = code == 200 and bool((health or {}).get("has_any_backend"))
    findings.append(
        Finding(
            "info" if ready else "fail",
            "health",
            str((health or {}).get("message") or health)[:200],
        )
    )
    if not ready:
        txt, _js = render_report(
            started=started, base=args.base, mode=args.mode, session_ids=session_ids,
            turns=turns, findings=findings, aborted=True,
        )
        print(f"report: {txt}")
        return 1

    client.request("POST", "/api/park", {})

    if args.mode in ("world", "both"):
        sid = init_world(client, findings)
        session_ids["world"] = sid
        if not sid:
            aborted = True
        else:
            if not run_script(client, "world", STORY, turns, findings, max_story_turns=args.max_turns):
                aborted = True

    if args.mode in ("talk", "both") and not aborted:
        client.request("POST", "/api/park", {})
        sid = init_talk(client, findings)
        session_ids["talk"] = sid
        if not sid:
            aborted = True
        else:
            talk_cap = args.max_turns
            if not run_script(client, "talk", TALK, turns, findings, max_story_turns=talk_cap):
                aborted = True

    txt, js = render_report(
        started=started,
        base=args.base,
        mode=args.mode,
        session_ids=session_ids,
        turns=turns,
        findings=findings,
        aborted=aborted,
    )
    fails = sum(1 for f in findings if f.severity == "fail")
    print(f"report: {txt}")
    print(f"json: {js}")
    print(f"fails={fails} aborted={aborted} turns={len(turns)}")
    return 1 if fails or aborted else 0


if __name__ == "__main__":
    sys.exit(main())
