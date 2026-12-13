"""Replay of pending records skips commits already in the log."""

import json
import subprocess
from datetime import date
from pathlib import Path

from tests.conftest import disable_git_hooks


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _source_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "widget"
    repo.mkdir()
    subprocess.run(
        ["git", "init", "--initial-branch=main", str(repo)],
        check=True,
        capture_output=True,
        text=True,
    )
    disable_git_hooks(repo)
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "commit", "--allow-empty", "-m", "Add widget note")
    return repo, _git(repo, "rev-parse", "HEAD")


def _configure(root: Path) -> None:
    config = Path.home() / ".captains-log" / "config.yml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(f"projects:\n  demo: {root}\n", encoding="utf-8")


def _pending(log_file: Path, sha: str) -> Path:
    pending = Path.home() / ".captains-log" / "pending"
    pending.mkdir(parents=True, exist_ok=True)
    path = pending / "old.json"
    path.write_text(
        json.dumps(
            {
                "run": "old",
                "repo": "widget",
                "sha": sha,
                "log_file": str(log_file),
                "saved_locally": False,
                "timestamp": "2026-11-06T12:00:00+00:00",
                "stage": "project",
                "exit_status": "running",
            }
        ),
        encoding="utf-8",
    )
    return path


def test_replay_removes_pending_when_commit_is_already_logged(tmp_path, monkeypatch):
    """A pending record whose commit is already in the log is not replayed."""
    repo, sha = _source_repo(tmp_path)
    _configure(repo.parent)
    log_file = tmp_path / "logs" / "2026.11.06.md"
    log_file.parent.mkdir()
    log_file.write_text(
        f"# What I did\n\n## widget\n\n- ({sha[:7]}) Add widget note\n",
        encoding="utf-8",
    )
    record = _pending(log_file, sha)
    calls = []
    monkeypatch.setattr(
        "src.replay_pending.run_updater",
        lambda *args: calls.append(args) or 0,
    )

    from src.replay_pending import replay_pending_queue

    failures = replay_pending_queue(record.parent)

    assert failures == 0
    assert calls == []
    assert not record.exists()


def test_replay_runs_a_missing_commit_through_the_updater(tmp_path, monkeypatch):
    """A missing commit is sent to the updater for its original log date."""
    repo, sha = _source_repo(tmp_path)
    _configure(repo.parent)
    log_file = tmp_path / "logs" / "2026.11.06.md"
    log_file.parent.mkdir()
    log_file.write_text("# What I did\n", encoding="utf-8")
    record = _pending(log_file, sha)
    captured = {}

    def fake_run(repo_name, repo_path, commit_sha, message, log_date):
        captured["args"] = (repo_name, repo_path, commit_sha, message, log_date)
        return 0

    monkeypatch.setattr("src.replay_pending.run_updater", fake_run)
    from src.replay_pending import replay_pending_queue

    failures = replay_pending_queue(record.parent)

    assert failures == 0
    assert not record.exists()
    assert captured["args"] == (
        "widget",
        repo.resolve(),
        sha,
        "Add widget note",
        date(2026, 11, 6),
    )


def test_replay_keeps_pending_when_the_updater_fails(tmp_path, monkeypatch):
    """A failed updater leaves the pending file in place."""
    repo, sha = _source_repo(tmp_path)
    _configure(repo.parent)
    log_file = tmp_path / "logs" / "2026.11.06.md"
    log_file.parent.mkdir()
    log_file.write_text("# What I did\n", encoding="utf-8")
    record = _pending(log_file, sha)
    monkeypatch.setattr("src.replay_pending.run_updater", lambda *_args, **_kwargs: 1)
    from src.replay_pending import replay_pending_queue

    failures = replay_pending_queue(record.parent)

    assert failures == 1
    assert record.is_file()


def test_replay_finds_a_repo_beside_the_configured_root(tmp_path, monkeypatch):
    """A checkout next to a configured project root is still the source repo."""
    git_root = tmp_path / "git"
    git_root.mkdir()
    repo, sha = _source_repo(git_root)
    umbrella = git_root / "tripper"
    umbrella.mkdir()
    _configure(umbrella)
    log_file = tmp_path / "logs" / "2026.11.06.md"
    log_file.parent.mkdir()
    log_file.write_text("# What I did\n", encoding="utf-8")
    record = _pending(log_file, sha)
    captured = {}

    def fake_run(repo_name, repo_path, commit_sha, message, log_date):
        captured["path"] = repo_path
        return 0

    monkeypatch.setattr("src.replay_pending.run_updater", fake_run)
    from src.replay_pending import replay_pending_queue

    failures = replay_pending_queue(record.parent)

    assert failures == 0
    assert captured["path"] == repo.resolve()


def test_replay_finds_a_repo_nested_under_the_projects_parent(tmp_path, monkeypatch):
    """A checkout several levels under the projects directory is still found."""
    projects = tmp_path / "git" / "firstmate" / "projects"
    projects.mkdir(parents=True)
    repo, sha = _source_repo(projects)
    umbrella = tmp_path / "git" / "tripper"
    umbrella.mkdir()
    _configure(umbrella)
    log_file = tmp_path / "logs" / "2026.11.06.md"
    log_file.parent.mkdir()
    log_file.write_text("# What I did\n", encoding="utf-8")
    record = _pending(log_file, sha)
    captured = {}

    def fake_run(repo_name, repo_path, commit_sha, message, log_date):
        captured["path"] = repo_path
        return 0

    monkeypatch.setattr("src.replay_pending.run_updater", fake_run)
    from src.replay_pending import replay_pending_queue

    failures = replay_pending_queue(record.parent)

    assert failures == 0
    assert captured["path"] == repo.resolve()


def test_replay_treats_a_month_rolled_log_as_the_same_file(tmp_path, monkeypatch):
    """A commit stored under year/month is already present."""
    repo, sha = _source_repo(tmp_path)
    _configure(repo.parent)
    recorded = tmp_path / "logs" / "2026.11.06.md"
    rolled = recorded.parent / "2026" / "11" / recorded.name
    rolled.parent.mkdir(parents=True)
    rolled.write_text(f"- ({sha[:7]}) Add widget note\n", encoding="utf-8")
    record = _pending(recorded, sha)
    calls = []
    monkeypatch.setattr(
        "src.replay_pending.run_updater",
        lambda *args: calls.append(args) or 0,
    )
    from src.replay_pending import replay_pending_queue

    failures = replay_pending_queue(record.parent)

    assert failures == 0
    assert calls == []
    assert not record.exists()
