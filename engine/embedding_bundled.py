"""In-app Nomic embedder (ONNX via fastembed). Missing weights return None.

The sqlite-vec index is 768-wide. The shipped file is the quantized
``nomic-ai/nomic-embed-text-v1.5-Q`` checkpoint (~130 MB). Nomic only
retrieves well with a task prefix, and FastEmbed does not add one, so this
module writes ``search_document:`` on stored turns and ``search_query:``
on lookups.
"""

from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

FASTEMBED_MODEL = "nomic-ai/nomic-embed-text-v1.5-Q"
BUNDLED_MODEL_ID = "nomic-embed-text-v1.5-Q"
CACHE_DIR_NAME = "nomic-embed-text-v1.5"
DOCUMENT_PREFIX = "search_document: "
QUERY_PREFIX = "search_query: "

_lock = threading.Lock()
_model = None
_model_dir: Optional[Path] = None


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def bundled_cache_candidates() -> List[Path]:
    """Packaged weights first, then a dev checkout, then a folder beside the exe."""
    found: List[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        found.append(Path(meipass) / "models" / CACHE_DIR_NAME)
    found.append(_repo_root() / "models" / CACHE_DIR_NAME)
    if getattr(sys, "frozen", False):
        found.append(Path(sys.executable).resolve().parent / "models" / CACHE_DIR_NAME)
    return found


def bundled_cache_dir() -> Optional[Path]:
    """Directory fastembed can load offline, or None when no ONNX file is present."""
    for folder in bundled_cache_candidates():
        try:
            if folder.is_dir() and any(folder.rglob("*.onnx")):
                return folder
        except OSError:
            continue
    return None


def bundled_model_ready() -> bool:
    if bundled_cache_dir() is None:
        return False
    try:
        import fastembed  # noqa: F401
    except ImportError:
        return False
    return True


def reset_bundled_model() -> None:
    """Test helper: drop the loaded ONNX session."""
    global _model, _model_dir
    with _lock:
        _model = None
        _model_dir = None


def _load(cache_dir: Path):
    global _model, _model_dir
    with _lock:
        if _model is not None and _model_dir == cache_dir:
            return _model
        from fastembed import TextEmbedding

        _model = TextEmbedding(
            model_name=FASTEMBED_MODEL,
            cache_dir=str(cache_dir),
            local_files_only=True,
        )
        _model_dir = cache_dir
        return _model


def embed_bundled(text: str, *, purpose: str = "query") -> Optional[List[float]]:
    """Return a 768-float vector, or None if the file or runtime is missing.

    ``purpose`` is ``document`` for a stored turn and ``query`` for a lookup.
    Never raises for a missing file or a failed load.
    """
    blob = (text or "").strip()
    if not blob:
        return None
    cache = bundled_cache_dir()
    if cache is None:
        return None
    try:
        model = _load(cache)
        prefix = DOCUMENT_PREFIX if purpose == "document" else QUERY_PREFIX
        prefixed = blob if blob.startswith(prefix) else f"{prefix}{blob}"
        rows = model.embed([prefixed])
        first = next(iter(rows), None)
        if first is None:
            return None
        vec = [float(x) for x in first]
        if not vec:
            return None
        # FastEmbed mean-pools Nomic and does not L2-normalize. sqlite-vec
        # ranks by L2 distance, so an un-normalized vector of length ~20
        # would prefer short/quiet turns over the right quote.
        length = sum(x * x for x in vec) ** 0.5
        if length <= 0:
            return None
        return [x / length for x in vec]
    except Exception as ex:
        logger.warning("Bundled embedding failed: %s", ex)
        reset_bundled_model()
        return None
