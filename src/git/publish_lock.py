"""Exclusive publication lock for one log repository.

The post-commit hook starts one background updater per commit. Those
processes must not pull, save, and push the same log repo at once.
The hook process itself does not take this lock.
"""

from __future__ import annotations

import fcntl
import hashlib
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


def _lock_file(repo_path: Path) -> Path:
    lock_dir = Path.home() / ".captains-log" / "locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(str(repo_path.resolve()).encode()).hexdigest()
    return lock_dir / f"{digest}.lock"


@contextmanager
def publish_lock(repo_path: Path | None) -> Iterator[None]:
    """Block until this process may publish ``repo_path``.

    A local-only log (no git repository) has nothing to serialize.
    ``flock`` is released when the holder exits, including on crash.
    """
    if repo_path is None:
        yield
        return

    with open(_lock_file(repo_path), "a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def hold_until_released(repo_path: Path, entered: Path, release: Path) -> None:
    """Take the publish lock, record entry, and wait until ``release`` exists."""
    with publish_lock(repo_path):
        entered.write_text("entered\n", encoding="utf-8")
        while not release.exists():
            time.sleep(0.02)
