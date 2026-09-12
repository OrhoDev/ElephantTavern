#!/usr/bin/env python3
"""Render an optional SVG summary from an Ashfall gauntlet JSON report.

Maintainer / lab-notes artifact only. Not product README bait. See
``docs/architecture/ASHFALL_GAUNTLET.md``.

Usage:
  python scripts/render_gauntlet_scorecard.py
  python scripts/render_gauntlet_scorecard.py --input logs/ashfall_release_gauntlet_....json
  python scripts/render_gauntlet_scorecard.py --input docs/media/gauntlet-sample.json

Default input is the newest ``logs/ashfall_release_gauntlet_*.json``.
Default output is ``docs/media/gauntlet-scorecard.svg``.
"""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "logs"
DEFAULT_OUT = ROOT / "docs" / "media" / "gauntlet-scorecard.svg"
SAMPLE_IN = ROOT / "docs" / "media" / "gauntlet-sample.json"

# Site tokens (frontend/src/index.css :root) — keep SVG self-contained for GitHub.
BG = "#141416"
SURFACE = "#1C1C1E"
SURFACE_2 = "#232326"
BORDER = "#2A2A2E"
BORDER_ACTIVE = "#3F3F46"
TEXT = "#E4E4E7"
TEXT_SEC = "#A1A1AA"
TEXT_MUTED = "#71717A"
OK = "#E4E4E7"
FAIL = "#c9a0a0"
WARN = "#A1A1AA"
TUSK = "#C8B9A0"  # cream from the elephant mark — sole warm brand note

FONT_UI = "Inter, system-ui, sans-serif"
FONT_MONO = "'JetBrains Mono', ui-monospace, Consolas, monospace"


def latest_report(directory: Path) -> Optional[Path]:
    files = sorted(directory.glob("ashfall_release_gauntlet_*.json"), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


def load_report(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _esc(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


def _mark_svg(x: float, y: float, size: float = 22) -> str:
    """Tiny low-poly elephant head echoing public/icon.png (grey + cream tusks)."""
    s = size / 32
    def p(px: float, py: float) -> str:
        return f"{x + px * s:.1f},{y + py * s:.1f}"

    return f"""  <g aria-hidden="true">
    <polygon points="{p(4,10)} {p(10,4)} {p(16,8)} {p(16,18)} {p(10,22)} {p(4,18)}" fill="#6B6B70"/>
    <polygon points="{p(28,10)} {p(22,4)} {p(16,8)} {p(16,18)} {p(22,22)} {p(28,18)}" fill="#6B6B70"/>
    <polygon points="{p(10,4)} {p(22,4)} {p(22,20)} {p(16,26)} {p(10,20)}" fill="#8A8A90"/>
    <polygon points="{p(12,8)} {p(20,8)} {p(20,18)} {p(16,22)} {p(12,18)}" fill="#9C9CA2"/>
    <rect x="{x + 13 * s:.1f}" y="{y + 11 * s:.1f}" width="{2.2 * s:.1f}" height="{2.2 * s:.1f}" fill="{BG}"/>
    <rect x="{x + 17 * s:.1f}" y="{y + 11 * s:.1f}" width="{2.2 * s:.1f}" height="{2.2 * s:.1f}" fill="{BG}"/>
    <polygon points="{p(14,20)} {p(15.5,28)} {p(16.5,28)} {p(18,20)}" fill="#7A7A80"/>
    <polygon points="{p(12,20)} {p(11,27)} {p(13.5,21)}" fill="{TUSK}"/>
    <polygon points="{p(20,20)} {p(21,27)} {p(18.5,21)}" fill="{TUSK}"/>
  </g>"""


def render_scorecard(report: Dict[str, Any], *, source_name: str = "") -> str:
    summary = report.get("summary") or {}
    ok = int(summary.get("checks_ok") or 0)
    fail = int(summary.get("checks_fail") or 0)
    warn = int(summary.get("checks_warn") or 0)
    turns_ok = int(summary.get("turns_ok") or 0)
    turns_total = int(summary.get("turns_total") or 0)
    commit = str(report.get("commit") or (report.get("meta") or {}).get("commit") or "")[:12]
    checks: List[Dict[str, Any]] = list(report.get("checks") or [])

    featured = []
    for row in checks:
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        featured.append(row)
        if len(featured) >= 8:
            break

    # Layout: header → count tiles → check list → footer
    list_top = 168
    rows_svg: List[str] = []
    y = list_top
    for row in featured:
        name = _esc(row.get("name") or "")
        if row.get("ok"):
            mark = "ok"
            fill = OK
            chip_bg = SURFACE_2
            chip_border = BORDER_ACTIVE
        elif str(row.get("severity") or "") == "warn":
            mark = "warn"
            fill = WARN
            chip_bg = SURFACE_2
            chip_border = BORDER_ACTIVE
        else:
            mark = "fail"
            fill = FAIL
            chip_bg = "rgba(201,160,160,0.10)"
            chip_border = FAIL
        rows_svg.append(
            f'  <rect x="28" y="{y - 14}" width="584" height="28" rx="4" fill="{SURFACE_2}" stroke="{BORDER}"/>\n'
            f'  <rect x="36" y="{y - 8}" width="44" height="16" rx="3" fill="{chip_bg}" stroke="{chip_border}"/>\n'
            f'  <text x="58" y="{y + 3}" text-anchor="middle" fill="{fill}" '
            f'font-family="{FONT_MONO}" font-size="10">{mark}</text>\n'
            f'  <text x="92" y="{y + 3}" fill="{TEXT}" font-family="{FONT_MONO}" font-size="12">{name}</text>'
        )
        y += 34

    more = len(checks) - len(featured)
    extra = ""
    if more > 0:
        extra = (
            f'  <text x="36" y="{y + 4}" fill="{TEXT_MUTED}" font-family="{FONT_UI}" '
            f'font-size="12">+{more} more checks</text>\n'
        )
        y += 28

    height = max(320, y + 40)
    footer = f"{turns_ok}/{turns_total} turns ok"
    if commit:
        footer += f"  ·  {commit}"
    if source_name:
        footer += f"  ·  {_esc(source_name)}"

    def count_tile(cx: int, value: int, label: str, color: str) -> str:
        return (
            f'  <rect x="{cx}" y="88" width="112" height="56" rx="4" fill="{SURFACE_2}" stroke="{BORDER}"/>\n'
            f'  <text x="{cx + 56}" y="118" text-anchor="middle" fill="{color}" '
            f'font-family="{FONT_UI}" font-size="26" font-weight="600">{value}</text>\n'
            f'  <text x="{cx + 56}" y="134" text-anchor="middle" fill="{TEXT_MUTED}" '
            f'font-family="{FONT_UI}" font-size="11">{label}</text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="640" height="{height}" viewBox="0 0 640 {height}" role="img" aria-label="Ashfall gauntlet scorecard">
  <rect width="640" height="{height}" fill="{BG}"/>
  <rect x="12" y="12" width="616" height="{height - 24}" rx="8" fill="{SURFACE}" stroke="{BORDER}"/>
{_mark_svg(28, 28, 26)}
  <text x="62" y="40" fill="{TEXT}" font-family="{FONT_UI}" font-size="15" font-weight="600">ElephantTavern</text>
  <text x="62" y="58" fill="{TEXT_MUTED}" font-family="{FONT_UI}" font-size="12">Ashfall release gauntlet</text>
  <text x="612" y="48" text-anchor="end" fill="{TUSK}" font-family="{FONT_MONO}" font-size="10">memory · lore · dm</text>
{count_tile(28, ok, "ok", OK)}
{count_tile(156, fail, "fail", FAIL)}
{count_tile(284, warn, "warn", WARN)}
  <text x="420" y="112" fill="{TEXT_SEC}" font-family="{FONT_UI}" font-size="12">Live API probe</text>
  <text x="420" y="130" fill="{TEXT_MUTED}" font-family="{FONT_UI}" font-size="11">SQLite truth · retrieval lanes</text>
{chr(10).join(rows_svg)}
{extra}  <text x="28" y="{height - 28}" fill="{TEXT_MUTED}" font-family="{FONT_MONO}" font-size="11">{_esc(footer)}</text>
</svg>
"""


def resolve_input(explicit: str) -> Path:
    if explicit:
        path = Path(explicit)
        if not path.is_absolute():
            path = ROOT / path
        if not path.is_file():
            raise SystemExit(f"No report at {path}")
        return path
    latest = latest_report(REPORT_DIR)
    if latest:
        return latest
    if SAMPLE_IN.is_file():
        return SAMPLE_IN
    raise SystemExit(
        "No gauntlet JSON found. Run scripts/ashfall_release_gauntlet.py, "
        "or pass --input docs/media/gauntlet-sample.json"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="", help="Gauntlet JSON path")
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUT),
        help="SVG output path (default: docs/media/gauntlet-scorecard.svg)",
    )
    args = parser.parse_args()
    src = resolve_input(args.input)
    report = load_report(src)
    out = Path(args.output)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_scorecard(report, source_name=src.name), encoding="utf-8")
    print(f"wrote {out} from {src}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
