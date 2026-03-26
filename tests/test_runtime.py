from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from codex_team.classifier import Classification
from codex_team.merge_ops import apply_safe_merge, build_merge_plan
from codex_team.contracts import Plan, Stage, WorkPackage, WorkerSpec
from codex_team.planner import build_plan
from codex_team.profiles import resolve_profile
from codex_team.run_ops import load_run, replan_run, resume_run
from codex_team.runtime import SupervisorRuntime
from codex_team.worker import ScriptedOutcome, ScriptedWorkerBackend, WorkerResult


class CrashingBackend:
    name = "crashing"

    def run(self, request, stall_timeout_seconds=0.0, heartbeat_interval_seconds=5.0, heartbeat_callback=None):
        raise RuntimeError("backend exploded")


class InspectingBackend:
    name = "inspect"

    def __init__(self):
        self.requests = []

    def run(self, request, stall_timeout_seconds=0.0, heartbeat_interval_seconds=5.0, heartbeat_callback=None):
        self.requests.append((request, stall_timeout_seconds, heartbeat_interval_seconds))
        return WorkerResult(
            stage_id=request.stage.stage_id,
            role=request.worker.role,
            status="completed",
            summary="inspected",
            started_at="t0",
            ended_at="t1",
            command=(),
            stdout_path="",
            stderr_path="",
            output_message_path="",
            workspace_root=str(request.workspace_root),
            workspace_mode=request.workspace_mode,
            workspace_note=request.workspace_note,
        )


class ModifyingBackend:
    name = "modify"

    def __init__(self, updates):
        self._updates = updates

    def run(self, request, stall_timeout_seconds=0.0, heartbeat_interval_seconds=5.0, heartbeat_callback=None):
        relative_path, content = self._updates[(request.stage.stage_id, request.worker.role)]
        target = request.workspace_root / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return WorkerResult(
            stage_id=request.stage.stage_id,
            role=request.worker.role,
            status="completed",
            summary=f"updated {relative_path}",
            started_at="t0",
            ended_at="t1",
            workspace_root=str(request.workspace_root),
            workspace_mode=request.workspace_mode,
            workspace_note=request.workspace_note,
        )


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


class FlakyStallBackend:
    name = "flaky-stall"

    def __init__(self):
        self.calls = {}

    def run(self, request, stall_timeout_seconds=0.0, heartbeat_interval_seconds=5.0, heartbeat_callback=None):
        key = (request.stage.stage_id, request.worker.role)
        count = self.calls.get(key, 0)
        self.calls[key] = count + 1
        if count == 0:
            return WorkerResult(
                stage_id=request.stage.stage_id,
                role=request.worker.role,
                status="stalled",
                summary="first attempt stalled",
                started_at="t0",
                ended_at="t1",
                workspace_root=str(request.workspace_root),
                workspace_mode=request.workspace_mode,
                workspace_note=request.workspace_note,
                error="stalled",
            )
        return WorkerResult(
            stage_id=request.stage.stage_id,
            role=request.worker.role,
            status="completed",
            summary="second attempt completed",
            started_at="t2",
            ended_at="t3",
            workspace_root=str(request.workspace_root),
            workspace_mode=request.workspace_mode,
            workspace_note=request.workspace_note,
        )


class RuntimeTests(unittest.TestCase):
    def test_parallel_stage_waits_for_all_workers(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            profile = resolve_profile(repo_root)
            plan = Plan(
                mode="team",
                reason="test",
                workflow="feature",
                repo_slug=profile.repo_slug,
                stages=(
                    Stage(
                        stage_id="parallel-work",
                        execution="parallel",
                        workers=(
                            WorkerSpec("worker-a", "fast"),
                            WorkerSpec("worker-b", "slow"),
                        ),
                        objective="run both workers",
                    ),
                    Stage(
                        stage_id="after-barrier",
                        execution="serial",
                        workers=(WorkerSpec("worker-c", "finalize"),),
                        objective="run after both workers finish",
                    ),
                ),
                wait_strategy="patient barrier wait",
                replanning_rule="lead only",
            )
            backend = ScriptedWorkerBackend(
                {
                    ("parallel-work", "worker-a"): ScriptedOutcome(delay_seconds=0.1, summary="a done"),
                    ("parallel-work", "worker-b"): ScriptedOutcome(delay_seconds=0.35, summary="b done"),
                    ("after-barrier", "worker-c"): ScriptedOutcome(summary="c done"),
                }
            )
            started = time.monotonic()
            result = SupervisorRuntime(backend=backend, state_root=Path(temp_dir) / "state").execute(
                task="agent team run parallel test",
                plan=plan,
                profile=profile,
            )
            elapsed = time.monotonic() - started

            self.assertEqual(result.status, "completed")
            self.assertGreaterEqual(elapsed, 0.34)
            self.assertEqual([stage.stage_id for stage in result.stage_results], ["parallel-work", "after-barrier"])
            self.assertEqual(result.stage_results[0].status, "completed")
            self.assertEqual(result.stage_results[1].status, "completed")

    def test_worker_failure_stops_following_stages(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            profile = resolve_profile(repo_root)
            plan = Plan(
                mode="team",
                reason="test",
                workflow="bugfix",
                repo_slug=profile.repo_slug,
                stages=(
                    Stage(
                        stage_id="fix",
                        execution="serial",
                        workers=(WorkerSpec("implementation-engineer", "apply fix"),),
                        objective="apply fix",
                    ),
                    Stage(
                        stage_id="closeout",
                        execution="serial",
                        workers=(WorkerSpec("doc-writer", "write docs"),),
                        objective="close out",
                    ),
                ),
                wait_strategy="patient barrier wait",
                replanning_rule="lead only",
            )
            backend = ScriptedWorkerBackend(
                {
                    ("fix", "implementation-engineer"): ScriptedOutcome(
                        status="failed",
                        summary="fix failed",
                        error="boom",
                    ),
                    ("closeout", "doc-writer"): ScriptedOutcome(summary="should not run"),
                }
            )
            result = SupervisorRuntime(backend=backend, state_root=Path(temp_dir) / "state").execute(
                task="agent team fix regression",
                plan=plan,
                profile=profile,
            )

            self.assertEqual(result.status, "failed")
            self.assertTrue(result.replan_required)
            self.assertEqual(len(result.stage_results), 1)
            self.assertEqual(result.stage_results[0].stage_id, "fix")
            self.assertEqual(result.stage_results[0].worker_results[0].status, "failed")

    def test_summary_and_plan_are_written(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            profile = resolve_profile(repo_root)
            classification = Classification(
                mode="team",
                reason="explicit `agent team` request",
                workflow="feature",
                repo_slug=profile.repo_slug,
                explicit_team=True,
            )
            plan = build_plan(classification)
            backend = ScriptedWorkerBackend({})
            result = SupervisorRuntime(backend=backend, state_root=Path(temp_dir) / "state").execute(
                task="agent team add feature",
                plan=plan,
                profile=profile,
            )
            run_dir = Path(result.run_dir)
            self.assertTrue((run_dir / "plan.json").exists())
            self.assertTrue((run_dir / "summary.json").exists())
            self.assertTrue((run_dir / "events.jsonl").exists())
            self.assertTrue((run_dir / "workers").exists())

    def test_build_plan_uses_repo_shape_to_change_closeout_stage(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            rich_repo = Path(temp_dir) / "rich-repo"
            rich_repo.mkdir()
            (rich_repo / "src").mkdir()
            (rich_repo / "tests").mkdir()
            (rich_repo / "docs").mkdir()
            (rich_repo / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")
            (rich_repo / "tests" / "test_app.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
            (rich_repo / "docs" / "guide.md").write_text("# guide\n", encoding="utf-8")

            lean_repo = Path(temp_dir) / "lean-repo"
            lean_repo.mkdir()
            (lean_repo / "src").mkdir()
            (lean_repo / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")

            rich_plan = build_plan(
                Classification(
                    mode="team",
                    reason="explicit `agent team` request",
                    workflow="feature",
                    repo_slug=resolve_profile(rich_repo).repo_slug,
                    explicit_team=True,
                ),
                repo_root=rich_repo,
                task="agent team 为当前仓库实现一个功能",
            )
            lean_plan = build_plan(
                Classification(
                    mode="team",
                    reason="explicit `agent team` request",
                    workflow="feature",
                    repo_slug=resolve_profile(lean_repo).repo_slug,
                    explicit_team=True,
                ),
                repo_root=lean_repo,
                task="agent team 为当前仓库实现一个功能",
            )

            rich_closeout_roles = [worker.role for worker in rich_plan.stages[-1].workers]
            lean_closeout_roles = [worker.role for worker in lean_plan.stages[-1].workers]

            self.assertIn("test-engineer", rich_closeout_roles)
            self.assertIn("doc-writer", rich_closeout_roles)
            self.assertEqual(lean_closeout_roles, ["code-reviewer"])
            self.assertTrue(rich_plan.execution_spec.one_shot_candidate)
            self.assertTrue(any(package.write_set for package in rich_plan.work_packages))

    def test_runtime_writes_spec_packages_handoffs_and_context(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            (repo_root / "src").mkdir(parents=True)
            (repo_root / "tests").mkdir()
            (repo_root / "docs").mkdir()
            (repo_root / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")
            (repo_root / "tests" / "test_app.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
            (repo_root / "docs" / "guide.md").write_text("# guide\n", encoding="utf-8")
            profile = resolve_profile(repo_root)
            backend = InspectingBackend()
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
            result = SupervisorRuntime(backend=backend, state_root=Path(temp_dir) / "state").execute(
                task="agent team 实现 app 功能并确认测试",
                plan=plan,
                profile=profile,
            )
            run_dir = Path(result.run_dir)

            self.assertTrue((run_dir / "execution_spec.json").exists())
            self.assertTrue((run_dir / "repo_scan.json").exists())
            self.assertTrue((run_dir / "work_packages.json").exists())
            self.assertTrue((run_dir / "ownership_map.json").exists())
            self.assertTrue((run_dir / "dependency_graph.json").exists())
            self.assertTrue((run_dir / "validation_plan.json").exists())
            self.assertTrue((run_dir / "validation_results.json").exists())
            self.assertTrue((run_dir / "validation.log").exists())
            self.assertTrue((run_dir / "handoff" / "design.json").exists())
            self.assertTrue((run_dir / "handoff" / "implement.json").exists())

            implement_request = next(request for request, _, _ in backend.requests if request.stage.stage_id == "implement")
            self.assertTrue(implement_request.assigned_packages)
            self.assertEqual([packet.stage_id for packet in implement_request.handoff_packets], ["design"])
            context_payload = json.loads((run_dir / "workers" / "implement__implementation-engineer" / "context.json").read_text(encoding="utf-8"))
            self.assertEqual(context_payload["worker"]["stage_id"], "implement")
            self.assertEqual(context_payload["prior_handoffs"][0]["stage_id"], "design")
            self.assertEqual(result.validation_status, "passed")
            summary_payload = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
            self.assertTrue(summary_payload["one_shot_candidate"])
            self.assertEqual(summary_payload["one_shot_reason"], "bounded coding task with inspectable repository scope")
            closeout_request = next(request for request, _, _ in backend.requests if request.stage.stage_id == "closeout")
            self.assertTrue(closeout_request.validation_summary)
            closeout_context = json.loads((run_dir / "workers" / "closeout__code-reviewer" / "context.json").read_text(encoding="utf-8"))
            self.assertEqual(closeout_context["latest_validation"]["status"], "passed")

    def test_validation_failure_blocks_closeout_and_marks_run_failed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            (repo_root / "src").mkdir(parents=True)
            (repo_root / "tests").mkdir()
            (repo_root / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")
            (repo_root / "tests" / "test_app.py").write_text(
                "import unittest\n\n\nclass FailingTest(unittest.TestCase):\n    def test_fail(self):\n        self.assertEqual(1, 2)\n",
                encoding="utf-8",
            )
            profile = resolve_profile(repo_root)
            backend = InspectingBackend()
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
            result = SupervisorRuntime(backend=backend, state_root=Path(temp_dir) / "state").execute(
                task="agent team 实现 app 功能并确认测试",
                plan=plan,
                profile=profile,
            )
            run_dir = Path(result.run_dir)

            self.assertEqual(result.status, "failed")
            self.assertTrue(result.replan_required)
            self.assertTrue(result.validation_required)
            self.assertEqual(result.validation_status, "failed")
            self.assertEqual([stage.stage_id for stage in result.stage_results], ["design", "implement"])
            self.assertEqual(result.stage_results[-1].status, "failed")
            self.assertFalse(any(request.stage.stage_id == "closeout" for request, _, _ in backend.requests))
            validation_results = json.loads((run_dir / "validation_results.json").read_text(encoding="utf-8"))
            self.assertEqual(validation_results["runs"][-1]["status"], "failed")

    def test_worktree_validation_runs_before_no_patch_worktree_release(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            (repo_root / "src").mkdir(parents=True)
            (repo_root / "tests").mkdir()
            (repo_root / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")
            (repo_root / "tests" / "test_app.py").write_text(
                "import unittest\n\n\nclass PassingTest(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            subprocess.run(["git", "-C", str(repo_root), "init"], check=True, capture_output=True, text=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.name", "tester"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.email", "tester@local"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo_root), "commit", "-m", "init"], check=True, capture_output=True, text=True)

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
                task="agent team 为当前仓库添加一个小功能说明，如果无需修改则保持不变",
            )
            result = SupervisorRuntime(
                backend=InspectingBackend(),
                state_root=Path(temp_dir) / "state",
                isolation_mode="worktree",
            ).execute(
                task="agent team 为当前仓库添加一个小功能说明，如果无需修改则保持不变",
                plan=plan,
                profile=profile,
            )

            self.assertEqual(result.status, "completed")
            self.assertEqual(result.validation_status, "passed")
            validation_results = json.loads((Path(result.run_dir) / "validation_results.json").read_text(encoding="utf-8"))
            self.assertEqual(validation_results["runs"][-1]["status"], "passed")

    def test_parallel_stage_with_overlapping_write_sets_fails_before_worker_start(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            profile = resolve_profile(repo_root)
            backend = InspectingBackend()
            plan = Plan(
                mode="team",
                reason="test",
                workflow="feature",
                repo_slug=profile.repo_slug,
                stages=(
                    Stage(
                        stage_id="implement",
                        execution="parallel",
                        workers=(
                            WorkerSpec("worker-a", "edit shared file"),
                            WorkerSpec("worker-b", "also edit shared file"),
                        ),
                        objective="conflicting edits",
                    ),
                ),
                wait_strategy="patient barrier wait",
                replanning_rule="lead only",
                work_packages=(
                    WorkPackage(
                        package_id="implement:worker-a",
                        stage_id="implement",
                        owner_role="worker-a",
                        objective="edit a",
                        write_set=("shared.txt",),
                    ),
                    WorkPackage(
                        package_id="implement:worker-b",
                        stage_id="implement",
                        owner_role="worker-b",
                        objective="edit b",
                        write_set=("shared.txt",),
                    ),
                ),
            )
            result = SupervisorRuntime(backend=backend, state_root=Path(temp_dir) / "state").execute(
                task="agent team conflicting work",
                plan=plan,
                profile=profile,
            )
            self.assertEqual(result.status, "failed")
            self.assertFalse(backend.requests)

    def test_backend_exception_becomes_failed_worker_result(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            profile = resolve_profile(repo_root)
            plan = Plan(
                mode="team",
                reason="test",
                workflow="feature",
                repo_slug=profile.repo_slug,
                stages=(
                    Stage(
                        stage_id="implement",
                        execution="serial",
                        workers=(WorkerSpec("implementation-engineer", "do work"),),
                        objective="do work",
                    ),
                ),
                wait_strategy="patient barrier wait",
                replanning_rule="lead only",
            )
            result = SupervisorRuntime(backend=CrashingBackend(), state_root=Path(temp_dir) / "state").execute(
                task="agent team build feature",
                plan=plan,
                profile=profile,
            )
            self.assertEqual(result.status, "failed")
            self.assertTrue(result.replan_required)
            self.assertEqual(result.stage_results[0].worker_results[0].status, "failed")
            self.assertIn("backend exploded", result.stage_results[0].worker_results[0].summary)

    def test_resume_run_restarts_from_first_failed_stage(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            profile = resolve_profile(repo_root)
            plan = Plan(
                mode="team",
                reason="test",
                workflow="bugfix",
                repo_slug=profile.repo_slug,
                stages=(
                    Stage("diagnose", "serial", (WorkerSpec("worker-a", "diagnose"),), "diagnose"),
                    Stage("fix", "serial", (WorkerSpec("worker-b", "fix"),), "fix"),
                    Stage("closeout", "serial", (WorkerSpec("worker-c", "close"),), "close"),
                ),
                wait_strategy="patient barrier wait",
                replanning_rule="lead only",
            )
            state_root = Path(temp_dir) / "state"
            failing = ScriptedWorkerBackend(
                {
                    ("diagnose", "worker-a"): ScriptedOutcome(summary="diagnose ok"),
                    ("fix", "worker-b"): ScriptedOutcome(status="failed", summary="fix failed"),
                }
            )
            first_run = SupervisorRuntime(backend=failing, state_root=state_root).execute(
                task="agent team fix regression",
                plan=plan,
                profile=profile,
            )
            resumed = resume_run(
                state_root=state_root,
                backend=ScriptedWorkerBackend(
                    {
                        ("fix", "worker-b"): ScriptedOutcome(summary="fix retried"),
                        ("closeout", "worker-c"): ScriptedOutcome(summary="close ok"),
                    }
                ),
                run_id=first_run.run_id,
            )
            self.assertIsNotNone(resumed)
            self.assertEqual(resumed.parent_run_id, first_run.run_id)
            self.assertEqual(resumed.start_stage_index, 1)
            self.assertEqual([stage.stage_id for stage in resumed.stage_results], ["fix", "closeout"])
            self.assertEqual(resumed.status, "completed")

    def test_replan_run_increments_plan_version(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            profile = resolve_profile(repo_root)
            state_root = Path(temp_dir) / "state"
            first_run = SupervisorRuntime(
                backend=ScriptedWorkerBackend({}),
                state_root=state_root,
            ).execute(
                task="agent team 先调研再修复",
                plan=build_plan(
                    Classification(
                        mode="team",
                        reason="explicit `agent team` request",
                        workflow="feature",
                        repo_slug=profile.repo_slug,
                        explicit_team=True,
                    )
                ),
                profile=profile,
            )
            replanned = replan_run(
                state_root=state_root,
                backend=ScriptedWorkerBackend({}),
                run_id=first_run.run_id,
                task_override="agent team 改成bugfix workflow并重新执行",
                reason="workflow mismatch",
            )
            self.assertEqual(replanned.parent_run_id, first_run.run_id)
            self.assertEqual(replanned.plan_version, 2)
            self.assertEqual(replanned.trigger, "replan")

    def test_worktree_isolation_creates_separate_workspace_for_clean_repo(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            subprocess.run(["git", "-C", str(repo_root), "init"], check=True, capture_output=True, text=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.name", "tester"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.email", "tester@local"], check=True)
            (repo_root / "README.md").write_text("hello\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo_root), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "commit", "-m", "init"], check=True, capture_output=True, text=True)

            profile = resolve_profile(repo_root)
            backend = InspectingBackend()
            result = SupervisorRuntime(
                backend=backend,
                state_root=Path(temp_dir) / "state",
                isolation_mode="worktree",
            ).execute(
                task="agent team implement feature",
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
            request, _, _ = backend.requests[0]
            self.assertEqual(result.status, "completed")
            self.assertEqual(request.workspace_mode, "worktree")
            self.assertNotEqual(request.workspace_root, repo_root)
            self.assertTrue((Path(result.run_dir) / "worktrees_manifest.json").exists())

    def test_worktree_isolation_falls_back_when_repo_is_dirty(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            subprocess.run(["git", "-C", str(repo_root), "init"], check=True, capture_output=True, text=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.name", "tester"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.email", "tester@local"], check=True)
            tracked = repo_root / "tracked.txt"
            tracked.write_text("base\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo_root), "add", "tracked.txt"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "commit", "-m", "init"], check=True, capture_output=True, text=True)
            tracked.write_text("dirty\n", encoding="utf-8")

            profile = resolve_profile(repo_root)
            backend = InspectingBackend()
            SupervisorRuntime(
                backend=backend,
                state_root=Path(temp_dir) / "state",
                isolation_mode="worktree",
            ).execute(
                task="agent team implement feature",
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
            request, _, _ = backend.requests[0]
            self.assertEqual(request.workspace_mode, "source")
            self.assertIn("dirty", request.workspace_note)

    def test_stall_timeout_marks_worker_stalled(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            profile = resolve_profile(repo_root)
            result = SupervisorRuntime(
                backend=ScriptedWorkerBackend(
                    {("implement", "worker-a"): ScriptedOutcome(delay_seconds=0.2, summary="too slow")}
                ),
                state_root=Path(temp_dir) / "state",
                stall_timeout_seconds=0.05,
            ).execute(
                task="agent team do work",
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
            self.assertEqual(result.status, "stalled")
            self.assertTrue(result.replan_required)
            self.assertEqual(result.stage_results[0].status, "stalled")
            self.assertEqual(result.stage_results[0].worker_results[0].status, "stalled")

    def test_progress_heartbeat_prevents_false_stall(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            profile = resolve_profile(repo_root)
            result = SupervisorRuntime(
                backend=ScriptedWorkerBackend(
                    {
                        ("implement", "worker-a"): ScriptedOutcome(
                            delay_seconds=0.2,
                            summary="slow but alive",
                            progress_interval_seconds=0.02,
                        )
                    }
                ),
                state_root=Path(temp_dir) / "state",
                stall_timeout_seconds=0.05,
                heartbeat_interval_seconds=0.02,
            ).execute(
                task="agent team do work slowly",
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
            self.assertEqual(result.status, "completed")
            heartbeat_path = Path(result.run_dir) / "workers" / "implement__worker-a" / "heartbeat.json"
            self.assertTrue(heartbeat_path.exists())

    def test_merge_artifacts_are_collected_for_worktree_workers(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            subprocess.run(["git", "-C", str(repo_root), "init"], check=True, capture_output=True, text=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.name", "tester"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.email", "tester@local"], check=True)
            (repo_root / "a.txt").write_text("base-a\n", encoding="utf-8")
            (repo_root / "b.txt").write_text("base-b\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo_root), "add", "a.txt", "b.txt"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "commit", "-m", "init"], check=True, capture_output=True, text=True)

            profile = resolve_profile(repo_root)
            state_root = Path(temp_dir) / "state"
            result = SupervisorRuntime(
                backend=ModifyingBackend(
                    {
                        ("parallel-edit", "worker-a"): ("a.txt", "changed-a\n"),
                        ("parallel-edit", "worker-b"): ("b.txt", "changed-b\n"),
                    }
                ),
                state_root=state_root,
                isolation_mode="worktree",
            ).execute(
                task="agent team edit both files",
                plan=Plan(
                    mode="team",
                    reason="test",
                    workflow="feature",
                    repo_slug=profile.repo_slug,
                    stages=(
                        Stage(
                            "parallel-edit",
                            "parallel",
                            (WorkerSpec("worker-a", "edit a"), WorkerSpec("worker-b", "edit b")),
                            "edit files",
                        ),
                    ),
                    wait_strategy="patient barrier wait",
                    replanning_rule="lead only",
                ),
                profile=profile,
            )
            loaded = load_run(state_root, result.run_id)
            merge_plan = build_merge_plan(loaded)
            self.assertTrue(merge_plan["safe_to_apply"])
            self.assertEqual(len(merge_plan["patch_records"]), 2)
            self.assertTrue((loaded.run_dir / "workers" / "parallel-edit__worker-a" / "patch.diff").exists())
            self.assertTrue((loaded.run_dir / "workers" / "parallel-edit__worker-b" / "patch.diff").exists())

    def test_apply_safe_merge_applies_non_overlapping_patches(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            subprocess.run(["git", "-C", str(repo_root), "init"], check=True, capture_output=True, text=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.name", "tester"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.email", "tester@local"], check=True)
            (repo_root / "a.txt").write_text("base-a\n", encoding="utf-8")
            (repo_root / "b.txt").write_text("base-b\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo_root), "add", "a.txt", "b.txt"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "commit", "-m", "init"], check=True, capture_output=True, text=True)

            profile = resolve_profile(repo_root)
            state_root = Path(temp_dir) / "state"
            result = SupervisorRuntime(
                backend=ModifyingBackend(
                    {
                        ("parallel-edit", "worker-a"): ("a.txt", "changed-a\n"),
                        ("parallel-edit", "worker-b"): ("b.txt", "changed-b\n"),
                    }
                ),
                state_root=state_root,
                isolation_mode="worktree",
            ).execute(
                task="agent team edit both files",
                plan=Plan(
                    mode="team",
                    reason="test",
                    workflow="feature",
                    repo_slug=profile.repo_slug,
                    stages=(
                        Stage(
                            "parallel-edit",
                            "parallel",
                            (WorkerSpec("worker-a", "edit a"), WorkerSpec("worker-b", "edit b")),
                            "edit files",
                        ),
                    ),
                    wait_strategy="patient barrier wait",
                    replanning_rule="lead only",
                ),
                profile=profile,
            )
            loaded = load_run(state_root, result.run_id)
            merge_result = apply_safe_merge(loaded)
            self.assertEqual(len(merge_result["applied"]), 2)
            self.assertEqual((repo_root / "a.txt").read_text(encoding="utf-8"), "changed-a\n")
            self.assertEqual((repo_root / "b.txt").read_text(encoding="utf-8"), "changed-b\n")

    def test_same_file_disjoint_hunks_are_safe_to_apply(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            subprocess.run(["git", "-C", str(repo_root), "init"], check=True, capture_output=True, text=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.name", "tester"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.email", "tester@local"], check=True)
            (repo_root / "shared.txt").write_text(
                "\n".join([f"line-{index}" for index in range(12)]) + "\n",
                encoding="utf-8",
            )
            subprocess.run(["git", "-C", str(repo_root), "add", "shared.txt"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "commit", "-m", "init"], check=True, capture_output=True, text=True)
            profile = resolve_profile(repo_root)
            state_root = Path(temp_dir) / "state"
            result = SupervisorRuntime(
                backend=LineEditingBackend(
                    {
                        ("parallel-edit", "worker-a"): ("shared.txt", 0, "changed-a"),
                        ("parallel-edit", "worker-b"): ("shared.txt", 11, "changed-z"),
                    }
                ),
                state_root=state_root,
                isolation_mode="worktree",
            ).execute(
                task="agent team edit separate hunks",
                plan=Plan(
                    mode="team",
                    reason="test",
                    workflow="feature",
                    repo_slug=profile.repo_slug,
                    stages=(
                        Stage(
                            "parallel-edit",
                            "parallel",
                            (WorkerSpec("worker-a", "edit first line"), WorkerSpec("worker-b", "edit last line")),
                            "edit shared file safely",
                        ),
                    ),
                    wait_strategy="patient barrier wait",
                    replanning_rule="lead only",
                ),
                profile=profile,
            )
            loaded = load_run(state_root, result.run_id)
            merge_plan = build_merge_plan(loaded)
            self.assertTrue(merge_plan["safe_to_apply"])
            self.assertTrue(
                all(
                    record["merge_class"] in {"safe_non_overlapping", "safe_same_file_disjoint_hunks"}
                    for record in merge_plan["patch_records"]
                )
            )

    def test_overlapping_hunks_generate_blocked_merge_plan(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            subprocess.run(["git", "-C", str(repo_root), "init"], check=True, capture_output=True, text=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.name", "tester"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.email", "tester@local"], check=True)
            (repo_root / "shared.txt").write_text("a\nb\nc\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo_root), "add", "shared.txt"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "commit", "-m", "init"], check=True, capture_output=True, text=True)
            profile = resolve_profile(repo_root)
            state_root = Path(temp_dir) / "state"
            result = SupervisorRuntime(
                backend=LineEditingBackend(
                    {
                        ("parallel-edit", "worker-a"): ("shared.txt", 1, "changed-b-left"),
                        ("parallel-edit", "worker-b"): ("shared.txt", 1, "changed-b-right"),
                    }
                ),
                state_root=state_root,
                isolation_mode="worktree",
            ).execute(
                task="agent team edit overlapping hunks",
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
            loaded = load_run(state_root, result.run_id)
            merge_plan = build_merge_plan(loaded)
            self.assertFalse(merge_plan["safe_to_apply"])
            self.assertTrue(merge_plan["overlaps"])

    def test_worktree_stall_retries_once_and_completes(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "AutoFigure-Edit"
            repo_root.mkdir()
            subprocess.run(["git", "-C", str(repo_root), "init"], check=True, capture_output=True, text=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.name", "tester"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "config", "user.email", "tester@local"], check=True)
            (repo_root / "README.md").write_text("hello\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo_root), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(repo_root), "commit", "-m", "init"], check=True, capture_output=True, text=True)
            profile = resolve_profile(repo_root)
            backend = FlakyStallBackend()
            result = SupervisorRuntime(
                backend=backend,
                state_root=Path(temp_dir) / "state",
                isolation_mode="worktree",
                max_worker_retries=1,
            ).execute(
                task="agent team retry stalled worker",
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
            self.assertEqual(result.status, "completed")
            self.assertEqual(result.stage_results[0].worker_results[0].retry_count, 1)


if __name__ == "__main__":
    unittest.main()
