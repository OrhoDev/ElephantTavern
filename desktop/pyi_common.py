"""Shared PyInstaller Analysis inputs for Win/Mac desktop builds."""

from __future__ import annotations

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

def repo_root_from_spec(specpath: str) -> Path:
    # Kept for callers; specs resolve ROOT themselves.
    return Path(specpath).resolve().parent.parent


SEED_WORLDS = ("ashfall_crossing",)
PUBLIC_LIBRARY_CHARACTERS = (
    "jordan_reed.json",
    "guild_officer_kesh.json",
    "mira_ashford.json",
    "ren_carver.json",
    "ilo_brandt.json",
    "tamsin_roake.json",
    "oda_vell.json",
    "hanne_costa.json",
    "pell_dray.json",
)
PUBLIC_LIBRARY_FILES = ("items.json", "techniques.json", "status.json")


def build_datas(root: Path) -> list[tuple[str, str]]:
    datas: list[tuple[str, str]] = [
        (str(root / "frontend" / "dist"), "frontend/dist"),
        (str(root / ".env.example"), "."),
        (str(root / "elephantavern.json"), "."),
        (str(root / "engine" / "prompts"), "engine/prompts"),
    ]
    for name in PUBLIC_LIBRARY_FILES:
        src = root / "library" / name
        if src.is_file():
            datas.append((str(src), "library"))
    for name in PUBLIC_LIBRARY_CHARACTERS:
        src = root / "library" / "characters" / name
        if src.is_file():
            datas.append((str(src), "library/characters"))
    for wid in SEED_WORLDS:
        wdir = root / "worlds" / wid
        if wdir.is_dir():
            datas.append((str(wdir), f"worlds/{wid}"))
    embedder = root / "models" / "nomic-embed-text-v1.5"
    if embedder.is_dir():
        datas.append((str(embedder), "models/nomic-embed-text-v1.5"))
    return datas


# Keep the frozen binary lean — exclude common optional/dev stacks that may
# exist in the builder's site-packages and get pulled by collect_submodules.
BUNDLE_EXCLUDES = [
    "tkinter",
    "matplotlib",
    "pytest",
    "numpy.tests",
    "pandas",
    "pyarrow",
    "botocore",
    "boto3",
    "pygame",
    "scipy",
    "sklearn",
    "torch",
    "tensorflow",
    "IPython",
    "notebook",
    "jupyter",
]


def build_hiddenimports() -> list[str]:
    hiddenimports = [
        "uvicorn.logging",
        "uvicorn.loops",
        "uvicorn.loops.auto",
        "uvicorn.protocols",
        "uvicorn.protocols.http",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan",
        "uvicorn.lifespan.on",
        "engine.pipeline",
        "tiktoken_ext",
        "tiktoken_ext.openai_public",
        "sqlite_vec",
        "google.genai",
        "openai",
        "anthropic",
        "multipart",
        "python_multipart",
        "cryptography",
    ]
    try:
        hiddenimports += collect_submodules("api")
        hiddenimports += collect_submodules("engine")
    except Exception as ex:
        print(f"[pyi_common] collect_submodules partial: {ex}")
    # Dedupe while preserving order
    seen: set[str] = set()
    out: list[str] = []
    for name in hiddenimports:
        if name not in seen:
            seen.add(name)
            out.append(name)
    return out


def collect_package_datas() -> tuple[list, list, list]:
    """Return (datas, binaries, hiddenimports) from third-party packages."""
    datas: list = []
    binaries: list = []
    hidden: list = []
    for pkg in ("uvicorn", "tiktoken", "sqlite_vec", "cryptography", "fastembed", "onnxruntime"):
        try:
            pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
            datas += pkg_datas
            if pkg in ("fastembed", "onnxruntime"):
                binaries += pkg_binaries
            hidden += pkg_hidden
        except Exception:
            pass
    return datas, binaries, hidden
