from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Dict, Iterable, Optional
from uuid import uuid4


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_state_root() -> Path:
    return Path.home() / ".codex-team" / "runs"


@dataclass(frozen=True)
class RunPaths:
    run_id: str
    root: Path
    plan_path: Path
    summary_path: Path
    events_path: Path
    workers_dir: Path


def create_run_paths(state_root: Path, repo_slug: str, workflow: str) -> RunPaths:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"run_{timestamp}_{repo_slug}_{workflow}_{uuid4().hex[:8]}"
    root = state_root / repo_slug / run_id
    workers_dir = root / "workers"
    workers_dir.mkdir(parents=True, exist_ok=False)
    return RunPaths(
        run_id=run_id,
        root=root,
        plan_path=root / "plan.json",
        summary_path=root / "summary.json",
        events_path=root / "events.jsonl",
        workers_dir=workers_dir,
    )


def write_json(path: Path, payload: Dict[str, object]) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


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

