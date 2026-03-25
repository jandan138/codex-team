from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from typing import Dict, Iterable, List, Set

from .locks import FileLock
from .process_ops import is_pid_alive
from .retention import (
    PROTECTED_RUNS_PER_REPO,
    classify_retention_class,
    is_expired,
    is_terminal_status,
    retention_until_iso,
    utcnow,
    utcnow_iso,
)
from .state_store import find_latest_run_dir, read_json, write_json


def register_workspace_owner(
    run_dir: Path,
    worker_dir: Path,
    workspace_root: Path,
    workspace_mode: str,
    stage_id: str,
    role: str,
    attempt_index: int = 0,
) -> None:
    owner_payload = {
        "stage_id": stage_id,
        "role": role,
        "attempt_index": attempt_index,
        "workspace_root": str(workspace_root),
        "workspace_mode": workspace_mode,
        "registered_at": utcnow_iso(),
        "released_at": "",
        "release_reason": "",
    }
    write_json(worker_dir / "workspace_owner.json", owner_payload)
    manifest_path = run_dir / "worktrees_manifest.json"
    with FileLock(manifest_path.with_suffix(".lock")):
        manifest = _load_manifest(manifest_path)
        manifest["entries"].append(owner_payload)
        write_json(manifest_path, manifest)


def release_worktree(
    run_dir: Path,
    workspace_root: Path,
    release_reason: str,
    dry_run: bool = False,
) -> Dict[str, object]:
    manifest_path = run_dir / "worktrees_manifest.json"
    manifest = _load_manifest(manifest_path)
    updated = False
    removed = False
    for entry in manifest["entries"]:
        if entry.get("workspace_root") != str(workspace_root):
            continue
        if entry.get("released_at"):
            updated = True
            continue
        entry["released_at"] = utcnow_iso()
        entry["release_reason"] = release_reason
        updated = True
    if updated:
        write_json(manifest_path, manifest)
    if workspace_root.exists() and _is_git_worktree(workspace_root):
        if not dry_run:
            completed = subprocess.run(
                ["git", "-C", str(workspace_root), "worktree", "remove", "--force", str(workspace_root)],
                capture_output=True,
                text=True,
                check=False,
            )
            if completed.returncode != 0:
                # fallback when running from inside the worktree itself or detached refs
                shutil.rmtree(workspace_root, ignore_errors=True)
            removed = True
        else:
            removed = True
    elif workspace_root.exists():
        if not dry_run:
            shutil.rmtree(workspace_root, ignore_errors=True)
        removed = True
    return {
        "workspace_root": str(workspace_root),
        "release_reason": release_reason,
        "removed": removed,
    }


def finalize_run_artifacts(run_dir: Path, dry_run: bool = False) -> Dict[str, object]:
    summary_path = run_dir / "summary.json"
    plan_path = run_dir / "plan.json"
    if not summary_path.exists() or not plan_path.exists():
        return {"run_dir": str(run_dir), "status": "skipped", "reason": "missing summary or plan"}
    summary = read_json(summary_path)
    plan = read_json(plan_path)
    changed = False

    if not summary.get("created_at"):
        summary["created_at"] = summary.get("started_at") or utcnow_iso()
        changed = True
    if not summary.get("started_at"):
        summary["started_at"] = summary.get("created_at") or utcnow_iso()
        changed = True
    if is_terminal_status(str(summary.get("status", ""))) and not summary.get("ended_at"):
        summary["ended_at"] = utcnow_iso()
        changed = True
    if _should_mark_abandoned(summary):
        summary["status"] = "abandoned"
        summary["replan_required"] = True
        summary["ended_at"] = summary.get("ended_at") or utcnow_iso()
        changed = True

    merge_pending = _has_pending_merge(run_dir)
    retention_class = classify_retention_class(summary, merge_pending=merge_pending)
    if summary.get("retention_class") != retention_class:
        summary["retention_class"] = retention_class
        changed = True
    if not summary.get("retention_until"):
        anchor = str(summary.get("ended_at") or summary.get("started_at") or utcnow_iso())
        summary["retention_until"] = retention_until_iso(retention_class, anchor)
        changed = True
    if "gc_eligible" not in summary:
        summary["gc_eligible"] = is_terminal_status(str(summary.get("status", ""))) and retention_class != "pinned"
        changed = True
    summary.setdefault("cleanup_status", "pending")
    summary.setdefault("finalized_at", "")
    summary.setdefault("supervisor_started_at", "")
    summary.setdefault("supervisor_exited_at", "")

    cleanup_actions = release_completed_worktrees(run_dir, dry_run=dry_run)
    if cleanup_actions:
        summary["cleanup_status"] = "cleaned"
        changed = True
    else:
        summary["cleanup_status"] = summary.get("cleanup_status", "pending") or "pending"
        changed = True
    if is_terminal_status(str(summary.get("status", ""))) and not summary.get("finalized_at"):
        summary["finalized_at"] = utcnow_iso()
        changed = True

    if changed and not dry_run:
        write_json(summary_path, summary)
    return {
        "run_dir": str(run_dir),
        "status": str(summary.get("status", "")),
        "retention_class": retention_class,
        "cleanup_actions": cleanup_actions,
        "merge_pending": merge_pending,
    }


def release_completed_worktrees(run_dir: Path, dry_run: bool = False) -> List[Dict[str, object]]:
    manifest = _load_manifest(run_dir / "worktrees_manifest.json")
    actions: List[Dict[str, object]] = []
    applied_workers = _applied_worker_keys(run_dir)
    merge_index = _load_merge_index(run_dir)
    for entry in manifest["entries"]:
        if entry.get("workspace_mode") != "worktree":
            continue
        if entry.get("released_at"):
            continue
        workspace_root = Path(entry["workspace_root"])
        worker_key = f"{entry.get('stage_id', '')}:{entry.get('role', '')}"
        merge_record = merge_index.get(worker_key, {})
        patch_exists = bool(merge_record.get("patch_exists"))
        if not patch_exists:
            actions.append(release_worktree(run_dir, workspace_root, "no patchable changes", dry_run=dry_run))
            continue
        if worker_key in applied_workers:
            actions.append(release_worktree(run_dir, workspace_root, "patch merged", dry_run=dry_run))
    return actions


def gc_runs(state_root: Path, repo_root: Path | None = None, dry_run: bool = False) -> Dict[str, object]:
    state_root = state_root.resolve()
    report = {
        "state_root": str(state_root),
        "dry_run": dry_run,
        "finalized": [],
        "deleted_runs": [],
        "protected_runs": [],
    }
    touched_repo_roots: Set[Path] = set()
    if repo_root:
        from .profiles import resolve_profile

        repo_dirs = [resolve_profile(repo_root).repo_slug]
    else:
        repo_dirs = [path.name for path in sorted(state_root.glob("*")) if path.is_dir() and path.name != "daemon"]
    for repo_slug in repo_dirs:
        repo_dir = state_root / repo_slug
        if not repo_dir.exists():
            continue
        run_dirs = sorted(path for path in repo_dir.iterdir() if path.is_dir())
        protected = {path.name for path in run_dirs[-PROTECTED_RUNS_PER_REPO:]}
        for run_dir in run_dirs:
            result = finalize_run_artifacts(run_dir, dry_run=dry_run)
            report["finalized"].append(result)
            summary_path = run_dir / "summary.json"
            plan_path = run_dir / "plan.json"
            if not summary_path.exists() or not plan_path.exists():
                continue
            summary = read_json(summary_path)
            plan = read_json(plan_path)
            touched_repo_roots.add(Path(plan["repo_root"]))
            if run_dir.name in protected or summary.get("retention_class") == "pinned":
                report["protected_runs"].append(run_dir.name)
                continue
            if not summary.get("gc_eligible") or not is_expired(str(summary.get("retention_until", "")), now=utcnow()):
                continue
            release_completed_worktrees(run_dir, dry_run=dry_run)
            if not dry_run:
                shutil.rmtree(run_dir, ignore_errors=True)
            report["deleted_runs"].append(run_dir.name)
    for repo_path in touched_repo_roots:
        subprocess.run(["git", "-C", str(repo_path), "worktree", "prune"], capture_output=True, text=True, check=False)
    report_path = state_root / "gc_report.json"
    if not dry_run:
        write_json(report_path, report)
    return report


def mark_run_cancelled(run_dir: Path, reason: str) -> None:
    summary_path = run_dir / "summary.json"
    if not summary_path.exists():
        return
    summary = read_json(summary_path)
    summary["status"] = "cancelled"
    summary["ended_at"] = summary.get("ended_at") or utcnow_iso()
    summary["replan_required"] = False
    summary["cleanup_status"] = summary.get("cleanup_status", "pending")
    summary["trigger_reason"] = summary.get("trigger_reason", "") or reason
    write_json(summary_path, summary)


def _load_manifest(path: Path) -> Dict[str, object]:
    if not path.exists():
        return {"entries": []}
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return {"entries": []}
    payload = json.loads(raw)
    payload.setdefault("entries", [])
    return payload


def _has_pending_merge(run_dir: Path) -> bool:
    merge_result_exists = (run_dir / "merge_result.json").exists()
    for path in sorted((run_dir / "workers").glob("*/merge.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("patch_exists") and not merge_result_exists:
            return True
    return False


def _load_merge_index(run_dir: Path) -> Dict[str, Dict[str, object]]:
    records: Dict[str, Dict[str, object]] = {}
    for path in sorted((run_dir / "workers").glob("*/merge.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        key = f"{payload.get('stage_id', '')}:{payload.get('role', '')}"
        records[key] = payload
    return records


def _applied_worker_keys(run_dir: Path) -> Set[str]:
    path = run_dir / "merge_result.json"
    if not path.exists():
        return set()
    payload = read_json(path)
    return {
        f"{item.get('stage_id', '')}:{item.get('role', '')}"
        for item in payload.get("applied", [])
    }


def _is_git_worktree(path: Path) -> bool:
    completed = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--is-inside-work-tree"],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.returncode == 0 and completed.stdout.strip() == "true"


def _should_mark_abandoned(summary: Dict[str, object]) -> bool:
    status = str(summary.get("status", ""))
    if is_terminal_status(status):
        return False
    if not summary.get("detached"):
        return False
    pid = int(summary.get("supervisor_pid", 0) or 0)
    if pid <= 0:
        return False
    return not is_pid_alive(pid)
