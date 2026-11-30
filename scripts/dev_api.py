"""Dev API server for ``npm start``.

Uvicorn's reloader stops its worker with CTRL_C_EVENT. On Windows that
signal is delivered to every process on the console, so a reload makes
cmd.exe ask to terminate the batch job and kills the Vite UI. Stop the
worker with ``terminate()`` instead, the same way other platforms do.
"""

from __future__ import annotations

import sys


def install_windows_reload_patch() -> None:
    if sys.platform != "win32":
        return
    from uvicorn._subprocess import get_subprocess
    from uvicorn.supervisors.basereload import BaseReload

    def restart(self) -> None:
        self.process.terminate()
        self.process.join()
        self.process = get_subprocess(
            config=self.config,
            target=self.target,
            sockets=self.sockets,
        )
        self.process.start()

    BaseReload.restart = restart


def main() -> None:
    install_windows_reload_patch()
    from uvicorn.main import main as uvicorn_main

    sys.argv = [
        "uvicorn",
        "api._app_main:app",
        "--port",
        "8000",
        "--reload",
        "--reload-dir",
        "api",
        "--reload-dir",
        "engine",
    ]
    uvicorn_main()


if __name__ == "__main__":
    main()
