from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

from .classifier import classify_task
from .contracts import Plan, plan_from_dict
from .planner import build_plan, render_preview
from .profiles import ProfileResolution, resolve_profile
from .runtime import RunResult, SupervisorRuntime
from .state_store import (
    find_latest_run_dir,
    find_run_dir,
    load_run_plan_record,
    load_run_summary,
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
    parent_run_id = loaded.summary.get("parent_run_id", "")
    if parent_run_id:
        lines.append(f"Parent run: {parent_run_id}")
    lines.append(f"Plan version: {loaded.summary.get('plan_version', 1)}")
    lines.append(f"Start stage index: {loaded.summary.get('start_stage_index', 0)}")
    lines.append(f"Replan required: {'yes' if loaded.summary.get('replan_required') else 'no'}")
    stage_results = loaded.summary.get("stage_results", [])
    if stage_results:
        lines.append("Stages:")
        for stage in stage_results:
            roles = ",".join(result["role"] for result in stage.get("worker_results", []))
            lines.append(f"- {stage['stage_id']}: {stage['status']} ({roles})")
    return "\n".join(lines)


def compute_resume_stage_index(loaded: LoadedRun) -> Optional[int]:
    stage_status = {item["stage_id"]: item["status"] for item in loaded.summary.get("stage_results", [])}
    for index, stage in enumerate(loaded.plan.stages):
        status = stage_status.get(stage.stage_id)
        if status != "completed":
            return index
    return None


def resume_run(state_root: Path, backend: WorkerBackend, run_id: str) -> Optional[RunResult]:
    loaded = load_run(state_root, run_id)
    if loaded.summary["status"] == "completed":
        return None
    start_stage_index = compute_resume_stage_index(loaded)
    if start_stage_index is None:
        return None
    runtime = SupervisorRuntime(backend=backend, state_root=state_root)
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
) -> RunResult:
    loaded = load_run(state_root, run_id)
    task = task_override or loaded.plan_record["task"]
    force_team = loaded.plan.mode == "team"
    classification = classify_task(task, repo_slug=loaded.plan.repo_slug, force_team=force_team)
    plan = build_plan(classification)
    runtime = SupervisorRuntime(backend=backend, state_root=state_root)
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
    )
    lines = [render_preview(plan), f"Resume from stage index: {start_stage_index}"]
    return "\n".join(lines)
