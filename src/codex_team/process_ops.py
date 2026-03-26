from __future__ import annotations

import os
import signal


def is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    proc_stat = f"/proc/{pid}/stat"
    try:
        stat_text = open(proc_stat, "r", encoding="utf-8").read()
    except OSError:
        stat_text = ""
    if stat_text:
        parts = stat_text.split()
        if len(parts) >= 3 and parts[2] == "Z":
            return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def terminate_pid(pid: int) -> bool:
    if not is_pid_alive(pid):
        return False
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    return True


def kill_pid(pid: int) -> bool:
    if not is_pid_alive(pid):
        return False
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        return False
    return True
