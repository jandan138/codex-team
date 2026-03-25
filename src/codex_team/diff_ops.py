from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
from typing import Dict, Iterable, List, Tuple


_HUNK_RE = re.compile(
    r"^@@ -(?P<old_start>\d+)(?:,(?P<old_count>\d+))? \+(?P<new_start>\d+)(?:,(?P<new_count>\d+))? @@(?P<header>.*)$"
)


@dataclass(frozen=True)
class DiffHunk:
    path: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    header: str = ""

    def to_dict(self) -> Dict[str, object]:
        return {
            "path": self.path,
            "old_start": self.old_start,
            "old_count": self.old_count,
            "new_start": self.new_start,
            "new_count": self.new_count,
            "header": self.header,
        }


@dataclass(frozen=True)
class PatchMetadata:
    changed_files: Tuple[str, ...]
    changed_hunks: Dict[str, Tuple[DiffHunk, ...]]
    has_binary_changes: bool
    has_rename_changes: bool
    has_delete_changes: bool

    def to_dict(self) -> Dict[str, object]:
        return {
            "changed_files": list(self.changed_files),
            "changed_hunks": {
                path: [hunk.to_dict() for hunk in hunks]
                for path, hunks in self.changed_hunks.items()
            },
            "has_binary_changes": self.has_binary_changes,
            "has_rename_changes": self.has_rename_changes,
            "has_delete_changes": self.has_delete_changes,
        }


def stable_patch_id(patch_text: str) -> str:
    if not patch_text.strip():
        return ""
    return hashlib.sha256(patch_text.encode("utf-8")).hexdigest()


def summarize_patch(patch_text: str) -> PatchMetadata:
    changed_files: List[str] = []
    changed_hunks: Dict[str, List[DiffHunk]] = {}
    current_path = ""
    has_binary_changes = False
    has_rename_changes = False
    has_delete_changes = False

    for raw_line in patch_text.splitlines():
        line = raw_line.rstrip("\n")
        if line.startswith("diff --git "):
            current_path = _parse_diff_git_path(line)
            if current_path and current_path not in changed_files:
                changed_files.append(current_path)
            continue
        if line.startswith("rename from ") or line.startswith("rename to "):
            has_rename_changes = True
            continue
        if line.startswith("deleted file mode "):
            has_delete_changes = True
            continue
        if line.startswith("Binary files ") or line.startswith("GIT binary patch"):
            has_binary_changes = True
            continue
        if line.startswith("+++ "):
            current_path = _normalize_patch_path(line[4:].strip(), fallback=current_path)
            if current_path and current_path not in changed_files:
                changed_files.append(current_path)
            continue
        match = _HUNK_RE.match(line)
        if not match or not current_path:
            continue
        changed_hunks.setdefault(current_path, []).append(
            DiffHunk(
                path=current_path,
                old_start=int(match.group("old_start")),
                old_count=int(match.group("old_count") or "1"),
                new_start=int(match.group("new_start")),
                new_count=int(match.group("new_count") or "1"),
                header=match.group("header").strip(),
            )
        )

    return PatchMetadata(
        changed_files=tuple(changed_files),
        changed_hunks={path: tuple(hunks) for path, hunks in changed_hunks.items()},
        has_binary_changes=has_binary_changes,
        has_rename_changes=has_rename_changes,
        has_delete_changes=has_delete_changes,
    )


def hunks_overlap(left: DiffHunk, right: DiffHunk) -> bool:
    if left.path != right.path:
        return False
    left_start, left_end = _normalize_line_range(left.new_start, left.new_count)
    right_start, right_end = _normalize_line_range(right.new_start, right.new_count)
    return not (left_end < right_start or right_end < left_start)


def overlap_pairs(
    left_hunks: Iterable[DiffHunk],
    right_hunks: Iterable[DiffHunk],
) -> List[Tuple[DiffHunk, DiffHunk]]:
    pairs: List[Tuple[DiffHunk, DiffHunk]] = []
    for left in left_hunks:
        for right in right_hunks:
            if hunks_overlap(left, right):
                pairs.append((left, right))
    return pairs


def _normalize_line_range(start: int, count: int) -> Tuple[int, int]:
    if count <= 0:
        return start, start
    return start, start + count - 1


def _parse_diff_git_path(line: str) -> str:
    parts = line.split()
    if len(parts) < 4:
        return ""
    return _normalize_patch_path(parts[3], fallback="")


def _normalize_patch_path(raw_path: str, fallback: str) -> str:
    if raw_path in {"/dev/null", ""}:
        return fallback
    if raw_path.startswith("a/") or raw_path.startswith("b/"):
        return raw_path[2:]
    return raw_path
