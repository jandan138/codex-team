from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional
from uuid import uuid4

from .locks import FileLock
from .process_ops import is_pid_alive
from .retention import utcnow_iso
from .state_store import read_json, write_json


QUEUE_SCHEMA_VERSION = 1
DEFAULT_JOB_PRIORITY = 100
DEFAULT_GLOBAL_CONCURRENCY = 2
DEFAULT_REPO_CONCURRENCY = 1


@dataclass(frozen=True)
class DaemonPaths:
    root: Path
    status_path: Path
    queue_path: Path
    history_path: Path
    leases_dir: Path
    lock_path: Path
    queue_lock_path: Path


def daemon_paths(state_root: Path) -> DaemonPaths:
    root = state_root / "daemon"
    return DaemonPaths(
        root=root,
        status_path=root / "daemon.json",
        queue_path=root / "queue.json",
        history_path=root / "history.jsonl",
        leases_dir=root / "leases",
        lock_path=root / "daemon.lock",
        queue_lock_path=root / "queue.lock",
    )


def ensure_daemon_layout(state_root: Path) -> DaemonPaths:
    paths = daemon_paths(state_root)
    paths.root.mkdir(parents=True, exist_ok=True)
    paths.leases_dir.mkdir(parents=True, exist_ok=True)
    if not paths.queue_path.exists():
        write_json(paths.queue_path, {"schema_version": QUEUE_SCHEMA_VERSION, "jobs": []})
    if not paths.status_path.exists():
        write_json(
            paths.status_path,
            {
                "schema_version": QUEUE_SCHEMA_VERSION,
                "status": "stopped",
                "pid": 0,
                "started_at": "",
                "last_heartbeat_at": "",
                "stop_requested": False,
                "active_jobs": [],
            },
        )
    if not paths.history_path.exists():
        paths.history_path.write_text("", encoding="utf-8")
    return paths


def load_daemon_status(state_root: Path) -> Dict[str, object]:
    paths = ensure_daemon_layout(state_root)
    payload = read_json(paths.status_path)
    payload.setdefault("status", "stopped")
    payload.setdefault("pid", 0)
    payload.setdefault("started_at", "")
    payload.setdefault("last_heartbeat_at", "")
    payload.setdefault("stop_requested", False)
    payload.setdefault("active_jobs", [])
    return payload


def write_daemon_status(state_root: Path, payload: Dict[str, object]) -> None:
    paths = ensure_daemon_layout(state_root)
    write_json(paths.status_path, payload)


def daemon_is_running(state_root: Path) -> bool:
    status = load_daemon_status(state_root)
    return bool(status.get("status") == "running" and is_pid_alive(int(status.get("pid", 0) or 0)))


def append_queue_history(state_root: Path, event_type: str, payload: Dict[str, object]) -> None:
    paths = ensure_daemon_layout(state_root)
    with paths.history_path.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "ts": utcnow_iso(),
                    "type": event_type,
                    "payload": payload,
                },
                ensure_ascii=False,
            )
            + "\n"
        )


def enqueue_job(state_root: Path, job: Dict[str, object]) -> Dict[str, object]:
    paths = ensure_daemon_layout(state_root)
    with FileLock(paths.queue_lock_path):
        queue_doc = read_json(paths.queue_path)
        jobs = list(queue_doc.get("jobs", []))
        payload = {
            "job_id": job.get("job_id") or f"job_{uuid4().hex[:8]}",
            "run_id": job["run_id"],
            "repo_slug": job["repo_slug"],
            "repo_root": job["repo_root"],
            "priority": int(job.get("priority", DEFAULT_JOB_PRIORITY)),
            "submitted_at": job.get("submitted_at") or utcnow_iso(),
            "started_at": job.get("started_at", ""),
            "ended_at": job.get("ended_at", ""),
            "requested_by": job.get("requested_by", "cli"),
            "concurrency_group": job.get("concurrency_group") or job["repo_slug"],
            "scheduler_note": job.get("scheduler_note", ""),
            "status": job.get("status", "queued"),
            "supervisor_pid": int(job.get("supervisor_pid", 0)),
            "cancel_requested": bool(job.get("cancel_requested", False)),
            "task": job["task"],
            "backend": job["backend"],
            "state_dir": job["state_dir"],
            "isolation_mode": job["isolation_mode"],
            "stall_timeout_seconds": float(job["stall_timeout_seconds"]),
            "heartbeat_interval_seconds": float(job["heartbeat_interval_seconds"]),
            "force_team": bool(job.get("force_team", False)),
            "codex_bin": job.get("codex_bin", "codex"),
            "codex_model": job.get("codex_model", ""),
            "codex_extra_arg": list(job.get("codex_extra_arg", [])),
            "auto_replan_on_stall": bool(job.get("auto_replan_on_stall", False)),
            "max_worker_retries": int(job.get("max_worker_retries", 1)),
        }
        jobs.append(payload)
        queue_doc["jobs"] = jobs
        write_json(paths.queue_path, queue_doc)
    append_queue_history(state_root, "job_enqueued", {"job_id": payload["job_id"], "run_id": payload["run_id"]})
    return payload


def load_jobs(state_root: Path) -> List[Dict[str, object]]:
    paths = ensure_daemon_layout(state_root)
    queue_doc = read_json(paths.queue_path)
    jobs = list(queue_doc.get("jobs", []))
    jobs.sort(key=lambda item: (int(item.get("priority", DEFAULT_JOB_PRIORITY)), str(item.get("submitted_at", ""))))
    return jobs


def update_job(state_root: Path, job_id: str, **updates) -> Dict[str, object]:
    paths = ensure_daemon_layout(state_root)
    with FileLock(paths.queue_lock_path):
        queue_doc = read_json(paths.queue_path)
        jobs = list(queue_doc.get("jobs", []))
        for index, job in enumerate(jobs):
            if job.get("job_id") != job_id:
                continue
            updated = dict(job)
            updated.update(updates)
            jobs[index] = updated
            queue_doc["jobs"] = jobs
            write_json(paths.queue_path, queue_doc)
            return updated
    raise FileNotFoundError(f"Job `{job_id}` not found")


def get_job(state_root: Path, job_id: str) -> Dict[str, object]:
    for job in load_jobs(state_root):
        if job.get("job_id") == job_id:
            return job
    raise FileNotFoundError(f"Job `{job_id}` not found")


def cancel_job(state_root: Path, job_id: str) -> Dict[str, object]:
    from .cleanup import mark_run_cancelled

    job = get_job(state_root, job_id)
    if job.get("status") == "queued":
        cancelled = update_job(
            state_root,
            job_id,
            status="cancelled",
            ended_at=utcnow_iso(),
            scheduler_note="cancelled before start",
        )
        mark_run_cancelled(Path(job["state_dir"]) / job["repo_slug"] / job["run_id"], "queue cancellation")
        append_queue_history(state_root, "job_cancelled", {"job_id": job_id, "phase": "queued"})
        return cancelled
    cancelled = update_job(
        state_root,
        job_id,
        cancel_requested=True,
        scheduler_note="cancellation requested for running job",
    )
    append_queue_history(state_root, "job_cancel_requested", {"job_id": job_id, "phase": str(job.get("status", ""))})
    return cancelled


def write_lease(state_root: Path, job: Dict[str, object]) -> None:
    paths = ensure_daemon_layout(state_root)
    lease_path = paths.leases_dir / f"{job['job_id']}.json"
    write_json(
        lease_path,
        {
            "job_id": job["job_id"],
            "run_id": job["run_id"],
            "repo_slug": job["repo_slug"],
            "supervisor_pid": int(job.get("supervisor_pid", 0)),
            "status": job.get("status", ""),
            "updated_at": utcnow_iso(),
        },
    )


def remove_lease(state_root: Path, job_id: str) -> None:
    paths = ensure_daemon_layout(state_root)
    lease_path = paths.leases_dir / f"{job_id}.json"
    if lease_path.exists():
        lease_path.unlink()


def iter_active_jobs(jobs: Iterable[Dict[str, object]]) -> List[Dict[str, object]]:
    return [job for job in jobs if job.get("status") in {"starting", "running"}]


def summarize_queue(jobs: Iterable[Dict[str, object]]) -> Dict[str, int]:
    summary: Dict[str, int] = {}
    for job in jobs:
        status = str(job.get("status", ""))
        summary[status] = summary.get(status, 0) + 1
    return summary
