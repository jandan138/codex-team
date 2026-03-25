from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

from .classifier import classify_task
from .planner import build_plan, render_preview
from .profiles import resolve_profile
from .run_ops import (
    compute_resume_stage_index,
    load_latest_run,
    load_run,
    render_resume_preview,
    render_status,
    replan_run,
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
    commands = {"run", "status", "resume", "replan"}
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


def print_run_result(result) -> None:
    print("")
    print(f"Run ID: {result.run_id}")
    print(f"Status: {result.status}")
    print(f"Backend: {result.backend}")
    print(f"Run dir: {result.run_dir}")
    if result.parent_run_id:
        print(f"Parent run: {result.parent_run_id}")
    print(f"Plan version: {result.plan_version}")
    if result.replan_required:
        print("Replan required: yes")


def main() -> int:
    parser = build_parser()
    args = parser.parse_args(normalize_argv(sys.argv[1:]))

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

    if args.command == "resume":
        state_root = Path(args.state_dir)
        loaded = load_run(state_root, args.run_id)
        start_stage_index = compute_resume_stage_index(loaded)
        if start_stage_index is None:
            print(f"Run `{args.run_id}` is already complete; nothing to resume.")
            return 0
        print(render_resume_preview(loaded, start_stage_index))
        result = resume_run(state_root=state_root, backend=build_backend(args), run_id=args.run_id)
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

    runtime = SupervisorRuntime(backend=build_backend(args), state_root=Path(args.state_dir))
    result = runtime.execute(task=args.task, plan=plan, profile=profile)
    print_run_result(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
