from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
from typing import TYPE_CHECKING, Dict, Iterable, List, Optional, Tuple

if TYPE_CHECKING:
    from .run_ops import LoadedRun


@dataclass(frozen=True)
class WorkerMergeRecord:
    stage_id: str
    role: str
    workspace_root: str
    workspace_mode: str
    source_repo_root: str
    changed_files: Tuple[str, ...]
    patch_path: str
    patch_exists: bool
    can_apply: bool
    note: str


def collect_worker_merge_artifacts(
    repo_root: Path,
    workspace_root: Path,
    workspace_mode: str,
    stage_id: str,
    role: str,
    worker_dir: Path,
) -> WorkerMergeRecord:
    if workspace_mode != "worktree":
        record = WorkerMergeRecord(
            stage_id=stage_id,
            role=role,
            workspace_root=str(workspace_root),
            workspace_mode=workspace_mode,
            source_repo_root=str(repo_root),
            changed_files=(),
            patch_path="",
            patch_exists=False,
            can_apply=False,
            note="merge collection skipped because worker did not run in a worktree",
        )
        _write_merge_record(worker_dir, record)
        return record

    if not _is_git_repo(workspace_root):
        record = WorkerMergeRecord(
            stage_id=stage_id,
            role=role,
            workspace_root=str(workspace_root),
            workspace_mode=workspace_mode,
            source_repo_root=str(repo_root),
            changed_files=(),
            patch_path="",
            patch_exists=False,
            can_apply=False,
            note="merge collection skipped because workspace is not a git work tree",
        )
        _write_merge_record(worker_dir, record)
        return record

    _intent_to_add_all(workspace_root)
    changed_files = tuple(_list_changed_files(workspace_root))
    patch_path = worker_dir / "patch.diff"
    patch_text = _build_patch(workspace_root)
    if patch_text:
        patch_path.write_text(patch_text, encoding="utf-8")
        patch_exists = True
        can_apply = True
        note = "patch exported from worktree"
    else:
        patch_exists = False
        can_apply = False
        note = "no patchable changes were detected"

    record = WorkerMergeRecord(
        stage_id=stage_id,
        role=role,
        workspace_root=str(workspace_root),
        workspace_mode=workspace_mode,
        source_repo_root=str(repo_root),
        changed_files=changed_files,
        patch_path=str(patch_path) if patch_exists else "",
        patch_exists=patch_exists,
        can_apply=can_apply,
        note=note,
    )
    _write_merge_record(worker_dir, record)
    (worker_dir / "changed_files.txt").write_text("\n".join(changed_files) + ("\n" if changed_files else ""), encoding="utf-8")
    return record


def load_worker_merge_records(loaded: "LoadedRun") -> List[WorkerMergeRecord]:
    records = []
    for path in sorted((loaded.run_dir / "workers").glob("*/merge.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        records.append(
            WorkerMergeRecord(
                stage_id=payload["stage_id"],
                role=payload["role"],
                workspace_root=payload["workspace_root"],
                workspace_mode=payload["workspace_mode"],
                source_repo_root=payload["source_repo_root"],
                changed_files=tuple(payload.get("changed_files", ())),
                patch_path=payload.get("patch_path", ""),
                patch_exists=bool(payload.get("patch_exists", False)),
                can_apply=bool(payload.get("can_apply", False)),
                note=payload.get("note", ""),
            )
        )
    return records


def build_merge_plan(loaded: "LoadedRun") -> Dict[str, object]:
    records = load_worker_merge_records(loaded)
    patch_records = [record for record in records if record.patch_exists]
    file_owners: Dict[str, List[str]] = {}
    for record in patch_records:
        for changed in record.changed_files:
            file_owners.setdefault(changed, []).append(f"{record.stage_id}:{record.role}")
    overlaps = {
        path: owners
        for path, owners in file_owners.items()
        if len(owners) > 1
    }
    return {
        "run_id": loaded.summary["run_id"],
        "repo_root": loaded.plan_record["repo_root"],
        "patch_records": [
            {
                "stage_id": record.stage_id,
                "role": record.role,
                "changed_files": list(record.changed_files),
                "patch_path": record.patch_path,
                "can_apply": record.can_apply,
                "note": record.note,
            }
            for record in patch_records
        ],
        "overlaps": overlaps,
        "safe_to_apply": bool(patch_records) and not overlaps,
    }


def render_merge_plan(plan: Dict[str, object]) -> str:
    lines = [
        f"Run ID: {plan['run_id']}",
        f"Repo root: {plan['repo_root']}",
        f"Safe to apply: {'yes' if plan['safe_to_apply'] else 'no'}",
    ]
    patch_records = plan["patch_records"]
    if patch_records:
        lines.append("Worker patches:")
        for record in patch_records:
            files = ", ".join(record["changed_files"]) or "(no changed files)"
            lines.append(f"- {record['stage_id']}:{record['role']} -> {files}")
    else:
        lines.append("Worker patches: none")
    overlaps = plan["overlaps"]
    if overlaps:
        lines.append("Overlaps:")
        for path, owners in overlaps.items():
            lines.append(f"- {path}: {', '.join(owners)}")
    return "\n".join(lines)


def apply_safe_merge(loaded: "LoadedRun") -> Dict[str, object]:
    plan = build_merge_plan(loaded)
    repo_root = Path(loaded.plan_record["repo_root"])
    if _is_git_dirty(repo_root):
        raise ValueError("source repository is dirty; safe merge requires a clean source repository")
    if not plan["safe_to_apply"]:
        raise ValueError("merge plan is not safe to apply")

    applied = []
    for record in plan["patch_records"]:
        patch_path = record["patch_path"]
        if not patch_path:
            continue
        completed = subprocess.run(
            ["git", "-C", str(repo_root), "apply", "--index", "--3way", patch_path],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(completed.stderr.strip() or f"failed to apply patch {patch_path}")
        applied.append(
            {
                "stage_id": record["stage_id"],
                "role": record["role"],
                "patch_path": patch_path,
            }
        )

    result = {
        "run_id": loaded.summary["run_id"],
        "repo_root": str(repo_root),
        "strategy": "apply-safe",
        "applied": applied,
    }
    (loaded.run_dir / "merge_result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def resolve_merge_plan(
    state_root: Path,
    run_id: Optional[str] = None,
    repo_root: Optional[Path] = None,
    latest: bool = False,
) -> Tuple["LoadedRun", Dict[str, object]]:
    from .run_ops import resolve_loaded_run

    loaded = resolve_loaded_run(state_root=state_root, run_id=run_id, repo_root=repo_root, latest=latest)
    return loaded, build_merge_plan(loaded)


def _write_merge_record(worker_dir: Path, record: WorkerMergeRecord) -> None:
    (worker_dir / "merge.json").write_text(
        json.dumps(
            {
                "stage_id": record.stage_id,
                "role": record.role,
                "workspace_root": record.workspace_root,
                "workspace_mode": record.workspace_mode,
                "source_repo_root": record.source_repo_root,
                "changed_files": list(record.changed_files),
                "patch_path": record.patch_path,
                "patch_exists": record.patch_exists,
                "can_apply": record.can_apply,
                "note": record.note,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )


def _is_git_repo(root: Path) -> bool:
    completed = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.returncode == 0 and completed.stdout.strip() == "true"


def _is_git_dirty(root: Path) -> bool:
    completed = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.returncode == 0 and bool(completed.stdout.strip())


def _intent_to_add_all(root: Path) -> None:
    subprocess.run(
        ["git", "-C", str(root), "add", "-N", "--all"],
        capture_output=True,
        text=True,
        check=False,
    )


def _build_patch(root: Path) -> str:
    completed = subprocess.run(
        ["git", "-C", str(root), "diff", "--binary", "HEAD", "--"],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.stdout


def _list_changed_files(root: Path) -> Iterable[str]:
    completed = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    for line in completed.stdout.splitlines():
        if not line.strip():
            continue
        path = line[3:]
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        yield path
