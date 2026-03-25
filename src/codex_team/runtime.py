from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from .cleanup import finalize_run_artifacts, register_workspace_owner, release_worktree
from .contracts import Plan, Stage, WorkerSpec, plan_to_dict
from .heartbeat_ops import append_heartbeat, derive_health, update_heartbeat_state
from .profiles import ProfileResolution
from .merge_ops import collect_worker_merge_artifacts
from .recovery import should_retry_worker
from .state_store import (
    append_event,
    create_run_paths,
    default_state_root,
    read_json,
    write_json,
    write_worker_record,
)
from .worker import WorkerBackend, WorkerRequest, WorkerResult
from .workspace import select_workspace


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class StageResult:
    stage_id: str
    execution: str
    status: str
    worker_results: tuple[WorkerResult, ...]

    def to_dict(self) -> Dict[str, object]:
        payload = asdict(self)
        payload["worker_results"] = [result.to_dict() for result in self.worker_results]
        return payload


@dataclass(frozen=True)
class RunResult:
    run_id: str
    status: str
    repo_slug: str
    workflow: str
    mode: str
    backend: str
    run_dir: str
    parent_run_id: str
    plan_version: int
    start_stage_index: int
    trigger: str
    trigger_reason: str
    isolation_mode: str
    stall_timeout_seconds: float
    heartbeat_interval_seconds: float
    max_worker_retries: int
    detached: bool
    supervisor_pid: int
    stage_results: tuple[StageResult, ...]
    replan_required: bool
    created_at: str = ""
    started_at: str = ""
    ended_at: str = ""
    finalized_at: str = ""
    cleanup_status: str = ""
    retention_class: str = ""
    retention_until: str = ""
    gc_eligible: bool = False
    job_id: str = ""

    def to_dict(self) -> Dict[str, object]:
        payload = asdict(self)
        payload["stage_results"] = [result.to_dict() for result in self.stage_results]
        return payload


class SupervisorRuntime:
    def __init__(
        self,
        backend: WorkerBackend,
        state_root: Optional[Path] = None,
        isolation_mode: str = "auto",
        stall_timeout_seconds: float = 300.0,
        heartbeat_interval_seconds: float = 5.0,
        max_worker_retries: int = 1,
    ):
        self._backend = backend
        self._state_root = state_root or default_state_root()
        self._isolation_mode = isolation_mode
        self._stall_timeout_seconds = stall_timeout_seconds
        self._heartbeat_interval_seconds = heartbeat_interval_seconds
        self._max_worker_retries = max_worker_retries

    def execute(
        self,
        task: str,
        plan: Plan,
        profile: ProfileResolution,
        start_stage_index: int = 0,
        parent_run_id: str = "",
        plan_version: int = 1,
        trigger: str = "new",
        trigger_reason: str = "",
        run_id_override: str = "",
        detached: bool = False,
        supervisor_pid: int = 0,
    ) -> RunResult:
        existing_summary = {}
        run_paths = create_run_paths(
            self._state_root,
            plan.repo_slug,
            plan.workflow,
            run_id=run_id_override or None,
            reuse_existing=bool(run_id_override),
        )
        if run_id_override and run_paths.summary_path.exists():
            existing_summary = read_json(run_paths.summary_path)
        created_at = str(existing_summary.get("created_at", "")) or _utcnow()
        started_at = _utcnow()
        base_summary = {
            "run_id": run_paths.run_id,
            "repo_slug": plan.repo_slug,
            "workflow": plan.workflow,
            "mode": plan.mode,
            "backend": self._backend.name,
            "run_dir": str(run_paths.root),
            "parent_run_id": parent_run_id,
            "plan_version": plan_version,
            "start_stage_index": start_stage_index,
            "trigger": trigger,
            "trigger_reason": trigger_reason,
            "isolation_mode": self._isolation_mode,
            "stall_timeout_seconds": self._stall_timeout_seconds,
            "heartbeat_interval_seconds": self._heartbeat_interval_seconds,
            "max_worker_retries": self._max_worker_retries,
            "detached": detached,
            "supervisor_pid": supervisor_pid,
            "created_at": created_at,
            "started_at": started_at,
            "ended_at": "",
            "finalized_at": "",
            "cleanup_status": "pending",
            "retention_class": str(existing_summary.get("retention_class", "")),
            "retention_until": str(existing_summary.get("retention_until", "")),
            "gc_eligible": bool(existing_summary.get("gc_eligible", False)),
            "job_id": str(existing_summary.get("job_id", "")),
            "supervisor_started_at": started_at if detached and supervisor_pid else str(existing_summary.get("supervisor_started_at", "")),
            "supervisor_exited_at": "",
        }
        write_json(
            run_paths.plan_path,
            {
                "task": task,
                "repo_root": str(profile.repo_root),
                "profile_name": profile.profile_name,
                "profile_path": str(profile.profile_path),
                "backend": self._backend.name,
                "parent_run_id": parent_run_id,
                "plan_version": plan_version,
                "start_stage_index": start_stage_index,
                "trigger": trigger,
                "trigger_reason": trigger_reason,
                "isolation_mode": self._isolation_mode,
                "stall_timeout_seconds": self._stall_timeout_seconds,
                "heartbeat_interval_seconds": self._heartbeat_interval_seconds,
                "plan": plan_to_dict(plan),
            },
        )
        write_json(
            run_paths.summary_path,
            {
                **base_summary,
                "status": "running",
                "stage_results": [],
                "replan_required": False,
                "active_stage_id": "",
                "active_stage_execution": "",
            },
        )
        append_event(
            run_paths.events_path,
            "run_started",
            {
                "run_id": run_paths.run_id,
                "workflow": plan.workflow,
                "mode": plan.mode,
                "backend": self._backend.name,
                "parent_run_id": parent_run_id,
                "plan_version": plan_version,
                "start_stage_index": start_stage_index,
                "trigger": trigger,
                "trigger_reason": trigger_reason,
                "isolation_mode": self._isolation_mode,
                "stall_timeout_seconds": self._stall_timeout_seconds,
                "heartbeat_interval_seconds": self._heartbeat_interval_seconds,
            },
        )

        stage_results: List[StageResult] = []
        run_status = "completed"
        replan_required = False

        for stage_index, stage in enumerate(plan.stages):
            if stage_index < start_stage_index:
                continue
            pre_stage_status = "waiting_barrier" if stage.execution == "parallel" else "running"
            write_json(
                run_paths.summary_path,
                {
                    **base_summary,
                    "status": pre_stage_status,
                    "stage_results": [item.to_dict() for item in stage_results],
                    "replan_required": False,
                    "active_stage_id": stage.stage_id,
                    "active_stage_execution": stage.execution,
                },
            )
            stage_result = self._execute_stage(run_paths, task, plan, profile, stage)
            stage_results.append(stage_result)
            interim_status = stage_result.status if stage_result.status != "completed" else "running"
            write_json(
                run_paths.summary_path,
                {
                    **base_summary,
                    "status": interim_status,
                    "stage_results": [item.to_dict() for item in stage_results],
                    "replan_required": stage_result.status != "completed",
                    "active_stage_id": "" if stage_result.status != "completed" else stage.stage_id,
                    "active_stage_execution": "" if stage_result.status != "completed" else stage.execution,
                },
            )
            if stage_result.status != "completed":
                run_status = stage_result.status
                replan_required = True
                append_event(
                    run_paths.events_path,
                    "replan_required",
                    {
                        "stage_id": stage.stage_id,
                        "reason": "worker failure or stall",
                    },
                )
                break

        ended_at = _utcnow()
        result = RunResult(
            run_id=run_paths.run_id,
            status=run_status,
            repo_slug=plan.repo_slug,
            workflow=plan.workflow,
            mode=plan.mode,
            backend=self._backend.name,
            run_dir=str(run_paths.root),
            parent_run_id=parent_run_id,
            plan_version=plan_version,
            start_stage_index=start_stage_index,
            trigger=trigger,
            trigger_reason=trigger_reason,
            isolation_mode=self._isolation_mode,
            stall_timeout_seconds=self._stall_timeout_seconds,
            heartbeat_interval_seconds=self._heartbeat_interval_seconds,
            max_worker_retries=self._max_worker_retries,
            detached=detached,
            supervisor_pid=supervisor_pid,
            stage_results=tuple(stage_results),
            replan_required=replan_required,
            created_at=created_at,
            started_at=started_at,
            ended_at=ended_at,
        )
        append_event(
            run_paths.events_path,
            "run_finished",
            {
                "status": run_status,
                "replan_required": replan_required,
            },
        )
        write_json(
            run_paths.summary_path,
            {
                **result.to_dict(),
                "active_stage_id": "",
                "active_stage_execution": "",
            },
        )
        finalize_run_artifacts(run_paths.root)
        finalized_summary = read_json(run_paths.summary_path)
        return RunResult(
            run_id=result.run_id,
            status=result.status,
            repo_slug=result.repo_slug,
            workflow=result.workflow,
            mode=result.mode,
            backend=result.backend,
            run_dir=result.run_dir,
            parent_run_id=result.parent_run_id,
            plan_version=result.plan_version,
            start_stage_index=result.start_stage_index,
            trigger=result.trigger,
            trigger_reason=result.trigger_reason,
            isolation_mode=result.isolation_mode,
            stall_timeout_seconds=result.stall_timeout_seconds,
            heartbeat_interval_seconds=result.heartbeat_interval_seconds,
            max_worker_retries=result.max_worker_retries,
            detached=result.detached,
            supervisor_pid=result.supervisor_pid,
            stage_results=result.stage_results,
            replan_required=result.replan_required,
            created_at=result.created_at,
            started_at=result.started_at,
            ended_at=result.ended_at,
            finalized_at=str(finalized_summary.get("finalized_at", "")),
            cleanup_status=str(finalized_summary.get("cleanup_status", "")),
            retention_class=str(finalized_summary.get("retention_class", "")),
            retention_until=str(finalized_summary.get("retention_until", "")),
            gc_eligible=bool(finalized_summary.get("gc_eligible", False)),
            job_id=str(finalized_summary.get("job_id", "")),
        )

    def _execute_stage(
        self,
        run_paths,
        task: str,
        plan: Plan,
        profile: ProfileResolution,
        stage: Stage,
    ) -> StageResult:
        append_event(
            run_paths.events_path,
            "stage_started",
            {
                "stage_id": stage.stage_id,
                "execution": stage.execution,
                "workers": [worker.role for worker in stage.workers],
            },
        )
        if stage.execution == "parallel":
            append_event(
                run_paths.events_path,
                "stage_waiting_barrier",
                {
                    "stage_id": stage.stage_id,
                    "barrier": stage.barrier,
                },
            )
            worker_results = self._execute_parallel_workers(run_paths, task, plan, profile, stage)
        else:
            worker_results = self._execute_serial_workers(run_paths, task, plan, profile, stage)

        stage_status = "completed"
        if any(result.status == "stalled" for result in worker_results):
            stage_status = "stalled"
        elif any(result.status != "completed" for result in worker_results):
            stage_status = "failed"
        append_event(
            run_paths.events_path,
            "stage_finished",
            {
                "stage_id": stage.stage_id,
                "status": stage_status,
            },
        )
        return StageResult(
            stage_id=stage.stage_id,
            execution=stage.execution,
            status=stage_status,
            worker_results=tuple(worker_results),
        )

    def _execute_serial_workers(
        self,
        run_paths,
        task: str,
        plan: Plan,
        profile: ProfileResolution,
        stage: Stage,
    ) -> List[WorkerResult]:
        worker_results: List[WorkerResult] = []
        for worker in stage.workers:
            result = self._run_worker(run_paths, task, plan, profile, stage, worker)
            worker_results.append(result)
            if result.status != "completed":
                break
        return worker_results

    def _execute_parallel_workers(
        self,
        run_paths,
        task: str,
        plan: Plan,
        profile: ProfileResolution,
        stage: Stage,
    ) -> List[WorkerResult]:
        if not stage.workers:
            return []
        results_by_role: Dict[str, WorkerResult] = {}
        with ThreadPoolExecutor(max_workers=len(stage.workers)) as executor:
            future_map = {
                executor.submit(self._run_worker, run_paths, task, plan, profile, stage, worker): worker
                for worker in stage.workers
            }
            for future in as_completed(future_map):
                result = future.result()
                results_by_role[result.role] = result
        return [results_by_role[worker.role] for worker in stage.workers]

    def _run_worker(
        self,
        run_paths,
        task: str,
        plan: Plan,
        profile: ProfileResolution,
        stage: Stage,
        worker: WorkerSpec,
    ) -> WorkerResult:
        worker_dir = run_paths.workers_dir / f"{stage.stage_id}__{worker.role}"
        worker_dir.mkdir(parents=True, exist_ok=True)
        heartbeat_path = worker_dir / "heartbeat.json"
        heartbeat_history_path = worker_dir / "heartbeat.jsonl"
        attempts = []
        retry_count = 0
        final_result: Optional[WorkerResult] = None

        while True:
            workspace = select_workspace(
                repo_root=profile.repo_root,
                worktrees_root=run_paths.worktrees_dir,
                stage_id=stage.stage_id,
                role=worker.role,
                isolation_mode=self._isolation_mode,
                plan_mode=plan.mode,
                attempt_index=retry_count,
            )
            register_workspace_owner(
                run_paths.root,
                worker_dir,
                workspace.root,
                workspace.mode,
                stage.stage_id,
                worker.role,
                attempt_index=retry_count,
            )
            append_event(
                run_paths.events_path,
                "worker_workspace_selected",
                {
                    "stage_id": stage.stage_id,
                    "role": worker.role,
                    "workspace_root": str(workspace.root),
                    "workspace_mode": workspace.mode,
                    "workspace_note": workspace.note,
                    "attempt_index": retry_count,
                },
            )
            append_event(
                run_paths.events_path,
                "worker_started",
                {
                    "stage_id": stage.stage_id,
                    "role": worker.role,
                    "attempt_index": retry_count,
                },
            )
            request = WorkerRequest(
                run_id=run_paths.run_id,
                repo_root=profile.repo_root,
                workspace_root=workspace.root,
                workspace_mode=workspace.mode,
                workspace_note=workspace.note,
                profile_path=profile.profile_path,
                default_profile_path=profile.default_profile_path,
                task=task,
                workflow=plan.workflow,
                plan=plan,
                stage=stage,
                worker=worker,
                worker_output_dir=worker_dir,
            )
            heartbeat_state: Dict[str, object] = {}

            def heartbeat_callback(payload: Dict[str, object]) -> None:
                ts = _utcnow()
                heartbeat_record = update_heartbeat_state(heartbeat_state, payload, ts)
                heartbeat_record.update(
                    {
                        "stage_id": stage.stage_id,
                        "role": worker.role,
                        "workspace_root": str(workspace.root),
                        "workspace_mode": workspace.mode,
                        "attempt_index": retry_count,
                    }
                )
                heartbeat_state.update(heartbeat_record)
                write_json(heartbeat_path, heartbeat_record)
                append_heartbeat(heartbeat_history_path, heartbeat_record)
                append_event(
                    run_paths.events_path,
                    "worker_heartbeat",
                    heartbeat_record,
                )

            try:
                result = self._backend.run(
                    request,
                    stall_timeout_seconds=self._stall_timeout_seconds,
                    heartbeat_interval_seconds=self._heartbeat_interval_seconds,
                    heartbeat_callback=heartbeat_callback,
                )
            except Exception as exc:  # pragma: no cover - defensive conversion
                failed_note = worker_dir / "last_message.txt"
                failed_summary = f"Worker `{worker.role}` crashed: {exc}"
                failed_note.write_text(failed_summary + "\n", encoding="utf-8")
                result = WorkerResult(
                    stage_id=stage.stage_id,
                    role=worker.role,
                    status="failed",
                    summary=failed_summary,
                    started_at=_utcnow(),
                    ended_at=_utcnow(),
                    output_message_path=str(failed_note),
                    workspace_root=str(workspace.root),
                    workspace_mode=workspace.mode,
                    workspace_note=workspace.note,
                    error=str(exc),
                )
            health = derive_health(
                heartbeat_state,
                now_iso=result.ended_at,
                final_status=result.status,
                retry_count=retry_count,
            )
            result = result.evolve(
                attempt_count=retry_count + 1,
                heartbeat_path=str(heartbeat_path),
                heartbeat_history_path=str(heartbeat_history_path),
                **health,
            )
            merge_record = collect_worker_merge_artifacts(
                repo_root=profile.repo_root,
                workspace_root=workspace.root,
                workspace_mode=workspace.mode,
                stage_id=stage.stage_id,
                role=worker.role,
                worker_dir=worker_dir,
            )
            attempts.append(
                {
                    "attempt_index": retry_count,
                    "workspace_root": str(workspace.root),
                    "workspace_mode": workspace.mode,
                    "status": result.status,
                    "merge_class": merge_record.merge_class,
                }
            )
            append_event(
                run_paths.events_path,
                "worker_merge_artifacts_collected",
                {
                    "stage_id": stage.stage_id,
                    "role": worker.role,
                    "patch_exists": merge_record.patch_exists,
                    "changed_files": list(merge_record.changed_files),
                    "workspace_mode": merge_record.workspace_mode,
                    "attempt_index": retry_count,
                    "merge_class": merge_record.merge_class,
                },
            )
            if should_retry_worker(result.status, workspace.mode, retry_count, self._max_worker_retries):
                append_event(
                    run_paths.events_path,
                    "worker_retry_scheduled",
                    {
                        "stage_id": stage.stage_id,
                        "role": worker.role,
                        "attempt_index": retry_count,
                        "next_attempt_index": retry_count + 1,
                    },
                )
                if workspace.mode == "worktree":
                    release_worktree(run_paths.root, workspace.root, "retry scheduled")
                retry_count += 1
                continue
            final_result = result
            if workspace.mode == "worktree" and not merge_record.patch_exists:
                release_worktree(run_paths.root, workspace.root, "no patchable changes")
            append_event(
                run_paths.events_path,
                "worker_finished",
                {
                    "stage_id": stage.stage_id,
                    "role": worker.role,
                    "status": result.status,
                    "attempt_count": retry_count + 1,
                },
            )
            break

        write_json(worker_dir / "attempts.json", {"attempts": attempts})
        write_worker_record(worker_dir / "result.json", final_result.to_dict())
        return final_result
