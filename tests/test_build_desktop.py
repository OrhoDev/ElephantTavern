"""Desktop packaging helpers: CI Setup.exe requirement and portable extras."""

from __future__ import annotations

from pathlib import Path

import pytest

from desktop.build_desktop import (
    PORTABLE_WINDOWS_EXTRAS,
    _portable_windows_extra_paths,
    _require_windows_setup,
)


def test_require_windows_setup_when_ci(monkeypatch):
    monkeypatch.setenv("CI", "true")
    monkeypatch.delenv("ELEPHANTTAVERN_REQUIRE_SETUP", raising=False)
    assert _require_windows_setup() is True


def test_require_windows_setup_when_flag(monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("ELEPHANTTAVERN_REQUIRE_SETUP", "1")
    assert _require_windows_setup() is True


def test_require_windows_setup_local(monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("ELEPHANTTAVERN_REQUIRE_SETUP", raising=False)
    assert _require_windows_setup() is False


def test_portable_windows_extras_match_inno_firewall_rule():
    paths = _portable_windows_extra_paths()
    names = {path.name for path in paths}
    assert names == set(PORTABLE_WINDOWS_EXTRAS)
    extras = {path.name: path.read_text(encoding="utf-8") for path in paths}
    bat = extras["add-firewall-rule.bat"]
    assert "ElephantTavern Phone Access" in bat
    assert "localport=8443" in bat
    assert "localport=8000" not in bat
    assert "profile=private" in bat
    readme = extras["README-PORTABLE.txt"]
    assert "add-firewall-rule.bat" in readme
    assert r"%APPDATA%\ElephantTavern" in readme
    assert "quits the engine" in readme


def test_inno_script_has_versioninfo_info_before_and_launch_default():
    iss = (
        Path(__file__).resolve().parent.parent / "desktop" / "windows" / "elephanttavern.iss"
    ).read_text(encoding="utf-8")
    assert "VersionInfoDescription=ElephantTavern Setup" in iss
    assert "AppComments=" in iss
    assert "InfoBeforeFile=" in iss
    assert "ReadyLabel1=" in iss
    assert "nowait postinstall skipifsilent" in iss
    assert "localport=8443" in iss
    assert "localport=8000" not in iss
    assert 'Name: "desktopicon"' in iss
    assert "Flags: unchecked" in iss
    info_before = (
        Path(__file__).resolve().parent.parent / "desktop" / "windows" / "info-before.txt"
    )
    assert info_before.is_file()
    text = info_before.read_text(encoding="utf-8")
    assert "OpenRouter key" in text
    assert "Private" in text


def test_missing_iscc_fails_in_ci(monkeypatch, tmp_path):
    from desktop import build_desktop as bd

    app_dir = tmp_path / "dist" / "ElephantTavern"
    app_dir.mkdir(parents=True)
    (app_dir / "ElephantTavern.exe").write_bytes(b"MZ")
    monkeypatch.setattr(bd, "ROOT", tmp_path)
    monkeypatch.setenv("CI", "true")
    monkeypatch.delenv("ELEPHANTTAVERN_REQUIRE_SETUP", raising=False)
    monkeypatch.setattr(bd, "_find_iscc", lambda: None)

    with pytest.raises(SystemExit, match="refusing to skip Setup.exe"):
        bd.build_windows_installer(sign=False, version="1.0.0")


def test_missing_iscc_zips_locally(monkeypatch, tmp_path):
    from desktop import build_desktop as bd

    app_dir = tmp_path / "dist" / "ElephantTavern"
    app_dir.mkdir(parents=True)
    (app_dir / "ElephantTavern.exe").write_bytes(b"MZ")
    monkeypatch.setattr(bd, "ROOT", tmp_path)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("ELEPHANTTAVERN_REQUIRE_SETUP", raising=False)
    monkeypatch.setattr(bd, "_find_iscc", lambda: None)
    zipped = []
    monkeypatch.setattr(bd, "_zip_portable_windows", lambda: zipped.append(True))

    bd.build_windows_installer(sign=False, version="1.0.0")
    assert zipped == [True]
