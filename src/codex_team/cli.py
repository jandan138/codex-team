from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from .cleanup import gc_runs
from .classifier import classify_task
from .contracts import Plan, Stage, WorkerSpec, plan_to_dict
from .daemon import render_daemon_status, run_daemon_loop, start_daemon_process, stop_daemon_process
from .merge_ops import (
    apply_safe_merge,
    lead_resolve_merge,
    render_merge_plan,
    resolve_merge_plan,
    write_merge_report,
)
from .planner import build_plan, render_preview
from .profiles import resolve_profile
from .queue_ops import cancel_job, daemon_is_running, enqueue_job, load_jobs
from .run_ops import (
    compute_resume_stage_index,
    load_latest_run,
    load_run,
    render_events_log,
    render_worker_log,
    render_resume_preview,
    render_status,
    replan_run,
    resolve_loaded_run,
    resume_run,
)
from .runtime import SupervisorRuntime
from .state_store import build_run_id, build_run_root, default_state_root, write_json
from .worker import CodexExecWorkerBackend, DryRunWorkerBackend


def add_backend_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--backend",
        choices=("dry-run", "codex"),
        default="dry-run",
        help="Worker execution backend",
    )
    parser.add_argument(
        "--state-dir",
        default=str(default_state_root()),
        help="Directory for codex-team runtime state",
    )
    parser.add_argument(
        "--codex-bin",
        default="codex",
        help="Codex binary to use when backend=codex",
    )
    parser.add_argument(
        "--codex-model",
        default="",
        help="Optional model override for backend=codex",
    )
    parser.add_argument(
        "--codex-extra-arg",
        action="append",
        default=[],
        help="Extra argument forwarded to `codex exec` when backend=codex",
    )
    parser.add_argument(
        "--isolation",
        choices=("auto", "none", "worktree"),
        default="auto",
        help="Workspace isolation strategy for worker execution",
    )
    parser.add_argument(
        "--stall-timeout",
        type=float,
        default=300.0,
        help="Seconds without completion before a worker is marked stalled; 0 disables stall timeout",
    )
    parser.add_argument(
        "--heartbeat-interval",
        type=float,
        default=5.0,
        help="Seconds between liveness heartbeats while a worker is running",
    )
    parser.add_argument(
        "--max-worker-retries",
        type=int,
        default=1,
        help="Automatic retry budget for worktree-isolated stalled workers",
    )
    parser.add_argument(
        "--auto-replan-on-stall",
        action="store_true",
        help="Automatically create a replanned run when a run ends stalled",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codex-team",
        description="Planner-first team workflow bootstrap for Codex",
    )
    subparsers = parser.add_subparsers(dest="command")

    run_parser = subparsers.add_parser("run", help="Plan and execute a task")
    run_parser.add_argument("task", nargs="?", help="Task description")
    run_parser.add_argument("--repo", default=os.getcwd(), help="Target repository root")
    run_parser.add_argument(
        "--force-team",
        action="store_true",
        help="Force team mode regardless of triviality",
    )
    run_parser.add_argument(
        "--profile-info",
        action="store_true",
        help="Show profile resolution for the given repository and exit",
    )
    run_parser.add_argument(
        "--plan-only",
        action="store_true",
        help="Generate the planning preview only",
    )
    run_parser.add_argument(
        "--detach",
        action="store_true",
        help="Launch the supervisor in the background and return immediately",
    )
    run_parser.add_argument(
        "--priority",
        type=int,
        default=100,
        help="Queue priority used when submitting to a running daemon",
    )
    run_parser.add_argument(
        "--detached-child",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    run_parser.add_argument(
        "--run-id",
        default="",
        help=argparse.SUPPRESS,
    )
    add_backend_args(run_parser)

    status_parser = subparsers.add_parser("status", help="Inspect a previous run")
    status_parser.add_argument("run_id", nargs="?", help="Run ID to inspect")
    status_parser.add_argument("--latest", action="store_true", help="Inspect the latest run for a repo")
    status_parser.add_argument("--repo", default=os.getcwd(), help="Repository root used with --latest")
    status_parser.add_argument(
        "--state-dir",
        default=str(default_state_root()),
        help="Directory for codex-team runtime state",
    )

    watch_parser = subparsers.add_parser("watch", help="Watch a run until completion or timeout")
    watch_parser.add_argument("run_id", nargs="?", help="Run ID to watch")
    watch_parser.add_argument("--latest", action="store_true", help="Watch the latest run for a repo")
    watch_parser.add_argument("--repo", default=os.getcwd(), help="Repository root used with --latest")
    watch_parser.add_argument(
        "--state-dir",
        default=str(default_state_root()),
        help="Directory for codex-team runtime state",
    )
    watch_parser.add_argument("--interval", type=float, default=1.0, help="Polling interval in seconds")
    watch_parser.add_argument("--timeout", type=float, default=30.0, help="Maximum watch duration in seconds")
    watch_parser.add_argument(
        "--iterations",
        type=int,
        default=0,
        help="Maximum number of polling iterations; 0 means unlimited until timeout/final status",
    )
    watch_parser.add_argument(
        "--show-events",
        action="store_true",
        help="Also print newly appended event lines while watching",
    )

    logs_parser = subparsers.add_parser("logs", help="Read persisted run logs")
    logs_parser.add_argument("run_id", nargs="?", help="Run ID to inspect")
    logs_parser.add_argument("--latest", action="store_true", help="Read logs from the latest run for a repo")
    logs_parser.add_argument("--repo", default=os.getcwd(), help="Repository root used with --latest")
    logs_parser.add_argument(
        "--state-dir",
        default=str(default_state_root()),
        help="Directory for codex-team runtime state",
    )
    logs_parser.add_argument(
        "--kind",
        choices=(
            "events",
            "message",
            "stdout",
            "stderr",
            "result",
            "heartbeat",
            "heartbeat-history",
            "context",
            "handoff",
            "validation-plan",
            "validation-results",
            "validation-log",
        ),
        default="events",
        help="Log kind to print",
    )
    logs_parser.add_argument("--stage", default="", help="Stage id when selecting a worker log")
    logs_parser.add_argument("--worker", default="", help="Worker role when selecting a worker log")
    logs_parser.add_argument("--tail", type=int, default=0, help="Tail the last N events when kind=events")

    merge_parser = subparsers.add_parser("merge", help="Inspect or apply worktree merge artifacts")
    merge_parser.add_argument("run_id", nargs="?", help="Run ID to inspect or merge")
    merge_parser.add_argument("--latest", action="store_true", help="Use the latest run for a repo")
    merge_parser.add_argument("--repo", default=os.getcwd(), help="Repository root used with --latest")
    merge_parser.add_argument(
        "--state-dir",
        default=str(default_state_root()),
        help="Directory for codex-team runtime state",
    )
    merge_parser.add_argument(
        "--strategy",
        choices=("plan", "report", "apply-safe", "lead-resolve"),
        default="plan",
        help="Merge strategy",
    )
    merge_parser.add_argument(
        "--backend",
        choices=("dry-run", "codex"),
        default="dry-run",
        help="Worker execution backend for lead-resolve",
    )
    merge_parser.add_argument(
        "--codex-bin",
        default="codex",
        help="Codex binary to use when backend=codex",
    )
    merge_parser.add_argument(
        "--codex-model",
        default="",
        help="Optional model override for backend=codex",
    )
    merge_parser.add_argument(
        "--codex-extra-arg",
        action="append",
        default=[],
        help="Extra argument forwarded to `codex exec` during lead-resolve",
    )
    merge_parser.add_argument("--stall-timeout", type=float, default=300.0, help="Worker stall timeout for lead-resolve")
    merge_parser.add_argument(
        "--heartbeat-interval",
        type=float,
        default=5.0,
        help="Heartbeat interval for lead-resolve",
    )

    resume_parser = subparsers.add_parser("resume", help="Resume a failed or partial run")
    resume_parser.add_argument("run_id", help="Run ID to resume")
    add_backend_args(resume_parser)

    replan_parser = subparsers.add_parser("replan", help="Create a new plan version from a prior run")
    replan_parser.add_argument("run_id", help="Run ID to replan from")
    replan_parser.add_argument("task", nargs="?", help="Optional replacement task")
    replan_parser.add_argument("--reason", default="manual replan", help="Reason for replanning")
    add_backend_args(replan_parser)

    gc_parser = subparsers.add_parser("gc", help="Garbage collect expired run artifacts")
    gc_parser.add_argument("--repo", default="", help="Optional repository root to scope GC")
    gc_parser.add_argument(
        "--state-dir",
        default=str(default_state_root()),
        help="Directory for codex-team runtime state",
    )
    gc_parser.add_argument("--dry-run", action="store_true", help="Show GC actions without deleting anything")

    daemon_parser = subparsers.add_parser("daemon", help="Manage the scheduler daemon")
    daemon_subparsers = daemon_parser.add_subparsers(dest="daemon_command")
    daemon_start = daemon_subparsers.add_parser("start", help="Start the scheduler daemon")
    daemon_start.add_argument(
        "--state-dir",
        default=str(default_state_root()),
        help="Directory for codex-team runtime state",
    )
    daemon_start.add_argument("--daemon-child", action="store_true", help=argparse.SUPPRESS)
    daemon_stop = daemon_subparsers.add_parser("stop", help="Stop the scheduler daemon")
    daemon_stop.add_argument(
        "--state-dir",
        default=str(default_state_root()),
        help="Directory for codex-team runtime state",
    )
    daemon_status = daemon_subparsers.add_parser("status", help="Inspect the scheduler daemon")
    daemon_status.add_argument(
        "--state-dir",
        default=str(default_state_root()),
        help="Directory for codex-team runtime state",
    )

    queue_parser = subparsers.add_parser("queue", help="Inspect or control queued jobs")
    queue_subparsers = queue_parser.add_subparsers(dest="queue_command")
    queue_ls = queue_subparsers.add_parser("ls", help="List queued jobs")
    queue_ls.add_argument(
        "--state-dir",
        default=str(default_state_root()),
        help="Directory for codex-team runtime state",
    )
    queue_cancel = queue_subparsers.add_parser("cancel", help="Cancel a queued or running job")
    queue_cancel.add_argument("job_id", help="Job ID to cancel")
    queue_cancel.add_argument(
        "--state-dir",
        default=str(default_state_root()),
        help="Directory for codex-team runtime state",
    )

    smoke_parser = subparsers.add_parser("smoke-worktree", help="Run a clean-repo real multi-worker worktree smoke")
    smoke_parser.add_argument("--repo", default=os.getcwd(), help="Target repository root")
    smoke_parser.add_argument(
        "--state-dir",
        default=str(default_state_root()),
        help="Directory for codex-team runtime state",
    )
    smoke_parser.add_argument(
        "--backend",
        choices=("dry-run", "codex"),
        default="codex",
        help="Worker execution backend for the smoke run",
    )
    smoke_parser.add_argument(
        "--codex-bin",
        default="codex",
        help="Codex binary to use when backend=codex",
    )
    smoke_parser.add_argument(
        "--codex-model",
        default="",
        help="Optional model override for backend=codex",
    )
    smoke_parser.add_argument(
        "--codex-extra-arg",
        action="append",
        default=[],
        help="Extra argument forwarded to `codex exec` when backend=codex",
    )
    smoke_parser.add_argument("--stall-timeout", type=float, default=180.0, help="Worker stall timeout for the smoke run")
    smoke_parser.add_argument(
        "--task",
        default="agent team 调研当前仓库是否存在 tests 目录，只用两句话总结",
        help="Task used for the smoke run",
    )

    return parser


def normalize_argv(argv: list[str]) -> list[str]:
    commands = {"run", "status", "watch", "logs", "merge", "resume", "replan", "smoke-worktree", "gc", "daemon", "queue"}
    if not argv:
        return ["run"]
    if argv[0] in {"-h", "--help"}:
        return argv
    if argv[0] in commands:
        return argv
    return ["run", *argv]


def build_backend(args):
    if getattr(args, "backend", "dry-run") == "codex":
        return CodexExecWorkerBackend(
            codex_bin=args.codex_bin,
            model=args.codex_model or None,
            extra_args=args.codex_extra_arg,
        )
    return DryRunWorkerBackend()


def build_runtime(args) -> SupervisorRuntime:
    return SupervisorRuntime(
        backend=build_backend(args),
        state_root=Path(args.state_dir),
        isolation_mode=getattr(args, "isolation", "auto"),
        stall_timeout_seconds=getattr(args, "stall_timeout", 300.0),
        heartbeat_interval_seconds=getattr(args, "heartbeat_interval", 5.0),
        max_worker_retries=getattr(args, "max_worker_retries", 1),
    )


def print_run_result(result) -> None:
    print("")
    print(f"Run ID: {result.run_id}")
    print(f"Status: {result.status}")
    print(f"Backend: {result.backend}")
    print(f"Run dir: {result.run_dir}")
    if result.parent_run_id:
        print(f"Parent run: {result.parent_run_id}")
    print(f"Plan version: {result.plan_version}")
    print(f"Isolation: {result.isolation_mode}")
    print(f"Stall timeout: {result.stall_timeout_seconds}")
    print(f"Heartbeat interval: {result.heartbeat_interval_seconds}")
    print(f"Max worker retries: {getattr(result, 'max_worker_retries', 'n/a') if hasattr(result, 'max_worker_retries') else 'n/a'}")
    if result.replan_required:
        print("Replan required: yes")
    if getattr(result, "retention_class", ""):
        print(f"Retention class: {result.retention_class}")
    if getattr(result, "job_id", ""):
        print(f"Job ID: {result.job_id}")


def main() -> int:
    parser = build_parser()
    args = parser.parse_args(normalize_argv(sys.argv[1:]))
    try:
        if args.command == "status":
            state_root = Path(args.state_dir)
            if args.latest:
                loaded = load_latest_run(state_root, Path(args.repo))
            else:
                if not args.run_id:
                    parser.error("status requires a run_id or --latest")
                loaded = load_run(state_root, args.run_id)
            print(render_status(loaded))
            return 0

        if args.command == "watch":
            state_root = Path(args.state_dir)
            started = time.monotonic()
            iteration = 0
            last_status_block = ""
            last_event_count = 0
            while True:
                loaded = resolve_loaded_run(
                    state_root=state_root,
                    run_id=args.run_id,
                    repo_root=Path(args.repo),
                    latest=args.latest,
                )
                status_block = render_status(loaded)
                if status_block != last_status_block:
                    if last_status_block:
                        print("")
                    print(status_block)
                    last_status_block = status_block
                if args.show_events:
                    events = render_events_log(loaded).splitlines()
                    new_events = events[last_event_count:]
                    if new_events:
                        if status_block == last_status_block:
                            print("")
                        print("Events:")
                        for line in new_events:
                            print(line)
                        last_event_count = len(events)
                current_status = loaded.summary.get("status", "")
                iteration += 1
                if current_status in {"completed", "failed", "stalled", "cancelled", "abandoned"}:
                    return 0
                if args.iterations and iteration >= args.iterations:
                    return 0
                if time.monotonic() - started >= args.timeout:
                    return 0
                time.sleep(args.interval)

        if args.command == "logs":
            state_root = Path(args.state_dir)
            loaded = resolve_loaded_run(
                state_root=state_root,
                run_id=args.run_id,
                repo_root=Path(args.repo),
                latest=args.latest,
            )
            if args.kind == "events":
                print(render_events_log(loaded, tail=args.tail))
            else:
                print(
                    render_worker_log(
                        loaded,
                        stage_id=args.stage or None,
                        role=args.worker or None,
                        kind=args.kind,
                    )
                )
            return 0

        if args.command == "merge":
            state_root = Path(args.state_dir)
            loaded, merge_plan = resolve_merge_plan(
                state_root=state_root,
                run_id=args.run_id,
                repo_root=Path(args.repo),
                latest=args.latest,
            )
            if args.strategy == "plan":
                print(render_merge_plan(merge_plan))
                return 0
            if args.strategy == "report":
                report = write_merge_report(loaded)
                print(render_merge_plan(merge_plan))
                print("")
                print(f"Report path: {loaded.run_dir / 'merge_report.json'}")
                print(f"Blocked patches: {len(report['blocked_patches'])}")
                return 0
            if args.strategy == "lead-resolve":
                result = lead_resolve_merge(
                    loaded,
                    backend=build_backend(args),
                    stall_timeout_seconds=args.stall_timeout,
                    heartbeat_interval_seconds=args.heartbeat_interval,
                )
                print(f"Run ID: {result['run_id']}")
                print(f"Resolver worktree: {result['resolver_worktree']}")
                print(f"Resolution artifact: {loaded.run_dir / 'merge_resolution.json'}")
                print(f"Lead status: {result['worker_result']['status']}")
                return 0
            result = apply_safe_merge(loaded)
            print(f"Run ID: {result['run_id']}")
            print(f"Strategy: {result['strategy']}")
            print(f"Repo root: {result['repo_root']}")
            print(f"Applied patches: {len(result['applied'])}")
            for item in result["applied"]:
                print(f"- {item['stage_id']}:{item['role']}")
            return 0

        if args.command == "resume":
            state_root = Path(args.state_dir)
            loaded = load_run(state_root, args.run_id)
            start_stage_index = compute_resume_stage_index(loaded)
            if start_stage_index is None:
                print(f"Run `{args.run_id}` is already complete; nothing to resume.")
                return 0
            print(render_resume_preview(loaded, start_stage_index))
            result = resume_run(
                state_root=state_root,
                backend=build_backend(args),
                run_id=args.run_id,
                isolation_mode=args.isolation,
                stall_timeout_seconds=args.stall_timeout,
                heartbeat_interval_seconds=args.heartbeat_interval,
                max_worker_retries=args.max_worker_retries,
            )
            if result is None:
                print(f"Run `{args.run_id}` is already complete; nothing to resume.")
                return 0
            print_run_result(result)
            _maybe_auto_replan(args, result)
            return 0

        if args.command == "replan":
            state_root = Path(args.state_dir)
            loaded = load_run(state_root, args.run_id)
            task = args.task or loaded.plan_record["task"]
            classification = classify_task(task, repo_slug=loaded.plan.repo_slug, force_team=loaded.plan.mode == "team")
            plan = build_plan(classification, repo_root=loaded.repo_root, task=task)
            print(render_preview(plan))
            result = replan_run(
                state_root=state_root,
                backend=build_backend(args),
                run_id=args.run_id,
                task_override=args.task,
                reason=args.reason,
                isolation_mode=args.isolation,
                stall_timeout_seconds=args.stall_timeout,
                heartbeat_interval_seconds=args.heartbeat_interval,
                max_worker_retries=args.max_worker_retries,
            )
            print_run_result(result)
            return 0

        if args.command == "gc":
            repo_root = Path(args.repo).resolve() if args.repo else None
            report = gc_runs(
                state_root=Path(args.state_dir),
                repo_root=repo_root,
                dry_run=args.dry_run,
            )
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return 0

        if args.command == "daemon":
            state_root = Path(args.state_dir)
            if args.daemon_command == "start":
                if args.daemon_child:
                    return run_daemon_loop(state_root)
                pid = start_daemon_process(state_root)
                print(f"Daemon PID: {pid}")
                return 0
            if args.daemon_command == "stop":
                status = stop_daemon_process(state_root)
                print(f"Stop requested for daemon PID: {status.get('pid', 0)}")
                return 0
            if args.daemon_command == "status":
                print(render_daemon_status(state_root))
                return 0
            parser.error("daemon requires start, stop, or status")

        if args.command == "queue":
            state_root = Path(args.state_dir)
            if args.queue_command == "ls":
                jobs = load_jobs(state_root)
                print(_render_queue_listing(jobs))
                return 0
            if args.queue_command == "cancel":
                job = cancel_job(state_root, args.job_id)
                print(f"Job ID: {job['job_id']}")
                print(f"Status: {job['status']}")
                return 0
            parser.error("queue requires ls or cancel")

        if args.command == "smoke-worktree":
            repo_root = Path(args.repo).resolve()
            profile = resolve_profile(repo_root)
            if not _repo_is_clean(repo_root):
                raise ValueError("worktree smoke requires a clean repository")
            task = args.task
            plan = Plan(
                mode="team",
                reason="clean-repo worktree smoke",
                workflow="research",
                repo_slug=profile.repo_slug,
                stages=(
                    Stage(
                        "parallel-check",
                        "parallel",
                        (
                            WorkerSpec("researcher", "Check whether the repository has a tests directory and summarize."),
                            WorkerSpec("code-reviewer", "Independently verify whether the repository has a tests directory."),
                        ),
                        "Run two read-only workers in parallel under isolated worktrees.",
                    ),
                    Stage(
                        "synthesis",
                        "serial",
                        (WorkerSpec("lead-planner", "Summarize the smoke run outcome in two sentences."),),
                        "Synthesize the parallel worker findings.",
                    ),
                ),
                wait_strategy="Patient barrier wait for smoke validation.",
                replanning_rule="Smoke runs do not replan automatically.",
            )
            print(render_preview(plan))
            runtime = SupervisorRuntime(
                backend=build_backend(args),
                state_root=Path(args.state_dir),
                isolation_mode="worktree",
                stall_timeout_seconds=args.stall_timeout,
            )
            result = runtime.execute(task=task, plan=plan, profile=profile)
            print_run_result(result)
            loaded, merge_plan = resolve_merge_plan(
                state_root=Path(args.state_dir),
                run_id=result.run_id,
                repo_root=repo_root,
                latest=False,
            )
            smoke_report = {
                "run_id": result.run_id,
                "status": result.status,
                "all_workers_used_worktree": all(
                    worker["workspace_mode"] == "worktree"
                    for stage in loaded.summary.get("stage_results", [])
                    for worker in stage.get("worker_results", [])
                ),
                "merge_plan_safe": merge_plan["safe_to_apply"],
            }
            (loaded.run_dir / "smoke_worktree.json").write_text(
                __import__("json").dumps(smoke_report, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            if not smoke_report["all_workers_used_worktree"]:
                raise ValueError("smoke run completed but not all workers used worktree isolation")
            return 0

        profile = resolve_profile(args.repo)
        if args.profile_info:
            print(f"repo_root: {profile.repo_root}")
            print(f"repo_slug: {profile.repo_slug}")
            print(f"profile_name: {profile.profile_name}")
            print(f"profile_path: {profile.profile_path}")
            return 0

        if not args.task:
            parser.print_help()
            return 1

        classification = classify_task(args.task, repo_slug=profile.repo_slug, force_team=args.force_team)
        plan = build_plan(classification, repo_root=profile.repo_root, task=args.task)
        print(render_preview(plan))

        if args.plan_only:
            return 0

        if args.detach and not args.detached_child:
            if daemon_is_running(Path(args.state_dir)):
                return _enqueue_detached_run(args, plan, profile)
            return _spawn_detached_run(args, plan, profile)

        runtime = build_runtime(args)
        result = runtime.execute(
            task=args.task,
            plan=plan,
            profile=profile,
            run_id_override=args.run_id,
            detached=bool(args.detach or args.detached_child),
            supervisor_pid=os.getpid() if args.detached_child else 0,
        )
        print_run_result(result)
        _maybe_auto_replan(args, result)
        return 0
    except (FileNotFoundError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


def _repo_is_clean(repo_root: Path) -> bool:
    import subprocess

    completed = subprocess.run(
        ["git", "-C", str(repo_root), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.returncode == 0 and not completed.stdout.strip()


def _render_queue_listing(jobs) -> str:
    if not jobs:
        return "Queue is empty."
    lines = []
    for job in jobs:
        lines.append(
            "Job ID: {job_id} | Run ID: {run_id} | Status: {status} | Priority: {priority} | Repo: {repo_slug}".format(
                job_id=job.get("job_id", ""),
                run_id=job.get("run_id", ""),
                status=job.get("status", ""),
                priority=job.get("priority", ""),
                repo_slug=job.get("repo_slug", ""),
            )
        )
    return "\n".join(lines)


def _maybe_auto_replan(args, result) -> None:
    if not getattr(args, "auto_replan_on_stall", False):
        return
    if result.status != "stalled":
        return
    replanned = replan_run(
        state_root=Path(args.state_dir),
        backend=build_backend(args),
        run_id=result.run_id,
        reason="automatic stall recovery",
        isolation_mode=args.isolation,
        stall_timeout_seconds=args.stall_timeout,
        heartbeat_interval_seconds=args.heartbeat_interval,
        max_worker_retries=args.max_worker_retries,
    )
    print("")
    print("Auto replan triggered:")
    print_run_result(replanned)


def _prepare_queued_run(args, plan, profile, run_id: str, job_id: str = "") -> Path:
    state_root = Path(args.state_dir)
    run_root = build_run_root(state_root, profile.repo_slug, run_id)
    workers_dir = run_root / "workers"
    worktrees_dir = run_root / "worktrees"
    workers_dir.mkdir(parents=True, exist_ok=True)
    worktrees_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "run_id": run_id,
        "repo_slug": profile.repo_slug,
        "workflow": plan.workflow,
        "mode": plan.mode,
        "backend": args.backend,
        "run_dir": str(run_root),
        "parent_run_id": "",
        "plan_version": 1,
        "start_stage_index": 0,
        "trigger": "new",
        "trigger_reason": "",
        "isolation_mode": args.isolation,
        "stall_timeout_seconds": args.stall_timeout,
        "heartbeat_interval_seconds": args.heartbeat_interval,
        "max_worker_retries": args.max_worker_retries,
        "detached": True,
        "supervisor_pid": 0,
        "status": "queued",
        "stage_results": [],
        "replan_required": False,
        "active_stage_id": "",
        "active_stage_execution": "",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "started_at": "",
        "ended_at": "",
        "finalized_at": "",
        "cleanup_status": "pending",
        "retention_class": "",
        "retention_until": "",
        "gc_eligible": False,
        "job_id": job_id,
        "supervisor_started_at": "",
        "supervisor_exited_at": "",
    }
    write_json(run_root / "summary.json", summary)
    write_json(
        run_root / "plan.json",
        {
            "task": args.task,
            "repo_root": str(profile.repo_root),
            "profile_name": profile.profile_name,
            "profile_path": str(profile.profile_path),
            "backend": args.backend,
            "parent_run_id": "",
            "plan_version": 1,
            "start_stage_index": 0,
            "trigger": "new",
            "trigger_reason": "",
            "isolation_mode": args.isolation,
            "stall_timeout_seconds": args.stall_timeout,
            "heartbeat_interval_seconds": args.heartbeat_interval,
            "max_worker_retries": args.max_worker_retries,
            "plan": plan_to_dict(plan),
        },
    )
    return run_root


def _enqueue_detached_run(args, plan, profile) -> int:
    run_id = args.run_id or build_run_id(profile.repo_slug, plan.workflow)
    queued_job = enqueue_job(
        Path(args.state_dir),
        {
            "run_id": run_id,
            "repo_slug": profile.repo_slug,
            "repo_root": str(profile.repo_root),
            "task": args.task,
            "backend": args.backend,
            "state_dir": str(Path(args.state_dir)),
            "isolation_mode": args.isolation,
            "stall_timeout_seconds": args.stall_timeout,
            "heartbeat_interval_seconds": args.heartbeat_interval,
            "force_team": args.force_team,
            "priority": args.priority,
            "codex_bin": args.codex_bin,
            "codex_model": args.codex_model,
            "codex_extra_arg": list(args.codex_extra_arg),
            "auto_replan_on_stall": args.auto_replan_on_stall,
            "max_worker_retries": args.max_worker_retries,
        },
    )
    run_root = _prepare_queued_run(args, plan, profile, run_id, job_id=queued_job["job_id"])
    summary = json.loads((run_root / "summary.json").read_text(encoding="utf-8"))
    summary["job_id"] = queued_job["job_id"]
    write_json(run_root / "summary.json", summary)
    print("")
    print(f"Run ID: {run_id}")
    print(f"Job ID: {queued_job['job_id']}")
    print("Status: queued")
    print(f"Backend: {args.backend}")
    print(f"Run dir: {run_root}")
    print("Detached: yes")
    print("Scheduler: daemon")
    return 0


def _spawn_detached_run(args, plan, profile) -> int:
    run_id = args.run_id or build_run_id(profile.repo_slug, plan.workflow)
    state_root = Path(args.state_dir)
    run_root = _prepare_queued_run(args, plan, profile, run_id)
    supervisor_log = run_root / "supervisor.log"
    cmd = [
        sys.executable,
        "-m",
        "codex_team.cli",
        "run",
        "--detached-child",
        "--run-id",
        run_id,
        "--repo",
        str(profile.repo_root),
        "--backend",
        args.backend,
        "--state-dir",
        str(state_root),
        "--isolation",
        args.isolation,
        "--stall-timeout",
        str(args.stall_timeout),
        "--heartbeat-interval",
        str(args.heartbeat_interval),
        "--max-worker-retries",
        str(args.max_worker_retries),
    ]
    if args.auto_replan_on_stall:
        cmd.append("--auto-replan-on-stall")
    if args.codex_bin != "codex":
        cmd.extend(["--codex-bin", args.codex_bin])
    if args.codex_model:
        cmd.extend(["--codex-model", args.codex_model])
    for extra in args.codex_extra_arg:
        cmd.extend(["--codex-extra-arg", extra])
    if args.force_team:
        cmd.append("--force-team")
    cmd.append(args.task)
    env = dict(os.environ)
    with supervisor_log.open("w", encoding="utf-8") as handle:
        process = subprocess.Popen(
            cmd,
            cwd=str(profile.repo_root),
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            env=env,
            start_new_session=True,
        )
    summary = json.loads((run_root / "summary.json").read_text(encoding="utf-8"))
    summary["supervisor_pid"] = process.pid
    write_json(run_root / "summary.json", summary)
    print("")
    print(f"Run ID: {run_id}")
    print("Status: queued")
    print(f"Backend: {args.backend}")
    print(f"Run dir: {run_root}")
    print(f"Supervisor PID: {process.pid}")
    print("Detached: yes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
