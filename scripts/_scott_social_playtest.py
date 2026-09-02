"""Scott Pilgrim social + combat smoke against a live API (single GAME_SESSION)."""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple

BASE = "http://127.0.0.1:8000"


def req(method: str, path: str, body: Optional[dict] = None, timeout: float = 240.0) -> Tuple[int, Any]:
    url = f"{BASE}{path}"
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as ex:
        raw = ex.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw) if raw else {"detail": str(ex)}
        except json.JSONDecodeError:
            payload = {"detail": raw or str(ex)}
        return int(ex.code), payload


def narr(data: dict) -> str:
    if data.get("narration_text"):
        return str(data["narration_text"])
    panels = data.get("panels") or []
    chunks = []
    for p in panels:
        if isinstance(p, dict):
            for k in ("text", "content", "narration"):
                if p.get(k):
                    chunks.append(str(p[k]))
                    break
    return "\n".join(chunks) or str(data.get("error") or data.get("detail") or "")


def wait_analyst(max_wait: float = 90.0) -> None:
    deadline = time.time() + max_wait
    while time.time() < deadline:
        code, live = req("GET", "/api/session/live")
        if code == 200 and not (live or {}).get("pending_analyst"):
            return
        time.sleep(1.0)


def turn(label: str, user_input: str) -> dict:
    print(f"\n=== {label} ===")
    print(">>", user_input[:160])
    code, data = req("POST", "/api/turn", {"user_input": user_input, "stream": False})
    ok = code == 200 and isinstance(data, dict) and not data.get("error")
    text = narr(data if isinstance(data, dict) else {})
    print("ok" if ok else "FAIL", f"HTTP {code}")
    print((text or str(data))[:500])
    if isinstance(data, dict):
        drafts = data.get("drafts") or []
        diag = {}
        if drafts and isinstance(drafts[0], dict):
            diag = drafts[0].get("diagnostics") or {}
        else:
            diag = data.get("diagnostics") or {}
        warns = data.get("system_messages") or data.get("warnings") or []
        if warns:
            print("warnings:", warns)
        if diag:
            nce = diag.get("nce") or {}
            print("nce:", {k: nce.get(k) for k in ("reason", "selected", "hits") if k in nce} or nce)
    if ok:
        wait_analyst()
    return data if isinstance(data, dict) else {}


def main() -> int:
    cast = [
        "scott_pilgrim",
        "ramona_flowers",
        "knives_chau",
        "wallace_wells",
        "matthew_patel",
    ]
    init_body = {
        "world": "scott_pilgrim",
        "mode": "api",
        "characters": cast,
        "user_character": "scott_pilgrim",
        "persona_id": "scott_pilgrim",
        "scene": "Scott and Wallace's Apartment",
        "session_label": "Scott social playtest",
        "play_profile": "simulation",
        "starting_scenario": (
            "House party leftovers clutter the apartment. Knives is on the couch pretending "
            "not to care. Ramona leans on her suitcase. Wallace judges from the kitchen. "
            "A League challenge rumor is already circulating."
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
    code, init = req("POST", "/api/init", init_body)
    print("init", code, {k: init.get(k) for k in ("session_id", "error", "detail") if isinstance(init, dict)})
    if code != 200 or (isinstance(init, dict) and init.get("error")):
        print(init)
        return 1

    fails = 0
    social = turn(
        "social_pressure",
        "I look at Ramona, then Knives, and admit I dated Knives while chasing Ramona. "
        "I ask Wallace if he already knew. I want the relationship fallout, not a fight yet.",
    )
    if social.get("error"):
        fails += 1

    lore = turn(
        "lore_keyword",
        "I ask Ramona whether subspace and The Glow are actually real in this city, "
        "and what the League of Evil Exes expects from me tonight.",
    )
    if lore.get("error"):
        fails += 1

    combat = turn(
        "named_technique",
        "Matthew Patel crashes the apartment yelling about being the first evil ex. "
        "I use Bass Solo Assault on Matthew Patel.",
    )
    if combat.get("error"):
        fails += 1

    inv = turn("inventory", "/inv")
    if inv.get("error") and "ACCESS" in str(inv.get("error") or "").upper():
        fails += 1

    fake = turn(
        "fake_technique_warn",
        "I try Crushing Fist of Destiny on Matthew Patel.",
    )
    # Soft warn path should not hard-fail the turn
    if fake.get("error") and "ACCESS DENIED" in str(fake.get("error") or ""):
        fails += 1
        print("BLOCKER: hard ACCESS DENIED on unknown technique")

    print("\n=== RESULT ===")
    print("fails", fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
