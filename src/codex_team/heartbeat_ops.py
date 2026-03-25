from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

from .retention import parse_iso8601, utcnow, utcnow_iso


def append_heartbeat(history_path: Path, payload: Dict[str, object]) -> None:
    with history_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


def update_heartbeat_state(
    current: Dict[str, object],
    payload: Dict[str, object],
    ts: str,
) -> Dict[str, object]:
    state = dict(current)
    state.update(payload)
    state["ts"] = ts
    kind = str(payload.get("kind", ""))
    if kind == "progress":
        state["last_progress_at"] = ts
        state["health_state"] = "running_progressing"
    elif kind == "liveness":
        state.setdefault("last_progress_at", "")
        state["last_liveness_at"] = ts
        if state.get("health_state") != "running_progressing":
            state["health_state"] = "running_alive_no_progress"
    elif kind == "suspected_stall":
        state["health_state"] = "suspected_stall"
        state["last_liveness_at"] = ts
    else:
        state.setdefault("last_liveness_at", ts)
    return state


def derive_health(
    snapshot: Dict[str, object],
    now_iso: str = "",
    final_status: str = "",
    retry_count: int = 0,
) -> Dict[str, object]:
    now_dt = parse_iso8601(now_iso) if now_iso else utcnow()
    last_progress_at = str(snapshot.get("last_progress_at", ""))
    last_liveness_at = str(snapshot.get("last_liveness_at", ""))
    progress_age = _age_seconds(last_progress_at, now_dt)
    liveness_age = _age_seconds(last_liveness_at, now_dt)
    health_state = str(snapshot.get("health_state", ""))
    if final_status == "completed":
        health_state = "completed"
    elif final_status == "failed":
        health_state = "failed"
    elif final_status == "stalled":
        health_state = "stalled"
    elif final_status == "retrying":
        health_state = "retrying"
    if not health_state:
        health_state = "running_alive_no_progress" if last_liveness_at else "unknown"
    return {
        "health_state": health_state,
        "last_progress_at": last_progress_at,
        "last_liveness_at": last_liveness_at,
        "progress_age_seconds": progress_age,
        "liveness_age_seconds": liveness_age,
        "retry_count": retry_count,
        "recovery_state": health_state,
    }


def load_latest_heartbeat(worker_dir: Path) -> Dict[str, object]:
    path = worker_dir / "heartbeat.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def heartbeat_now() -> str:
    return utcnow_iso()


def _age_seconds(ts: str, now_dt) -> float:
    if not ts:
        return -1.0
    return max((now_dt - parse_iso8601(ts)).total_seconds(), 0.0)
