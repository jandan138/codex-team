from __future__ import annotations


def stall_grace_window_seconds(heartbeat_interval_seconds: float) -> float:
    if heartbeat_interval_seconds <= 0:
        return 0.1
    return min(max(heartbeat_interval_seconds * 2.0, 0.1), 10.0)


def should_retry_worker(
    status: str,
    workspace_mode: str,
    retry_count: int,
    max_retry_count: int,
) -> bool:
    return (
        status == "stalled"
        and workspace_mode == "worktree"
        and retry_count < max_retry_count
    )
