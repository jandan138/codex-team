from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Dict, Tuple


@dataclass(frozen=True)
class RepoScan:
    top_level_entries: Tuple[str, ...] = ()
    source_paths: Tuple[str, ...] = ()
    test_paths: Tuple[str, ...] = ()
    doc_paths: Tuple[str, ...] = ()
    config_files: Tuple[str, ...] = ()
    matched_paths: Tuple[str, ...] = ()


@dataclass(frozen=True)
class ExecutionSpec:
    one_shot_candidate: bool = False
    one_shot_reason: str = ""
    success_criteria: Tuple[str, ...] = ()
    assumptions: Tuple[str, ...] = ()
    unknowns: Tuple[str, ...] = ()
    repo_areas: Tuple[str, ...] = ()
    validation_bundle: Tuple[str, ...] = ()
    planner_notes: Tuple[str, ...] = ()
    repo_scan: RepoScan = field(default_factory=RepoScan)


@dataclass(frozen=True)
class WorkPackage:
    package_id: str
    stage_id: str
    owner_role: str
    objective: str
    read_set: Tuple[str, ...] = ()
    write_set: Tuple[str, ...] = ()
    depends_on: Tuple[str, ...] = ()
    deliverables: Tuple[str, ...] = ()
    validation_targets: Tuple[str, ...] = ()
    parallel_safe: bool = True
    blocked_reason: str = ""


@dataclass(frozen=True)
class HandoffPacket:
    stage_id: str
    status: str
    summary: str
    changed_files: Tuple[str, ...] = ()
    commands_run: Tuple[str, ...] = ()
    risks: Tuple[str, ...] = ()
    evidence: Tuple[str, ...] = ()
    worker_summaries: Tuple[str, ...] = ()


@dataclass(frozen=True)
class WorkerSpec:
    role: str
    goal: str
    write_scope: Tuple[str, ...] = ()
    no_write_scope: Tuple[str, ...] = ()
    deliverables: Tuple[str, ...] = ()
    validation_commands: Tuple[str, ...] = ()
    package_ids: Tuple[str, ...] = ()


@dataclass(frozen=True)
class Stage:
    stage_id: str
    execution: str
    workers: Tuple[WorkerSpec, ...]
    objective: str
    barrier: str = "all"


@dataclass(frozen=True)
class Plan:
    mode: str
    reason: str
    workflow: str
    repo_slug: str
    stages: Tuple[Stage, ...]
    wait_strategy: str
    replanning_rule: str
    execution_spec: ExecutionSpec = field(default_factory=ExecutionSpec)
    work_packages: Tuple[WorkPackage, ...] = ()


def plan_to_dict(plan: Plan) -> Dict[str, object]:
    return asdict(plan)


def plan_from_dict(payload: Dict[str, object]) -> Plan:
    stages = tuple(stage_from_dict(item) for item in payload["stages"])
    execution_spec = execution_spec_from_dict(payload.get("execution_spec", {}))
    work_packages = tuple(work_package_from_dict(item) for item in payload.get("work_packages", ()))
    return Plan(
        mode=payload["mode"],
        reason=payload["reason"],
        workflow=payload["workflow"],
        repo_slug=payload["repo_slug"],
        stages=stages,
        wait_strategy=payload["wait_strategy"],
        replanning_rule=payload["replanning_rule"],
        execution_spec=execution_spec,
        work_packages=work_packages,
    )


def execution_spec_to_dict(spec: ExecutionSpec) -> Dict[str, object]:
    return asdict(spec)


def execution_spec_from_dict(payload: Dict[str, object]) -> ExecutionSpec:
    if not payload:
        return ExecutionSpec()
    repo_scan = repo_scan_from_dict(payload.get("repo_scan", {}))
    return ExecutionSpec(
        one_shot_candidate=bool(payload.get("one_shot_candidate", False)),
        one_shot_reason=str(payload.get("one_shot_reason", "")),
        success_criteria=_as_tuple(payload.get("success_criteria")),
        assumptions=_as_tuple(payload.get("assumptions")),
        unknowns=_as_tuple(payload.get("unknowns")),
        repo_areas=_as_tuple(payload.get("repo_areas")),
        validation_bundle=_as_tuple(payload.get("validation_bundle")),
        planner_notes=_as_tuple(payload.get("planner_notes")),
        repo_scan=repo_scan,
    )


def repo_scan_to_dict(scan: RepoScan) -> Dict[str, object]:
    return asdict(scan)


def repo_scan_from_dict(payload: Dict[str, object]) -> RepoScan:
    if not payload:
        return RepoScan()
    return RepoScan(
        top_level_entries=_as_tuple(payload.get("top_level_entries")),
        source_paths=_as_tuple(payload.get("source_paths")),
        test_paths=_as_tuple(payload.get("test_paths")),
        doc_paths=_as_tuple(payload.get("doc_paths")),
        config_files=_as_tuple(payload.get("config_files")),
        matched_paths=_as_tuple(payload.get("matched_paths")),
    )


def work_package_to_dict(package: WorkPackage) -> Dict[str, object]:
    return asdict(package)


def work_package_from_dict(payload: Dict[str, object]) -> WorkPackage:
    return WorkPackage(
        package_id=str(payload.get("package_id", "")),
        stage_id=str(payload.get("stage_id", "")),
        owner_role=str(payload.get("owner_role", "")),
        objective=str(payload.get("objective", "")),
        read_set=_as_tuple(payload.get("read_set")),
        write_set=_as_tuple(payload.get("write_set")),
        depends_on=_as_tuple(payload.get("depends_on")),
        deliverables=_as_tuple(payload.get("deliverables")),
        validation_targets=_as_tuple(payload.get("validation_targets")),
        parallel_safe=bool(payload.get("parallel_safe", True)),
        blocked_reason=str(payload.get("blocked_reason", "")),
    )


def handoff_packet_to_dict(packet: HandoffPacket) -> Dict[str, object]:
    return asdict(packet)


def handoff_packet_from_dict(payload: Dict[str, object]) -> HandoffPacket:
    return HandoffPacket(
        stage_id=str(payload.get("stage_id", "")),
        status=str(payload.get("status", "")),
        summary=str(payload.get("summary", "")),
        changed_files=_as_tuple(payload.get("changed_files")),
        commands_run=_as_tuple(payload.get("commands_run")),
        risks=_as_tuple(payload.get("risks")),
        evidence=_as_tuple(payload.get("evidence")),
        worker_summaries=_as_tuple(payload.get("worker_summaries")),
    )


def stage_from_dict(payload: Dict[str, object]) -> Stage:
    workers = tuple(worker_from_dict(item) for item in payload["workers"])
    return Stage(
        stage_id=payload["stage_id"],
        execution=payload["execution"],
        workers=workers,
        objective=payload["objective"],
        barrier=payload.get("barrier", "all"),
    )


def worker_from_dict(payload: Dict[str, object]) -> WorkerSpec:
    return WorkerSpec(
        role=payload["role"],
        goal=payload["goal"],
        write_scope=_as_tuple(payload.get("write_scope")),
        no_write_scope=_as_tuple(payload.get("no_write_scope")),
        deliverables=_as_tuple(payload.get("deliverables")),
        validation_commands=_as_tuple(payload.get("validation_commands")),
        package_ids=_as_tuple(payload.get("package_ids")),
    )


def _as_tuple(value) -> Tuple[str, ...]:
    if value is None:
        return ()
    return tuple(str(item) for item in value)
