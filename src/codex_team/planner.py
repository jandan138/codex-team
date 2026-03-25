from __future__ import annotations

from .classifier import Classification
from .contracts import Plan, Stage, WorkerSpec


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


def build_plan(classification: Classification) -> Plan:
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
        )

    if classification.workflow == "research":
        stages = (
            Stage(
                "research",
                "serial",
                (
                    _worker(
                        "researcher",
                        "Investigate and collect evidence.",
                        no_write_scope=("*",),
                        deliverables=("findings", "evidence", "open questions"),
                    ),
                ),
                "Investigate and collect evidence.",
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
                        "Reproduce and isolate the defect.",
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
                        "Implement the bug fix.",
                        write_scope=("planned writable scope",),
                        deliverables=("code changes", "validation notes"),
                    ),
                ),
                "Implement the bug fix.",
            ),
            Stage(
                "closeout",
                "parallel",
                (
                    _worker(
                        "code-reviewer",
                        "Review the fix for regressions and missing coverage.",
                        no_write_scope=("*",),
                        deliverables=("findings", "assumptions", "testing gaps"),
                    ),
                    _worker(
                        "test-engineer",
                        "Validate the bug fix with the best available checks.",
                        deliverables=("commands run", "results", "coverage gaps"),
                    ),
                    _worker(
                        "doc-writer",
                        "Document the bug fix or provide a no-doc-change rationale.",
                        deliverables=("docs update or rationale",),
                    ),
                ),
                "Review, validate, and document the fix in parallel.",
            ),
        )
    elif classification.workflow == "review":
        stages = (
            Stage(
                "review",
                "serial",
                (
                    _worker(
                        "code-reviewer",
                        "Review the requested scope and report findings.",
                        no_write_scope=("*",),
                        deliverables=("findings", "assumptions", "residual risks"),
                    ),
                ),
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
                        "Translate the request into an implementation plan.",
                        no_write_scope=("*",),
                        deliverables=("design summary", "file impact", "risks"),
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
                        "Implement the approved plan.",
                        write_scope=("planned writable scope",),
                        deliverables=("code changes", "commands run", "residual risks"),
                    ),
                ),
                "Implement the approved plan.",
            ),
            Stage(
                "closeout",
                "parallel",
                (
                    _worker(
                        "code-reviewer",
                        "Review the implementation for correctness and regressions.",
                        no_write_scope=("*",),
                        deliverables=("findings", "testing gaps"),
                    ),
                    _worker(
                        "test-engineer",
                        "Run or specify the best available validation.",
                        deliverables=("commands run", "results", "coverage gaps"),
                    ),
                    _worker(
                        "doc-writer",
                        "Update docs or provide a no-doc-change rationale.",
                        deliverables=("docs update or rationale",),
                    ),
                ),
                "Review, validate, and document the changes in parallel.",
            ),
        )

    return Plan(
        mode=classification.mode,
        reason=classification.reason,
        workflow=classification.workflow,
        repo_slug=classification.repo_slug,
        stages=stages,
        wait_strategy="Patient barrier wait: do not kill slow workers unless they are stalled or failed.",
        replanning_rule="Only the lead-planner may replan after a failure, stall, or invalidated assumption.",
    )


def render_preview(plan: Plan) -> str:
    stage_summary = " -> ".join(
        f"{stage.stage_id}[{stage.execution}:{','.join(worker.role for worker in stage.workers)}]"
        for stage in plan.stages
    )
    write_ownership = "single owner per writable file; parallel stages must use non-overlapping scopes"
    lines = [
        f"Mode: {plan.mode}",
        f"Reason: {plan.reason}",
        f"Workflow: {plan.workflow}",
        f"Stages: {stage_summary}",
        f"Parallelism: planned at stage definition time only",
        f"Write ownership: {write_ownership}",
        f"Wait strategy: {plan.wait_strategy}",
    ]
    return "\n".join(lines)
