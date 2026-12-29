"""Configuration data models for Captain's Log."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Union


@dataclass
class ProjectConfig:
    """Configuration for a single project."""

    root: Optional[Path] = None
    log_repo: Optional[Path] = None
    private: bool = False
    remotes: List[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Union[str, Dict]) -> "ProjectConfig":
        """Create ProjectConfig from dictionary or string."""
        if isinstance(data, str):
            # Simple string format: just the root path
            return cls(root=Path(data).resolve() if data else None)
        elif isinstance(data, dict):
            # Dictionary format with explicit fields
            root = data.get("root")
            log_repo = data.get("log_repo")
            private = bool(data.get("private", False))
            remotes = data.get("remotes") or []
            if isinstance(remotes, str):
                remotes = [remotes]
            return cls(
                root=Path(root).resolve() if root else None,
                log_repo=Path(log_repo).resolve() if log_repo else None,
                private=private,
                remotes=[str(remote) for remote in remotes],
            )
        else:
            return cls()

    def is_private(self) -> bool:
        """Check if this project is private.

        Environment variable CAPTAINS_LOG_PRIVATE overrides the config value.
        Accepted truthy values: "1", "true", "yes" (case-insensitive).
        """
        env_val = os.environ.get("CAPTAINS_LOG_PRIVATE")
        if env_val is not None:
            return env_val.lower() in ("1", "true", "yes")
        return self.private


@dataclass
class Config:
    """Main configuration for Captain's Log."""

    global_log_repo: Optional[Path] = None
    projects: Dict[str, ProjectConfig] = field(default_factory=dict)

    def __post_init__(self):
        """Initialize empty projects dict if None."""
        if self.projects is None:
            self.projects = {}

    @classmethod
    def from_dict(cls, data: Dict) -> "Config":
        """Create Config from dictionary."""
        global_log_repo = data.get("global_log_repo")
        projects_data = data.get("projects", {})

        # Convert projects data to ProjectConfig objects
        projects = {}
        for name, project_data in projects_data.items():
            projects[name] = ProjectConfig.from_dict(project_data)

        return cls(
            global_log_repo=Path(global_log_repo).resolve()
            if global_log_repo
            else None,
            projects=projects,
        )

    def get_project_config(self, project_name: str) -> ProjectConfig:
        """Get configuration for a specific project."""
        return self.projects.get(project_name, ProjectConfig())
