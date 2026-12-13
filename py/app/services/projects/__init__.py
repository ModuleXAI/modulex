"""Projects — organization-authored, externally-callable backends."""

from .service import ProjectService, ProjectServiceError

__all__ = ["ProjectService", "ProjectServiceError"]
