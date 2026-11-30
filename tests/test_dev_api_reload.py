"""The Windows dev reloader must not signal the whole console."""

import sys
from types import SimpleNamespace

from scripts.dev_api import install_windows_reload_patch


def test_windows_reload_stops_the_worker_without_ctrl_c(monkeypatch):
    calls = []

    class _Proc:
        def terminate(self):
            calls.append("terminate")

        def join(self):
            calls.append("join")

        def start(self):
            calls.append("start")

    def _get_subprocess(**kwargs):
        calls.append(("spawn", kwargs["config"]))
        return _Proc()

    from uvicorn.supervisors.basereload import BaseReload

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(BaseReload, "restart", BaseReload.restart)
    monkeypatch.setattr(
        "uvicorn._subprocess.get_subprocess",
        _get_subprocess,
        raising=False,
    )
    install_windows_reload_patch()

    from uvicorn.supervisors.basereload import BaseReload

    reloader = SimpleNamespace(
        process=_Proc(),
        config="cfg",
        target="run",
        sockets=[],
    )
    BaseReload.restart(reloader)
    assert calls[:2] == ["terminate", "join"]
    assert calls[2][0] == "spawn"
    assert calls[3] == "start"
