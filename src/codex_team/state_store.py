from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional
from uuid import uuid4


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_state_root() -> Path:
    return Path.home() / ".codex-team" / "runs"


def build_run_id(repo_slug: str, workflow: str) -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"run_{timestamp}_{repo_slug}_{workflow}_{uuid4().hex[:8]}"


def build_run_root(state_root: Path, repo_slug: str, run_id: str) -> Path:
    return state_root / repo_slug / run_id


@dataclass(frozen=True)
class RunPaths:
    run_id: str
    root: Path
    plan_path: Path
    summary_path: Path
    events_path: Path
    workers_dir: Path
    worktrees_dir: Path
    handoff_dir: Path


def create_run_paths(
    state_root: Path,
    repo_slug: str,
    workflow: str,
    run_id: Optional[str] = None,
    reuse_existing: bool = False,
) -> RunPaths:
    run_id = run_id or build_run_id(repo_slug, workflow)
    root = build_run_root(state_root, repo_slug, run_id)
    workers_dir = root / "workers"
    worktrees_dir = root / "worktrees"
    handoff_dir = root / "handoff"
    if reuse_existing and root.exists():
        workers_dir.mkdir(parents=True, exist_ok=True)
        worktrees_dir.mkdir(parents=True, exist_ok=True)
        handoff_dir.mkdir(parents=True, exist_ok=True)
    else:
        workers_dir.mkdir(parents=True, exist_ok=False)
        worktrees_dir.mkdir(parents=True, exist_ok=False)
        handoff_dir.mkdir(parents=True, exist_ok=False)
    return RunPaths(
        run_id=run_id,
        root=root,
        plan_path=root / "plan.json",
        summary_path=root / "summary.json",
        events_path=root / "events.jsonl",
        workers_dir=workers_dir,
        worktrees_dir=worktrees_dir,
        handoff_dir=handoff_dir,
    )


def write_json(path: Path, payload: Dict[str, object]) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_json(path: Path) -> Dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def normalize_summary(payload: Dict[str, object]) -> Dict[str, object]:
    payload.setdefault("created_at", "")
    payload.setdefault("started_at", "")
    payload.setdefault("ended_at", "")
    payload.setdefault("finalized_at", "")
    payload.setdefault("cleanup_status", "")
    payload.setdefault("retention_class", "")
    payload.setdefault("retention_until", "")
    payload.setdefault("gc_eligible", False)
    payload.setdefault("job_id", "")
    payload.setdefault("supervisor_started_at", "")
    payload.setdefault("supervisor_exited_at", "")
    payload.setdefault("one_shot_candidate", False)
    payload.setdefault("one_shot_reason", "")
    payload.setdefault("validation_required", False)
    payload.setdefault("validation_status", "not_required")
    payload.setdefault("validation_last_stage", "")
    payload.setdefault("validation_results_path", "")
    payload.setdefault("validation_plan_path", "")
    payload.setdefault("validation_log_path", "")
    return payload


def append_event(path: Path, event_type: str, payload: Optional[Dict[str, object]] = None) -> None:
    record = {
        "ts": _utcnow(),
        "type": event_type,
        "payload": payload or {},
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def write_worker_record(path: Path, payload: Dict[str, object]) -> None:
    write_json(path, payload)


def read_events(path: Path) -> List[Dict[str, object]]:
    if not path.exists():
        return []
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        records.append(json.loads(line))
    return records


def find_run_dir(state_root: Path, run_id: str) -> Optional[Path]:
    for repo_dir in sorted(state_root.glob("*")):
        candidate = repo_dir / run_id
        if candidate.exists():
            return candidate
    return None


def find_latest_run_dir(state_root: Path, repo_slug: str) -> Optional[Path]:
    repo_dir = state_root / repo_slug
    if not repo_dir.exists():
        return None
    candidates = [path for path in repo_dir.iterdir() if path.is_dir()]
    if not candidates:
        return None
    return sorted(candidates, key=lambda path: path.name)[-1]


def load_run_summary(run_dir: Path) -> Dict[str, object]:
    return normalize_summary(read_json(run_dir / "summary.json"))


def load_run_plan_record(run_dir: Path) -> Dict[str, object]:
    return read_json(run_dir / "plan.json")


def list_run_dirs(state_root: Path, repo_slug: Optional[str] = None) -> List[Path]:
    if repo_slug is not None:
        repo_dir = state_root / repo_slug
        if not repo_dir.exists():
            return []
        return sorted(path for path in repo_dir.iterdir() if path.is_dir())
    run_dirs: List[Path] = []
    for repo_dir in sorted(path for path in state_root.iterdir() if path.is_dir()):
        if repo_dir.name == "daemon":
            continue
        run_dirs.extend(sorted(path for path in repo_dir.iterdir() if path.is_dir()))
    return run_dirs
