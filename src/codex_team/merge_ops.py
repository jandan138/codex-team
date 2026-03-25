from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import shutil
import subprocess
from typing import TYPE_CHECKING, Dict, Iterable, List, Optional, Tuple

from .diff_ops import DiffHunk, overlap_pairs, stable_patch_id, summarize_patch
from .retention import is_terminal_status, utcnow_iso

if TYPE_CHECKING:
    from .run_ops import LoadedRun
    from .worker import WorkerBackend


@dataclass(frozen=True)
class WorkerMergeRecord:
    stage_id: str
    role: str
    workspace_root: str
    workspace_mode: str
    source_repo_root: str
    base_commit: str
    workspace_head_commit: str
    changed_files: Tuple[str, ...]
    changed_hunks: Dict[str, Tuple[DiffHunk, ...]]
    patch_path: str
    patch_exists: bool
    can_apply: bool
    has_binary_changes: bool
    has_rename_changes: bool
    apply_check_status: str
    apply_check_error: str
    merge_class: str
    patch_id: str
    retention_reason: str
    note: str

    def to_dict(self) -> Dict[str, object]:
        return {
            "stage_id": self.stage_id,
            "role": self.role,
            "workspace_root": self.workspace_root,
            "workspace_mode": self.workspace_mode,
            "source_repo_root": self.source_repo_root,
            "base_commit": self.base_commit,
            "workspace_head_commit": self.workspace_head_commit,
            "changed_files": list(self.changed_files),
            "changed_hunks": {
                path: [hunk.to_dict() for hunk in hunks]
                for path, hunks in self.changed_hunks.items()
            },
            "patch_path": self.patch_path,
            "patch_exists": self.patch_exists,
            "can_apply": self.can_apply,
            "has_binary_changes": self.has_binary_changes,
            "has_rename_changes": self.has_rename_changes,
            "apply_check_status": self.apply_check_status,
            "apply_check_error": self.apply_check_error,
            "merge_class": self.merge_class,
            "patch_id": self.patch_id,
            "retention_reason": self.retention_reason,
            "note": self.note,
        }


def collect_worker_merge_artifacts(
    repo_root: Path,
    workspace_root: Path,
    workspace_mode: str,
    stage_id: str,
    role: str,
    worker_dir: Path,
) -> WorkerMergeRecord:
    if workspace_mode != "worktree":
        record = _empty_merge_record(
            repo_root=repo_root,
            workspace_root=workspace_root,
            workspace_mode=workspace_mode,
            stage_id=stage_id,
            role=role,
            note="merge collection skipped because worker did not run in a worktree",
        )
        _write_merge_record(worker_dir, record)
        return record

    if not _is_git_repo(workspace_root):
        record = _empty_merge_record(
            repo_root=repo_root,
            workspace_root=workspace_root,
            workspace_mode=workspace_mode,
            stage_id=stage_id,
            role=role,
            note="merge collection skipped because workspace is not a git work tree",
        )
        _write_merge_record(worker_dir, record)
        return record

    _intent_to_add_all(workspace_root)
    patch_text = _build_patch(workspace_root)
    metadata = summarize_patch(patch_text)
    changed_files = metadata.changed_files or tuple(_list_changed_files(workspace_root))
    patch_path = worker_dir / "patch.diff"
    hunks_path = worker_dir / "hunks.json"
    patch_exists = bool(patch_text.strip())
    if patch_exists:
        patch_path.write_text(patch_text, encoding="utf-8")
        hunks_path.write_text(
            json.dumps(
                {
                    path: [hunk.to_dict() for hunk in hunks]
                    for path, hunks in metadata.changed_hunks.items()
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
    apply_check_status, apply_check_error = _preflight_patch(repo_root, patch_path if patch_exists else None)
    merge_class = _initial_merge_class(
        patch_exists=patch_exists,
        has_binary_changes=metadata.has_binary_changes,
        has_rename_changes=metadata.has_rename_changes,
        apply_check_status=apply_check_status,
    )
    note = "patch exported from worktree" if patch_exists else "no patchable changes were detected"
    record = WorkerMergeRecord(
        stage_id=stage_id,
        role=role,
        workspace_root=str(workspace_root),
        workspace_mode=workspace_mode,
        source_repo_root=str(repo_root),
        base_commit=_rev_parse(workspace_root, "HEAD"),
        workspace_head_commit=_rev_parse(workspace_root, "HEAD"),
        changed_files=tuple(changed_files),
        changed_hunks=metadata.changed_hunks,
        patch_path=str(patch_path) if patch_exists else "",
        patch_exists=patch_exists,
        can_apply=patch_exists and apply_check_status == "ok" and not metadata.has_binary_changes and not metadata.has_rename_changes,
        has_binary_changes=metadata.has_binary_changes,
        has_rename_changes=metadata.has_rename_changes,
        apply_check_status=apply_check_status,
        apply_check_error=apply_check_error,
        merge_class=merge_class,
        patch_id=stable_patch_id(patch_text),
        retention_reason="merge_pending" if patch_exists else "cleanup_ready",
        note=note,
    )
    _write_merge_record(worker_dir, record)
    (worker_dir / "changed_files.txt").write_text(
        "\n".join(record.changed_files) + ("\n" if record.changed_files else ""),
        encoding="utf-8",
    )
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
                workspace_mode=payload.get("workspace_mode", "source"),
                source_repo_root=payload.get("source_repo_root", ""),
                base_commit=payload.get("base_commit", ""),
                workspace_head_commit=payload.get("workspace_head_commit", ""),
                changed_files=tuple(payload.get("changed_files", ())),
                changed_hunks=_load_hunks(payload.get("changed_hunks", {})),
                patch_path=payload.get("patch_path", ""),
                patch_exists=bool(payload.get("patch_exists", False)),
                can_apply=bool(payload.get("can_apply", False)),
                has_binary_changes=bool(payload.get("has_binary_changes", False)),
                has_rename_changes=bool(payload.get("has_rename_changes", False)),
                apply_check_status=payload.get("apply_check_status", "unknown"),
                apply_check_error=payload.get("apply_check_error", ""),
                merge_class=payload.get("merge_class", "not_applicable"),
                patch_id=payload.get("patch_id", ""),
                retention_reason=payload.get("retention_reason", ""),
                note=payload.get("note", ""),
            )
        )
    return records


def build_merge_plan(loaded: "LoadedRun") -> Dict[str, object]:
    ordered_records = _ordered_patch_records(loaded)
    safe_records = []
    blocked_records = []
    overlaps: Dict[str, List[Dict[str, object]]] = {}
    record_classes = {record.patch_id: record.merge_class for record in ordered_records}
    for record in ordered_records:
        if not record.patch_exists:
            continue
        if record.has_binary_changes or record.has_rename_changes:
            blocked_records.append(record)
            record_classes[record.patch_id] = "unsafe_binary_or_rename"
            continue
        if record.apply_check_status != "ok":
            blocked_records.append(record)
            record_classes[record.patch_id] = "unsafe_preflight"
            continue
        safe_records.append(record)

    for left_index, left in enumerate(safe_records):
        for right in safe_records[left_index + 1 :]:
            for changed_path in sorted(set(left.changed_files) & set(right.changed_files)):
                left_hunks = left.changed_hunks.get(changed_path, ())
                right_hunks = right.changed_hunks.get(changed_path, ())
                if not left_hunks or not right_hunks:
                    record_classes[left.patch_id] = "unsafe_overlap"
                    record_classes[right.patch_id] = "unsafe_overlap"
                    overlaps.setdefault(changed_path, []).append(
                        {
                            "owners": [f"{left.stage_id}:{left.role}", f"{right.stage_id}:{right.role}"],
                            "reason": "file_overlap_without_hunk_detail",
                        }
                    )
                    continue
                conflict_pairs = overlap_pairs(left_hunks, right_hunks)
                if conflict_pairs:
                    record_classes[left.patch_id] = "unsafe_overlap"
                    record_classes[right.patch_id] = "unsafe_overlap"
                    overlaps.setdefault(changed_path, []).append(
                        {
                            "owners": [f"{left.stage_id}:{left.role}", f"{right.stage_id}:{right.role}"],
                            "left_hunks": [pair[0].to_dict() for pair in conflict_pairs],
                            "right_hunks": [pair[1].to_dict() for pair in conflict_pairs],
                            "reason": "overlapping_hunks",
                        }
                    )
                else:
                    record_classes[left.patch_id] = "safe_same_file_disjoint_hunks"
                    record_classes[right.patch_id] = "safe_same_file_disjoint_hunks"

    blocked_worker_ids = {
        owner
        for overlap_items in overlaps.values()
        for overlap in overlap_items
        for owner in overlap.get("owners", [])
    }
    safe_to_apply = bool(ordered_records) and not overlaps and not blocked_records
    recommended_strategy = "apply-safe" if safe_to_apply else "report"
    return {
        "run_id": loaded.summary["run_id"],
        "repo_root": loaded.plan_record["repo_root"],
        "source_head": _rev_parse(Path(loaded.plan_record["repo_root"]), "HEAD"),
        "patch_records": [
            _plan_record_payload(record, merge_class=record_classes.get(record.patch_id, record.merge_class))
            for record in ordered_records
            if record.patch_exists
        ],
        "safe_patch_count": sum(
            1
            for record in ordered_records
            if record.patch_exists
            and record_classes.get(record.patch_id, record.merge_class) in {"safe_non_overlapping", "safe_same_file_disjoint_hunks"}
        ),
        "conflict_count": sum(len(items) for items in overlaps.values()),
        "blocked_workers": sorted(
            blocked_worker_ids
            | {f"{record.stage_id}:{record.role}" for record in blocked_records}
        ),
        "overlaps": overlaps,
        "safe_to_apply": safe_to_apply,
        "recommended_strategy": recommended_strategy,
    }


def render_merge_plan(plan: Dict[str, object]) -> str:
    lines = [
        f"Run ID: {plan['run_id']}",
        f"Repo root: {plan['repo_root']}",
        f"Source HEAD: {plan.get('source_head', '')}",
        f"Safe to apply: {'yes' if plan['safe_to_apply'] else 'no'}",
        f"Recommended strategy: {plan.get('recommended_strategy', 'report')}",
    ]
    patch_records = plan["patch_records"]
    if patch_records:
        lines.append("Worker patches:")
        for record in patch_records:
            files = ", ".join(record["changed_files"]) or "(no changed files)"
            lines.append(
                f"- {record['stage_id']}:{record['role']} [{record['merge_class']}] -> {files}"
            )
    else:
        lines.append("Worker patches: none")
    overlaps = plan["overlaps"]
    if overlaps:
        lines.append("Overlaps:")
        for path, items in overlaps.items():
            for item in items:
                lines.append(f"- {path}: {', '.join(item['owners'])} ({item['reason']})")
    blocked_workers = plan.get("blocked_workers", [])
    if blocked_workers:
        lines.append("Blocked workers:")
        for worker_id in blocked_workers:
            lines.append(f"- {worker_id}")
    return "\n".join(lines)


def write_merge_report(loaded: "LoadedRun") -> Dict[str, object]:
    plan = build_merge_plan(loaded)
    run_dir = loaded.run_dir
    payload = {
        "run_id": plan["run_id"],
        "repo_root": plan["repo_root"],
        "source_head": plan.get("source_head", ""),
        "generated_at": utcnow_iso(),
        "safe_to_apply": plan["safe_to_apply"],
        "recommended_strategy": plan["recommended_strategy"],
        "safe_patches": [
            record
            for record in plan["patch_records"]
            if record["merge_class"] in {"safe_non_overlapping", "safe_same_file_disjoint_hunks"}
        ],
        "blocked_patches": [
            record
            for record in plan["patch_records"]
            if record["merge_class"] not in {"safe_non_overlapping", "safe_same_file_disjoint_hunks"}
        ],
        "overlaps": plan["overlaps"],
        "unresolved_worktrees": [
            record["workspace_root"]
            for record in plan["patch_records"]
            if record["merge_class"] not in {"safe_non_overlapping", "safe_same_file_disjoint_hunks"}
        ],
    }
    (run_dir / "merge_report.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (run_dir / "merge_report.md").write_text(_render_merge_report_markdown(payload), encoding="utf-8")
    return payload


def apply_safe_merge(loaded: "LoadedRun") -> Dict[str, object]:
    plan = build_merge_plan(loaded)
    repo_root = Path(loaded.plan_record["repo_root"])
    _ensure_terminal_run(loaded.summary)
    if _is_git_dirty(repo_root):
        raise ValueError("source repository is dirty; safe merge requires a clean source repository")
    if not plan["safe_to_apply"]:
        raise ValueError("merge plan is not safe to apply")

    applied = []
    for record in plan["patch_records"]:
        patch_path = record["patch_path"]
        if not patch_path:
            continue
        _check_patch_can_apply(repo_root, patch_path)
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
    report = write_merge_report(loaded)
    result = {
        "run_id": loaded.summary["run_id"],
        "repo_root": str(repo_root),
        "strategy": "apply-safe",
        "applied": applied,
        "report_path": str(loaded.run_dir / "merge_report.json"),
    }
    (loaded.run_dir / "merge_result.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    from .cleanup import release_completed_worktrees

    release_completed_worktrees(loaded.run_dir)
    return {**result, "report": report}


def lead_resolve_merge(
    loaded: "LoadedRun",
    backend: "WorkerBackend",
    stall_timeout_seconds: float = 300.0,
    heartbeat_interval_seconds: float = 5.0,
) -> Dict[str, object]:
    from .contracts import Plan, Stage, WorkerSpec
    from .profiles import resolve_profile
    from .worker import WorkerRequest

    report = write_merge_report(loaded)
    repo_root = Path(loaded.plan_record["repo_root"])
    _ensure_terminal_run(loaded.summary)
    if _is_git_dirty(repo_root):
        raise ValueError("source repository is dirty; lead resolve requires a clean source repository")
    resolver_root = loaded.run_dir / "merge_resolver"
    if resolver_root.exists():
        shutil.rmtree(resolver_root, ignore_errors=True)
    completed = subprocess.run(
        ["git", "-C", str(repo_root), "worktree", "add", "--detach", str(resolver_root), "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.strip() or "failed to create merge resolver worktree")
    for record in report["safe_patches"]:
        completed = subprocess.run(
            ["git", "-C", str(resolver_root), "apply", "--3way", record["patch_path"]],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(completed.stderr.strip() or f"failed to pre-apply safe patch {record['patch_path']}")
    resolution_dir = loaded.run_dir / "merge_resolution"
    resolution_dir.mkdir(parents=True, exist_ok=True)
    profile = resolve_profile(repo_root)
    worker = WorkerSpec(
        role="lead-planner",
        goal="Resolve the merge conflicts described in merge_report.md and summarize the resolution.",
        validation_commands=("git status --short",),
    )
    stage = Stage(
        stage_id="merge-resolve",
        execution="serial",
        workers=(worker,),
        objective="Resolve merge conflicts in the resolver worktree.",
    )
    plan = Plan(
        mode="team",
        reason="merge conflict resolution",
        workflow="merge-resolution",
        repo_slug=loaded.plan.repo_slug,
        stages=(stage,),
        wait_strategy="patient barrier wait",
        replanning_rule="lead only",
    )
    request = WorkerRequest(
        run_id=loaded.summary["run_id"],
        repo_root=repo_root,
        workspace_root=resolver_root,
        workspace_mode="worktree",
        workspace_note="merge resolver worktree",
        profile_path=profile.profile_path,
        default_profile_path=profile.default_profile_path,
        task=f"Resolve merge conflicts for run {loaded.summary['run_id']} using {loaded.run_dir / 'merge_report.md'}",
        workflow="merge-resolution",
        plan=plan,
        stage=stage,
        worker=worker,
        worker_output_dir=resolution_dir,
    )
    result = backend.run(
        request,
        stall_timeout_seconds=stall_timeout_seconds,
        heartbeat_interval_seconds=heartbeat_interval_seconds,
        heartbeat_callback=None,
    )
    payload = {
        "run_id": loaded.summary["run_id"],
        "resolver_worktree": str(resolver_root),
        "report_path": str(loaded.run_dir / "merge_report.json"),
        "applied_safe_patches": [f"{record['stage_id']}:{record['role']}" for record in report["safe_patches"]],
        "blocked_workers": [f"{record['stage_id']}:{record['role']}" for record in report["blocked_patches"]],
        "worker_result": result.to_dict(),
    }
    (loaded.run_dir / "merge_resolution.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return payload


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
        json.dumps(record.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _empty_merge_record(
    repo_root: Path,
    workspace_root: Path,
    workspace_mode: str,
    stage_id: str,
    role: str,
    note: str,
) -> WorkerMergeRecord:
    return WorkerMergeRecord(
        stage_id=stage_id,
        role=role,
        workspace_root=str(workspace_root),
        workspace_mode=workspace_mode,
        source_repo_root=str(repo_root),
        base_commit="",
        workspace_head_commit="",
        changed_files=(),
        changed_hunks={},
        patch_path="",
        patch_exists=False,
        can_apply=False,
        has_binary_changes=False,
        has_rename_changes=False,
        apply_check_status="not_applicable",
        apply_check_error="",
        merge_class="not_applicable",
        patch_id="",
        retention_reason="cleanup_ready",
        note=note,
    )


def _load_hunks(payload: Dict[str, object]) -> Dict[str, Tuple[DiffHunk, ...]]:
    changed_hunks: Dict[str, Tuple[DiffHunk, ...]] = {}
    for path, raw_hunks in payload.items():
        changed_hunks[path] = tuple(
            DiffHunk(
                path=str(raw_hunk.get("path", path)),
                old_start=int(raw_hunk.get("old_start", 0)),
                old_count=int(raw_hunk.get("old_count", 0)),
                new_start=int(raw_hunk.get("new_start", 0)),
                new_count=int(raw_hunk.get("new_count", 0)),
                header=str(raw_hunk.get("header", "")),
            )
            for raw_hunk in raw_hunks
        )
    return changed_hunks


def _ordered_patch_records(loaded: "LoadedRun") -> List[WorkerMergeRecord]:
    order = {
        (stage.stage_id, worker.role): (stage_index, worker_index)
        for stage_index, stage in enumerate(loaded.plan.stages)
        for worker_index, worker in enumerate(stage.workers)
    }
    records = load_worker_merge_records(loaded)
    return sorted(records, key=lambda item: order.get((item.stage_id, item.role), (999999, 999999)))


def _plan_record_payload(record: WorkerMergeRecord, merge_class: str) -> Dict[str, object]:
    return {
        "stage_id": record.stage_id,
        "role": record.role,
        "workspace_root": record.workspace_root,
        "changed_files": list(record.changed_files),
        "changed_hunks": {
            path: [hunk.to_dict() for hunk in hunks]
            for path, hunks in record.changed_hunks.items()
        },
        "patch_path": record.patch_path,
        "can_apply": record.can_apply,
        "note": record.note,
        "merge_class": merge_class,
    }


def _initial_merge_class(
    patch_exists: bool,
    has_binary_changes: bool,
    has_rename_changes: bool,
    apply_check_status: str,
) -> str:
    if not patch_exists:
        return "not_applicable"
    if has_binary_changes or has_rename_changes:
        return "unsafe_binary_or_rename"
    if apply_check_status != "ok":
        return "unsafe_preflight"
    return "safe_non_overlapping"


def _render_merge_report_markdown(payload: Dict[str, object]) -> str:
    lines = [
        "# Merge Report",
        "",
        f"- Run ID: {payload['run_id']}",
        f"- Repo root: {payload['repo_root']}",
        f"- Source HEAD: {payload.get('source_head', '')}",
        f"- Safe to apply: {'yes' if payload.get('safe_to_apply') else 'no'}",
        f"- Recommended strategy: {payload.get('recommended_strategy', 'report')}",
        "",
        "## Safe patches",
    ]
    safe_patches = payload.get("safe_patches", [])
    if safe_patches:
        for record in safe_patches:
            files = ", ".join(record.get("changed_files", [])) or "(no changed files)"
            lines.append(f"- {record['stage_id']}:{record['role']} -> {files}")
    else:
        lines.append("- none")
    lines.append("")
    lines.append("## Blocked patches")
    blocked = payload.get("blocked_patches", [])
    if blocked:
        for record in blocked:
            files = ", ".join(record.get("changed_files", [])) or "(no changed files)"
            lines.append(f"- {record['stage_id']}:{record['role']} [{record['merge_class']}] -> {files}")
    else:
        lines.append("- none")
    lines.append("")
    lines.append("## Overlaps")
    overlaps = payload.get("overlaps", {})
    if overlaps:
        for path, items in overlaps.items():
            for item in items:
                lines.append(f"- {path}: {', '.join(item.get('owners', []))} ({item.get('reason', '')})")
    else:
        lines.append("- none")
    lines.append("")
    lines.append("## Next step")
    if payload.get("safe_to_apply"):
        lines.append("- `codex-team merge <run_id> --strategy apply-safe`")
    else:
        lines.append("- inspect `merge_report.json` or use `--strategy lead-resolve`")
    lines.append("")
    return "\n".join(lines)


def _ensure_terminal_run(summary: Dict[str, object]) -> None:
    if not is_terminal_status(str(summary.get("status", ""))):
        raise ValueError("merge operations require a terminal run state")


def _check_patch_can_apply(repo_root: Path, patch_path: str) -> None:
    completed = subprocess.run(
        ["git", "-C", str(repo_root), "apply", "--check", "--3way", patch_path],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.strip() or f"failed preflight for patch {patch_path}")


def _preflight_patch(repo_root: Path, patch_path: Optional[Path]) -> Tuple[str, str]:
    if patch_path is None or not patch_path.exists():
        return "not_applicable", ""
    if _is_git_dirty(repo_root):
        return "blocked_source_dirty", "source repository is dirty"
    completed = subprocess.run(
        ["git", "-C", str(repo_root), "apply", "--check", "--3way", str(patch_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode == 0:
        return "ok", ""
    return "error", completed.stderr.strip()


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


def _rev_parse(root: Path, ref: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(root), "rev-parse", ref],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        return ""
    return completed.stdout.strip()
