from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re


@dataclass(frozen=True)
class ProfileResolution:
    repo_root: Path
    repo_slug: str
    profile_name: str
    profile_path: Path
    default_profile_path: Path


def _slugify(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    value = re.sub(r"-+", "-", value).strip("-")
    return value or "default"


def _profiles_root() -> Path:
    return Path(__file__).resolve().parents[2] / "profiles"


def resolve_profile(repo: str | Path) -> ProfileResolution:
    repo_root = Path(repo).resolve()
    repo_slug = _slugify(repo_root.name)
    profiles_root = _profiles_root()
    default_profile = profiles_root / "default" / ".codex"
    candidate = profiles_root / repo_slug / ".codex"
    if candidate.exists():
        profile_name = repo_slug
        profile_path = candidate
    else:
        profile_name = "default"
        profile_path = default_profile
    return ProfileResolution(
        repo_root=repo_root,
        repo_slug=repo_slug,
        profile_name=profile_name,
        profile_path=profile_path,
        default_profile_path=default_profile,
    )

