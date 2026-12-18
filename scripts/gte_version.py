"""Versions from git, for scripts/version_numbering.py and instrument_version.py.

The scheme is sw-001's: the tag if HEAD is tagged, else <tag>_dev<hash>, else <hash>;
"_dirty" is added for staged, unstaged or untracked changes.
"""

import subprocess
from pathlib import Path


def git(repo_dir: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo_dir), *args], text=True, stderr=subprocess.DEVNULL
    ).strip()


def latest_tag(repo_dir: Path) -> str | None:
    try:
        return git(repo_dir, "describe", "--tags", "--abbrev=0")
    except subprocess.CalledProcessError:
        return None


def version(repo_dir: Path) -> str:
    """repo_dir's version, by the scheme above."""
    commit_hash = git(repo_dir, "rev-parse", "--short", "HEAD")
    tag = latest_tag(repo_dir)
    if tag is None:
        v = commit_hash
    else:
        n = int(git(repo_dir, "rev-list", "--count", f"{tag}..HEAD"))
        v = f"{tag}_dev{commit_hash}" if n > 0 else tag
    if git(repo_dir, "status", "--porcelain"):
        v += "_dirty"
    return v


def bcd(tag: str | None) -> int:
    """A tag's major.minor as USB bcdDevice, two BCD digits each (v1.2 -> 0x0102, v1.12
    -> 0x0112, which lsusb shows as 1.02 and 1.12), 0 with no tag (Release USB
    identity, issue #38)."""
    if tag is None:
        return 0
    nums = [int(p) for p in tag.lstrip("v").split("_")[0].split(".")[:2] if p.isdigit()]
    major, minor = (nums + [0, 0])[:2]
    major, minor = min(major, 99), min(minor, 99)
    return (major // 10 << 12) | (major % 10 << 8) | (minor // 10 << 4) | minor % 10
