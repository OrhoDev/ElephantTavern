# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for macOS one-folder / .app ElephantTavern build."""

from __future__ import annotations

import importlib.util
from pathlib import Path

# SPECPATH is the directory containing this .spec file (desktop/), not the file path.
SPECDIR = Path(SPECPATH).resolve()
ROOT = SPECDIR.parent

_spec = importlib.util.spec_from_file_location(
    "et_pyi_common", SPECDIR / "pyi_common.py"
)
assert _spec and _spec.loader
_common = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_common)

block_cipher = None

datas = _common.build_datas(ROOT)
hiddenimports = _common.build_hiddenimports()
pkg_datas, pkg_binaries, pkg_hidden = _common.collect_package_datas()
datas += pkg_datas
hiddenimports += pkg_hidden

a = Analysis(
    [str(SPECDIR / "run_desktop.py")],
    pathex=[str(ROOT)],
    binaries=pkg_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(SPECDIR / "pyi_rth_elephanttavern.py")],
    excludes=_common.BUNDLE_EXCLUDES,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ElephantTavern",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ElephantTavern",
)

_icon = ROOT / "frontend" / "public" / "icon.png"

app = BUNDLE(
    coll,
    name="ElephantTavern.app",
    icon=str(_icon) if _icon.is_file() else None,
    bundle_identifier="com.orhodev.elephanttavern",
    info_plist={
        "CFBundleDisplayName": "ElephantTavern",
        "CFBundleName": "ElephantTavern",
        "CFBundleShortVersionString": "1.0.0",
        "NSHighResolutionCapable": True,
    },
)
