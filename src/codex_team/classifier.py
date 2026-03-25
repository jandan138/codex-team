from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Classification:
    mode: str
    reason: str
    workflow: str
    repo_slug: str
    explicit_team: bool


RESEARCH_HINTS = ("research", "investigate", "feasibility", "compare", "调研", "分析", "对比")
REVIEW_HINTS = ("review", "code review", "审查", "检查")
BUGFIX_HINTS = ("bug", "fix", "error", "regression", "修复", "报错", "回归")
COMPLEXITY_HINTS = (
    "然后",
    "并且",
    "同时",
    "阶段",
    "workflow",
    "pipeline",
    "refactor",
    "重构",
    "架构",
    "multi",
)


def detect_workflow(task: str) -> str:
    text = task.lower()
    if any(token in text for token in RESEARCH_HINTS):
        return "research"
    if any(token in text for token in REVIEW_HINTS):
        return "review"
    if any(token in text for token in BUGFIX_HINTS):
        return "bugfix"
    return "feature"


def classify_task(task: str, repo_slug: str, force_team: bool = False) -> Classification:
    text = task.lower()
    explicit_team = force_team or "agent team" in text
    workflow = detect_workflow(task)

    complexity_score = 0
    if len(task.strip()) >= 40:
        complexity_score += 1
    if any(token in text for token in COMPLEXITY_HINTS):
        complexity_score += 1
    if workflow in {"research", "feature", "bugfix"}:
        complexity_score += 1

    if explicit_team:
        return Classification(
            mode="team",
            reason="explicit `agent team` request",
            workflow=workflow,
            repo_slug=repo_slug,
            explicit_team=True,
        )

    if complexity_score >= 2:
        return Classification(
            mode="team",
            reason="non-trivial task detected by classifier",
            workflow=workflow,
            repo_slug=repo_slug,
            explicit_team=False,
        )

    return Classification(
        mode="single",
        reason="trivial task stays in single-agent mode",
        workflow=workflow,
        repo_slug=repo_slug,
        explicit_team=False,
    )

