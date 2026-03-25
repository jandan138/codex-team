from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess


@dataclass(frozen=True)
class WorkspaceSelection:
    root: Path
    mode: str
    note: str = ""


def select_workspace(
    repo_root: Path,
    worktrees_root: Path,
    stage_id: str,
    role: str,
    isolation_mode: str,
    plan_mode: str,
    attempt_index: int = 0,
) -> WorkspaceSelection:
    if isolation_mode == "none":
        return WorkspaceSelection(root=repo_root, mode="source", note="isolation disabled")
    if isolation_mode == "auto" and plan_mode != "team":
        return WorkspaceSelection(root=repo_root, mode="source", note="auto isolation skipped in single mode")
    if not _is_git_repo(repo_root):
        return WorkspaceSelection(root=repo_root, mode="source", note="not a git work tree")
    if _is_git_dirty(repo_root):
        return WorkspaceSelection(root=repo_root, mode="source", note="source repo is dirty; worktree fallback")

    suffix = f"__attempt{attempt_index + 1}" if attempt_index > 0 else ""
    worktree_root = worktrees_root / f"{stage_id}__{role}{suffix}"
    completed = subprocess.run(
        ["git", "-C", str(repo_root), "worktree", "add", "--detach", str(worktree_root), "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        note = completed.stderr.strip() or "git worktree add failed"
        return WorkspaceSelection(root=repo_root, mode="source", note=note)
    return WorkspaceSelection(root=worktree_root, mode="worktree", note="git worktree created")


def _is_git_repo(repo_root: Path) -> bool:
    completed = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--is-inside-work-tree"],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.returncode == 0 and completed.stdout.strip() == "true"


def _is_git_dirty(repo_root: Path) -> bool:
    completed = subprocess.run(
        ["git", "-C", str(repo_root), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.returncode == 0 and bool(completed.stdout.strip())
