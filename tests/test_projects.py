"""Tests for the projects module."""

import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from src.config import Config, ProjectConfig
from src.projects import ProjectFinder, ProjectInfo, resolve_repo
from src.projects.project_finder import normalize_remote_url


# ProjectInfo tests
def test_project_info_properties():
    """Test ProjectInfo properties."""
    config = ProjectConfig(root=Path("/tmp/test"), log_repo=Path("/tmp/logs"))
    info = ProjectInfo(name="test", config=config, base_dir=Path("/tmp/test"))

    assert info.name == "test"
    assert info.log_repo == Path("/tmp/logs")
    assert info.root_dir == Path("/tmp/test")
    assert info.base_dir == Path("/tmp/test")


def test_project_info_is_private_delegates_to_config():
    """Test that ProjectInfo.is_private delegates to ProjectConfig.is_private()."""
    private_config = ProjectConfig(root=Path("/tmp/test"), private=True)
    public_config = ProjectConfig(root=Path("/tmp/test"), private=False)

    with patch.dict(os.environ, {}, clear=True):
        private_info = ProjectInfo(
            name="secret", config=private_config, base_dir=Path("/tmp/test")
        )
        assert private_info.is_private is True

        public_info = ProjectInfo(
            name="public", config=public_config, base_dir=Path("/tmp/test")
        )
        assert public_info.is_private is False


# ProjectFinder tests
def test_project_finder_find_project_configured_match():
    """Test finding project from configured projects."""
    config = Config.from_dict(
        {
            "projects": {
                "work-project": {"root": "/path/to/work"},
                "personal": "/path/to/personal",
            }
        }
    )

    finder = ProjectFinder(config)
    project = finder.find_project("/path/to/work/subproject")

    assert project.name == "work-project"
    assert project.config.root == Path("/path/to/work").resolve()


def test_project_finder_find_project_exact_match():
    """Test finding project with exact path match."""
    config = Config.from_dict({"projects": {"exact-project": "/path/to/exact"}})

    finder = ProjectFinder(config)
    project = finder.find_project("/path/to/exact")

    assert project.name == "exact-project"
    assert project.config.root == Path("/path/to/exact").resolve()


def test_project_finder_find_project_fallback_to_repo_name():
    """Test fallback to repository name when no config match."""
    config = Config.from_dict({"projects": {}})

    finder = ProjectFinder(config)
    project = finder.find_project("/path/to/my-repo")

    assert project.name == "my-repo"
    assert project.config.root == Path("/path/to/my-repo").resolve()


def test_project_finder_find_project_nested_repo_checked_out_elsewhere(tmp_path):
    """Test that a repo nested under an umbrella project root is still
    grouped under that project even when checked out somewhere else
    entirely (e.g. a treehouse/pooled worktree that never lives under the
    configured root), as long as its directory name matches one of root's
    own nested git repos.
    """
    root = tmp_path / "tripper"
    (root / "facts-service" / ".git").mkdir(parents=True)

    elsewhere = tmp_path / "elsewhere" / "facts-service"
    (elsewhere / ".git").mkdir(parents=True)

    config = Config.from_dict({"projects": {"tripper": {"root": str(root)}}})
    finder = ProjectFinder(config)

    project = finder.find_project(str(elsewhere))

    assert project.name == "tripper"


def test_project_finder_find_project_same_name_different_remote_not_grouped(tmp_path):
    """Test that a same-named repo checked out elsewhere is NOT grouped
    under root's project when the two repos have conflicting origin
    remotes, since that indicates they are unrelated repos that happen to
    share a common directory name (e.g. "docs", "api").
    """
    root = tmp_path / "tripper"
    nested_git = root / "facts-service" / ".git"
    nested_git.mkdir(parents=True)
    (nested_git / "config").write_text(
        '[remote "origin"]\n\turl = git@github.com:tripper-org/facts-service.git\n'
    )

    elsewhere = tmp_path / "elsewhere" / "facts-service"
    elsewhere_git = elsewhere / ".git"
    elsewhere_git.mkdir(parents=True)
    (elsewhere_git / "config").write_text(
        '[remote "origin"]\n\turl = git@github.com:someone-else/facts-service.git\n'
    )

    config = Config.from_dict({"projects": {"tripper": {"root": str(root)}}})
    finder = ProjectFinder(config)

    project = finder.find_project(str(elsewhere))

    assert project.name == "facts-service"


def _make_worktree_checkout(worktree_dir, common_git_dir, remote_url):
    """Simulate a `git worktree add` checkout: `.git` is a *file* with a
    `gitdir:` pointer into `<common>/.git/worktrees/<name>`, which itself
    has a `commondir` file pointing back at the shared `.git` directory
    where `config` (and remotes) actually live.
    """
    worktree_name = worktree_dir.name
    worktree_git_dir = common_git_dir / "worktrees" / worktree_name
    worktree_git_dir.mkdir(parents=True)
    (worktree_git_dir / "commondir").write_text("../..\n")

    common_git_dir.mkdir(parents=True, exist_ok=True)
    (common_git_dir / "config").write_text(f'[remote "origin"]\n\turl = {remote_url}\n')

    worktree_dir.mkdir(parents=True, exist_ok=True)
    (worktree_dir / ".git").write_text(f"gitdir: {worktree_git_dir}\n")


def test_project_finder_find_project_pooled_worktree_same_remote_grouped(tmp_path):
    """Test that a pooled/treehouse `git worktree` checkout (where `.git`
    is a file, not a directory) is still correctly grouped under root's
    project when its resolved remote matches the nested repo's remote.
    """
    root = tmp_path / "tripper"
    nested_git = root / "facts-service" / ".git"
    nested_git.mkdir(parents=True)
    (nested_git / "config").write_text(
        '[remote "origin"]\n\turl = git@github.com:tripper-org/facts-service.git\n'
    )

    elsewhere = tmp_path / "pooled" / "facts-service"
    _make_worktree_checkout(
        elsewhere,
        tmp_path / "worktree-common" / ".git",
        "git@github.com:tripper-org/facts-service.git",
    )

    config = Config.from_dict({"projects": {"tripper": {"root": str(root)}}})
    finder = ProjectFinder(config)

    project = finder.find_project(str(elsewhere))

    assert project.name == "tripper"


def test_project_finder_find_project_pooled_worktree_different_remote_not_grouped(
    tmp_path,
):
    """Test that a pooled/treehouse `git worktree` checkout of an unrelated
    repo sharing the same directory name is NOT grouped under root's
    project, since its resolved remote disagrees.
    """
    root = tmp_path / "tripper"
    nested_git = root / "facts-service" / ".git"
    nested_git.mkdir(parents=True)
    (nested_git / "config").write_text(
        '[remote "origin"]\n\turl = git@github.com:tripper-org/facts-service.git\n'
    )

    elsewhere = tmp_path / "pooled" / "facts-service"
    _make_worktree_checkout(
        elsewhere,
        tmp_path / "worktree-common" / ".git",
        "git@github.com:someone-else/facts-service.git",
    )

    config = Config.from_dict({"projects": {"tripper": {"root": str(root)}}})
    finder = ProjectFinder(config)

    project = finder.find_project(str(elsewhere))

    assert project.name == "facts-service"


def test_project_finder_find_project_remote_url_with_percent_sign(tmp_path):
    """Test that a remote URL containing a literal '%' (e.g. a
    percent-encoded credential) doesn't raise a configparser interpolation
    error and is still compared correctly.
    """
    root = tmp_path / "tripper"
    nested_git = root / "facts-service" / ".git"
    nested_git.mkdir(parents=True)
    (nested_git / "config").write_text(
        '[remote "origin"]\n\turl = https://user:pa%40ss@github.com/tripper-org/facts-service.git\n'
    )

    elsewhere = tmp_path / "elsewhere" / "facts-service"
    elsewhere_git = elsewhere / ".git"
    elsewhere_git.mkdir(parents=True)
    (elsewhere_git / "config").write_text(
        '[remote "origin"]\n\turl = https://user:pa%40ss@github.com/tripper-org/facts-service.git\n'
    )

    config = Config.from_dict({"projects": {"tripper": {"root": str(root)}}})
    finder = ProjectFinder(config)

    project = finder.find_project(str(elsewhere))

    assert project.name == "tripper"


def test_project_finder_find_project_unrelated_name_not_grouped(tmp_path):
    """Test that a repo whose name doesn't match any nested repo under root
    still falls back to its own name, rather than being grouped by mistake.
    """
    root = tmp_path / "tripper"
    (root / "facts-service" / ".git").mkdir(parents=True)

    unrelated = tmp_path / "elsewhere" / "some-other-repo"
    (unrelated / ".git").mkdir(parents=True)

    config = Config.from_dict({"projects": {"tripper": {"root": str(root)}}})
    finder = ProjectFinder(config)

    project = finder.find_project(str(unrelated))

    assert project.name == "some-other-repo"


def test_project_finder_find_project_missing_git_falls_back_to_name_match(tmp_path):
    """Test that when the 'elsewhere' checkout has no `.git` at all (can't
    happen from a real git hook, but exercises the defensive path), remote
    resolution yields None and matching falls back to name alone.
    """
    root = tmp_path / "tripper"
    nested_git = root / "facts-service" / ".git"
    nested_git.mkdir(parents=True)
    (nested_git / "config").write_text(
        '[remote "origin"]\n\turl = git@github.com:tripper-org/facts-service.git\n'
    )

    elsewhere = tmp_path / "elsewhere" / "facts-service"
    elsewhere.mkdir(parents=True)  # no .git at all

    config = Config.from_dict({"projects": {"tripper": {"root": str(root)}}})
    finder = ProjectFinder(config)

    project = finder.find_project(str(elsewhere))

    assert project.name == "tripper"


def test_project_finder_find_project_malformed_gitdir_file_falls_back_to_name_match(
    tmp_path,
):
    """Test that a `.git` file whose content doesn't start with "gitdir:"
    (a corrupt/unrecognized worktree pointer) fails open to name matching
    instead of raising.
    """
    root = tmp_path / "tripper"
    nested_git = root / "facts-service" / ".git"
    nested_git.mkdir(parents=True)
    (nested_git / "config").write_text(
        '[remote "origin"]\n\turl = git@github.com:tripper-org/facts-service.git\n'
    )

    elsewhere = tmp_path / "elsewhere" / "facts-service"
    elsewhere.mkdir(parents=True)
    (elsewhere / ".git").write_text("not a valid gitdir pointer\n")

    config = Config.from_dict({"projects": {"tripper": {"root": str(root)}}})
    finder = ProjectFinder(config)

    project = finder.find_project(str(elsewhere))

    assert project.name == "tripper"


def test_project_finder_find_project_unreadable_gitdir_file_falls_back_to_name_match(
    tmp_path,
):
    """Test that an OSError while reading the `.git` file (e.g. a
    permissions problem) fails open to name matching instead of raising.
    """
    root = tmp_path / "tripper"
    nested_git = root / "facts-service" / ".git"
    nested_git.mkdir(parents=True)
    (nested_git / "config").write_text(
        '[remote "origin"]\n\turl = git@github.com:tripper-org/facts-service.git\n'
    )

    elsewhere = tmp_path / "elsewhere" / "facts-service"
    elsewhere.mkdir(parents=True)
    dot_git = elsewhere / ".git"
    dot_git.write_text("gitdir: /wherever\n")

    config = Config.from_dict({"projects": {"tripper": {"root": str(root)}}})
    finder = ProjectFinder(config)

    original_read_text = Path.read_text

    def flaky_read_text(self, *args, **kwargs):
        if self == dot_git:
            raise OSError("permission denied")
        return original_read_text(self, *args, **kwargs)

    with patch.object(Path, "read_text", flaky_read_text):
        project = finder.find_project(str(elsewhere))

    assert project.name == "tripper"


def test_project_finder_find_project_malformed_config_falls_back_to_name_match(
    tmp_path,
):
    """Test that a git config file that isn't valid INI (raises
    configparser.Error) fails open to name matching instead of raising.
    """
    root = tmp_path / "tripper"
    nested_git = root / "facts-service" / ".git"
    nested_git.mkdir(parents=True)
    # A line before any section header is invalid INI syntax.
    (nested_git / "config").write_text(
        "url = git@github.com:tripper-org/facts-service.git\n"
    )

    elsewhere = tmp_path / "elsewhere" / "facts-service"
    (elsewhere / ".git").mkdir(parents=True)

    config = Config.from_dict({"projects": {"tripper": {"root": str(root)}}})
    finder = ProjectFinder(config)

    project = finder.find_project(str(elsewhere))

    assert project.name == "tripper"


def test_project_finder_find_project_worktree_gitdir_without_commondir(tmp_path):
    """Test that a worktree gitdir with no `commondir` file (e.g. a
    non-standard or hand-rolled worktree) reads `config` directly from the
    worktree gitdir itself, rather than erroring, and remote comparison
    still works from there.
    """
    root = tmp_path / "tripper"
    nested_git = root / "facts-service" / ".git"
    nested_git.mkdir(parents=True)
    (nested_git / "config").write_text(
        '[remote "origin"]\n\turl = git@github.com:tripper-org/facts-service.git\n'
    )

    elsewhere = tmp_path / "elsewhere" / "facts-service"
    worktree_git_dir = tmp_path / "standalone-worktree-gitdir"
    worktree_git_dir.mkdir(parents=True)
    # No commondir file - config lives directly in the worktree gitdir.
    (worktree_git_dir / "config").write_text(
        '[remote "origin"]\n\turl = git@github.com:tripper-org/facts-service.git\n'
    )
    elsewhere.mkdir(parents=True)
    (elsewhere / ".git").write_text(f"gitdir: {worktree_git_dir}\n")

    config = Config.from_dict({"projects": {"tripper": {"root": str(root)}}})
    finder = ProjectFinder(config)

    project = finder.find_project(str(elsewhere))

    assert project.name == "tripper"


def test_project_finder_find_project_relative_gitdir_pointer_resolves(tmp_path):
    """Test that a `.git` file with a *relative* `gitdir:` pointer (rather
    than the absolute path real git worktrees normally write) is still
    resolved correctly relative to the repo directory.
    """
    root = tmp_path / "tripper"
    nested_git = root / "facts-service" / ".git"
    nested_git.mkdir(parents=True)
    (nested_git / "config").write_text(
        '[remote "origin"]\n\turl = git@github.com:tripper-org/facts-service.git\n'
    )

    elsewhere = tmp_path / "elsewhere" / "facts-service"
    elsewhere.mkdir(parents=True)
    worktree_git_dir = elsewhere / "worktrees" / "facts-service"
    worktree_git_dir.mkdir(parents=True)
    (worktree_git_dir / "config").write_text(
        '[remote "origin"]\n\turl = git@github.com:tripper-org/facts-service.git\n'
    )
    (elsewhere / ".git").write_text("gitdir: worktrees/facts-service\n")

    config = Config.from_dict({"projects": {"tripper": {"root": str(root)}}})
    finder = ProjectFinder(config)

    project = finder.find_project(str(elsewhere))

    assert project.name == "tripper"


def test_project_finder_find_project_unreadable_commondir_falls_back_to_worktree_dir(
    tmp_path,
):
    """Test that an OSError while reading the `commondir` file falls back
    to treating the worktree gitdir itself as the git dir, rather than
    raising.
    """
    root = tmp_path / "tripper"
    nested_git = root / "facts-service" / ".git"
    nested_git.mkdir(parents=True)
    (nested_git / "config").write_text(
        '[remote "origin"]\n\turl = git@github.com:tripper-org/facts-service.git\n'
    )

    elsewhere = tmp_path / "elsewhere" / "facts-service"
    elsewhere.mkdir(parents=True)
    worktree_git_dir = tmp_path / "standalone-worktree-gitdir"
    worktree_git_dir.mkdir(parents=True)
    commondir_file = worktree_git_dir / "commondir"
    commondir_file.write_text("../..\n")
    # No config reachable via the (unreadable) commondir, so remote
    # resolution should fail open rather than raise.
    (elsewhere / ".git").write_text(f"gitdir: {worktree_git_dir}\n")

    config = Config.from_dict({"projects": {"tripper": {"root": str(root)}}})
    finder = ProjectFinder(config)

    original_read_text = Path.read_text

    def flaky_read_text(self, *args, **kwargs):
        if self == commondir_file:
            raise OSError("permission denied")
        return original_read_text(self, *args, **kwargs)

    with patch.object(Path, "read_text", flaky_read_text):
        project = finder.find_project(str(elsewhere))

    assert project.name == "tripper"


def test_project_finder_find_project_none_root():
    """Test handling of None root in project config."""
    config = Config.from_dict(
        {"projects": {"test-project": {"root": None, "log_repo": "/tmp/logs"}}}
    )

    finder = ProjectFinder(config)
    project = finder.find_project("/path/to/repo")

    # Should fallback to repo name since root is None
    assert project.name == "repo"


def test_project_finder_get_project_by_name_exists():
    """Test getting project by name when it exists."""
    config = Config.from_dict({"projects": {"test-project": "/tmp/test"}})

    finder = ProjectFinder(config)
    project = finder.get_project_by_name("test-project")

    assert project is not None
    assert project.name == "test-project"
    assert project.config.root == Path("/tmp/test").resolve()


def test_project_finder_get_project_by_name_not_exists():
    """Test getting project by name when it doesn't exist."""
    config = Config.from_dict({"projects": {}})

    finder = ProjectFinder(config)
    project = finder.get_project_by_name("nonexistent")

    assert project is None


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/koradon/auth-service.git",
        "https://github.com/koradon/auth-service",
        "https://github.com/koradon/auth-service/",
        "http://github.com/koradon/auth-service.git",
        "https://GitHub.com/koradon/auth-service.git/",
        "git@github.com:koradon/auth-service.git",
        "git@github.com:koradon/auth-service",
        "ssh://git@github.com/koradon/auth-service.git",
    ],
)
def test_normalize_remote_url_ignores_spelling(url):
    expected = ("canonical", "github.com/koradon/auth-service")

    result = normalize_remote_url(url)

    assert result == expected


@pytest.mark.parametrize(
    "other",
    [
        "git@github.com:someone-else/auth-service.git",
        "git@gitlab.com:koradon/auth-service.git",
        "git@github.com:koradon/users-service.git",
    ],
)
def test_normalize_remote_url_different_repos_differ(other):
    first = "https://github.com/koradon/auth-service.git"

    result = normalize_remote_url(other)

    assert result != normalize_remote_url(first)


def test_normalize_remote_url_without_host_returned_literally():
    result = normalize_remote_url("  /srv/git/auth-service  ")

    assert result == ("raw", "  /srv/git/auth-service  ")


def _write_remote(repo, url):
    git_dir = repo / ".git"
    git_dir.mkdir(parents=True)
    (git_dir / "config").write_text(f'[remote "origin"]\n\turl = {url}\n')


def test_same_remote_matches_across_spellings(tmp_path):
    _write_remote(tmp_path / "a", "https://github.com/koradon/auth-service.git")
    _write_remote(tmp_path / "b", "git@github.com:koradon/auth-service")
    finder = ProjectFinder(Config.from_dict({}))

    result = finder._same_remote(tmp_path / "a", tmp_path / "b")

    assert result is True


def test_same_remote_conflicting_owner_does_not_match(tmp_path):
    _write_remote(tmp_path / "a", "https://github.com/koradon/auth-service.git")
    _write_remote(tmp_path / "b", "git@github.com:someone-else/auth-service.git")
    finder = ProjectFinder(Config.from_dict({}))

    result = finder._same_remote(tmp_path / "a", tmp_path / "b")

    assert result is False


def test_same_remote_missing_remote_on_one_side_matches(tmp_path):
    _write_remote(tmp_path / "a", "https://github.com/koradon/auth-service.git")
    (tmp_path / "b" / ".git").mkdir(parents=True)
    finder = ProjectFinder(Config.from_dict({}))

    result = finder._same_remote(tmp_path / "a", tmp_path / "b")

    assert result is True


def test_project_finder_find_project_pooled_worktree_ssh_remote_vs_https_canonical(
    tmp_path,
):
    root = tmp_path / "tripper"
    nested_git = root / "auth-service" / ".git"
    nested_git.mkdir(parents=True)
    (nested_git / "config").write_text(
        '[remote "origin"]\n\turl = https://github.com/koradon/auth-service.git\n'
    )
    elsewhere = tmp_path / "pooled" / "auth-service"
    _make_worktree_checkout(
        elsewhere,
        tmp_path / "worktree-common" / ".git",
        "git@github.com:koradon/auth-service.git",
    )
    config = Config.from_dict({"projects": {"tripper": {"root": str(root)}}})
    finder = ProjectFinder(config)

    project = finder.find_project(str(elsewhere))

    assert project.name == "tripper"


@pytest.mark.parametrize(
    "first,second",
    [
        ("ssh://git@host:2222/team/api.git", "ssh://git@host:2223/team/api.git"),
        ("https://host/team/API.git", "git@host:team/api.git"),
        ("ssh://alice@host/team/api.git", "ssh://bob@host/team/api.git"),
        ("https://host/team/api.git", "https://user@host/team/api.git"),
        ("https://host/team/api.git", "https://host:443/team/api.git"),
        ("https://host/team/api.git", "git://host/team/api.git"),
        ("https://host/team/api.git", "host/team/api"),
        ("https://host/team/api.git", "host:team/api.git"),
        ("https://host/team/api.git", "ssh://git@host/team/api.git/"),
        ("https://host/team/api.git", "https://[broken/team/api.git"),
    ],
)
@pytest.mark.parametrize("reverse", [False, True])
def test_conflicting_remote_forms_do_not_group(tmp_path, first, second, reverse):
    root = tmp_path / "project"
    pooled = tmp_path / "pool" / "api"
    if reverse:
        first, second = second, first
    _write_remote(root / "api", first)
    _write_remote(pooled, second)
    finder = ProjectFinder(
        Config.from_dict({"projects": {"project": {"root": str(root)}}})
    )

    assert finder.find_project(str(pooled)).name == "api"


@pytest.mark.parametrize(
    "url",
    [
        "ssh://git@host:2222/team/api.git",
        "ssh://alice@host/team/api.git",
        "git://host/team/api.git",
        "https://[broken/team/api.git",
    ],
)
def test_unrecognized_remotes_compare_literally(tmp_path, url):
    _write_remote(tmp_path / "a", url)
    _write_remote(tmp_path / "b", url)
    finder = ProjectFinder(Config.from_dict({}))

    assert finder._same_remote(tmp_path / "a", tmp_path / "b") is True


def _init_repo(path, origin=None):
    """Create a real repo with one commit, so worktrees can be added to it."""
    path.mkdir(parents=True)
    git = ["git", "-C", str(path), "-c", "user.name=T", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    if origin:
        subprocess.run([*git, "remote", "add", "origin", origin], check=True)
    return path


def _add_worktree(repo, path):
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-q", "--detach", str(path)],
        check=True,
    )
    return path


def _umbrella_finder(root, **project):
    return ProjectFinder(
        Config.from_dict({"projects": {"umbrella": {"root": str(root), **project}}})
    )


def test_randomly_named_worktree_groups_with_clone_under_root(tmp_path):
    origin = "git@github.com:me/facts.git"
    _write_remote(tmp_path / "root" / "facts", "https://github.com/me/facts.git")
    main = _init_repo(tmp_path / "fleet" / "facts", origin)
    worktree = _add_worktree(main, tmp_path / "worktrees" / "eaabfa5a")

    project = _umbrella_finder(tmp_path / "root").find_project(str(worktree))

    assert project.name == "umbrella"


def test_randomly_named_worktree_without_origin_uses_main_checkout_name(tmp_path):
    main = _init_repo(tmp_path / "facts")
    worktree = _add_worktree(main, tmp_path / "worktrees" / "eaabfa5a")

    project = ProjectFinder(Config.from_dict({})).find_project(str(worktree))

    assert project.name == "facts"


def test_renamed_clone_uses_origin_name(tmp_path):
    clone = tmp_path / "client-clone"
    _write_remote(clone, "git@github.com:me/lab-client.git")

    checkout, name = resolve_repo(clone)

    assert (checkout, name) == (clone, "lab-client")


def test_repeated_config_key_does_not_hide_conflicting_origin(tmp_path):
    """configparser rejects repeated keys that Git, and VS Code, write freely."""
    clone = tmp_path / "pool" / "api"
    _write_remote(clone, "git@github.com:other/api.git")
    with (clone / ".git" / "config").open("a") as config:
        config.write('[branch "x"]\n\tbase = a\n\tbase = b\n')
    _write_remote(tmp_path / "root" / "api", "git@github.com:me/api.git")

    project = _umbrella_finder(tmp_path / "root").find_project(str(clone))

    assert project.name == "api"


@pytest.mark.parametrize(
    ("nested_origin", "expected"),
    [
        ("https://github.com/me/orders.git", "umbrella"),
        ("https://github.com/other/orders.git", "orders"),
        (None, "orders"),
    ],
)
def test_clone_in_category_directory_needs_equal_remotes(
    tmp_path, nested_origin, expected
):
    nested = tmp_path / "root" / "services" / "orders"
    if nested_origin:
        _write_remote(nested, nested_origin)
    else:
        (nested / ".git").mkdir(parents=True)
    clone = tmp_path / "orders-mr229"
    _write_remote(clone, "git@github.com:me/orders.git")

    project = _umbrella_finder(tmp_path / "root").find_project(str(clone))

    assert project.name == expected


@pytest.mark.parametrize("as_list", [True, False])
def test_configured_remote_groups_repo_without_clone_under_root(tmp_path, as_list):
    remote = "https://github.com/me/ios.git"
    clone = tmp_path / "fleet" / "ios"
    _write_remote(clone, "git@github.com:me/ios.git")
    finder = _umbrella_finder(
        tmp_path / "root", remotes=[remote] if as_list else remote
    )

    assert finder.find_project(str(clone)).name == "umbrella"


def test_worktree_of_private_project_is_private(tmp_path):
    main = _init_repo(tmp_path / "root" / "secret")
    worktree = _add_worktree(main, tmp_path / "worktrees" / "eaabfa5a")

    project = _umbrella_finder(tmp_path / "root", private=True).find_project(
        str(worktree)
    )

    assert project.is_private is True
