# Models Package
from ..core.database import Base  # Import Base for create_all()

from .user import User
from .user_onboarding import UserOnboardingState
from .user_api_key import UserApiKey
from .integration import IntegrationCatalog
from .organization import Organization, OrganizationMember, OrganizationInvitation
from .organization_file import OrganizationFile, OrganizationFileFolder  # noqa: F401
from .credential import (
    OrganizationIntegrationCredential,
    # Backward compatibility aliases
    OrganizationIntegrationCredential as OrganizationToolCredential,
    OrganizationIntegrationCredential as OrganizationCredential,
    ModuleXOAuthProvider,
    CredentialUsageLog
)
from .audit_log import AuditLog, AuditOperation, AuditCategory
from .notification import SystemNotification, OrganizationNotification
from .workflow_builder_details import WorkflowBuilderDetail

# Workflow models
from .workflow import Workflow
from .workflow_deployment import WorkflowDeployment
from .workflow_edit_history import WorkflowEditHistory
from .workflow_schedule import WorkflowSchedule, WorkflowScheduleRun
from .workflow_run import WorkflowRun  # noqa: F401
from .workflow_graph import (  # noqa: F401
    WorkflowNode,
    WorkflowEdge,
    WorkflowGraphSync,
)
from .workflow_memory import WorkflowMemory  # noqa: F401
from .workflow_webhook import WorkflowWebhookTrigger  # noqa: F401
from .mcp_publishing import (  # noqa: F401
    McpBuiltinTool,
    McpGatewayGrant,
    McpInvocation,
    McpOAuthGrant,
    McpOAuthRefreshToken,
    McpServer,
    McpServerApiKey,
    McpWorkflowTool,
)
from .project import (  # noqa: F401
    Project,
    ProjectAssistantChat,
    ProjectAssistantMessage,
    ProjectAuthVerifier,
    ProjectEndpoint,
    ProjectEndpointCredential,
    ProjectExternalUser,
    ProjectRequestLog,
)
from .chat import Chat
from .chat_message import ChatMessage
from .composer_chat import ComposerChat
from .composer_chat_message import ComposerChatMessage
from .composer_chat_workflow import ComposerChatWorkflow  # noqa: F401
from .composer_interrupt_audit import ComposerInterruptAudit  # noqa: F401

# Knowledge Base models
from .knowledge_base import KnowledgeBase, KBDocument, KBChunk

# Workflow event models
from .workflow_events import (
    WorkflowEvent,
    BaseWorkflowEvent,
    WorkflowMetadataEvent,
    WorkflowNodeUpdateEvent,
    WorkflowInterruptEvent,
    WorkflowErrorEvent,
    WorkflowDoneEvent,
    WorkflowCancelledEvent,
    parse_workflow_event,
    get_typescript_types
)

__all__ = [
    "Base",  # Export Base for auto-create tables/indexes
    "User",
    "UserOnboardingState",
    "UserApiKey",
    "IntegrationCatalog",
    "Organization",
    "OrganizationMember",
    "OrganizationInvitation",
    "OrganizationFile",
    "OrganizationFileFolder",
    # New name
    "OrganizationIntegrationCredential",
    # Backward compatibility aliases
    "OrganizationToolCredential",
    "OrganizationCredential",
    "ModuleXOAuthProvider",
    "CredentialUsageLog",
    "AuditLog",
    "AuditOperation",
    "AuditCategory",
    "SystemNotification",
    "OrganizationNotification",
    "WorkflowBuilderDetail",
    # Workflow models
    "Workflow",
    "WorkflowDeployment",
    "WorkflowEditHistory",
    "WorkflowSchedule",
    "WorkflowScheduleRun",
    "WorkflowRun",
    "McpServer",
    "McpServerApiKey",
    "McpWorkflowTool",
    "McpBuiltinTool",
    "McpOAuthGrant",
    "McpOAuthRefreshToken",
    "McpInvocation",
    # Projects
    "Project",
    "ProjectAssistantChat",
    "ProjectAssistantMessage",
    "ProjectRequestLog",
    "ProjectAuthVerifier",
    "ProjectEndpoint",
    "ProjectEndpointCredential",
    "ProjectExternalUser",
    "Chat",
    "ChatMessage",
    "ComposerChat",
    "ComposerChatMessage",
    # Workflow event models
    "WorkflowEvent",
    "BaseWorkflowEvent",
    "WorkflowMetadataEvent",
    "WorkflowMemory",
    "WorkflowNodeUpdateEvent",
    "WorkflowInterruptEvent",
    "WorkflowErrorEvent",
    "WorkflowDoneEvent",
    "WorkflowCancelledEvent",
    "parse_workflow_event",
    "get_typescript_types",
    # Knowledge Base models
    "KnowledgeBase",
    "KBDocument",
    "KBChunk",
]
