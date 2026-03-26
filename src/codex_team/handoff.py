from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Iterable, Sequence

from .contracts import HandoffPacket, Plan, WorkPackage, handoff_packet_from_dict, handoff_packet_to_dict
from .validation import load_latest_validation


def build_stage_handoff(
    run_root: Path,
    plan: Plan,
    stage_result,
    work_packages: Sequence[WorkPackage],
) -> HandoffPacket:
    worker_summaries = []
    changed_files = []
    commands_run = []
    risks = []
    evidence = []
    for worker_result in stage_result.worker_results:
        worker_summaries.append(f"{worker_result.role}: {worker_result.summary}")
        if worker_result.command:
            commands_run.append(" ".join(worker_result.command))
        if worker_result.error:
            risks.append(f"{worker_result.role}: {worker_result.error}")
        if worker_result.output_message_path:
            evidence.append(_relative_to_run_root(run_root, Path(worker_result.output_message_path)))
        changed_files.extend(_read_changed_files(run_root / "workers" / f"{stage_result.stage_id}__{worker_result.role}"))
    if not changed_files:
        for package in work_packages:
            changed_files.extend(path for path in package.write_set if path not in changed_files)
    summary = "; ".join(worker_summaries) if worker_summaries else f"{stage_result.stage_id} completed"
    return HandoffPacket(
        stage_id=stage_result.stage_id,
        status=stage_result.status,
        summary=summary,
        changed_files=tuple(dict.fromkeys(changed_files)),
        commands_run=tuple(dict.fromkeys(commands_run)),
        risks=tuple(dict.fromkeys(risks)),
        evidence=tuple(dict.fromkeys(evidence)),
        worker_summaries=tuple(worker_summaries),
    )


def write_stage_handoff(run_root: Path, packet: HandoffPacket) -> Path:
    handoff_dir = run_root / "handoff"
    handoff_dir.mkdir(parents=True, exist_ok=True)
    json_path = handoff_dir / f"{packet.stage_id}.json"
    md_path = handoff_dir / f"{packet.stage_id}.md"
    json_path.write_text(json.dumps(handoff_packet_to_dict(packet), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_path.write_text(render_handoff_markdown(packet), encoding="utf-8")
    return json_path


def load_prior_handoffs(run_root: Path, plan: Plan, stage_id: str) -> tuple[HandoffPacket, ...]:
    prior = []
    handoff_dir = run_root / "handoff"
    for stage in plan.stages:
        if stage.stage_id == stage_id:
            break
        path = handoff_dir / f"{stage.stage_id}.json"
        if not path.exists():
            continue
        prior.append(handoff_packet_from_dict(json.loads(path.read_text(encoding="utf-8"))))
    return tuple(prior)


def build_worker_context(
    run_root: Path,
    plan: Plan,
    stage_id: str,
    role: str,
    assigned_packages: Sequence[WorkPackage],
    prior_handoffs: Sequence[HandoffPacket],
) -> Dict[str, object]:
    payload = {
        "execution_spec": {
            "one_shot_candidate": plan.execution_spec.one_shot_candidate,
            "one_shot_reason": plan.execution_spec.one_shot_reason,
            "success_criteria": list(plan.execution_spec.success_criteria),
            "repo_areas": list(plan.execution_spec.repo_areas),
            "validation_bundle": list(plan.execution_spec.validation_bundle),
            "planner_notes": list(plan.execution_spec.planner_notes),
        },
        "worker": {
            "stage_id": stage_id,
            "role": role,
            "assigned_packages": [
                {
                    "package_id": package.package_id,
                    "objective": package.objective,
                    "read_set": list(package.read_set),
                    "write_set": list(package.write_set),
                    "depends_on": list(package.depends_on),
                    "validation_targets": list(package.validation_targets),
                }
                for package in assigned_packages
            ],
        },
        "prior_handoffs": [handoff_packet_to_dict(packet) for packet in prior_handoffs],
    }
    latest_validation = load_latest_validation(run_root)
    if latest_validation:
        payload["latest_validation"] = latest_validation
    return payload


def write_worker_context(worker_dir: Path, payload: Dict[str, object]) -> Path:
    path = worker_dir / "context.json"
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def render_handoff_markdown(packet: HandoffPacket) -> str:
    lines = [
        f"# Stage {packet.stage_id} handoff",
        "",
        f"- status: {packet.status}",
        f"- summary: {packet.summary}",
        "",
        "## Changed files",
    ]
    changed = packet.changed_files or ("(none)",)
    lines.extend(f"- {item}" for item in changed)
    lines.extend(["", "## Commands run"])
    commands = packet.commands_run or ("(none recorded)",)
    lines.extend(f"- {item}" for item in commands)
    lines.extend(["", "## Risks"])
    risks = packet.risks or ("(none recorded)",)
    lines.extend(f"- {item}" for item in risks)
    return "\n".join(lines) + "\n"


def _read_changed_files(worker_dir: Path) -> tuple[str, ...]:
    path = worker_dir / "changed_files.txt"
    if not path.exists():
        return ()
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return tuple(lines)


def _relative_to_run_root(run_root: Path, path: Path) -> str:
    try:
        return str(path.relative_to(run_root))
    except ValueError:
        return str(path)
