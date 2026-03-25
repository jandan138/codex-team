from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, Tuple


@dataclass(frozen=True)
class WorkerSpec:
    role: str
    goal: str
    write_scope: Tuple[str, ...] = ()
    no_write_scope: Tuple[str, ...] = ()
    deliverables: Tuple[str, ...] = ()
    validation_commands: Tuple[str, ...] = ()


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


def plan_to_dict(plan: Plan) -> Dict[str, object]:
    return asdict(plan)


def plan_from_dict(payload: Dict[str, object]) -> Plan:
    stages = tuple(stage_from_dict(item) for item in payload["stages"])
    return Plan(
        mode=payload["mode"],
        reason=payload["reason"],
        workflow=payload["workflow"],
        repo_slug=payload["repo_slug"],
        stages=stages,
        wait_strategy=payload["wait_strategy"],
        replanning_rule=payload["replanning_rule"],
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
        write_scope=tuple(payload.get("write_scope", ())),
        no_write_scope=tuple(payload.get("no_write_scope", ())),
        deliverables=tuple(payload.get("deliverables", ())),
        validation_commands=tuple(payload.get("validation_commands", ())),
    )
