from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Dict, List

from .cleanup import mark_run_cancelled
from .locks import FileLock
from .process_ops import is_pid_alive, terminate_pid
from .queue_ops import (
    DEFAULT_GLOBAL_CONCURRENCY,
    DEFAULT_REPO_CONCURRENCY,
    append_queue_history,
    daemon_paths,
    ensure_daemon_layout,
    get_job,
    iter_active_jobs,
    load_daemon_status,
    load_jobs,
    remove_lease,
    summarize_queue,
    update_job,
    write_daemon_status,
    write_lease,
)
from .retention import is_terminal_status, utcnow_iso
from .state_store import read_json


def start_daemon_process(state_root: Path) -> int:
    paths = ensure_daemon_layout(state_root)
    status = load_daemon_status(state_root)
    if status.get("status") == "running" and is_pid_alive(int(status.get("pid", 0) or 0)):
        return int(status["pid"])
    cmd = [
        sys.executable,
        "-m",
        "codex_team.cli",
        "daemon",
        "start",
        "--daemon-child",
        "--state-dir",
        str(state_root),
    ]
    log_path = paths.root / "daemon.log"
    with log_path.open("w", encoding="utf-8") as handle:
        process = subprocess.Popen(
            cmd,
            cwd=str(Path.cwd()),
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            env=dict(os.environ),
        )
    return process.pid


def stop_daemon_process(state_root: Path) -> Dict[str, object]:
    status = load_daemon_status(state_root)
    status["stop_requested"] = True
    write_daemon_status(state_root, status)
    return status


def render_daemon_status(state_root: Path) -> str:
    status = load_daemon_status(state_root)
    jobs = load_jobs(state_root)
    lines = [
        f"Daemon status: {status.get('status', 'stopped')}",
        f"Daemon PID: {status.get('pid', 0)}",
        f"Started at: {status.get('started_at', '') or '(not started)'}",
        f"Last heartbeat: {status.get('last_heartbeat_at', '') or '(unknown)'}",
        f"Stop requested: {'yes' if status.get('stop_requested') else 'no'}",
        f"Queue summary: {summarize_queue(jobs)}",
    ]
    return "\n".join(lines)


def run_daemon_loop(state_root: Path, poll_interval_seconds: float = 0.2) -> int:
    state_root = state_root.resolve()
    paths = ensure_daemon_layout(state_root)
    with FileLock(paths.lock_path, blocking=False):
        status = load_daemon_status(state_root)
        status.update(
            {
                "status": "running",
                "pid": os.getpid(),
                "started_at": status.get("started_at") or utcnow_iso(),
                "last_heartbeat_at": utcnow_iso(),
                "stop_requested": False,
            }
        )
        write_daemon_status(state_root, status)
        append_queue_history(state_root, "daemon_started", {"pid": os.getpid()})
        try:
            while True:
                jobs = load_jobs(state_root)
                _reconcile_jobs(state_root, jobs)
                jobs = load_jobs(state_root)
                status = load_daemon_status(state_root)
                if status.get("stop_requested") and not iter_active_jobs(jobs):
                    break
                _dispatch_jobs(state_root, jobs)
                latest = load_daemon_status(state_root)
                latest["status"] = "running"
                latest["pid"] = os.getpid()
                latest["last_heartbeat_at"] = utcnow_iso()
                latest["active_jobs"] = [job["job_id"] for job in iter_active_jobs(load_jobs(state_root))]
                write_daemon_status(state_root, latest)
                time.sleep(poll_interval_seconds)
        finally:
            final_status = load_daemon_status(state_root)
            final_status["status"] = "stopped"
            final_status["last_heartbeat_at"] = utcnow_iso()
            final_status["pid"] = 0
            final_status["active_jobs"] = []
            write_daemon_status(state_root, final_status)
            append_queue_history(state_root, "daemon_stopped", {})
    return 0


def _dispatch_jobs(state_root: Path, jobs: List[Dict[str, object]]) -> None:
    active_jobs = [job for job in jobs if job.get("status") in {"starting", "running"} and is_pid_alive(int(job.get("supervisor_pid", 0) or 0))]
    active_by_repo: Dict[str, int] = {}
    for job in active_jobs:
        active_by_repo[str(job.get("repo_slug", ""))] = active_by_repo.get(str(job.get("repo_slug", "")), 0) + 1
    if len(active_jobs) >= DEFAULT_GLOBAL_CONCURRENCY:
        return
    for job in jobs:
        if job.get("status") != "queued":
            continue
        repo_slug = str(job.get("repo_slug", ""))
        if active_by_repo.get(repo_slug, 0) >= DEFAULT_REPO_CONCURRENCY:
            continue
        pid = _launch_job(state_root, job)
        update_job(
            state_root,
            str(job["job_id"]),
            status="running",
            started_at=job.get("started_at") or utcnow_iso(),
            supervisor_pid=pid,
        )
        started_job = get_job(state_root, str(job["job_id"]))
        write_lease(state_root, started_job)
        append_queue_history(
            state_root,
            "job_started",
            {"job_id": job["job_id"], "run_id": job["run_id"], "supervisor_pid": pid},
        )
        active_jobs.append(started_job)
        active_by_repo[repo_slug] = active_by_repo.get(repo_slug, 0) + 1
        if len(active_jobs) >= DEFAULT_GLOBAL_CONCURRENCY:
            break


def _reconcile_jobs(state_root: Path, jobs: List[Dict[str, object]]) -> None:
    for job in jobs:
        job_id = str(job["job_id"])
        status = str(job.get("status", ""))
        pid = int(job.get("supervisor_pid", 0) or 0)
        if status == "queued":
            continue
        if status == "cancelled":
            remove_lease(state_root, job_id)
            continue
        if status in {"starting", "running"} and bool(job.get("cancel_requested")) and pid:
            terminate_pid(pid)
        if status in {"starting", "running"} and pid and is_pid_alive(pid):
            continue
        run_dir = Path(job["state_dir"]) / job["repo_slug"] / job["run_id"]
        summary_path = run_dir / "summary.json"
        run_status = ""
        if summary_path.exists():
            run_status = str(read_json(summary_path).get("status", ""))
        if bool(job.get("cancel_requested")):
            mark_run_cancelled(run_dir, "daemon cancellation")
            update_job(state_root, job_id, status="cancelled", ended_at=utcnow_iso(), scheduler_note="cancelled while running")
            append_queue_history(state_root, "job_cancelled", {"job_id": job_id, "phase": "running"})
            remove_lease(state_root, job_id)
            continue
        if is_terminal_status(run_status):
            update_job(state_root, job_id, status=run_status, ended_at=utcnow_iso(), scheduler_note=f"run finished with {run_status}")
            append_queue_history(state_root, "job_finished", {"job_id": job_id, "status": run_status})
            remove_lease(state_root, job_id)
            continue
        update_job(state_root, job_id, status="abandoned", ended_at=utcnow_iso(), scheduler_note="supervisor disappeared before terminal state")
        append_queue_history(state_root, "job_abandoned", {"job_id": job_id})
        remove_lease(state_root, job_id)


def _launch_job(state_root: Path, job: Dict[str, object]) -> int:
    run_dir = Path(job["state_dir"]) / job["repo_slug"] / job["run_id"]
    run_dir.mkdir(parents=True, exist_ok=True)
    supervisor_log = run_dir / "supervisor.log"
    cmd = [
        sys.executable,
        "-m",
        "codex_team.cli",
        "run",
        "--detached-child",
        "--run-id",
        str(job["run_id"]),
        "--repo",
        str(job["repo_root"]),
        "--backend",
        str(job["backend"]),
        "--state-dir",
        str(job["state_dir"]),
        "--isolation",
        str(job["isolation_mode"]),
        "--stall-timeout",
        str(job["stall_timeout_seconds"]),
        "--heartbeat-interval",
        str(job["heartbeat_interval_seconds"]),
        "--max-worker-retries",
        str(job.get("max_worker_retries", 1)),
    ]
    if job.get("auto_replan_on_stall"):
        cmd.append("--auto-replan-on-stall")
    if str(job.get("codex_bin", "codex")) != "codex":
        cmd.extend(["--codex-bin", str(job["codex_bin"])])
    if str(job.get("codex_model", "")):
        cmd.extend(["--codex-model", str(job["codex_model"])])
    for extra in job.get("codex_extra_arg", []):
        cmd.extend(["--codex-extra-arg", str(extra)])
    if job.get("force_team"):
        cmd.append("--force-team")
    cmd.append(str(job["task"]))
    with supervisor_log.open("a", encoding="utf-8") as handle:
        process = subprocess.Popen(
            cmd,
            cwd=str(job["repo_root"]),
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            env=dict(os.environ),
        )
    return process.pid
