from __future__ import annotations

from pathlib import Path
import re
from typing import Iterable, Sequence

from .classifier import Classification
from .contracts import ExecutionSpec, RepoScan


SOURCE_HINTS = ("src", "app", "lib", "server", "backend", "frontend", "web")
TEST_HINTS = ("tests", "test", "__tests__")
DOC_HINTS = ("docs", "doc", "readme", "README")
IGNORED_DIR_NAMES = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    "dist",
    "build",
}
IGNORED_FILE_SUFFIXES = {".pyc", ".pyo"}
IGNORED_FILE_NAMES = {".DS_Store"}
CONFIG_NAMES = (
    "pyproject.toml",
    "package.json",
    "requirements.txt",
    "setup.py",
    "Cargo.toml",
    "go.mod",
    "Makefile",
)
NON_ONE_SHOT_HINTS = (
    "architecture",
    "refactor",
    "migration",
    "rewrite",
    "overhaul",
    "重构",
    "架构",
    "迁移",
    "全面",
)


def build_execution_spec(classification: Classification, repo_root: Path | None, task: str) -> ExecutionSpec:
    repo_scan = scan_repository(repo_root, task)
    repo_areas = _select_repo_areas(repo_scan)
    validation_bundle = _build_validation_bundle(repo_scan, classification.workflow)
    one_shot_candidate, one_shot_reason = _classify_one_shot(task, classification, repo_scan)
    planner_notes = _planner_notes(classification, repo_scan, one_shot_candidate, one_shot_reason)
    success_criteria = _success_criteria(classification.workflow, validation_bundle)
    assumptions = ("bounded repository scope", "planner-owned stage graph remains valid")
    unknowns = ()
    if not repo_scan.matched_paths and repo_scan.source_paths:
        unknowns = ("task-to-file mapping inferred from repository shape, not explicit path mentions",)
    return ExecutionSpec(
        one_shot_candidate=one_shot_candidate,
        one_shot_reason=one_shot_reason,
        success_criteria=success_criteria,
        assumptions=assumptions,
        unknowns=unknowns,
        repo_areas=repo_areas,
        validation_bundle=validation_bundle,
        planner_notes=planner_notes,
        repo_scan=repo_scan,
    )


def scan_repository(repo_root: Path | None, task: str = "") -> RepoScan:
    if repo_root is None or not repo_root.exists():
        return RepoScan()
    entries = [
        path.name
        for path in sorted(repo_root.iterdir())
        if not _should_ignore_path(path)
    ]
    source_paths = _collect_named_paths(repo_root, SOURCE_HINTS)
    test_paths = _collect_named_paths(repo_root, TEST_HINTS)
    doc_paths = _collect_named_paths(repo_root, DOC_HINTS)
    config_files = tuple(name for name in entries if name in CONFIG_NAMES)
    matched_paths = _match_paths(repo_root, task)
    return RepoScan(
        top_level_entries=tuple(entries),
        source_paths=source_paths,
        test_paths=test_paths,
        doc_paths=doc_paths,
        config_files=config_files,
        matched_paths=matched_paths,
    )


def _collect_named_paths(repo_root: Path, hints: Sequence[str]) -> tuple[str, ...]:
    results = []
    for path in sorted(repo_root.rglob("*")):
        if _should_ignore_path(path):
            continue
        name = path.name.lower()
        if any(hint in name for hint in hints):
            results.append(str(path.relative_to(repo_root)))
    return tuple(dict.fromkeys(results))


def _match_paths(repo_root: Path, task: str) -> tuple[str, ...]:
    if not task.strip():
        return ()
    tokens = {
        token
        for token in re.findall(r"[a-zA-Z0-9_./-]{3,}", task.lower())
        if token not in {"agent", "team", "feature", "bugfix", "review", "tests"}
    }
    normalized = task.lower()
    semantic_hints = set()
    if any(word in normalized for word in ("测试", "test", "pytest", "unittest")):
        semantic_hints.add("tests")
    if any(word in normalized for word in ("文档", "readme", "docs", "documentation")):
        semantic_hints.add("docs")
    if any(word in normalized for word in ("前端", "frontend", "web", "ui")):
        semantic_hints.add("web")
    tokens |= semantic_hints
    matches = []
    for path in sorted(repo_root.rglob("*")):
        if _should_ignore_path(path) or path.is_dir():
            continue
        relative = str(path.relative_to(repo_root))
        lowered = relative.lower()
        if any(token in lowered for token in tokens):
            matches.append(relative)
    return tuple(dict.fromkeys(matches))


def _should_ignore_path(path: Path) -> bool:
    if any(part in IGNORED_DIR_NAMES for part in path.parts):
        return True
    if path.name in IGNORED_FILE_NAMES:
        return True
    if path.suffix in IGNORED_FILE_SUFFIXES:
        return True
    return False


def _select_repo_areas(repo_scan: RepoScan) -> tuple[str, ...]:
    candidates = repo_scan.matched_paths or repo_scan.source_paths or repo_scan.top_level_entries
    areas = list(candidates[:6])
    if repo_scan.test_paths:
        areas.extend(path for path in repo_scan.test_paths[:2] if path not in areas)
    if repo_scan.doc_paths:
        areas.extend(path for path in repo_scan.doc_paths[:2] if path not in areas)
    return tuple(areas)


def _build_validation_bundle(repo_scan: RepoScan, workflow: str) -> tuple[str, ...]:
    bundle = []
    config = set(repo_scan.config_files)
    if "pyproject.toml" in config and repo_scan.test_paths:
        bundle.append("PYTHONPATH=src python3 -m unittest discover -s tests -v")
    elif repo_scan.test_paths:
        bundle.append("python3 -m unittest discover -s tests -v")
    if "package.json" in config and repo_scan.test_paths:
        bundle.append("npm test")
    return tuple(dict.fromkeys(bundle))


def _classify_one_shot(task: str, classification: Classification, repo_scan: RepoScan) -> tuple[bool, str]:
    text = task.lower()
    if classification.mode != "team":
        return False, "single-agent task"
    if classification.workflow not in {"feature", "bugfix"}:
        return False, f"{classification.workflow} workflow stays conservative"
    if any(token in text for token in NON_ONE_SHOT_HINTS):
        return False, "task looks open-ended or cross-cutting"
    if not (repo_scan.source_paths or repo_scan.matched_paths or repo_scan.top_level_entries):
        return False, "repository shape is unknown"
    if len(repo_scan.matched_paths) > 12:
        return False, "too many directly matched files"
    return True, "bounded coding task with inspectable repository scope"


def _planner_notes(
    classification: Classification,
    repo_scan: RepoScan,
    one_shot_candidate: bool,
    one_shot_reason: str,
) -> tuple[str, ...]:
    notes = [
        f"workflow={classification.workflow}",
        f"one_shot_candidate={'yes' if one_shot_candidate else 'no'}",
        f"one_shot_reason={one_shot_reason}",
    ]
    if repo_scan.matched_paths:
        notes.append("task tokens matched repository paths directly")
    elif repo_scan.source_paths:
        notes.append("planner used source-path heuristics because task paths were not explicit")
    if repo_scan.test_paths:
        notes.append("tests detected; include validation closeout")
    if repo_scan.doc_paths:
        notes.append("docs detected; doc closeout may write docs safely")
    return tuple(notes)


def _success_criteria(workflow: str, validation_bundle: Iterable[str]) -> tuple[str, ...]:
    criteria = ["finish the planned stage graph without overlap"]
    if workflow in {"feature", "bugfix"}:
        criteria.append("produce bounded code changes owned by explicit packages")
    if tuple(validation_bundle):
        criteria.append("required validation commands complete successfully")
    return tuple(criteria)
