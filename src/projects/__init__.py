"""Project discovery and management module for Captain's Log."""

from .project_finder import ProjectFinder, resolve_repo
from .project_models import ProjectInfo

__all__ = ["ProjectFinder", "ProjectInfo", "resolve_repo"]
