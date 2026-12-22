"""Release retries only jobs GitHub cancelled before assigning a runner."""

from scripts.rerun_unacquired_jobs import UNACQUIRED, decide_retry

REPO = "OrhoDev/ElephantTavern"


def _run(**overrides):
    run = {
        "id": 11,
        "status": "completed",
        "conclusion": "failure",
        "run_attempt": 1,
        "head_repository": {"full_name": REPO},
    }
    run.update(overrides)
    return run


def _job(job_id, name, conclusion, *, steps=None, runner_id=0):
    return {
        "id": job_id,
        "name": name,
        "conclusion": conclusion,
        "steps": [] if steps is None else steps,
        "runner_id": runner_id,
    }


def test_retries_only_the_unacquired_silicon_job():
    jobs = [
        _job(1, "build (windows-latest, win, win-x64)", "success", steps=[{"name": "build"}], runner_id=9),
        _job(2, "build (macos-15-intel, mac, mac-x64)", "success", steps=[{"name": "build"}], runner_id=8),
        _job(3, "build (macos-15, mac, mac-arm64)", "cancelled"),
        _job(4, "release", "skipped", runner_id=None),
    ]
    decision = decide_retry(
        _run(),
        jobs,
        {3: [UNACQUIRED, "Due to capacity constraints, jobs targeting macOS arm64 runners may experience longer queue times."]},
        repository=REPO,
        newer_run=False,
    )
    assert decision.retry is True
    assert decision.jobs == ("build (macos-15, mac, mac-arm64)",)


def test_leaves_a_real_build_failure_alone():
    jobs = [
        _job(1, "build (windows-latest, win, win-x64)", "failure", steps=[{"name": "build"}], runner_id=9),
        _job(3, "build (macos-15, mac, mac-arm64)", "cancelled"),
    ]
    decision = decide_retry(
        _run(),
        jobs,
        {3: [UNACQUIRED]},
        repository=REPO,
        newer_run=False,
    )
    assert decision.retry is False
    assert "failure" in decision.reason


def test_leaves_a_started_job_that_was_cancelled():
    jobs = [
        _job(
            3,
            "build (macos-15, mac, mac-arm64)",
            "cancelled",
            steps=[{"name": "PyInstaller + macOS DMG"}],
            runner_id=7,
        )
    ]
    decision = decide_retry(_run(), jobs, {3: [UNACQUIRED]}, repository=REPO, newer_run=False)
    assert decision.retry is False
    assert "after it started" in decision.reason


def test_requires_the_unacquired_annotation():
    jobs = [_job(3, "build (macos-15, mac, mac-arm64)", "cancelled")]
    decision = decide_retry(
        _run(),
        jobs,
        {3: ["Due to capacity constraints, jobs targeting macOS arm64 runners may experience longer queue times."]},
        repository=REPO,
        newer_run=False,
    )
    assert decision.retry is False
    assert "annotation" in decision.reason


def test_stops_after_the_attempt_limit_and_when_a_newer_run_exists():
    jobs = [_job(3, "build (macos-15, mac, mac-arm64)", "cancelled")]
    notes = {3: [UNACQUIRED]}
    limited = decide_retry(_run(run_attempt=4), jobs, notes, repository=REPO, newer_run=False)
    newer = decide_retry(_run(), jobs, notes, repository=REPO, newer_run=True)
    assert limited.retry is False
    assert newer.retry is False
