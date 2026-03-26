from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, Optional

from .classifier import classify_task
from .contracts import Plan, plan_from_dict
from .process_ops import is_pid_alive
from .planner import build_plan, render_preview
from .profiles import ProfileResolution, resolve_profile
from .runtime import RunResult, SupervisorRuntime
from .state_store import (
    find_latest_run_dir,
    find_run_dir,
    load_run_plan_record,
    load_run_summary,
    read_events,
)
from .worker import WorkerBackend


@dataclass(frozen=True)
class LoadedRun:
    run_dir: Path
    plan_record: Dict[str, object]
    summary: Dict[str, object]

    @property
    def plan(self) -> Plan:
        return plan_from_dict(self.plan_record["plan"])

    @property
    def repo_root(self) -> Path:
        return Path(self.plan_record["repo_root"])

    @property
    def profile(self) -> ProfileResolution:
        return resolve_profile(self.repo_root)


def load_run(state_root: Path, run_id: str) -> LoadedRun:
    run_dir = find_run_dir(state_root, run_id)
    if run_dir is None:
        raise FileNotFoundError(f"Run `{run_id}` not found under {state_root}")
    return LoadedRun(
        run_dir=run_dir,
        plan_record=load_run_plan_record(run_dir),
        summary=load_run_summary(run_dir),
    )


def load_latest_run(state_root: Path, repo_root: Path) -> LoadedRun:
    profile = resolve_profile(repo_root)
    run_dir = find_latest_run_dir(state_root, profile.repo_slug)
    if run_dir is None:
        raise FileNotFoundError(f"No runs found for repo slug `{profile.repo_slug}` under {state_root}")
    return LoadedRun(
        run_dir=run_dir,
        plan_record=load_run_plan_record(run_dir),
        summary=load_run_summary(run_dir),
    )


def render_status(loaded: LoadedRun) -> str:
    lines = [
        f"Run ID: {loaded.summary['run_id']}",
        f"Status: {loaded.summary['status']}",
        f"Workflow: {loaded.summary['workflow']}",
        f"Mode: {loaded.summary['mode']}",
        f"Backend: {loaded.summary['backend']}",
        f"Run dir: {loaded.run_dir}",
    ]
    lines.append(
        "One-shot candidate: {state} ({reason})".format(
            state="yes" if loaded.summary.get("one_shot_candidate") else "no",
            reason=loaded.summary.get("one_shot_reason", "") or "n/a",
        )
    )
    parent_run_id = loaded.summary.get("parent_run_id", "")
    if parent_run_id:
        lines.append(f"Parent run: {parent_run_id}")
    lines.append(f"Plan version: {loaded.summary.get('plan_version', 1)}")
    lines.append(f"Start stage index: {loaded.summary.get('start_stage_index', 0)}")
    lines.append(f"Isolation: {loaded.summary.get('isolation_mode', 'unknown')}")
    lines.append(f"Stall timeout: {loaded.summary.get('stall_timeout_seconds', 'unknown')}")
    lines.append(f"Heartbeat interval: {loaded.summary.get('heartbeat_interval_seconds', 'unknown')}")
    lines.append(f"Max worker retries: {loaded.summary.get('max_worker_retries', 'unknown')}")
    lines.append(f"Detached: {'yes' if loaded.summary.get('detached') else 'no'}")
    supervisor_pid = loaded.summary.get("supervisor_pid", 0)
    if supervisor_pid:
        lines.append(f"Supervisor PID: {supervisor_pid}")
        if loaded.summary.get("status") not in {"completed", "failed", "stalled", "cancelled", "abandoned"}:
            lines.append(f"Supervisor alive: {'yes' if is_pid_alive(int(supervisor_pid)) else 'no'}")
    lines.append(f"Replan required: {'yes' if loaded.summary.get('replan_required') else 'no'}")
    lines.append(f"Validation required: {'yes' if loaded.summary.get('validation_required') else 'no'}")
    lines.append(f"Validation status: {loaded.summary.get('validation_status', 'not_required')}")
    if loaded.summary.get("validation_last_stage"):
        lines.append(f"Validation stage: {loaded.summary.get('validation_last_stage')}")
    if loaded.summary.get("created_at"):
        lines.append(f"Created at: {loaded.summary.get('created_at')}")
    if loaded.summary.get("started_at"):
        lines.append(f"Started at: {loaded.summary.get('started_at')}")
    if loaded.summary.get("ended_at"):
        lines.append(f"Ended at: {loaded.summary.get('ended_at')}")
    if loaded.summary.get("finalized_at"):
        lines.append(f"Finalized at: {loaded.summary.get('finalized_at')}")
    if loaded.summary.get("retention_class"):
        lines.append(f"Retention class: {loaded.summary.get('retention_class')}")
    if loaded.summary.get("retention_until"):
        lines.append(f"Retention until: {loaded.summary.get('retention_until')}")
    if loaded.summary.get("job_id"):
        lines.append(f"Job ID: {loaded.summary.get('job_id')}")
    active_stage_id = loaded.summary.get("active_stage_id", "")
    if active_stage_id:
        lines.append(f"Active stage: {active_stage_id} [{loaded.summary.get('active_stage_execution', '')}]")
    if loaded.plan.execution_spec.repo_areas:
        lines.append(f"Repo areas: {', '.join(loaded.plan.execution_spec.repo_areas)}")
    if loaded.plan.work_packages:
        lines.append("Packages:")
        for package in loaded.plan.work_packages:
            lines.append(
                "- {package_id}: {owner} read={read_set} write={write_set} depends_on={depends_on}".format(
                    package_id=package.package_id,
                    owner=package.owner_role,
                    read_set=list(package.read_set),
                    write_set=list(package.write_set),
                    depends_on=list(package.depends_on),
                )
            )
    stage_results = loaded.summary.get("stage_results", [])
    if stage_results:
        lines.append("Stages:")
        for stage in stage_results:
            roles = ",".join(
                "{role}[{status}{retry}]".format(
                    role=result["role"],
                    status=result.get("health_state") or result.get("status"),
                    retry=f",retry={result.get('retry_count', 0)}" if result.get("retry_count", 0) else "",
                )
                for result in stage.get("worker_results", [])
            )
            lines.append(f"- {stage['stage_id']}: {stage['status']} ({roles})")
    return "\n".join(lines)


def resolve_loaded_run(
    state_root: Path,
    run_id: Optional[str] = None,
    repo_root: Optional[Path] = None,
    latest: bool = False,
) -> LoadedRun:
    if latest:
        if repo_root is None:
            raise ValueError("repo_root is required when latest=True")
        return load_latest_run(state_root, repo_root)
    if not run_id:
        raise ValueError("run_id is required when latest=False")
    return load_run(state_root, run_id)


def compute_resume_stage_index(loaded: LoadedRun) -> Optional[int]:
    stage_status = {item["stage_id"]: item["status"] for item in loaded.summary.get("stage_results", [])}
    for index, stage in enumerate(loaded.plan.stages):
        status = stage_status.get(stage.stage_id)
        if status != "completed":
            return index
    return None


def resume_run(
    state_root: Path,
    backend: WorkerBackend,
    run_id: str,
    isolation_mode: str = "auto",
    stall_timeout_seconds: float = 300.0,
    heartbeat_interval_seconds: float = 5.0,
    max_worker_retries: int = 1,
) -> Optional[RunResult]:
    loaded = load_run(state_root, run_id)
    if loaded.summary["status"] == "completed":
        return None
    start_stage_index = compute_resume_stage_index(loaded)
    if start_stage_index is None:
        return None
    runtime = SupervisorRuntime(
        backend=backend,
        state_root=state_root,
        isolation_mode=isolation_mode,
        stall_timeout_seconds=stall_timeout_seconds,
        heartbeat_interval_seconds=heartbeat_interval_seconds,
        max_worker_retries=max_worker_retries,
    )
    return runtime.execute(
        task=loaded.plan_record["task"],
        plan=loaded.plan,
        profile=loaded.profile,
        start_stage_index=start_stage_index,
        parent_run_id=loaded.summary["run_id"],
        plan_version=int(loaded.summary.get("plan_version", 1)),
        trigger="resume",
    )


def replan_run(
    state_root: Path,
    backend: WorkerBackend,
    run_id: str,
    task_override: Optional[str] = None,
    reason: str = "manual replan",
    isolation_mode: str = "auto",
    stall_timeout_seconds: float = 300.0,
    heartbeat_interval_seconds: float = 5.0,
    max_worker_retries: int = 1,
) -> RunResult:
    loaded = load_run(state_root, run_id)
    task = task_override or loaded.plan_record["task"]
    force_team = loaded.plan.mode == "team"
    classification = classify_task(task, repo_slug=loaded.plan.repo_slug, force_team=force_team)
    plan = build_plan(classification, repo_root=loaded.repo_root, task=task)
    runtime = SupervisorRuntime(
        backend=backend,
        state_root=state_root,
        isolation_mode=isolation_mode,
        stall_timeout_seconds=stall_timeout_seconds,
        heartbeat_interval_seconds=heartbeat_interval_seconds,
        max_worker_retries=max_worker_retries,
    )
    return runtime.execute(
        task=task,
        plan=plan,
        profile=loaded.profile,
        start_stage_index=0,
        parent_run_id=loaded.summary["run_id"],
        plan_version=int(loaded.summary.get("plan_version", 1)) + 1,
        trigger="replan",
        trigger_reason=reason,
    )


def render_resume_preview(loaded: LoadedRun, start_stage_index: int) -> str:
    remaining = list(loaded.plan.stages[start_stage_index:])
    plan = Plan(
        mode=loaded.plan.mode,
        reason=f"resume from run {loaded.summary['run_id']}",
        workflow=loaded.plan.workflow,
        repo_slug=loaded.plan.repo_slug,
        stages=tuple(remaining),
        wait_strategy=loaded.plan.wait_strategy,
        replanning_rule=loaded.plan.replanning_rule,
        execution_spec=loaded.plan.execution_spec,
        work_packages=tuple(
            package
            for package in loaded.plan.work_packages
            if package.stage_id in {stage.stage_id for stage in remaining}
        ),
    )
    lines = [render_preview(plan), f"Resume from stage index: {start_stage_index}"]
    return "\n".join(lines)


def render_events_log(loaded: LoadedRun, tail: int = 0) -> str:
    events = read_events(loaded.run_dir / "events.jsonl")
    if tail > 0:
        events = events[-tail:]
    return "\n".join(
        "{ts} {type} {payload}".format(
            ts=event.get("ts", ""),
            type=event.get("type", ""),
            payload=event.get("payload", {}),
        )
        for event in events
    )


def render_worker_log(
    loaded: LoadedRun,
    stage_id: Optional[str] = None,
    role: Optional[str] = None,
    kind: str = "message",
) -> str:
    if kind in {"validation-plan", "validation-results", "validation-log"}:
        name_map = {
            "validation-plan": "validation_plan.json",
            "validation-results": "validation_results.json",
            "validation-log": "validation.log",
        }
        path = loaded.run_dir / name_map[kind]
        if not path.exists():
            raise FileNotFoundError(f"No {kind} log found at {path}")
        return path.read_text(encoding="utf-8").rstrip()
    if kind == "handoff":
        if not stage_id:
            raise ValueError("--stage is required when kind=handoff")
        path = loaded.run_dir / "handoff" / f"{stage_id}.json"
        if not path.exists():
            raise FileNotFoundError(f"No handoff log found at {path}")
        return path.read_text(encoding="utf-8").rstrip()
    worker_dir = resolve_worker_dir(loaded, stage_id=stage_id, role=role)
    name_map = {
        "stdout": "stdout.log",
        "stderr": "stderr.log",
        "message": "last_message.txt",
        "result": "result.json",
        "heartbeat": "heartbeat.json",
        "heartbeat-history": "heartbeat.jsonl",
        "context": "context.json",
    }
    path = worker_dir / name_map[kind]
    if not path.exists():
        raise FileNotFoundError(f"No {kind} log found at {path}")
    return path.read_text(encoding="utf-8").rstrip()


def resolve_worker_dir(loaded: LoadedRun, stage_id: Optional[str], role: Optional[str]) -> Path:
    worker_dirs = sorted(path for path in (loaded.run_dir / "workers").glob("*") if path.is_dir())
    if stage_id and role:
        candidate = loaded.run_dir / "workers" / f"{stage_id}__{role}"
        if candidate.exists():
            return candidate
        raise FileNotFoundError(f"No worker directory found for stage `{stage_id}` and role `{role}`")

    if len(worker_dirs) == 1:
        return worker_dirs[0]

    candidates = worker_dirs
    if stage_id:
        candidates = [path for path in candidates if path.name.startswith(f"{stage_id}__")]
    if role:
        candidates = [path for path in candidates if path.name.endswith(f"__{role}")]
    if len(candidates) == 1:
        return candidates[0]
    raise ValueError("Ambiguous worker selection; specify both --stage and --worker")
