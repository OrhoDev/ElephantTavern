"""Retry a Release desktop run when GitHub never assigned a hosted runner.

GitHub cancels a job that waits about 15 minutes without a runner. That job is
`cancelled`, has no steps, and carries this annotation:

    The job was not acquired by Runner of type hosted even after multiple attempts

A real build failure, a person cancelling a job that already started, or a
newer run of the same tag is left alone. Re-running failed jobs keeps the
Windows and Intel artifacts that already succeeded and runs the skipped
publish job afterward.

    python scripts/rerun_unacquired_jobs.py --run-id 51114547169 --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass

API = "https://api.github.com"
UNACQUIRED = (
    "The job was not acquired by Runner of type hosted even after multiple attempts"
)
MAX_ATTEMPTS = 4
WORKFLOW_FILE = "release-desktop.yml"


@dataclass(frozen=True)
class Decision:
    retry: bool
    reason: str
    jobs: tuple[str, ...] = ()


def decide_retry(
    run: dict,
    jobs: list[dict],
    annotations: dict[int, list[str]],
    *,
    repository: str,
    newer_run: bool,
) -> Decision:
    """Return whether this completed run should be retried."""
    if run.get("status") != "completed":
        return Decision(False, f"run status is {run.get('status')}")
    if run.get("conclusion") == "success":
        return Decision(False, "run already succeeded")
    attempt = int(run.get("run_attempt") or 1)
    if attempt >= MAX_ATTEMPTS:
        return Decision(False, f"run attempt {attempt} reached the retry limit")
    if newer_run:
        return Decision(False, "a newer Release desktop run superseded this one")

    head_repo = ((run.get("head_repository") or {}).get("full_name") or "").strip()
    if head_repo and head_repo.lower() != repository.lower():
        return Decision(False, f"run head repository is {head_repo}")

    unacquired: list[str] = []
    blockers: list[str] = []
    for job in jobs:
        conclusion = job.get("conclusion")
        name = str(job.get("name") or job.get("id"))
        if conclusion in {"success", "skipped", "neutral"}:
            continue
        if conclusion == "failure" or conclusion == "timed_out":
            blockers.append(f"{name} concluded {conclusion}")
            continue
        if conclusion != "cancelled":
            blockers.append(f"{name} concluded {conclusion}")
            continue
        if not _never_started(job):
            blockers.append(f"{name} was cancelled after it started")
            continue
        messages = annotations.get(int(job["id"]), [])
        if not any(UNACQUIRED in message for message in messages):
            blockers.append(f"{name} was cancelled without the unacquired-runner annotation")
            continue
        unacquired.append(name)

    if blockers:
        return Decision(False, "; ".join(blockers))
    if not unacquired:
        return Decision(False, "no job was cancelled before a runner was assigned")
    return Decision(True, "retry jobs GitHub never assigned a runner", tuple(unacquired))


def _never_started(job: dict) -> bool:
    steps = job.get("steps") or []
    runner_id = job.get("runner_id")
    return not steps and runner_id in {None, 0}


def _request(url: str, token: str | None, method: str = "GET") -> tuple[int, object]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ElephantTavern-rerun-unacquired",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request) as response:
            body = response.read().decode("utf-8")
            return response.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(body) if body else {}
        except json.JSONDecodeError:
            payload = {"message": body}
        return exc.code, payload


def _paginate(url: str, token: str | None, key: str) -> list[dict]:
    items: list[dict] = []
    page = 1
    while True:
        sep = "&" if "?" in url else "?"
        status, payload = _request(f"{url}{sep}per_page=100&page={page}", token)
        if status != 200 or not isinstance(payload, dict):
            raise RuntimeError(f"GitHub API {status} for {url}: {payload}")
        batch = payload.get(key) or []
        items.extend(batch)
        if len(batch) < 100:
            return items
        page += 1


def _newer_run_exists(repository: str, run: dict, token: str | None) -> bool:
    workflow_id = run.get("workflow_id")
    url = f"{API}/repos/{repository}/actions/workflows/{workflow_id}/runs"
    runs = _paginate(url, token, "workflow_runs")
    created = str(run.get("created_at") or "")
    branch = run.get("head_branch")
    run_id = run.get("id")
    for other in runs:
        if other.get("id") == run_id:
            continue
        if other.get("head_branch") != branch:
            continue
        if str(other.get("created_at") or "") > created:
            return True
    return False


def retry_run(repository: str, run_id: int, token: str | None, *, dry_run: bool) -> Decision:
    status, run = _request(f"{API}/repos/{repository}/actions/runs/{run_id}", token)
    if status != 200 or not isinstance(run, dict):
        raise RuntimeError(f"could not read run {run_id}: {status} {run}")
    path = str(run.get("path") or "")
    if not path.endswith(WORKFLOW_FILE):
        return Decision(False, f"run {run_id} is {path or 'an unknown workflow'}")

    jobs = _paginate(
        f"{API}/repos/{repository}/actions/runs/{run_id}/jobs?filter=latest",
        token,
        "jobs",
    )
    annotations: dict[int, list[str]] = {}
    for job in jobs:
        if job.get("conclusion") != "cancelled" or not _never_started(job):
            continue
        job_id = int(job["id"])
        ann_status, payload = _request(
            f"{API}/repos/{repository}/check-runs/{job_id}/annotations",
            token,
        )
        if ann_status != 200 or not isinstance(payload, list):
            raise RuntimeError(f"could not read annotations for job {job_id}: {ann_status}")
        annotations[job_id] = [str(item.get("message") or "") for item in payload]

    decision = decide_retry(
        run,
        jobs,
        annotations,
        repository=repository,
        newer_run=_newer_run_exists(repository, run, token),
    )
    if not decision.retry or dry_run:
        return decision
    if not token:
        raise RuntimeError("GH_TOKEN or GITHUB_TOKEN is required to re-run jobs")

    post_status, payload = _request(
        f"{API}/repos/{repository}/actions/runs/{run_id}/rerun-failed-jobs",
        token,
        method="POST",
    )
    if post_status == 201:
        return decision
    message = payload.get("message") if isinstance(payload, dict) else payload
    if post_status == 403 and "already running" in str(message).lower():
        return Decision(False, "run is already running")
    raise RuntimeError(f"re-run failed: {post_status} {payload}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not args.repository:
        print("GITHUB_REPOSITORY or --repository is required", file=sys.stderr)
        return 2
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    try:
        decision = retry_run(args.repository, args.run_id, token, dry_run=args.dry_run)
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1
    prefix = "would retry" if decision.retry and args.dry_run else (
        "retrying" if decision.retry else "leaving"
    )
    jobs = f" ({', '.join(decision.jobs)})" if decision.jobs else ""
    print(f"{prefix} run {args.run_id}: {decision.reason}{jobs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
