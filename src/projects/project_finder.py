"""Project discovery functionality for Captain's Log."""

import re
import subprocess
from pathlib import Path
from typing import Optional

from src.config.config_models import Config, ProjectConfig
from src.git.git_operations import GitOperations
from src.projects.project_models import ProjectInfo

_REMOTE_URL = re.compile(
    r"(?:https?://|ssh://git@)(?P<host>[A-Za-z0-9.-]+)/"
    r"(?P<path>[^/\s:?#@]+/[^/\s:?#@]+?)(?:\.git)?(?P<slash>/?)"
)
_SCP_LIKE_REMOTE = re.compile(
    r"git@(?P<host>[A-Za-z0-9.-]+):"
    r"(?P<path>[^/\s:?#@]+/[^/\s:?#@]+?)(?:\.git)?"
)


def normalize_remote_url(url: str) -> tuple[str, str]:
    """Canonicalize approved remote forms, retaining raw text for all others.

    Only credential-free HTTP(S), git-user SSH without ports, and git-user
    SCP forms are canonicalized. Host case is ignored; path case is preserved.
    Only HTTP(S) forms accept a trailing slash.
    """
    match = _REMOTE_URL.fullmatch(url) or _SCP_LIKE_REMOTE.fullmatch(url)
    if match is None or (url.startswith("ssh://") and match.group("slash")):
        return "raw", url
    return "canonical", f"{match.group('host').lower()}/{match.group('path')}"


def resolve_repo(repo_path: Path) -> tuple[Path, str]:
    """Return the main checkout and the repo name for any checkout of a repo.

    Directory names are unreliable: tools name worktrees by random id. The
    name comes from origin, or from the main checkout's directory when
    origin is missing or not a recognised remote form.
    """
    checkout = GitOperations(repo_path).main_checkout() or repo_path
    remote = _git_remote_url(checkout)
    if remote is not None:
        kind, identity = normalize_remote_url(remote)
        name = identity.rsplit("/", 1)[-1]
        # Keep the directory's spelling when only letter case differs.
        if kind == "canonical" and name.lower() != checkout.name.lower():
            return checkout, name
    return checkout, checkout.name


def _git_remote_url(repo: Path) -> Optional[str]:
    """Read the "origin" remote URL from a repo's git config, if any.

    Args:
        repo: Path to the git repository (containing a `.git` dir or,
            for a worktree checkout, a `.git` file pointing elsewhere)

    Returns:
        The origin remote URL, or None if unavailable
    """
    git_dir = _resolve_common_git_dir(repo)
    if git_dir is None:
        return None

    config_path = git_dir / "config"
    if not config_path.is_file():
        return None

    # Git accepts repeated keys that configparser rejects, so let Git read it.
    try:
        result = subprocess.run(
            [
                "git",
                "config",
                "--file",
                str(config_path),
                "--get",
                "remote.origin.url",
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=2,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def _resolve_common_git_dir(repo: Path) -> Optional[Path]:
    """Resolve the shared git directory a repo checkout belongs to.

    For a regular checkout this is just `<repo>/.git`. For a `git
    worktree` checkout, `.git` is a file containing a `gitdir:` pointer
    into the main repo's `.git/worktrees/<name>` directory, which in
    turn has a `commondir` file pointing at the actual shared git dir
    (where `config` and remotes live) - so both need to be followed.

    Args:
        repo: Path to the repository directory

    Returns:
        The resolved git directory, or None if it can't be determined
    """
    dot_git = repo / ".git"

    if dot_git.is_dir():
        return dot_git

    if not dot_git.is_file():
        return None

    try:
        contents = dot_git.read_text().strip()
    except OSError:
        return None

    if not contents.startswith("gitdir:"):
        return None

    worktree_git_dir = Path(contents.split(":", 1)[1].strip())
    if not worktree_git_dir.is_absolute():
        worktree_git_dir = (repo / worktree_git_dir).resolve()

    commondir_file = worktree_git_dir / "commondir"
    if not commondir_file.is_file():
        return worktree_git_dir

    try:
        common_dir_rel = commondir_file.read_text().strip()
    except OSError:
        return worktree_git_dir

    return (worktree_git_dir / common_dir_rel).resolve()


class ProjectFinder:
    """Handles finding and identifying projects from repository paths."""

    def __init__(self, config: Config):
        """Initialize with configuration."""
        self.config = config

    def find_project(self, repo_path: str) -> ProjectInfo:
        """Find project information from a repository path.

        Args:
            repo_path: Path to the repository directory

        Returns:
            ProjectInfo with project name and configuration
        """
        repo_path_abs = Path(repo_path).resolve()
        checkout, repo_name = resolve_repo(repo_path_abs)
        roots = [
            (name, project_config, project_config.root.resolve())
            for name, project_config in self.config.projects.items()
            if project_config.root is not None
        ]

        # Location under a configured root is the strongest signal.
        for path in dict.fromkeys((repo_path_abs, checkout)):
            for name, project_config, root in roots:
                if path.is_relative_to(root):
                    return ProjectInfo(name=name, config=project_config, base_dir=root)

        # A project can list remotes of repos with no clone under its root.
        remote = _git_remote_url(checkout)
        if remote is not None:
            identity = normalize_remote_url(remote)
            for name, project_config in self.config.projects.items():
                if identity in map(normalize_remote_url, project_config.remotes):
                    return ProjectInfo(
                        name=name,
                        config=project_config,
                        base_dir=project_config.root or checkout,
                    )

        # A checkout elsewhere joins the project that holds a clone of the same repo.
        for name, project_config, root in roots:
            if self._has_clone(root, checkout, repo_name):
                return ProjectInfo(name=name, config=project_config, base_dir=root)

        return ProjectInfo(
            name=repo_name, config=ProjectConfig(root=checkout), base_dir=checkout
        )

    def _has_clone(self, root: Path, checkout: Path, repo_name: str) -> bool:
        """Check whether a project root holds a clone of the checkout's repo."""
        for name in dict.fromkeys((checkout.name, repo_name)):
            nested = root / name
            if (nested / ".git").exists() and self._same_remote(checkout, nested):
                return True

        # Roots may group repos by category (<root>/services/<repo>). A name found
        # this deep is weaker evidence, so both remotes must be known and equal.
        remote = _git_remote_url(checkout)
        if remote is None:
            return False
        try:
            categories = [path for path in root.iterdir() if path.is_dir()]
        except OSError:
            return False
        for category in categories:
            nested = category / repo_name
            if not (nested / ".git").exists():
                continue
            nested_remote = _git_remote_url(nested)
            if nested_remote is not None and normalize_remote_url(
                nested_remote
            ) == normalize_remote_url(remote):
                return True
        return False

    def _same_remote(self, repo_a: Path, repo_b: Path) -> bool:
        """Check whether two repos agree on their git origin remote.

        Repos with no resolvable remote (e.g. never pushed, or a local-only
        checkout) are treated as matching, since name-based matching is the
        best signal available for them. Repos that both expose a remote
        must agree, so two unrelated repos sharing a common directory name
        (e.g. "docs", "api") aren't silently merged into the same project.

        Args:
            repo_a: First repository directory
            repo_b: Second repository directory

        Returns:
            True if the repos are the same project by remote (or lack
            enough information to tell them apart), False if they have
            conflicting remotes
        """
        remote_a = _git_remote_url(repo_a)
        remote_b = _git_remote_url(repo_b)

        if remote_a is None or remote_b is None:
            return True

        return normalize_remote_url(remote_a) == normalize_remote_url(remote_b)

    def get_project_by_name(self, project_name: str) -> Optional[ProjectInfo]:
        """Get project information by name.

        Args:
            project_name: Name of the project

        Returns:
            ProjectInfo if found, None otherwise
        """
        project_config = self.config.projects.get(project_name)
        if project_config is None:
            return None

        return ProjectInfo(
            name=project_name,
            config=project_config,
            base_dir=project_config.root or Path.cwd(),
        )
