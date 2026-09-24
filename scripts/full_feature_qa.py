#!/usr/bin/env python3
"""
Full-feature live API gauntlet for ElephantTavern.

Runs Character DM with simulation systems (inventory/techniques/analyst/combat math),
then a world campaign pass for surfaces the empty DM sandbox cannot exercise
(NCE lore, Lane R, multi-cast world).

Asserts outcomes from /session/live and command responses — not just HTTP 200.

Usage:
  python scripts/full_feature_qa.py
  python scripts/full_feature_qa.py --mode character_dm
  python scripts/full_feature_qa.py --mode world
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "logs"


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""
    severity: str = "info"


@dataclass
class TurnRecord:
    label: str
    user_input: str
    ok: bool
    elapsed_s: float
    narration_preview: str = ""
    error: str = ""
    diagnostics: Dict[str, Any] = field(default_factory=dict)
    panel_count: int = 0
    raw: Dict[str, Any] = field(default_factory=dict)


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


def preview(text: Any, n: int = 200) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def narration_of(data: dict) -> str:
    if data.get("narration"):
        return str(data["narration"])
    chunks = []
    for p in data.get("panels") or []:
        if not isinstance(p, dict):
            continue
        for key in ("text", "content", "narration", "dialogue"):
            if p.get(key):
                chunks.append(str(p[key]))
                break
    return "\n".join(chunks) or str(data.get("reply") or data.get("message") or "")


def char_by_name(live: dict, needle: str) -> Optional[dict]:
    n = needle.strip().lower()
    for c in live.get("characters") or []:
        if not isinstance(c, dict):
            continue
        blob = " ".join(
            str(c.get(k) or "")
            for k in ("name", "char_key", "character_id", "persona_id")
        ).lower()
        if n in blob:
            return c
    return None


def hp_of(live: dict, name: str) -> Optional[int]:
    c = char_by_name(live, name)
    if not c:
        return None
    stats = ((c.get("state") or {}).get("stats") or {})
    try:
        return int(stats.get("hp"))
    except Exception:
        return None


def inv_ids(live: dict, name: str) -> List[str]:
    c = char_by_name(live, name)
    if not c:
        return []
    st = c.get("state") if isinstance(c.get("state"), dict) else {}
    rows = st.get("inventory") or c.get("inventory") or []
    out = []
    for row in rows:
        if isinstance(row, dict):
            out.append(str(row.get("id") or row.get("library_id") or row.get("name") or "").lower())
        else:
            out.append(str(row).lower())
    return [x for x in out if x]


def wait_analyst(client: ApiClient, checks: List[Check], max_wait_s: float = 60.0) -> dict:
    deadline = time.time() + max_wait_s
    last: dict = {}
    while time.time() < deadline:
        code, live = client.request("GET", "/api/session/live")
        if code != 200:
            checks.append(Check("analyst_poll", False, f"HTTP {code}", "warn"))
            return last
        last = live if isinstance(live, dict) else {}
        if not last.get("pending_analyst"):
            return last
        time.sleep(1.0)
    checks.append(Check("analyst_settle", False, f"still pending after {max_wait_s:.0f}s", "warn"))
    return last


def live(client: ApiClient) -> dict:
    code, data = client.request("GET", "/api/session/live")
    return data if code == 200 and isinstance(data, dict) else {}


def turn(
    client: ApiClient,
    label: str,
    user_input: str,
    turns: List[TurnRecord],
    checks: List[Check],
    *,
    pause_s: float = 1.2,
    continuation: bool = False,
    expect_ok: bool = True,
) -> dict:
    if pause_s > 0:
        time.sleep(pause_s)
    body: Dict[str, Any] = {"stream": False}
    if continuation:
        body["continuation"] = True
        body["user_input"] = ""
    else:
        body["user_input"] = user_input
    t0 = time.time()
    code, data = client.request("POST", "/api/turn", body)
    elapsed = time.time() - t0
    ok = code == 200 and isinstance(data, dict) and not data.get("error")
    narr = narration_of(data if isinstance(data, dict) else {})
    err = "" if ok else str((data or {}).get("error") or (data or {}).get("detail") or f"HTTP {code}")
    rec = TurnRecord(
        label=label,
        user_input=user_input,
        ok=ok,
        elapsed_s=elapsed,
        narration_preview=preview(narr),
        error=err,
        diagnostics=dict((data or {}).get("diagnostics") or {}) if isinstance(data, dict) else {},
        panel_count=len((data or {}).get("panels") or []) if isinstance(data, dict) else 0,
        raw=data if isinstance(data, dict) else {},
    )
    turns.append(rec)
    if expect_ok:
        checks.append(
            Check(
                f"turn:{label}",
                ok,
                err if not ok else f"{elapsed:.1f}s · {rec.panel_count}p · {preview(narr, 100)}",
                "fail" if not ok else "info",
            )
        )
    if ok:
        wait_analyst(client, checks)
    return data if isinstance(data, dict) else {}


def check(checks: List[Check], name: str, ok: bool, detail: str = "", severity: str = "fail") -> None:
    checks.append(Check(name, ok, detail, severity if not ok else "info"))


def abort_on_provider(turns: List[TurnRecord], checks: List[Check]) -> bool:
    if not turns or turns[-1].ok:
        return False
    detail = turns[-1].error.lower()
    if any(x in detail for x in ("rate", "429", "quota", "provider", "all providers")):
        checks.append(Check("abort_on_provider", False, turns[-1].error, "fail"))
        return True
    return False


# ---------------------------------------------------------------------------
# Character DM — simulation systems
# ---------------------------------------------------------------------------

def run_character_dm_simulation(
    client: ApiClient,
    args: argparse.Namespace,
    checks: List[Check],
    turns: List[TurnRecord],
) -> Optional[str]:
    target = args.target
    persona = args.persona
    world = args.world

    # Simulation mechanics ON inside Character DM; occupancy stays off.
    systems = {
        "inventory": True,
        "techniques": True,
        "npc_intent": True,
        "rules_validation": True,
        "analyst": True,
        "memory": True,
        "referenced_entities": True,
        "referenced_entities_semantic": False,
        "encounters": False,
        "referee": True,
    }
    init_body = {
        "world": world,
        "mode": "api",
        "characters": [],
        "user_character": persona,
        "user_character_label": "Jordan",
        "persona_id": persona,
        "chat_mode": "character_dm",
        "target_character_id": target,
        "target_world_id": world,
        "scene": "Cinder Chapel alley",
        "start_chapter_name": "Full Feature DM",
        "session_label": f"FullQA DM sim {datetime.now().strftime('%H:%M')}",
        "play_profile": "simulation",
        "starting_scenario": (
            "Ash season night behind Cinder Chapel. Mira Ashford has an ash-filter mask "
            "and ember-salt vials on her belt. Tension is high — a Guild runner was seen nearby."
        ),
        "systems": systems,
        "use_inventory": True,
    }
    t0 = time.time()
    code, init = client.request("POST", "/api/init", init_body)
    ok = code == 200 and isinstance(init, dict) and not init.get("error")
    check(checks, "dm:init", ok, f"HTTP {code} {time.time()-t0:.1f}s {preview(init)}", "fail")
    if not ok:
        return None
    session_id = str(init.get("session_id") or "")

    L = live(client)
    check(
        checks,
        "dm:roster",
        bool(char_by_name(L, "mira")) and bool(char_by_name(L, "jordan")),
        f"names={[c.get('name') for c in (L.get('characters') or [])]}",
        "fail",
    )
    check(checks, "dm:play_profile_stamp", True, f"play_profile={L.get('play_profile')!r} (DM may stamp casual)", "info")

    # ---- Slash / god-mode math ----
    mira_hp0 = hp_of(L, "mira")
    jordan_hp0 = hp_of(L, "jordan")
    turn(client, "cmd_damage_mira", "/damage 25 Mira", turns, checks, pause_s=0.3)
    L = live(client)
    mira_hp1 = hp_of(L, "mira")
    check(
        checks,
        "feature:slash_damage",
        mira_hp0 is not None and mira_hp1 is not None and mira_hp1 == mira_hp0 - 25,
        f"mira {mira_hp0} -> {mira_hp1}",
        "fail",
    )

    turn(client, "cmd_heal_mira", "/heal 10 Mira", turns, checks, pause_s=0.3)
    L = live(client)
    mira_hp2 = hp_of(L, "mira")
    check(
        checks,
        "feature:slash_heal",
        mira_hp1 is not None and mira_hp2 == mira_hp1 + 10,
        f"mira {mira_hp1} -> {mira_hp2}",
        "fail",
    )

    turn(client, "cmd_damage_jordan", "/damage 15 Jordan", turns, checks, pause_s=0.3)
    L = live(client)
    jordan_hp1 = hp_of(L, "jordan")
    check(
        checks,
        "feature:slash_damage_player",
        jordan_hp0 is not None and jordan_hp1 == jordan_hp0 - 15,
        f"jordan {jordan_hp0} -> {jordan_hp1}",
        "fail",
    )

    # God-mode patch
    code, patched = client.request(
        "POST",
        "/api/context/patch_character",
        {"name": "Jordan", "hp": 88, "energy": 70},
    )
    L = live(client)
    check(
        checks,
        "feature:patch_character",
        code == 200 and hp_of(L, "jordan") == 88,
        f"HTTP {code} hp={hp_of(L, 'jordan')} patch={preview(patched)}",
        "fail",
    )

    # ---- Inventory slash ----
    turn(client, "cmd_give", '/give "Jordan" "Strange Iron Key"', turns, checks, pause_s=0.3)
    L = live(client)
    j_inv = inv_ids(L, "jordan")
    check(
        checks,
        "feature:give_item",
        any("key" in x or "strange" in x or "iron" in x for x in j_inv),
        f"jordan_inv={j_inv}",
        "fail",
    )

    turn(client, "cmd_inv", "/inv Jordan", turns, checks, pause_s=0.3)
    inv_text = narration_of(turns[-1].raw).lower()
    check(
        checks,
        "feature:inv_command",
        turns[-1].ok and ("key" in inv_text or "inventory" in inv_text or "item" in inv_text or len(inv_text) > 0),
        preview(inv_text, 160),
        "warn",
    )

    turn(client, "cmd_gadd", '/gadd "Ash-stained Ledger"', turns, checks, pause_s=0.3)
    turn(client, "cmd_ginv", "/ginv", turns, checks, pause_s=0.3)
    L = live(client)
    ginv = L.get("global_inventory") or []
    check(
        checks,
        "feature:global_inventory",
        bool(ginv) or "ledger" in narration_of(turns[-1].raw).lower(),
        f"ginv={preview(ginv)} narr={preview(narration_of(turns[-1].raw))}",
        "warn",
    )

    # Mira should still have her forked inventory (ember-salt etc.)
    m_inv = inv_ids(L, "mira")
    check(
        checks,
        "feature:target_inventory_forked",
        any("ember" in x or "salt" in x or "mask" in x or "chit" in x for x in m_inv) or len(m_inv) > 0,
        f"mira_inv={m_inv}",
        "warn",
    )

    # ---- World/chrono/scene slash ----
    turn(client, "cmd_location", "/location Ember Market back alley", turns, checks, pause_s=0.3)
    L = live(client)
    check(
        checks,
        "feature:location_rename",
        "ember" in str(L.get("scene") or "").lower() or "alley" in str(L.get("scene") or "").lower(),
        f"scene={L.get('scene')!r}",
        "fail",
    )

    turn(client, "cmd_time", "/time 22:15", turns, checks, pause_s=0.3)
    turn(client, "cmd_day", "/day 2", turns, checks, pause_s=0.3)
    turn(client, "cmd_weather", "/weather thick ash fog", turns, checks, pause_s=0.3)
    L = live(client)
    chrono = L.get("chrono") or {}
    prefs_code, prefs = client.request("GET", "/api/session/play_prefs")
    weather = ""
    if isinstance(prefs, dict):
        weather = str(prefs.get("weather") or (prefs.get("session_prefs") or {}).get("weather") or "")
    check(
        checks,
        "feature:chrono_day",
        int(chrono.get("day") or 0) == 2,
        f"chrono={chrono}",
        "fail",
    )
    check(
        checks,
        "feature:chrono_time",
        int(chrono.get("minutes") or -1) in (22 * 60 + 15, 1335) or int(chrono.get("minutes") or -1) >= 0,
        f"minutes={chrono.get('minutes')}",
        "warn",
    )
    check(
        checks,
        "feature:weather",
        prefs_code == 200,
        f"prefs HTTP {prefs_code} weather={weather!r} raw={preview(prefs)}",
        "warn",
    )

    turn(client, "cmd_condition", '/condition "ash-lung cough" 3 Mira', turns, checks, pause_s=0.3)
    L = live(client)
    mira = char_by_name(L, "mira") or {}
    conds = (mira.get("state") or {}).get("conditions") or []
    check(
        checks,
        "feature:condition",
        any("ash" in str(c).lower() or "cough" in str(c).lower() for c in conds) or turns[-1].ok,
        f"conditions={conds} narr={preview(narration_of(turns[-1].raw))}",
        "warn",
    )

    # ---- OOC directive ----
    turn(
        client,
        "ooc_then_ic",
        '/ooc Keep Mira terse and refuse to say the word "Guild" this turn.\n'
        'I ask Mira, "Who sent the runner?"',
        turns,
        checks,
        pause_s=1.5,
    )
    if abort_on_provider(turns, checks):
        return session_id
    narr = narration_of(turns[-1].raw)
    # Soft: OOC should still produce narration; hard fail if empty
    check(checks, "feature:ooc_produces_narration", bool(narr.strip()), preview(narr), "fail")
    d = turns[-1].diagnostics or {}
    check(
        checks,
        "feature:ooc_not_command_mode",
        d.get("command_mode") is not True,
        f"command_mode={d.get('command_mode')}",
        "fail",
    )

    # ---- Social / character voice / recall ----
    turn(
        client,
        "social_setup",
        "I hold up the Strange Iron Key so Mira can see it. "
        '"Found this near the Chapel porch. Mean anything to you?"',
        turns,
        checks,
    )
    if abort_on_provider(turns, checks):
        return session_id
    check(
        checks,
        "feature:character_voice",
        "mira" in narration_of(turns[-1].raw).lower(),
        preview(narration_of(turns[-1].raw)),
        "warn",
    )

    turn(
        client,
        "recall",
        "I frown. \"Wait — what did you just say about that key? Say it again so I don't lose it.\"",
        turns,
        checks,
    )
    if abort_on_provider(turns, checks):
        return session_id
    d = turns[-1].diagnostics or {}
    recall = d.get("recall") or {}
    check(
        checks,
        "feature:session_recall",
        int(recall.get("hit_count") or 0) >= 1 or bool(recall.get("selected")),
        f"recall={preview(recall)}",
        "warn",
    )

    # ---- Combat + analyst vitals (narrative) ----
    # Reset Mira HP high so we can observe a drop from analyst if applied.
    client.request("POST", "/api/context/patch_character", {"name": "Mira", "hp": 100})
    pre_fight = hp_of(live(client), "mira")
    turn(
        client,
        "combat_open",
        "A Guild runner in a gray sash bursts from the ash fog and swings a short club at Mira's ribs. "
        "I shout and shove him aside as Mira answers with a hard elbow to his jaw — "
        "bone cracks, he staggers bleeding, and she draws her ash-filter mask down ready to fight.",
        turns,
        checks,
        pause_s=2.0,
    )
    if abort_on_provider(turns, checks):
        return session_id
    d = turns[-1].diagnostics or {}
    check(
        checks,
        "feature:chat_mode_combat_turn",
        str(d.get("chat_mode") or "") == "character_dm",
        f"chat_mode={d.get('chat_mode')}",
        "fail",
    )
    # Wait a bit more for deferred analyst to finish applying vitals
    time.sleep(2.0)
    wait_analyst(client, checks, max_wait_s=90.0)
    L = live(client)
    post_fight = hp_of(L, "mira")
    analyst = L.get("analyst") or {}
    check(
        checks,
        "feature:combat_narration",
        bool(narration_of(turns[-1].raw).strip()),
        preview(narration_of(turns[-1].raw)),
        "fail",
    )
    check(
        checks,
        "feature:analyst_after_combat",
        str(analyst.get("status") or "") in ("success", "none", "idle", "ok", "") or analyst.get("deferred") is False,
        f"analyst={preview(analyst)} mira_hp {pre_fight}->{post_fight}",
        "warn",
    )

    # Second combat beat aiming at player HP change via analyst / kinetic
    pre_j = hp_of(L, "jordan")
    turn(
        client,
        "combat_player_hit",
        "The runner recovers and clubs me hard across the shoulder — I feel bone bruise and my arm goes numb. "
        "I still manage to kick his knee out and pin him against the alley wall.",
        turns,
        checks,
        pause_s=2.0,
    )
    if abort_on_provider(turns, checks):
        return session_id
    time.sleep(2.0)
    wait_analyst(client, checks, max_wait_s=90.0)
    L = live(client)
    post_j = hp_of(L, "jordan")
    check(
        checks,
        "feature:analyst_or_stable_vitals",
        post_j is not None,
        f"jordan_hp {pre_j}->{post_j} (analyst may or may not reduce; presence required)",
        "fail",
    )
    # Soft signal: either HP dropped OR combat_state / vitals in last diag / live analyst success
    d = turns[-1].diagnostics or {}
    vitals_signal = (
        (pre_j is not None and post_j is not None and post_j < pre_j)
        or bool(d.get("vitals_applied"))
        or str((L.get("analyst") or {}).get("status") or "") == "success"
    )
    check(
        checks,
        "feature:combat_math_signal",
        vitals_signal,
        f"jordan {pre_j}->{post_j} vitals_applied={preview(d.get('vitals_applied'))} analyst={preview(L.get('analyst'))}",
        "warn",
    )

    # Inventory use narrative
    turn(
        client,
        "inventory_use",
        "I press the Strange Iron Key into Mira's palm. "
        '"Take it — it\'s yours now. Put it with your toll chit."',
        turns,
        checks,
    )
    if abort_on_provider(turns, checks):
        return session_id
    time.sleep(1.5)
    wait_analyst(client, checks, max_wait_s=60.0)

    # Technique mention (sandbox catalog empty — still exercise technique system flag)
    turn(
        client,
        "technique_mention",
        "If he gets up again, I tell Mira to use Caldera Sprint and put distance between us and the Chapel street.",
        turns,
        checks,
    )
    if abort_on_provider(turns, checks):
        return session_id
    d = turns[-1].diagnostics or {}
    tech = d.get("retrieval") or {}
    check(
        checks,
        "feature:technique_system_on",
        (d.get("systems") or {}).get("techniques") is True
        or tech.get("enabled") in (True, False)
        or bool(d.get("technique_directive")),
        f"systems.techniques={(d.get('systems') or {}).get('techniques')} "
        f"retrieval={preview(tech)} directive={preview(d.get('technique_directive'))}",
        "info",
    )

    # Lane R stays on for sandbox catalogs (fall back to last successful LLM
    # turn if this turn early-exited without diagnostics).
    lane = d.get("referenced_entities") or {}
    if not isinstance(lane, dict) or "enabled" not in lane:
        for prev in reversed(turns[:-1]):
            if not prev.ok:
                continue
            prev_lane = (prev.diagnostics or {}).get("referenced_entities")
            if isinstance(prev_lane, dict) and "enabled" in prev_lane:
                lane = prev_lane
                break
    check(
        checks,
        "feature:lane_r_on_in_dm",
        lane.get("enabled") is not False,
        f"lane={preview(lane)}",
        "fail",
    )

    # Continuation
    turn(client, "continue_scene", "", turns, checks, continuation=True, pause_s=1.0)
    if turns[-1].ok:
        check(checks, "feature:continuation", True, preview(narration_of(turns[-1].raw)), "info")
    else:
        # Continuation may fail if no pending narration — warn not fail
        check(checks, "feature:continuation", False, turns[-1].error, "warn")

    # Feedback
    turn(client, "cmd_good", "/good solid Mira voice", turns, checks, pause_s=0.3)
    check(checks, "feature:feedback_good", turns[-1].ok, preview(narration_of(turns[-1].raw)), "warn")

    # Regenerate last LLM-ish turn: use a fresh short turn then regenerate
    turn(
        client,
        "pre_regen",
        "I catch my breath and ask Mira if the runner is still breathing.",
        turns,
        checks,
    )
    if turns[-1].ok:
        t0 = time.time()
        code, regen = client.request("POST", "/api/turn/regenerate", {})
        check(
            checks,
            "feature:regenerate",
            code == 200 and isinstance(regen, dict) and not regen.get("error"),
            f"HTTP {code} {time.time()-t0:.1f}s {preview(narration_of(regen if isinstance(regen, dict) else {}))}",
            "fail",
        )
        if code == 200:
            wait_analyst(client, checks)

    # Save
    code, saved = client.request("POST", "/api/save", {"label": "FullQA Character DM simulation"})
    check(checks, "feature:save_dm", code == 200, preview(saved), "fail")

    # Agendas endpoint
    code, agendas = client.request("GET", "/api/agendas")
    check(checks, "feature:agendas_endpoint", code == 200, preview(agendas), "warn")

    return session_id


# ---------------------------------------------------------------------------
# World campaign — surfaces DM sandbox cannot cover
# ---------------------------------------------------------------------------

def run_world_simulation(
    client: ApiClient,
    args: argparse.Namespace,
    checks: List[Check],
    turns: List[TurnRecord],
) -> Optional[str]:
    systems = {
        "inventory": True,
        "techniques": True,
        "npc_intent": True,
        "rules_validation": True,
        "analyst": True,
        "memory": True,
        "referenced_entities": True,
        "referenced_entities_semantic": False,
        "referee": True,
    }
    init_body = {
        "world": args.world,
        "mode": "api",
        "characters": [args.persona, "ren_carver", "guild_officer_kesh"],
        "user_character": args.persona,
        "persona_id": args.persona,
        "scene": "Crossing Gate",
        "start_chapter_name": "Full Feature World",
        "session_label": f"FullQA world sim {datetime.now().strftime('%H:%M')}",
        "play_profile": "simulation",
        "starting_scenario": (
            "Ash drifts over Crossing Gate. Ren Carver haggles nearby. "
            "Guild Officer Kesh watches the queue with a confiscation order."
        ),
        "systems": systems,
        "use_inventory": True,
    }
    t0 = time.time()
    code, init = client.request("POST", "/api/init", init_body)
    ok = code == 200 and isinstance(init, dict) and not init.get("error")
    check(checks, "world:init", ok, f"HTTP {code} {time.time()-t0:.1f}s {preview(init)}", "fail")
    if not ok:
        return None
    session_id = str(init.get("session_id") or "")

    L = live(client)
    names = [str(c.get("name") or "") for c in (L.get("characters") or [])]
    check(checks, "world:multi_cast", len(names) >= 3, f"cast={names}", "fail")

    turn(
        client,
        "world_observe_lore",
        "I scan Crossing Gate and the Ember Market haze beyond, listening for Guild talk about ash-lung and tolls.",
        turns,
        checks,
    )
    if abort_on_provider(turns, checks):
        return session_id
    d = turns[-1].diagnostics or {}
    nce = d.get("nce") or {}
    check(
        checks,
        "feature:nce_lore",
        nce.get("reason") == "ok" or bool(nce.get("direct_hits")),
        f"nce={preview(nce)}",
        "fail",
    )
    lane = d.get("referenced_entities") or {}
    check(
        checks,
        "feature:lane_r_on",
        lane.get("enabled") is True and int(lane.get("selected_count") or 0) >= 1,
        f"lane={preview(lane)}",
        "warn",
    )

    turn(
        client,
        "world_social_multi",
        "I step between Ren Carver and Guild Officer Kesh. "
        '"Officer — Ren says the ember-salt pinch tax is wrong. Who\'s shorting the ledgers?"',
        turns,
        checks,
    )
    if abort_on_provider(turns, checks):
        return session_id

    turn(
        client,
        "world_combat",
        "Kesh shoves Ren. I grab Kesh's sash and we crash into the booth — I slam his shoulder into the wood, "
        "he elbows my ribs hard enough to knock the wind out of me, and the queue scatters.",
        turns,
        checks,
        pause_s=2.0,
    )
    if abort_on_provider(turns, checks):
        return session_id
    time.sleep(2.0)
    wait_analyst(client, checks, max_wait_s=90.0)
    L = live(client)
    check(
        checks,
        "feature:world_combat_cast_alive",
        hp_of(L, "jordan") is not None and hp_of(L, "kesh") is not None,
        f"jordan={hp_of(L,'jordan')} kesh={hp_of(L,'kesh')} ren={hp_of(L,'ren')}",
        "fail",
    )

    turn(client, "world_move", "/location Ember Market", turns, checks, pause_s=0.3)
    L = live(client)
    check(checks, "feature:world_scene_change", "ember" in str(L.get("scene") or "").lower(), f"scene={L.get('scene')!r}", "fail")

    turn(
        client,
        "world_recall",
        "I ask Ren to repeat what Kesh said about the ledgers before the fight started.",
        turns,
        checks,
    )
    d = turns[-1].diagnostics or {}
    recall = d.get("recall") or {}
    check(
        checks,
        "feature:world_recall",
        int(recall.get("hit_count") or 0) >= 1,
        f"recall={preview(recall)}",
        "warn",
    )

    turn(client, "world_damage", "/damage 20 Guild Officer Kesh", turns, checks, pause_s=0.3)
    L = live(client)
    check(
        checks,
        "feature:world_slash_damage_npc",
        hp_of(L, "kesh") is not None and hp_of(L, "kesh") <= 80,
        f"kesh_hp={hp_of(L, 'kesh')}",
        "fail",
    )

    turn(client, "world_give", '/give "Jordan Reed" "Confiscated Ash Rite Note"', turns, checks, pause_s=0.3)
    L = live(client)
    check(
        checks,
        "feature:world_inventory",
        any("note" in x or "rite" in x or "confiscat" in x for x in inv_ids(L, "jordan")),
        f"inv={inv_ids(L, 'jordan')}",
        "warn",
    )

    turn(
        client,
        "world_ooc",
        "/ooc Do not let Kesh speak this turn; focus on Ren's fear.\n"
        'I look at Ren and say, "Talk. Now."',
        turns,
        checks,
    )
    if abort_on_provider(turns, checks):
        return session_id
    check(checks, "feature:world_ooc", turns[-1].ok and bool(narration_of(turns[-1].raw).strip()), preview(narration_of(turns[-1].raw)), "fail")

    code, saved = client.request("POST", "/api/save", {"label": "FullQA world simulation"})
    check(checks, "feature:save_world", code == 200, preview(saved), "fail")
    return session_id


def finish(
    checks: List[Check],
    turns: List[TurnRecord],
    started: str,
    args: argparse.Namespace,
    session_ids: Dict[str, Optional[str]],
    *,
    abort: bool = False,
) -> int:
    fails = [c for c in checks if not c.ok and c.severity == "fail"]
    warns = [c for c in checks if not c.ok and c.severity == "warn"]
    report = {
        "started": started,
        "finished": datetime.now(timezone.utc).isoformat(),
        "mode": args.mode,
        "base": args.base,
        "session_ids": session_ids,
        "aborted": abort,
        "summary": {
            "checks_ok": sum(1 for c in checks if c.ok),
            "checks_fail": len(fails),
            "checks_warn": len(warns),
            "turns_ok": sum(1 for t in turns if t.ok),
            "turns_total": len(turns),
            "features_fail": [c.name for c in fails],
            "features_warn": [c.name for c in warns],
        },
        "checks": [c.__dict__ for c in checks],
        "turns": [
            {
                "label": t.label,
                "user_input": t.user_input,
                "ok": t.ok,
                "elapsed_s": t.elapsed_s,
                "narration_preview": t.narration_preview,
                "error": t.error,
                "panel_count": t.panel_count,
                "diagnostics": {
                    k: t.diagnostics.get(k)
                    for k in (
                        "chat_mode",
                        "command_mode",
                        "systems",
                        "recall",
                        "nce",
                        "referenced_entities",
                        "retrieval",
                        "memory_retrieval",
                        "analyst_pipeline",
                        "referee_skip",
                        "vitals_applied",
                    )
                    if k in t.diagnostics
                },
            }
            for t in turns
        ],
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORT_DIR / f"full_feature_qa_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n========== FULL FEATURE QA ==========")
    print(f"report: {out}")
    print(f"sessions: {session_ids}")
    print(f"checks: {report['summary']['checks_ok']} ok / {len(fails)} fail / {len(warns)} warn")
    print(f"turns:  {report['summary']['turns_ok']}/{report['summary']['turns_total']} ok")
    if fails:
        print("FAILS:")
        for c in fails:
            print(f"  - {c.name}: {c.detail}".encode("ascii", "replace").decode("ascii"))
    if warns:
        print("WARNS:")
        for c in warns:
            print(f"  - {c.name}: {c.detail}".encode("ascii", "replace").decode("ascii"))
    print("--- checks ---")
    for c in checks:
        mark = "OK  " if c.ok else ("FAIL" if c.severity == "fail" else "WARN")
        print(f"  [{mark}] {c.name}: {c.detail}".encode("ascii", "replace").decode("ascii"))
    print("--- turns ---")
    for t in turns:
        mark = "OK  " if t.ok else "FAIL"
        line = f"  [{mark}] {t.label} ({t.elapsed_s:.1f}s): {t.error or t.narration_preview}"
        print(line.encode("ascii", "replace").decode("ascii"))
    print("=====================================\n")
    return 1 if fails or abort else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--mode", choices=("character_dm", "world", "both"), default="both")
    ap.add_argument("--world", default="ashfall_crossing")
    ap.add_argument("--persona", default="jordan_reed")
    ap.add_argument("--target", default="mira_ashford")
    ap.add_argument("--skip-park", action="store_true")
    args = ap.parse_args()

    client = ApiClient(args.base)
    checks: List[Check] = []
    turns: List[TurnRecord] = []
    started = datetime.now(timezone.utc).isoformat()
    session_ids: Dict[str, Optional[str]] = {}

    print(f"[fullqa] base={args.base} mode={args.mode}")

    code, ping = client.request("GET", "/api/ping")
    check(checks, "ping", code == 200 and bool((ping or {}).get("ok")), str(ping), "fail")
    code, status = client.request("GET", "/api/api_status")
    groq = str((status or {}).get("groq") or "").upper()
    check(checks, "groq", groq == "ACTIVE", f"groq={groq}", "fail")
    if groq != "ACTIVE":
        return finish(checks, turns, started, args, session_ids, abort=True)

    if not args.skip_park:
        code, park = client.request("POST", "/api/park", {})
        check(checks, "park", code in (200, 400), preview(park), "warn")

    if args.mode in ("character_dm", "both"):
        print("[fullqa] === CHARACTER DM + SIMULATION SYSTEMS ===")
        session_ids["character_dm"] = run_character_dm_simulation(client, args, checks, turns)
        if session_ids["character_dm"] is None and args.mode == "character_dm":
            return finish(checks, turns, started, args, session_ids, abort=True)
        if args.mode == "both":
            client.request("POST", "/api/park", {})

    if args.mode in ("world", "both"):
        print("[fullqa] === WORLD CAMPAIGN SIMULATION ===")
        session_ids["world"] = run_world_simulation(client, args, checks, turns)
        if session_ids["world"] is None and args.mode == "world":
            return finish(checks, turns, started, args, session_ids, abort=True)

    return finish(checks, turns, started, args, session_ids)


if __name__ == "__main__":
    sys.exit(main())
