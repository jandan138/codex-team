from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import os
from pathlib import Path
import queue
import subprocess
import threading
import time
from typing import Callable, Dict, Iterable, Optional, Protocol, Sequence, Tuple

from .contracts import ExecutionSpec, HandoffPacket, Plan, Stage, WorkPackage, WorkerSpec
from .recovery import stall_grace_window_seconds


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class WorkerRequest:
    run_id: str
    repo_root: Path
    workspace_root: Path
    workspace_mode: str
    workspace_note: str
    profile_path: Path
    default_profile_path: Path
    task: str
    workflow: str
    plan: Plan
    stage: Stage
    worker: WorkerSpec
    worker_output_dir: Path
    execution_spec: ExecutionSpec = field(default_factory=ExecutionSpec)
    assigned_packages: Tuple[WorkPackage, ...] = ()
    handoff_packets: Tuple[HandoffPacket, ...] = ()
    validation_summary: Tuple[str, ...] = ()
    context_path: Path = Path()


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
    workspace_root: str = ""
    workspace_mode: str = ""
    workspace_note: str = ""
    error: str = ""
    attempt_count: int = 1
    retry_count: int = 0
    health_state: str = ""
    recovery_state: str = ""
    last_progress_at: str = ""
    last_liveness_at: str = ""
    progress_age_seconds: float = -1.0
    liveness_age_seconds: float = -1.0
    heartbeat_path: str = ""
    heartbeat_history_path: str = ""
    patch_exists: bool = False
    changed_files: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)

    def evolve(self, **updates) -> "WorkerResult":
        payload = self.to_dict()
        payload.update(updates)
        return WorkerResult(**payload)


class WorkerBackend(Protocol):
    name: str

    def run(
        self,
        request: WorkerRequest,
        stall_timeout_seconds: float = 0.0,
        heartbeat_interval_seconds: float = 5.0,
        heartbeat_callback: Optional[Callable[[Dict[str, object]], None]] = None,
    ) -> WorkerResult:
        ...


class DryRunWorkerBackend:
    name = "dry-run"

    def run(
        self,
        request: WorkerRequest,
        stall_timeout_seconds: float = 0.0,
        heartbeat_interval_seconds: float = 5.0,
        heartbeat_callback: Optional[Callable[[Dict[str, object]], None]] = None,
    ) -> WorkerResult:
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
            workspace_root=str(request.workspace_root),
            workspace_mode=request.workspace_mode,
            workspace_note=request.workspace_note,
        )


@dataclass(frozen=True)
class ScriptedOutcome:
    status: str = "completed"
    summary: str = ""
    delay_seconds: float = 0.0
    error: str = ""
    progress_interval_seconds: float = 0.0


class ScriptedWorkerBackend:
    name = "scripted"

    def __init__(self, outcomes: Dict[Tuple[str, str], ScriptedOutcome]):
        self._outcomes = outcomes

    def run(
        self,
        request: WorkerRequest,
        stall_timeout_seconds: float = 0.0,
        heartbeat_interval_seconds: float = 5.0,
        heartbeat_callback: Optional[Callable[[Dict[str, object]], None]] = None,
    ) -> WorkerResult:
        key = (request.stage.stage_id, request.worker.role)
        outcome = self._outcomes.get(key, ScriptedOutcome())
        started_at = _utcnow()
        start_monotonic = time.monotonic()
        last_progress_at = start_monotonic
        last_liveness_at = start_monotonic
        last_progress_emit_at = start_monotonic
        suspected_stall_at: Optional[float] = None
        grace_window_seconds = stall_grace_window_seconds(heartbeat_interval_seconds) if heartbeat_callback else 0.0
        liveness_seen = False
        while True:
            now = time.monotonic()
            elapsed = now - start_monotonic
            if elapsed >= outcome.delay_seconds:
                break
            if heartbeat_callback and heartbeat_interval_seconds and now - last_liveness_at >= heartbeat_interval_seconds:
                heartbeat_callback(
                    {
                        "kind": "liveness",
                        "elapsed_seconds": elapsed,
                        "note": "scripted worker is still running",
                    }
                )
                last_liveness_at = now
                liveness_seen = True
            if (
                heartbeat_callback
                and outcome.progress_interval_seconds > 0
                and now - last_progress_emit_at >= outcome.progress_interval_seconds
            ):
                heartbeat_callback(
                    {
                        "kind": "progress",
                        "elapsed_seconds": elapsed,
                        "note": "scripted worker emitted a progress heartbeat",
                    }
                )
                last_progress_emit_at = now
                last_progress_at = now
                suspected_stall_at = None
            if stall_timeout_seconds and now - last_progress_at > stall_timeout_seconds and suspected_stall_at is None:
                if not liveness_seen or grace_window_seconds <= 0:
                    stalled_summary = (
                        f"Scripted {request.worker.role} stalled after {stall_timeout_seconds:.2f}s "
                        f"in stage `{request.stage.stage_id}`."
                    )
                    output_path = request.worker_output_dir / "last_message.txt"
                    output_path.write_text(stalled_summary + "\n", encoding="utf-8")
                    ended_at = _utcnow()
                    return WorkerResult(
                        stage_id=request.stage.stage_id,
                        role=request.worker.role,
                        status="stalled",
                        summary=stalled_summary,
                        started_at=started_at,
                        ended_at=ended_at,
                        output_message_path=str(output_path),
                        workspace_root=str(request.workspace_root),
                        workspace_mode=request.workspace_mode,
                        workspace_note=request.workspace_note,
                        error=f"stalled after {stall_timeout_seconds:.2f}s",
                    )
                suspected_stall_at = now
                if heartbeat_callback:
                    heartbeat_callback(
                        {
                            "kind": "suspected_stall",
                            "elapsed_seconds": elapsed,
                            "note": "scripted worker appears alive but made no progress",
                        }
                    )
            if (
                stall_timeout_seconds
                and suspected_stall_at is not None
                and now - suspected_stall_at > grace_window_seconds
                and now - last_progress_at > stall_timeout_seconds
            ):
                stalled_summary = (
                    f"Scripted {request.worker.role} stalled after {stall_timeout_seconds:.2f}s "
                    f"in stage `{request.stage.stage_id}`."
                )
                output_path = request.worker_output_dir / "last_message.txt"
                output_path.write_text(stalled_summary + "\n", encoding="utf-8")
                ended_at = _utcnow()
                return WorkerResult(
                    stage_id=request.stage.stage_id,
                    role=request.worker.role,
                    status="stalled",
                    summary=stalled_summary,
                    started_at=started_at,
                    ended_at=ended_at,
                    output_message_path=str(output_path),
                    workspace_root=str(request.workspace_root),
                    workspace_mode=request.workspace_mode,
                    workspace_note=request.workspace_note,
                    error=f"stalled after {stall_timeout_seconds:.2f}s",
                )
            time.sleep(min(0.05, max(outcome.delay_seconds - elapsed, 0.05)))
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
            workspace_root=str(request.workspace_root),
            workspace_mode=request.workspace_mode,
            workspace_note=request.workspace_note,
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

    def run(
        self,
        request: WorkerRequest,
        stall_timeout_seconds: float = 0.0,
        heartbeat_interval_seconds: float = 5.0,
        heartbeat_callback: Optional[Callable[[Dict[str, object]], None]] = None,
    ) -> WorkerResult:
        prompt = build_worker_prompt(request)
        started_at = _utcnow()
        stdout_path = request.worker_output_dir / "stdout.log"
        stderr_path = request.worker_output_dir / "stderr.log"
        output_message_path = request.worker_output_dir / "last_message.txt"
        command = self._build_command(request, output_message_path, prompt)
        process = subprocess.Popen(
            command,
            cwd=str(request.workspace_root),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        stdout_queue: "queue.Queue[Tuple[str, str]]" = queue.Queue()
        stderr_queue: "queue.Queue[Tuple[str, str]]" = queue.Queue()
        stdout_chunks = []
        stderr_chunks = []
        stdout_bytes = 0
        stderr_bytes = 0
        stalled = False
        start_monotonic = time.monotonic()
        last_progress_at = start_monotonic
        last_liveness_at = start_monotonic
        suspected_stall_at: Optional[float] = None
        grace_window_seconds = stall_grace_window_seconds(heartbeat_interval_seconds) if heartbeat_callback else 0.0
        liveness_seen = False

        stdout_thread = threading.Thread(
            target=_stream_reader,
            args=(process.stdout, "stdout", stdout_queue),
            daemon=True,
        )
        stderr_thread = threading.Thread(
            target=_stream_reader,
            args=(process.stderr, "stderr", stderr_queue),
            daemon=True,
        )
        stdout_thread.start()
        stderr_thread.start()
        try:
            while True:
                now = time.monotonic()
                progress_seen = False
                for event_queue in (stdout_queue, stderr_queue):
                    while True:
                        try:
                            stream_name, chunk = event_queue.get_nowait()
                        except queue.Empty:
                            break
                        progress_seen = True
                        if stream_name == "stdout":
                            stdout_chunks.append(chunk)
                            stdout_bytes += len(chunk.encode("utf-8"))
                        else:
                            stderr_chunks.append(chunk)
                            stderr_bytes += len(chunk.encode("utf-8"))
                if progress_seen:
                    last_progress_at = now
                    suspected_stall_at = None
                    if heartbeat_callback:
                        heartbeat_callback(
                            {
                                "kind": "progress",
                                "elapsed_seconds": now - start_monotonic,
                                "note": "worker emitted stdout/stderr output",
                                "stdout_bytes": stdout_bytes,
                                "stderr_bytes": stderr_bytes,
                            }
                        )
                if heartbeat_callback and heartbeat_interval_seconds and now - last_liveness_at >= heartbeat_interval_seconds:
                    heartbeat_callback(
                        {
                            "kind": "liveness",
                            "elapsed_seconds": now - start_monotonic,
                            "note": "worker process is still alive",
                            "stdout_bytes": stdout_bytes,
                            "stderr_bytes": stderr_bytes,
                        }
                    )
                    last_liveness_at = now
                    liveness_seen = True
                if (
                    stall_timeout_seconds
                    and now - last_progress_at > stall_timeout_seconds
                    and suspected_stall_at is None
                ):
                    if not liveness_seen or grace_window_seconds <= 0:
                        process.kill()
                        stalled = True
                        break
                    suspected_stall_at = now
                    if heartbeat_callback:
                        heartbeat_callback(
                            {
                                "kind": "suspected_stall",
                                "elapsed_seconds": now - start_monotonic,
                                "note": "worker process is alive but no progress has been observed",
                                "stdout_bytes": stdout_bytes,
                                "stderr_bytes": stderr_bytes,
                            }
                        )
                if (
                    stall_timeout_seconds
                    and suspected_stall_at is not None
                    and now - suspected_stall_at > grace_window_seconds
                    and now - last_progress_at > stall_timeout_seconds
                ):
                    process.kill()
                    stalled = True
                    break
                if process.poll() is not None:
                    break
                time.sleep(0.1)
        finally:
            process.wait()
            stdout_thread.join(timeout=1.0)
            stderr_thread.join(timeout=1.0)
            for event_queue in (stdout_queue, stderr_queue):
                while True:
                    try:
                        stream_name, chunk = event_queue.get_nowait()
                    except queue.Empty:
                        break
                    if stream_name == "stdout":
                        stdout_chunks.append(chunk)
                        stdout_bytes += len(chunk.encode("utf-8"))
                    else:
                        stderr_chunks.append(chunk)
                        stderr_bytes += len(chunk.encode("utf-8"))
        stdout_text = "".join(stdout_chunks)
        stderr_text = "".join(stderr_chunks)
        stdout_path.write_text(stdout_text, encoding="utf-8")
        stderr_path.write_text(stderr_text, encoding="utf-8")
        if output_message_path.exists():
            summary = output_message_path.read_text(encoding="utf-8").strip()
        else:
            summary = (stdout_text or stderr_text).strip()
        if stalled:
            status = "stalled"
            if not summary:
                summary = f"Worker stalled after {stall_timeout_seconds:.2f}s."
        else:
            status = "completed" if process.returncode == 0 else "failed"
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
            workspace_root=str(request.workspace_root),
            workspace_mode=request.workspace_mode,
            workspace_note=request.workspace_note,
            error="" if status == "completed" else stderr_text.strip() or f"stalled after {stall_timeout_seconds:.2f}s",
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
            str(request.workspace_root),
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
        f"Source repository root: {request.repo_root}",
        f"Workspace root: {request.workspace_root}",
        f"Workspace mode: {request.workspace_mode}",
        f"Task: {request.task}",
        f"Workflow: {request.workflow}",
        f"Run ID: {request.run_id}",
        f"Stage: {request.stage.stage_id}",
        f"Stage objective: {request.stage.objective}",
        f"Worker goal: {request.worker.goal}",
        f"Execution graph: {plan_preview}",
        f"One-shot candidate: {'yes' if request.execution_spec.one_shot_candidate else 'no'}",
        f"One-shot reason: {request.execution_spec.one_shot_reason or 'n/a'}",
        "",
        "Execution spec success criteria:",
        _format_scope(request.execution_spec.success_criteria, default="No explicit success criteria."),
        "",
        "Repository areas:",
        _format_scope(request.execution_spec.repo_areas, default="No repository areas identified."),
        "",
        "Planner notes:",
        _format_scope(request.execution_spec.planner_notes, default="No planner notes."),
        "",
        "Role contract:",
        role_contract.strip(),
        "",
        "Assigned work packages:",
        _format_packages(request.assigned_packages),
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
        "Latest validation results:",
        _format_scope(request.validation_summary, default="No validation has run yet."),
        "",
        "Prior handoff packets:",
        _format_handoffs(request.handoff_packets),
        "",
        f"Structured context path: {request.context_path}",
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


def _format_packages(packages: Sequence[WorkPackage]) -> str:
    if not packages:
        return "No assigned work packages."
    return "\n".join(
        "- {package_id}: objective={objective}; read_set={read_set}; write_set={write_set}; depends_on={depends_on}".format(
            package_id=package.package_id,
            objective=package.objective,
            read_set=list(package.read_set),
            write_set=list(package.write_set),
            depends_on=list(package.depends_on),
        )
        for package in packages
    )


def _format_handoffs(packets: Sequence[HandoffPacket]) -> str:
    if not packets:
        return "No upstream handoff packets."
    return "\n".join(
        "- {stage_id}: status={status}; summary={summary}; changed_files={changed_files}; commands_run={commands_run}; risks={risks}".format(
            stage_id=packet.stage_id,
            status=packet.status,
            summary=packet.summary,
            changed_files=list(packet.changed_files),
            commands_run=list(packet.commands_run),
            risks=list(packet.risks),
        )
        for packet in packets
    )


def _stream_reader(pipe, stream_name: str, event_queue) -> None:
    if pipe is None:
        return
    try:
        for line in iter(pipe.readline, ""):
            if not line:
                break
            event_queue.put((stream_name, line))
    finally:
        pipe.close()
