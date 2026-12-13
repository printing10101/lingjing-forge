"""
Version Information Module

Loads version from root VERSION file and provides runtime version info.
Version is sourced from project root VERSION file (single source of truth).
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from app.config.limits import GIT_COMMAND_TIMEOUT_SEC

logger = logging.getLogger(__name__)


def _get_project_root() -> Path:
    """Find project root by looking for VERSION file."""
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "VERSION").exists():
            return parent
    return current.parent.parent


def _load_version() -> str:
    """Load version string from VERSION file."""
    version_file = _get_project_root() / "VERSION"
    if version_file.exists():
        return version_file.read_text().strip()
    return "0.0.0"


def _read_git_head_fast(project_root: Path) -> str | None:
    """Fast-path read of short HEAD commit hash directly from .git without spawning git."""
    git_dir = project_root / ".git"
    if not git_dir.is_dir():
        return None
    try:
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref: "):
            ref_name = head[5:].strip()
            ref_file = git_dir / ref_name
            if ref_file.is_file():
                sha = ref_file.read_text(encoding="utf-8").strip()
                return sha[:7] if sha else None
            packed_refs = git_dir / "packed-refs"
            if packed_refs.is_file():
                for line in packed_refs.read_text(encoding="utf-8").splitlines():
                    if not line or line.startswith(("#", "^")):
                        continue
                    parts = line.split(" ", 1)
                    if len(parts) == 2 and parts[1].strip() == ref_name:
                        return parts[0][:7]
            return None
        if len(head) >= 7:
            return head[:7]
    except OSError:
        return None
    return None


def _get_commit_hash() -> str | None:
    """Get current git commit hash if available."""
    project_root = _get_project_root()
    fast_sha = _read_git_head_fast(project_root)
    if fast_sha:
        return fast_sha
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            cwd=project_root,
            timeout=GIT_COMMAND_TIMEOUT_SEC,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as git_err:
        # git 命令失败时不影响版本号加载（VERSION 文件已可用），记录以便排查
        logger.debug(
            "Failed to read git commit hash, continuing without it: %s",
            git_err,
            exc_info=True,
        )
    return None


VERSION = _load_version()
COMMIT = _get_commit_hash()


def get_version_info() -> dict:
    """Return version info as dictionary."""
    return {
        "version": VERSION,
        "commit": COMMIT or "unknown",
    }
