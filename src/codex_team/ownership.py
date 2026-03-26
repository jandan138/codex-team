from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple

from .contracts import ExecutionSpec, Plan, Stage, WorkPackage, WorkerSpec


def build_work_packages(plan: Plan, execution_spec: ExecutionSpec, repo_root: Path | None, task: str = "") -> tuple[WorkPackage, ...]:
    packages: List[WorkPackage] = []
    previous_stage_package_ids: tuple[str, ...] = ()
    for stage in plan.stages:
        stage_packages: List[WorkPackage] = []
        for worker in stage.workers:
            package_id = f"{stage.stage_id}:{worker.role}"
            read_set = _read_set_for_worker(stage, worker, execution_spec)
            write_set = _write_set_for_worker(stage, worker, execution_spec, repo_root, task)
            validation_targets = worker.validation_commands or execution_spec.validation_bundle
            package = WorkPackage(
                package_id=package_id,
                stage_id=stage.stage_id,
                owner_role=worker.role,
                objective=worker.goal,
                read_set=read_set,
                write_set=write_set,
                depends_on=previous_stage_package_ids,
                deliverables=worker.deliverables,
                validation_targets=validation_targets,
            )
            stage_packages.append(package)
        stage_packages = _mark_parallel_safety(stage, stage_packages)
        packages.extend(stage_packages)
        previous_stage_package_ids = tuple(package.package_id for package in stage_packages)
    return tuple(packages)


def attach_packages_to_plan(plan: Plan, work_packages: Sequence[WorkPackage]) -> Plan:
    packages_by_worker: Dict[tuple[str, str], List[str]] = defaultdict(list)
    for package in work_packages:
        packages_by_worker[(package.stage_id, package.owner_role)].append(package.package_id)

    stages = []
    for stage in plan.stages:
        execution = stage.execution
        stage_packages = packages_for_stage(work_packages, stage.stage_id)
        if stage.execution == "parallel" and find_parallel_write_conflicts(stage_packages):
            execution = "serial"
        workers = []
        for worker in stage.workers:
            package_ids = tuple(packages_by_worker.get((stage.stage_id, worker.role), ()))
            workers.append(
                WorkerSpec(
                    role=worker.role,
                    goal=worker.goal,
                    write_scope=worker.write_scope,
                    no_write_scope=worker.no_write_scope,
                    deliverables=worker.deliverables,
                    validation_commands=worker.validation_commands,
                    package_ids=package_ids,
                )
            )
        stages.append(
            Stage(
                stage_id=stage.stage_id,
                execution=execution,
                workers=tuple(workers),
                objective=stage.objective,
                barrier=stage.barrier,
            )
        )
    return Plan(
        mode=plan.mode,
        reason=plan.reason,
        workflow=plan.workflow,
        repo_slug=plan.repo_slug,
        stages=tuple(stages),
        wait_strategy=plan.wait_strategy,
        replanning_rule=plan.replanning_rule,
        execution_spec=plan.execution_spec,
        work_packages=tuple(work_packages),
    )


def packages_for_stage(work_packages: Sequence[WorkPackage], stage_id: str) -> tuple[WorkPackage, ...]:
    return tuple(package for package in work_packages if package.stage_id == stage_id)


def packages_for_worker(work_packages: Sequence[WorkPackage], stage_id: str, role: str) -> tuple[WorkPackage, ...]:
    return tuple(
        package
        for package in work_packages
        if package.stage_id == stage_id and package.owner_role == role
    )


def build_ownership_map(work_packages: Sequence[WorkPackage]) -> Dict[str, object]:
    owners: Dict[str, List[str]] = defaultdict(list)
    for package in work_packages:
        for path in package.write_set:
            owners[path].append(package.package_id)
    return {
        "owned_paths": {
            path: owners[path][0] if len(owners[path]) == 1 else owners[path]
            for path in sorted(owners)
        }
    }


def build_dependency_graph(work_packages: Sequence[WorkPackage]) -> Dict[str, object]:
    return {
        "packages": [
            {
                "package_id": package.package_id,
                "depends_on": list(package.depends_on),
            }
            for package in work_packages
        ]
    }


def find_parallel_write_conflicts(work_packages: Sequence[WorkPackage]) -> Dict[str, List[str]]:
    owners: Dict[str, List[str]] = defaultdict(list)
    for package in work_packages:
        for path in package.write_set:
            owners[path].append(package.package_id)
    return {path: packages for path, packages in owners.items() if len(packages) > 1}


def _mark_parallel_safety(stage: Stage, packages: Sequence[WorkPackage]) -> List[WorkPackage]:
    conflicts = find_parallel_write_conflicts(packages) if stage.execution == "parallel" else {}
    if not conflicts:
        return list(packages)
    blocked_paths = ", ".join(sorted(conflicts))
    blocked = []
    for package in packages:
        blocked_reason = blocked_paths if any(path in conflicts for path in package.write_set) else ""
        blocked.append(
            WorkPackage(
                package_id=package.package_id,
                stage_id=package.stage_id,
                owner_role=package.owner_role,
                objective=package.objective,
                read_set=package.read_set,
                write_set=package.write_set,
                depends_on=package.depends_on,
                deliverables=package.deliverables,
                validation_targets=package.validation_targets,
                parallel_safe=not blocked_reason,
                blocked_reason=blocked_reason,
            )
        )
    return blocked


def _read_set_for_worker(stage: Stage, worker: WorkerSpec, execution_spec: ExecutionSpec) -> tuple[str, ...]:
    read_paths = list(execution_spec.repo_areas)
    if stage.stage_id in {"closeout", "review", "synthesis"}:
        read_paths.extend(path for path in execution_spec.repo_scan.test_paths if path not in read_paths)
        read_paths.extend(path for path in execution_spec.repo_scan.doc_paths if path not in read_paths)
    if not read_paths:
        read_paths = list(execution_spec.repo_scan.top_level_entries[:6])
    return tuple(read_paths)


def _write_set_for_worker(
    stage: Stage,
    worker: WorkerSpec,
    execution_spec: ExecutionSpec,
    repo_root: Path | None,
    task: str,
) -> tuple[str, ...]:
    if stage.stage_id in {"design", "diagnose", "review", "research", "synthesis"}:
        return ()
    if worker.role == "doc-writer":
        docs = execution_spec.repo_scan.doc_paths
        return tuple(docs[:3])
    if worker.role != "implementation-engineer":
        return ()
    preferred = _implementation_targets(execution_spec, task)
    if repo_root is None:
        return preferred
    return tuple(path for path in preferred if (repo_root / path).exists()) or preferred


def _implementation_targets(execution_spec: ExecutionSpec, task: str) -> tuple[str, ...]:
    task_text = task.lower()
    matched = list(execution_spec.repo_scan.matched_paths)
    source = list(execution_spec.repo_scan.source_paths)
    docs = list(execution_spec.repo_scan.doc_paths)
    tests = list(execution_spec.repo_scan.test_paths)
    candidates: List[str] = []
    for collection in (matched, source):
        for path in collection:
            if path not in candidates:
                candidates.append(path)
    if any(token in task_text for token in ("文档", "readme", "docs", "documentation")):
        for path in docs:
            if path not in candidates:
                candidates.append(path)
    if any(token in task_text for token in ("测试", "test", "pytest", "unittest")):
        for path in tests:
            if path not in candidates:
                candidates.append(path)
    if not candidates:
        candidates = list(execution_spec.repo_areas)
    return tuple(candidates[:8])
