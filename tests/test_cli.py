from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from codex_team.classifier import Classification
from codex_team.contracts import Plan, Stage, WorkerSpec
from codex_team.planner import build_plan
from codex_team.profiles import resolve_profile
from codex_team.runtime import SupervisorRuntime
from codex_team.worker import ScriptedOutcome, ScriptedWorkerBackend, WorkerResult


class LineEditingBackend:
    name = "line-edit"

    def __init__(self, edits):
        self._edits = edits

    def run(self, request, stall_timeout_seconds=0.0, heartbeat_interval_seconds=5.0, heartbeat_callback=None):
        relative_path, line_index, new_line = self._edits[(request.stage.stage_id, request.worker.role)]
        target = request.workspace_root / relative_path
        lines = target.read_text(encoding="utf-8").splitlines()
        lines[line_index] = new_line
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return WorkerResult(
            stage_id=request.stage.stage_id,
            role=request.worker.role,
            status="completed",
            summary=f"edited {relative_path}:{line_index}",
            started_at="t0",
            ended_at="t1",
            workspace_root=str(request.workspace_root),
            workspace_mode=request.workspace_mode,
            workspace_note=request.workspace_note,
        )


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

    def test_status_latest_reads_latest_run_for_repo(self) -> None:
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
                    "--latest",
                    "--repo",
                    str(repo_root),
                    "--state-dir",
                    str(state_root),
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(completed.returncode, 0)
            self.assertIn(f"Run ID: {result.run_id}", completed.stdout)

    def test_watch_command_observes_running_run(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            state_root = Path(temp_dir) / "state"
            profile = resolve_profile(repo_root)
            plan = Plan(
                mode="team",
                reason="test",
                workflow="feature",
                repo_slug=profile.repo_slug,
                stages=(Stage("implement", "serial", (WorkerSpec("worker-a", "do"),), "do"),),
                wait_strategy="patient barrier wait",
                replanning_rule="lead only",
            )

            def run_supervisor() -> None:
                SupervisorRuntime(
                    backend=ScriptedWorkerBackend(
                        {("implement", "worker-a"): ScriptedOutcome(delay_seconds=0.4, summary="done")}
                    ),
                    state_root=state_root,
                ).execute(
                    task="agent team watch me",
                    plan=plan,
                    profile=profile,
                )

            thread = threading.Thread(target=run_supervisor)
            thread.start()
            deadline = time.time() + 2.0
            while time.time() < deadline:
                repo_state_dir = state_root / profile.repo_slug
                if repo_state_dir.exists() and any(repo_state_dir.iterdir()):
                    break
                time.sleep(0.02)
            env = dict(os.environ)
            env["PYTHONPATH"] = "/home/zhuzihou/dev/codex-team/src"
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "watch",
                    "--latest",
                    "--repo",
                    str(repo_root),
                    "--state-dir",
                    str(state_root),
                    "--interval",
                    "0.05",
                    "--iterations",
                    "2",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            thread.join(timeout=3.0)
            self.assertEqual(completed.returncode, 0)
            self.assertIn("Run ID:", completed.stdout)
            self.assertTrue("Status: running" in completed.stdout or "Status: completed" in completed.stdout)

    def test_logs_command_reads_events_and_worker_message(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            state_root = Path(temp_dir) / "state"
            profile = resolve_profile(repo_root)
            result = SupervisorRuntime(
                backend=ScriptedWorkerBackend(
                    {("implement", "worker-a"): ScriptedOutcome(summary="worker message")}
                ),
                state_root=state_root,
            ).execute(
                task="agent team 记录日志",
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
            events = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "logs",
                    "--state-dir",
                    str(state_root),
                    result.run_id,
                    "--kind",
                    "events",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            message = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "logs",
                    "--state-dir",
                    str(state_root),
                    result.run_id,
                    "--kind",
                    "message",
                    "--stage",
                    "implement",
                    "--worker",
                    "worker-a",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(events.returncode, 0)
            self.assertIn("run_started", events.stdout)
            self.assertEqual(message.returncode, 0)
            self.assertIn("worker message", message.stdout)

    def test_logs_command_reads_worker_heartbeat(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            state_root = Path(temp_dir) / "state"
            profile = resolve_profile(repo_root)
            result = SupervisorRuntime(
                backend=ScriptedWorkerBackend(
                    {
                        ("implement", "worker-a"): ScriptedOutcome(
                            delay_seconds=0.15,
                            summary="done",
                            progress_interval_seconds=0.02,
                        )
                    }
                ),
                state_root=state_root,
                stall_timeout_seconds=0.1,
                heartbeat_interval_seconds=0.02,
            ).execute(
                task="agent team 写心跳日志",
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
            heartbeat = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "logs",
                    "--state-dir",
                    str(state_root),
                    result.run_id,
                    "--kind",
                    "heartbeat",
                    "--stage",
                    "implement",
                    "--worker",
                    "worker-a",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(heartbeat.returncode, 0)
            self.assertIn("kind", heartbeat.stdout)

    def test_logs_command_reads_worker_context_and_stage_handoff(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            (repo_root / "src").mkdir(parents=True)
            (repo_root / "tests").mkdir()
            (repo_root / "docs").mkdir()
            (repo_root / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")
            (repo_root / "tests" / "test_app.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
            (repo_root / "docs" / "guide.md").write_text("# guide\n", encoding="utf-8")
            state_root = Path(temp_dir) / "state"
            profile = resolve_profile(repo_root)
            plan = build_plan(
                Classification(
                    mode="team",
                    reason="explicit `agent team` request",
                    workflow="feature",
                    repo_slug=profile.repo_slug,
                    explicit_team=True,
                ),
                repo_root=repo_root,
                task="agent team 实现 app 功能并确认测试",
            )
            result = SupervisorRuntime(
                backend=ScriptedWorkerBackend({}),
                state_root=state_root,
            ).execute(
                task="agent team 实现 app 功能并确认测试",
                plan=plan,
                profile=profile,
            )
            env = dict(os.environ)
            env["PYTHONPATH"] = "/home/zhuzihou/dev/codex-team/src"
            context = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "logs",
                    "--state-dir",
                    str(state_root),
                    result.run_id,
                    "--kind",
                    "context",
                    "--stage",
                    "implement",
                    "--worker",
                    "implementation-engineer",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            handoff = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "logs",
                    "--state-dir",
                    str(state_root),
                    result.run_id,
                    "--kind",
                    "handoff",
                    "--stage",
                    "design",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            validation = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "logs",
                    "--state-dir",
                    str(state_root),
                    result.run_id,
                    "--kind",
                    "validation-results",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(context.returncode, 0)
            self.assertIn('"stage_id": "implement"', context.stdout)
            self.assertIn('"prior_handoffs"', context.stdout)
            self.assertEqual(handoff.returncode, 0)
            self.assertIn('"stage_id": "design"', handoff.stdout)
            self.assertEqual(validation.returncode, 0)
            self.assertIn('"status": "passed"', validation.stdout)

    def test_merge_plan_command_prints_merge_summary(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            subprocess.run(["git", "-C", str(repo_root), "init"], check=True, capture_output=True, text=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.name", "tester"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.email", "tester@local"], check=True)
            (repo_root / "a.txt").write_text("base-a\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo_root), "add", "a.txt"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "commit", "-m", "init"], check=True, capture_output=True, text=True)
            state_root = Path(temp_dir) / "state"
            profile = resolve_profile(repo_root)
            result = SupervisorRuntime(
                backend=ScriptedWorkerBackend({}),
                state_root=state_root,
                isolation_mode="worktree",
            ).execute(
                task="agent team do nothing",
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
                    "merge",
                    "--state-dir",
                    str(state_root),
                    result.run_id,
                    "--strategy",
                    "plan",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(completed.returncode, 0)
            self.assertIn("Run ID:", completed.stdout)

    def test_merge_report_command_writes_conflict_report(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            subprocess.run(["git", "-C", str(repo_root), "init"], check=True, capture_output=True, text=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.name", "tester"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.email", "tester@local"], check=True)
            (repo_root / "shared.txt").write_text("a\nb\nc\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo_root), "add", "shared.txt"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "commit", "-m", "init"], check=True, capture_output=True, text=True)
            state_root = Path(temp_dir) / "state"
            profile = resolve_profile(repo_root)
            result = SupervisorRuntime(
                backend=LineEditingBackend(
                    {
                        ("parallel-edit", "worker-a"): ("shared.txt", 1, "changed-left"),
                        ("parallel-edit", "worker-b"): ("shared.txt", 1, "changed-right"),
                    }
                ),
                state_root=state_root,
                isolation_mode="worktree",
            ).execute(
                task="agent team overlap",
                plan=Plan(
                    mode="team",
                    reason="test",
                    workflow="feature",
                    repo_slug=profile.repo_slug,
                    stages=(
                        Stage(
                            "parallel-edit",
                            "parallel",
                            (WorkerSpec("worker-a", "edit"), WorkerSpec("worker-b", "edit")),
                            "edit same line",
                        ),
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
                    "merge",
                    "--state-dir",
                    str(state_root),
                    result.run_id,
                    "--strategy",
                    "report",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(completed.returncode, 0)
            self.assertIn("Report path:", completed.stdout)
            self.assertTrue((Path(result.run_dir) / "merge_report.json").exists())

    def test_smoke_worktree_runs_on_clean_repo(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "clean-repo"
            repo_root.mkdir()
            subprocess.run(["git", "-C", str(repo_root), "init"], check=True, capture_output=True, text=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.name", "tester"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.email", "tester@local"], check=True)
            (repo_root / "README.md").write_text("hello\n", encoding="utf-8")
            (repo_root / "tests").mkdir()
            (repo_root / "tests" / "__init__.py").write_text("", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo_root), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo_root), "commit", "-m", "init"], check=True, capture_output=True, text=True)
            state_root = Path(temp_dir) / "state"
            env = dict(os.environ)
            env["PYTHONPATH"] = "/home/zhuzihou/dev/codex-team/src"
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "smoke-worktree",
                    "--backend",
                    "dry-run",
                    "--repo",
                    str(repo_root),
                    "--state-dir",
                    str(state_root),
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(completed.returncode, 0)
            self.assertIn("Isolation: worktree", completed.stdout)
            self.assertTrue(any(path.name == "smoke_worktree.json" for path in state_root.rglob("smoke_worktree.json")))

    def test_gc_command_dry_run_reports_runs(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            state_root = Path(temp_dir) / "state"
            repo_root.mkdir()
            profile = resolve_profile(repo_root)
            result = SupervisorRuntime(
                backend=ScriptedWorkerBackend({}),
                state_root=state_root,
            ).execute(
                task="agent team gc",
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
                    "gc",
                    "--dry-run",
                    "--state-dir",
                    str(state_root),
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(completed.returncode, 0)
            self.assertIn(result.run_id, completed.stdout)

    def test_detached_run_can_be_observed_with_status(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            state_root = Path(temp_dir) / "state"
            repo_root.mkdir()
            env = dict(os.environ)
            env["PYTHONPATH"] = "/home/zhuzihou/dev/codex-team/src"
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "run",
                    "--backend",
                    "dry-run",
                    "--detach",
                    "--state-dir",
                    str(state_root),
                    "--repo",
                    str(repo_root),
                    "agent team 后台执行一个小任务",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(completed.returncode, 0)
            self.assertIn("Detached: yes", completed.stdout)
            run_id_line = next(line for line in completed.stdout.splitlines() if line.startswith("Run ID: "))
            run_id = run_id_line.split(": ", 1)[1]

            deadline = time.time() + 10.0
            latest_status = ""
            while time.time() < deadline:
                status = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "codex_team.cli",
                        "status",
                        "--state-dir",
                        str(state_root),
                        run_id,
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                    env=env,
                )
                latest_status = status.stdout
                if "Status: completed" in latest_status:
                    break
                time.sleep(0.1)
            self.assertIn("Status: completed", latest_status)
            self.assertIn("Detached: yes", latest_status)

    def test_watch_command_treats_stalled_run_as_terminal(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            state_root = Path(temp_dir) / "state"
            profile = resolve_profile(repo_root)
            result = SupervisorRuntime(
                backend=ScriptedWorkerBackend(
                    {("implement", "worker-a"): ScriptedOutcome(delay_seconds=0.2, summary="too slow")}
                ),
                state_root=state_root,
                stall_timeout_seconds=0.05,
            ).execute(
                task="agent team stall",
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
            started = time.monotonic()
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "watch",
                    "--state-dir",
                    str(state_root),
                    result.run_id,
                    "--interval",
                    "0.05",
                    "--timeout",
                    "2",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            elapsed = time.monotonic() - started
            self.assertEqual(completed.returncode, 0)
            self.assertIn("Status: stalled", completed.stdout)
            self.assertLess(elapsed, 1.0)

    def test_daemon_can_start_and_execute_detached_job(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            state_root = Path(temp_dir) / "state"
            repo_root.mkdir()
            env = dict(os.environ)
            env["PYTHONPATH"] = "/home/zhuzihou/dev/codex-team/src"
            started = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "daemon",
                    "start",
                    "--state-dir",
                    str(state_root),
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(started.returncode, 0)
            submitted = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "run",
                    "--backend",
                    "dry-run",
                    "--detach",
                    "--state-dir",
                    str(state_root),
                    "--repo",
                    str(repo_root),
                    "agent team daemon queued task",
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(submitted.returncode, 0)
            self.assertIn("Scheduler: daemon", submitted.stdout)
            run_id_line = next(line for line in submitted.stdout.splitlines() if line.startswith("Run ID: "))
            run_id = run_id_line.split(": ", 1)[1]
            deadline = time.time() + 10.0
            latest_status = ""
            while time.time() < deadline:
                status = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "codex_team.cli",
                        "status",
                        "--state-dir",
                        str(state_root),
                        run_id,
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                    env=env,
                )
                latest_status = status.stdout
                if "Status: completed" in latest_status:
                    break
                time.sleep(0.1)
            self.assertIn("Status: completed", latest_status)
            queue_ls = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "queue",
                    "ls",
                    "--state-dir",
                    str(state_root),
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(queue_ls.returncode, 0)
            self.assertIn(run_id, queue_ls.stdout)
            stopped = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "codex_team.cli",
                    "daemon",
                    "stop",
                    "--state-dir",
                    str(state_root),
                ],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(stopped.returncode, 0)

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
