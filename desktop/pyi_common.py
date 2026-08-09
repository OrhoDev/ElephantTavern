"""Shared PyInstaller Analysis inputs for Win/Mac desktop builds."""

from __future__ import annotations

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

def repo_root_from_spec(specpath: str) -> Path:
    # Kept for callers; specs resolve ROOT themselves.
    return Path(specpath).resolve().parent.parent


SEED_WORLDS = ("ashfall_crossing",)


def build_datas(root: Path) -> list[tuple[str, str]]:
    datas: list[tuple[str, str]] = [
        (str(root / "frontend" / "dist"), "frontend/dist"),
        (str(root / ".env.example"), "."),
        (str(root / "system_prompts.json"), "."),
        (str(root / "library"), "library"),
        (str(root / "engine" / "prompts"), "engine/prompts"),
    ]
    for wid in SEED_WORLDS:
        wdir = root / "worlds" / wid
        if wdir.is_dir():
            datas.append((str(wdir), f"worlds/{wid}"))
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
        "engine._module_shims",
        "engine._authoring",
        "engine._model_config",
        "engine._prompt_budget",
        "engine._dm_sandbox",
        "engine._provider_tests",
        "engine.pipeline",
        "tiktoken_ext",
        "tiktoken_ext.openai_public",
        "sqlite_vec",
        "google.genai",
        "multipart",
        "python_multipart",
    ]
    try:
        # Install AV shims before scanning engine.* so pipeline/context resolve.
        import engine._module_shims  # noqa: F401

        engine._module_shims.install()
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


def collect_package_datas() -> tuple[list, list]:
    """Return (datas, hiddenimports) from third-party packages."""
    datas: list = []
    hidden: list = []
    for pkg in ("uvicorn", "tiktoken", "sqlite_vec"):
        try:
            pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
            datas += pkg_datas
            # binaries handled by Analysis separately if needed; collect_all
            # returns datas/binaries/hiddenimports — keep datas + hidden.
            _ = pkg_binaries
            hidden += pkg_hidden
        except Exception:
            pass
    # collect_all(tiktoken) already pulls data files; avoid duplicate scans.
    return datas, hidden
