from __future__ import annotations

from pathlib import Path
import subprocess
import stat
import tempfile
import textwrap
import time
import unittest

from codex_team.contracts import Plan, Stage, WorkerSpec
from codex_team.process_ops import is_pid_alive
from codex_team.worker import CodexExecWorkerBackend, WorkerRequest, build_worker_prompt


class WorkerBackendTests(unittest.TestCase):
    def test_is_pid_alive_treats_zombie_as_dead(self) -> None:
        process = subprocess.Popen(["/bin/sh", "-c", "exit 0"])
        try:
            deadline = time.time() + 2.0
            while time.time() < deadline:
                if process.poll() is not None:
                    break
                time.sleep(0.01)
            self.assertIsNotNone(process.poll())
            self.assertFalse(is_pid_alive(process.pid))
        finally:
            process.wait(timeout=1.0)

    def test_codex_exec_backend_runs_fake_codex_binary(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            repo_root = temp / "repo"
            repo_root.mkdir()
            profile_path = temp / "profile" / ".codex"
            default_profile_path = temp / "default" / ".codex"
            (profile_path / "agents").mkdir(parents=True)
            (default_profile_path / "agents").mkdir(parents=True)
            (default_profile_path / "agents" / "worker-a.md").write_text(
                "# worker-a\n\nTest role contract.\n",
                encoding="utf-8",
            )
            fake_codex = temp / "fake-codex"
            fake_codex.write_text(
                textwrap.dedent(
                    """\
                    #!/usr/bin/env python3
                    import sys
                    from pathlib import Path

                    args = sys.argv[1:]
                    output_path = Path(args[args.index("--output-last-message") + 1])
                    output_path.write_text("fake codex ok\\n", encoding="utf-8")
                    print("fake stdout")
                    """
                ),
                encoding="utf-8",
            )
            fake_codex.chmod(fake_codex.stat().st_mode | stat.S_IXUSR)
            worker_output_dir = temp / "worker"
            worker_output_dir.mkdir()
            plan = Plan(
                mode="single",
                reason="test",
                workflow="feature",
                repo_slug="repo",
                stages=(Stage("solo", "serial", (WorkerSpec("worker-a", "do"),), "do"),),
                wait_strategy="none",
                replanning_rule="none",
            )
            request = WorkerRequest(
                run_id="run_test",
                repo_root=repo_root,
                workspace_root=repo_root,
                workspace_mode="source",
                workspace_note="test",
                profile_path=profile_path,
                default_profile_path=default_profile_path,
                task="test task",
                workflow="feature",
                plan=plan,
                stage=plan.stages[0],
                worker=plan.stages[0].workers[0],
                worker_output_dir=worker_output_dir,
            )
            prompt = build_worker_prompt(request)
            self.assertIn("Test role contract.", prompt)
            result = CodexExecWorkerBackend(codex_bin=str(fake_codex)).run(request)
            self.assertEqual(result.status, "completed")
            self.assertIn("fake codex ok", result.summary)
            self.assertTrue((worker_output_dir / "stdout.log").exists())
            self.assertTrue((worker_output_dir / "stderr.log").exists())
            self.assertTrue((worker_output_dir / "last_message.txt").exists())

    def test_codex_exec_backend_marks_stalled_on_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            repo_root = temp / "repo"
            repo_root.mkdir()
            profile_path = temp / "profile" / ".codex"
            default_profile_path = temp / "default" / ".codex"
            (profile_path / "agents").mkdir(parents=True)
            (default_profile_path / "agents").mkdir(parents=True)
            (default_profile_path / "agents" / "worker-a.md").write_text(
                "# worker-a\n\nTest role contract.\n",
                encoding="utf-8",
            )
            fake_codex = temp / "fake-codex-slow"
            fake_codex.write_text(
                textwrap.dedent(
                    """\
                    #!/usr/bin/env python3
                    import time
                    time.sleep(1.0)
                    """
                ),
                encoding="utf-8",
            )
            fake_codex.chmod(fake_codex.stat().st_mode | stat.S_IXUSR)
            worker_output_dir = temp / "worker"
            worker_output_dir.mkdir()
            plan = Plan(
                mode="single",
                reason="test",
                workflow="feature",
                repo_slug="repo",
                stages=(Stage("solo", "serial", (WorkerSpec("worker-a", "do"),), "do"),),
                wait_strategy="none",
                replanning_rule="none",
            )
            request = WorkerRequest(
                run_id="run_test",
                repo_root=repo_root,
                workspace_root=repo_root,
                workspace_mode="source",
                workspace_note="test",
                profile_path=profile_path,
                default_profile_path=default_profile_path,
                task="test task",
                workflow="feature",
                plan=plan,
                stage=plan.stages[0],
                worker=plan.stages[0].workers[0],
                worker_output_dir=worker_output_dir,
            )
            result = CodexExecWorkerBackend(codex_bin=str(fake_codex)).run(request, stall_timeout_seconds=0.05)
            self.assertEqual(result.status, "stalled")
            self.assertIn("stalled", result.error)


if __name__ == "__main__":
    unittest.main()
