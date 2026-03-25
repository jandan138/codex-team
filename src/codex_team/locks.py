from __future__ import annotations

import fcntl
from pathlib import Path


class FileLock:
    def __init__(self, path: Path, blocking: bool = True):
        self._path = path
        self._blocking = blocking
        self._handle = None

    def __enter__(self):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = self._path.open("a+", encoding="utf-8")
        flags = fcntl.LOCK_EX
        if not self._blocking:
            flags |= fcntl.LOCK_NB
        fcntl.flock(self._handle.fileno(), flags)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._handle is None:
            return
        fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
        self._handle.close()
        self._handle = None
