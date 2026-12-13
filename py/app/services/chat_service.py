"""
Chat Service for conversation history management with LangGraph integration

Handles CRUD operations for chat conversations and messages.
Messages are stored in separate chat_messages table for scalability.
"""
import logging
import uuid
from typing import Dict, Any, Optional, List
from sqlalchemy import select, func, and_, or_, desc, asc
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.attributes import flag_modified
from datetime import datetime, timezone

from ..core.database import AsyncSessionLocal
from ..models.chat import Chat
from ..models.chat_message import ChatMessage
from ..models.chat_schemas import (
    ChatCreateRequest,
    ChatUpdateRequest,
    ChatResponse,
    ChatListItem,
    ChatListResponse,
    ChatFilterParams,
    RunningStatus,
)


logger = logging.getLogger(__name__)


class ChatService:
    """Service for chat conversation and message management"""

    # ==================== Chat CRUD Operations ====================

    @staticmethod
    async def create_chat(
        *,
        organization_id: uuid.UUID,
        creator_id: uuid.UUID,
        title: Optional[str] = None,
        is_private: bool = False,
        db: Optional[AsyncSession] = None,
    ) -> Chat:
        """
        Create a new chat conversation.

        Args:
            organization_id: Organization that owns the chat
            creator_id: User who created the chat
            title: Chat title (auto-generated if None)
            is_private: Privacy flag
            db: Database session (creates new if None)

        Returns:
            Created Chat object
        """
        should_close_session = db is None
        if db is None:
            db = AsyncSessionLocal()

        try:
            # Use default title if not provided
            if title is None:
                title = "New Chat"

            # Create chat
            chat = Chat(
                organization_id=organization_id,
                creator_id=creator_id,
                title=title,
                is_private=is_private,
            )

            db.add(chat)

            # Always flush to get the ID, commit only if we own the session
            await db.flush()
            await db.refresh(chat)

            if should_close_session:
                await db.commit()

            logger.info(f"✅ Created chat {chat.id} for organization {organization_id}")
            return chat

        except Exception as e:
            if should_close_session:
                await db.rollback()
            logger.error(f"❌ Failed to create chat: {e}", exc_info=True)
            raise
        finally:
            if should_close_session:
                await db.close()

    @staticmethod
    async def get_chat_by_id(
        *,
        chat_id: uuid.UUID,
        organization_id: uuid.UUID,
        user_id: Optional[uuid.UUID] = None,
        include_deleted: bool = False,
        load_messages: bool = True,
        db: Optional[AsyncSession] = None,
    ) -> Optional[Chat]:
        """
        Get chat by ID with permission checks.

        Args:
            chat_id: Chat ID to retrieve
            organization_id: Organization ID for validation
            user_id: User ID for private chat access check
            include_deleted: Include soft-deleted chats
            load_messages: Eager load chat messages
            db: Database session

        Returns:
            Chat object or None if not found or no permission
        """
        should_close_session = db is None
        if db is None:
            db = AsyncSessionLocal()

        try:
            # Build query
            query = select(Chat).where(
                and_(
                    Chat.id == chat_id,
                    Chat.organization_id == organization_id,
                )
            )

            # Eager load messages if requested
            if load_messages:
                query = query.options(selectinload(Chat.messages))

            # Exclude deleted chats
            if not include_deleted:
                query = query.where(Chat.deleted_at.is_(None))

            result = await db.execute(query)
            chat = result.scalar_one_or_none()

            # Permission check for private chats
            if chat and chat.is_private and user_id and chat.creator_id != user_id:
                logger.warning(f"⚠️ User {user_id} attempted to access private chat {chat_id}")
                return None

            return chat

        finally:
            if should_close_session:
                await db.close()

    @staticmethod
    async def list_chats(
        *,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        db: Optional[AsyncSession] = None,
    ) -> ChatListResponse:
        """
        List chats grouped by user-specific folders with Redis caching.

        Caching Strategy (3 scenarios):
        1. Both caches missing -> Query all from DB -> Cache both
        2. Only public cache exists -> Query private from DB -> Cache private -> Merge
        3. Only private cache exists -> Query public from DB -> Cache public -> Merge
        4. Both caches exist -> Return merged from cache

        Cache Keys:
        - Public: chat_cache:org:{org_id}
        - Private: chat_cache:org:{org_id}:user:{user_id}

        Args:
            organization_id: Organization ID
            user_id: User ID (required for folder assignments and private chats)
            db: Database session

        Returns:
            ChatListResponse with chats grouped by folders
            Example: {"chats": [...], "pinned": [...], "archived": [...]}
        """
        from ..core.redis_client import redis_client

        should_close_session = db is None
        if db is None:
            db = AsyncSessionLocal()

        try:
            org_id_str = str(organization_id)
            user_id_str = str(user_id)

            # Step 1: Check both caches
            public_cache = await redis_client.get_public_chat_cache(org_id_str)
            private_cache = await redis_client.get_private_chat_cache(org_id_str, user_id_str)

            public_chats = []
            private_chats = []

            # Scenario 4: Both caches exist
            if public_cache is not None and private_cache is not None:
                logger.info(f"[Cache] HIT: Both public and private cache for org {org_id_str[:8]}... user {user_id_str[:8]}...")
                public_chats = public_cache
                private_chats = private_cache

            # Scenario 1: Both caches missing
            elif public_cache is None and private_cache is None:
                logger.info(f"[Cache] MISS: Both caches for org {org_id_str[:8]}... user {user_id_str[:8]}...")

                # Acquire lock to prevent cache stampede
                # Use organization-wide lock since we're querying both public and private
                lock_key = f"lock:chat_list:org:{org_id_str}"
                lock_acquired = await redis_client.acquire_lock(lock_key, timeout_seconds=10)

                try:
                    if not lock_acquired:
                        # Lock held by another process, wait and check cache again
                        import asyncio
                        await asyncio.sleep(0.5)
                        logger.debug(f"[Cache Lock] Lock not acquired, checking cache again for org {org_id_str[:8]}...")

                        # Double-check: Another process might have populated cache
                        public_cache = await redis_client.get_public_chat_cache(org_id_str)
                        private_cache = await redis_client.get_private_chat_cache(org_id_str, user_id_str)

                        if public_cache is not None and private_cache is not None:
                            logger.info(f"[Cache Lock] Cache populated by another process for org {org_id_str[:8]}...")
                            public_chats = public_cache
                            private_chats = private_cache
                        else:
                            # Cache still missing, proceed without lock (fallback)
                            logger.warning(f"[Cache Lock] Lock not acquired and cache still missing, proceeding anyway for org {org_id_str[:8]}...")
                            all_chats = await ChatService._query_chats_from_db(
                                organization_id=organization_id,
                                user_id=user_id,
                                is_private_filter=None,
                                db=db,
                            )
                            for chat in all_chats:
                                chat_dict = ChatService._chat_to_dict(chat)
                                if chat.is_private:
                                    private_chats.append(chat_dict)
                                else:
                                    public_chats.append(chat_dict)
                            await redis_client.set_public_chat_cache(org_id_str, public_chats)
                            await redis_client.set_private_chat_cache(org_id_str, user_id_str, private_chats)
                    else:
                        # Lock acquired, double-check cache before querying DB
                        logger.debug(f"[Cache Lock] Lock acquired, double-checking cache for org {org_id_str[:8]}...")
                        public_cache = await redis_client.get_public_chat_cache(org_id_str)
                        private_cache = await redis_client.get_private_chat_cache(org_id_str, user_id_str)

                        if public_cache is not None and private_cache is not None:
                            # Another process populated cache before we acquired lock
                            logger.info(f"[Cache Lock] Cache populated before lock acquisition for org {org_id_str[:8]}...")
                            public_chats = public_cache
                            private_chats = private_cache
                        else:
                            # Cache truly missing, query from DB
                            logger.info(f"[Cache Lock] Querying DB with lock for org {org_id_str[:8]}...")
                            all_chats = await ChatService._query_chats_from_db(
                                organization_id=organization_id,
                                user_id=user_id,
                                is_private_filter=None,  # Get both
                                db=db,
                            )

                            # Separate public and private
                            for chat in all_chats:
                                chat_dict = ChatService._chat_to_dict(chat)
                                if chat.is_private:
                                    private_chats.append(chat_dict)
                                else:
                                    public_chats.append(chat_dict)

                            # Cache both
                            await redis_client.set_public_chat_cache(org_id_str, public_chats)
                            await redis_client.set_private_chat_cache(org_id_str, user_id_str, private_chats)
                            logger.info(f"[Cache Lock] Cached both public and private chats for org {org_id_str[:8]}...")

                finally:
                    # Always release lock if we acquired it
                    if lock_acquired:
                        await redis_client.release_lock(lock_key)

            # Scenario 2: Only public cache exists
            elif public_cache is not None and private_cache is None:
                logger.info(f"[Cache] PARTIAL HIT: Public cache exists, querying private for org {org_id_str[:8]}... user {user_id_str[:8]}...")
                public_chats = public_cache

                # Acquire user-specific lock for private chat cache
                lock_key = f"lock:chat_list:org:{org_id_str}:user:{user_id_str}"
                lock_acquired = await redis_client.acquire_lock(lock_key, timeout_seconds=10)

                try:
                    if not lock_acquired:
                        # Lock held by another process, wait and check cache again
                        import asyncio
                        await asyncio.sleep(0.5)
                        logger.debug(f"[Cache Lock] Lock not acquired, checking private cache again for user {user_id_str[:8]}...")

                        # Double-check: Another process might have populated cache
                        private_cache = await redis_client.get_private_chat_cache(org_id_str, user_id_str)

                        if private_cache is not None:
                            logger.info(f"[Cache Lock] Private cache populated by another process for user {user_id_str[:8]}...")
                            private_chats = private_cache
                        else:
                            # Cache still missing, proceed without lock (fallback)
                            logger.warning(f"[Cache Lock] Lock not acquired and private cache still missing, proceeding anyway for user {user_id_str[:8]}...")
                            private_chats_db = await ChatService._query_chats_from_db(
                                organization_id=organization_id,
                                user_id=user_id,
                                is_private_filter=True,
                                db=db,
                            )
                            private_chats = [ChatService._chat_to_dict(chat) for chat in private_chats_db]
                            await redis_client.set_private_chat_cache(org_id_str, user_id_str, private_chats)
                    else:
                        # Lock acquired, double-check cache before querying DB
                        logger.debug(f"[Cache Lock] Lock acquired, double-checking private cache for user {user_id_str[:8]}...")
                        private_cache = await redis_client.get_private_chat_cache(org_id_str, user_id_str)

                        if private_cache is not None:
                            # Another process populated cache before we acquired lock
                            logger.info(f"[Cache Lock] Private cache populated before lock acquisition for user {user_id_str[:8]}...")
                            private_chats = private_cache
                        else:
                            # Cache truly missing, query from DB
                            logger.info(f"[Cache Lock] Querying private chats with lock for user {user_id_str[:8]}...")
                            private_chats_db = await ChatService._query_chats_from_db(
                                organization_id=organization_id,
                                user_id=user_id,
                                is_private_filter=True,
                                db=db,
                            )

                            # Convert to dicts
                            private_chats = [ChatService._chat_to_dict(chat) for chat in private_chats_db]

                            # Cache private
                            await redis_client.set_private_chat_cache(org_id_str, user_id_str, private_chats)
                            logger.info(f"[Cache Lock] Cached private chats for user {user_id_str[:8]}...")

                finally:
                    # Always release lock if we acquired it
                    if lock_acquired:
                        await redis_client.release_lock(lock_key)

            # Scenario 3: Only private cache exists
            elif public_cache is None and private_cache is not None:
                logger.info(f"[Cache] PARTIAL HIT: Private cache exists, querying public for org {org_id_str[:8]}... user {user_id_str[:8]}...")
                private_chats = private_cache

                # Acquire organization-wide lock for public chat cache
                lock_key = f"lock:chat_list:org:{org_id_str}"
                lock_acquired = await redis_client.acquire_lock(lock_key, timeout_seconds=10)

                try:
                    if not lock_acquired:
                        # Lock held by another process, wait and check cache again
                        import asyncio
                        await asyncio.sleep(0.5)
                        logger.debug(f"[Cache Lock] Lock not acquired, checking public cache again for org {org_id_str[:8]}...")

                        # Double-check: Another process might have populated cache
                        public_cache = await redis_client.get_public_chat_cache(org_id_str)

                        if public_cache is not None:
                            logger.info(f"[Cache Lock] Public cache populated by another process for org {org_id_str[:8]}...")
                            public_chats = public_cache
                        else:
                            # Cache still missing, proceed without lock (fallback)
                            logger.warning(f"[Cache Lock] Lock not acquired and public cache still missing, proceeding anyway for org {org_id_str[:8]}...")
                            public_chats_db = await ChatService._query_chats_from_db(
                                organization_id=organization_id,
                                user_id=user_id,
                                is_private_filter=False,
                                db=db,
                            )
                            public_chats = [ChatService._chat_to_dict(chat) for chat in public_chats_db]
                            await redis_client.set_public_chat_cache(org_id_str, public_chats)
                    else:
                        # Lock acquired, double-check cache before querying DB
                        logger.debug(f"[Cache Lock] Lock acquired, double-checking public cache for org {org_id_str[:8]}...")
                        public_cache = await redis_client.get_public_chat_cache(org_id_str)

                        if public_cache is not None:
                            # Another process populated cache before we acquired lock
                            logger.info(f"[Cache Lock] Public cache populated before lock acquisition for org {org_id_str[:8]}...")
                            public_chats = public_cache
                        else:
                            # Cache truly missing, query from DB
                            logger.info(f"[Cache Lock] Querying public chats with lock for org {org_id_str[:8]}...")
                            public_chats_db = await ChatService._query_chats_from_db(
                                organization_id=organization_id,
                                user_id=user_id,
                                is_private_filter=False,
                                db=db,
                            )

                            # Convert to dicts
                            public_chats = [ChatService._chat_to_dict(chat) for chat in public_chats_db]

                            # Cache public
                            await redis_client.set_public_chat_cache(org_id_str, public_chats)
                            logger.info(f"[Cache Lock] Cached public chats for org {org_id_str[:8]}...")

                finally:
                    # Always release lock if we acquired it
                    if lock_acquired:
                        await redis_client.release_lock(lock_key)

            # Step 2: Merge public and private chats
            all_chats_dicts = public_chats + private_chats

            # Step 3: Group by user-specific folders
            folders_dict = ChatService._group_chats_by_folders(all_chats_dicts, user_id)

            # Return ChatListResponse with dynamic folders
            return ChatListResponse(**folders_dict)

        finally:
            if should_close_session:
                await db.close()

    @staticmethod
    async def _query_chats_from_db(
        *,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        is_private_filter: Optional[bool],
        db: AsyncSession,
    ) -> List[Chat]:
        """
        Internal method to query chats from database.

        Args:
            organization_id: Organization ID
            user_id: User ID for permission filtering
            is_private_filter: None (all), True (only private), False (only public)
            db: Database session

        Returns:
            List of Chat objects
        """
        # Base query
        query = select(Chat).where(Chat.organization_id == organization_id)

        # Exclude deleted chats
        query = query.where(Chat.deleted_at.is_(None))

        # Privacy filter
        if is_private_filter is None:
            # All chats (permission check: non-private OR creator's private)
            query = query.where(
                or_(
                    Chat.is_private.is_(False),
                    and_(Chat.is_private.is_(True), Chat.creator_id == user_id),
                )
            )
        elif is_private_filter is True:
            # Only private chats (must be creator)
            query = query.where(
                and_(
                    Chat.is_private.is_(True),
                    Chat.creator_id == user_id,
                )
            )
        else:
            # Only public chats
            query = query.where(Chat.is_private.is_(False))

        # Sort by updated_at DESC
        query = query.order_by(desc(Chat.updated_at))

        # Execute query
        result = await db.execute(query)
        return result.scalars().all()

    @staticmethod
    def _chat_to_dict(chat: Chat) -> dict:
        """
        Convert Chat object to dictionary for caching.

        Args:
            chat: Chat object

        Returns:
            Dictionary representation (DB raw format)
        """
        return {
            "id": str(chat.id),
            "title": chat.title,
            "creator_id": str(chat.creator_id) if chat.creator_id else None,
            "is_private": chat.is_private,
            "running_id": chat.running_id,
            "created_at": chat.created_at.isoformat() if chat.created_at else None,
            "updated_at": chat.updated_at.isoformat() if chat.updated_at else None,
            "custom_folders": chat.custom_folders,  # Keep JSONB as-is
        }

    @staticmethod
    def _group_chats_by_folders(chats_dicts: List[dict], user_id: uuid.UUID) -> dict:
        """
        Group chats by user-specific folders.

        Args:
            chats_dicts: List of chat dictionaries (from cache or DB)
            user_id: User ID to check folder assignments

        Returns:
            Dictionary with folder names as keys and chat lists as values
        """
        from datetime import datetime
        folders_dict = {}

        for chat_dict in chats_dicts:
            # Create ChatListItem
            chat_item = ChatListItem(
                id=uuid.UUID(chat_dict["id"]),
                title=chat_dict["title"],
                creator_id=uuid.UUID(chat_dict["creator_id"]) if chat_dict.get("creator_id") else None,
                is_private=chat_dict["is_private"],
                running_id=chat_dict.get("running_id"),
                created_at=datetime.fromisoformat(chat_dict["created_at"]) if chat_dict.get("created_at") else datetime.utcnow(),
                updated_at=datetime.fromisoformat(chat_dict["updated_at"]) if chat_dict.get("updated_at") else datetime.utcnow(),
            )

            # Find user's folder assignment
            user_folder = "chats"  # Default folder
            custom_folders = chat_dict.get("custom_folders")
            if custom_folders:
                for folder_assignment in custom_folders:
                    if folder_assignment.get("user_id") == str(user_id):
                        user_folder = folder_assignment.get("folder", "chats")
                        break

            # Add to appropriate folder
            if user_folder not in folders_dict:
                folders_dict[user_folder] = []
            folders_dict[user_folder].append(chat_item)

        return folders_dict

    @staticmethod
    async def update_chat(
        *,
        chat_id: uuid.UUID,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        updates: ChatUpdateRequest,
        db: Optional[AsyncSession] = None,
    ) -> Optional[Chat]:
        """
        Update chat metadata and folder assignment.

        Args:
            chat_id: Chat ID to update
            organization_id: Organization ID for validation
            user_id: User ID (required for folder assignment and permission check)
            updates: Update data (title, folder)
            db: Database session

        Returns:
            Updated Chat object or None if not found/no permission
        """
        should_close_session = db is None
        if db is None:
            db = AsyncSessionLocal()

        try:
            # Get chat with permission check
            chat = await ChatService.get_chat_by_id(
                chat_id=chat_id,
                organization_id=organization_id,
                user_id=user_id,
                load_messages=False,
                db=db,
            )

            if not chat:
                return None

            # Store original is_private value to detect changes
            original_is_private = chat.is_private

            # Check permission: if chat is private, only creator can update title or privacy
            if chat.is_private and chat.creator_id != user_id:
                if updates.title is not None or updates.is_private is not None:
                    logger.warning(f"User {user_id} attempted to update private chat {chat_id} (creator: {chat.creator_id})")
                    return None

            # Apply title update
            if updates.title is not None:
                chat.title = updates.title

            # Apply privacy update (only creator can change)
            if updates.is_private is not None:
                if chat.creator_id != user_id:
                    logger.warning(f"User {user_id} attempted to change privacy of chat {chat_id} (creator: {chat.creator_id})")
                    return None
                chat.is_private = updates.is_private

            # Apply folder assignment (user-specific)
            if updates.folder is not None:
                # Get current custom_folders
                custom_folders = chat.custom_folders or []

                # Find and update or create folder assignment for this user
                user_id_str = str(user_id)
                user_folder_found = False

                for folder_assignment in custom_folders:
                    if folder_assignment.get("user_id") == user_id_str:
                        folder_assignment["folder"] = updates.folder
                        user_folder_found = True
                        break

                if not user_folder_found:
                    # Add new folder assignment for this user
                    custom_folders.append({
                        "user_id": user_id_str,
                        "folder": updates.folder
                    })

                # Update chat's custom_folders
                chat.custom_folders = custom_folders
                flag_modified(chat, "custom_folders")  # Mark JSONB column as modified

            # Update timestamp
            chat.updated_at = datetime.now(timezone.utc)

            # Always flush to persist changes, commit only if we own the session
            await db.flush()
            await db.refresh(chat)

            if should_close_session:
                await db.commit()

            # Invalidate cache after successful update
            # If is_private changed, we need to invalidate both public and private caches
            # to notify all affected users (e.g., when public->private, other users need to know)
            if updates.is_private is not None and updates.is_private != original_is_private:
                await ChatService._invalidate_both_caches_on_privacy_change(
                    chat=chat,
                    original_is_private=original_is_private,
                    event_type="chat_update"
                )
            else:
                await ChatService._invalidate_chat_cache(chat, event_type="chat_update")

            logger.info(f"✅ Updated chat {chat_id}")
            return chat

        except Exception as e:
            if should_close_session:
                await db.rollback()
            logger.error(f"❌ Failed to update chat {chat_id}: {e}", exc_info=True)
            raise
        finally:
            if should_close_session:
                await db.close()

    @staticmethod
    async def delete_chat(
        *,
        chat_id: uuid.UUID,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        db: Optional[AsyncSession] = None,
    ) -> bool:
        """
        Soft delete a chat.

        Permission rules:
        - If chat is private (is_private=true): only creator can delete
        - If chat is public (is_private=false): any organization member can delete

        Args:
            chat_id: Chat ID to delete
            organization_id: Organization ID for validation
            user_id: User ID (required for permission check)
            db: Database session

        Returns:
            True if deleted, False if not found/no permission
        """
        should_close_session = db is None
        if db is None:
            db = AsyncSessionLocal()

        try:
            # Get chat with permission check
            chat = await ChatService.get_chat_by_id(
                chat_id=chat_id,
                organization_id=organization_id,
                user_id=user_id,
                load_messages=False,
                db=db,
            )

            if not chat:
                return False

            # Check delete permission
            if chat.is_private and chat.creator_id != user_id:
                logger.warning(f"User {user_id} attempted to delete private chat {chat_id} (creator: {chat.creator_id})")
                return False

            # Soft delete
            chat.deleted_at = datetime.now(timezone.utc)
            chat.updated_at = datetime.now(timezone.utc)

            # Always flush to persist changes, commit only if we own the session
            await db.flush()

            if should_close_session:
                await db.commit()

            # Invalidate cache after successful delete
            await ChatService._invalidate_chat_cache(chat, event_type="chat_delete")

            logger.info(f"✅ Deleted chat {chat_id}")
            return True

        except Exception as e:
            if should_close_session:
                await db.rollback()
            logger.error(f"❌ Failed to delete chat {chat_id}: {e}", exc_info=True)
            raise
        finally:
            if should_close_session:
                await db.close()

    # ==================== Message Operations ====================

    @staticmethod
    async def add_message_to_chat(
        *,
        chat_id: uuid.UUID,
        role: str,
        content: Any,
        workflow: Optional[Dict[str, Any]] = None,
        run_id: Optional[str] = None,
        running_status: Optional[str] = None,
        defer_cache_invalidation: bool = False,
        db: Optional[AsyncSession] = None,
    ) -> Optional[ChatMessage]:
        """
        Add a message to chat.

        Args:
            chat_id: Chat ID
            role: Message role (human, user, system, ai, assistant)
            content: Message content (string or JSONB structure)
            workflow: Workflow schema for AI messages (optional)
            run_id: Run ID for AI messages (optional)
            running_status: Running status for AI messages (optional)
            defer_cache_invalidation: If True, skip cache invalidation (for batch operations)
            db: Database session

        Returns:
            Created ChatMessage object or None if chat not found
        """
        should_close_session = db is None
        if db is None:
            db = AsyncSessionLocal()

        try:
            # Get chat
            result = await db.execute(select(Chat).where(Chat.id == chat_id))
            chat = result.scalar_one_or_none()

            if not chat:
                return None

            # Create message
            message = ChatMessage(
                chat_id=chat_id,
                role=role,
                content=content,
                workflow=workflow,
                run_id=run_id,
                running_status=running_status,
            )

            db.add(message)

            # Update chat timestamp
            chat.updated_at = datetime.now(timezone.utc)

            # Always flush to get the ID, commit only if we own the session
            await db.flush()
            await db.refresh(message)

            if should_close_session:
                await db.commit()

            # Invalidate cache after successful message add (unless deferred)
            if not defer_cache_invalidation:
                await ChatService._invalidate_chat_cache(chat, event_type="message_add")

            logger.info(f"✅ Added message to chat {chat_id}")
            return message

        except Exception as e:
            if should_close_session:
                await db.rollback()
            logger.error(f"❌ Failed to add message to chat {chat_id}: {e}", exc_info=True)
            raise
        finally:
            if should_close_session:
                await db.close()

    @staticmethod
    async def update_ai_message_in_chat(
        *,
        chat_id: uuid.UUID,
        run_id: str,
        running_status: Optional[RunningStatus] = None,
        content: Optional[Any] = None,
        append_content: bool = False,
        db: Optional[AsyncSession] = None,
    ) -> Optional[ChatMessage]:
        """
        Update AI message in chat by run_id.

        Args:
            chat_id: Chat ID
            run_id: Run ID of the AI message to update
            running_status: Update running status
            content: Update/append content
            append_content: If True, append to existing content. If False, replace.
            db: Database session

        Returns:
            Updated ChatMessage object or None if not found
        """
        should_close_session = db is None
        if db is None:
            db = AsyncSessionLocal()

        try:
            # Find AI message with matching run_id
            result = await db.execute(
                select(ChatMessage).where(
                    and_(
                        ChatMessage.chat_id == chat_id,
                        ChatMessage.run_id == run_id,
                        ChatMessage.deleted_at.is_(None),
                    )
                )
            )
            message = result.scalar_one_or_none()

            if not message:
                logger.warning(f"⚠️ AI message with run_id {run_id} not found in chat {chat_id}")
                return None

            # Update running status
            if running_status is not None:
                message.running_status = running_status.value

            # Update content
            if content is not None:
                if append_content:
                    # Append to existing content (if content is list)
                    if isinstance(message.content, list):
                        if isinstance(content, list):
                            message.content = message.content + content
                        else:
                            message.content = message.content + [content]
                    else:
                        message.content = content
                else:
                    # Replace content
                    message.content = content

            # Update timestamp
            message.updated_at = datetime.now(timezone.utc)

            # Update chat timestamp
            result = await db.execute(select(Chat).where(Chat.id == chat_id))
            chat = result.scalar_one_or_none()
            if chat:
                chat.updated_at = datetime.now(timezone.utc)

            # Always flush to persist changes, commit only if we own the session
            await db.flush()
            await db.refresh(message)

            if should_close_session:
                await db.commit()

            # Invalidate cache after successful AI message update
            if chat:
                await ChatService._invalidate_chat_cache(chat, event_type="message_update")

            logger.info(f"✅ Updated AI message {run_id} in chat {chat_id}")
            return message

        except Exception as e:
            if should_close_session:
                await db.rollback()
            logger.error(f"❌ Failed to update AI message in chat {chat_id}: {e}", exc_info=True)
            raise
        finally:
            if should_close_session:
                await db.close()

    @staticmethod
    async def list_messages(
        *,
        chat_id: uuid.UUID,
        limit: Optional[int] = None,
        offset: int = 0,
        db: Optional[AsyncSession] = None,
    ) -> List[ChatMessage]:
        """
        List messages for a chat (sorted oldest to newest).

        Important: The first message (oldest) in the result will always be
        system or human role. If the oldest message is AI, it will be removed
        from the result to ensure proper conversation flow.

        Args:
            chat_id: Chat ID
            limit: Maximum number of messages to return
            offset: Number of messages to skip
            db: Database session

        Returns:
            List of ChatMessage objects (sorted by created_at ASC)
            Note: May return limit-1 messages if oldest message is AI
        """
        should_close_session = db is None
        if db is None:
            db = AsyncSessionLocal()

        try:
            # Query: Get latest N messages (DESC) then reverse to chronological order
            query = (
                select(ChatMessage)
                .where(
                    and_(
                        ChatMessage.chat_id == chat_id,
                        ChatMessage.deleted_at.is_(None),
                    )
                )
                .order_by(desc(ChatMessage.created_at))  # Newest to oldest (for LIMIT to get latest N)
                .offset(offset)
            )

            if limit:
                query = query.limit(limit)

            result = await db.execute(query)
            messages = list(result.scalars().all())

            # Reverse to get chronological order (oldest to newest)
            messages = list(reversed(messages))

            # Ensure first message is system or human
            # If oldest message is AI, remove it from result
            if messages and messages[0].role in ["ai", "assistant"]:
                logger.info(
                    f"Removing oldest AI message from chat {chat_id} "
                    f"(message_id: {messages[0].id}) to ensure conversation starts with system/human"
                )
                messages = messages[1:]  # Remove first AI message

            return messages

        finally:
            if should_close_session:
                await db.close()

    # ==================== Running State Management ====================

    @staticmethod
    async def set_chat_running(
        *,
        chat_id: uuid.UUID,
        run_id: str,
        defer_cache_invalidation: bool = False,
        db: Optional[AsyncSession] = None,
    ) -> Optional[Chat]:
        """
        Set chat as running with run_id.

        Args:
            chat_id: Chat ID
            run_id: Run ID to set
            defer_cache_invalidation: If True, skip cache invalidation (for batch operations)
            db: Database session

        Returns:
            Updated Chat object or None if not found
        """
        should_close_session = db is None
        if db is None:
            db = AsyncSessionLocal()

        try:
            result = await db.execute(select(Chat).where(Chat.id == chat_id))
            chat = result.scalar_one_or_none()

            if not chat:
                return None

            chat.running_id = run_id
            chat.updated_at = datetime.now(timezone.utc)

            # Always flush to persist changes, commit only if we own the session
            await db.flush()
            await db.refresh(chat)

            if should_close_session:
                await db.commit()

            # Invalidate cache after setting chat running (unless deferred)
            if not defer_cache_invalidation:
                await ChatService._invalidate_chat_cache(chat, event_type="chat_running")

            logger.info(f"✅ Set chat {chat_id} running with run_id {run_id}")
            return chat

        except Exception as e:
            if should_close_session:
                await db.rollback()
            logger.error(f"❌ Failed to set chat running: {e}", exc_info=True)
            raise
        finally:
            if should_close_session:
                await db.close()

    @staticmethod
    async def clear_chat_running(
        *,
        chat_id: uuid.UUID,
        db: Optional[AsyncSession] = None,
    ) -> Optional[Chat]:
        """
        Clear chat running state (set running_id to null).

        Args:
            chat_id: Chat ID
            db: Database session

        Returns:
            Updated Chat object or None if not found
        """
        should_close_session = db is None
        if db is None:
            db = AsyncSessionLocal()

        try:
            result = await db.execute(select(Chat).where(Chat.id == chat_id))
            chat = result.scalar_one_or_none()

            if not chat:
                return None

            chat.running_id = None
            chat.updated_at = datetime.now(timezone.utc)

            # Always flush to persist changes, commit only if we own the session
            await db.flush()
            await db.refresh(chat)

            if should_close_session:
                await db.commit()

            # Invalidate cache after clearing chat running
            await ChatService._invalidate_chat_cache(chat, event_type="chat_running")

            logger.info(f"✅ Cleared running state for chat {chat_id}")
            return chat

        except Exception as e:
            if should_close_session:
                await db.rollback()
            logger.error(f"❌ Failed to clear chat running: {e}", exc_info=True)
            raise
        finally:
            if should_close_session:
                await db.close()

    @staticmethod
    async def get_chat_by_running_id(
        *,
        run_id: str,
        db: Optional[AsyncSession] = None,
    ) -> Optional[Chat]:
        """
        Get chat by running_id.

        Args:
            run_id: Run ID to search for
            db: Database session

        Returns:
            Chat object or None if not found
        """
        should_close_session = db is None
        if db is None:
            db = AsyncSessionLocal()

        try:
            result = await db.execute(
                select(Chat).where(
                    and_(
                        Chat.running_id == run_id,
                        Chat.deleted_at.is_(None),
                    )
                )
            )
            return result.scalar_one_or_none()

        finally:
            if should_close_session:
                await db.close()

    # ==================== Helper Methods ====================

    @staticmethod
    async def _invalidate_chat_cache(chat: Chat, event_type: str = None) -> None:
        """
        Invalidate Redis cache for a chat based on its privacy setting.

        Rules:
        - If chat is private (is_private=True): Delete private cache (org_id + creator_id)
        - If chat is public (is_private=False): Delete public cache (org_id only)

        Args:
            chat: Chat object to invalidate cache for
            event_type: Event type (e.g., "message_add", "chat_update") for throttle config
        """
        from ..core.redis_client import redis_client

        org_id_str = str(chat.organization_id)
        chat_id_str = str(chat.id)

        if chat.is_private:
            # Private chat: invalidate user-specific cache
            if chat.creator_id:
                creator_id_str = str(chat.creator_id)
                await redis_client.delete_private_chat_cache(org_id_str, creator_id_str, chat_id_str, event_type)
                logger.debug(f"[Cache] Invalidated private chat cache for org: {org_id_str[:8]}... user: {creator_id_str[:8]}... chat: {chat_id_str[:8]}... event_type: {event_type}")
        else:
            # Public chat: invalidate organization-wide cache
            await redis_client.delete_public_chat_cache(org_id_str, chat_id_str, event_type)
            logger.debug(f"[Cache] Invalidated public chat cache for org: {org_id_str[:8]}... chat: {chat_id_str[:8]}... event_type: {event_type}")

    @staticmethod
    async def _invalidate_both_caches_on_privacy_change(
        chat: Chat,
        original_is_private: bool,
        event_type: str = None
    ) -> None:
        """
        Invalidate both public and private caches when is_private changes.

        This ensures all affected users receive SSE notifications:
        - Public -> Private: Organization users need to know chat is no longer accessible
        - Private -> Public: Organization users need to know about new accessible chat

        Args:
            chat: Chat object (with new is_private value)
            original_is_private: The original is_private value before the change
            event_type: Event type for throttle config
        """
        from ..core.redis_client import redis_client

        org_id_str = str(chat.organization_id)
        chat_id_str = str(chat.id)
        creator_id_str = str(chat.creator_id) if chat.creator_id else None

        # Always invalidate public cache to notify organization members
        await redis_client.delete_public_chat_cache(org_id_str, chat_id_str, event_type)
        logger.info(
            f"[Cache] Privacy change: Invalidated public cache for org: {org_id_str[:8]}... "
            f"chat: {chat_id_str[:8]}... (was_private={original_is_private}, now_private={chat.is_private})"
        )

        # Always invalidate private cache to notify creator
        if creator_id_str:
            await redis_client.delete_private_chat_cache(org_id_str, creator_id_str, chat_id_str, event_type)
            logger.info(
                f"[Cache] Privacy change: Invalidated private cache for user: {creator_id_str[:8]}... "
                f"chat: {chat_id_str[:8]}... (was_private={original_is_private}, now_private={chat.is_private})"
            )

    @staticmethod
    def _generate_title_from_content(content: Any, max_length: int = 50) -> str:
        """
        Generate chat title from message content.

        Args:
            content: Message content (string or JSONB)
            max_length: Maximum title length

        Returns:
            Generated title
        """
        try:
            # Extract text content
            if isinstance(content, str):
                text = content
            elif isinstance(content, list) and len(content) > 0:
                # Find first text content block
                for item in content:
                    if isinstance(item, dict) and item.get("type") == "text":
                        text = item.get("text", "")
                        break
                else:
                    text = "New Chat"
            else:
                text = "New Chat"

            # Clean and truncate
            text = text.strip()
            if len(text) > max_length:
                text = text[: max_length - 3] + "..."

            return text or "New Chat"

        except Exception as e:
            logger.warning(f"⚠️ Failed to generate title from content: {e}")
            return "New Chat"
