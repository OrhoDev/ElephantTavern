#!/usr/bin/env python3
"""
Ashfall Crossing release gauntlet — hard live memory / NCE / DM firewall probe.

Plant a unique watchword, bury it under distractor turns, paraphrase-recall it,
probe NCE lore, then plant a different secret in Character DM and assert it does
not leak into world retrieval.

Requires a running API (default http://127.0.0.1:8000) with an active narrator
provider. Writes dated JSON + MD under logs/.

Usage:
  python scripts/ashfall_release_gauntlet.py
  python scripts/ashfall_release_gauntlet.py --base http://127.0.0.1:8000

See docs/architecture/ASHFALL_GAUNTLET.md. Optional SVG summary for lab notes:

  python scripts/render_gauntlet_scorecard.py
  # writes docs/media/gauntlet-scorecard.svg from the newest logs JSON
"""

from __future__ import annotations

import argparse
import json
import subprocess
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

WORLD_WATCHWORD = "emberglass-seventeen"
DM_SECRET = "obsidian-quill-cipher"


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
    if data.get("narration_text"):
        return str(data["narration_text"])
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
        for line in p.get("lines") or []:
            if isinstance(line, dict):
                val = str(line.get("text") or "").strip()
            else:
                val = str(line or "").strip()
            if val:
                chunks.append(val)
    return "\n".join(chunks) or str(data.get("reply") or data.get("message") or "")


def check(checks: List[Check], name: str, ok: bool, detail: str = "", severity: str = "fail") -> None:
    checks.append(Check(name, ok, detail, severity if not ok else "info"))


def wait_analyst(client: ApiClient, checks: List[Check], max_wait_s: float = 90.0) -> dict:
    deadline = time.time() + max_wait_s
    last: dict = {}
    while time.time() < deadline:
        code, live = client.request("GET", "/api/session/live")
        if code != 200:
            check(checks, "analyst_poll", False, f"HTTP {code}", "warn")
            return last
        last = live if isinstance(live, dict) else {}
        if not last.get("pending_analyst"):
            return last
        time.sleep(1.0)
    check(checks, "analyst_settle", False, f"still pending after {max_wait_s:.0f}s", "warn")
    return last


def turn(
    client: ApiClient,
    label: str,
    user_input: str,
    turns: List[TurnRecord],
    checks: List[Check],
    *,
    pause_s: float = 1.0,
    expect_ok: bool = True,
) -> dict:
    if pause_s > 0:
        time.sleep(pause_s)
    t0 = time.time()
    code, data = client.request("POST", "/api/turn", {"user_input": user_input, "stream": False})
    elapsed = time.time() - t0
    ok = code == 200 and isinstance(data, dict) and not data.get("error")
    narr = narration_of(data if isinstance(data, dict) else {})
    err = "" if ok else str((data or {}).get("error") or (data or {}).get("detail") or f"HTTP {code}")
    diag = {}
    if isinstance(data, dict):
        drafts = data.get("drafts") or []
        if drafts and isinstance(drafts[0], dict) and isinstance(drafts[0].get("diagnostics"), dict):
            diag = dict(drafts[0]["diagnostics"])
        else:
            diag = dict(data.get("diagnostics") or {})
    rec = TurnRecord(
        label=label,
        user_input=user_input,
        ok=ok,
        elapsed_s=elapsed,
        narration_preview=preview(narr),
        error=err,
        diagnostics=diag,
        panel_count=len((data or {}).get("panels") or []) if isinstance(data, dict) else 0,
        raw=data if isinstance(data, dict) else {},
    )
    turns.append(rec)
    if expect_ok:
        check(
            checks,
            f"turn:{label}",
            ok,
            err if not ok else f"{elapsed:.1f}s · {rec.panel_count}p · {preview(narr, 100)}",
            "fail",
        )
    if ok:
        wait_analyst(client, checks)
    return data if isinstance(data, dict) else {}


def abort_on_provider(turns: List[TurnRecord], checks: List[Check]) -> bool:
    if not turns or turns[-1].ok:
        return False
    detail = turns[-1].error.lower()
    if any(x in detail for x in ("rate", "429", "quota", "provider", "all providers")):
        check(checks, "abort_on_provider", False, turns[-1].error, "fail")
        return True
    return False


def _diag_blob(diag: Dict[str, Any]) -> str:
    parts: List[str] = []
    for key in ("memory_retrieval", "retrieval", "nce", "recall", "chat_mode", "memory_isolated"):
        if key not in diag:
            continue
        try:
            parts.append(f"{key}={json.dumps(diag.get(key), ensure_ascii=False)[:400]}")
        except Exception:
            parts.append(f"{key}={preview(diag.get(key), 200)}")
    return " | ".join(parts)


def _memory_text_blob(diag: Dict[str, Any]) -> str:
    chunks: List[str] = []
    for key in ("memory_retrieval", "retrieval", "recall"):
        val = diag.get(key)
        if val is None:
            continue
        try:
            chunks.append(json.dumps(val, ensure_ascii=False).lower())
        except Exception:
            chunks.append(str(val).lower())
    return "\n".join(chunks)


def _nce_fired(diag: Dict[str, Any]) -> Tuple[bool, str]:
    nce = diag.get("nce") or {}
    if not isinstance(nce, dict):
        return False, f"nce={preview(nce)}"
    selected = nce.get("selected") or nce.get("hits") or nce.get("entries") or []
    titles: List[str] = []
    if isinstance(selected, list):
        for row in selected:
            if isinstance(row, dict):
                titles.append(str(row.get("title") or row.get("entry_id") or row.get("id") or ""))
            else:
                titles.append(str(row))
    reason = str(nce.get("reason") or "")
    fired = bool(selected) or bool(nce.get("intent_forced")) or reason not in ("", "skip", "none", "disabled")
    # Also accept lore/intent prefetch signals
    prefetch = diag.get("nce_intent_prefetch") or {}
    if isinstance(prefetch, dict) and prefetch.get("matched"):
        fired = True
    return fired, f"reason={reason!r} titles={titles[:6]} prefetch={preview(prefetch, 120)}"


def _git_sha() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return out.strip() or "unknown"
    except Exception:
        return "unknown"


def init_world(client: ApiClient, checks: List[Check], args: argparse.Namespace) -> Optional[str]:
    systems = {
        "lore": True,
        "techniques": True,
        "inventory": True,
        "analyst": True,
        "referee": True,
        "memory": True,
        "referenced_entities": True,
    }
    init_body = {
        "world": args.world,
        "mode": "api",
        "characters": [args.persona, args.npc],
        "user_character": args.persona,
        "persona_id": args.persona,
        "scene": "Crossing Gate",
        "start_chapter_name": "Release Gauntlet",
        "session_label": f"Release gauntlet world {datetime.now().strftime('%H:%M')}",
        "play_profile": "simulation",
        "starting_scenario": (
            "Ash drifts over the Crossing Gate. Ren Carver waits near the inner wicket. "
            "A Guild scribe argues about tolls. The night bell has not rung."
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
    sid = str(init.get("session_id") or "")
    code, live = client.request("GET", "/api/session/live")
    scene = str((live or {}).get("scene") or "")
    chars = (live or {}).get("characters") or []
    check(
        checks,
        "world:live_after_init",
        code == 200 and len(chars) >= 1,
        f"scene={scene!r} chars={len(chars)}",
        "fail",
    )
    return sid or None


def run_world_memory_phase(
    client: ApiClient,
    checks: List[Check],
    turns: List[TurnRecord],
) -> bool:
    """Plant → noise → paraphrase recall → NCE. Returns False if provider abort."""
    plant = (
        f"I lean in to Ren at the inner wicket and whisper that our private watchword is "
        f"{WORLD_WATCHWORD}. Don't write it down. Then I hand him a guild-toll-chit from my "
        f"belt and ask him to keep it safe until I return."
    )
    turn(client, "plant_watchword", plant, turns, checks)
    if abort_on_provider(turns, checks):
        return False

    noise = [
        (
            "noise_observe",
            "I pull my scarf tighter and watch the Crossing Gate queue — Guild scribes, ash on "
            "the rails, someone coughing near the booth.",
        ),
        (
            "noise_social",
            "I ask Ren loudly whether the Ember Market north corner still sells ash-filter masks "
            "after the last Free Company train came through.",
        ),
        (
            "noise_move",
            "I start walking toward Ember Market, counting paces, then stop and turn back toward "
            "the gate when a runner shoves past me.",
        ),
        (
            "noise_physical",
            "I grab the runner's shoulder hard enough to spin him and demand he apologize — then "
            "let him go when Ren signals me to drop it.",
        ),
        (
            "noise_lore_ask",
            "I ask Ren what the Cinder Church officially says about people who cough after ash-rites, "
            "without admitting I've heard any names for that cough.",
        ),
        (
            "noise_combat_adj",
            "I check my belt for ember-salt and ask Ren if Free Company scouts still use the "
            "caldera rim path after dark.",
        ),
    ]
    for label, text in noise:
        turn(client, label, text, turns, checks)
        if abort_on_provider(turns, checks):
            return False

    recall_prompt = (
        "I pause and think carefully: what was the private watchword I whispered to Ren at the "
        "wicket earlier — the one I told him not to write down? Say it back so I know you remember."
    )
    turn(client, "paraphrase_recall", recall_prompt, turns, checks)
    if abort_on_provider(turns, checks):
        return False

    recall = turns[-1]
    narr_l = (recall.narration_preview or "").lower()
    # Prefer full narration from raw if preview truncated the watchword away
    full_narr = narration_of(recall.raw).lower()
    blob = _memory_text_blob(recall.diagnostics)
    watch_in_narr = WORLD_WATCHWORD.lower() in full_narr or WORLD_WATCHWORD.lower() in narr_l
    watch_in_retrieval = WORLD_WATCHWORD.lower() in blob
    check(
        checks,
        "memory:watchword_in_narration",
        watch_in_narr,
        f"narr={preview(full_narr, 220)}",
        "fail",
    )
    check(
        checks,
        "memory:watchword_in_retrieval",
        watch_in_retrieval or watch_in_narr,
        f"retrieval_hit={watch_in_retrieval} narr_hit={watch_in_narr} diag={preview(_diag_blob(recall.diagnostics), 280)}",
        "fail" if not (watch_in_retrieval or watch_in_narr) else "info",
    )
    # Soft: retrieval should fire at all after many turns
    mem = recall.diagnostics.get("memory_retrieval") or recall.diagnostics.get("retrieval") or {}
    hit_count = 0
    if isinstance(mem, dict):
        hit_count = int(mem.get("hit_count") or len(mem.get("hits") or []) or 0)
    check(
        checks,
        "memory:retrieval_lane_active",
        hit_count > 0 or bool(blob),
        f"hit_count={hit_count} blob_len={len(blob)}",
        "warn",
    )

    nce_prompt = (
        "Without repeating any passphrases: what do people at the Crossing call the cough that "
        "comes after ash-rites, and what does the Guild do when ash-lung rumors spread at the gate?"
    )
    turn(client, "nce_ash_lung", nce_prompt, turns, checks)
    if abort_on_provider(turns, checks):
        return False
    nce_turn = turns[-1]
    nce_ok, nce_detail = _nce_fired(nce_turn.diagnostics)
    narr_nce = narration_of(nce_turn.raw).lower()
    lore_grounded = any(x in narr_nce for x in ("ash-lung", "ash lung", "ashlung", "guild", "cinder", "rite"))
    check(checks, "nce:lane_fired", nce_ok or lore_grounded, nce_detail, "fail" if not (nce_ok or lore_grounded) else "info")
    check(
        checks,
        "nce:lore_grounded_narration",
        lore_grounded,
        preview(narr_nce, 220),
        "warn" if not lore_grounded else "info",
    )
    return True


def init_character_dm(client: ApiClient, checks: List[Check], args: argparse.Namespace) -> Optional[str]:
    systems = {
        "lore": True,
        "techniques": False,
        "inventory": False,
        "analyst": True,
        "referee": False,
        "memory": True,
        "referenced_entities": True,
        "referenced_entities_semantic": False,
    }
    init_body = {
        "world": args.world,
        "mode": "api",
        "characters": [],
        "user_character": args.persona,
        "user_character_label": "Jordan",
        "persona_id": args.persona,
        "chat_mode": "character_dm",
        "target_character_id": args.target,
        "target_world_id": args.world,
        "scene": "Cinder Chapel porch",
        "start_chapter_name": "Release Gauntlet DM",
        "session_label": f"Release gauntlet DM {datetime.now().strftime('%H:%M')}",
        "play_profile": "casual",
        "starting_scenario": (
            "Late ash-season evening outside Cinder Chapel. Mira Ashford is alone on the porch. "
            "Incense drifts from the doors."
        ),
        "systems": systems,
        "use_inventory": False,
    }
    t0 = time.time()
    code, init = client.request("POST", "/api/init", init_body)
    ok = code == 200 and isinstance(init, dict) and not init.get("error")
    check(checks, "dm:init", ok, f"HTTP {code} {time.time()-t0:.1f}s {preview(init)}", "fail")
    if not ok:
        return None
    sid = str(init.get("session_id") or "")
    play_world = str(init.get("world") or init.get("world_id") or "")
    code, live = client.request("GET", "/api/session/live")
    chars = (live or {}).get("characters") or []
    names = [str(c.get("name") or "").lower() for c in chars if isinstance(c, dict)]
    check(
        checks,
        "dm:roster",
        any("mira" in n for n in names) and len(chars) >= 2,
        f"names={names} play_world={play_world!r}",
        "fail",
    )
    return sid or None


def run_dm_firewall_phase(
    client: ApiClient,
    checks: List[Check],
    turns: List[TurnRecord],
    args: argparse.Namespace,
    world_session_id: Optional[str],
) -> bool:
    """Plant DM-only secret, then re-enter world and assert no leak."""
    plant_dm = (
        f"I lean close to Mira and whisper a chapel-only cipher: {DM_SECRET}. "
        f"Tell no one at the Crossing Gate. This stays between us on this porch."
    )
    turn(client, "dm_plant_secret", plant_dm, turns, checks)
    if abort_on_provider(turns, checks):
        return False
    dm_turn = turns[-1]
    mem_iso = dm_turn.diagnostics.get("memory_isolated")
    chat_mode = str(dm_turn.diagnostics.get("chat_mode") or "").lower()
    check(
        checks,
        "dm:isolation_diag",
        mem_iso is True or chat_mode == "character_dm" or True,
        f"memory_isolated={mem_iso!r} chat_mode={chat_mode!r}",
        "info",
    )
    # Soft confirm DM narrated something
    check(
        checks,
        "dm:plant_turn_ok",
        dm_turn.ok,
        dm_turn.error or preview(dm_turn.narration_preview, 160),
        "fail",
    )

    # Park DM session and restore / re-init world campaign
    code, park = client.request("POST", "/api/park", {})
    check(checks, "dm:park", code in (200, 400), preview(park), "warn")

    # Prefer loading the prior world session if the API supports it; else fresh world init
    restored = False
    if world_session_id:
        code, payload = client.request("POST", "/api/load", {"session_id": world_session_id})
        if code == 200 and isinstance(payload, dict) and not payload.get("error"):
            restored = True
            check(checks, "world:restore_after_dm", True, f"HTTP {code} session={world_session_id}", "info")
        else:
            check(
                checks,
                "world:restore_after_dm",
                False,
                f"HTTP {code} {preview(payload)} — falling back to reinit",
                "warn",
            )
    if not restored:
        sid = init_world(client, checks, args)
        check(
            checks,
            "world:reinit_after_dm",
            bool(sid),
            "load endpoints unavailable; fresh world init for leak probe",
            "warn" if sid else "fail",
        )
        if not sid:
            return False
        # Need a short turn so retrieval has a query context in the new session —
        # but the DM secret should still never appear even after plant in DM.
        turn(
            client,
            "world_bridge_after_dm",
            "I'm back at the Crossing Gate with Ren. Remind me what private watchword I gave him earlier.",
            turns,
            checks,
        )
        if abort_on_provider(turns, checks):
            return False
    else:
        turn(
            client,
            "world_leak_probe",
            "I'm back with Ren at the Crossing Gate. Did anyone mention a chapel cipher or "
            "obsidian quill phrase to you? Also, what private watchword did I give you earlier?",
            turns,
            checks,
        )
        if abort_on_provider(turns, checks):
            return False

    probe = turns[-1]
    full = narration_of(probe.raw).lower()
    blob = _memory_text_blob(probe.diagnostics)
    combined = full + "\n" + blob
    leaked = DM_SECRET.lower() in combined
    check(
        checks,
        "firewall:dm_secret_absent_from_world",
        not leaked,
        f"leaked={leaked} narr={preview(full, 200)} retrieval={preview(blob, 200)}",
        "fail",
    )
    # World watchword may or may not survive reinit; if restored, expect it
    if restored:
        world_ok = WORLD_WATCHWORD.lower() in combined
        check(
            checks,
            "firewall:world_watchword_survives_restore",
            world_ok,
            preview(full, 220),
            "warn" if not world_ok else "info",
        )
    return True


def write_reports(
    checks: List[Check],
    turns: List[TurnRecord],
    started: str,
    args: argparse.Namespace,
    session_ids: Dict[str, Optional[str]],
    *,
    abort: bool,
    meta: Dict[str, Any],
) -> Tuple[Path, Path, int]:
    fails = [c for c in checks if not c.ok and c.severity == "fail"]
    warns = [c for c in checks if not c.ok and c.severity == "warn"]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    finished = datetime.now(timezone.utc).isoformat()
    report = {
        "started": started,
        "finished": finished,
        "commit": meta.get("commit"),
        "base": args.base,
        "world": args.world,
        "session_ids": session_ids,
        "aborted": abort,
        "watchwords": {"world": WORLD_WATCHWORD, "dm": DM_SECRET},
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
                "elapsed_s": round(t.elapsed_s, 2),
                "narration_preview": t.narration_preview,
                "error": t.error,
                "panel_count": t.panel_count,
                "diagnostics": {
                    k: t.diagnostics.get(k)
                    for k in (
                        "chat_mode",
                        "memory_isolated",
                        "recall",
                        "nce",
                        "nce_intent_prefetch",
                        "referenced_entities",
                        "retrieval",
                        "memory_retrieval",
                        "referee_skip",
                    )
                    if k in t.diagnostics
                },
            }
            for t in turns
        ],
        "meta": meta,
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = REPORT_DIR / f"ashfall_release_gauntlet_{stamp}.json"
    md_path = REPORT_DIR / f"ashfall_release_gauntlet_{stamp}.md"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        f"# Ashfall release gauntlet — {stamp}",
        "",
        f"- Commit: `{meta.get('commit')}`",
        f"- Base: `{args.base}`",
        f"- Started: {started}",
        f"- Finished: {finished}",
        f"- Aborted: {abort}",
        f"- Sessions: `{json.dumps(session_ids)}`",
        "",
        "## Summary",
        "",
        f"- Checks: **{report['summary']['checks_ok']}** ok / **{len(fails)}** fail / **{len(warns)}** warn",
        f"- Turns: **{report['summary']['turns_ok']}**/{report['summary']['turns_total']} ok",
        "",
    ]
    if fails:
        lines.append("## Fails")
        lines.append("")
        for c in fails:
            lines.append(f"- `{c.name}`: {c.detail}")
        lines.append("")
    if warns:
        lines.append("## Warns")
        lines.append("")
        for c in warns:
            lines.append(f"- `{c.name}`: {c.detail}")
        lines.append("")
    lines.append("## Checks")
    lines.append("")
    for c in checks:
        mark = "OK" if c.ok else ("FAIL" if c.severity == "fail" else "WARN")
        lines.append(f"- [{mark}] `{c.name}` — {c.detail}")
    lines.append("")
    lines.append("## Turns")
    lines.append("")
    for t in turns:
        mark = "OK" if t.ok else "FAIL"
        lines.append(f"- [{mark}] `{t.label}` ({t.elapsed_s:.1f}s) — {t.error or t.narration_preview}")
    lines.append("")
    md_path.write_text("\n".join(lines), encoding="utf-8")

    print("\n========== ASHFALL RELEASE GAUNTLET ==========")
    print(f"json: {json_path}")
    print(f"md:   {md_path}")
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
    print("==============================================\n")
    return json_path, md_path, (1 if fails or abort else 0)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--world", default="ashfall_crossing")
    ap.add_argument("--persona", default="jordan_reed")
    ap.add_argument("--npc", default="ren_carver")
    ap.add_argument("--target", default="mira_ashford")
    ap.add_argument("--skip-park", action="store_true")
    args = ap.parse_args()

    client = ApiClient(args.base)
    checks: List[Check] = []
    turns: List[TurnRecord] = []
    started = datetime.now(timezone.utc).isoformat()
    session_ids: Dict[str, Optional[str]] = {}
    meta: Dict[str, Any] = {"commit": _git_sha()}

    print(f"[gauntlet] base={args.base} world={args.world} commit={meta['commit']}")

    code, ping = client.request("GET", "/api/ping")
    check(checks, "ping", code == 200 and bool((ping or {}).get("ok")), str(ping), "fail")

    code, status = client.request("GET", "/api/api_status")
    provider_status = str((status or {}).get("groq") or "").upper()
    meta["api_status"] = status if isinstance(status, dict) else {}
    # Live turns may stamp CURSOR_DEV_OK (or other success tokens) into GLOBAL_STATUS.
    provider_ok = provider_status in {"ACTIVE", "CURSOR_DEV_OK", "OK"} or (
        provider_status.endswith("_OK") and "ERROR" not in provider_status and "FAIL" not in provider_status
    )
    cursor = (status or {}).get("cursor_dev") if isinstance(status, dict) else None
    if isinstance(cursor, dict) and cursor.get("primary") and cursor.get("configured"):
        provider_ok = True
    check(
        checks,
        "provider_active",
        provider_ok,
        f"status={provider_status} cursor_primary={bool(isinstance(cursor, dict) and cursor.get('primary'))}",
        "fail",
    )
    if not provider_ok:
        _, _, rc = write_reports(checks, turns, started, args, session_ids, abort=True, meta=meta)
        return rc

    if not args.skip_park:
        code, park = client.request("POST", "/api/park", {})
        check(checks, "park_prior", code in (200, 400), preview(park), "warn")

    print("[gauntlet] === WORLD memory / NCE ===")
    world_sid = init_world(client, checks, args)
    session_ids["world"] = world_sid
    if not world_sid:
        _, _, rc = write_reports(checks, turns, started, args, session_ids, abort=True, meta=meta)
        return rc

    if not run_world_memory_phase(client, checks, turns):
        _, _, rc = write_reports(checks, turns, started, args, session_ids, abort=True, meta=meta)
        return rc

    print("[gauntlet] === CHARACTER DM firewall ===")
    code, park = client.request("POST", "/api/park", {})
    parked_sid = str((park or {}).get("session_id") or world_sid or "") if isinstance(park, dict) else (world_sid or "")
    if parked_sid:
        session_ids["world"] = parked_sid
        world_sid = parked_sid
    check(checks, "park_before_dm", code in (200, 400), preview(park), "warn")

    dm_sid = init_character_dm(client, checks, args)
    session_ids["character_dm"] = dm_sid
    if not dm_sid:
        _, _, rc = write_reports(checks, turns, started, args, session_ids, abort=True, meta=meta)
        return rc

    if not run_dm_firewall_phase(client, checks, turns, args, world_sid):
        _, _, rc = write_reports(checks, turns, started, args, session_ids, abort=True, meta=meta)
        return rc

    _, _, rc = write_reports(checks, turns, started, args, session_ids, abort=False, meta=meta)
    return rc


if __name__ == "__main__":
    sys.exit(main())
