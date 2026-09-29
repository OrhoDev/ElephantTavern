"""Regenerate waits for session mutation lock after invalidating deferred analyst."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest
from fastapi import HTTPException

from api.state import (
    GAME_SESSION,
    acquire_session_mutation,
    current_analyst_generation,
    mark_analyst_busy,
    mark_analyst_idle,
    release_session_mutation,
    session_mutation_active,
)


def test_acquire_regenerate_waits_for_lock_release():
    from api.routers.play import _acquire_session_mutation_for_regenerate

    async def _run():
        saved = dict(GAME_SESSION)
        GAME_SESSION.clear()
        mark_analyst_idle()
        GAME_SESSION["analyst_generation"] = 0
        try:
            acquire_session_mutation("deferred analyst")

            def _release_soon():
                time.sleep(0.12)
                release_session_mutation()

            threading.Thread(target=_release_soon, daemon=True).start()
            await _acquire_session_mutation_for_regenerate()
            assert session_mutation_active()
        finally:
            if session_mutation_active():
                release_session_mutation()
            GAME_SESSION.clear()
            GAME_SESSION.update(saved)
            mark_analyst_idle()

    asyncio.run(_run())


def test_acquire_regenerate_timeout(monkeypatch):
    from api.routers import play as play_mod
    from api.routers.play import (
        _REGEN_LOCK_TIMEOUT_DETAIL,
        _acquire_session_mutation_for_regenerate,
    )

    monkeypatch.setattr(play_mod, "REGEN_MUTATION_WAIT_S", 0.15)

    async def _run():
        saved = dict(GAME_SESSION)
        GAME_SESSION.clear()
        mark_analyst_idle()
        try:
            acquire_session_mutation("a turn")
            with pytest.raises(HTTPException) as exc:
                await _acquire_session_mutation_for_regenerate()
            assert exc.value.status_code == 409
            assert exc.value.detail == _REGEN_LOCK_TIMEOUT_DETAIL
        finally:
            release_session_mutation()
            GAME_SESSION.clear()
            GAME_SESSION.update(saved)
            mark_analyst_idle()

    asyncio.run(_run())


def test_acquire_regenerate_bumps_when_worker_busy():
    from api.routers.play import _acquire_session_mutation_for_regenerate

    async def _run():
        saved = dict(GAME_SESSION)
        GAME_SESSION.clear()
        mark_analyst_idle()
        GAME_SESSION["analyst_generation"] = 2
        job_id = mark_analyst_busy(draft_index=0, generation=2)
        try:
            gen_before = current_analyst_generation()
            await _acquire_session_mutation_for_regenerate()
            assert current_analyst_generation() == gen_before + 1
        finally:
            if session_mutation_active():
                release_session_mutation()
            mark_analyst_idle(job_id)
            GAME_SESSION.clear()
            GAME_SESSION.update(saved)
            mark_analyst_idle()

    asyncio.run(_run())
