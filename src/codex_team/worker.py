from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
import subprocess
from typing import Dict, Iterable, Optional, Protocol, Sequence, Tuple

from .contracts import Plan, Stage, WorkerSpec


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class WorkerRequest:
    run_id: str
    repo_root: Path
    profile_path: Path
    default_profile_path: Path
    task: str
    workflow: str
    plan: Plan
    stage: Stage
    worker: WorkerSpec
    worker_output_dir: Path


@dataclass(frozen=True)
class WorkerResult:
    stage_id: str
    role: str
    status: str
    summary: str
    started_at: str
    ended_at: str
    command: Tuple[str, ...] = ()
    stdout_path: str = ""
    stderr_path: str = ""
    output_message_path: str = ""
    error: str = ""

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


class WorkerBackend(Protocol):
    name: str

    def run(self, request: WorkerRequest) -> WorkerResult:
        ...


class DryRunWorkerBackend:
    name = "dry-run"

    def run(self, request: WorkerRequest) -> WorkerResult:
        started_at = _utcnow()
        summary = (
            f"Simulated {request.worker.role} for stage `{request.stage.stage_id}`: "
            f"{request.worker.goal}"
        )
        output_path = request.worker_output_dir / "last_message.txt"
        output_path.write_text(summary + "\n", encoding="utf-8")
        ended_at = _utcnow()
        return WorkerResult(
            stage_id=request.stage.stage_id,
            role=request.worker.role,
            status="completed",
            summary=summary,
            started_at=started_at,
            ended_at=ended_at,
            output_message_path=str(output_path),
        )


@dataclass(frozen=True)
class ScriptedOutcome:
    status: str = "completed"
    summary: str = ""
    delay_seconds: float = 0.0
    error: str = ""


class ScriptedWorkerBackend:
    name = "scripted"

    def __init__(self, outcomes: Dict[Tuple[str, str], ScriptedOutcome]):
        self._outcomes = outcomes

    def run(self, request: WorkerRequest) -> WorkerResult:
        import time

        key = (request.stage.stage_id, request.worker.role)
        outcome = self._outcomes.get(key, ScriptedOutcome())
        started_at = _utcnow()
        if outcome.delay_seconds > 0:
            time.sleep(outcome.delay_seconds)
        summary = outcome.summary or (
            f"Scripted {request.worker.role} finished stage `{request.stage.stage_id}` "
            f"with status {outcome.status}."
        )
        output_path = request.worker_output_dir / "last_message.txt"
        output_path.write_text(summary + "\n", encoding="utf-8")
        ended_at = _utcnow()
        return WorkerResult(
            stage_id=request.stage.stage_id,
            role=request.worker.role,
            status=outcome.status,
            summary=summary,
            started_at=started_at,
            ended_at=ended_at,
            output_message_path=str(output_path),
            error=outcome.error,
        )


class CodexExecWorkerBackend:
    name = "codex"

    def __init__(
        self,
        codex_bin: str = "codex",
        model: Optional[str] = None,
        extra_args: Optional[Sequence[str]] = None,
    ):
        self._codex_bin = codex_bin
        self._model = model
        self._extra_args = tuple(extra_args or ())

    def run(self, request: WorkerRequest) -> WorkerResult:
        prompt = build_worker_prompt(request)
        started_at = _utcnow()
        stdout_path = request.worker_output_dir / "stdout.log"
        stderr_path = request.worker_output_dir / "stderr.log"
        output_message_path = request.worker_output_dir / "last_message.txt"
        command = self._build_command(request, output_message_path, prompt)
        completed = subprocess.run(
            command,
            cwd=str(request.repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        stdout_path.write_text(completed.stdout, encoding="utf-8")
        stderr_path.write_text(completed.stderr, encoding="utf-8")
        if output_message_path.exists():
            summary = output_message_path.read_text(encoding="utf-8").strip()
        else:
            summary = (completed.stdout or completed.stderr).strip()
        status = "completed" if completed.returncode == 0 else "failed"
        ended_at = _utcnow()
        return WorkerResult(
            stage_id=request.stage.stage_id,
            role=request.worker.role,
            status=status,
            summary=summary,
            started_at=started_at,
            ended_at=ended_at,
            command=tuple(command),
            stdout_path=str(stdout_path),
            stderr_path=str(stderr_path),
            output_message_path=str(output_message_path),
            error="" if status == "completed" else completed.stderr.strip(),
        )

    def _build_command(
        self,
        request: WorkerRequest,
        output_message_path: Path,
        prompt: str,
    ) -> list[str]:
        command = [
            self._codex_bin,
            "exec",
            "-C",
            str(request.repo_root),
            "--output-last-message",
            str(output_message_path),
            "--color",
            "never",
        ]
        if self._model:
            command.extend(["-m", self._model])
        command.extend(self._extra_args)
        command.append(prompt)
        return command


def build_worker_prompt(request: WorkerRequest) -> str:
    role_contract = _read_role_contract(
        request.profile_path,
        request.default_profile_path,
        request.worker.role,
    )
    plan_preview = " -> ".join(
        "{stage}[{execution}:{roles}]".format(
            stage=stage.stage_id,
            execution=stage.execution,
            roles=",".join(worker.role for worker in stage.workers),
        )
        for stage in request.plan.stages
    )
    lines = [
        f"You are the `{request.worker.role}` worker in codex-team.",
        f"Repository: {request.repo_root}",
        f"Task: {request.task}",
        f"Workflow: {request.workflow}",
        f"Run ID: {request.run_id}",
        f"Stage: {request.stage.stage_id}",
        f"Stage objective: {request.stage.objective}",
        f"Worker goal: {request.worker.goal}",
        f"Execution graph: {plan_preview}",
        "",
        "Role contract:",
        role_contract.strip(),
        "",
        "Write scope:",
        _format_scope(request.worker.write_scope, default="No write scope assigned."),
        "",
        "No-write scope:",
        _format_scope(request.worker.no_write_scope, default="No additional no-write scope declared."),
        "",
        "Deliverables:",
        _format_scope(request.worker.deliverables, default="No explicit deliverables."),
        "",
        "Validation commands:",
        _format_scope(request.worker.validation_commands, default="No explicit validation commands."),
        "",
        "Final response contract:",
        "1. files changed or explicit no-change note",
        "2. commands run",
        "3. concise output summary",
        "4. risks or open items",
    ]
    return "\n".join(lines)


def _read_role_contract(profile_path: Path, default_profile_path: Path, role: str) -> str:
    agent_path = profile_path / "agents" / f"{role}.md"
    if not agent_path.exists():
        default_path = default_profile_path / "agents" / f"{role}.md"
        if default_path.exists():
            return default_path.read_text(encoding="utf-8")
        return f"# {role}\n\nNo role contract file found.\n"
    return agent_path.read_text(encoding="utf-8")


def _format_scope(items: Sequence[str], default: str) -> str:
    if not items:
        return default
    return "\n".join(f"- {item}" for item in items)
