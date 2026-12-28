"""Desktop engine stays up through a refresh and exits after the last page."""

from fastapi.testclient import TestClient

import api as api_mod
import api.desktop_presence as presence


def _pc():
    return TestClient(api_mod.app, client=("127.0.0.1", 54321))


def _lan():
    return TestClient(api_mod.app, client=("192.168.1.50", 54321))


def test_startup_waits_then_exits_if_no_page():
    presence.reset_for_tests()
    presence._started = 1000.0
    assert presence.should_exit(1000.0 + presence.startup_grace_s() - 1) is False
    assert presence.should_exit(1000.0 + presence.startup_grace_s()) is True


def test_refresh_grace_keeps_the_same_tab():
    presence.reset_for_tests()
    presence.note_presence("tab", now=1000.0)
    presence.note_presence("tab", bye=True, now=1005.0)
    assert presence.should_exit(1005.0) is False
    assert presence.should_exit(1005.0 + presence.refresh_grace_s() - 0.1) is False
    presence.note_presence("tab", now=1006.0)
    assert presence.should_exit(1006.0 + presence.refresh_grace_s()) is False


def test_last_page_exit_after_refresh_grace():
    presence.reset_for_tests()
    presence.note_presence("tab", now=1000.0)
    presence.note_presence("tab", bye=True, now=1010.0)
    assert presence.should_exit(1010.0 + presence.refresh_grace_s()) is True


def test_second_tab_and_phone_keep_the_engine():
    presence.reset_for_tests()
    presence.note_presence("pc", now=1000.0)
    presence.note_presence("phone", now=1000.0)
    presence.note_presence("pc", bye=True, now=1005.0)
    assert presence.should_exit(1005.0 + presence.refresh_grace_s()) is False
    presence.note_presence("phone", bye=True, now=1020.0)
    assert presence.should_exit(1020.0 + presence.refresh_grace_s() - 0.1) is False
    assert presence.should_exit(1020.0 + presence.refresh_grace_s()) is True


def test_background_tab_survives_until_idle_then_grace():
    presence.reset_for_tests()
    presence.note_presence("tab", now=1000.0)
    assert presence.should_exit(1000.0 + presence.idle_s() - 1) is False
    assert presence.should_exit(1000.0 + presence.idle_s()) is False
    assert presence.should_exit(1000.0 + presence.idle_s() + presence.refresh_grace_s()) is True


def test_presence_route_counts_localhost_not_unpaired_lan(monkeypatch, tmp_path):
    monkeypatch.setenv("ELEPHANTTAVERN_DESKTOP", "1")
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    presence.reset_for_tests()
    started = presence._started = 1000.0
    lan = _lan().post("/api/desktop/presence", params={"client": "stranger"})
    assert lan.status_code == 200
    assert presence.should_exit(started + presence.startup_grace_s()) is True
    pc = _pc().post("/api/desktop/presence", params={"client": "pc"})
    assert pc.status_code == 200
    assert presence._ever is True
    presence.reset_for_tests()
