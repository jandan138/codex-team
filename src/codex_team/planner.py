from __future__ import annotations

from pathlib import Path

from .classifier import Classification
from .contracts import ExecutionSpec, Plan, Stage, WorkerSpec
from .ownership import attach_packages_to_plan, build_work_packages
from .spec_ops import build_execution_spec


def _worker(
    role: str,
    goal: str,
    write_scope: tuple[str, ...] = (),
    no_write_scope: tuple[str, ...] = (),
    deliverables: tuple[str, ...] = (),
    validation_commands: tuple[str, ...] = (),
) -> WorkerSpec:
    return WorkerSpec(
        role=role,
        goal=goal,
        write_scope=write_scope,
        no_write_scope=no_write_scope,
        deliverables=deliverables,
        validation_commands=validation_commands,
    )


def build_plan(
    classification: Classification,
    repo_root: Path | None = None,
    task: str = "",
) -> Plan:
    execution_spec = build_execution_spec(classification, repo_root, task)
    provisional = _build_provisional_plan(classification, execution_spec, task)
    work_packages = build_work_packages(provisional, execution_spec, repo_root, task)
    return attach_packages_to_plan(
        Plan(
            mode=provisional.mode,
            reason=provisional.reason,
            workflow=provisional.workflow,
            repo_slug=provisional.repo_slug,
            stages=provisional.stages,
            wait_strategy=provisional.wait_strategy,
            replanning_rule=provisional.replanning_rule,
            execution_spec=execution_spec,
            work_packages=work_packages,
        ),
        work_packages,
    )


def _build_provisional_plan(
    classification: Classification,
    execution_spec: ExecutionSpec,
    task: str,
) -> Plan:
    if classification.mode == "single":
        stages = (
            Stage(
                stage_id="solo",
                execution="serial",
                workers=(
                    _worker(
                        "lead-planner",
                        "Handle the task directly without delegating workers.",
                        deliverables=("direct response", "validation note"),
                        validation_commands=execution_spec.validation_bundle,
                    ),
                ),
                objective="Handle the task directly without delegating workers.",
            ),
        )
        return Plan(
            mode=classification.mode,
            reason=classification.reason,
            workflow=classification.workflow,
            repo_slug=classification.repo_slug,
            stages=stages,
            wait_strategy="No team barrier; execute directly.",
            replanning_rule="Not applicable in single-agent mode.",
            execution_spec=execution_spec,
        )

    if classification.workflow == "research":
        research_workers = [_worker("researcher", "Investigate and collect evidence.", no_write_scope=("*",), deliverables=("findings", "evidence", "open questions"))]
        if execution_spec.repo_scan.test_paths:
            research_workers.append(
                _worker(
                    "code-reviewer",
                    "Cross-check the evidence against the repository shape.",
                    no_write_scope=("*",),
                    deliverables=("cross-check findings", "coverage gaps"),
                )
            )
        stages = (
            Stage(
                "research",
                "parallel" if len(research_workers) > 1 else "serial",
                tuple(research_workers),
                "Investigate and collect evidence grounded in repository context.",
            ),
            Stage(
                "synthesis",
                "serial",
                (
                    _worker(
                        "lead-planner",
                        "Synthesize findings and recommend next steps.",
                        deliverables=("recommendation", "risks", "next steps"),
                    ),
                ),
                "Synthesize findings and next steps.",
            ),
        )
    elif classification.workflow == "bugfix":
        stages = (
            Stage(
                "diagnose",
                "serial",
                (
                    _worker(
                        "implementation-engineer",
                        "Reproduce and isolate the defect using repository evidence.",
                        deliverables=("root cause hypothesis", "impact scope"),
                    ),
                ),
                "Reproduce and isolate the defect.",
            ),
            Stage(
                "fix",
                "serial",
                (
                    _worker(
                        "implementation-engineer",
                        "Implement the bug fix within the planned ownership boundary.",
                        write_scope=execution_spec.repo_areas,
                        deliverables=("code changes", "validation notes"),
                        validation_commands=execution_spec.validation_bundle,
                    ),
                ),
                "Implement the bug fix.",
            ),
            Stage(
                "closeout",
                "parallel",
                _closeout_workers(execution_spec, task, bugfix=True),
                "Review, validate, and document the fix in parallel.",
            ),
        )
    elif classification.workflow == "review":
        review_workers = (
            _worker(
                "code-reviewer",
                "Review the requested scope and report findings.",
                no_write_scope=("*",),
                deliverables=("findings", "assumptions", "residual risks"),
            ),
        )
        stages = (
            Stage(
                "review",
                "serial",
                review_workers,
                "Review the requested scope and report findings.",
            ),
        )
    else:
        stages = (
            Stage(
                "design",
                "serial",
                (
                    _worker(
                        "architect",
                        "Translate the request into an execution spec and file-impact plan.",
                        no_write_scope=("*",),
                        deliverables=("design summary", "file impact", "risks"),
                        validation_commands=execution_spec.validation_bundle,
                    ),
                ),
                "Translate the request into an implementation plan.",
            ),
            Stage(
                "implement",
                "serial",
                (
                    _worker(
                        "implementation-engineer",
                        "Implement the approved work packages.",
                        write_scope=execution_spec.repo_areas,
                        deliverables=("code changes", "commands run", "residual risks"),
                        validation_commands=execution_spec.validation_bundle,
                    ),
                ),
                "Implement the approved plan.",
            ),
            Stage(
                "closeout",
                "parallel",
                _closeout_workers(execution_spec, task),
                "Review, validate, and document the changes in parallel.",
            ),
        )

    wait_strategy = "Patient barrier wait with structured handoff between stages."
    if execution_spec.one_shot_candidate:
        wait_strategy += " One-shot candidate tasks should complete code plus validation in one run."
    return Plan(
        mode=classification.mode,
        reason=classification.reason,
        workflow=classification.workflow,
        repo_slug=classification.repo_slug,
        stages=stages,
        wait_strategy=wait_strategy,
        replanning_rule="Only the lead-planner may replan after a failure, stall, invalidated assumption, or blocked ownership proof.",
        execution_spec=execution_spec,
    )


def render_preview(plan: Plan) -> str:
    stage_summary = " -> ".join(
        f"{stage.stage_id}[{stage.execution}:{','.join(worker.role for worker in stage.workers)}]"
        for stage in plan.stages
    )
    package_summary = " | ".join(
        "{package_id}[{owner}:r{read_count}/w{write_count}]".format(
            package_id=package.package_id,
            owner=package.owner_role,
            read_count=len(package.read_set),
            write_count=len(package.write_set),
        )
        for package in plan.work_packages
    ) or "(none)"
    repo_areas = ", ".join(plan.execution_spec.repo_areas[:6]) or "(unspecified)"
    validation = ", ".join(plan.execution_spec.validation_bundle) or "(none)"
    lines = [
        f"Mode: {plan.mode}",
        f"Reason: {plan.reason}",
        f"Workflow: {plan.workflow}",
        f"One-shot: {'yes' if plan.execution_spec.one_shot_candidate else 'no'} ({plan.execution_spec.one_shot_reason or 'n/a'})",
        f"Repo areas: {repo_areas}",
        f"Stages: {stage_summary}",
        f"Parallelism: planner-owned and package-bounded",
        f"Work packages: {package_summary}",
        f"Validation: {validation}",
        f"Wait strategy: {plan.wait_strategy}",
    ]
    return "\n".join(lines)


def _closeout_workers(execution_spec: ExecutionSpec, task: str, bugfix: bool = False) -> tuple[WorkerSpec, ...]:
    workers = [
        _worker(
            "code-reviewer",
            "Review the implementation for correctness and regressions.",
            no_write_scope=("*",),
            deliverables=("findings", "testing gaps"),
        )
    ]
    if execution_spec.repo_scan.test_paths:
        workers.append(
            _worker(
                "test-engineer",
                "Run or confirm the planned validation for the changed scope.",
                deliverables=("commands run", "results", "coverage gaps"),
                validation_commands=execution_spec.validation_bundle,
            )
        )
    needs_docs = bool(execution_spec.repo_scan.doc_paths) or any(
        token in task.lower()
        for token in ("文档", "readme", "docs", "documentation", "api")
    )
    if needs_docs or bugfix:
        workers.append(
            _worker(
                "doc-writer",
                "Update docs or provide a no-doc-change rationale.",
                write_scope=execution_spec.repo_scan.doc_paths[:3],
                deliverables=("docs update or rationale",),
            )
        )
    return tuple(workers)
