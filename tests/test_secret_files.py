"""Secret files drop inherited access and keep the current user."""

import os
import subprocess

from engine.secret_files import restrict_secret_file


def test_secret_file_is_not_inherited(tmp_path):
    path = tmp_path / "secret.env"
    path.write_text("TOKEN=hidden\n", encoding="utf-8")
    restrict_secret_file(path)
    if subprocess.os.name != "nt":
        assert (path.stat().st_mode & 0o077) == 0
        return
    listed = subprocess.run(
        ["icacls", str(path)],
        check=False,
        capture_output=True,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    text = listed.stdout
    user = os.environ.get("USERNAME") or ""
    assert user
    assert f"{user}:(F)" in text
    assert "(I)" not in text
