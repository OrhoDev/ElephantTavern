"""Corpus harness for SillyTavern extensions.

Fetches SillyTavern built-in extensions plus third-party extensions from
SillyTavern-Content ``index.json`` into a temp directory (never vendored into
the repository), runs static gap analysis and Node/VM or browser evaluation,
and outputs a ranked telemetry/miss report.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.extensions.st_gap import StExtensionScanError, scan_extension_dir

CONTENT_INDEX_URL = (
    "https://raw.githubusercontent.com/SillyTavern/SillyTavern-Content/main/index.json"
)
ST_BUILTIN_NAMES = [
    "memory",
    "vectors",
    "regex",
    "quick-reply",
    "caption",
    "expressions",
    "token-counter",
    "translate",
    "tts",
    "attachments",
    "gallery",
    "assets",
    "connection-manager",
    "stable-diffusion",
]


def default_corpus_dir() -> Path:
    return Path(os.environ.get("TEMP") or tempfile.gettempdir()) / "et-st-corpus"


def fetch_content_index(timeout: int = 30) -> List[Dict[str, Any]]:
    req = urllib.request.Request(
        CONTENT_INDEX_URL,
        headers={"User-Agent": "ElephantTavern-Corpus/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    return [
        row
        for row in (data if isinstance(data, list) else [])
        if isinstance(row, dict)
        and row.get("type") == "extension"
        and str(row.get("url") or "").startswith("https://github.com/")
    ]


def ensure_st_repo(work_dir: Path) -> Path:
    """Shallow-clone SillyTavern release branch once in temp so built-ins and public/ exist."""
    st_dir = work_dir / "_SillyTavern"
    if (st_dir / "public" / "script.js").is_file():
        return st_dir
    work_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "git",
            "clone",
            "--depth",
            "1",
            "--branch",
            "release",
            "https://github.com/SillyTavern/SillyTavern.git",
            str(st_dir),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return st_dir


def clone_third_party(entries: List[Dict[str, Any]], dest_root: Path, limit: int) -> List[Path]:
    dest_root.mkdir(parents=True, exist_ok=True)
    cloned: List[Path] = []
    for row in entries:
        if len(cloned) >= limit:
            break
        ext_id = str(row.get("id") or "").strip()
        url = str(row.get("url") or "").strip()
        if not ext_id or not url:
            continue
        target = dest_root / ext_id
        if (target / "manifest.json").is_file():
            cloned.append(target)
            continue
        if target.exists():
            continue
        try:
            subprocess.run(
                ["git", "clone", "--depth", "1", url, str(target)],
                check=True,
                timeout=45,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            continue
        if (target / "manifest.json").is_file():
            cloned.append(target)
    return cloned


def collect_extension_dirs(work_dir: Path, limit: int = 40) -> List[Path]:
    st_repo = ensure_st_repo(work_dir)
    builtin_root = st_repo / "public" / "scripts" / "extensions"
    dirs: List[Path] = []
    for name in ST_BUILTIN_NAMES:
        cand = builtin_root / name
        if (cand / "manifest.json").is_file():
            dirs.append(cand)
    remaining = max(0, limit - len(dirs))
    if remaining > 0:
        entries = fetch_content_index()
        tp_dirs = clone_third_party(entries, work_dir / "third-party", remaining)
        dirs.extend(tp_dirs)
    return dirs[:limit]


def evaluate_in_node_harness(ext_dirs: List[Path]) -> Dict[str, Dict[str, Any]]:
    """Run the Node module-link + init + turn-event harness across extensions."""
    runner_js = ROOT / "scripts" / "st_ext_corpus_runner.mjs"
    if not runner_js.is_file():
        return {}
    payload = {"extensions": [str(p) for p in ext_dirs], "publicRoot": str(ROOT / "frontend" / "public")}
    try:
        proc = subprocess.run(
            ["node", str(runner_js)],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            timeout=180,
            cwd=str(ROOT / "frontend"),
        )
        if proc.returncode != 0:
            sys.stderr.write(f"node runner failed rc={proc.returncode}: {proc.stderr[:600]}\n")
            return {}
        return json.loads(proc.stdout or "{}")
    except Exception as ex:
        sys.stderr.write(f"node runner exception: {ex} stdout={proc.stdout[:300]!r} stderr={proc.stderr[:300]!r}\n")
        return {}


def run_corpus(work_dir: Optional[Path] = None, limit: int = 40) -> Dict[str, Any]:
    base = work_dir or default_corpus_dir()
    ext_dirs = collect_extension_dirs(base, limit=limit)
    runtime_results = evaluate_in_node_harness(ext_dirs)

    items: List[Dict[str, Any]] = []
    missing_counter: Counter[str] = Counter()
    telemetry_counter: Counter[str] = Counter()
    load_ok = 0
    init_ok = 0
    play_ok = 0
    out_of_scope = 0

    for ext_dir in ext_dirs:
        try:
            scan = scan_extension_dir(str(ext_dir))
        except StExtensionScanError as ex:
            items.append({"name": ext_dir.name, "path": str(ext_dir), "error": str(ex)})
            continue

        manifest = {}
        try:
            manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8", errors="replace"))
        except Exception:
            manifest = {}

        requires = manifest.get("requires") if isinstance(manifest, dict) else None
        has_ledger_gap = any(m.get("kind") == "ledger" for m in scan.get("missing", []))
        scope_status = "in_scope"
        if requires:
            scope_status = "out_of_scope_server_plugin"
            out_of_scope += 1

        for m in scan.get("missing", []):
            key = f"{m.get('specifier')}::{m.get('export') or '*'}"
            missing_counter[key] += 1

        rt = runtime_results.get(str(ext_dir)) or runtime_results.get(ext_dir.name) or {}
        linked = bool(rt.get("load")) if rt else False
        inited = bool(rt.get("init")) if rt else False
        effect = bool(rt.get("play_effect", False))
        for miss_name, count in (rt.get("telemetry_misses") or {}).items():
            telemetry_counter[miss_name] += int(count or 1)

        if scope_status == "in_scope":
            if linked:
                load_ok += 1
            if inited:
                init_ok += 1
            if effect:
                play_ok += 1

        items.append(
            {
                "name": ext_dir.name,
                "path": str(ext_dir),
                "scope": scope_status,
                "has_ledger_imports": has_ledger_gap,
                "resolved_count": len(scan.get("resolved", [])),
                "missing_count": len(scan.get("missing", [])),
                "load": linked,
                "init": inited,
                "play_effect": effect,
                "work": rt.get("work") or [],
                "effects": rt.get("effects") or [],
                "init_error": rt.get("error") or "",
            }
        )

    in_scope_total = max(1, len(items) - out_of_scope)
    report = {
        "total_extensions": len(items),
        "in_scope_extensions": len(items) - out_of_scope,
        "out_of_scope_extensions": out_of_scope,
        "scores": {
            "load": load_ok,
            "init": init_ok,
            "play_effect": play_ok,
            "load_pct": round(100.0 * load_ok / in_scope_total, 1),
            "init_pct": round(100.0 * init_ok / in_scope_total, 1),
            "play_effect_pct": round(100.0 * play_ok / in_scope_total, 1),
        },
        "ranked_static_missing": [
            {"target": k, "count": v} for k, v in missing_counter.most_common(30)
        ],
        "ranked_runtime_telemetry_misses": [
            {"target": k, "count": v} for k, v in telemetry_counter.most_common(30)
        ],
        "extensions": items,
    }
    out_file = base / "corpus_report.json"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run SillyTavern extension corpus harness.")
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--work-dir", type=str, default="")
    args = parser.parse_args()
    work_dir = Path(args.work_dir) if args.work_dir else None
    report = run_corpus(work_dir=work_dir, limit=args.limit)
    print(json.dumps(report["scores"], indent=2))
    print("Top static misses:", report["ranked_static_missing"][:10])
    print("Top runtime misses:", report["ranked_runtime_telemetry_misses"][:10])
    for ext in report["extensions"]:
        print(
            f"  {ext['name']:32s} load={int(bool(ext.get('load')))} "
            f"init={int(bool(ext.get('init')))} did={int(bool(ext.get('play_effect')))} "
            f"work={ext.get('work')} err={ext.get('init_error')}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
