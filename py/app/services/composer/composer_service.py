"""
Composer Service

High-level service for managing composer sessions and chat operations.
"""
import logging
import uuid
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone

from sqlalchemy import select, and_, func, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ...models.composer_chat import ComposerChat
from ...models.composer_chat_message import ComposerChatMessage
from ...models.composer_chat_workflow import ComposerChatWorkflow
from ...models.workflow import Workflow

logger = logging.getLogger(__name__)


class ComposerService:
    """
    Service for composer chat management.

    Handles:
    - Session creation and retrieval
    - Message management
    - Workflow snapshot management
    - Save/revert operations
    """

    @staticmethod
    async def create_composer_session(
        organization_id: uuid.UUID,
        creator_id: uuid.UUID,
        db: AsyncSession,
        workflow_id: Optional[uuid.UUID] = None,
        title: Optional[str] = None,
        kind: str = "composer",
    ) -> ComposerChat:
        """
        Create a new composer session.

        Track B: workflow_id is optional. When set, the chat is created
        focused on that workflow and a snapshot row is seeded in
        composer_chat_workflows. When None, the chat starts unfocused —
        composer will treat it as an org-scoped conversation until the
        user focuses on a workflow via PATCH /composer/chat/{id}/focus.

        Raises:
            ValueError: If a workflow_id is given but the workflow isn't
                found or doesn't belong to the organization.
        """
        workflow: Optional[Workflow] = None
        if workflow_id is not None:
            stmt = select(Workflow).where(Workflow.id == workflow_id)
            result = await db.execute(stmt)
            workflow = result.scalar_one_or_none()

            if not workflow:
                raise ValueError(f"Workflow {workflow_id} not found")

            if workflow.organization_id != organization_id:
                raise ValueError(
                    "Workflow does not belong to this organization"
                )

        chat_title = title or (
            "New Chat" if kind == "assistant"
            else (f"Composer: {workflow.name}" if workflow else "Composer")
        )
        composer_chat = ComposerChat(
            organization_id=organization_id,
            creator_id=creator_id,
            workflow_id=workflow_id,
            title=chat_title,
            kind=kind,
        )

        db.add(composer_chat)
        await db.flush()
        await db.refresh(composer_chat)

        # Seed the per-(chat, workflow) snapshot if a focus was provided.
        if workflow is not None:
            await ComposerService.touch_workflow(
                chat_id=composer_chat.id,
                workflow_id=workflow.id,
                snapshot=workflow.workflow_schema,
                db=db,
            )

        logger.info(
            "Created composer session %s (focus=%s)",
            composer_chat.id,
            workflow_id,
        )

        return composer_chat

    @staticmethod
    async def get_composer_chat(
        composer_chat_id: uuid.UUID,
        organization_id: uuid.UUID,
        db: AsyncSession,
        kind: Optional[str] = None,
    ) -> Optional[ComposerChat]:
        """
        Get a composer chat by ID.

        Args:
            composer_chat_id: Chat UUID
            organization_id: Organization UUID for access control
            db: Database session
            kind: When set ('composer'|'assistant'), restrict to that surface so
                an id from one surface can't be operated on via the other's
                endpoints (returns None on mismatch → 404).

        Returns:
            ComposerChat if found and accessible, None otherwise
        """
        conditions = [
            ComposerChat.id == composer_chat_id,
            ComposerChat.organization_id == organization_id,
            ComposerChat.deleted_at.is_(None),
        ]
        if kind is not None:
            conditions.append(ComposerChat.kind == kind)
        stmt = select(ComposerChat).where(and_(*conditions))
        result = await db.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    async def get_chat_messages(
        composer_chat_id: uuid.UUID,
        db: AsyncSession,
        limit: int = 100
    ) -> List[ComposerChatMessage]:
        """
        Get messages for a composer chat.

        Args:
            composer_chat_id: Chat UUID
            db: Database session
            limit: Max messages to return

        Returns:
            List of messages ordered by creation time
        """
        stmt = select(ComposerChatMessage).where(
            and_(
                ComposerChatMessage.composer_chat_id == composer_chat_id,
                ComposerChatMessage.deleted_at.is_(None)
            )
        ).order_by(ComposerChatMessage.created_at).limit(limit)

        result = await db.execute(stmt)
        return list(result.scalars().all())

    @staticmethod
    def _encode_message_cursor(msg: ComposerChatMessage) -> str:
        """Opaque cursor for message pagination: '<created_at_iso>|<id>'.

        A composite (created_at, id) cursor — NOT created_at alone — so a page
        boundary that lands between two messages sharing the same created_at can
        never drop or duplicate a row.
        """
        return f"{msg.created_at.isoformat()}|{msg.id}"

    @staticmethod
    def _decode_message_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
        """Parse a cursor produced by _encode_message_cursor. Raises ValueError on a malformed value."""
        created_raw, _, id_raw = cursor.rpartition("|")
        if not created_raw or not id_raw:
            raise ValueError("malformed message cursor")
        return datetime.fromisoformat(created_raw), uuid.UUID(id_raw)

    @staticmethod
    async def get_chat_messages_page(
        composer_chat_id: uuid.UUID,
        db: AsyncSession,
        limit: int = 30,
        before: Optional[str] = None,
    ) -> tuple[List[ComposerChatMessage], bool, Optional[str]]:
        """Fetch one page of a chat's messages, newest-first windowed but returned
        chronologically (ascending), for lazy upward pagination.

        - before=None  → the LATEST `limit` messages.
        - before=cursor → the `limit` messages immediately OLDER than the cursor.

        Returns (messages_ascending, has_more, next_before):
        - has_more: older messages exist beyond this page.
        - next_before: opaque cursor to fetch the next-older page (None when not has_more).

        Single indexed query (idx_composer_messages_chat_time on
        (composer_chat_id, created_at) WHERE deleted_at IS NULL). Fetches limit+1
        rows to detect has_more without a separate COUNT.
        """
        conditions = [
            ComposerChatMessage.composer_chat_id == composer_chat_id,
            ComposerChatMessage.deleted_at.is_(None),
        ]
        if before is not None:
            before_created_at, before_id = ComposerService._decode_message_cursor(before)
            # Row-value comparison: strictly older than the cursor, tie-broken by id.
            conditions.append(
                tuple_(ComposerChatMessage.created_at, ComposerChatMessage.id)
                < tuple_(before_created_at, before_id)
            )

        stmt = (
            select(ComposerChatMessage)
            .where(and_(*conditions))
            .order_by(
                ComposerChatMessage.created_at.desc(),
                ComposerChatMessage.id.desc(),
            )
            .limit(limit + 1)  # +1 sentinel to detect has_more
        )
        result = await db.execute(stmt)
        rows = list(result.scalars().all())  # newest-first

        has_more = len(rows) > limit
        if has_more:
            rows = rows[:limit]

        # rows is newest-first; the oldest of THIS page is the last element →
        # its cursor is where the next-older page begins.
        next_before = (
            ComposerService._encode_message_cursor(rows[-1]) if (has_more and rows) else None
        )

        rows.reverse()  # return chronological (ascending) for direct render
        return rows, has_more, next_before

    @staticmethod
    async def get_user_chats_version(
        organization_id: uuid.UUID,
        creator_id: uuid.UUID,
        db: AsyncSession,
        kind: Optional[str] = None,
    ) -> str:
        """Cheap weak-validator token for the user's chat list, for ETag/304.

        Token = '<count>-<max_updated_at_epoch_ms>'. Changes on any add (count+max),
        delete (count), or edit/rename (max_updated_at) within the user's chats of
        this kind. One indexed aggregate — used to short-circuit a full list fetch.
        """
        conditions = [
            ComposerChat.organization_id == organization_id,
            ComposerChat.creator_id == creator_id,
            ComposerChat.deleted_at.is_(None),
        ]
        if kind is not None:
            conditions.append(ComposerChat.kind == kind)

        row = (await db.execute(
            select(func.count(ComposerChat.id), func.max(ComposerChat.updated_at))
            .where(and_(*conditions))
        )).one()
        count, max_updated = row[0], row[1]
        epoch_ms = int(max_updated.timestamp() * 1000) if max_updated is not None else 0
        return f"{count}-{epoch_ms}"

    @staticmethod
    async def add_message(
        composer_chat_id: uuid.UUID,
        role: str,
        content: Any,
        db: AsyncSession,
        thinking: Optional[Dict[str, Any]] = None,
        workflow_changes: Optional[Dict[str, Any]] = None,
        run_id: Optional[str] = None,
        running_status: Optional[str] = None,
    ) -> ComposerChatMessage:
        """
        Add a message to composer chat.

        Args:
            composer_chat_id: Chat UUID
            role: Message role (human, ai, system)
            content: Message content
            db: Database session
            thinking: AI reasoning data (optional)
            workflow_changes: Workflow changes tracking (optional)
            run_id: Execution run ID (optional)
            running_status: Execution status (optional)

        Returns:
            Created message
        """
        # Normalize content to list format
        if isinstance(content, str):
            content_list = [{"type": "text", "text": content}]
        elif isinstance(content, list):
            content_list = content
        else:
            content_list = [{"type": "data", "data": content}]

        message = ComposerChatMessage(
            composer_chat_id=composer_chat_id,
            role=role,
            content=content_list,
            thinking=thinking,
            workflow_changes=workflow_changes,
            run_id=run_id,
            running_status=running_status
        )

        db.add(message)
        await db.flush()

        return message

    @staticmethod
    async def update_message(
        message_id: uuid.UUID,
        db: AsyncSession,
        content: Optional[Any] = None,
        thinking: Optional[Dict[str, Any]] = None,
        workflow_changes: Optional[Dict[str, Any]] = None,
        running_status: Optional[str] = None,
        append_content: bool = False,
    ) -> Optional[ComposerChatMessage]:
        """
        Update an existing message.

        Args:
            message_id: Message UUID
            db: Database session
            content: New content (optional)
            thinking: New thinking data (optional)
            workflow_changes: New workflow changes (optional)
            running_status: New status (optional)
            append_content: If True, append to existing content

        Returns:
            Updated message or None if not found
        """
        stmt = select(ComposerChatMessage).where(
            ComposerChatMessage.id == message_id
        )
        result = await db.execute(stmt)
        message = result.scalar_one_or_none()

        if not message:
            return None

        if content is not None:
            if append_content and isinstance(message.content, list):
                if isinstance(content, str):
                    content = [{"type": "text", "text": content}]
                elif not isinstance(content, list):
                    content = [content]
                message.content = message.content + content
            else:
                if isinstance(content, str):
                    message.content = [{"type": "text", "text": content}]
                elif isinstance(content, list):
                    message.content = content
                else:
                    message.content = [{"type": "data", "data": content}]

        if thinking is not None:
            message.thinking = thinking

        if workflow_changes is not None:
            message.workflow_changes = workflow_changes

        if running_status is not None:
            message.running_status = running_status

        message.updated_at = datetime.now(timezone.utc)

        return message

    @staticmethod
    async def set_running(
        composer_chat_id: uuid.UUID,
        run_id: str,
        db: AsyncSession
    ) -> None:
        """
        Set composer chat running state.

        Args:
            composer_chat_id: Chat UUID
            run_id: Current run ID
            db: Database session
        """
        stmt = select(ComposerChat).where(ComposerChat.id == composer_chat_id)
        result = await db.execute(stmt)
        chat = result.scalar_one_or_none()

        if chat:
            chat.running_id = run_id
            chat.updated_at = datetime.now(timezone.utc)

    @staticmethod
    async def clear_running(
        composer_chat_id: uuid.UUID,
        db: AsyncSession,
        expected_run_id: Optional[str] = None
    ) -> None:
        """
        Clear composer chat running state.

        Args:
            composer_chat_id: Chat UUID
            db: Database session
            expected_run_id: Compare-and-clear guard. When provided, the
                running_id is nulled ONLY if it still equals this run id, so a
                just-finished/cancelled run cannot wipe the running_id of a
                NEWER run started on the same chat (cancel-then-restart race —
                a zombie executor's terminal handler must not orphan run B).
                When None, clears unconditionally (legacy behavior).
        """
        stmt = select(ComposerChat).where(ComposerChat.id == composer_chat_id)
        result = await db.execute(stmt)
        chat = result.scalar_one_or_none()

        if chat and (
            expected_run_id is None or chat.running_id == expected_run_id
        ):
            chat.running_id = None
            chat.updated_at = datetime.now(timezone.utc)

    @staticmethod
    def has_live_run(chat: ComposerChat, max_age_seconds: int = 660) -> bool:
        """
        True if this chat has a running_id recent enough to still be a LIVE
        in-flight run — used by the per-chat concurrency guard on POST /chat to
        reject a second concurrent turn (the agent keys its LangGraph
        checkpointer on thread_id=chat.id and all turns append to ONE message
        stream, so two concurrent runs would corrupt each other).

        A run lives at most DEFAULT_TIMEOUT (600s) before asyncio.wait_for kills
        it, and set_running stamps updated_at at run start, so a running_id older
        than that window (default 660s = 600 + 60 margin) is an ORPHAN left by a
        crash / container restart (the executor's finally never ran). Returning
        False for an orphan lets the guard SELF-HEAL — the caller's set_running
        overwrites the stale id — instead of permanently locking the user out of
        the chat. Recovery is also immediate via POST /chat/{id}/cancel.

        Reads the committed Postgres running_id (not Redis), so it is race-safe
        against a concurrent double-submit: the starting POST commits running_id
        before it returns, so a near-simultaneous second POST sees a fresh id and
        is blocked (no few-hundred-ms window like a Redis-status check would
        have, since the run writes its first Redis status only after agent setup).
        """
        if chat.running_id is None:
            return False
        updated = chat.updated_at
        if updated is None:
            return True  # running but no timestamp → treat as live (don't heal)
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        return (
            datetime.now(timezone.utc) - updated
        ).total_seconds() < max_age_seconds

    @staticmethod
    async def lock_chat_row(
        composer_chat_id: uuid.UUID, db: AsyncSession
    ) -> Optional["ComposerChat"]:
        """
        SELECT ... FOR UPDATE the chat row and return the locked instance (None
        if gone). The row lock is held until THIS request's transaction commits
        or rolls back, so the per-chat concurrency guard — the has_live_run check
        plus the set_running claim that follows — becomes one ATOMIC critical
        section: two near-simultaneous turns on the same chat can no longer both
        pass the check and both start (which would corrupt the shared LangGraph
        thread). A concurrent POST blocks here until the holder commits, then
        reads the now-set running_id and is rejected with 409. The rate limiter uses only
        Valkey, so the lock survives until the update commits. A concurrent
        request only has to wait if it attempts to write to
        the SAME chat (per-row), so there is no cross-chat / deadlock surface.

        Relies on the engine's default READ COMMITTED isolation: a blocked
        FOR UPDATE re-reads the LATEST committed row once the holder commits, so
        the waiter sees the freshly-set running_id. If the engine is ever switched
        to REPEATABLE READ / SERIALIZABLE, revisit this (the waiter would instead
        see its snapshot / hit a serialization error).
        """
        stmt = (
            select(ComposerChat)
            .where(ComposerChat.id == composer_chat_id)
            .with_for_update()
        )
        result = await db.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    async def set_pending_changes(
        composer_chat_id: uuid.UUID,
        has_changes: bool,
        db: AsyncSession
    ) -> None:
        """
        Set has_pending_changes flag on composer chat.

        Called when apply_workflow_changes tool succeeds.

        Args:
            composer_chat_id: Chat UUID
            has_changes: True if there are unsaved changes
            db: Database session
        """
        stmt = select(ComposerChat).where(ComposerChat.id == composer_chat_id)
        result = await db.execute(stmt)
        chat = result.scalar_one_or_none()

        if chat:
            chat.has_pending_changes = has_changes
            chat.updated_at = datetime.now(timezone.utc)

    @staticmethod
    async def save_workflow_changes(
        composer_chat_id: uuid.UUID,
        organization_id: uuid.UUID,
        workflow_id: uuid.UUID,
        db: AsyncSession,
    ) -> Dict[str, Any]:
        """
        Confirm workflow changes by refreshing the per-(chat, workflow)
        snapshot in composer_chat_workflows.

        Track B: workflow_id is now an explicit argument — the tool layer
        passes the chat's focused workflow (or in future Track C work,
        a referenced workflow that was edited). Multi-workflow turns may
        call this multiple times, once per touched workflow.

        Raises:
            ValueError: If chat or workflow not found.
        """
        stmt = select(ComposerChat).where(
            and_(
                ComposerChat.id == composer_chat_id,
                ComposerChat.organization_id == organization_id,
            )
        )
        result = await db.execute(stmt)
        chat = result.scalar_one_or_none()

        if not chat:
            raise ValueError("Composer chat not found")

        workflow_stmt = select(Workflow).where(Workflow.id == workflow_id)
        workflow_result = await db.execute(workflow_stmt)
        workflow = workflow_result.scalar_one_or_none()

        if not workflow:
            raise ValueError("Workflow not found")

        if workflow.organization_id != organization_id:
            raise ValueError("Workflow does not belong to this organization")

        await ComposerService.touch_workflow(
            chat_id=composer_chat_id,
            workflow_id=workflow_id,
            snapshot=workflow.workflow_schema,
            db=db,
        )
        chat.has_pending_changes = False

        logger.info(
            "Saved workflow changes for chat=%s workflow=%s",
            composer_chat_id, workflow_id,
        )

        return {
            "saved": True,
            "workflow_id": str(workflow.id),
            "workflow_name": workflow.name,
        }

    @staticmethod
    async def revert_workflow_changes(
        composer_chat_id: uuid.UUID,
        organization_id: uuid.UUID,
        workflow_id: uuid.UUID,
        db: AsyncSession,
    ) -> Dict[str, Any]:
        """
        Revert a specific workflow to its stored snapshot.

        Track B: workflow_id is explicit. The snapshot lives in
        composer_chat_workflows under the (chat_id, workflow_id) tuple;
        revert is a no-op when no such row exists.

        Raises:
            ValueError: If chat, workflow, or per-(chat, workflow)
                snapshot not found.
        """
        stmt = select(ComposerChat).where(
            and_(
                ComposerChat.id == composer_chat_id,
                ComposerChat.organization_id == organization_id,
            )
        )
        result = await db.execute(stmt)
        chat = result.scalar_one_or_none()

        if not chat:
            raise ValueError("Composer chat not found")

        ccw_stmt = select(ComposerChatWorkflow).where(
            and_(
                ComposerChatWorkflow.chat_id == composer_chat_id,
                ComposerChatWorkflow.workflow_id == workflow_id,
            )
        )
        ccw_row = (await db.execute(ccw_stmt)).scalar_one_or_none()
        if ccw_row is None or ccw_row.snapshot is None:
            raise ValueError(
                "No snapshot available for this (chat, workflow) pair"
            )

        workflow_stmt = select(Workflow).where(Workflow.id == workflow_id)
        workflow_result = await db.execute(workflow_stmt)
        workflow = workflow_result.scalar_one_or_none()

        if not workflow:
            raise ValueError("Workflow not found")

        if workflow.organization_id != organization_id:
            raise ValueError("Workflow does not belong to this organization")

        workflow.workflow_schema = ccw_row.snapshot
        workflow.updated_at = datetime.now(timezone.utc)
        chat.has_pending_changes = False

        logger.info(
            "Reverted workflow changes for chat=%s workflow=%s",
            composer_chat_id, workflow_id,
        )

        return {
            "reverted": True,
            "workflow_id": str(workflow.id),
            "workflow_name": workflow.name,
        }

    # NOTE: get_workflow_composer_history (workflow-scoped) was removed in B6 —
    # superseded by list_user_chats (user-scoped GET /composer/chats) in Track B.

    # ==================== Track B: independence helpers ====================

    @staticmethod
    async def touch_workflow(
        chat_id: uuid.UUID,
        workflow_id: uuid.UUID,
        snapshot: Any,
        db: AsyncSession,
    ) -> None:
        """
        Upsert the per-(chat, workflow) snapshot row.

        Called whenever composer reads or writes a workflow's schema in
        a given chat — focused or (Track C) referenced. Snapshot is
        replaced on every call; last_accessed_at is bumped.
        """
        stmt = pg_insert(ComposerChatWorkflow.__table__).values(
            chat_id=chat_id,
            workflow_id=workflow_id,
            snapshot=snapshot,
        ).on_conflict_do_update(
            index_elements=["chat_id", "workflow_id"],
            set_={
                "snapshot": snapshot,
                "last_accessed_at": func.now(),
            },
        )
        await db.execute(stmt)

    @staticmethod
    async def set_chat_focus(
        composer_chat_id: uuid.UUID,
        organization_id: uuid.UUID,
        workflow_id: Optional[uuid.UUID],
        db: AsyncSession,
    ) -> ComposerChat:
        """
        Set or clear the focused workflow on a composer chat.

        Track B: focus is set ONLY via this method (called by
        PATCH /composer/chat/{id}/focus). Never inferred from user
        message content — that's the Track C reference system.
        """
        stmt = select(ComposerChat).where(
            and_(
                ComposerChat.id == composer_chat_id,
                ComposerChat.organization_id == organization_id,
            )
        )
        chat = (await db.execute(stmt)).scalar_one_or_none()
        if not chat:
            raise ValueError("Composer chat not found")

        if workflow_id is not None:
            wf_stmt = select(Workflow).where(Workflow.id == workflow_id)
            workflow = (await db.execute(wf_stmt)).scalar_one_or_none()
            if not workflow:
                raise ValueError(f"Workflow {workflow_id} not found")
            if workflow.organization_id != organization_id:
                raise ValueError(
                    "Workflow does not belong to this organization"
                )
            await ComposerService.touch_workflow(
                chat_id=composer_chat_id,
                workflow_id=workflow_id,
                snapshot=workflow.workflow_schema,
                db=db,
            )

        chat.workflow_id = workflow_id
        chat.updated_at = datetime.now(timezone.utc)
        logger.info(
            "Set focus for chat=%s -> workflow=%s",
            composer_chat_id, workflow_id,
        )
        return chat

    @staticmethod
    async def list_user_chats(
        organization_id: uuid.UUID,
        creator_id: uuid.UUID,
        db: AsyncSession,
        limit: int = 20,
        before_updated_at: Optional[datetime] = None,
        kind: Optional[str] = None,
    ) -> List[ComposerChat]:
        """
        User-scoped composer chat list (Track B).

        Returns every composer chat the user created in this
        organization, regardless of focus or touched workflows. Cursor
        pagination: pass the previous page's tail `updated_at` as
        `before_updated_at`. `kind` restricts to one surface so the builder's
        chat picker and the assistant's chat list don't mix (uses the
        idx_composer_chats_creator_kind_updated partial index).
        """
        conditions = [
            ComposerChat.organization_id == organization_id,
            ComposerChat.creator_id == creator_id,
            ComposerChat.deleted_at.is_(None),
        ]
        if kind is not None:
            conditions.append(ComposerChat.kind == kind)
        if before_updated_at is not None:
            conditions.append(ComposerChat.updated_at < before_updated_at)

        stmt = (
            select(ComposerChat)
            .where(and_(*conditions))
            .order_by(ComposerChat.updated_at.desc())
            .limit(limit)
        )
        result = await db.execute(stmt)
        return list(result.scalars().all())

    @staticmethod
    async def get_chat_workflow_snapshot(
        composer_chat_id: uuid.UUID,
        workflow_id: uuid.UUID,
        db: AsyncSession,
    ) -> Optional[ComposerChatWorkflow]:
        """Read the (chat, workflow) snapshot row, or None if not touched."""
        stmt = select(ComposerChatWorkflow).where(
            and_(
                ComposerChatWorkflow.chat_id == composer_chat_id,
                ComposerChatWorkflow.workflow_id == workflow_id,
            )
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def list_chat_touched_workflows(
        composer_chat_id: uuid.UUID,
        db: AsyncSession,
    ) -> List[uuid.UUID]:
        """Return the workflow_ids this chat has interacted with (recent first)."""
        stmt = (
            select(ComposerChatWorkflow.workflow_id)
            .where(ComposerChatWorkflow.chat_id == composer_chat_id)
            .order_by(ComposerChatWorkflow.last_accessed_at.desc())
        )
        result = await db.execute(stmt)
        return list(result.scalars().all())

    @staticmethod
    async def delete_composer_chat(
        composer_chat_id: uuid.UUID,
        organization_id: uuid.UUID,
        db: AsyncSession,
        hard_delete: bool = False,
        kind: Optional[str] = None,
    ) -> bool:
        """
        Delete a composer chat.

        Args:
            composer_chat_id: Chat UUID
            organization_id: Organization UUID for access control
            db: Database session
            hard_delete: If True, permanently delete; otherwise soft delete
            kind: When set, restrict to that surface (cross-surface delete 404s).

        Returns:
            True if deleted, False if not found
        """
        conditions = [
            ComposerChat.id == composer_chat_id,
            ComposerChat.organization_id == organization_id,
        ]
        if kind is not None:
            conditions.append(ComposerChat.kind == kind)
        stmt = select(ComposerChat).where(and_(*conditions))
        result = await db.execute(stmt)
        chat = result.scalar_one_or_none()

        if not chat:
            return False

        if hard_delete:
            await db.delete(chat)
        else:
            chat.deleted_at = datetime.now(timezone.utc)

        return True
