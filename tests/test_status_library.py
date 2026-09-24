from engine.library_ops import (
    create_status_effect,
    delete_status_effect,
    get_status_effect,
    list_status_effects,
    save_status_icon,
    update_status_effect,
)


def test_status_effect_crud_and_icon(tmp_path, monkeypatch):
    import engine.library_io as lib_io
    import engine.library_ops as ops

    status_file = tmp_path / "status.json"
    status_dir = tmp_path / "status"
    monkeypatch.setattr(ops, "STATUS_FILE", status_file)
    monkeypatch.setattr(ops, "STATUS_MEDIA_DIR", status_dir)
    monkeypatch.setattr(lib_io, "STATUS_FILE", status_file)
    monkeypatch.setattr(lib_io, "STATUS_MEDIA_DIR", status_dir)
    status_file.write_text("{}", encoding="utf-8")
    status_dir.mkdir(parents=True, exist_ok=True)

    created = create_status_effect({"name": "Ash Lung", "description": "Coughing fit"})
    assert created["id"] == "ash-lung"
    assert created["name"] == "Ash Lung"
    assert "mechanics" in created
    assert created["mechanics"]["auto_expire"] is True

    updated = update_status_effect("ash-lung", {"description": "Worse cough"})
    assert updated["description"] == "Worse cough"

    png = b"\x89PNG\r\n\x1a\n" + (b"\x00" * 16)
    url = save_status_icon("ash-lung", png, "icon.png")
    assert url.endswith("/api/library/status/ash-lung/icon")
    listed = list_status_effects()
    assert listed[0]["image"] == url
    assert get_status_effect("ash-lung")["image"] == url

    delete_status_effect("ash-lung")
    assert get_status_effect("ash-lung") is None
    assert list_status_effects() == []
