from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from codex_team.contracts import Plan, Stage, WorkerSpec
from codex_team.profiles import resolve_profile
from codex_team.runtime import SupervisorRuntime
from codex_team.worker import ScriptedOutcome, ScriptedWorkerBackend


class CliTests(unittest.TestCase):
    def test_plan_only_shows_preview(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            env = dict(**{"PYTHONPATH": "/home/zhuzihou/dev/codex-team/src"})
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "--plan-only",
                    "--repo",
                    str(repo_root),
                    "agent team 为当前仓库制定一个重构方案",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(completed.returncode, 0)
            self.assertIn("Mode: team", completed.stdout)
            self.assertIn("Workflow: feature", completed.stdout)

    def test_dry_run_execution_writes_run_dir(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            state_root = Path(temp_dir) / "state"
            repo_root.mkdir()
            env = dict(**{"PYTHONPATH": "/home/zhuzihou/dev/codex-team/src"})
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "--backend",
                    "dry-run",
                    "--state-dir",
                    str(state_root),
                    "--repo",
                    str(repo_root),
                    "agent team 写一个功能方案然后执行",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(completed.returncode, 0)
            self.assertIn("Run ID:", completed.stdout)
            self.assertIn("Status: completed", completed.stdout)
            self.assertTrue(any(path.name == "summary.json" for path in state_root.rglob("summary.json")))

    def test_trivial_task_still_executes_in_single_mode(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            state_root = Path(temp_dir) / "state"
            repo_root.mkdir()
            env = dict(**{"PYTHONPATH": "/home/zhuzihou/dev/codex-team/src"})
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "--backend",
                    "dry-run",
                    "--state-dir",
                    str(state_root),
                    "--repo",
                    str(repo_root),
                    "看一下结构",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(completed.returncode, 0)
            self.assertIn("Mode: single", completed.stdout)
            self.assertIn("Run ID:", completed.stdout)
            self.assertTrue(any(path.name == "summary.json" for path in state_root.rglob("summary.json")))

    def test_status_command_prints_run_summary(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            state_root = Path(temp_dir) / "state"
            profile = resolve_profile(repo_root)
            result = SupervisorRuntime(
                backend=ScriptedWorkerBackend({}),
                state_root=state_root,
            ).execute(
                task="agent team 做个功能",
                plan=Plan(
                    mode="team",
                    reason="test",
                    workflow="feature",
                    repo_slug=profile.repo_slug,
                    stages=(Stage("implement", "serial", (WorkerSpec("worker-a", "do"),), "do"),),
                    wait_strategy="patient barrier wait",
                    replanning_rule="lead only",
                ),
                profile=profile,
            )
            env = dict(os.environ)
            env["PYTHONPATH"] = "/home/zhuzihou/dev/codex-team/src"
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "status",
                    "--state-dir",
                    str(state_root),
                    result.run_id,
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(completed.returncode, 0)
            self.assertIn(f"Run ID: {result.run_id}", completed.stdout)
            self.assertIn("Status: completed", completed.stdout)

    def test_resume_command_uses_failed_run(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            state_root = Path(temp_dir) / "state"
            profile = resolve_profile(repo_root)
            failed = SupervisorRuntime(
                backend=ScriptedWorkerBackend(
                    {
                        ("fix", "worker-a"): ScriptedOutcome(status="failed", summary="fix failed"),
                    }
                ),
                state_root=state_root,
            ).execute(
                task="agent team 修复问题",
                plan=Plan(
                    mode="team",
                    reason="test",
                    workflow="bugfix",
                    repo_slug=profile.repo_slug,
                    stages=(
                        Stage("fix", "serial", (WorkerSpec("worker-a", "fix"),), "fix"),
                        Stage("closeout", "serial", (WorkerSpec("worker-b", "close"),), "close"),
                    ),
                    wait_strategy="patient barrier wait",
                    replanning_rule="lead only",
                ),
                profile=profile,
            )
            env = dict(os.environ)
            env["PYTHONPATH"] = "/home/zhuzihou/dev/codex-team/src"
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "resume",
                    "--backend",
                    "dry-run",
                    "--state-dir",
                    str(state_root),
                    failed.run_id,
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(completed.returncode, 0)
            self.assertIn("Resume from stage index: 0", completed.stdout)
            self.assertIn("Status: completed", completed.stdout)

    def test_replan_command_creates_new_plan_version(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            state_root = Path(temp_dir) / "state"
            profile = resolve_profile(repo_root)
            initial = SupervisorRuntime(
                backend=ScriptedWorkerBackend({}),
                state_root=state_root,
            ).execute(
                task="agent team 做功能",
                plan=Plan(
                    mode="team",
                    reason="test",
                    workflow="feature",
                    repo_slug=profile.repo_slug,
                    stages=(Stage("implement", "serial", (WorkerSpec("worker-a", "do"),), "do"),),
                    wait_strategy="patient barrier wait",
                    replanning_rule="lead only",
                ),
                profile=profile,
            )
            env = dict(os.environ)
            env["PYTHONPATH"] = "/home/zhuzihou/dev/codex-team/src"
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "replan",
                    "--backend",
                    "dry-run",
                    "--state-dir",
                    str(state_root),
                    initial.run_id,
                    "agent team 改成新的实现计划",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(completed.returncode, 0)
            self.assertIn("Plan version: 2", completed.stdout)
            self.assertIn("Parent run:", completed.stdout)


if __name__ == "__main__":
    unittest.main()
