"""Tests for the git module."""

import subprocess
from unittest.mock import ANY, MagicMock, patch

from src.git import CommitParser, GitOperations
from src.git.git_operations import present_git_advice


def porcelain_z(*entries: str) -> bytes:
    """Build mock ``git status --porcelain -z`` bytes from ``XY path`` snippets."""
    parts: list[str] = []
    for entry in entries:
        entry = entry.strip()
        xy = entry[:2]
        rest = entry[2:].lstrip()
        if " -> " in rest:
            old_path, _, new_path = rest.partition(" -> ")
            parts.append(f"{xy} {new_path}\0{old_path}\0")
        else:
            parts.append(f"{xy} {rest}\0")
    return "".join(parts).encode()


# CommitParser tests
def test_commit_parser_is_valid_commit_sha_valid():
    """Test valid commit SHAs."""
    valid_shas = ["abc123", "def456789", "1234567890abcdef"]

    for sha in valid_shas:
        assert CommitParser.is_valid_commit_sha(sha) is True


def test_commit_parser_is_valid_commit_sha_invalid():
    """Test invalid commit SHAs."""
    invalid_shas = ["", "no-sha", "no-sha-merge", None]

    for sha in invalid_shas:
        assert CommitParser.is_valid_commit_sha(sha) is False


def test_commit_parser_parse_commit_entry_valid():
    """Test parsing valid commit entry."""
    entry = "- (abc1234) This is a commit message"
    sha, message = CommitParser.parse_commit_entry(entry)
    assert sha == "abc1234"
    assert message == "This is a commit message"


def test_commit_parser_parse_commit_entry_invalid():
    """Test parsing invalid commit entry."""
    invalid_entries = [
        "This is not a commit entry",
        "- Not a commit",
        "- (abc1234",  # Missing closing paren
    ]

    for entry in invalid_entries:
        sha, message = CommitParser.parse_commit_entry(entry)
        assert sha is None
        assert message is None


def test_commit_parser_should_skip_commit_invalid_sha():
    """Test skipping commits with invalid SHAs."""
    assert CommitParser.should_skip_commit("no-sha", "/tmp/repo", None) is True
    assert CommitParser.should_skip_commit("", "/tmp/repo", None) is True


def test_commit_parser_should_skip_commit_log_repo():
    """Test skipping commits from log repository itself."""
    # Same repository
    assert CommitParser.should_skip_commit("abc123", "/tmp/logs", "/tmp/logs") is True

    # Different repository
    assert CommitParser.should_skip_commit("abc123", "/tmp/repo", "/tmp/logs") is False


def test_commit_parser_should_skip_commit_valid():
    """Test not skipping valid commits."""
    assert CommitParser.should_skip_commit("abc123", "/tmp/repo", None) is False


# GitOperations tests
def test_git_operations_init(tmp_path):
    """Test GitOperations initialization."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)
    assert git_ops.repo_path == repo_path


@patch("subprocess.run")
def test_git_operations_has_changes_true(mock_run, tmp_path):
    """Test has_changes when changes exist."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    mock_run.return_value = MagicMock(stdout="M  file.txt")
    assert git_ops.has_changes() is True


@patch("subprocess.run")
def test_git_operations_has_changes_false(mock_run, tmp_path):
    """Test has_changes when no changes exist."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    mock_run.return_value = MagicMock(stdout="")
    assert git_ops.has_changes() is False


@patch("subprocess.run")
def test_git_operations_has_changes_error(mock_run, tmp_path):
    """Test has_changes when git command fails."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    mock_run.side_effect = subprocess.CalledProcessError(1, "git")
    assert git_ops.has_changes() is False


def test_git_operations_has_lock_files_true(tmp_path):
    """Test has_lock_files when lock files exist."""
    repo_path = tmp_path / "repo"
    git_dir = repo_path / ".git"
    git_dir.mkdir(parents=True)
    (git_dir / "index.lock").write_text("")

    git_ops = GitOperations(repo_path)
    assert git_ops.has_lock_files() is True


def test_git_operations_has_lock_files_false(tmp_path):
    """Test has_lock_files when no lock files exist."""
    repo_path = tmp_path / "repo"
    git_dir = repo_path / ".git"
    git_dir.mkdir(parents=True)

    git_ops = GitOperations(repo_path)
    assert git_ops.has_lock_files() is False


def test_git_operations_has_lock_files_no_git_dir(tmp_path):
    """Test has_lock_files when .git directory doesn't exist."""
    repo_path = tmp_path / "repo"
    repo_path.mkdir()

    git_ops = GitOperations(repo_path)
    assert git_ops.has_lock_files() is False


@patch("subprocess.run")
def test_git_operations_add_file_success(mock_run, tmp_path):
    """Test successful file addition."""
    repo_path = tmp_path / "repo"
    file_path = repo_path / "test.txt"
    file_path.parent.mkdir(parents=True)
    file_path.write_text("test")

    git_ops = GitOperations(repo_path)
    assert git_ops.add_file(file_path) is True
    mock_run.assert_called_once()


@patch("subprocess.run")
def test_git_operations_add_file_error(mock_run, tmp_path):
    """Test file addition error."""
    repo_path = tmp_path / "repo"
    file_path = repo_path / "test.txt"

    mock_run.side_effect = subprocess.CalledProcessError(1, "git")
    git_ops = GitOperations(repo_path)
    assert git_ops.add_file(file_path) is False


@patch("subprocess.run")
def test_git_operations_commit_success(mock_run, tmp_path):
    """Test successful commit."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    assert git_ops.commit("Test commit") is True
    mock_run.assert_called_once()


@patch("subprocess.run")
def test_git_operations_commit_error(mock_run, tmp_path):
    """Test commit error."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    mock_run.side_effect = subprocess.CalledProcessError(1, "git")
    assert git_ops.commit("Test commit") is False


@patch("subprocess.run")
def test_git_operations_push_success(mock_run, tmp_path):
    """Test successful push."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    assert git_ops.push() is True
    mock_run.assert_called_once()


@patch("subprocess.run")
def test_git_operations_push_error(mock_run, tmp_path):
    """Test push error."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    mock_run.side_effect = subprocess.CalledProcessError(1, "git")
    assert git_ops.push() is False


@patch("subprocess.run")
def test_git_operations_strips_inherited_worktree_git_env(
    mock_run, tmp_path, monkeypatch
):
    """Test that GIT_DIR/GIT_INDEX_FILE/etc. leaked from an outer git hook
    (e.g. a commit made inside a git worktree) don't override which repo a
    git command actually targets, since `-C` alone doesn't take precedence
    over an already-set GIT_DIR/GIT_INDEX_FILE.
    """
    monkeypatch.setenv("GIT_DIR", "/some/other/repo/.git/worktrees/wt")
    monkeypatch.setenv("GIT_INDEX_FILE", "/some/other/repo/.git/worktrees/wt/index")
    monkeypatch.setenv("GIT_WORK_TREE", "/some/other/repo")
    monkeypatch.setenv("GIT_COMMON_DIR", "/some/other/repo/.git")

    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    git_ops.push()

    env_used = mock_run.call_args.kwargs["env"]
    for leaked_var in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_COMMON_DIR"):
        assert leaked_var not in env_used


@patch("subprocess.run")
def test_git_operations_pull_success(mock_run, tmp_path):
    """Test a successful pull (including the no-op / already-up-to-date case)."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    assert git_ops.pull() is True
    mock_run.assert_called_once_with(
        ["git", "-C", str(repo_path), "pull", "--no-rebase"],
        env=ANY,
        check=True,
        capture_output=True,
        text=True,
    )


@patch("subprocess.run")
def test_git_operations_pull_no_remote(mock_run, tmp_path):
    """Test pull failing gracefully when there is no remote/offline."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    mock_run.side_effect = subprocess.CalledProcessError(
        1, "git pull", stderr="fatal: No remote repository specified."
    )

    with patch("builtins.print") as mock_print:
        result = git_ops.pull()

    assert result is False
    mock_print.assert_called_with(
        "Warning: Failed to pull changes: fatal: No remote repository specified."
    )
    mock_run.assert_called_once()


@patch("subprocess.run")
def test_pull_failure_labels_git_reset_advice_as_not_run(mock_run, tmp_path):
    """Git's suggested reset is logged as advice, not as a command we ran."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)
    advice = (
        "fatal: Cannot fast-forward your working tree.\n"
        "After making sure that you saved anything precious from\n"
        "$ git diff abc\n"
        "output, run\n"
        "$ git reset --hard\n"
        "to recover.\n"
    )
    mock_run.side_effect = subprocess.CalledProcessError(1, "git pull", stderr=advice)

    with patch("builtins.print") as mock_print:
        result = git_ops.pull()

    assert result is False
    printed = mock_print.call_args[0][0]
    assert "git advice (not run by captains-log): git reset --hard" in printed
    assert "$ git reset --hard" not in printed
    assert "git advice (not run by captains-log): git diff abc" in printed
    assert present_git_advice(advice).startswith("fatal: Cannot fast-forward")


@patch("subprocess.run")
def test_git_operations_pull_conflict_aborts_merge(mock_run, tmp_path):
    """A conflicting pull must abort the merge, never leave conflict markers."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    conflict_error = subprocess.CalledProcessError(1, "git pull")
    conflict_error.stdout = "Auto-merging 2026.08.07.md\n"
    conflict_error.stderr = "CONFLICT (content): Merge conflict in 2026.08.07.md\n"
    mock_run.side_effect = [
        conflict_error,
        MagicMock(),  # git merge --abort
    ]

    with patch("builtins.print") as mock_print:
        result = git_ops.pull()

    assert result is False
    assert mock_run.call_count == 2
    abort_call = mock_run.call_args_list[1][0][0]
    assert abort_call == ["git", "-C", str(repo_path), "merge", "--abort"]
    mock_print.assert_called_with(
        "Warning: Pull produced a merge conflict, aborted the merge. "
        "Resolve manually by running 'git pull' in the log repository."
    )


def test_git_operations_ensure_merge_driver_creates_gitattributes(tmp_path):
    """ensure_merge_driver adds the union merge attribute when it's missing."""
    repo_path = tmp_path / "repo"
    repo_path.mkdir()
    git_ops = GitOperations(repo_path)

    with patch.object(git_ops, "add_file", return_value=True) as mock_add_file:
        result = git_ops.ensure_merge_driver()

    assert result is True
    gitattributes = repo_path / ".gitattributes"
    assert gitattributes.read_text(encoding="utf-8") == "*.md merge=union\n"
    mock_add_file.assert_called_once_with(gitattributes)


def test_git_operations_ensure_merge_driver_already_present(tmp_path):
    """ensure_merge_driver is a no-op once the attribute is already there."""
    repo_path = tmp_path / "repo"
    repo_path.mkdir()
    (repo_path / ".gitattributes").write_text("*.md merge=union\n", encoding="utf-8")
    git_ops = GitOperations(repo_path)

    with patch.object(git_ops, "add_file") as mock_add_file:
        result = git_ops.ensure_merge_driver()

    assert result is False
    mock_add_file.assert_not_called()


def test_git_operations_ensure_merge_driver_preserves_existing_content(tmp_path):
    """ensure_merge_driver appends to, rather than clobbers, an existing file."""
    repo_path = tmp_path / "repo"
    repo_path.mkdir()
    (repo_path / ".gitattributes").write_text("*.png binary\n", encoding="utf-8")
    git_ops = GitOperations(repo_path)

    with patch.object(git_ops, "add_file", return_value=True):
        result = git_ops.ensure_merge_driver()

    assert result is True
    content = (repo_path / ".gitattributes").read_text(encoding="utf-8")
    assert content == "*.png binary\n*.md merge=union\n"


def test_git_operations_commit_and_push_retries_after_rejected_push(
    monkeypatch, tmp_path
):
    """A rejected push is retried (pull, then push again) before giving up."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    monkeypatch.setattr(git_ops, "has_lock_files", lambda: False)
    monkeypatch.setattr(git_ops, "ensure_merge_driver", lambda: False)
    monkeypatch.setattr(git_ops, "has_changes", lambda: True)
    monkeypatch.setattr(git_ops, "add_all", lambda: True)
    monkeypatch.setattr(git_ops, "commit", lambda msg: True)

    push_results = iter([False, True])
    pull_calls = []
    monkeypatch.setattr(git_ops, "push", lambda: next(push_results))
    monkeypatch.setattr(git_ops, "pull", lambda: pull_calls.append(1))

    result = git_ops.commit_and_push("Test commit")

    assert result is True
    assert len(pull_calls) == 1


def test_git_operations_commit_and_push_gives_up_after_max_retries(
    monkeypatch, tmp_path
):
    """Push keeps failing: give up after MAX_PUSH_RETRIES pull+push retries."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    monkeypatch.setattr(git_ops, "has_lock_files", lambda: False)
    monkeypatch.setattr(git_ops, "ensure_merge_driver", lambda: False)
    monkeypatch.setattr(git_ops, "has_changes", lambda: True)
    monkeypatch.setattr(git_ops, "add_all", lambda: True)
    monkeypatch.setattr(git_ops, "commit", lambda msg: True)
    monkeypatch.setattr(git_ops, "push", lambda: False)

    pull_calls = []
    monkeypatch.setattr(git_ops, "pull", lambda: pull_calls.append(1))

    with patch("builtins.print") as mock_print:
        result = git_ops.commit_and_push("Test commit")

    assert result is False
    assert len(pull_calls) == GitOperations.MAX_PUSH_RETRIES
    mock_print.assert_any_call("Warning: Failed to push changes")


@patch("subprocess.run")
def test_git_operations_commit_and_push_success(mock_run, tmp_path):
    """Test successful commit and push workflow."""
    repo_path = tmp_path / "repo"
    git_dir = repo_path / ".git"
    git_dir.mkdir(parents=True)

    file_path = repo_path / "test.txt"
    file_path.write_text("test")

    # Mock git operations: gitattributes bootstrap, status, add_all, commit, push
    mock_run.side_effect = [
        MagicMock(),  # git add .gitattributes (ensure_merge_driver)
        MagicMock(stdout="M  test.txt"),  # status - has changes
        MagicMock(),  # add_all
        MagicMock(),  # commit
        MagicMock(),  # push
    ]

    git_ops = GitOperations(repo_path)
    result = git_ops.commit_and_push("Test commit")

    assert result is True
    assert mock_run.call_count == 5


def test_git_operations_commit_and_push_lock_files(tmp_path):
    """Test commit and push with lock files present."""
    repo_path = tmp_path / "repo"
    git_dir = repo_path / ".git"
    git_dir.mkdir(parents=True)
    (git_dir / "index.lock").write_text("")

    git_ops = GitOperations(repo_path)
    with patch("builtins.print") as mock_print:
        result = git_ops.commit_and_push("Test commit")
        assert result is False
        assert "publication blocked" in mock_print.call_args.args[0]


@patch("subprocess.run")
def test_git_operations_commit_and_push_no_changes(mock_run, tmp_path):
    """Test commit and push when no changes exist."""
    repo_path = tmp_path / "repo"
    git_dir = repo_path / ".git"
    git_dir.mkdir(parents=True)

    # Mock git status to show no changes
    mock_run.return_value = MagicMock(stdout="")

    git_ops = GitOperations(repo_path)
    with patch("builtins.print") as mock_print:
        result = git_ops.commit_and_push("Test commit")
        assert result is True
        mock_print.assert_called_with("Successfully published log updates")


@patch("subprocess.run")
def test_git_operations_add_all_success(mock_run, tmp_path):
    """Test successful add_all operation with .md files."""
    repo_path = tmp_path / "repo"
    repo_path.mkdir()
    (repo_path / "test.md").write_text("x")
    (repo_path / "new.md").write_text("x")
    git_ops = GitOperations(repo_path)

    # Mock git status to return .md files
    mock_run.side_effect = [
        MagicMock(stdout=porcelain_z("M  test.md", "A  new.md")),  # status
        MagicMock(),  # add test.md
        MagicMock(),  # add new.md
    ]
    assert git_ops.add_all() is True
    assert mock_run.call_count == 3
    # Verify status was called first
    mock_run.assert_any_call(
        ["git", "-C", str(repo_path), "status", "--porcelain", "-z"],
        env=ANY,
        check=True,
        capture_output=True,
    )
    # Verify .md files were added individually
    add_calls = [call[0][0] for call in mock_run.call_args_list if "add" in call[0][0]]
    assert len(add_calls) == 2
    assert any("test.md" in call for call in add_calls)
    assert any("new.md" in call for call in add_calls)


@patch("subprocess.run")
def test_git_operations_add_all_error(mock_run, tmp_path):
    """Test add_all error handling."""
    repo_path = tmp_path / "repo"
    repo_path.mkdir()
    git_ops = GitOperations(repo_path)

    # Mock git status to fail
    mock_run.side_effect = subprocess.CalledProcessError(1, "git")
    assert git_ops.add_all() is False


@patch("subprocess.run")
def test_git_operations_add_all_single_file_uses_individual_add(mock_run, tmp_path):
    """add_all with a single .md path uses the individual-add branch."""
    repo_path = tmp_path / "repo"
    repo_path.mkdir()
    (repo_path / "test.md").write_text("x")
    git_ops = GitOperations(repo_path)

    # First call: status; second call: individual git add
    mock_run.side_effect = [
        MagicMock(stdout=porcelain_z("M  test.md")),
        MagicMock(),  # git add test.md
    ]

    assert git_ops.add_all() is True
    assert mock_run.call_count == 2
    # Second call should be git add with single path
    add_call_args = mock_run.call_args_list[1][0][0]
    assert add_call_args[0:4] == ["git", "-C", str(repo_path), "add"]
    assert "test.md" in add_call_args


@patch("subprocess.run")
def test_git_operations_commit_and_push_uses_add_all(mock_run, tmp_path):
    """Test that commit_and_push uses add_all() which filters to .md files."""
    repo_path = tmp_path / "repo"
    git_dir = repo_path / ".git"
    git_dir.mkdir(parents=True)

    # Create .md files to test add_all
    file1 = repo_path / "test1.md"
    file2 = repo_path / "test2.md"
    file1.write_text("test1")
    file2.write_text("test2")

    # Mock git operations: gitattributes bootstrap, status (for has_changes),
    # status (for add_all), batch add files, commit, push
    mock_run.side_effect = [
        MagicMock(),  # git add .gitattributes (ensure_merge_driver)
        MagicMock(stdout="M  test1.md\nM  test2.md"),  # status - has changes
        MagicMock(stdout=porcelain_z("M  test1.md", "M  test2.md")),  # add_all status
        MagicMock(),  # add test1.md
        MagicMock(),  # add test2.md
        MagicMock(),  # commit
        MagicMock(),  # push
    ]

    git_ops = GitOperations(repo_path)
    result = git_ops.commit_and_push("Test commit")

    assert result is True
    assert mock_run.call_count == 7

    add_calls = [call[0][0] for call in mock_run.call_args_list if "add" in call[0][0]]
    assert len(add_calls) == 3
    md_paths = [
        arg
        for call in add_calls
        for arg in call
        if isinstance(arg, str) and arg.endswith(".md")
    ]
    assert "test1.md" in md_paths and "test2.md" in md_paths


@patch("subprocess.run")
def test_git_operations_commit_and_push_add_all_failure(mock_run, tmp_path):
    """Test commit_and_push when add_all fails."""
    repo_path = tmp_path / "repo"
    git_dir = repo_path / ".git"
    git_dir.mkdir(parents=True)
    (repo_path / "test.md").write_text("x")

    # Mock git operations: gitattributes bootstrap, status succeeds (for
    # has_changes), status succeeds (for add_all), add fails
    mock_run.side_effect = [
        MagicMock(),  # git add .gitattributes (ensure_merge_driver)
        MagicMock(stdout="M  test.md"),  # status - has changes
        MagicMock(stdout=porcelain_z("M  test.md")),  # add_all status
        subprocess.CalledProcessError(1, "git add"),  # add fails
    ]

    git_ops = GitOperations(repo_path)
    with patch("builtins.print") as mock_print:
        result = git_ops.commit_and_push("Test commit")
        assert result is False
        mock_print.assert_called_with("Warning: Failed to add files to git")


def test_git_operations_commit_and_push_add_all_returns_false(monkeypatch, tmp_path):
    """commit_and_push prints warning when add_all() returns False."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    monkeypatch.setattr(git_ops, "has_lock_files", lambda: False)
    monkeypatch.setattr(git_ops, "has_changes", lambda: True)
    monkeypatch.setattr(git_ops, "add_all", lambda: False)
    monkeypatch.setattr(git_ops, "commit", lambda msg: True)
    monkeypatch.setattr(git_ops, "push", lambda: True)

    with patch("builtins.print") as mock_print:
        result = git_ops.commit_and_push("Test commit")

    assert result is False
    mock_print.assert_any_call("Warning: Failed to add files to git")


def test_git_operations_commit_and_push_commit_failure(monkeypatch, tmp_path):
    """commit_and_push prints warning when commit() fails."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    monkeypatch.setattr(git_ops, "has_lock_files", lambda: False)
    monkeypatch.setattr(git_ops, "has_changes", lambda: True)
    monkeypatch.setattr(git_ops, "add_all", lambda: True)
    monkeypatch.setattr(git_ops, "commit", lambda msg: False)
    monkeypatch.setattr(git_ops, "push", lambda: True)

    with patch("builtins.print") as mock_print:
        result = git_ops.commit_and_push("Test commit")

    assert result is False
    mock_print.assert_any_call("Warning: Failed to commit changes")


def test_git_operations_commit_and_push_push_failure(monkeypatch, tmp_path):
    """commit_and_push prints warning when push() fails."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    monkeypatch.setattr(git_ops, "has_lock_files", lambda: False)
    monkeypatch.setattr(git_ops, "has_changes", lambda: True)
    monkeypatch.setattr(git_ops, "add_all", lambda: True)
    monkeypatch.setattr(git_ops, "commit", lambda msg: True)
    monkeypatch.setattr(git_ops, "push", lambda: False)
    monkeypatch.setattr(git_ops, "pull", lambda: True)

    with patch("builtins.print") as mock_print:
        result = git_ops.commit_and_push("Test commit")

    assert result is False
    mock_print.assert_any_call("Warning: Failed to push changes")


def test_git_operations_commit_and_push_unexpected_exception(monkeypatch, tmp_path):
    """commit_and_push catches unexpected exceptions and returns False."""
    repo_path = tmp_path / "repo"
    git_ops = GitOperations(repo_path)

    monkeypatch.setattr(git_ops, "has_lock_files", lambda: False)
    monkeypatch.setattr(git_ops, "has_changes", lambda: True)

    def boom():
        raise RuntimeError("boom")

    monkeypatch.setattr(git_ops, "add_all", boom)
    monkeypatch.setattr(git_ops, "commit", lambda msg: True)
    monkeypatch.setattr(git_ops, "push", lambda: True)

    with patch("builtins.print") as mock_print:
        result = git_ops.commit_and_push("Test commit")

    assert result is False
    # Should log unexpected error
    printed = " ".join(str(call[0][0]) for call in mock_print.call_args_list)
    assert "Unexpected error during git operations" in printed


@patch("subprocess.run")
def test_git_operations_add_all_filters_non_md_files(mock_run, tmp_path):
    """Test that add_all only adds .md files and filters out other files."""
    repo_path = tmp_path / "repo"
    repo_path.mkdir()
    (repo_path / "test.md").write_text("x")
    (repo_path / "readme.md").write_text("x")
    git_ops = GitOperations(repo_path)
    mock_run.side_effect = [
        MagicMock(
            stdout=porcelain_z(
                "M  test.md", "M  config.txt", "A  readme.md", "?? script.py"
            )
        ),
        MagicMock(),  # add test.md
        MagicMock(),  # add readme.md
    ]
    assert git_ops.add_all() is True
    assert mock_run.call_count == 3

    add_calls = [call[0][0] for call in mock_run.call_args_list if "add" in call[0][0]]
    assert len(add_calls) == 2
    md_paths = [
        arg
        for call in add_calls
        for arg in call
        if isinstance(arg, str) and arg.endswith(".md")
    ]
    assert "test.md" in md_paths and "readme.md" in md_paths
    assert "config.txt" not in md_paths and "script.py" not in md_paths


@patch("subprocess.run")
def test_git_operations_add_all_includes_directories_with_md_files(mock_run, tmp_path):
    """Test that add_all includes directories containing .md files."""
    repo_path = tmp_path / "repo"
    repo_path.mkdir()
    (repo_path / "2024").mkdir()
    (repo_path / "2024" / "01").mkdir()
    (repo_path / "2024" / "01" / "2024.01.15.md").write_text("# Log")

    git_ops = GitOperations(repo_path)

    # Mock git status showing new directory with .md file
    # The code will add the file and all parent directories (2024/01 and 2024) in a batch
    mock_run.side_effect = [
        MagicMock(stdout=porcelain_z("?? 2024/01/2024.01.15.md")),
        MagicMock(),  # add file
        MagicMock(),  # add 2024/01
        MagicMock(),  # add 2024
    ]
    assert git_ops.add_all() is True

    add_calls = [call[0][0] for call in mock_run.call_args_list if "add" in call[0][0]]
    assert len(add_calls) == 3
    added_paths = [call[-1] for call in add_calls]
    assert "2024/01/2024.01.15.md" in added_paths
    assert "2024/01" in added_paths
    assert "2024" in added_paths


@patch("subprocess.run")
def test_git_operations_add_all_parses_porcelain_paths_correctly(mock_run, tmp_path):
    """Test that add_all correctly parses status lines with leading space."""
    repo_path = tmp_path / "repo"
    repo_path.mkdir()
    (repo_path / "captains-log").mkdir()
    (repo_path / "captains-log" / "2026.03.09.md").write_text("x")
    git_ops = GitOperations(repo_path)
    mock_run.side_effect = [
        MagicMock(stdout=porcelain_z(" M captains-log/2026.03.09.md")),
        MagicMock(),  # add file
        MagicMock(),  # add captains-log
    ]

    assert git_ops.add_all() is True
    assert mock_run.call_count == 3

    add_calls = [call[0][0] for call in mock_run.call_args_list if "add" in call[0][0]]
    added = [arg for call in add_calls for arg in call if isinstance(arg, str)]
    assert "captains-log/2026.03.09.md" in added
    assert "captains-log" in added


@patch("subprocess.run")
def test_git_operations_add_all_handles_file_moves(mock_run, tmp_path):
    """Test that add_all handles file moves (renames) correctly."""
    repo_path = tmp_path / "repo"
    repo_path.mkdir()
    (repo_path / "2024").mkdir()
    (repo_path / "2024" / "01").mkdir(parents=True)
    (repo_path / "2024" / "01" / "2024.01.15.md").write_text("x")
    git_ops = GitOperations(repo_path)
    # The code will add old path, new path, and parent directories in a batch
    mock_run.side_effect = [
        MagicMock(stdout=porcelain_z("R  2024/01/2024.01.15.md -> 2024.01.15.md")),
        MagicMock(),  # add destination
        MagicMock(),  # add 2024/01
        MagicMock(),  # add 2024
    ]
    assert git_ops.add_all() is True

    add_calls = [call[0][0] for call in mock_run.call_args_list if "add" in call[0][0]]
    added = [arg for call in add_calls for arg in call if isinstance(arg, str)]
    assert "2024/01/2024.01.15.md" in added
    assert "2024.01.15.md" not in added
