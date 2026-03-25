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

