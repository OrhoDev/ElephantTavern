import asyncio

from api.routers.play import _cancel_pipeline_producer, _rollback_uncommitted_turn
from api.state import GAME_SESSION


def test_cancel_pipeline_producer_stops_task():
    async def _run():
        started = asyncio.Event()

        async def hang():
            started.set()
            await asyncio.sleep(3600)

        task = asyncio.create_task(hang())
        await started.wait()
        await _cancel_pipeline_producer(task)
        assert task.done()
        assert task.cancelled()

    asyncio.run(_run())


def test_rollback_uncommitted_turn_replaces_live_context():
    prev = GAME_SESSION.get("context")
    try:
        GAME_SESSION["context"] = {"scene": "during", "hp": 3}
        rollback = {"scene": "before", "hp": 10}
        _rollback_uncommitted_turn(False, rollback)
        assert GAME_SESSION["context"] is rollback
        _rollback_uncommitted_turn(True, {"scene": "should-not-apply"})
        assert GAME_SESSION["context"] is rollback
        assert GAME_SESSION["context"]["hp"] == 10
    finally:
        if prev is None:
            GAME_SESSION.pop("context", None)
        else:
            GAME_SESSION["context"] = prev
