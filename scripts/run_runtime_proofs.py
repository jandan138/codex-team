#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
import subprocess
import sys
from typing import Dict


REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from codex_team.contracts import ExecutionSpec, Plan, Stage, WorkPackage, WorkerSpec
from codex_team.merge_ops import apply_safe_merge, build_merge_plan
from codex_team.profiles import resolve_profile
from codex_team.run_ops import load_latest_run, resume_run
from codex_team.runtime import SupervisorRuntime
from codex_team.worker import CodexExecWorkerBackend


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    output_root = Path(args.output_root).resolve()
    if args.command == "write-merge":
        report = run_write_merge_proof(output_root)
    elif args.command == "validation-fail":
        report = run_validation_fail_proof(output_root)
    elif args.command == "recovery":
        report = run_recovery_proof(output_root)
    else:
        report = {
            "write_merge": run_write_merge_proof(output_root),
            "validation_fail": run_validation_fail_proof(output_root),
            "recovery": run_recovery_proof(output_root),
        }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run runtime proof fixtures against codex-team")
    parser.add_argument(
        "--output-root",
        default=str(REPO_ROOT / ".proof-runs"),
        help="Directory where proof fixture repos and state should be created",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("write-merge", help="Run the write+merge proof")
    subparsers.add_parser("validation-fail", help="Run the failing-validation proof")
    subparsers.add_parser("recovery", help="Run the recovery proof")
    subparsers.add_parser("all", help="Run all proof flows")
    return parser


def run_write_merge_proof(output_root: Path) -> Dict[str, object]:
    proof_root = reset_dir(output_root / "write-merge")
    repo_root = proof_root / "repo"
    state_root = proof_root / "state"
    create_write_merge_fixture(repo_root)
    profile = resolve_profile(repo_root)
    runtime = SupervisorRuntime(
        backend=CodexExecWorkerBackend(),
        state_root=state_root,
        isolation_mode="worktree",
    )
    plan = build_proof_plan(
        repo_slug=profile.repo_slug,
        task_type="write-merge",
        target_path="README.md",
    )
    task = "agent team append the exact line `- runtime proof: write-merge` under the Notes section in README.md."
    result = runtime.execute(task=task, plan=plan, profile=profile)
    loaded = load_latest_run(state_root, repo_root)
    merge_plan = build_merge_plan(loaded)
    merge_apply = apply_safe_merge(loaded)
    readme = (repo_root / "README.md").read_text(encoding="utf-8")
    return {
        "proof": "write-merge",
        "repo_root": str(repo_root),
        "state_root": str(state_root),
        "run_id": result.run_id,
        "status": result.status,
        "validation_status": result.validation_status,
        "merge_safe_to_apply": merge_plan["safe_to_apply"],
        "merge_applied": len(merge_apply.get("applied", [])),
        "line_present_after_merge": "- runtime proof: write-merge" in readme,
    }


def run_validation_fail_proof(output_root: Path) -> Dict[str, object]:
    proof_root = reset_dir(output_root / "validation-fail")
    repo_root = proof_root / "repo"
    state_root = proof_root / "state"
    create_validation_fail_fixture(repo_root, passing=False)
    profile = resolve_profile(repo_root)
    runtime = SupervisorRuntime(
        backend=CodexExecWorkerBackend(),
        state_root=state_root,
        isolation_mode="worktree",
    )
    plan = build_proof_plan(
        repo_slug=profile.repo_slug,
        task_type="validation-fail",
        target_path="README.md",
    )
    task = "agent team add the exact line `- runtime proof: validation-fail` to README.md if it is missing."
    result = runtime.execute(task=task, plan=plan, profile=profile)
    loaded = load_latest_run(state_root, repo_root)
    results_path = Path(loaded.summary.get("validation_results_path", ""))
    results_payload = json.loads(results_path.read_text(encoding="utf-8")) if results_path.exists() else {}
    return {
        "proof": "validation-fail",
        "repo_root": str(repo_root),
        "state_root": str(state_root),
        "run_id": result.run_id,
        "status": result.status,
        "validation_status": result.validation_status,
        "results_path": str(results_path),
        "validation_results": results_payload,
    }


def run_recovery_proof(output_root: Path) -> Dict[str, object]:
    proof_root = reset_dir(output_root / "recovery")
    repo_root = proof_root / "repo"
    state_root = proof_root / "state"
    create_validation_fail_fixture(repo_root, passing=False)
    profile = resolve_profile(repo_root)
    runtime = SupervisorRuntime(
        backend=CodexExecWorkerBackend(),
        state_root=state_root,
        isolation_mode="worktree",
    )
    plan = build_proof_plan(
        repo_slug=profile.repo_slug,
        task_type="recovery",
        target_path="README.md",
    )
    task = "agent team add the exact line `- runtime proof: recovery` to README.md if it is missing."
    failed = runtime.execute(task=task, plan=plan, profile=profile)
    rewrite_validation_fixture(repo_root)
    recovered = resume_run(
        state_root=state_root,
        backend=CodexExecWorkerBackend(),
        run_id=failed.run_id,
        isolation_mode="worktree",
    )
    loaded = load_latest_run(state_root, repo_root)
    return {
        "proof": "recovery",
        "repo_root": str(repo_root),
        "state_root": str(state_root),
        "failed_run_id": failed.run_id,
        "failed_status": failed.status,
        "failed_validation_status": failed.validation_status,
        "recovered_run_id": recovered.run_id if recovered is not None else "",
        "recovered_status": recovered.status if recovered is not None else "",
        "recovered_validation_status": recovered.validation_status if recovered is not None else "",
        "latest_run_id": loaded.summary["run_id"],
        "latest_status": loaded.summary["status"],
    }


def build_proof_plan(repo_slug: str, task_type: str, target_path: str) -> Plan:
    validation_bundle = ("python3 -m unittest discover -s tests -v",)
    execution_spec = ExecutionSpec(
        one_shot_candidate=True,
        one_shot_reason=f"{task_type} proof fixture",
        success_criteria=(
            "complete the bounded implementation stage",
            "run validation successfully unless this is the failing-validation proof",
        ),
        repo_areas=(target_path, "tests", "tests/test_smoke.py"),
        validation_bundle=validation_bundle,
        planner_notes=(f"proof_fixture={task_type}", "minimal runtime proof plan"),
    )
    worker = WorkerSpec(
        role="implementation-engineer",
        goal=f"Apply the deterministic proof change for {task_type}.",
        write_scope=(target_path,),
        deliverables=("code changes", "notes"),
        validation_commands=validation_bundle,
        package_ids=("implement:implementation-engineer",),
    )
    work_package = WorkPackage(
        package_id="implement:implementation-engineer",
        stage_id="implement",
        owner_role="implementation-engineer",
        objective=worker.goal,
        read_set=(target_path, "tests", "tests/test_smoke.py"),
        write_set=(target_path,),
        deliverables=worker.deliverables,
        validation_targets=validation_bundle,
    )
    return Plan(
        mode="team",
        reason=f"runtime proof fixture: {task_type}",
        workflow="feature",
        repo_slug=repo_slug,
        stages=(
            Stage(
                stage_id="implement",
                execution="serial",
                workers=(worker,),
                objective="Run the minimal write-capable proof stage.",
            ),
        ),
        wait_strategy="Proof fixture runtime execution.",
        replanning_rule="Manual proof control only.",
        execution_spec=execution_spec,
        work_packages=(work_package,),
    )


def create_write_merge_fixture(repo_root: Path) -> None:
    repo_root.mkdir(parents=True, exist_ok=True)
    (repo_root / "README.md").write_text(
        "# proof fixture\n\n## Notes\n\n- base line\n",
        encoding="utf-8",
    )
    tests_dir = repo_root / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_smoke.py").write_text(
        "import unittest\n\n\nclass SmokeTests(unittest.TestCase):\n"
        "    def test_smoke(self):\n        self.assertTrue(True)\n",
        encoding="utf-8",
    )
    init_git_repo(repo_root)


def create_validation_fail_fixture(repo_root: Path, passing: bool) -> None:
    repo_root.mkdir(parents=True, exist_ok=True)
    (repo_root / "README.md").write_text("# validation fixture\n", encoding="utf-8")
    tests_dir = repo_root / "tests"
    tests_dir.mkdir()
    body = (
        "import unittest\n\n\nclass ValidationTests(unittest.TestCase):\n"
        f"    def test_validation(self):\n        self.assert{'True(True)' if passing else 'Equal(1, 2)'}\n"
    )
    (tests_dir / "test_smoke.py").write_text(body, encoding="utf-8")
    init_git_repo(repo_root)


def rewrite_validation_fixture(repo_root: Path) -> None:
    (repo_root / "tests" / "test_smoke.py").write_text(
        "import unittest\n\n\nclass ValidationTests(unittest.TestCase):\n"
        "    def test_validation(self):\n        self.assertTrue(True)\n",
        encoding="utf-8",
    )


def init_git_repo(repo_root: Path) -> None:
    run_raw(["git", "-C", str(repo_root), "init"])
    run_raw(["git", "-C", str(repo_root), "config", "user.name", "proof"])
    run_raw(["git", "-C", str(repo_root), "config", "user.email", "proof@local"])
    run_raw(["git", "-C", str(repo_root), "add", "."])
    run_raw(["git", "-C", str(repo_root), "commit", "-m", "fixture"])


def reset_dir(path: Path) -> Path:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def run_raw(args: list[str]) -> subprocess.CompletedProcess:
    completed = subprocess.run(args, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        raise RuntimeError(
            "command failed: {cmd}\nstdout:\n{stdout}\nstderr:\n{stderr}".format(
                cmd=" ".join(args),
                stdout=completed.stdout,
                stderr=completed.stderr,
            )
        )
    return completed


if __name__ == "__main__":
    raise SystemExit(main())
