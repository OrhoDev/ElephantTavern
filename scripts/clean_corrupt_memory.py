#!/usr/bin/env python3
"""
Remove analyst placeholder leaks from the memory graph.

Deletes rows where entity names or event text still contain template literals
such as TargetNPC or Player (from few-shot prompt leakage).

Usage:
  python scripts/clean_corrupt_memory.py
  python scripts/clean_corrupt_memory.py --db saves/engine.db --dry-run
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "saves" / "engine.db"

PLACEHOLDER_NAMES = ("TargetNPC", "Player", "targetnpc", "player")


def _count(cur: sqlite3.Cursor, sql: str, params: tuple = ()) -> int:
    row = cur.execute(sql, params).fetchone()
    return int(row[0]) if row else 0


def clean(db_path: Path, *, dry_run: bool = False) -> int:
    if not db_path.is_file():
        print(f"Database not found: {db_path}", file=sys.stderr)
        return 1

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    rel_sql = """
        SELECT r.id
        FROM relations r
        LEFT JOIN entities s ON s.id = r.subject_id
        LEFT JOIN entities o ON o.id = r.object_id
        WHERE (
            s.name IN ('TargetNPC', 'Player')
            OR o.name IN ('TargetNPC', 'Player')
            OR IFNULL(r.memo, '') LIKE '%TargetNPC%'
            OR IFNULL(r.memo, '') LIKE '%Player%'
        )
    """
    event_sql = """
        SELECT id FROM events
        WHERE IFNULL(content, '') LIKE '%TargetNPC%'
           OR IFNULL(content, '') LIKE '%Player%'
           OR IFNULL(extractions_json, '') LIKE '%TargetNPC%'
           OR IFNULL(extractions_json, '') LIKE '%"Player"%'
    """

    rel_ids = [row["id"] for row in cur.execute(rel_sql).fetchall()]
    event_ids = [row["id"] for row in cur.execute(event_sql).fetchall()]

    print(f"DB: {db_path}")
    print(f"Relations to delete: {len(rel_ids)}")
    print(f"Events to delete: {len(event_ids)}")

    if dry_run:
        print("Dry run — no rows deleted.")
        conn.close()
        return 0

    if rel_ids:
        cur.executemany("DELETE FROM relations WHERE id = ?", [(i,) for i in rel_ids])
    if event_ids:
        cur.executemany("DELETE FROM events WHERE id = ?", [(i,) for i in event_ids])
        try:
            cur.execute(
                "DELETE FROM events_fts WHERE rowid IN ({})".format(
                    ",".join("?" for _ in event_ids)
                ),
                event_ids,
            )
        except sqlite3.Error:
            pass

    conn.commit()
    conn.close()
    print("Cleanup complete.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="Path to engine.db")
    parser.add_argument("--dry-run", action="store_true", help="Report counts only")
    args = parser.parse_args()
    return clean(args.db, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
