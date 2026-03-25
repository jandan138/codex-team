from __future__ import annotations

from pathlib import Path
import tempfile
import time
import unittest

from codex_team.classifier import Classification
from codex_team.contracts import Plan, Stage, WorkerSpec
from codex_team.planner import build_plan
from codex_team.profiles import resolve_profile
from codex_team.runtime import SupervisorRuntime
from codex_team.worker import ScriptedOutcome, ScriptedWorkerBackend


class CrashingBackend:
    name = "crashing"

    def run(self, request):
        raise RuntimeError("backend exploded")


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


if __name__ == "__main__":
    unittest.main()
