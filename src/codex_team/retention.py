from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict


TERMINAL_RUN_STATUSES = {"completed", "failed", "stalled", "cancelled", "abandoned"}
PROTECTED_RUNS_PER_REPO = 20
RETENTION_DAYS: Dict[str, int] = {
    "completed": 7,
    "failed": 14,
    "stalled": 14,
    "replan_required": 14,
    "merge_pending": 14,
    "pinned": 36500,
    "cancelled": 7,
    "abandoned": 14,
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def utcnow_iso() -> str:
    return utcnow().isoformat()


def parse_iso8601(value: str) -> datetime:
    if not value:
        return utcnow()
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return utcnow()


def is_terminal_status(status: str) -> bool:
    return status in TERMINAL_RUN_STATUSES


def classify_retention_class(summary: Dict[str, object], merge_pending: bool) -> str:
    if summary.get("retention_class") == "pinned":
        return "pinned"
    status = str(summary.get("status", ""))
    if merge_pending:
        return "merge_pending"
    if status == "stalled":
        return "stalled"
    if status == "failed":
        return "failed"
    if status == "cancelled":
        return "cancelled"
    if status == "abandoned":
        return "abandoned"
    if summary.get("replan_required"):
        return "replan_required"
    return "completed"


def retention_until_iso(retention_class: str, anchor_iso: str = "") -> str:
    anchor = parse_iso8601(anchor_iso) if anchor_iso else utcnow()
    days = RETENTION_DAYS.get(retention_class, 7)
    return (anchor + timedelta(days=days)).isoformat()


def is_expired(retention_until: str, now: datetime | None = None) -> bool:
    now = now or utcnow()
    if not retention_until:
        return False
    return parse_iso8601(retention_until) <= now
