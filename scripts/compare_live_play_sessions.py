#!/usr/bin/env python3
"""Compare two live_play_session JSON reports (scene trail + location winners)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]


def load_report(path: Path) -> Dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"not a dict: {path}")
    return data


def scene_table(trail: List[dict]) -> str:
    lines = ["| Turn | Label | Scene | Loc winner | Label |", "| --- | --- | --- | --- | --- |"]
    for row in trail:
        lines.append(
            f"| {row.get('n')} | `{row.get('label')}` | {row.get('scene')!r} | "
            f"{row.get('winner_source')!r} | {row.get('winner_label')!r} |"
        )
    return "\n".join(lines)


def key_moments(trail: List[dict], labels: List[str]) -> List[dict]:
    by_label = {str(r.get("label")): r for r in trail}
    return [by_label[l] for l in labels if l in by_label]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("reports", nargs="*", help="JSON paths (2+) or empty to use latest in logs/")
    ap.add_argument("--out", default="", help="Write markdown comparison path")
    args = ap.parse_args()

    paths: List[Path] = [Path(p) for p in args.reports]
    if not paths:
        logs = ROOT / "logs"
        if not logs.is_dir():
            print("No logs/ and no paths given", file=sys.stderr)
            return 2
        paths = sorted(logs.glob("live_play_session_*.json"), key=lambda p: p.stat().st_mtime)
        if len(paths) < 2:
            print(f"Need 2+ reports in logs/, found {len(paths)}", file=sys.stderr)
            return 2
        paths = paths[-2:]

    reports = [load_report(p) for p in paths]
    lines = ["# Live play comparison", ""]
    for p, rep in zip(paths, reports):
        prof = rep.get("profile") or p.stem
        notes = rep.get("notes") or {}
        lines.append(f"## {prof} (`{p.name}`)")
        lines.append("")
        lines.append(
            f"- Turns ok: **{notes.get('turns_ok')}** / {notes.get('turns_total')}"
        )
        lines.append(f"- Session: `{rep.get('session_id')}`")
        lines.append("")
        trail = rep.get("scene_trail") or []
        lines.append(scene_table(trail))
        lines.append("")

    std = next((r for r, p in zip(reports, paths) if r.get("profile") == "standard"), reports[0])
    std_trail = std.get("scene_trail") or []
    moments = key_moments(
        std_trail,
        ["travel_start", "on_the_road", "market_arrive", "callback_soft"],
    )
    if moments:
        lines.append("## Standard arc — location checkpoints (post-unify run)")
        lines.append("")
        for m in moments:
            lines.append(
                f"- **{m.get('label')}** (turn {m.get('n')}): scene={m.get('scene')!r}, "
                f"winner={m.get('winner_source')!r} -> {m.get('winner_label')!r}"
            )
        lines.append("")
        travel = next((m for m in moments if m.get("label") == "travel_start"), None)
        if travel:
            ok = "Ember" in str(travel.get("scene") or "") or travel.get("winner_label")
            lines.append(
                f"- Travel-start HUD moved toward market: **{bool(ok)}** "
                f"(scene={travel.get('scene')!r}, winner={travel.get('winner_label')!r})"
            )
        lines.append("")

    text = "\n".join(lines)
    print(text)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
        print(f"\nWrote {out_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
