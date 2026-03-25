from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import time

from .classifier import classify_task
from .planner import build_plan, render_preview
from .profiles import resolve_profile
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
from .state_store import default_state_root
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
        choices=("events", "message", "stdout", "stderr", "result"),
        default="events",
        help="Log kind to print",
    )
    logs_parser.add_argument("--stage", default="", help="Stage id when selecting a worker log")
    logs_parser.add_argument("--worker", default="", help="Worker role when selecting a worker log")
    logs_parser.add_argument("--tail", type=int, default=0, help="Tail the last N events when kind=events")

    resume_parser = subparsers.add_parser("resume", help="Resume a failed or partial run")
    resume_parser.add_argument("run_id", help="Run ID to resume")
    add_backend_args(resume_parser)

    replan_parser = subparsers.add_parser("replan", help="Create a new plan version from a prior run")
    replan_parser.add_argument("run_id", help="Run ID to replan from")
    replan_parser.add_argument("task", nargs="?", help="Optional replacement task")
    replan_parser.add_argument("--reason", default="manual replan", help="Reason for replanning")
    add_backend_args(replan_parser)

    return parser


def normalize_argv(argv: list[str]) -> list[str]:
    commands = {"run", "status", "watch", "logs", "resume", "replan"}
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
    if result.replan_required:
        print("Replan required: yes")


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
                if current_status in {"completed", "failed"}:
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
            )
            if result is None:
                print(f"Run `{args.run_id}` is already complete; nothing to resume.")
                return 0
            print_run_result(result)
            return 0

        if args.command == "replan":
            state_root = Path(args.state_dir)
            loaded = load_run(state_root, args.run_id)
            task = args.task or loaded.plan_record["task"]
            classification = classify_task(task, repo_slug=loaded.plan.repo_slug, force_team=loaded.plan.mode == "team")
            plan = build_plan(classification)
            print(render_preview(plan))
            result = replan_run(
                state_root=state_root,
                backend=build_backend(args),
                run_id=args.run_id,
                task_override=args.task,
                reason=args.reason,
                isolation_mode=args.isolation,
                stall_timeout_seconds=args.stall_timeout,
            )
            print_run_result(result)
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
        plan = build_plan(classification)
        print(render_preview(plan))

        if args.plan_only:
            return 0

        runtime = build_runtime(args)
        result = runtime.execute(task=args.task, plan=plan, profile=profile)
        print_run_result(result)
        return 0
    except (FileNotFoundError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
