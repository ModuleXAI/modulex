"""
Chat API Endpoints

This module provides endpoints for managing chat conversations with LangGraph integration:
- Create and manage chat conversations
- Add messages to chats
- Track running workflow executions
- List and filter chats with pagination

Features:
- Thread-based conversation history (chat.id = thread_id)
- Organization-level chat ownership
- Privacy controls (private vs public chats)
- UI state management (pinned, archived)
- Soft delete support

Authentication:
- All endpoints require organization membership
- Private chats only accessible by creator
"""
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    Query,
)
from fastapi.responses import StreamingResponse
from typing import Optional, List
from datetime import datetime
import logging
import uuid
import json
import asyncio

from ..core.auth import (
    organization_admin_required,
    AuthResult,
)
from ..services.chat_service import ChatService
from ..models.chat_schemas import (
    ChatUpdateRequest,
    ChatResponse,
    ChatListResponse,
    ChatFilterParams,
    ChatMessageResponse,
    MessageListResponse,
)
from ..core.database import AsyncSessionLocal


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chats", tags=["Chats"])


# ==================== Chat CRUD Endpoints ====================
# Note: Chats are created automatically during workflow execution.
# Manual chat creation is not allowed.

@router.get("", response_model=ChatListResponse)
async def list_chats(
    request: Request,
    current_user: AuthResult = Depends(organization_admin_required),
):
    """
    List chats grouped by user-specific folders with Redis caching.

    Returns chats that the user has access to:
    - Non-private chats in the organization (cached by org_id)
    - User's own private chats (cached by org_id:user_id)

    Chats are grouped by folders based on user's custom assignments:
    - Default folder: "chats" (no custom assignment)
    - Custom folders: "pinned", "archived", "work", etc.

    Caching Strategy:
    - Public chats: Cached with key "chat_cache:org:{org_id}"
    - Private chats: Cached with key "chat_cache:org:{org_id}:user:{user_id}"
    - TTL: 5 minutes (300 seconds)
    - Always sorted by updated_at DESC

    Headers:
    - Authorization: Bearer {token} (required)
    - X-Organization-ID: {organization_id} (required)

    Returns:
    Dynamic object with folder names as keys:
    {
        "chats": [...],     # Default folder
        "pinned": [...],    # User assigned to "pinned"
        "archived": [...],  # User assigned to "archived"
        "work": [...]       # User assigned to custom "work" folder
    }

    Example Response:
    {
        "chats": [
            {
                "id": "uuid",
                "title": "Chat 1",
                "creator_id": "uuid",
                "is_private": false,
                "running_id": null,
                "created_at": "2025-01-01T00:00:00Z",
                "updated_at": "2025-01-01T00:00:00Z"
            }
        ],
        "pinned": [...],
        "work": [...]
    }
    """
    try:
        organization_id = uuid.UUID(current_user.organization_id)
        user_id = uuid.UUID(current_user.user_id)

        # List chats with caching (3-scenario logic)
        async with AsyncSessionLocal() as db:
            result = await ChatService.list_chats(
                organization_id=organization_id,
                user_id=user_id,
                db=db,
            )

        return result

    except ValueError as e:
        logger.error(f"Invalid UUID in list chats: {e}")
        raise HTTPException(status_code=400, detail=f"Invalid UUID format: {str(e)}")
    except Exception as e:
        logger.error(f"Error listing chats: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to list chats: {str(e)}"
        )


@router.get("/stream")
async def stream_chat_updates(
    request: Request,
    current_user: AuthResult = Depends(organization_admin_required),
):
    """
    SSE (Server-Sent Events) endpoint for real-time chat list updates.

    Frontend connects to this endpoint to receive notifications when chat list changes.
    When notified, frontend should re-fetch chat list from GET /chats endpoint.

    Event Types:
    - chat_list_updated: Chat list has changed, refetch data
      - type: "public" (public chat changed, affects all org users)
      - type: "private" (private chat changed, affects only this user)

    Headers:
    - Authorization: Bearer {token} (required)
    - X-Organization-ID: {organization_id} (required)

    Returns:
    - SSE stream with chat update notifications

    Example Event:
    event: chat_list_updated
    data: {"event": "chat_list_updated", "type": "public", "timestamp": "2025-01-01T00:00:00Z"}

    Frontend Usage:
    ```javascript
    const eventSource = new EventSource('/api/chats/stream', {
        headers: {
            'Authorization': 'Bearer YOUR_TOKEN',
            'X-Organization-ID': 'YOUR_ORG_ID'
        }
    });

    eventSource.addEventListener('chat_list_updated', (e) => {
        const data = JSON.parse(e.data);
        // Re-fetch chat list
        fetchChats();
    });
    ```
    """
    from ..core.chat_sse_manager import chat_sse_manager

    organization_id = current_user.organization_id
    user_id = current_user.user_id

    async def event_generator():
        """Generate SSE events"""
        # Add connection
        queue = await chat_sse_manager.add_connection(organization_id, user_id)

        try:
            # Send initial connection event
            yield f"event: connected\ndata: {json.dumps({'status': 'connected', 'timestamp': datetime.utcnow().isoformat()})}\n\n"

            # Keep connection alive and send events
            while True:
                # Check if client disconnected
                if await request.is_disconnected():
                    logger.info(f"[SSE] Client disconnected: org={organization_id[:8]}... user={user_id[:8]}...")
                    break

                try:
                    # Wait for event with timeout (30 seconds for keepalive)
                    event_data = await asyncio.wait_for(queue.get(), timeout=30.0)

                    # Send event
                    event_type = event_data.get("event", "message")
                    yield f"event: {event_type}\ndata: {json.dumps(event_data)}\n\n"

                except asyncio.TimeoutError:
                    # Send keepalive comment
                    yield f": keepalive\n\n"

        except asyncio.CancelledError:
            logger.info(f"[SSE] Stream cancelled: org={organization_id[:8]}... user={user_id[:8]}...")
        except Exception as e:
            logger.error(f"[SSE] Stream error: {e}", exc_info=True)
        finally:
            # Remove connection
            await chat_sse_manager.remove_connection(organization_id, user_id)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"  # Disable nginx buffering
        }
    )


@router.get("/{chat_id}", response_model=ChatResponse)
async def get_chat(
    request: Request,
    chat_id: str,
    current_user: AuthResult = Depends(organization_admin_required),
):
    """
    Get a specific chat by ID.

    Returns full chat details including all messages.
    Permission check: User must be in the organization and have access to the chat
    (creator for private chats, or any org member for public chats).

    Headers:
    - Authorization: Bearer {token} (required)
    - X-Organization-ID: {organization_id} (required)

    Path Parameters:
    - chat_id: Chat UUID

    Returns:
    - Full chat object with messages array

    Errors:
    - 404: Chat not found or access denied
    """
    try:
        chat_uuid = uuid.UUID(chat_id)
        organization_id = uuid.UUID(current_user.organization_id)
        user_id = uuid.UUID(current_user.user_id)

        # Get chat with permission check
        async with AsyncSessionLocal() as db:
            chat = await ChatService.get_chat_by_id(
                chat_id=chat_uuid,
                organization_id=organization_id,
                user_id=user_id,
                load_messages=True,  # Explicitly load messages
                db=db,
            )

            if not chat:
                raise HTTPException(
                    status_code=404,
                    detail="Chat not found or access denied"
                )

            # Serialize within session to avoid DetachedInstanceError
            # Access messages while session is still active
            messages_data = None
            if chat.messages:
                from ..models.chat_schemas import ChatMessageResponse
                messages_data = [ChatMessageResponse.model_validate(msg) for msg in chat.messages]

            return ChatResponse(
                id=chat.id,
                organization_id=chat.organization_id,
                creator_id=chat.creator_id,
                title=chat.title,
                is_private=chat.is_private,
                running_id=chat.running_id,
                messages=messages_data,
                created_at=chat.created_at,
                updated_at=chat.updated_at,
                deleted_at=chat.deleted_at,
            )

    except ValueError as e:
        logger.error(f"Invalid UUID in get chat: {e}")
        raise HTTPException(status_code=400, detail=f"Invalid UUID format: {str(e)}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting chat: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get chat: {str(e)}"
        )


@router.patch("/{chat_id}", response_model=ChatResponse)
async def update_chat(
    request: Request,
    chat_id: str,
    payload: ChatUpdateRequest,
    current_user: AuthResult = Depends(organization_admin_required),
):
    """
    Update chat metadata and folder assignment.

    Permission rules:
    - Title updates: Only creator can update title for private chats
    - Privacy updates: Only creator can change is_private setting
    - Folder assignment: Any user can assign chat to their own custom folder

    Headers:
    - Authorization: Bearer {token} (required)
    - X-Organization-ID: {organization_id} (required)

    Path Parameters:
    - chat_id: Chat UUID

    Body (all optional):
    - title: Update chat title (creator only for private chats)
    - is_private: Change privacy setting (creator only)
                  true = only creator can view
                  false = all organization members can view
    - folder: Assign chat to a custom folder for current user
             Examples: "pinned", "archived", "work", "personal"
             Default folder (no assignment): "chats"

    Returns:
    - Updated chat object

    Errors:
    - 404: Chat not found or access denied
    - 403: No permission to update (e.g., non-creator updating privacy)
    """
    try:
        chat_uuid = uuid.UUID(chat_id)
        organization_id = uuid.UUID(current_user.organization_id)
        user_id = uuid.UUID(current_user.user_id)

        # Update chat
        async with AsyncSessionLocal() as db:
            chat = await ChatService.update_chat(
                chat_id=chat_uuid,
                organization_id=organization_id,
                user_id=user_id,
                updates=payload,
                db=db,
            )

            if not chat:
                raise HTTPException(
                    status_code=404,
                    detail="Chat not found or access denied"
                )

            # Commit the changes to database
            await db.commit()
            await db.refresh(chat)

            # Serialize within session to avoid DetachedInstanceError
            # Update endpoint doesn't need to return messages
            response_data = ChatResponse(
                id=chat.id,
                organization_id=chat.organization_id,
                creator_id=chat.creator_id,
                title=chat.title,
                is_private=chat.is_private,
                running_id=chat.running_id,
                messages=None,  # Don't load messages for update response
                created_at=chat.created_at,
                updated_at=chat.updated_at,
                deleted_at=chat.deleted_at,
            )

        return response_data

    except ValueError as e:
        logger.error(f"Invalid UUID in update chat: {e}")
        raise HTTPException(status_code=400, detail=f"Invalid UUID format: {str(e)}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating chat: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to update chat: {str(e)}"
        )


@router.delete("/{chat_id}")
async def delete_chat(
    request: Request,
    chat_id: str,
    current_user: AuthResult = Depends(organization_admin_required),
):
    """
    Soft delete a chat.

    Permission rules:
    - Private chats (is_private=true): Only creator can delete
    - Public chats (is_private=false): Any organization member can delete

    Sets deleted_at timestamp. Chat will no longer appear in listings
    but data is preserved for potential recovery.

    Headers:
    - Authorization: Bearer {token} (required)
    - X-Organization-ID: {organization_id} (required)

    Path Parameters:
    - chat_id: Chat UUID

    Returns:
    - success: True if deleted

    Errors:
    - 404: Chat not found or access denied
    - 403: No permission to delete (non-creator deleting private chat)
    """
    try:
        chat_uuid = uuid.UUID(chat_id)
        organization_id = uuid.UUID(current_user.organization_id)
        user_id = uuid.UUID(current_user.user_id)

        # Delete chat
        async with AsyncSessionLocal() as db:
            success = await ChatService.delete_chat(
                chat_id=chat_uuid,
                organization_id=organization_id,
                user_id=user_id,
                db=db,
            )

            if not success:
                raise HTTPException(
                    status_code=404,
                    detail="Chat not found or access denied"
                )

            # Commit the changes to database
            await db.commit()

        return {"success": True, "message": "Chat deleted successfully"}

    except ValueError as e:
        logger.error(f"Invalid UUID in delete chat: {e}")
        raise HTTPException(status_code=400, detail=f"Invalid UUID format: {str(e)}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting chat: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to delete chat: {str(e)}"
        )


# ==================== Message Operations ====================
# Note: Message creation and updates are managed by workflow execution.
# Manual message operations are not allowed via API.
# Messages are automatically created/updated during workflow runs.


@router.get("/{chat_id}/messages", response_model=MessageListResponse)
async def list_messages(
    request: Request,
    chat_id: str,
    current_user: AuthResult = Depends(organization_admin_required),
    limit: Optional[int] = Query(20, ge=1, le=1000, description="Maximum number of messages to return"),
    offset: int = Query(0, ge=0, description="Number of messages to skip"),
):
    """
    List messages from a chat with pagination.

    Returns messages in chronological order (oldest to newest).

    Important: The first message in the result will always be system or human.
    If the oldest message would be AI, it is automatically removed to ensure
    proper conversation flow. This means the actual returned count may be limit-1.

    Headers:
    - Authorization: Bearer {token} (required)
    - X-Organization-ID: {organization_id} (required)

    Path Parameters:
    - chat_id: Chat UUID

    Query Parameters:
    - limit: Maximum number of messages to return (default: 20, max: 1000)
    - offset: Number of messages to skip (default: 0)

    Returns:
    - messages: List of messages (oldest to newest)
    - total: Total number of messages in chat
    - limit: Limit applied to query
    - offset: Offset applied to query
    - has_next: Whether there are more messages
    - actual_count: Actual number of messages returned (may be less than limit)

    Errors:
    - 404: Chat not found or access denied
    """
    try:
        chat_uuid = uuid.UUID(chat_id)
        organization_id = uuid.UUID(current_user.organization_id)
        user_id = uuid.UUID(current_user.user_id)

        # Verify chat access first
        async with AsyncSessionLocal() as db:
            chat = await ChatService.get_chat_by_id(
                chat_id=chat_uuid,
                organization_id=organization_id,
                user_id=user_id,
                load_messages=False,  # Don't load messages, we'll fetch them separately
                db=db,
            )

            if not chat:
                raise HTTPException(
                    status_code=404,
                    detail="Chat not found or access denied"
                )

            # Fetch messages with pagination
            # Note: May return limit-1 if oldest message is AI
            messages = await ChatService.list_messages(
                chat_id=chat_uuid,
                limit=limit,
                offset=offset,
                db=db,
            )

        return MessageListResponse(
            messages=[ChatMessageResponse.model_validate(msg) for msg in messages],
            limit=limit,
            offset=offset,
        )

    except ValueError as e:
        logger.error(f"Invalid UUID in list messages: {e}")
        raise HTTPException(status_code=400, detail=f"Invalid UUID format: {str(e)}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error listing messages: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to list messages: {str(e)}"
        )
