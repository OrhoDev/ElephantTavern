"""Download the quantized in-app embedder. Used by the desktop build.

The weights land in ``models/nomic-embed-text-v1.5/`` and are gitignored.
A checkout without that folder still runs; semantic search falls through.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "models" / "nomic-embed-text-v1.5"
FASTEMBED_MODEL = "nomic-ai/nomic-embed-text-v1.5-Q"


def ensure_embed_model() -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if any(CACHE_DIR.rglob("*.onnx")):
        print(f"[embed] already present: {CACHE_DIR}")
        return CACHE_DIR
    try:
        from fastembed import TextEmbedding
    except ImportError as ex:
        raise SystemExit(
            "fastembed is not installed. pip install -r requirements.txt"
        ) from ex
    print(f"[embed] downloading {FASTEMBED_MODEL} into {CACHE_DIR}")
    TextEmbedding(model_name=FASTEMBED_MODEL, cache_dir=str(CACHE_DIR))
    if not any(CACHE_DIR.rglob("*.onnx")):
        raise SystemExit(f"Embedder download finished but no ONNX file under {CACHE_DIR}")
    return CACHE_DIR


def main() -> int:
    ensure_embed_model()
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    raise SystemExit(main())
