#!/usr/bin/env python3
"""Poll GET /api/session/live and print analyst / world-state catch-up status.

Use while the API server is running and you are playing in the browser (or via curl).

Examples:
  python scripts/analyst_live_watch.py
  python scripts/analyst_live_watch.py --once
  python scripts/analyst_live_watch.py --base http://127.0.0.1:8000 --interval 1.5
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request


def _fetch(base: str) -> dict:
    url = f"{base.rstrip('/')}/api/session/live"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _format_payload(data: dict) -> str:
    analyst = data.get("analyst") if isinstance(data.get("analyst"), dict) else {}
    pending = bool(data.get("pending_analyst"))
    turn = data.get("turn_count")
    scene = data.get("scene") or "?"
    status = analyst.get("status") or "none"
    merged = analyst.get("deferred_state_merged")
    lines = analyst.get("summary_lines") or []
    bits = [
        f"turn={turn} scene={scene!r}",
        f"pending_analyst={pending}",
        f"analyst_status={status}",
        f"deferred_merged={merged}",
    ]
    if lines:
        bits.append("summary:")
        for line in lines[:8]:
            bits.append(f"  · {line}")
    elif not pending and status in ("success", "skipped", "none"):
        bits.append("summary: (no committed extractions this turn)")
    return "\n".join(bits)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://127.0.0.1:8000", help="API origin")
    parser.add_argument("--interval", type=float, default=2.0, help="Seconds between polls")
    parser.add_argument("--once", action="store_true", help="Single fetch then exit")
    args = parser.parse_args()

    last_pending: bool | None = None
    while True:
        try:
            data = _fetch(args.base)
        except urllib.error.HTTPError as ex:
            body = ex.read().decode("utf-8", errors="replace")
            print(f"HTTP {ex.code}: {body[:400]}", file=sys.stderr)
            return 1
        except urllib.error.URLError as ex:
            print(f"Request failed: {ex.reason}", file=sys.stderr)
            return 1

        pending = bool(data.get("pending_analyst"))
        stamp = time.strftime("%H:%M:%S")
        if args.once or pending != last_pending or pending:
            print(f"[{stamp}]\n{_format_payload(data)}\n")
        last_pending = pending

        if args.once:
            return 0
        time.sleep(max(0.25, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
