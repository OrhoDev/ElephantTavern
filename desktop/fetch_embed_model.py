"""Download the quantized in-app embedder. Used by the desktop build and source start.

The weights land in ``models/nomic-embed-text-v1.5/`` and are gitignored.
A checkout without that folder still runs; semantic search falls through.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "models" / "nomic-embed-text-v1.5"
FASTEMBED_MODEL = "nomic-ai/nomic-embed-text-v1.5-Q"


def embed_weights_present(cache_dir: Path | None = None) -> bool:
    folder = cache_dir or CACHE_DIR
    try:
        return folder.is_dir() and any(folder.rglob("*.onnx"))
    except OSError:
        return False


def ensure_embed_model() -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if embed_weights_present():
        print(f"[embed] already present: {CACHE_DIR}")
        return CACHE_DIR
    try:
        from fastembed import TextEmbedding
    except ImportError as ex:
        raise RuntimeError(
            "fastembed is not installed. pip install -r requirements.txt"
        ) from ex
    print(f"[embed] downloading {FASTEMBED_MODEL} into {CACHE_DIR}")
    TextEmbedding(model_name=FASTEMBED_MODEL, cache_dir=str(CACHE_DIR))
    if not embed_weights_present():
        raise RuntimeError(f"Embedder download finished but no ONNX file under {CACHE_DIR}")
    return CACHE_DIR


def try_ensure_embed_model() -> bool:
    """Fetch weights when missing. Play continues if the download fails."""
    if getattr(sys, "frozen", False):
        try:
            from engine.embedding_bundled import bundled_model_ready

            return bundled_model_ready()
        except Exception:
            return False
    try:
        ensure_embed_model()
        return True
    except Exception as ex:
        print(f"[embed] local weights unavailable ({ex}). Keyword memory search still runs.")
        return False


def main() -> int:
    try:
        ensure_embed_model()
    except Exception as ex:
        print(ex)
        return 1
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    raise SystemExit(main())
