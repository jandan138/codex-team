from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
from typing import Dict, Iterable, Sequence

from .contracts import Plan, Stage, WorkPackage


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def should_run_validation(plan: Plan, stage: Stage, stage_result, stage_packages: Sequence[WorkPackage]) -> bool:
    if stage_result.status != "completed":
        return False
    if not stage_packages:
        return False
    if stage.stage_id not in {"implement", "fix", "solo"} and not any(
        package.owner_role == "implementation-engineer" for package in stage_packages
    ):
        return False
    if not any(package.write_set for package in stage_packages):
        return False
    return bool(collect_validation_commands(plan, stage_packages))


def collect_validation_commands(plan: Plan, stage_packages: Sequence[WorkPackage]) -> tuple[str, ...]:
    commands = []
    for package in stage_packages:
        for command in package.validation_targets:
            if command not in commands:
                commands.append(command)
    if not commands:
        for command in plan.execution_spec.validation_bundle:
            if command not in commands:
                commands.append(command)
    return tuple(commands)


def choose_validation_root(repo_root: Path, stage_result) -> Path:
    worker_roots = {
        Path(result.workspace_root)
        for result in stage_result.worker_results
        if result.workspace_root
    }
    worker_modes = {result.workspace_mode for result in stage_result.worker_results if result.workspace_mode}
    if len(worker_roots) == 1 and worker_modes == {"worktree"}:
        return next(iter(worker_roots))
    return repo_root


def run_validation(
    run_root: Path,
    stage_id: str,
    commands: Sequence[str],
    workspace_root: Path,
) -> Dict[str, object]:
    validation_plan_path = run_root / "validation_plan.json"
    validation_results_path = run_root / "validation_results.json"
    validation_log_path = run_root / "validation.log"

    plan_doc = _load_json(validation_plan_path, default={"runs": []})
    results_doc = _load_json(validation_results_path, default={"runs": []})
    plan_entry = {
        "stage_id": stage_id,
        "workspace_root": str(workspace_root),
        "commands": list(commands),
        "created_at": utcnow_iso(),
    }
    plan_doc["runs"].append(plan_entry)
    validation_plan_path.write_text(json.dumps(plan_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    checks = []
    all_passed = True
    log_lines = [f"## validation stage={stage_id} root={workspace_root} ts={utcnow_iso()}"]
    for command in commands:
        completed = subprocess.run(
            command,
            cwd=str(workspace_root),
            shell=True,
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        passed = completed.returncode == 0
        all_passed = all_passed and passed
        check = {
            "command": command,
            "returncode": completed.returncode,
            "status": "passed" if passed else "failed",
            "stdout": completed.stdout,
            "stderr": completed.stderr,
        }
        checks.append(check)
        log_lines.append(f"$ {command}")
        if completed.stdout:
            log_lines.append(completed.stdout.rstrip())
        if completed.stderr:
            log_lines.append(completed.stderr.rstrip())
        log_lines.append(f"[exit={completed.returncode}]")
        log_lines.append("")

    result_entry = {
        "stage_id": stage_id,
        "workspace_root": str(workspace_root),
        "status": "passed" if all_passed else "failed",
        "commands": list(commands),
        "checks": checks,
        "created_at": utcnow_iso(),
    }
    results_doc["runs"].append(result_entry)
    validation_results_path.write_text(json.dumps(results_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    with validation_log_path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(log_lines) + "\n")
    return {
        "status": result_entry["status"],
        "plan_path": str(validation_plan_path),
        "results_path": str(validation_results_path),
        "log_path": str(validation_log_path),
        "entry": result_entry,
    }


def load_latest_validation(run_root: Path) -> Dict[str, object]:
    results_path = run_root / "validation_results.json"
    results_doc = _load_json(results_path, default={"runs": []})
    runs = list(results_doc.get("runs", []))
    return runs[-1] if runs else {}


def render_validation_summary(entry: Dict[str, object]) -> tuple[str, ...]:
    if not entry:
        return ()
    lines = [
        f"stage={entry.get('stage_id', '')}",
        f"status={entry.get('status', '')}",
        f"workspace_root={entry.get('workspace_root', '')}",
    ]
    for check in entry.get("checks", []):
        lines.append(
            "command={command}; status={status}; returncode={returncode}".format(
                command=check.get("command", ""),
                status=check.get("status", ""),
                returncode=check.get("returncode", ""),
            )
        )
    return tuple(lines)


def _load_json(path: Path, default: Dict[str, object]) -> Dict[str, object]:
    if not path.exists():
        return dict(default)
    return json.loads(path.read_text(encoding="utf-8"))
