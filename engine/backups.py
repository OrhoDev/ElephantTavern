"""Daily copies of everything the player made, and the way back to them.

A backup is a plain folder, ``backups/<date>_<time>/``, laid out like the data folder.
Files that did not change since the backup before are hard links to it, so seven days of
a big world cost little more than one. API keys and phone pairings are never copied.

The stories file is copied through SQLite, which is safe while the app writes, and the
copy is checked before it counts. A damaged file never becomes a backup and never pushes
a good one out.

A restore is only written down here. ``apply_pending_restore`` does it at the next start,
before anything opens the stories file: Windows does not let an open file be replaced.
"""

from __future__ import annotations

import filecmp
import hashlib
import json
import logging
import os
import shutil
import sqlite3
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from engine.atomic_io import write_json_atomic
from engine.paths import data_root, resource_root

logger = logging.getLogger(__name__)

KEEP_AUTOMATIC = 7
FIRST_CHECK_S = 30
CHECK_EVERY_S = 3600
SPARE_BYTES = 500 * 1024 * 1024

DB_REL = "saves/engine.db"
FOLDERS = ("worlds", "library")
SETTINGS_FILES = (
    "elephantavern.json",
    "local_acceptance.json",
    "local_catalog.json",
    "local_openai_url.json",
    "tts_settings.json",
)
_AUTOMATIC = ("daily", "update")
_LOCK = threading.Lock()
# Not damage: a search index that is rebuilt from the stories, or a rule about a value.
_HARMLESS = ("inverted index", "fts5", "no such module", "null value in", "check constraint", "non-unique entry")


class BackupError(RuntimeError):
    """Why no backup was made. ``reason`` is damaged, space, missing or failed."""

    def __init__(self, reason: str, detail: str = "") -> None:
        self.reason = reason
        super().__init__(detail or reason)


def backups_dir() -> Path:
    return data_root() / "backups"


def _db_path() -> Path:
    return data_root() / DB_REL


def _state_path() -> Path:
    return backups_dir() / "state.json"


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _set_state(**changes: Any) -> Dict[str, Any]:
    state = {**_read_json(_state_path()), **changes}
    write_json_atomic(_state_path(), {k: v for k, v in state.items() if v is not None})
    return state


def _build_id() -> str:
    """Changes when another version of the app is started."""
    seen = hashlib.sha1()
    try:
        seen.update((resource_root() / "frontend" / "dist" / "index.html").read_bytes())
    except OSError:
        pass
    if getattr(sys, "frozen", False):
        info = os.stat(sys.executable)
        seen.update(f"{info.st_size}:{info.st_mtime_ns}".encode())
    return seen.hexdigest()[:12]


# --- the stories file ---------------------------------------------------------------


def _open_readonly(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=10)
    try:
        import sqlite_vec

        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
    except Exception:
        pass
    return conn


def _count_stories(conn: sqlite3.Connection) -> int:
    has = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'save_sessions'").fetchone()
    return int(conn.execute("SELECT COUNT(session_id) FROM save_sessions").fetchone()[0]) if has else 0


def _is_damage(exc: sqlite3.DatabaseError) -> bool:
    """A busy or locked file is not a damaged one."""
    text = str(exc).lower()
    return "malformed" in text or "not a database" in text or "corrupt" in text


def stories_problem() -> str:
    """``damaged``, ``missing`` or nothing. A quick look, not the full check a backup gets."""
    path = _db_path()
    if not path.is_file() or path.stat().st_size == 0:
        return "missing" if any(row.get("stories") for row in list_backups()) else ""
    conn = None
    try:
        conn = _open_readonly(path)
        if _count_stories(conn):
            conn.execute("SELECT session_id, metadata_json, updated_at FROM save_sessions").fetchall()
    except sqlite3.DatabaseError as exc:
        return "damaged" if _is_damage(exc) else ""
    finally:
        if conn is not None:
            conn.close()
    return ""


def _copy_stories(target: Path) -> int:
    """Copy the stories file as it is at this moment, check the copy, and count its stories."""
    target.parent.mkdir(parents=True, exist_ok=True)
    source = copy = None
    try:
        source = _open_readonly(_db_path())
        copy = sqlite3.connect(target)
        source.backup(copy)
        copy.execute("PRAGMA journal_mode=DELETE")
        copy.close()
        copy = _open_readonly(target)
        bad = [
            str(row[0]) for row in copy.execute("PRAGMA quick_check(20)")
            if row[0] != "ok" and not any(word in str(row[0]).lower() for word in _HARMLESS)
        ]
        if bad:
            raise BackupError("damaged", bad[0][:300])
        return _count_stories(copy)
    except sqlite3.DatabaseError as exc:
        reason = "damaged" if _is_damage(exc) else "space" if "disk is full" in str(exc) else "failed"
        raise BackupError(reason, str(exc)) from exc
    finally:
        for conn in (source, copy):
            if conn is not None:
                conn.close()


# --- making one ---------------------------------------------------------------------


def _files() -> Iterator[Path]:
    """Everything beside the stories file, relative to the data folder."""
    root = data_root()
    for name in SETTINGS_FILES:
        if (root / name).is_file():
            yield Path(name)
    for folder in FOLDERS:
        for where, _dirs, names in os.walk(root / folder):
            for name in names:
                yield (Path(where) / name).relative_to(root)


def _same_file(live: Path, kept: Path) -> bool:
    try:
        a, b = live.stat(), kept.stat()
    except OSError:
        return False
    return a.st_size == b.st_size and a.st_mtime_ns == b.st_mtime_ns


def _link_or_copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def _new_id() -> str:
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    name, n = stamp, 2
    while (backups_dir() / name).exists():
        name, n = f"{stamp}-{n}", n + 1
    return name


def _remove(folder: Path) -> None:
    """Gone from the list first, so a delete that is cut short leaves no half backup in it."""
    try:
        (folder / "backup.json").unlink(missing_ok=True)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def make_backup(kind: str = "manual") -> Dict[str, Any]:
    """Make one now. Returns its row, or the newest one's row when nothing changed since."""
    with _LOCK:
        if not _db_path().is_file():
            raise BackupError("missing", "There are no stories yet.")
        if stories_problem() == "damaged":
            # Before room is made: a damaged file must not cost a good backup.
            raise BackupError("damaged", "The stories file is damaged.")
        rows = [row for row in list_backups() if row["kind"] != "before_restore"]
        before = backups_dir() / rows[0]["id"] if rows else None
        root, making = data_root(), backups_dir() / ".making"
        shutil.rmtree(making, ignore_errors=True)
        making.mkdir(parents=True, exist_ok=True)
        try:
            files = list(_files())
            fresh = [rel for rel in files if not (before and _same_file(root / rel, before / rel))]
            _make_room(sum(_size(root / rel) for rel in fresh) + _size(_db_path()))
            stories = _copy_stories(making / DB_REL)
            same_db = bool(before) and _same_bytes(making / DB_REL, before / DB_REL)
            if same_db and not fresh and before and _count_files(before) == len(files) + 1:
                return {**rows[0], "unchanged": True}
            if same_db and before:
                (making / DB_REL).unlink()
                _link_or_copy(before / DB_REL, making / DB_REL)
            new = set(fresh)
            for rel in files:
                try:
                    if rel in new:
                        (making / rel).parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(root / rel, making / rel)
                    else:
                        _link_or_copy(before / rel, making / rel)
                except FileNotFoundError:
                    continue  # Studio deleted it a moment ago.
            row = {"id": _new_id(), "kind": kind, "at": datetime.now().isoformat(), "stories": stories}
            write_json_atomic(making / "backup.json", row)
            os.replace(making, backups_dir() / row["id"])
        except OSError as exc:
            raise BackupError("space" if getattr(exc, "errno", None) == 28 else "failed", str(exc)) from exc
        finally:
            shutil.rmtree(making, ignore_errors=True)
        _prune(KEEP_AUTOMATIC)
        return row


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _same_bytes(a: Path, b: Path) -> bool:
    try:
        return filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def _count_files(folder: Path) -> int:
    return sum(len(names) for _where, _dirs, names in os.walk(folder)) - 1  # backup.json


def _prune(keep: int) -> None:
    """Only automatic ones go. What the player asked for stays until the player deletes it."""
    automatic = [row for row in list_backups() if row["kind"] in _AUTOMATIC]
    for row in automatic[keep:]:
        _remove(backups_dir() / row["id"])


def _make_room(need: int) -> None:
    for keep in (KEEP_AUTOMATIC, 4, 2):
        _prune(keep)
        if shutil.disk_usage(backups_dir()).free >= need + SPARE_BYTES:
            return
    raise BackupError("space", f"A backup needs {(need + SPARE_BYTES) // 1024 ** 2} MB of free disk space.")


# --- looking at them ----------------------------------------------------------------


def _folder(backup_id: str) -> Path:
    name = str(backup_id or "")
    folder = backups_dir() / name
    if not name[:1].isdigit() or folder.name != name or not (folder / "backup.json").is_file():
        raise KeyError(backup_id)
    return folder


def list_backups() -> List[Dict[str, Any]]:
    """Newest first."""
    rows = []
    try:
        folders = [p for p in backups_dir().iterdir() if p.is_dir()]
    except OSError:
        return []
    for folder in folders:
        row = _read_json(folder / "backup.json")
        if row.get("at"):
            rows.append({**row, "id": folder.name, "kind": str(row.get("kind") or "manual")})
    return sorted(rows, key=lambda row: (str(row["at"]), row["id"]), reverse=True)


def disk_use() -> int:
    """Bytes on disk. A file shared by several backups counts once."""
    seen: Dict[Any, int] = {}
    for where, _dirs, names in os.walk(backups_dir()):
        for name in names:
            try:
                info = os.stat(os.path.join(where, name))
            except OSError:
                continue
            seen[(info.st_dev, info.st_ino) if info.st_ino else os.path.join(where, name)] = info.st_size
    return sum(seen.values())


def status() -> Dict[str, Any]:
    state = _read_json(_state_path())
    return {
        "enabled": state.get("enabled") is not False,
        "problem": stories_problem() or str(state.get("problem") or ""),
        "detail": str(state.get("detail") or ""),
        "restore": state.get("restore") or None,
        "restored": state.get("restored") or None,
        "backups": list_backups(),
    }


def set_enabled(on: bool) -> None:
    _set_state(enabled=bool(on))


def dismiss() -> None:
    """The player goes on with what there is."""
    _set_state(problem=None, detail=None, restored=None)


def delete_backup(backup_id: str) -> None:
    with _LOCK:
        folder = _folder(backup_id)
        if (_read_json(_state_path()).get("restore") or {}).get("id") == folder.name:
            raise ValueError("This backup is about to be restored.")
        _remove(folder)


# --- once a day ---------------------------------------------------------------------


def _try_backup(kind: str) -> Optional[Dict[str, Any]]:
    try:
        row = make_backup(kind)
    except BackupError as exc:
        if exc.reason != "missing":
            print(f"[backup] None made ({exc.reason}): {exc}")
            _set_state(problem=exc.reason, detail=str(exc)[:300])
        return None
    except Exception as exc:
        logger.exception("backup failed")
        _set_state(problem="failed", detail=str(exc)[:300])
        return None
    state = _read_json(_state_path())
    # A missing stories file stays reported until the player has decided what to do about it.
    cleared = {} if state.get("problem") == "missing" else {"problem": None, "detail": None}
    _set_state(checked=datetime.now().date().isoformat(), build=_build_id(), **cleared)
    return row


def backup_if_due() -> Optional[Dict[str, Any]]:
    state = _read_json(_state_path())
    if state.get("enabled") is False or state.get("problem") == "missing":
        return None
    if state.get("checked") == datetime.now().date().isoformat():
        return None
    return _try_backup("daily")


def _every_day() -> None:
    time.sleep(FIRST_CHECK_S)
    while True:
        try:
            backup_if_due()
        except Exception:
            logger.exception("backup check failed")
        time.sleep(CHECK_EVERY_S)


def start_daily_backups() -> None:
    threading.Thread(target=_every_day, name="daily-backup", daemon=True).start()


def before_the_data_is_opened() -> None:
    """First thing at a start: finish a restore, notice a lost file, and copy the data before a new version touches it."""
    try:
        apply_pending_restore()
        state = _read_json(_state_path())
        if stories_problem() == "missing":
            _set_state(problem="missing", detail=None)
            return
        if state.get("enabled") is False or state.get("build") == _build_id() or not _db_path().is_file():
            return
        _try_backup("update")
    except Exception as exc:
        # The app has to start without a backup too.
        logger.exception("backup at start failed")
        print(f"[backup] At start: {exc}")


# --- the way back -------------------------------------------------------------------


def ask_for_restore(backup_id: str, what: str = "stories") -> Dict[str, Any]:
    """Remember what to put back at the next start. ``what`` is stories or all."""
    if what not in ("stories", "all"):
        raise ValueError("Choose stories or all.")
    folder = _folder(backup_id)
    if not (folder / DB_REL).is_file():
        raise ValueError("This backup has no stories file.")
    wish = {"id": folder.name, "what": what, "aside": f"{_new_id()}_before"}
    _set_state(restore=wish)
    return wish


def cancel_restore() -> None:
    _set_state(restore=None)


def _swap_in(kept: Path, live: Path, aside: Path) -> None:
    """Set ``live`` aside and put a copy of ``kept`` there. Safe to repeat after a crash."""
    if not kept.exists():
        return  # The backup does not hold this, so what is there stays.
    fresh = live.with_name(f"{live.name}.restoring")
    _delete(fresh)
    live.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(kept, fresh) if kept.is_dir() else shutil.copy2(kept, fresh)
    if live.exists():
        if aside.exists():
            _delete(live)  # A crash came after this swap: the player's own is already aside.
        else:
            aside.parent.mkdir(parents=True, exist_ok=True)
            os.replace(live, aside)
    os.replace(fresh, live)


def _delete(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _close_the_book(db: Path) -> Optional[int]:
    """Bring turns that still sit in the ``-wal`` file into the stories file. Counts the stories."""
    if not db.is_file():
        return None
    conn = sqlite3.connect(db, timeout=10)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return _count_stories(conn)
    except sqlite3.DatabaseError:
        return None
    finally:
        conn.close()


def apply_pending_restore() -> bool:
    wish = _read_json(_state_path()).get("restore")
    if not isinstance(wish, dict):
        return False
    root = data_root()
    try:
        kept = _folder(str(wish.get("id")))
        conn = _open_readonly(kept / DB_REL)
        try:
            stories = _count_stories(conn)
        finally:
            conn.close()
    except (KeyError, sqlite3.DatabaseError) as exc:
        print(f"[backup] Restore dropped, the backup cannot be read: {exc}")
        _set_state(restore=None, problem="restore", detail="The backup cannot be read.")
        return False
    aside = backups_dir() / str(wish.get("aside") or f"{_new_id()}_before")
    parts = [DB_REL, f"{DB_REL}-wal"]
    if wish.get("what") == "all":
        parts += [*FOLDERS, *SETTINGS_FILES]
    try:
        if not (aside / "backup.json").is_file():
            write_json_atomic(aside / "backup.json", {
                "kind": "before_restore",
                "at": datetime.now().isoformat(),
                "stories": _close_the_book(_db_path()),
            })
        # Left beside another stories file, these would be read into it.
        for tail in ("-wal", "-shm"):
            beside, there = Path(f"{_db_path()}{tail}"), Path(f"{aside / DB_REL}{tail}")
            if beside.exists():
                there.parent.mkdir(parents=True, exist_ok=True)
                _delete(beside) if there.exists() else os.replace(beside, there)
        for part in parts:
            _swap_in(kept / part, root / part, aside / part)
    except OSError as exc:
        print(f"[backup] Restore failed, everything goes back to where it was: {exc}")
        for part in [*parts, f"{DB_REL}-shm"]:
            if (aside / part).exists():
                _delete(root / part)
                os.replace(aside / part, root / part)
        _remove(aside)
        _set_state(restore=None, problem="restore", detail=str(exc)[:300])
        return False
    for row in list_backups():
        if row["kind"] == "before_restore" and row["id"] not in (aside.name, kept.name):
            _remove(backups_dir() / row["id"])
    _set_state(
        restore=None, problem=None, detail=None,
        restored={"id": kept.name, "stories": stories, "aside": aside.name},
    )
    print(f"[backup] Restored {wish.get('what')} from {kept.name}. The data from before is in {aside.name}.")
    return True
