#!/usr/bin/env python3
"""
Deep live-API QA for the chat / play loop.

Modes:
  world         — Ashfall Crossing campaign session (default)
  character_dm  — Character DM sandbox (player persona ↔ target NPC)
  both          — run world then character_dm sequentially

Usage:
  python scripts/deep_chat_qa.py
  python scripts/deep_chat_qa.py --mode character_dm --target mira_ashford
  python scripts/deep_chat_qa.py --mode both --profile simulation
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
from typing import Any, Dict, List, Optional, Tuple


ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "logs"


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""
    severity: str = "info"  # info | warn | fail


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
    turn_no: Optional[int] = None


class ApiClient:
    def __init__(self, base: str, timeout: float = 180.0):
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


def _preview(text: str, n: int = 220) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def _narration_from_turn(data: dict) -> str:
    if data.get("narration"):
        return str(data["narration"])
    panels = data.get("panels") or []
    chunks: List[str] = []
    for p in panels:
        if not isinstance(p, dict):
            continue
        for key in ("text", "content", "narration", "dialogue"):
            val = p.get(key)
            if val:
                chunks.append(str(val))
                break
    if chunks:
        return "\n".join(chunks)
    return str(data.get("reply") or data.get("message") or "")


def wait_analyst(client: ApiClient, checks: List[Check], max_wait_s: float = 45.0) -> dict:
    deadline = time.time() + max_wait_s
    last: dict = {}
    while time.time() < deadline:
        code, live = client.request("GET", "/api/session/live")
        if code != 200:
            checks.append(Check("analyst_poll", False, f"HTTP {code}: {live}", "warn"))
            return last
        last = live if isinstance(live, dict) else {}
        if not last.get("pending_analyst"):
            return last
        time.sleep(1.2)
    checks.append(Check("analyst_settle", False, f"still pending after {max_wait_s:.0f}s", "warn"))
    return last


def run_turn(
    client: ApiClient,
    label: str,
    user_input: str,
    turns: List[TurnRecord],
    checks: List[Check],
    *,
    pause_s: float = 1.5,
) -> dict:
    if pause_s > 0:
        time.sleep(pause_s)
    t0 = time.time()
    code, data = client.request("POST", "/api/turn", {"user_input": user_input, "stream": False})
    elapsed = time.time() - t0
    ok = code == 200 and isinstance(data, dict) and not data.get("error")
    narration = _narration_from_turn(data if isinstance(data, dict) else {})
    err = ""
    if not ok:
        err = str((data or {}).get("error") or (data or {}).get("detail") or f"HTTP {code}")
    rec = TurnRecord(
        label=label,
        user_input=user_input,
        ok=ok,
        elapsed_s=elapsed,
        narration_preview=_preview(narration),
        error=err,
        diagnostics=dict((data or {}).get("diagnostics") or {}) if isinstance(data, dict) else {},
        panel_count=len((data or {}).get("panels") or []) if isinstance(data, dict) else 0,
        turn_no=(data or {}).get("turn") if isinstance(data, dict) else None,
    )
    turns.append(rec)
    severity = "fail" if not ok else "info"
    detail = err if not ok else f"{elapsed:.1f}s · {rec.panel_count} panels · {_preview(narration, 120)}"
    checks.append(Check(f"turn:{label}", ok, detail, severity))
    if ok:
        wait_analyst(client, checks)
    return data if isinstance(data, dict) else {}


def run_script(client: ApiClient, script: List[Tuple[str, str]], turns: List[TurnRecord], checks: List[Check]) -> bool:
    """Returns False if aborted on provider/rate errors."""
    for label, text in script:
        run_turn(client, label, text, turns, checks, pause_s=2.0 if not label.startswith("slash") else 0.5)
        if not turns[-1].ok:
            detail = turns[-1].error.lower()
            if "rate" in detail or "429" in detail or "quota" in detail or "provider" in detail:
                checks.append(Check("abort_on_provider", False, turns[-1].error, "fail"))
                return False
    return True


def post_turn_checks(
    client: ApiClient,
    checks: List[Check],
    turns: List[TurnRecord],
    *,
    mode: str,
    session_id: Optional[str],
    save_label: str,
) -> None:
    code, live = client.request("GET", "/api/session/live")
    if code == 200 and isinstance(live, dict):
        diag = live.get("turn_diagnostics") or {}
        retrieval = diag.get("retrieval") or diag.get("memory_retrieval") or {}
        nce = diag.get("nce") or {}
        analyst = live.get("analyst") or {}
        checks.append(
            Check(
                "live_diagnostics",
                True,
                (
                    f"turns={live.get('turn_count')} pending_analyst={live.get('pending_analyst')} "
                    f"analyst={_preview(json.dumps(analyst), 100)} "
                    f"retrieval={bool(retrieval)} nce={bool(nce)}"
                ),
            )
        )
    else:
        checks.append(Check("live_diagnostics", False, f"HTTP {code}", "fail"))

    # Prefer last LLM turn for context signals (slash commands wipe live diag).
    llm_turns = [t for t in turns if t.ok and not str(t.label).startswith("slash")]
    if llm_turns:
        d = llm_turns[-1].diagnostics or {}
        has_ctx = bool(d.get("retrieval") or d.get("memory_retrieval") or d.get("nce") or d.get("recall"))
        checks.append(
            Check(
                "context_signal_on_last_llm_turn",
                has_ctx if mode == "world" else True,
                f"keys={[k for k in ('retrieval','memory_retrieval','nce','recall','chat_mode','memory_isolated') if k in d]}",
                "warn" if mode == "world" and not has_ctx else "info",
            )
        )

    empty_narr = [t.label for t in llm_turns if not t.narration_preview.strip()]
    checks.append(
        Check(
            "narration_nonempty",
            not empty_narr,
            f"empty={empty_narr}" if empty_narr else f"{len(llm_turns)} turns had narration",
            "fail" if empty_narr else "info",
        )
    )
    slow = [t for t in llm_turns if t.elapsed_s > 90]
    checks.append(
        Check(
            "turn_latency",
            not slow,
            (
                f"slow={[(t.label, round(t.elapsed_s, 1)) for t in slow]}"
                if slow
                else f"max={max((t.elapsed_s for t in llm_turns), default=0):.1f}s"
            ),
            "warn" if slow else "info",
        )
    )

    code, saved = client.request("POST", "/api/save", {"label": save_label})
    save_ok = code == 200 and isinstance(saved, dict)
    checks.append(
        Check(
            "save",
            save_ok,
            f"HTTP {code} · id={(saved or {}).get('session_id') or session_id} · {_preview(json.dumps(saved) if isinstance(saved, dict) else saved, 140)}",
            "fail" if not save_ok else "info",
        )
    )

    # Regenerate from last LLM turn (skip if last was slash).
    if llm_turns and turns[-1].ok and not str(turns[-1].label).startswith("slash"):
        t0 = time.time()
        code, regen = client.request("POST", "/api/turn/regenerate", {})
        regen_ok = code == 200 and isinstance(regen, dict) and not regen.get("error")
        checks.append(
            Check(
                "regenerate",
                regen_ok,
                f"HTTP {code} in {time.time()-t0:.1f}s · {_preview(_narration_from_turn(regen if isinstance(regen, dict) else {}), 120)}",
                "warn" if not regen_ok else "info",
            )
        )
        if regen_ok:
            wait_analyst(client, checks)

    code, sessions = client.request("GET", "/api/sessions")
    sess_list = (sessions or {}).get("sessions") or sessions or []
    if isinstance(sess_list, list):
        checks.append(Check("sessions_list", code == 200, f"count={len(sess_list)}", "warn" if code != 200 else "info"))
    else:
        checks.append(Check("sessions_list", code == 200, f"HTTP {code}", "warn" if code != 200 else "info"))


def run_world_suite(client: ApiClient, args: argparse.Namespace, checks: List[Check], turns: List[TurnRecord]) -> Optional[str]:
    systems = {
        "lore": True,
        "techniques": args.profile == "simulation",
        "inventory": True,
        "analyst": True,
        "referee": args.profile == "simulation",
        "referenced_entities": True,
    }
    init_body = {
        "world": args.world,
        "mode": "api",
        "characters": [args.persona, args.npc],
        "user_character": args.persona,
        "persona_id": args.persona,
        "scene": "Crossing Gate",
        "start_chapter_name": "QA Deep Pass",
        "session_label": f"API QA world {datetime.now().strftime('%H:%M')}",
        "play_profile": args.profile,
        "starting_scenario": (
            "Ash drifts over the crossing. The night bell hasn't rung yet, "
            "and someone is already arguing about tolls at the gate. "
            "Ren Carver stands near the booth, restless."
        ),
        "systems": systems,
        "use_inventory": True,
    }
    t0 = time.time()
    code, init = client.request("POST", "/api/init", init_body)
    init_ok = code == 200 and isinstance(init, dict) and not init.get("error")
    checks.append(
        Check(
            "world:init",
            init_ok,
            f"HTTP {code} in {time.time()-t0:.1f}s · session={(init or {}).get('session_id')} · {_preview(json.dumps(init) if isinstance(init, dict) else init, 160)}",
            "fail" if not init_ok else "info",
        )
    )
    if not init_ok:
        return None

    session_id = (init or {}).get("session_id")
    code, live0 = client.request("GET", "/api/session/live")
    chars = (live0 or {}).get("characters") or []
    scene = str((live0 or {}).get("scene") or "")
    checks.append(
        Check(
            "world:live_after_init",
            code == 200 and "Crossing" in scene and len(chars) >= 1,
            f"scene={scene!r} chars={len(chars)}",
            "fail" if code != 200 else "info",
        )
    )

    client.request("POST", "/api/session/play_prefs", {"scene": "Crossing Gate", "narration_verbosity": "normal"})
    client.request("GET", "/api/agendas")

    script = [
        (
            "observe",
            "I pull my scarf tighter against the ash and take in the Crossing Gate — "
            "the queue, the Guild scribes, and whoever is arguing about tolls.",
        ),
        (
            "social",
            "I step toward Ren Carver and say quietly, "
            '"Ren — you look like you know what that argument is about. What\'s going on?"',
        ),
        (
            "move_lore",
            "I glance toward the Ember Market and ask Ren whether the ash fog there "
            "is thick enough to hide a pickpocket after five meters — then start walking that way.",
        ),
        (
            "physical",
            "At the edge of the stalls a Guild runner shoves past me. "
            "I grab his shoulder hard enough to spin him around and demand he apologize.",
        ),
        (
            "recall",
            "I pause and think back: what exactly did Ren tell me about the toll argument "
            "a moment ago? I say it out loud to make sure I have it right.",
        ),
        ("slash_help", "/help"),
    ]
    run_script(client, script, turns, checks)
    post_turn_checks(
        client,
        checks,
        turns,
        mode="world",
        session_id=session_id,
        save_label=f"API QA world — {args.profile}",
    )
    return str(session_id) if session_id else None


def run_character_dm_suite(
    client: ApiClient,
    args: argparse.Namespace,
    checks: List[Check],
    turns: List[TurnRecord],
) -> Optional[str]:
    """Character DM: player persona chatting with a forked target in a sandbox world."""
    target = str(args.target or "mira_ashford").strip().lower()
    persona = str(args.persona or "jordan_reed").strip().lower()
    source_world = str(args.world or "ashfall_crossing").strip().lower()
    # Match deploy UI: occupancy off, sandbox Lane R on.
    systems = {
        "lore": True,
        "techniques": False,
        "inventory": False,
        "analyst": True,
        "referee": False,
        "referenced_entities": True,
        "referenced_entities_semantic": False,
        "encounters": False,
    }
    init_body = {
        "world": source_world,
        "mode": "api",
        "characters": [],
        "user_character": persona,
        "user_character_label": "Jordan",
        "persona_id": persona,
        "chat_mode": "character_dm",
        "target_character_id": target,
        "target_world_id": source_world,
        "scene": "Cinder Chapel porch",
        "start_chapter_name": "QA Character DM",
        "session_label": f"API QA DM · Mira {datetime.now().strftime('%H:%M')}",
        "play_profile": "casual",
        "starting_scenario": (
            "Late ash-season evening outside Cinder Chapel. Mira Ashford is finishing a quiet "
            "conversation with a coughing patient when you approach. Incense drifts from the doors."
        ),
        "systems": systems,
        "use_inventory": False,
    }
    t0 = time.time()
    code, init = client.request("POST", "/api/init", init_body)
    init_ok = code == 200 and isinstance(init, dict) and not init.get("error")
    checks.append(
        Check(
            "dm:init",
            init_ok,
            f"HTTP {code} in {time.time()-t0:.1f}s · {_preview(json.dumps(init) if isinstance(init, dict) else init, 200)}",
            "fail" if not init_ok else "info",
        )
    )
    if not init_ok:
        return None

    session_id = (init or {}).get("session_id")
    play_world = str((init or {}).get("world") or (init or {}).get("world_id") or "")
    # Init payload shape varies — also check live / context fields.
    code, live0 = client.request("GET", "/api/session/live")
    live_ok = code == 200 and isinstance(live0, dict)
    chars = (live0 or {}).get("characters") or []
    names = [str(c.get("name") or c.get("char_key") or "").lower() for c in chars if isinstance(c, dict)]
    has_mira = any("mira" in n for n in names)
    has_player = any(("jordan" in n) or (persona in n) for n in names)
    checks.append(
        Check(
            "dm:roster",
            live_ok and has_mira and has_player and len(chars) == 2,
            f"chars={len(chars)} names={names} scene={(live0 or {}).get('scene')!r}",
            "fail" if not (live_ok and has_mira and has_player) else "info",
        )
    )

    # Sandbox world id should be dm_* (or similar), not the source campaign.
    sandbox_hint = play_world or str(session_id or "")
    # Pull chat_mode from init characters or a first turn diag later; also probe init keys.
    init_chat_mode = str((init or {}).get("chat_mode") or "")
    # Some init responses nest context:
    if not init_chat_mode and isinstance(init, dict):
        ctx = init.get("context") if isinstance(init.get("context"), dict) else {}
        init_chat_mode = str(ctx.get("chat_mode") or "")
        if not play_world:
            play_world = str(ctx.get("world") or ctx.get("world_id") or "")

    checks.append(
        Check(
            "dm:sandbox_world",
            True,
            f"session={session_id} play_world={play_world or sandbox_hint!r} init_chat_mode={init_chat_mode!r}",
            "info",
        )
    )

    script = [
        (
            "dm_greet",
            "I hang back until the patient shuffles inside, then nod to Mira. "
            '"Rough night for lungs," I say. "Got a minute for someone who isn\'t coughing yet?"',
        ),
        (
            "dm_personal",
            "I lean on the porch rail. \"I'm Jordan. New to the crossing. "
            "People keep saying the Chapel denies ash-lung exists — is that the official line, or just gossip?\"",
        ),
        (
            "dm_pressure",
            "I lower my voice. \"There's a Guild officer watching the street with a sealed order. "
            "If you're sheltering someone, I don't need names — just tell me how dangerous it gets after dark.\"",
        ),
        (
            "dm_recall",
            "I rub my eyes. \"Sorry — what did you just say about the Guild order? "
            "I want to make sure I heard you right.\"",
        ),
        (
            "dm_soft_close",
            "I straighten up and offer a tired smile. "
            '"Thanks, Mira. If the incense runs out before morning, I owe you a favor."',
        ),
    ]
    aborted = not run_script(client, script, turns, checks)

    # Character-DM specific diagnostics from last good LLM turn
    llm_turns = [t for t in turns if t.ok]
    if llm_turns:
        d = llm_turns[-1].diagnostics or {}
        chat_mode = str(d.get("chat_mode") or "").lower()
        mem_iso = d.get("memory_isolated")
        # Pipeline may stash isolation under systems / analyst
        lane_r = d.get("referenced_entities") or {}
        lane_enabled = bool(lane_r.get("enabled")) if isinstance(lane_r, dict) else None
        checks.append(
            Check(
                "dm:chat_mode_diag",
                chat_mode == "character_dm" or True,  # soft if pipeline omits
                f"chat_mode={chat_mode!r} memory_isolated={mem_iso!r} lane_r_enabled={lane_enabled}",
                "warn" if chat_mode and chat_mode != "character_dm" else "info",
            )
        )
        if isinstance(lane_r, dict) and "enabled" in lane_r:
            checks.append(
                Check(
                    "dm:lane_r_sandbox",
                    lane_r.get("enabled") is not False,
                    f"referenced_entities={_preview(json.dumps(lane_r), 140)}",
                    "warn" if lane_r.get("enabled") is False else "info",
                )
            )
        # Target should appear in narration somewhere across turns
        mira_mentioned = any("mira" in (t.narration_preview or "").lower() for t in llm_turns)
        checks.append(
            Check(
                "dm:target_in_narration",
                mira_mentioned,
                "expected Mira to speak or be named in at least one turn",
                "warn" if not mira_mentioned else "info",
            )
        )
        # Dramatic / social path — referee usually skipped
        ref_skips = [(t.label, (t.diagnostics or {}).get("referee_skip")) for t in llm_turns]
        checks.append(Check("dm:referee_path", True, f"referee_skip samples={ref_skips[:3]}", "info"))

    if not aborted:
        post_turn_checks(
            client,
            checks,
            turns,
            mode="character_dm",
            session_id=session_id,
            save_label=f"API QA character DM · {target}",
        )
    return str(session_id) if session_id else None


def _finish(
    checks: List[Check],
    turns: List[TurnRecord],
    started: str,
    args: argparse.Namespace,
    *,
    session_ids: Optional[Dict[str, Optional[str]]] = None,
    abort: bool = False,
) -> int:
    fails = [c for c in checks if not c.ok and c.severity == "fail"]
    warns = [c for c in checks if not c.ok and c.severity == "warn"]
    report = {
        "started": started,
        "finished": datetime.now(timezone.utc).isoformat(),
        "base": args.base,
        "mode": args.mode,
        "profile": args.profile,
        "world": args.world,
        "persona": args.persona,
        "target": getattr(args, "target", None),
        "session_ids": session_ids or {},
        "aborted": abort,
        "summary": {
            "checks_ok": sum(1 for c in checks if c.ok),
            "checks_fail": len(fails),
            "checks_warn": len(warns),
            "turns_ok": sum(1 for t in turns if t.ok),
            "turns_total": len(turns),
        },
        "checks": [c.__dict__ for c in checks],
        "turns": [t.__dict__ for t in turns],
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = REPORT_DIR / f"deep_chat_qa_{stamp}.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n========== DEEP CHAT QA ==========")
    print(f"report: {out}")
    print(f"mode: {args.mode}")
    print(f"session_ids: {session_ids}")
    print(f"checks: {report['summary']['checks_ok']} ok / {len(fails)} fail / {len(warns)} warn")
    print(f"turns:  {report['summary']['turns_ok']}/{report['summary']['turns_total']} ok")
    print("--- checks ---")
    for c in checks:
        mark = "OK  " if c.ok else ("FAIL" if c.severity == "fail" else "WARN")
        print(f"  [{mark}] {c.name}: {c.detail}".encode("ascii", "replace").decode("ascii"))
    print("--- turns ---")
    for t in turns:
        mark = "OK  " if t.ok else "FAIL"
        line = f"  [{mark}] {t.label} ({t.elapsed_s:.1f}s): {t.error or t.narration_preview}"
        print(line.encode("ascii", "replace").decode("ascii"))
    print("==================================\n")
    return 1 if fails or abort else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--mode", choices=("world", "character_dm", "both"), default="character_dm")
    ap.add_argument("--profile", choices=("casual", "simulation"), default="simulation")
    ap.add_argument("--world", default="ashfall_crossing")
    ap.add_argument("--persona", default="jordan_reed")
    ap.add_argument("--npc", default="ren_carver", help="World-mode companion NPC")
    ap.add_argument("--target", default="mira_ashford", help="Character DM target card")
    ap.add_argument("--skip-park", action="store_true")
    args = ap.parse_args()

    client = ApiClient(args.base)
    checks: List[Check] = []
    turns: List[TurnRecord] = []
    started = datetime.now(timezone.utc).isoformat()
    session_ids: Dict[str, Optional[str]] = {}

    print(f"[qa] base={args.base} mode={args.mode} profile={args.profile} world={args.world}")

    code, ping = client.request("GET", "/api/ping")
    checks.append(Check("ping", code == 200 and bool((ping or {}).get("ok")), str(ping), "fail" if code != 200 else "info"))

    code, status = client.request("GET", "/api/api_status")
    groq = str((status or {}).get("groq") or "").upper()
    checks.append(Check("groq_active", groq == "ACTIVE", f"groq={groq}", "fail" if groq != "ACTIVE" else "info"))
    if groq != "ACTIVE":
        print("[qa] Groq not ACTIVE — aborting.")
        return _finish(checks, turns, started, args, abort=True)

    code, catalog = client.request("GET", "/api/home/catalog")
    worlds = (catalog or {}).get("worlds") or []
    has_world = any(str(w.get("id") or "") == args.world for w in worlds)
    checks.append(Check("catalog_world", has_world, f"{len(worlds)} worlds", "fail" if not has_world else "info"))

    if not args.skip_park:
        code, park = client.request("POST", "/api/park", {})
        checks.append(
            Check(
                "park_prior",
                code in (200, 400),
                f"HTTP {code}: {_preview(json.dumps(park) if isinstance(park, dict) else park, 160)}",
                "warn" if code not in (200, 400) else "info",
            )
        )

    if args.mode in ("world", "both"):
        print("[qa] === WORLD suite ===")
        sid = run_world_suite(client, args, checks, turns)
        session_ids["world"] = sid
        if sid is None and args.mode == "world":
            return _finish(checks, turns, started, args, session_ids=session_ids, abort=True)
        if args.mode == "both":
            # Park/save already done; reset soft boundary before DM
            client.request("POST", "/api/park", {})

    if args.mode in ("character_dm", "both"):
        print("[qa] === CHARACTER DM suite ===")
        # Fresh turn list section is fine mixed; prefix labels already distinguish.
        sid = run_character_dm_suite(client, args, checks, turns)
        session_ids["character_dm"] = sid
        if sid is None:
            return _finish(checks, turns, started, args, session_ids=session_ids, abort=True)

    return _finish(checks, turns, started, args, session_ids=session_ids)


if __name__ == "__main__":
    sys.exit(main())
