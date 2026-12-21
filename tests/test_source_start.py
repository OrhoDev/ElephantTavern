"""Source-play bootstrap helpers."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from desktop.fetch_embed_model import embed_weights_present, try_ensure_embed_model

ROOT = Path(__file__).resolve().parents[1]


def _load_start():
    path = ROOT / "scripts" / "start.py"
    spec = importlib.util.spec_from_file_location("et_source_start", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


start = _load_start()


def test_python_ok_requires_310():
    assert start.python_ok((3, 10)) is True
    assert start.python_ok((3, 9)) is False


def test_requirements_need_install_when_stamp_missing(tmp_path):
    req = tmp_path / "requirements.txt"
    req.write_text("fastapi\n", encoding="utf-8")
    venv = tmp_path / ".venv"
    venv.mkdir()
    python = start.venv_python(venv)
    python.parent.mkdir(parents=True)
    python.write_text("", encoding="utf-8")
    assert start.requirements_need_install(req, venv) is True
    start.write_requirements_stamp(req, venv)
    assert start.requirements_need_install(req, venv) is False
    req.write_text("fastapi\nuvicorn\n", encoding="utf-8")
    assert start.requirements_need_install(req, venv) is True


def test_frontend_deps_need_install_without_node_modules(tmp_path):
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "package.json").write_text("{}", encoding="utf-8")
    assert start.frontend_deps_need_install(frontend) is True
    (frontend / "node_modules").mkdir()
    assert start.frontend_deps_need_install(frontend) is False


def test_launch_port_reads_passthrough_flag():
    assert start.launch_port([]) == 8000
    assert start.launch_port(["--port", "8010"]) == 8010


def test_embed_weights_present_detects_onnx(tmp_path):
    assert embed_weights_present(tmp_path) is False
    nested = tmp_path / "onnx"
    nested.mkdir()
    (nested / "model_quantized.onnx").write_bytes(b"onnx")
    assert embed_weights_present(tmp_path) is True


def test_ensure_ui_build_uses_shipped_dist_without_node(monkeypatch, tmp_path):
    dist = tmp_path / "index.html"
    dist.write_text("shipped", encoding="utf-8")
    monkeypatch.setattr(start, "DIST_INDEX", dist)
    monkeypatch.setattr(start, "node_available", lambda: False)
    start.ensure_ui_build()


def test_ensure_ui_build_missing_dist_without_node_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(start, "DIST_INDEX", tmp_path / "missing.html")
    monkeypatch.setattr(start, "node_available", lambda: False)
    try:
        start.ensure_ui_build()
    except SystemExit as ex:
        assert "frontend/dist" in str(ex)
    else:
        raise AssertionError("expected missing UI build to stop start")


def test_ensure_ui_build_rebuild_requires_node(monkeypatch, tmp_path):
    dist = tmp_path / "index.html"
    dist.write_text("shipped", encoding="utf-8")
    monkeypatch.setattr(start, "DIST_INDEX", dist)
    monkeypatch.setattr(start, "node_available", lambda: False)
    try:
        start.ensure_ui_build(force=True)
    except SystemExit as ex:
        assert "rebuild" in str(ex).lower()
    else:
        raise AssertionError("expected --rebuild-ui without Node to stop start")


def test_try_ensure_embed_model_continues_when_download_fails(monkeypatch):
    monkeypatch.setattr(
        "desktop.fetch_embed_model.ensure_embed_model",
        lambda: (_ for _ in ()).throw(RuntimeError("offline")),
    )
    monkeypatch.setattr("desktop.fetch_embed_model.sys.frozen", False, raising=False)
    assert try_ensure_embed_model() is False
