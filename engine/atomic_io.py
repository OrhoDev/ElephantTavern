"""Crash-safe JSON writes for authored content.

Authored worlds and library packs are the only copy of a user's work: there is no
server-side backup to restore from. Truncate-in-place writes turn a crash, a full disk,
or a killed process during a Studio save into a zero-byte or half-written file, and the
loaders swallow the resulting parse error and hand back an empty catalog — so the loss
shows up later as missing content rather than as an error.

Every authored-content write goes through :func:`write_json_atomic`, which serialises to
a sibling temp file, flushes it to disk, then renames over the target. ``os.replace`` is
atomic on both POSIX and Windows for same-directory renames, so a reader sees either the
old file or the new one, never a partial.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Optional, Union

logger = logging.getLogger(__name__)

# Windows can briefly refuse the rename while a scanner or reader holds the target open.
_REPLACE_ATTEMPTS = 5
_REPLACE_BACKOFF_S = 0.05


def _replace_with_retry(src: Path, dst: Path) -> None:
    last: Optional[BaseException] = None
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            os.replace(src, dst)
            return
        except PermissionError as exc:  # pragma: no cover - timing dependent
            last = exc
            time.sleep(_REPLACE_BACKOFF_S * (attempt + 1))
    raise OSError(f"Could not replace {dst} after {_REPLACE_ATTEMPTS} attempts") from last


def write_json_atomic(
    path: Union[str, Path],
    data: Any,
    *,
    indent: Optional[int] = 2,
    ensure_ascii: bool = False,
    default: Optional[Callable[[Any], Any]] = None,
) -> Path:
    """Serialise ``data`` to ``path`` so readers never observe a partial file.

    Raises before touching the target if ``data`` is not serialisable, which means a bad
    payload can no longer destroy the previous good version of the file.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(
        dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp"
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=indent, ensure_ascii=ensure_ascii, default=default)
            handle.flush()
            os.fsync(handle.fileno())
        _replace_with_retry(tmp, target)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            logger.warning("Could not remove temp file %s after a failed write", tmp)
        raise
    return target


def write_text_atomic(path: Union[str, Path], text: str) -> Path:
    """Text-file counterpart of :func:`write_json_atomic`."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(
        dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp"
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        _replace_with_retry(tmp, target)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            logger.warning("Could not remove temp file %s after a failed write", tmp)
        raise
    return target
