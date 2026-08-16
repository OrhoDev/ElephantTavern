"""Shared PyInstaller Analysis inputs for Win/Mac desktop builds."""

from __future__ import annotations

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

SEED_WORLDS = ("ashfall_crossing",)


def repo_root_from_spec(specpath: str) -> Path:
    """SPECPATH is the directory containing the .spec file (desktop/)."""
    return Path(specpath).resolve().parent


def build_datas(root: Path) -> list[tuple[str, str]]:
    datas: list[tuple[str, str]] = [
        (str(root / "frontend" / "dist"), "frontend/dist"),
        (str(root / ".env.example"), "."),
        (str(root / "library"), "library"),
        (str(root / "engine" / "prompts"), "engine/prompts"),
    ]
    for wid in SEED_WORLDS:
        wdir = root / "worlds" / wid
        if wdir.is_dir():
            datas.append((str(wdir), f"worlds/{wid}"))
    return datas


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
        "tiktoken_ext",
        "tiktoken_ext.openai_public",
        "sqlite_vec",
        "qrcode",
        "google.genai",
        "multipart",
        "python_multipart",
    ]
    try:
        hiddenimports += collect_submodules("api")
        hiddenimports += collect_submodules("engine")
    except Exception:
        pass
    return hiddenimports


def collect_vendor_datas(datas: list, hiddenimports: list) -> None:
    for pkg in ("uvicorn", "tiktoken", "sqlite_vec"):
        try:
            collected = collect_all(pkg)
            datas += collected[0]
            hiddenimports += collected[1]
        except Exception:
            pass
    try:
        datas += collect_data_files("tiktoken")
        datas += collect_data_files("tiktoken_ext")
    except Exception:
        pass
