"""
Chat Pydantic Schemas

API request/response schemas for chat operations with LangGraph integration.
"""
from pydantic import BaseModel, ConfigDict, Field, field_validator, UUID4
from typing import Optional, List, Dict, Any, Literal, Union
from datetime import datetime
from enum import Enum


# ==================== Message Content Types ====================

class TextContent(BaseModel):
    """Text content block"""
    type: Literal["text"] = "text"
    text: str = Field(..., description="Text content")


class ImageUrlContent(BaseModel):
    """Image URL content block"""
    type: Literal["image_url"] = "image_url"
    image_url: Dict[str, str] = Field(..., description="Image URL object with 'url' key")


class OutputContent(BaseModel):
    """Workflow output content block"""
    type: Literal["output"] = "output"
    key: str = Field(..., description="Output key name")
    value: Any = Field(..., description="Output value")


class ErrorContent(BaseModel):
    """Error content block"""
    type: Literal["error"] = "error"
    message: str = Field(..., description="Error message")
    details: Optional[Dict[str, Any]] = Field(None, description="Additional error details")


# Union of all content types
MessageContent = Union[TextContent, ImageUrlContent, OutputContent, ErrorContent]


# ==================== Running Status ====================

class RunningStatus(str, Enum):
    """AI message running status"""
    RUNNING = "running"
    COMPLETED = "completed"
    ERROR = "error"
    CANCELLED = "cancelled"


# ==================== Message Schemas ====================

class HumanMessage(BaseModel):
    """Human/user message schema"""
    role: Literal["human", "user"] = Field(..., description="Message role")
    content: Union[str, List[MessageContent]] = Field(..., description="Message content (text or array of content blocks)")
    timestamp: datetime = Field(default_factory=datetime.utcnow, description="Message timestamp")

    @field_validator('role')
    @classmethod
    def normalize_role(cls, v):
        """Normalize 'user' to 'human' for consistency"""
        return "human" if v == "user" else v


class SystemMessage(BaseModel):
    """System message schema"""
    role: Literal["system"] = "system"
    content: str = Field(..., description="System message content")
    timestamp: datetime = Field(default_factory=datetime.utcnow, description="Message timestamp")


class AIMessage(BaseModel):
    """AI/assistant message schema"""
    role: Literal["ai", "assistant"] = Field(..., description="Message role")
    workflow: Optional[Dict[str, Any]] = Field(None, description="Full workflow schema for complex workflows (null for simple LLM)")
    run_id: str = Field(..., description="Unique run ID for this execution")
    running_status: RunningStatus = Field(..., description="Current execution status")
    content: List[MessageContent] = Field(default_factory=list, description="Dynamic content array (text, outputs, errors)")
    timestamp: datetime = Field(default_factory=datetime.utcnow, description="Message timestamp")

    @field_validator('role')
    @classmethod
    def normalize_role(cls, v):
        """Normalize 'assistant' to 'ai' for consistency"""
        return "ai" if v == "assistant" else v


# Union of all message types
Message = Union[HumanMessage, SystemMessage, AIMessage]


# ==================== Chat CRUD Schemas ====================

class FolderAssignment(BaseModel):
    """Schema for user-specific folder assignment"""
    user_id: UUID4 = Field(..., description="User ID")
    folder: str = Field(..., description="Folder name (e.g., 'pinned', 'archived', 'work', 'personal')")


class ChatCreateRequest(BaseModel):
    """Request schema for creating a new chat"""
    title: Optional[str] = Field(None, description="Chat title (auto-generated if not provided)")
    is_private: bool = Field(False, description="If true, only creator can view")


class ChatUpdateRequest(BaseModel):
    """Request schema for updating chat metadata"""
    title: Optional[str] = Field(None, description="Update chat title")
    is_private: Optional[bool] = Field(None, description="Update privacy setting (only creator can change)")
    folder: Optional[str] = Field(None, description="Assign chat to a custom folder for current user")


class ChatResponse(BaseModel):
    """Response schema for chat object"""
    id: UUID4 = Field(..., description="Chat ID (also used as thread_id)")
    organization_id: UUID4 = Field(..., description="Organization that owns this chat")
    creator_id: Optional[UUID4] = Field(None, description="User who created this chat")

    title: str = Field(..., description="Chat title")
    is_private: bool = Field(..., description="Privacy flag")
    running_id: Optional[str] = Field(None, description="Current active run_id (null when idle)")

    # Messages are optionally loaded based on load_messages parameter
    messages: Optional[List["ChatMessageResponse"]] = Field(None, description="Array of chat messages (loaded when requested)")

    created_at: datetime = Field(..., description="Chat creation time")
    updated_at: datetime = Field(..., description="Last update time")
    deleted_at: Optional[datetime] = Field(None, description="Soft delete timestamp")

    model_config = ConfigDict(from_attributes=True)


class ChatListItem(BaseModel):
    """Lightweight chat item for list views (without full messages)"""
    id: UUID4 = Field(..., description="Chat ID")
    title: str = Field(..., description="Chat title")
    creator_id: Optional[UUID4] = Field(None, description="User who created this chat")

    is_private: bool = Field(..., description="Privacy flag")
    running_id: Optional[str] = Field(None, description="Current active run_id")

    created_at: datetime = Field(..., description="Chat creation time")
    updated_at: datetime = Field(..., description="Last update time")

    model_config = ConfigDict(from_attributes=True)


class ChatListResponse(BaseModel):
    """
    Response schema for chat list grouped by folders.

    Example:
    {
        "chats": [...],  # Default folder (no custom assignment)
        "pinned": [...],
        "archived": [...],
        "work": [...]  # Custom folder
    }
    """
    model_config = {"extra": "allow"}  # Allow dynamic folder names

    def __init__(self, **data):
        # Handle dynamic folder structure
        super().__init__(**data)
        for key, value in data.items():
            setattr(self, key, value)


# ==================== Message Operation Schemas ====================

class AddMessageRequest(BaseModel):
    """Request schema for adding a message to existing chat"""
    role: str = Field(..., description="Message role: human, user, system, ai, assistant")
    content: Union[str, List[MessageContent]] = Field(..., description="Message content (text or array of content blocks)")
    workflow: Optional[Dict[str, Any]] = Field(None, description="Full workflow schema for AI messages (null for simple LLM)")
    run_id: Optional[str] = Field(None, description="Run ID for AI messages (tracks workflow execution)")
    running_status: Optional[RunningStatus] = Field(None, description="AI message status: running, completed, error, cancelled")


class UpdateAIMessageRequest(BaseModel):
    """Request schema for updating AI message content during/after execution"""
    run_id: str = Field(..., description="Run ID of the AI message to update")
    running_status: Optional[RunningStatus] = Field(None, description="Update running status")
    content: Optional[List[MessageContent]] = Field(None, description="Update/append content")
    append_content: bool = Field(False, description="If true, append to existing content. If false, replace.")


class ChatMessageResponse(BaseModel):
    """Response schema for individual chat message"""
    id: UUID4 = Field(..., description="Message ID")
    chat_id: UUID4 = Field(..., description="Chat this message belongs to")

    role: str = Field(..., description="Message role: human, user, system, ai, assistant")
    content: Union[str, Dict[str, Any], List[Dict[str, Any]]] = Field(..., description="Message content (flexible structure: str, dict, or list)")

    # AI Message Metadata (nullable)
    workflow: Optional[Dict[str, Any]] = Field(None, description="Full workflow schema for AI messages")
    run_id: Optional[str] = Field(None, description="Run ID for AI messages")
    running_status: Optional[str] = Field(None, description="AI message status")

    created_at: datetime = Field(..., description="Message creation time")
    updated_at: datetime = Field(..., description="Message last update time")
    deleted_at: Optional[datetime] = Field(None, description="Soft delete timestamp")

    model_config = ConfigDict(from_attributes=True)


class MessageListResponse(BaseModel):
    """Response schema for message list"""
    messages: List[ChatMessageResponse] = Field(..., description="List of messages (oldest to newest)")
    limit: Optional[int] = Field(None, description="Limit applied to query")
    offset: int = Field(..., description="Offset applied to query")


# ==================== Chat Filter/Query Schemas ====================

class ChatFilterParams(BaseModel):
    """
    Query parameters for filtering chats.

    Note: Filtering is minimal to maximize cache effectiveness.
    Sort is always by updated_at DESC.
    """
    creator_id: Optional[UUID4] = Field(None, description="Filter by creator (internal use)")


# ==================== Helper Schemas ====================

class TitleGenerationRequest(BaseModel):
    """Request schema for auto-generating chat title"""
    first_message: str = Field(..., description="First message content to generate title from")
    max_length: int = Field(50, ge=10, le=100, description="Maximum title length")


class TitleGenerationResponse(BaseModel):
    """Response schema for auto-generated title"""
    title: str = Field(..., description="Generated title")
