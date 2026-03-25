from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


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


if __name__ == "__main__":
    unittest.main()
