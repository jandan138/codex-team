from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from codex_team.classifier import Classification
from codex_team.planner import build_plan
from codex_team.spec_ops import scan_repository


class SpecOpsTests(unittest.TestCase):
    def test_scan_repository_ignores_cache_and_build_noise(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "ExampleRepo"
            (repo_root / "src").mkdir(parents=True)
            (repo_root / "tests").mkdir()
            (repo_root / "__pycache__").mkdir()
            (repo_root / ".pytest_cache").mkdir()
            (repo_root / "build").mkdir()
            (repo_root / "node_modules").mkdir()
            (repo_root / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
            (repo_root / "tests" / "test_app.py").write_text("import unittest\n", encoding="utf-8")
            (repo_root / "__pycache__" / "app.cpython-311.pyc").write_bytes(b"noise")
            (repo_root / ".pytest_cache" / "state").write_text("noise\n", encoding="utf-8")
            (repo_root / "build" / "artifact.txt").write_text("noise\n", encoding="utf-8")
            (repo_root / "node_modules" / "leftpad.js").write_text("noise\n", encoding="utf-8")

            scan = scan_repository(repo_root, "agent team 检查 tests 和 app")

            self.assertIn("src/app.py", scan.source_paths)
            self.assertIn("tests/test_app.py", scan.test_paths)
            self.assertNotIn("__pycache__", scan.top_level_entries)
            self.assertNotIn(".pytest_cache", scan.top_level_entries)
            self.assertNotIn("build", scan.top_level_entries)
            self.assertNotIn("node_modules", scan.top_level_entries)
            self.assertFalse(any("__pycache__" in path for path in scan.matched_paths))
            self.assertFalse(any(path.endswith(".pyc") for path in scan.matched_paths))

    def test_build_plan_repo_areas_and_work_packages_exclude_noise(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir) / "ExampleRepo"
            (repo_root / "src").mkdir(parents=True)
            (repo_root / "tests").mkdir()
            (repo_root / "__pycache__").mkdir()
            (repo_root / "src" / "service.py").write_text("print('ok')\n", encoding="utf-8")
            (repo_root / "tests" / "test_service.py").write_text("import unittest\n", encoding="utf-8")
            (repo_root / "__pycache__" / "service.cpython-311.pyc").write_bytes(b"noise")

            plan = build_plan(
                Classification(
                    mode="team",
                    reason="explicit `agent team` request",
                    workflow="feature",
                    repo_slug="examplerepo",
                    explicit_team=True,
                ),
                repo_root=repo_root,
                task="agent team 为 service 增加一个小功能并检查 tests",
            )

            self.assertFalse(any("__pycache__" in path for path in plan.execution_spec.repo_areas))
            self.assertFalse(
                any("__pycache__" in path or path.endswith(".pyc") for package in plan.work_packages for path in package.read_set)
            )
            self.assertFalse(
                any("__pycache__" in path or path.endswith(".pyc") for package in plan.work_packages for path in package.write_set)
            )


if __name__ == "__main__":
    unittest.main()
