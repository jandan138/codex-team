#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time
from typing import Dict, Iterable, List, Tuple


REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from codex_team.classifier import classify_task
from codex_team.contracts import ExecutionSpec, Plan, Stage, WorkPackage, WorkerSpec
from codex_team.merge_ops import apply_safe_merge, build_merge_plan, write_merge_report
from codex_team.profiles import resolve_profile
from codex_team.queue_ops import load_daemon_status, load_jobs
from codex_team.run_ops import load_latest_run, load_run, resume_run
from codex_team.runtime import SupervisorRuntime
from codex_team.worker import CodexExecWorkerBackend


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    output_root = Path(args.output_root).resolve()
    command_map = {
        "write-merge": run_write_merge_proof,
        "validation-fail": run_validation_fail_proof,
        "recovery": run_recovery_proof,
        "merge-conflict": run_merge_conflict_proof,
        "daemon-queue": run_daemon_queue_proof,
        "cross-repo": run_cross_repo_proof,
        "soak": run_soak_proof,
    }
    if args.command == "all":
        report = {name.replace("-", "_"): fn(output_root) for name, fn in command_map.items()}
    else:
        report = command_map[args.command](output_root)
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
    for command in (
        "write-merge",
        "validation-fail",
        "recovery",
        "merge-conflict",
        "daemon-queue",
        "cross-repo",
        "soak",
        "all",
    ):
        subparsers.add_parser(command, help=f"Run the {command} proof")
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
    plan = build_single_stage_proof_plan(
        repo_slug=profile.repo_slug,
        proof_name="write-merge",
        target_path="README.md",
        validation_bundle=("python3 -m unittest discover -s tests -v",),
        worker_role="implementation-engineer",
        worker_goal="Append the exact line `- runtime proof: write-merge` under the Notes section in README.md.",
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
    create_validation_fixture(repo_root, passing=False)
    profile = resolve_profile(repo_root)
    runtime = SupervisorRuntime(
        backend=CodexExecWorkerBackend(),
        state_root=state_root,
        isolation_mode="worktree",
    )
    plan = build_single_stage_proof_plan(
        repo_slug=profile.repo_slug,
        proof_name="validation-fail",
        target_path="README.md",
        validation_bundle=("python3 -m unittest discover -s tests -v",),
        worker_role="implementation-engineer",
        worker_goal="Append the exact line `- runtime proof: validation-fail` to README.md if it is missing.",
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
    create_validation_fixture(repo_root, passing=False)
    profile = resolve_profile(repo_root)
    runtime = SupervisorRuntime(
        backend=CodexExecWorkerBackend(),
        state_root=state_root,
        isolation_mode="worktree",
    )
    plan = build_single_stage_proof_plan(
        repo_slug=profile.repo_slug,
        proof_name="recovery",
        target_path="README.md",
        validation_bundle=("python3 -m unittest discover -s tests -v",),
        worker_role="implementation-engineer",
        worker_goal="Append the exact line `- runtime proof: recovery` to README.md if it is missing.",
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
        "parent_run_id": loaded.summary.get("parent_run_id", ""),
    }


def run_merge_conflict_proof(output_root: Path) -> Dict[str, object]:
    proof_root = reset_dir(output_root / "merge-conflict")
    repo_root = proof_root / "repo"
    state_root = proof_root / "state"
    create_write_merge_fixture(repo_root)
    profile = resolve_profile(repo_root)
    runtime = SupervisorRuntime(
        backend=CodexExecWorkerBackend(),
        state_root=state_root,
        isolation_mode="worktree",
    )
    execution_spec = ExecutionSpec(
        one_shot_candidate=False,
        one_shot_reason="merge-conflict proof fixture",
        success_criteria=("produce overlapping patch artifacts safely",),
        repo_areas=("README.md",),
        planner_notes=("proof_fixture=merge-conflict", "serial conflicting stages"),
    )
    stages = (
        Stage(
            stage_id="write-a",
            execution="serial",
            workers=(WorkerSpec("worker-a", "Replace `- base line` with `- runtime conflict: worker-a` in README.md.", write_scope=("README.md",), package_ids=("write-a:worker-a",)),),
            objective="First conflicting write.",
        ),
        Stage(
            stage_id="write-b",
            execution="serial",
            workers=(WorkerSpec("worker-b", "Replace `- base line` with `- runtime conflict: worker-b` in README.md.", write_scope=("README.md",), package_ids=("write-b:worker-b",)),),
            objective="Second conflicting write from the same source base.",
        ),
    )
    work_packages = (
        WorkPackage("write-a:worker-a", "write-a", "worker-a", "write conflicting patch A", read_set=("README.md",), write_set=("README.md",)),
        WorkPackage("write-b:worker-b", "write-b", "worker-b", "write conflicting patch B", read_set=("README.md",), write_set=("README.md",), depends_on=("write-a:worker-a",)),
    )
    plan = Plan(
        mode="team",
        reason="runtime proof fixture: merge-conflict",
        workflow="feature",
        repo_slug=profile.repo_slug,
        stages=stages,
        wait_strategy="Proof fixture runtime execution.",
        replanning_rule="Manual proof control only.",
        execution_spec=execution_spec,
        work_packages=work_packages,
    )
    task = "agent team produce two conflicting README edits in separate stages for merge conflict proof."
    result = runtime.execute(task=task, plan=plan, profile=profile)
    loaded = load_latest_run(state_root, repo_root)
    merge_plan = build_merge_plan(loaded)
    merge_report = write_merge_report(loaded)
    apply_error = ""
    try:
        apply_safe_merge(loaded)
    except Exception as exc:  # expected proof path
        apply_error = str(exc)
    return {
        "proof": "merge-conflict",
        "repo_root": str(repo_root),
        "state_root": str(state_root),
        "run_id": result.run_id,
        "status": result.status,
        "merge_safe_to_apply": merge_plan["safe_to_apply"],
        "conflict_count": merge_plan["conflict_count"],
        "blocked_workers": merge_plan["blocked_workers"],
        "merge_report_unresolved": merge_report["unresolved_worktrees"],
        "apply_safe_error": apply_error,
    }


def run_daemon_queue_proof(output_root: Path) -> Dict[str, object]:
    proof_root = reset_dir(output_root / "daemon-queue")
    repo_root = proof_root / "repo"
    state_root = proof_root / "state"
    create_write_merge_fixture(repo_root)
    daemon_start = run_cli(
        [
            "daemon",
            "start",
            "--state-dir",
            str(state_root),
        ]
    )
    daemon_pid = extract_value(daemon_start.stdout, "Daemon PID")
    first = run_cli(
        [
            "run",
            "--backend",
            "codex",
            "--detach",
            "--state-dir",
            str(state_root),
            "--repo",
            str(repo_root),
            "--force-team",
            "agent team review README.md and tests/test_smoke.py and summarize them in one sentence.",
        ]
    )
    first_run_id = extract_value(first.stdout, "Run ID")
    first_job_id = extract_value(first.stdout, "Job ID")
    second = run_cli(
        [
            "run",
            "--backend",
            "dry-run",
            "--detach",
            "--state-dir",
            str(state_root),
            "--repo",
            str(repo_root),
            "--force-team",
            "agent team queue proof dry-run task",
        ]
    )
    second_run_id = extract_value(second.stdout, "Run ID")
    second_job_id = extract_value(second.stdout, "Job ID")
    wait_for_job_status(state_root, second_job_id, {"queued"}, timeout_seconds=30.0)
    queued_before_cancel = summarize_jobs(load_jobs(state_root))
    run_cli(["queue", "cancel", second_job_id, "--state-dir", str(state_root)])
    daemon_status_before_restart = load_daemon_status(state_root)
    if daemon_status_before_restart.get("pid"):
        os.kill(int(daemon_status_before_restart["pid"]), signal.SIGTERM)
        wait_for_pid_exit(int(daemon_status_before_restart["pid"]), timeout_seconds=30.0)
    restart = run_cli(["daemon", "start", "--state-dir", str(state_root)])
    restarted_pid = extract_value(restart.stdout, "Daemon PID")
    wait_for_run_status(state_root, repo_root, first_run_id, {"completed"}, timeout_seconds=300.0)
    wait_for_job_status(state_root, first_job_id, {"completed"}, timeout_seconds=30.0)
    final_jobs = summarize_jobs(load_jobs(state_root))
    stop_daemon = run_cli(["daemon", "stop", "--state-dir", str(state_root)])
    wait_for_daemon_state(state_root, {"stopped"}, timeout_seconds=30.0)
    return {
        "proof": "daemon-queue",
        "repo_root": str(repo_root),
        "state_root": str(state_root),
        "daemon_pid": daemon_pid,
        "restarted_pid": restarted_pid,
        "first_run_id": first_run_id,
        "first_job_id": first_job_id,
        "second_run_id": second_run_id,
        "second_job_id": second_job_id,
        "queued_before_cancel": queued_before_cancel,
        "final_jobs": final_jobs,
        "stop_output": stop_daemon.stdout.strip(),
    }


def run_cross_repo_proof(output_root: Path) -> Dict[str, object]:
    proof_root = reset_dir(output_root / "cross-repo")
    results = []
    fixtures = [
        ("python", create_python_feature_fixture, "agent team add the exact line `- cross repo python proof` to README.md if it is missing."),
        ("docs", create_docs_review_fixture, "agent team review docs/index.md and README.md and answer in one sentence."),
        ("mixed", create_mixed_review_fixture, "agent team check whether package.json and web/index.js exist and answer in one sentence."),
    ]
    for name, builder, task in fixtures:
        repo_root = proof_root / name / "repo"
        state_root = proof_root / name / "state"
        builder(repo_root)
        profile = resolve_profile(repo_root)
        classification = classify_task(task, repo_slug=profile.repo_slug, force_team=True)
        plan = build_plan_from_runtime(task, repo_root, classification)
        result = SupervisorRuntime(
            backend=CodexExecWorkerBackend(),
            state_root=state_root,
            isolation_mode="worktree",
        ).execute(task=task, plan=plan, profile=profile)
        loaded = load_latest_run(state_root, repo_root)
        results.append(
            {
                "fixture": name,
                "repo_root": str(repo_root),
                "run_id": result.run_id,
                "status": result.status,
                "workflow": result.workflow,
                "one_shot_candidate": bool(loaded.summary.get("one_shot_candidate", False)),
                "validation_status": loaded.summary.get("validation_status", "not_required"),
                "repo_areas": list(loaded.plan.execution_spec.repo_areas),
            }
        )
    return {
        "proof": "cross-repo",
        "fixtures": results,
    }


def run_soak_proof(output_root: Path) -> Dict[str, object]:
    proof_root = reset_dir(output_root / "soak")
    sequence = []
    write_report = run_write_merge_proof(proof_root)
    sequence.append({"proof": "write-merge", "status": write_report["status"]})
    read_only_report = run_read_only_review_proof(proof_root)
    sequence.append({"proof": "read-only-review", "status": read_only_report["status"]})
    fail_report = run_validation_fail_proof(proof_root)
    sequence.append({"proof": "validation-fail", "status": fail_report["status"]})
    recovery_report = run_recovery_proof(proof_root)
    sequence.append({"proof": "recovery", "status": recovery_report["recovered_status"]})
    conflict_report = run_merge_conflict_proof(proof_root)
    sequence.append({"proof": "merge-conflict", "status": conflict_report["status"]})
    leak_summary = inspect_soak_artifacts(proof_root)
    return {
        "proof": "soak",
        "runs": sequence,
        "artifact_summary": leak_summary,
    }


def run_read_only_review_proof(output_root: Path) -> Dict[str, object]:
    proof_root = reset_dir(output_root / "read-only-review")
    repo_root = proof_root / "repo"
    state_root = proof_root / "state"
    create_docs_review_fixture(repo_root)
    profile = resolve_profile(repo_root)
    execution_spec = ExecutionSpec(
        one_shot_candidate=False,
        one_shot_reason="read-only review proof fixture",
        success_criteria=("complete a bounded read-only proof run",),
        repo_areas=("README.md", "docs/index.md"),
        planner_notes=("proof_fixture=read-only-review",),
    )
    plan = Plan(
        mode="team",
        reason="runtime proof fixture: read-only-review",
        workflow="review",
        repo_slug=profile.repo_slug,
        stages=(
            Stage(
                stage_id="review",
                execution="serial",
                workers=(WorkerSpec("code-reviewer", "Review the repository docs and summarize them concisely."),),
                objective="Run the minimal read-only proof stage.",
            ),
        ),
        wait_strategy="Proof fixture runtime execution.",
        replanning_rule="Manual proof control only.",
        execution_spec=execution_spec,
    )
    task = "agent team review docs/index.md and README.md and answer in one sentence."
    result = SupervisorRuntime(
        backend=CodexExecWorkerBackend(),
        state_root=state_root,
        isolation_mode="worktree",
    ).execute(task=task, plan=plan, profile=profile)
    return {
        "proof": "read-only-review",
        "repo_root": str(repo_root),
        "state_root": str(state_root),
        "run_id": result.run_id,
        "status": result.status,
    }


def build_single_stage_proof_plan(
    repo_slug: str,
    proof_name: str,
    target_path: str,
    validation_bundle: Tuple[str, ...],
    worker_role: str,
    worker_goal: str,
) -> Plan:
    execution_spec = ExecutionSpec(
        one_shot_candidate=True,
        one_shot_reason=f"{proof_name} proof fixture",
        success_criteria=(
            "complete the bounded implementation stage",
            "run validation successfully unless this is the failing-validation proof",
        ),
        repo_areas=(target_path, "tests", "tests/test_smoke.py"),
        validation_bundle=validation_bundle,
        planner_notes=(f"proof_fixture={proof_name}", "minimal runtime proof plan"),
    )
    worker = WorkerSpec(
        role=worker_role,
        goal=worker_goal,
        write_scope=(target_path,),
        deliverables=("code changes", "notes"),
        validation_commands=validation_bundle,
        package_ids=("implement:implementation-engineer",),
    )
    work_package = WorkPackage(
        package_id="implement:implementation-engineer",
        stage_id="implement",
        owner_role=worker_role,
        objective=worker_goal,
        read_set=(target_path, "tests", "tests/test_smoke.py"),
        write_set=(target_path,),
        deliverables=worker.deliverables,
        validation_targets=validation_bundle,
    )
    return Plan(
        mode="team",
        reason=f"runtime proof fixture: {proof_name}",
        workflow="feature",
        repo_slug=repo_slug,
        stages=(Stage("implement", "serial", (worker,), "Run the minimal write-capable proof stage."),),
        wait_strategy="Proof fixture runtime execution.",
        replanning_rule="Manual proof control only.",
        execution_spec=execution_spec,
        work_packages=(work_package,),
    )


def build_plan_from_runtime(task: str, repo_root: Path, classification) -> Plan:
    from codex_team.planner import build_plan

    return build_plan(classification, repo_root=repo_root, task=task)


def create_write_merge_fixture(repo_root: Path) -> None:
    repo_root.mkdir(parents=True, exist_ok=True)
    (repo_root / "README.md").write_text("# proof fixture\n\n## Notes\n\n- base line\n", encoding="utf-8")
    tests_dir = repo_root / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_smoke.py").write_text(
        "import unittest\n\n\nclass SmokeTests(unittest.TestCase):\n    def test_smoke(self):\n        self.assertTrue(True)\n",
        encoding="utf-8",
    )
    init_git_repo(repo_root)


def create_validation_fixture(repo_root: Path, passing: bool) -> None:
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
        "import unittest\n\n\nclass ValidationTests(unittest.TestCase):\n    def test_validation(self):\n        self.assertTrue(True)\n",
        encoding="utf-8",
    )


def create_python_feature_fixture(repo_root: Path) -> None:
    create_write_merge_fixture(repo_root)


def create_docs_review_fixture(repo_root: Path) -> None:
    repo_root.mkdir(parents=True, exist_ok=True)
    docs_dir = repo_root / "docs"
    docs_dir.mkdir()
    (repo_root / "README.md").write_text("# docs proof\n", encoding="utf-8")
    (docs_dir / "index.md").write_text("# index\n\nThis is a docs-heavy fixture.\n", encoding="utf-8")
    init_git_repo(repo_root)


def create_mixed_review_fixture(repo_root: Path) -> None:
    repo_root.mkdir(parents=True, exist_ok=True)
    web_dir = repo_root / "web"
    web_dir.mkdir()
    (repo_root / "package.json").write_text('{"name":"mixed-proof","version":"1.0.0"}\n', encoding="utf-8")
    (web_dir / "index.js").write_text("console.log('proof');\n", encoding="utf-8")
    init_git_repo(repo_root)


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


def run_cli(args: List[str]) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC_ROOT)
    completed = subprocess.run(
        [sys.executable, "-m", "codex_team.cli", *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            "command failed: {cmd}\nstdout:\n{stdout}\nstderr:\n{stderr}".format(
                cmd=" ".join(args),
                stdout=completed.stdout,
                stderr=completed.stderr,
            )
        )
    return completed


def run_raw(args: List[str]) -> subprocess.CompletedProcess:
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


def extract_value(text: str, label: str) -> str:
    match = re.search(rf"^{re.escape(label)}:\s+(.+)$", text, re.MULTILINE)
    if not match:
        raise RuntimeError(f"Could not extract `{label}` from output:\n{text}")
    return match.group(1).strip()


def wait_for_job_status(state_root: Path, job_id: str, statuses: Iterable[str], timeout_seconds: float) -> Dict[str, object]:
    deadline = time.time() + timeout_seconds
    allowed = set(statuses)
    while time.time() < deadline:
        for job in load_jobs(state_root):
            if job.get("job_id") == job_id and str(job.get("status", "")) in allowed:
                return job
        time.sleep(0.5)
    raise TimeoutError(f"Job `{job_id}` did not reach statuses {sorted(allowed)}")


def wait_for_run_status(state_root: Path, repo_root: Path, run_id: str, statuses: Iterable[str], timeout_seconds: float) -> None:
    deadline = time.time() + timeout_seconds
    allowed = set(statuses)
    while time.time() < deadline:
        loaded = load_run(state_root, run_id)
        if str(loaded.summary.get("status", "")) in allowed:
            return
        time.sleep(1.0)
    raise TimeoutError(f"Run `{run_id}` did not reach statuses {sorted(allowed)}")


def wait_for_daemon_state(state_root: Path, statuses: Iterable[str], timeout_seconds: float) -> Dict[str, object]:
    deadline = time.time() + timeout_seconds
    allowed = set(statuses)
    while time.time() < deadline:
        status = load_daemon_status(state_root)
        if str(status.get("status", "")) in allowed:
            return status
        time.sleep(0.5)
    raise TimeoutError(f"Daemon did not reach statuses {sorted(allowed)}")


def wait_for_pid_exit(pid: int, timeout_seconds: float) -> None:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.5)
    raise TimeoutError(f"PID `{pid}` did not exit in time")


def summarize_jobs(jobs: List[Dict[str, object]]) -> Dict[str, int]:
    summary: Dict[str, int] = {}
    for job in jobs:
        status = str(job.get("status", ""))
        summary[status] = summary.get(status, 0) + 1
    return summary


def inspect_soak_artifacts(proof_root: Path) -> Dict[str, object]:
    run_dirs = list(proof_root.rglob("run_*"))
    worktree_dirs = [path for path in proof_root.rglob("worktrees") if path.is_dir()]
    return {
        "run_dir_count": len(run_dirs),
        "worktree_dir_count": len(worktree_dirs),
    }


def load_run(state_root: Path, run_id: str):
    from codex_team.run_ops import load_run as _load_run

    return _load_run(state_root, run_id)


if __name__ == "__main__":
    raise SystemExit(main())
