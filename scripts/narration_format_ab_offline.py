#!/usr/bin/env python3
"""Score offline raw samples (no LLM) for tagged vs screenplay arms."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "tests" / "fixtures" / "narration_ab" / "offline_samples.json"
ROSTER = [{"name": "Kim Pine"}, {"name": "Jack Doyle", "is_player": True}]


def main() -> int:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from engine.narration_panels.format_metrics import compute_format_scorecard

    data = json.loads(SAMPLES.read_text(encoding="utf-8"))
    rows = []
    for sample in data.get("samples") or []:
        sid = str(sample.get("id") or "")
        raw = str(sample.get("raw") or "")
        expect = bool(sample.get("expect_dialogue", True))
        row = {"id": sid, "tagged": {}, "screenplay": {}}
        for arm in ("tagged", "screenplay"):
            row[arm] = compute_format_scorecard(arm, raw, ROSTER, expect_dialogue=expect)
        rows.append(row)

    out_dir = ROOT / "logs" / "narration_ab"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "offline_scorecard.json"
    out_path.write_text(json.dumps({"samples": rows}, indent=2), encoding="utf-8")
    print(f"Wrote {out_path}")
    for row in rows:
        t = row["tagged"]
        s = row["screenplay"]
        print(
            f"{row['id']}: tagged format_ok={t.get('format_ok')} | "
            f"screenplay format_ok={s.get('format_ok')} "
            f"(bleed={s.get('dialogue_bleed_panels')}, leak={t.get('leaked_roster_tags')})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
