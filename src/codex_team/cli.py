from __future__ import annotations

import argparse
import os
from pathlib import Path

from .classifier import classify_task
from .planner import build_plan, render_preview
from .profiles import resolve_profile
from .runtime import SupervisorRuntime
from .state_store import default_state_root
from .worker import CodexExecWorkerBackend, DryRunWorkerBackend


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codex-team",
        description="Planner-first team workflow bootstrap for Codex",
    )
    parser.add_argument("task", nargs="?", help="Task description")
    parser.add_argument("--repo", default=os.getcwd(), help="Target repository root")
    parser.add_argument(
        "--force-team",
        action="store_true",
        help="Force team mode regardless of triviality",
    )
    parser.add_argument(
        "--profile-info",
        action="store_true",
        help="Show profile resolution for the given repository and exit",
    )
    parser.add_argument(
        "--plan-only",
        action="store_true",
        help="Generate the planning preview only",
    )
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
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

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

    if args.backend == "codex":
        backend = CodexExecWorkerBackend(
            codex_bin=args.codex_bin,
            model=args.codex_model or None,
            extra_args=args.codex_extra_arg,
        )
    else:
        backend = DryRunWorkerBackend()

    runtime = SupervisorRuntime(backend=backend, state_root=Path(args.state_dir))
    result = runtime.execute(task=args.task, plan=plan, profile=profile)
    print("")
    print(f"Run ID: {result.run_id}")
    print(f"Status: {result.status}")
    print(f"Backend: {result.backend}")
    print(f"Run dir: {result.run_dir}")
    if result.replan_required:
        print("Replan required: yes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
