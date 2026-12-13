"""Replay unpublished pending records through the updater."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import date
from pathlib import Path

from src.config import load_config
from src.git import GitOperations
from src.publication import PublicationRun, pending_directory
from src.update_log import _update

_LOG_NAME = re.compile(r"^(\d{4})\.(\d{2})\.(\d{2})\.md$")


def log_date_from_record(record: dict) -> date | None:
    """Return the daily-log date stored in a pending record's file name."""
    raw = record.get("log_file")
    if not raw:
        return None
    match = _LOG_NAME.match(Path(raw).name)
    if match is None:
        return None
    year, month, day = (int(part) for part in match.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None


def log_file_candidates(record: dict) -> list[Path]:
    """The recorded log file, plus the path month-rollover would move it to."""
    raw = record.get("log_file")
    if not raw:
        return []
    path = Path(raw)
    candidates = [path]
    match = _LOG_NAME.match(path.name)
    if match is not None:
        year, month, _day = match.groups()
        rolled = path.parent / year / month / path.name
        if rolled != path:
            candidates.append(rolled)
    return candidates


def content_already_present(record: dict) -> bool:
    """True when this commit's short SHA is already in its log file."""
    sha = str(record.get("sha") or "")
    if not sha:
        return False
    short = sha[:7]
    marker = f"({short})"
    for path in log_file_candidates(record):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if marker in text or sha in text:
            return True
    return False


_SKIP_DIRS = {
    ".git",
    ".pytest_cache",
    ".tox",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "htmlcov",
    "node_modules",
    "site-packages",
    "venv",
}


def _search_bases() -> list[Path]:
    """Configured roots plus the directories those roots live in."""
    config = load_config()
    bases: list[Path] = []
    seen: set[Path] = set()

    def add(path: Path | None) -> None:
        if path is None:
            return
        try:
            if not path.exists():
                return
            resolved = path.resolve()
        except OSError:
            return
        if resolved in seen:
            return
        seen.add(resolved)
        bases.append(resolved)

    for project in config.projects.values():
        if project.root is None:
            continue
        add(project.root)
        add(project.root.parent)
    if config.global_log_repo is not None:
        add(config.global_log_repo)
        add(config.global_log_repo.parent)
        add(config.global_log_repo.parent.parent)
    return bases


def _consider_git_repo(
    path: Path, repo_name: str, found: list[Path], seen: set[Path]
) -> None:
    if path.name != repo_name or not path.is_dir() or not (path / ".git").exists():
        return
    try:
        resolved = path.resolve()
    except OSError:
        return
    if resolved in seen:
        return
    seen.add(resolved)
    found.append(resolved)


def _shallow_candidates(repo_name: str) -> list[Path]:
    """The search base itself and checkouts directly inside it."""
    found: list[Path] = []
    seen: set[Path] = set()
    for base in _search_bases():
        _consider_git_repo(base, repo_name, found, seen)
        _consider_git_repo(base / repo_name, repo_name, found, seen)
        try:
            children = list(base.iterdir())
        except OSError:
            continue
        for child in children:
            if child.is_dir() and child.name == repo_name:
                _consider_git_repo(child, repo_name, found, seen)
    return found


def _deep_candidates(repo_name: str) -> list[Path]:
    """Checkouts nested a few levels under a search base.

    This reaches a repo such as ``~/git/firstmate/projects/<name>`` without
    scanning dependency directories.
    """
    found: list[Path] = []
    seen: set[Path] = set()

    def walk(base: Path, depth: int) -> None:
        _consider_git_repo(base, repo_name, found, seen)
        if depth <= 0:
            return
        try:
            children = list(base.iterdir())
        except OSError:
            return
        for child in children:
            if (
                not child.is_dir()
                or child.name in _SKIP_DIRS
                or child.name.startswith(".")
            ):
                continue
            walk(child, depth - 1)

    for base in _search_bases():
        walk(base, 3)
    return found


def commit_subject(repo: Path, sha: str) -> str | None:
    """Subject line of ``sha`` in ``repo``, using the scrubbed git environment."""
    git_ops = GitOperations(repo)
    try:
        result = git_ops._run_git(
            ["-C", str(repo), "log", "-1", "--format=%s", sha],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError:
        return None
    subject = result.stdout.strip()
    return subject or None


def find_source_repo(repo_name: str, sha: str) -> Path | None:
    """Find a checkout of ``repo_name`` near configured projects that contains ``sha``."""
    shallow = _shallow_candidates(repo_name)
    for candidate in shallow:
        if commit_subject(candidate, sha) is not None:
            return candidate
    already = set(shallow)
    for candidate in _deep_candidates(repo_name):
        if candidate in already:
            continue
        if commit_subject(candidate, sha) is not None:
            return candidate
    return None


def run_updater(
    repo_name: str,
    repo_path: Path,
    sha: str,
    message: str,
    log_date: date | None,
) -> int:
    """Re-run one source commit through the normal updater."""
    run = PublicationRun(repo_name, sha)
    return _update(repo_name, str(repo_path), sha, message, run, log_date=log_date)


def _replay_record(record: dict) -> bool:
    repo_name = record.get("repo")
    sha = record.get("sha")
    if (
        not isinstance(repo_name, str)
        or not isinstance(sha, str)
        or repo_name == "manual"
    ):
        print(f"Pending record cannot be replayed: repo={repo_name!r} sha={sha!r}")
        return False
    source = find_source_repo(repo_name, sha)
    if source is None:
        print(f"Could not find source repo {repo_name} containing {sha}")
        return False
    message = commit_subject(source, sha)
    if message is None:
        print(f"Could not read commit message for {sha} in {source}")
        return False
    status = run_updater(repo_name, source, sha, message, log_date_from_record(record))
    if status != 0:
        print(f"Updater failed for {repo_name} {sha} with exit status {status}")
        return False
    return True


def _pending_sort_key(path: Path) -> tuple[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        stamp = str(data.get("timestamp") or "") if isinstance(data, dict) else ""
    except (OSError, ValueError):
        stamp = ""
    return stamp, path.name


def replay_pending_queue(pending_dir: Path | None = None) -> int:
    """Replay each pending record. Return the number of records left in place."""
    directory = pending_dir or pending_directory()
    if not directory.is_dir():
        print(f"No pending directory at {directory}")
        return 0

    failures = 0
    for path in sorted(directory.glob("*.json"), key=_pending_sort_key):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"Skipping unreadable pending file {path.name}: {exc}")
            failures += 1
            continue
        if not isinstance(record, dict):
            print(f"Skipping malformed pending file {path.name}")
            failures += 1
            continue
        if content_already_present(record):
            path.unlink()
            print(f"Already in log, removed pending {path.name}")
            continue
        if not _replay_record(record):
            failures += 1
            print(f"Left pending {path.name}")
            continue
        path.unlink()
        print(f"Replayed and removed pending {path.name}")
    return failures


def main() -> None:
    """Entry point for ``python -m src.replay_pending``."""
    failures = replay_pending_queue()
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
