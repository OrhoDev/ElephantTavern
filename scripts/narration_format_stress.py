#!/usr/bin/env python3
"""Multi-pass DeepSeek tagged-format stress: native </> rate + ship-path format_ok."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.narration_format_ab import (  # noqa: E402
    FIXTURES_PATH,
    _build_user_prompt,
    _fixture_roster,
    _load_fixtures,
    _system_for_variant,
    run_ab,
)

_BARE = re.compile(r"</\s*>")
_NAMED = re.compile(r"</\s*[^/>][^>]*>")
_BRACKETS = re.compile(r"^\[\[[^\]]+\]\]", re.M)
_SCREENPLAY = re.compile(
    r"^\s*(Kim Pine|Julie Powers|Scott Pilgrim|Ramona Flowers)\s*:\s*[\"“«]",
    re.M,
)
_OPEN = re.compile(
    r"<(Kim Pine|Julie Powers|Scott Pilgrim|Ramona Flowers|Jack Doyle)\b",
    re.I,
)
_ESCAPED = re.compile(r"&lt;/")


def _native_stats(raw: str, roster: List[dict]) -> Dict[str, Any]:
    from engine.narration_panels.tagged_prose import tagged_prose_to_segments
    from engine.narration_panels.tagged_prose_repair import repair_tagged_narrator_raw

    text = str(raw or "")
    segs, _ = tagged_prose_to_segments(text, active_roster=roster)
    dlg = sum(1 for s in segs if s.get("type") == "dialogue")
    repaired, rdiag = repair_tagged_narrator_raw(text, roster)
    segs2, _ = tagged_prose_to_segments(repaired, active_roster=roster)
    dlg2 = sum(1 for s in segs2 if s.get("type") == "dialogue")
    opens = len(_OPEN.findall(text))
    bare = len(_BARE.findall(text))
    named = len(_NAMED.findall(text))
    brackets = len(_BRACKETS.findall(text))
    screenplay = len(_SCREENPLAY.findall(text))
    escaped = len(_ESCAPED.findall(text))
    native = bool(opens and bare and not named and not brackets and not screenplay and not escaped and dlg > 0)
    return {
        "opens": opens,
        "bare_closes": bare,
        "named_closes": named,
        "brackets": brackets,
        "screenplay": screenplay,
        "escaped_closes": escaped,
        "dlg_raw": dlg,
        "dlg_repaired": dlg2,
        "repair_keys": sorted((rdiag or {}).keys()),
        "native_bare_ok": native,
    }


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--passes", type=int, default=3)
    parser.add_argument("--temperature", type=float, default=0.8)
    parser.add_argument("--max-tokens", type=int, default=900)
    parser.add_argument("--fixture", action="append", dest="fixtures")
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "logs" / "narration_ab" / "stress_deepseek_tagged.json",
    )
    args = parser.parse_args()

    from engine.keys import load_keys
    from engine.paths import ensure_data_layout

    ensure_data_layout()
    load_keys()

    meta = _load_fixtures(FIXTURES_PATH)
    all_rows: List[dict] = []
    for pass_i in range(1, max(1, args.passes) + 1):
        results = await run_ab(
            fixture_ids=args.fixtures,
            variants=["tagged"],
            temperature=args.temperature,
            max_tokens=args.max_tokens,
            dry_run=False,
        )
        for fr in results:
            vr = fr.variants["tagged"]
            row_meta = next(
                (r for r in (meta.get("fixtures") or []) if r.get("id") == fr.fixture_id),
                {},
            )
            roster = _fixture_roster(meta, row_meta)
            stats = _native_stats(vr.raw, roster)
            all_rows.append(
                {
                    "pass": pass_i,
                    "fixture_id": fr.fixture_id,
                    "label": fr.label,
                    "provider": vr.provider,
                    "model": vr.model,
                    "elapsed_s": vr.elapsed_s,
                    "format_ok": vr.format_ok,
                    "adopt_ok": vr.adopt_ok,
                    "dialogue_count": vr.dialogue_count,
                    "leaked_roster_tags": vr.leaked_roster_tags,
                    "raw": vr.raw,
                    **stats,
                }
            )
            flag = "NATIVE" if stats["native_bare_ok"] else "REPAIR/MISS"
            print(
                f"[pass {pass_i}] {fr.fixture_id}: format_ok={vr.format_ok} "
                f"{flag} opens={stats['opens']} bare={stats['bare_closes']} "
                f"named={stats['named_closes']} brackets={stats['brackets']} "
                f"dlg={stats['dlg_raw']}→{stats['dlg_repaired']}"
            )

    total = len(all_rows) or 1
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "passes": args.passes,
        "temperature": args.temperature,
        "runs": len(all_rows),
        "format_ok": sum(1 for r in all_rows if r["format_ok"]),
        "native_bare_ok": sum(1 for r in all_rows if r["native_bare_ok"]),
        "named_close_runs": sum(1 for r in all_rows if r["named_closes"]),
        "bracket_runs": sum(1 for r in all_rows if r["brackets"]),
        "screenplay_runs": sum(1 for r in all_rows if r["screenplay"]),
        "escaped_runs": sum(1 for r in all_rows if r["escaped_closes"]),
        "by_fixture": {},
    }
    by = Counter()
    by_ok = Counter()
    by_native = Counter()
    for r in all_rows:
        by[r["fixture_id"]] += 1
        if r["format_ok"]:
            by_ok[r["fixture_id"]] += 1
        if r["native_bare_ok"]:
            by_native[r["fixture_id"]] += 1
    summary["by_fixture"] = {
        fid: {
            "runs": by[fid],
            "format_ok": by_ok[fid],
            "native_bare_ok": by_native[fid],
        }
        for fid in sorted(by)
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({"summary": summary, "rows": all_rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    md = args.out.with_suffix(".md")
    lines = [
        f"# DeepSeek tagged stress — {summary['generated_at']}",
        "",
        f"Passes: {args.passes} · temp={args.temperature} · runs={summary['runs']}",
        "",
        f"- format_ok: **{summary['format_ok']}/{summary['runs']}**",
        f"- native `</>` (no named/brackets/screenplay): **{summary['native_bare_ok']}/{summary['runs']}**",
        f"- named-close runs: {summary['named_close_runs']}",
        f"- bracket runs: {summary['bracket_runs']}",
        f"- screenplay runs: {summary['screenplay_runs']}",
        f"- escaped-close runs: {summary['escaped_runs']}",
        "",
        "| Fixture | format_ok | native </> |",
        "|---------|-----------|------------|",
    ]
    for fid, cell in summary["by_fixture"].items():
        lines.append(
            f"| {fid} | {cell['format_ok']}/{cell['runs']} | {cell['native_bare_ok']}/{cell['runs']} |"
        )
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {args.out}")
    print(f"Wrote {md}")
    print(
        f"TOTAL format_ok={summary['format_ok']}/{summary['runs']} "
        f"native={summary['native_bare_ok']}/{summary['runs']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
